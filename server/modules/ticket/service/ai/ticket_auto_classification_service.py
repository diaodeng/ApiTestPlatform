import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_hrm.entity.do.module_do import HrmModule
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketComment
from modules.ticket.service.ai.ticket_image_recognition_service import TicketImageRecognitionService
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketAutoClassificationService:
    """
    工单 AI 分类统计服务。

    该服务承接拆分前 `TicketSyncService._run_auto_ticket_ai_classification` 的行为，只依赖配置、DAO 和轻量 AI
    服务，供手工新增、状态流转、外部同步和批量重归类复用。
    """

    # 同步场景连续失败上限：防止 AI 持续失败时每次同步都消耗一次 LLM 调用；
    # 状态变更与手动/批量强制重归类不受该限制约束。
    SYNC_SCENE_FAIL_LIMIT = 3

    # AI 模块回填置信度默认阈值：低于该值时 AI 返回的 moduleName 不回填
    # （其余统计字段照常回填），防止低置信度误判模块驱动人员规则重放错位派单；
    # 可通过 aiClassification.moduleConfidenceThreshold 配置覆盖（0~1，None/0=不限制）。
    DEFAULT_MODULE_CONFIDENCE_THRESHOLD = 0.8

    # 执行占坑 Redis 键前缀与 TTL 基础值（秒）：只拦同一工单的并发分类执行。
    RUN_LOCK_KEY_PREFIX = "ticket:classify:run"
    RUN_LOCK_TTL_SECONDS = 300

    @classmethod
    def run_auto_ticket_ai_classification(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        title: str,
        description: str,
        current_user_name: str,
        source_type: str,
        source_ref: str,
        force_reclassify: bool = False,
        ai_prompt_code: str | None = None,
        enabled_by_scene: bool = True,
    ) -> tuple[Ticket, dict[str, Any]]:
        """
        执行工单 AI 分类统计并回填统计字段。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param title: 工单标题
        :param description: 工单描述
        :param current_user_name: 当前用户名
        :param source_type: 分类来源类型
        :param source_ref: 分类来源引用
        :param force_reclassify: 是否强制重新分类
        :param ai_prompt_code: 可选覆盖提示词编码
        :param enabled_by_scene: 当前场景是否启用
        :return: (最新工单对象, 分类摘要)
        """
        logger.info(
            f"工单AI分类统计流程开始: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"source_type={source_type}, source_ref={source_ref}, enabled_by_scene={enabled_by_scene}, "
            f"force_reclassify={bool(force_reclassify)}, ai_prompt_code={ai_prompt_code or '-'}"
        )
        if not enabled_by_scene and not force_reclassify:
            logger.info(
                f"工单AI分类统计跳过: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=当前场景入参未启用且未强制重归类, source_type={source_type}"
            )
            return ticket, {"skipped": True, "skipReason": "当前场景未启用AI分类统计"}
        config = TicketSyncConfigService.load_sync_config_sync(db)
        if not cls.should_run_ai_classification_for_scene(config, source_type) and not force_reclassify:
            logger.info(
                f"工单AI分类统计跳过: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=同步配置未开启当前场景AI分类统计, source_type={source_type}"
            )
            return ticket, {"skipped": True, "skipReason": "当前场景未开启AI分类统计"}
        title_text = str(title or "").strip()
        description_text = str(description or "").strip()
        comment_context = cls.build_ticket_comment_context(db, ticket_id=ticket.ticket_id)
        # 附件识别文本注入（一期）：同步桥接独立异步会话执行识别（分类链路同步会话不可跨用），
        # 主开关关闭/无附件/识别失败均返回空串，不阻塞分类；识别结果缓存表中永久复用。
        # injectIntoClassification 开关在桥接内消费：关闭时返回空串（补齐后端真实消费）。
        image_info_text = TicketImageRecognitionService.resolve_ticket_image_info_sync(
            ticket_id=ticket.ticket_id,
            ticket_extra_data=ticket.extra_data,
            inject_key="injectIntoClassification",
        )
        logger.info(
            f"工单AI分类统计上下文: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"title_len={len(title_text)}, description_len={len(description_text)}, "
            f"comment_count={len(comment_context)}, image_info={'有' if image_info_text else '无'}"
        )
        is_status_change_scene = cls.is_status_change_source_type(source_type)
        # 闸门重排：以"成功记录"为准判定是否已分类过，而不是以字段完整性为准。
        # category_name 等字段允许为空（提示词要求不确定时留空），字段非空与否不能代表
        # 分类是否成功；旧逻辑把完整性检查放在前面，categoryName 恒空的工单会每次同步重分类。
        if not force_reclassify and cls.has_successful_ai_classification(
            ticket,
            title=title_text,
            description=description_text,
            comments=comment_context if is_status_change_scene else None,
        ):
            if is_status_change_scene:
                skip_reason = "状态变更场景已按相同内容（含评论）分类过"
            else:
                skip_reason = "已成功分类且静态内容未变化（评论不参与同步场景比对）"
            logger.info(
                f"工单AI分类统计跳过: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason={skip_reason}, source_type={source_type}"
            )
            return ticket, {"skipped": True, "skipReason": skip_reason}
        if not force_reclassify and cls.has_complete_ticket_classification_fields(ticket):
            # 成功记录存在但哈希比对未命中：标题/描述/根因/方案发生了变化，正常重分类。
            # 这里仅在"核心字段不完整且无成功记录"之外补充一条诊断日志，帮助发现脏状态。
            logger.info(
                f"工单AI分类统计继续执行: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=分类输入内容已变化, source_type={source_type}"
            )
        elif not force_reclassify:
            logger.info(
                f"工单AI分类统计继续执行: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=尚无成功分类记录, source_type={source_type}"
            )
        if not force_reclassify and not is_status_change_scene:
            fail_count = cls.get_classification_fail_count(ticket)
            if fail_count >= cls.SYNC_SCENE_FAIL_LIMIT:
                logger.warning(
                    f"工单AI分类统计跳过: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                    f"reason=同步场景连续失败{fail_count}次达到上限{cls.SYNC_SCENE_FAIL_LIMIT}, "
                    f"等待状态变更或手动重归类, source_type={source_type}"
                )
                return ticket, {
                    "skipped": True,
                    "skipReason": f"同步场景连续失败{fail_count}次达到上限",
                }
        # 执行占坑：拦截同一工单的并发分类（如重复投递的延后后处理同时执行），
        # 后到者直接跳过，由先到者完成回填；占坑失败（Redis异常）按放行处理，宁可重跑不卡死。
        lock_acquired, lock_client = cls.acquire_classification_run_lock(ticket.ticket_id)
        if not lock_acquired:
            logger.info(
                f"工单AI分类统计跳过: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=同一工单已有分类任务执行中, source_type={source_type}"
            )
            return ticket, {"skipped": True, "skipReason": "同一工单已有分类任务执行中"}
        try:
            return cls._execute_classification(
                db,
                ticket=ticket,
                config=config,
                ai_config=config.get("aiClassification")
                if isinstance(config.get("aiClassification"), dict)
                else {},
                title_text=title_text,
                description_text=description_text,
                comment_context=comment_context,
                image_info_text=image_info_text,
                source_type=source_type,
                source_ref=source_ref,
                force_reclassify=force_reclassify,
                ai_prompt_code=ai_prompt_code,
                current_user_name=current_user_name,
            )
        finally:
            cls.release_classification_run_lock(lock_client, ticket.ticket_id)

    @classmethod
    def _execute_classification(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        config: dict[str, Any],
        ai_config: dict[str, Any],
        title_text: str,
        description_text: str,
        comment_context: list[str],
        image_info_text: str = "",
        source_type: str,
        source_ref: str,
        force_reclassify: bool,
        ai_prompt_code: str | None,
        current_user_name: str,
    ) -> tuple[Ticket, dict[str, Any]]:
        """
        执行轻量AI分类调用与结果回填（仅由 run_auto_ticket_ai_classification 在占坑成功后调用）。

        实现过程：
        1. 归一化问题模式候选项后调用轻量AI分类（附件识别文本一并注入）；
        2. 无结果时记录失败元数据（failCount 递增）并返回跳过摘要；
        3. 有结果时同时写入全量哈希（含评论）与静态哈希（不含评论），
           静态哈希供同步场景防重比对，全量哈希供状态变更场景防重比对；
        4. 按字段映射回填统计字段并提交事务。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param config: 同步配置
        :param ai_config: AI分类配置段
        :param title_text: 已裁剪标题
        :param description_text: 已裁剪描述
        :param comment_context: 评论上下文
        :param image_info_text: 附件识别文本（空=无识别结果）
        :param source_type: 分类来源类型
        :param source_ref: 分类来源引用
        :param force_reclassify: 是否强制重新分类
        :param ai_prompt_code: 可选覆盖提示词编码
        :param current_user_name: 当前用户名
        :return: (最新工单对象, 分类摘要)
        """
        stat_options = config.get("statClassification") if isinstance(config.get("statClassification"), dict) else {}
        stat_options = dict(stat_options)
        if isinstance(stat_options.get("problemPatterns"), list):
            stat_options["problemPatterns"] = [
                item
                for item in stat_options["problemPatterns"]
                if not isinstance(item, dict) or item.get("enabled") is not False
            ]
        # 模块候选注入：AI 分类时 moduleName 只能从候选清单中选择，规避自由文本导致的模块名变体。
        # 候选来源 = hrm_module 启用字典去重名称 ∪ aiClassification.moduleOptions 扩展名单。
        module_options = cls.build_module_options(db, ai_config)
        if module_options:
            stat_options["moduleOptions"] = module_options
        logger.info(
            f"工单AI分类统计调用轻量AI: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"provider_code={str(ai_config.get('providerCode') or '').strip() or '-'}, "
            f"prompt_code={ai_prompt_code or str(ai_config.get('promptCode') or '').strip() or '-'}"
        )
        result_payload, meta = TicketLightAiService.classify_ticket_statistics(
            db,
            title=title_text,
            description=description_text,
            comments=comment_context,
            current_fields=cls.build_ticket_stat_current_fields(ticket),
            stat_options=stat_options,
            override_provider_code=str(ai_config.get("providerCode") or "").strip() or None,
            override_prompt_code=ai_prompt_code or str(ai_config.get("promptCode") or "").strip() or None,
            source_type=source_type,
            source_id=ticket.ticket_id,
            source_ref=source_ref,
            current_user_name=current_user_name,
            image_info_text=image_info_text,
        )
        if not result_payload:
            fail_reason = str(meta.get("error") or meta.get("skipReason") or "AI未返回分类统计结果").strip()
            logger.info(
                f"工单AI分类统计无结果: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason={fail_reason}"
            )
            cls.record_classification_failure(
                db,
                ticket=ticket,
                source_type=source_type,
                fail_reason=fail_reason,
                current_user_name=current_user_name,
            )
            return ticket, {
                "skipped": True,
                "skipReason": fail_reason,
                "meta": meta,
            }

        source_hash = cls.build_ai_classification_source_hash(
            title=title_text,
            description=description_text,
            comments=comment_context,
            root_cause=str(getattr(ticket, "root_cause", "") or "").strip(),
            solution=str(getattr(ticket, "solution", "") or "").strip(),
            image_info_text=image_info_text,
        )
        # 静态哈希不含评论：同步场景只看标题/描述/根因/方案是否变化，
        # 避免工单停留阶段期间的讨论被任意一次同步捎带触发重分类。
        static_source_hash = cls.build_ai_classification_static_source_hash(
            title=title_text,
            description=description_text,
            root_cause=str(getattr(ticket, "root_cause", "") or "").strip(),
            solution=str(getattr(ticket, "solution", "") or "").strip(),
        )
        next_extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        next_extra_data["ai_classification"] = {
            "success": True,
            "sourceType": source_type,
            "sourceRef": source_ref,
            "sourceHash": source_hash,
            "staticSourceHash": static_source_hash,
            "commentCount": len(comment_context),
            "providerCode": meta.get("provider_code"),
            "promptCode": meta.get("prompt_code"),
            "classifiedAt": SyncUtil.now_iso(),
            "forceReclassify": bool(force_reclassify),
            "confidence": result_payload.get("confidence"),
            "reason": result_payload.get("reason"),
            "needRnd": result_payload.get("needRnd"),
            "needMonitor": result_payload.get("needMonitor"),
            "needKb": result_payload.get("needKb"),
            "rawPayload": result_payload.get("rawPayload"),
        }
        update_data: dict[str, Any] = {
            "extra_data": next_extra_data,
            "update_by": str(current_user_name or "").strip() or "system",
            "update_time": datetime.now(),
        }
        field_map = {
            "categoryName": "category_name",
            "issueTypeId": "issue_type_id",
            "issueTypeName": "issue_type_name",
            "severity": "severity",
            "rootCauseType": "root_cause_type",
            "solutionType": "solution_type",
            "resolutionCode": "resolution_code",
            "resolutionName": "resolution_name",
            "problemPatternCode": "problem_pattern_code",
            "problemPatternName": "problem_pattern_name",
            "rootCause": "root_cause",
            "solution": "solution",
        }
        classification_source = str(getattr(ticket, "classification_source", "") or "").strip()
        if classification_source == "external_mapping" and not force_reclassify:
            field_map.pop("issueTypeId")
            field_map.pop("issueTypeName")
        for result_key, db_field in field_map.items():
            if db_field.startswith("problem_pattern_") and getattr(ticket, "problem_pattern_verified", None) is True:
                continue
            value = result_payload.get(result_key)
            if value not in (None, ""):
                update_data[db_field] = value
        # AI 模块名按候选白名单校验后回填： moduleName 不走 field_map（自由文本会污染模块名口径），
        # 只接受模块字典/扩展候选内的名称；命中时顺带解析 module_id/module_code。
        # 覆盖保护口径：仅保护规则/字典落名或人工维护的模块名；规则未命中时原样透传的
        # SN 原始模块文本（module_name == 外部快照 ticketModle）不构成"已归类"，
        # AI 兜底应可覆盖它（B/C 类票全部走 AI 兜底的输出约定）。
        ai_module_name = str(result_payload.get("moduleName") or "").strip()
        # 模块回填置信度闸门（2026-12-13）：AI 整体置信度低于阈值时不回填模块三字段，
        # 只影响 moduleName/module_id/module_code，统计字段回填不受影响；
        # 目的=拦截低置信度模块误判驱动人员规则重放（SG CSSVDR 单被判 POS 系错入 POS 池实例）。
        # 阈值取 aiClassification.moduleConfidenceThreshold（0~1，未配置/0/负数=不限制）。
        raw_confidence = result_payload.get("confidence")
        try:
            ai_confidence = float(raw_confidence) if raw_confidence is not None else None
        except (TypeError, ValueError):
            ai_confidence = None
        # 阈值解析：配置值非法/为 None 时回退默认 0.8；显式配置 0/负数=关闭闸门（不限制）
        module_threshold_raw = ai_config.get("moduleConfidenceThreshold")
        try:
            module_threshold = float(module_threshold_raw) if module_threshold_raw is not None else None
        except (TypeError, ValueError):
            module_threshold = None
        if module_threshold is None:
            module_threshold = cls.DEFAULT_MODULE_CONFIDENCE_THRESHOLD
        if module_threshold is None or module_threshold <= 0:
            module_threshold = None
        module_below_threshold = bool(
            module_threshold is not None
            and ai_module_name
            and (ai_confidence is None or ai_confidence < module_threshold)
        )
        if ai_module_name and module_below_threshold:
            logger.info(
                f"AI分类模块回填置信度不足跳过: ticket_id={ticket.ticket_id}, "
                f"moduleName={ai_module_name!r}, confidence={ai_confidence}, "
                f"threshold={module_threshold}, 统计字段照常回填"
            )
            ai_module_name = ""
            next_extra_data["ai_classification"]["moduleSkippedByConfidence"] = {
                "threshold": module_threshold,
                "confidence": ai_confidence,
            }
        if ai_module_name:
            current_module_name = str(getattr(ticket, "module_name", "") or "").strip()
            extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
            raw_external_module = str(
                (extra_data.get("external_field_mapping") or {}).get("ticketModle") or ""
            ).strip()
            is_raw_passthrough = bool(
                current_module_name and current_module_name == raw_external_module
            )
            if current_module_name and not is_raw_passthrough and not force_reclassify:
                logger.info(
                    f"AI分类模块名跳过回填: ticket_id={ticket.ticket_id}, "
                    f"已有module_name={current_module_name!r} 优先保留, AI返回={ai_module_name!r}"
                )
            else:
                resolved_module = cls.resolve_ai_module(
                    db,
                    ai_module_name,
                    candidate_options=module_options,
                    project_id=getattr(ticket, "project_id", None),
                )
                overwrite_reason = (
                    "原样透传文本,允许AI覆盖" if is_raw_passthrough else "模块为空,直接回填"
                )
                if resolved_module is not None:
                    update_data["module_name"] = resolved_module["module_name"]
                    # 非字典扩展名解析不到 module_id：只落模块名快照，不空写 module_id/module_code
                    if resolved_module["module_id"] is not None:
                        update_data["module_id"] = resolved_module["module_id"]
                        update_data["module_code"] = resolved_module["module_code"]
                    logger.info(
                        f"AI分类模块名回填: ticket_id={ticket.ticket_id}, "
                        f"moduleName={resolved_module['module_name']!r}, 口径={overwrite_reason}"
                    )
                else:
                    logger.info(
                        f"AI分类模块名不在候选内，放弃模块回填: "
                        f"ticket_id={ticket.ticket_id}, moduleName={ai_module_name!r}"
                    )
        if "issue_type_id" in update_data:
            update_data["classification_source"] = "ai"
            update_data["classification_rule_id"] = ""
            update_data["classification_updated_at"] = datetime.now()
        if result_payload.get("isProblem") is not None:
            update_data["is_problem"] = bool(result_payload.get("isProblem"))
        if (
            result_payload.get("problemPatternConfidence") is not None
            and getattr(ticket, "problem_pattern_verified", None) is not True
        ):
            pattern_confidence = float(result_payload.get("problemPatternConfidence") or 0)
            update_data["problem_pattern_confidence"] = int(
                min(max(pattern_confidence * 100 if pattern_confidence <= 1 else pattern_confidence, 0), 100)
            )
        if result_payload.get("problemPatternCode") and getattr(ticket, "problem_pattern_verified", None) is not True:
            update_data["problem_pattern_source"] = "ai"
            if getattr(ticket, "problem_pattern_verified", None) is None:
                update_data["problem_pattern_verified"] = False

        TicketDao.update_ticket_sync(db, ticket.ticket_id, update_data)
        db.commit()
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
        # AI 补模块后重放工单→人员映射规则（2026-12-03 INC00002356902 竞态修复）：
        # 同步入库时模块未识别，条件含 module_name 的人员规则不命中落到兜底规则；
        # AI 此处补出模块后重放一次，把"当前处理人 id 为空"的纯邮箱兜底角色按规则复写
        # （真实外部人员 id 有值不覆盖）。异常隔离：重放失败不影响分类结果。
        # 重放复写生效时按分派通知链路 @ 变更后的当前处理人（notifyOnAssign 开关控制，
        # 防重 digest/话题锚点复用既有实现；changed_roles=[currentAssignee] 只圈本角色）。
        try:
            replay_result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config=config
            )
            if replay_result:
                logger.info(
                    f"AI分类后人员映射重放生效: ticket_id={ticket.ticket_id}, "
                    f"rule={replay_result.get('matchedRule', {}).get('name') or '-'}"
                )
                from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

                refreshed = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
                refreshed_meta = TicketSyncPayloadService.build_meta(
                    refreshed.extra_data if isinstance(refreshed.extra_data, dict) else {}
                )
                TicketSyncGroupPushService.notify_ticket_assignment(
                    db,
                    ticket=refreshed,
                    meta=refreshed_meta,
                    assignment_result=replay_result,
                    # 继承工单真实同步场景（snow_pull/external_sync 等）：补发建话题分支
                    # 按场景开关判定，AI 补模块本身不是独立同步场景
                    sync_scene=TicketSyncGroupPushService.resolve_sync_scene_from_meta(refreshed_meta),
                    changed_roles=replay_result.get("changedRoles") or [],
                )
        except Exception as exc:
            logger.warning(f"AI分类后人员映射重放失败(不影响分类): ticket_id={ticket.ticket_id}, error={exc}")
        logger.info(
            f"工单AI分类统计回填完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"category={result_payload.get('categoryName') or '-'}, "
            f"issue_type={result_payload.get('issueTypeName') or '-'}, "
            f"is_problem={result_payload.get('isProblem')}, "
            f"root_cause_type={result_payload.get('rootCauseType') or '-'}, "
            f"solution_type={result_payload.get('solutionType') or '-'}, "
            f"problem_pattern={result_payload.get('problemPatternName') or '-'}"
        )
        # 成功路径必须显式返回 (ticket, summary)：本方法在 HEAD 上缺失 return（存量缺陷），
        # 同步主链路不消费返回值所以未暴露，批量重归类/补跑等解包调用方会拿到 None 直接 TypeError。
        return ticket, {
            "skipped": False,
            "category": str(result_payload.get("categoryName") or ""),
            "issueType": str(result_payload.get("issueTypeName") or ""),
            "moduleName": str(update_data.get("module_name") or ""),
            "isProblem": bool(result_payload.get("isProblem")),
        }

    @classmethod
    def build_module_options(cls, db: Session, ai_config: dict[str, Any] | None = None) -> list[str]:
        """
        构建 AI 分类的模块候选清单（moduleName 白名单，规避自由文本导致的模块名变体）。

        实现过程：
        1. 取 hrm_module 启用模块的去重名称（字典名是回填 module_id 的唯一依据）；
        2. 合并 aiClassification.moduleOptions 扩展名单（店务/价签/WMS 等不在字典里的业务模块名），
           扩展名只约束 AI 输出与 module_name 快照，不参与 module_id 解析；
        3. 排序去重，保证注入提示词的候选顺序稳定（利于模型输出与结果比对复现）。
        :param db: 数据库会话
        :param ai_config: aiClassification 配置段
        :return: 模块候选名称列表（空列表=不注入候选，AI moduleName 保持旧行为）
        """
        rows = (
            db.query(HrmModule.module_name)
            .filter(HrmModule.status == QtrDataStatusEnum.normal.value)
            .distinct()
            .all()
        )
        names = {str(row[0] or "").strip() for row in rows}
        names.discard("")
        extra_config = ai_config if isinstance(ai_config, dict) else {}
        extra_options = extra_config.get("moduleOptions")
        if isinstance(extra_options, list):
            names.update(str(item or "").strip() for item in extra_options if str(item or "").strip())
        return sorted(names)

    @classmethod
    def resolve_ai_module(
        cls,
        db: Session,
        module_name: str,
        candidate_options: list[str] | None = None,
        project_id: int | None = None,
    ) -> dict[str, Any] | None:
        """
        校验并解析 AI 返回的模块名（白名单闭环：字典名或候选名才放行，其余丢弃）。

        实现过程：
        1. 归一化比较（去空白 + 统一小写，与关键词链 normalize 口径一致）在 hrm_module 字典中找候选；
        2. 字典命中时优先取与工单同项目的模块记录（同名模块按项目隔离的场景），
           解析返回 module_id/module_code/module_name（统一落字典名，消除命名变体）；
        3. 字典未命中但名称命中候选清单（店务/价签等扩展名）→ 只回传模块名（module_id 保持原值不动）；
        4. 都未命中 → 返回 None，调用方放弃模块回填；
        5. 候选清单为空（未启用候选注入）→ 保持旧行为：模块名原样放行（不解析 id），兼容未配置环境。
        :param db: 数据库会话
        :param module_name: AI 返回的模块名
        :param candidate_options: 注入提示词的模块候选清单（与 build_module_options 输出一致）
        :param project_id: 工单所属项目（用于同名模块的项目级消歧）
        :return: {"module_id", "module_code", "module_name"} 或 None
        """
        text = str(module_name or "").strip()
        if not text:
            return None
        # 归一化比较：去空白 + 统一小写（与关键词链 normalize 口径一致，容忍模型输出的大小写/空格抖动）
        compact = re.sub(r"\s+", "", text.lower())
        rows = (
            db.query(HrmModule)
            .filter(HrmModule.status == QtrDataStatusEnum.normal.value)
            .all()
        )
        matches = [
            row
            for row in rows
            if str(row.module_name or "").strip()
            and re.sub(r"\s+", "", str(row.module_name).lower()) == compact
        ]
        if matches:
            if project_id:
                same_project = [row for row in matches if getattr(row, "project_id", None) == project_id]
                if same_project:
                    matches = same_project
            row = matches[0]
            return {
                "module_id": row.module_id,
                "module_code": str(row.module_code or "").strip(),
                "module_name": str(row.module_name or "").strip(),
            }
        candidates = [str(item or "").strip() for item in (candidate_options or []) if str(item or "").strip()]
        if not candidates:
            # 未启用候选注入的旧配置：保持旧行为，模块名原样放行（不解析 id）
            return {"module_id": None, "module_code": "", "module_name": text}
        candidate_compact = {re.sub(r"\s+", "", item.lower()) for item in candidates}
        if compact in candidate_compact:
            # 非字典扩展名（如"价签 ESL"）：只放行模块名快照，不动 module_id
            return {"module_id": None, "module_code": "", "module_name": text}
        return None

    @classmethod
    async def build_ticket_comment_context_async(
        cls, db: AsyncSession, *, ticket_id: int, limit: int = 30
    ) -> list[str]:
        """
        构建 AI 分类统计使用的评论上下文（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param limit: 最多取最近评论数量
        :return: 按时间升序排列的评论文本
        """
        stmt = (
            select(TicketComment)
            .where(TicketComment.ticket_id == ticket_id)
            .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
            .limit(max(int(limit or 30), 1))
        )
        rows = list((await db.execute(stmt)).scalars().all())
        comment_lines: list[str] = []
        for comment in reversed(rows):
            content = str(getattr(comment, "content", "") or "").strip()
            if not content:
                continue
            created_at = getattr(comment, "create_time", None)
            created_text = created_at.strftime("%Y-%m-%d %H:%M:%S") if isinstance(created_at, datetime) else ""
            user_text = str(getattr(comment, "user_name", "") or "").strip() or "未知人员"
            prefix_parts = [item for item in (created_text, user_text) if item]
            prefix = " ".join(prefix_parts)
            comment_lines.append(f"{prefix}：{content}" if prefix else content)
        return comment_lines

    @classmethod
    def build_ticket_stat_current_fields(cls, ticket: Ticket) -> dict[str, Any]:

        """
        构建 AI 分类统计需要的当前工单字段。
        :param ticket: 工单对象
        :return: 当前字段字典
        """
        return {
            "ticketNo": ticket.ticket_no,
            "categoryName": ticket.category_name,
            "issueTypeId": ticket.issue_type_id,
            "issueTypeName": ticket.issue_type_name,
            "moduleName": ticket.module_name,
            "status": ticket.status,
            "isProblem": ticket.is_problem,
            "rootCauseType": ticket.root_cause_type,
            "solutionType": ticket.solution_type,
            "resolutionCode": ticket.resolution_code,
            "resolutionName": ticket.resolution_name,
            "problemPatternCode": ticket.problem_pattern_code,
            "problemPatternName": ticket.problem_pattern_name,
            "problemPatternVerified": ticket.problem_pattern_verified,
            "severity": ticket.severity,
            "rootCause": ticket.root_cause,
            "solution": ticket.solution,
        }

    @classmethod
    def build_ticket_comment_context(cls, db: Session, *, ticket_id: int, limit: int = 30) -> list[str]:
        """
        构建 AI 分类统计使用的评论上下文。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param limit: 最多取最近评论数量
        :return: 按时间升序排列的评论文本
        """
        rows = (
            db.query(TicketComment)
            .filter(TicketComment.ticket_id == ticket_id)
            .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
            .limit(max(int(limit or 30), 1))
            .all()
        )
        comment_lines: list[str] = []
        for comment in reversed(rows):
            content = str(getattr(comment, "content", "") or "").strip()
            if not content:
                continue
            created_at = getattr(comment, "create_time", None)
            created_text = created_at.strftime("%Y-%m-%d %H:%M:%S") if isinstance(created_at, datetime) else ""
            user_text = str(getattr(comment, "user_name", "") or "").strip() or "未知人员"
            prefix_parts = [item for item in (created_text, user_text) if item]
            prefix = " ".join(prefix_parts)
            comment_lines.append(f"{prefix}：{content}" if prefix else content)
        return comment_lines

    @classmethod
    def build_ai_classification_source_hash(
        cls,
        *,
        title: str,
        description: str,
        comments: list[str] | None = None,
        root_cause: str | None = None,
        solution: str | None = None,
        image_info_text: str = "",
    ) -> str:
        """
        构建 AI 分类防重用来源摘要（全量口径，含评论）。

        状态变更场景使用全量口径：状态切换代表工单进入新的阶段，此时才结合
        最新讨论重新判断；工单停留阶段期间的评论变化不在此口径的消费场景内。
        附件识别文本纳入全量口径（识别文本变化=分类输入变化，触发重分类）。
        :param title: 工单标题
        :param description: 工单描述
        :param comments: 工单评论上下文
        :param root_cause: 当前根因
        :param solution: 当前解决方案
        :param image_info_text: 附件识别文本（空=不参与哈希，保持旧口径）
        :return: 来源内容 SHA256
        """
        comment_text = "\n".join(str(item or "").strip() for item in comments or [] if str(item or "").strip())
        parts = [
            str(title or "").strip(),
            str(description or "").strip(),
            comment_text,
            str(root_cause or "").strip(),
            str(solution or "").strip(),
        ]
        if str(image_info_text or "").strip():
            parts.append(str(image_info_text).strip())
        return SyncUtil.text_sha256("\n\n".join(parts))

    @classmethod
    def build_ai_classification_static_source_hash(
        cls,
        *,
        title: str,
        description: str,
        root_cause: str | None = None,
        solution: str | None = None,
    ) -> str:
        """
        构建 AI 分类防重用来源摘要（静态口径，不含评论）。

        同步场景（bitable_pull/external_sync/remote_pull/manual_create）使用静态口径：
        分类的输入锚点是工单事实（标题、描述、根因、方案），评论区是排查过程的讨论，
        任何一次无关同步都不应因评论变化而重跑分类。
        :param title: 工单标题
        :param description: 工单描述
        :param root_cause: 当前根因
        :param solution: 当前解决方案
        :return: 来源内容 SHA256
        """
        return cls.build_ai_classification_source_hash(
            title=title,
            description=description,
            comments=None,
            root_cause=root_cause,
            solution=solution,
        )

    @classmethod
    def is_status_change_source_type(cls, source_type: str) -> bool:
        """
        判断分类来源是否为状态变更场景（比对口径选择用）。
        :param source_type: 分类来源类型
        :return: 状态变更场景返回 True
        """
        return str(source_type or "").strip().startswith("ticket_status_change")

    @classmethod
    def _get_classification_meta(cls, ticket: Ticket) -> dict[str, Any]:
        """
        读取工单的 AI 分类元数据段。
        :param ticket: 工单对象
        :return: 元数据字典（无则空字典）
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        meta = extra_data.get("ai_classification")
        return meta if isinstance(meta, dict) else {}

    @classmethod
    def get_classification_fail_count(cls, ticket: Ticket) -> int:
        """
        读取最近一次分类失败的连续失败计数。
        :param ticket: 工单对象
        :return: 失败次数（成功过或从未跑过返回 0）
        """
        ai_meta = cls._get_classification_meta(ticket)
        if bool(ai_meta.get("success")):
            return 0
        try:
            return max(int(ai_meta.get("failCount") or 0), 0)
        except (TypeError, ValueError):
            return 0

    @classmethod
    def record_classification_failure(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        source_type: str,
        fail_reason: str,
        current_user_name: str,
    ) -> None:
        """
        记录一次分类失败元数据（failCount 递增），供同步场景失败上限判定使用。

        与成功写入共用同一 ai_classification 键：最近一次结果覆盖之前结果，
        失败后再次成功会整体重写为 success=True 并清零计数。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param source_type: 分类来源类型
        :param fail_reason: 失败原因
        :param current_user_name: 当前用户名
        """
        try:
            fail_count = cls.get_classification_fail_count(ticket) + 1
            next_extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            next_extra_data["ai_classification"] = {
                "success": False,
                "failCount": fail_count,
                "sourceType": source_type,
                "lastFailAt": SyncUtil.now_iso(),
                "lastFailReason": str(fail_reason or "").strip()[:500],
            }
            TicketDao.update_ticket_sync(
                db,
                ticket.ticket_id,
                {
                    "extra_data": next_extra_data,
                    "update_by": str(current_user_name or "").strip() or "system",
                    "update_time": datetime.now(),
                },
            )
            db.commit()
            logger.info(
                f"工单AI分类统计失败已记录: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"fail_count={fail_count}, source_type={source_type}"
            )
        except Exception as exc:
            # 失败记录仅用于上限节流，落库失败不影响主流程的失败返回。
            db.rollback()
            logger.warning(
                f"工单AI分类统计失败记录落库异常: ticket_id={getattr(ticket, 'ticket_id', '-')}, error={exc}"
            )

    @classmethod
    def acquire_classification_run_lock(cls, ticket_id: int) -> tuple[bool, Any]:
        """
        获取同一工单分类执行占坑锁（Redis SET NX EX）。

        仅拦截同一工单的并发分类执行；Redis 异常时按获取成功处理（放行），
        宁可偶发重跑也不因缓存故障卡死分类链路。
        :param ticket_id: 工单ID
        :return: (是否获取成功, Redis客户端或None；获取失败或放行时客户端可能为None)
        """
        try:
            import redis as sync_redis

            from config.env import RedisConfig

            client = sync_redis.Redis(
                host=RedisConfig.redis_host,
                port=RedisConfig.redis_port,
                username=RedisConfig.redis_username or None,
                password=RedisConfig.redis_password or None,
                db=RedisConfig.redis_database,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=3,
            )
            lock_key = f"{cls.RUN_LOCK_KEY_PREFIX}:{ticket_id}"
            acquired = client.set(lock_key, "1", nx=True, ex=cls.RUN_LOCK_TTL_SECONDS)
            if not acquired:
                client.close()
                return False, None
            return True, client
        except Exception as exc:
            logger.warning(f"工单AI分类统计执行占坑获取异常，按放行处理: ticket_id={ticket_id}, error={exc}")
            return True, None

    @classmethod
    def release_classification_run_lock(cls, client: Any, ticket_id: int) -> None:
        """
        释放分类执行占坑锁；客户端为 None（放行路径或获取失败）时静默跳过。
        :param client: Redis客户端
        :param ticket_id: 工单ID
        """
        if client is None:
            return
        try:
            client.delete(f"{cls.RUN_LOCK_KEY_PREFIX}:{ticket_id}")
            client.close()
        except Exception as exc:
            logger.warning(f"工单AI分类统计执行占坑释放异常: ticket_id={ticket_id}, error={exc}")

    @classmethod
    def has_successful_ai_classification(
        cls,
        ticket: Ticket,
        *,
        title: str,
        description: str,
        comments: list[str] | None = None,
    ) -> bool:
        """
        判断工单是否已经基于相同文本完成过 AI 分类统计。

        比对口径：成功记录中存在 staticSourceHash 时按静态口径（不含评论）比对，
        这是同步场景的语义；comments 非空（状态变更场景）时按全量口径比对。
        :param ticket: 工单对象
        :param title: 当前标题
        :param description: 当前描述
        :param comments: 当前评论上下文（状态变更场景传入，同步场景传 None）
        :return: 已成功分类且比对口径内文本未变化时返回 True
        """
        ai_meta = cls._get_classification_meta(ticket)
        if not bool(ai_meta.get("success")):
            return False
        root_cause = str(getattr(ticket, "root_cause", "") or "").strip()
        solution = str(getattr(ticket, "solution", "") or "").strip()
        if comments:
            # 状态变更场景：全量口径（含评论），评论有新讨论即重判。
            source_hash = cls.build_ai_classification_source_hash(
                title=title,
                description=description,
                comments=comments,
                root_cause=root_cause,
                solution=solution,
            )
            return str(ai_meta.get("sourceHash") or "") == source_hash
        static_hash = cls.build_ai_classification_static_source_hash(
            title=title,
            description=description,
            root_cause=root_cause,
            solution=solution,
        )
        stored_static = str(ai_meta.get("staticSourceHash") or "").strip()
        if not stored_static:
            # 存量成功记录无静态哈希：按旧全量哈希比对兜底（评论区为空时两者一致），
            # 不一致则视为内容已变化，重跑后即补齐 staticSourceHash。
            legacy_hash = cls.build_ai_classification_source_hash(
                title=title,
                description=description,
                comments=None,
                root_cause=root_cause,
                solution=solution,
            )
            return str(ai_meta.get("sourceHash") or "") == legacy_hash
        return stored_static == static_hash

    @classmethod
    def has_complete_ticket_classification_fields(cls, ticket: Ticket) -> bool:
        """
        判断工单是否已经具备完整的核心分类统计结果。
        :param ticket: 工单对象
        :return: 核心分类字段均有值时返回 True
        """
        return all(
            [
                str(getattr(ticket, "category_name", "") or "").strip(),
                str(getattr(ticket, "issue_type_id", "") or "").strip(),
                str(getattr(ticket, "issue_type_name", "") or "").strip(),
                str(getattr(ticket, "root_cause_type", "") or "").strip(),
                str(getattr(ticket, "solution_type", "") or "").strip(),
                str(getattr(ticket, "resolution_code", "") or "").strip(),
                str(getattr(ticket, "resolution_name", "") or "").strip(),
                str(getattr(ticket, "problem_pattern_code", "") or "").strip(),
                str(getattr(ticket, "problem_pattern_name", "") or "").strip(),
                getattr(ticket, "is_problem", None) is not None,
            ]
        )

    @classmethod
    def should_run_ai_classification_for_scene(cls, config: dict[str, Any], scene: str) -> bool:
        """
        判断指定入库场景是否启用 AI 分类统计。
        :param config: 同步自动化配置
        :param scene: 场景 external_sync/remote_pull/manual_create/status_change/batch_reclassify
        :return: 是否启用
        """
        ai_config = config.get("aiClassification") if isinstance(config.get("aiClassification"), dict) else {}
        if not bool(ai_config.get("enabled")):
            return False
        normalized_scene = str(scene or "").strip()
        if (
            normalized_scene == "status_change"
            or normalized_scene.startswith("ticket_status_change")
            or "_status_change" in normalized_scene
        ):
            return bool(ai_config.get("runOnStatusChange"))
        if normalized_scene == "external_sync" or normalized_scene.startswith("external_sync"):
            return bool(ai_config.get("runOnExternalSync"))
        if normalized_scene == "remote_pull" or normalized_scene.startswith("remote_pull"):
            return bool(ai_config.get("runOnRemotePull"))
        # manual_create 场景来源包括统一后处理编排（manual_create_auto_category）和
        # 旧手动入库路径（ticket_manual_create_auto_category），两种前缀都需要命中。
        if (
            normalized_scene == "manual_create"
            or normalized_scene.startswith("manual_create")
            or normalized_scene.startswith("ticket_manual_create")
        ):
            return bool(ai_config.get("runOnManualCreate"))
        if normalized_scene == "bitable_pull" or normalized_scene.startswith("bitable_pull"):
            return bool(ai_config.get("runOnBitablePull"))
        if normalized_scene == "snow_pull" or normalized_scene.startswith("snow_pull"):
            return bool(ai_config.get("runOnSnowPull"))
        if normalized_scene == "sg_pull" or normalized_scene.startswith("sg_pull"):
            return bool(ai_config.get("runOnSgPull"))
        if normalized_scene == "batch_reclassify" or normalized_scene.startswith("ticket_batch_reclassify"):
            return True
        return False
