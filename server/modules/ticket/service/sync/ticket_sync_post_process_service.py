"""
工单外部同步延后后处理服务。

负责外部同步入库后的异步任务投递、Celery/本地后台运行入口，以及 AI 提取、
翻译、自动分类、自动化、向量刷新和发布状态收敛。
"""
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from config.database import SessionLocal
from context.request_context import get_current_trace_id, trace_context
from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.service.ai.ticket_auto_classification_service import TicketAutoClassificationService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_image_recognition_service import TicketImageRecognitionService
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.sync.ticket_automation_scope_service import TicketAutomationScopeService
from modules.ticket.service.sync.ticket_sync_ai_field_service import TicketSyncAiFieldService
from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_common_util import user_name as _user_name
from modules.ticket.util.ticket_dispatch_dedup_util import (
    extract_sync_payload_snapshot_hash,
    try_acquire_dispatch_dedup,
)
from modules.ticket.util.ticket_store_resolution_util import TicketStoreResolutionUtil
from utils.log_util import logger


class TicketSyncPostProcessService:
    """外部同步延后后处理任务编排。"""

    CELERY_DISPATCH_MODE = "celery"
    BACKGROUND_DISPATCH_MODE = "background"

    @classmethod
    def build_system_current_user(cls) -> CurrentUserModel:
        """
        构造后台任务使用的系统用户上下文。
        :return: 包含空权限、空角色和 system 用户信息的当前用户模型。
        """
        return CurrentUserModel.model_validate(cls.build_system_current_user_payload())

    @classmethod
    def build_system_current_user_payload(cls) -> dict[str, Any]:
        """
        构造可跨 Celery 序列化的系统用户载荷。
        :return: 满足 CurrentUserModel 校验要求的用户字典。
        """
        return {
            "permissions": [],
            "roles": [],
            "user": {"userId": 0, "userName": "system", "nickName": "system"},
        }

    @classmethod
    def normalize_current_user_payload(cls, current_user_payload: dict[str, Any] | None) -> dict[str, Any]:
        """
        归一化延后后处理任务的当前用户载荷。
        :param current_user_payload: Celery 或本地后台任务传入的当前用户字典。
        :return: 补齐 permissions、roles 和 user 后的当前用户字典。
        """
        payload = dict(current_user_payload or {})
        payload.setdefault("permissions", [])
        payload.setdefault("roles", [])
        user_payload = payload.get("user")
        if isinstance(user_payload, dict):
            payload["user"] = {
                "userId": user_payload.get("userId", user_payload.get("user_id")),
                "userName": user_payload.get("userName", user_payload.get("user_name")),
                "nickName": user_payload.get("nickName", user_payload.get("nick_name")),
            }
        else:
            payload["user"] = cls.build_system_current_user_payload()["user"]
        return payload

    @classmethod
    def dispatch_deferred_sync_post_process_task(
        cls,
        sync_payload: dict[str, Any],
        current_user_payload: dict[str, Any],
        sync_scene: str = "external_sync",
        trace_id: str | None = None,
        force_status_sync: bool = False,
    ) -> dict[str, Any]:
        """
        分发外部工单延后后处理任务。
        :param sync_payload: 外部同步入参字典。
        :param current_user_payload: 当前用户字典。
        :param sync_scene: 同步触发场景。
        :param trace_id: 日志追踪ID，用于串联入库请求与延后后处理。
        :param force_status_sync: 强制状态同步（任务参数 forceStatusSync）：跳过投递去重占坑，
            保证强制轮的后处理（含状态列回写）必定执行（订正/修复场景用）。
        :return: 分发结果摘要。
        """
        ticket_no = str(sync_payload.get("ticketNo") or sync_payload.get("ticket_no") or "").strip()
        resolved_trace_id = str(trace_id or "").strip() or get_current_trace_id(default="")
        # 投递层幂等：短 TTL 占坑拦截同工单同场景同快照的重复投递（如拉取锁竞态导致的双批次并发）。
        # 占坑异常按放行处理；重复投递直接返回摘要，不再发送 Celery 任务。
        # 强制状态同步轮绕过占坑（同快照重跑是订正场景的预期行为，去重会吞掉本次回写）。
        snapshot_hash = extract_sync_payload_snapshot_hash(sync_payload)
        if not force_status_sync and not try_acquire_dispatch_dedup(ticket_no, sync_scene, snapshot_hash):
            logger.info(
                f"外部工单延后后处理重复投递已跳过: ticket_no={ticket_no or '-'}, "
                f"sync_scene={sync_scene}, snapshot_hash={snapshot_hash or '-'}, "
                f"reason=短窗口内同键投递已占坑"
            )
            return {
                "mode": cls.CELERY_DISPATCH_MODE,
                "celeryAvailable": True,
                "skipped": True,
                "skipReason": "duplicate_dispatch",
                "ticketNo": ticket_no or None,
            }
        if not cls.is_celery_worker_available():
            return {
                "mode": cls.BACKGROUND_DISPATCH_MODE,
                "celeryAvailable": False,
                "reason": "celery_worker_unavailable",
                "ticketNo": ticket_no or None,
            }
        try:
            from config.celery_app import celery_app
            from module_task.celery_contract import CELERY_TICKET_SYNC_DEFERRED_POST_PROCESS_TASK

            async_result = celery_app.send_task(
                CELERY_TICKET_SYNC_DEFERRED_POST_PROCESS_TASK,
                args=[sync_payload, current_user_payload, sync_scene, resolved_trace_id],
            )
            task_id = str(getattr(async_result, "id", "") or "").strip()
            logger.info(
                f"外部工单延后后处理已投递Celery: ticket_no={ticket_no or '-'}, "
                f"sync_scene={sync_scene}, celery_task_id={task_id or '-'}"
            )
            return {
                "mode": cls.CELERY_DISPATCH_MODE,
                "celeryAvailable": True,
                "taskName": CELERY_TICKET_SYNC_DEFERRED_POST_PROCESS_TASK,
                "taskId": task_id or None,
                "ticketNo": ticket_no or None,
            }
        except Exception as exc:
            logger.warning(
                f"外部工单延后后处理投递Celery失败，降级本地后台任务: "
                f"ticket_no={ticket_no or '-'}, sync_scene={sync_scene}, error={exc}"
            )
            return {
                "mode": cls.BACKGROUND_DISPATCH_MODE,
                "celeryAvailable": False,
                "reason": f"celery_dispatch_failed:{exc}",
                "ticketNo": ticket_no or None,
            }

    @classmethod
    def is_celery_worker_available(cls) -> bool:
        """
        判断 Celery Worker 当前是否可用（基于 inspect.ping）。
        :return: Worker 可用返回 True，否则返回 False。
        """
        try:
            from config.celery_app import celery_app

            inspector = celery_app.control.inspect(timeout=1.0)
            ping_result = inspector.ping() if inspector else {}
            return bool(ping_result)
        except Exception as exc:
            logger.warning(f"检测Celery可用性失败，降级本地后台任务: error={exc}")
            return False

    @classmethod
    def run_deferred_sync_post_process(
        cls,
        sync_payload: dict[str, Any],
        current_user_payload: dict[str, Any],
        sync_scene: str = "external_sync",
        trace_id: str | None = None,
    ) -> None:
        """
        执行外部工单同步的延后后处理任务（AI、自动化、群推送）。
        :param sync_payload: 外部同步入参字典。
        :param current_user_payload: 当前用户字典。
        :param sync_scene: 同步触发场景。
        :param trace_id: 日志追踪ID，用于本地后台任务日志串联。
        :return: 无。
        """
        if trace_id:
            with trace_context(trace_id):
                cls.run_deferred_sync_post_process(sync_payload, current_user_payload, sync_scene)
            return

        query_db = SessionLocal()
        try:
            sync_object = TicketExternalSyncUpsertModel.model_validate(sync_payload)
            current_user = CurrentUserModel.model_validate(cls.normalize_current_user_payload(current_user_payload))
            cls.execute_deferred_sync_post_process(query_db, sync_object, current_user, sync_scene)
        except Exception as exc:
            logger.warning(
                f"外部工单同步延后后处理异常: "
                f"ticket_no={sync_payload.get('ticketNo') or sync_payload.get('ticket_no')}, error={exc}"
            )
        finally:
            query_db.close()

    @classmethod
    def execute_deferred_sync_post_process(
        cls,
        db: Session,
        sync_object: TicketExternalSyncUpsertModel,
        current_user: CurrentUserModel,
        sync_scene: str,
    ) -> None:
        """
        处理外部同步入库后的重任务，避免阻塞主入库链路。
        :param db: 数据库会话。
        :param sync_object: 外部同步入参。
        :param current_user: 当前用户。
        :param sync_scene: 同步触发场景。
        :return: 无。
        """
        ticket = TicketDao.get_ticket_by_no_sync(db, sync_object.ticket_no)
        if not ticket:
            logger.warning(f"外部工单同步延后后处理跳过: 未找到工单 ticket_no={sync_object.ticket_no}")
            return
        config = TicketSyncConfigService.load_sync_config_sync(db)
        automation = sync_object.automation
        update_data: dict[str, Any] = {}
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        existing_title = str(ticket.title or "").strip()
        incoming_title = str(sync_object.title or "").strip()
        meta = TicketSyncPayloadService.build_meta(extra_data)
        cached_extract_state = (
            extra_data.get("ai_sync_extract")
            if isinstance(extra_data.get("ai_sync_extract"), dict)
            else {}
        )
        # 映射快照作为提取指纹的优先口径：只有业务键白名单参与哈希，
        # bitable 元数据噪声（更新时间/Last Modiied By 等）不再触发重复提取。
        mapping_snapshot = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else None
        )
        scope_decision = TicketAutomationScopeService.evaluate_ticket(db, config, ticket)
        scope_allowed = scope_decision.eligible
        extra_data = TicketAutomationScopeService.attach_audit_data(extra_data, scope_decision)
        # 门店级联提取需要从 extra_data 读工单ID以读取图片识别缓存；
        # 临时注入（不入库，extra_data 本身是本次处理的 dict 快照）。
        extra_data.setdefault("ticketId", ticket.ticket_id)
        detected = TicketSyncAutomationService.detect_fields(
            db,
            sync_object,
            config,
            apply_external_mappings=sync_scene != "remote_pull",
        )
        logger.info(
            f"外部工单同步延后处理自动化范围判定: ticket_no={sync_object.ticket_no}, scene={sync_scene}, "
            f"eligible={scope_allowed}, module_id={scope_decision.module_id}, "
            f"module_name={scope_decision.module_name!r}, matched_by={scope_decision.matched_by}, "
            f"matched_value={scope_decision.matched_value!r}, reason={scope_decision.reason}"
        )
        ai_extract_result: dict[str, Any] = {}
        ai_extract_meta: dict[str, Any] = {"skipped": True}
        ai_extract_apply_meta: dict[str, Any] = {"updated": False}

        if not scope_allowed:
            logger.info(
                f"外部工单同步延后处理跳过统一提取与标题AI: ticket_no={sync_object.ticket_no}, "
                f"reason={scope_decision.reason}"
            )
        else:
            try:
                # 附件识别文本注入（一期）：同步桥接独立异步会话执行识别，
                # 识别文本纳入统一提取 source_hash 口径（识别文本变化自然触发重提取）。
                # injectIntoSyncExtract 开关在桥接内消费：关闭时返回空串（注入段不产生）。
                ticket_image_info_text = TicketImageRecognitionService.resolve_ticket_image_info_sync(
                    ticket_id=ticket.ticket_id,
                    ticket_extra_data=extra_data,
                    inject_key="injectIntoSyncExtract",
                )
                ai_extract_result, ai_extract_meta = TicketLightAiService.extract_ticket_sync_fields(
                    db,
                    title=incoming_title or existing_title,
                    description=str(sync_object.description or "").strip(),
                    raw_payload=sync_object.raw_payload if isinstance(sync_object.raw_payload, dict) else {},
                    source_type=f"{sync_scene}_sync_extract",
                    source_id=ticket.ticket_id,
                    source_ref=sync_object.ticket_no,
                    current_user_name=_user_name(current_user),
                    sync_scene=sync_scene,
                    cached_extract_state=cached_extract_state,
                    mapping_snapshot=mapping_snapshot,
                    image_info_text=ticket_image_info_text,
                    source_fields={
                        "projectName": sync_object.project_name or sync_object.merchant_name,
                        "moduleName": sync_object.module_name,
                        "sourceStoreCode": TicketStoreResolutionUtil.resolve_source_store_code(
                            raw_payload=sync_object.raw_payload,
                            extra_data=sync_object.extra_data,
                            log_pull_config=sync_object.log_pull_config,
                        ),
                    },
                )
                sync_object, ai_extract_apply_meta = TicketSyncAiFieldService.apply_extract_to_sync_object(
                    sync_object,
                    ai_extract_result,
                )
                # AI 回填后重新识别，避免延后自动化继续使用旧快照。
                detected = TicketSyncAutomationService.detect_fields(
                    db,
                    sync_object,
                    config,
                    apply_external_mappings=sync_scene != "remote_pull",
                )
                ai_extract_title = str((ai_extract_result or {}).get("title") or "").strip()
                if not incoming_title and not existing_title and ai_extract_title:
                    update_data["title"] = ai_extract_title
                    extra_data["title_summary"] = {"mode": "ai_extract", "title": ai_extract_title}
                # AI 回填后重建日志拉取提示快照，把提取出的门店、POS/SCO 和日期同步到
                # extra_data.log_pull_hints，供详情页手动拉日志弹窗回填使用。
                refreshed_hints = TicketSyncPayloadService.refresh_log_pull_hints(
                    extra_data=extra_data,
                    sync_object=sync_object,
                    detected=detected,
                    incoming_project_value=TicketSyncFieldMappingService.has_incoming_project_value(
                        sync_object, detected
                    ),
                )
                if refreshed_hints:
                    extra_data["log_pull_hints"] = refreshed_hints
            except Exception as exc:
                logger.warning(f"外部工单同步延后统一提取失败: ticket_no={sync_object.ticket_no}, error={exc}")
                ai_extract_result = {}
                ai_extract_meta = {"skipped": True, "error": str(exc)}
                ai_extract_apply_meta = {"updated": False}


        try:
            if not scope_allowed and not incoming_title and not existing_title and "title" not in update_data:
                update_data["title"] = str(sync_object.description or "").strip()[:100] or sync_object.ticket_no
                extra_data["title_summary"] = {
                    "mode": "fallback",
                    "fallback_title": update_data["title"],
                    "reason": scope_decision.reason,
                }
            elif not incoming_title and not existing_title and "title" not in update_data:
                resolved_title, title_meta = cls.resolve_sync_title(
                    db,
                    sync_object=sync_object,
                    ticket_id=ticket.ticket_id,
                    current_user=current_user,
                )
                if resolved_title and resolved_title != str(ticket.title or "").strip():
                    update_data["title"] = resolved_title
                if title_meta and title_meta.get("mode") != "raw":
                    extra_data["title_summary"] = title_meta
        except Exception as exc:
            logger.warning(f"外部工单同步延后标题处理失败: ticket_no={sync_object.ticket_no}, error={exc}")

        try:
            translation_enabled = TicketLightAiService.is_translation_enabled(db)
            translate_config = config.get("translateConfig") if isinstance(config.get("translateConfig"), dict) else {}
            sync_translate_enabled = cls._resolve_translate_enabled_for_scene(
                sync_scene=sync_scene,
                automation=automation,
                config=config,
                translate_config=translate_config,
            )
            translation_already_succeeded = cls.has_successful_ai_translation(
                ticket,
                source_description=sync_object.description,
            )
            should_translate = (
                scope_allowed and translation_enabled and sync_translate_enabled and not translation_already_succeeded
            )
            if translation_already_succeeded:
                logger.info(f"外部工单同步延后翻译跳过：已有历史翻译结果, ticket_no={sync_object.ticket_no}")
            translated_description, translation_meta, origin_description = cls.translate_sync_description(
                db,
                title=str(update_data.get("title") or ticket.title or ""),
                description=sync_object.description,
                ticket_id=ticket.ticket_id,
                ticket_no=sync_object.ticket_no,
                current_user=current_user,
                enabled=should_translate,
            )
            # 口径约定（2026-10-03 起）：description 只存原始内容，译文仅写入
            # extra_data.ai_translation，不再把"原文+【AI翻译】+译文"拼接进 description，
            # origin_description 停写。双语索引文本由向量化链路按 extra_data 自建，
            # 外部回写也不会再覆盖掉译文。
            if should_translate and origin_description and str(translation_meta.get("translated_text") or "").strip():
                extra_data["ai_translation"] = str(translation_meta.get("translated_text") or "").strip()
                extra_data["ai_translation_source_hash"] = SyncUtil.text_sha256(origin_description)
                if translation_meta.get("provider_code"):
                    extra_data["ai_translation_provider_code"] = translation_meta.get("provider_code")
                if translation_meta.get("prompt_code"):
                    extra_data["ai_translation_prompt_code"] = translation_meta.get("prompt_code")
        except Exception as exc:
            logger.warning(f"外部工单同步延后翻译处理失败: ticket_no={sync_object.ticket_no}, error={exc}")

        if isinstance(ai_extract_meta, dict):
            if not bool(ai_extract_meta.get("skipped")) or str(ai_extract_meta.get("error") or "").strip():
                extra_data = cls.attach_sync_ai_extract_meta(
                    extra_data,
                    extract_result=ai_extract_result,
                    extract_meta=ai_extract_meta,
                    applied_meta=ai_extract_apply_meta,
                )

        if update_data or extra_data != (ticket.extra_data or {}):
            update_data["update_by"] = _user_name(current_user)
            update_data["update_time"] = datetime.now()
            ticket = cls._merge_update_ticket_extra_data(
                db,
                ticket=ticket,
                update_data=update_data,
                pending_extra_data=extra_data,
                ticket_no=sync_object.ticket_no,
            )
        try:
            ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
            meta = TicketSyncPayloadService.build_meta(ticket.extra_data if isinstance(ticket.extra_data, dict) else {})
            previous_status = str(meta.get("sourceStatusBefore") or "").strip()
            source_type, enabled_by_scene, force_reclassify, classify_reason = (
                cls.resolve_ai_classification_scene_for_sync_status(
                    config,
                    sync_scene=sync_scene,
                    previous_status=previous_status,
                    current_status=str(ticket.status or "").strip(),
                )
            )
            if not scope_allowed:
                logger.info(
                    f"外部工单同步延后自动分类跳过: ticket_no={sync_object.ticket_no}, "
                    f"reason={scope_decision.reason}"
                )
            else:
                logger.info(
                    f"外部工单同步延后自动分类场景: ticket_no={sync_object.ticket_no}, "
                    f"source_type={source_type}, enabled_by_scene={enabled_by_scene}, "
                    f"force_reclassify={force_reclassify}, reason={classify_reason}"
                )
                TicketAutoClassificationService.run_auto_ticket_ai_classification(
                    db,
                    ticket=ticket,
                    title=str(update_data.get("title") or ticket.title or "").strip(),
                    description=str(
                        update_data.get("description")
                        or sync_object.description
                        or ticket.description
                        or ""
                    ).strip(),
                    current_user_name=_user_name(current_user),
                    source_type=source_type,
                    source_ref=sync_object.ticket_no,
                    force_reclassify=force_reclassify,
                    enabled_by_scene=enabled_by_scene,
                )
            cls._run_sync_status_summary(
                db,
                ticket=ticket,
                config=config,
                previous_status=previous_status,
                sync_scene=sync_scene,
                ticket_no=sync_object.ticket_no,
                current_user=current_user,
            )
        except Exception as exc:
            logger.warning(f"外部工单同步延后自动分类失败: ticket_no={sync_object.ticket_no}, error={exc}")

        should_run_automation = cls._resolve_automation_enabled_for_scene(
            sync_scene=sync_scene,
            automation=automation,
            config=config,
        )
        if should_run_automation and scope_allowed:
            try:
                TicketSyncAutomationService.run_sync_automation(
                    db,
                    ticket.ticket_id,
                    sync_object,
                    detected,
                    current_user,
                    sync_scene=sync_scene,
                )
            except Exception as exc:
                logger.warning(f"外部工单同步延后自动化失败: ticket_no={sync_object.ticket_no}, error={exc}")
        elif should_run_automation:
            logger.info(
                f"外部工单同步延后自动化跳过: ticket_no={sync_object.ticket_no}, reason={scope_decision.reason}"
            )
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
        if not scope_allowed:
            logger.info(
                f"外部工单同步延后向量刷新跳过: ticket_no={sync_object.ticket_no}, "
                f"reason={scope_decision.reason}"
            )
        else:
            try:
                # 2026-12-05 补齐 snow_pull 场景映射：此前 SN 工单落入 externalSync 兜底，
                # 而 similarity.config 的 sceneTriggers.externalSync=false 时全部被跳过
                #（阿里云 291 次/日"跳过工单场景向量刷新"实锤），改按独立 snowPull 键判定。
                vector_scene_map = {
                    "remote_pull": "remotePull",
                    "bitable_pull": "bitablePull",
                    "external_sync": "externalSync",
                    "manual_create": "manualCreate",
                    "snow_pull": "snowPull",
                    "sg_pull": "sgPull",
                }
                vector_scene = vector_scene_map.get(sync_scene, "externalSync")
                TicketEmbeddingService.vectorize_ticket_for_scene(db, ticket, vector_scene)
                db.commit()
            except Exception as exc:
                db.rollback()
                logger.warning(
                    f"外部工单同步延后向量刷新失败: ticket_no={sync_object.ticket_no}, "
                    f"scene={sync_scene}, error={exc}"
                )
                ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
        try:
            TicketSyncGroupPushService.finalize_publish_state_after_post_process(
                db,
                ticket=ticket,
                sync_scene=sync_scene,
                update_by=_user_name(current_user),
            )
        except Exception as exc:
            logger.warning(
                f"外部工单同步延后发布状态收敛失败: ticket_no={sync_object.ticket_no}, "
                f"scene={sync_scene}, error={exc}"
            )
        # SN/SG 同步回写多维表格（snow_pull/sg_pull 场景门控；开关关闭时子服务内部直接跳过）：
        # 延后后处理只在快照哈希变化时派发，满足"全部同步变更单"触发口径；失败仅告警不重试
        if sync_scene in ("snow_pull", "sg_pull"):
            try:
                from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
                    TicketSnowBitableWritebackService,
                )

                TicketSnowBitableWritebackService.writeback_for_ticket(db, ticket, sync_scene=sync_scene)
            except Exception as exc:
                logger.warning(
                    f"回写多维表格调度失败(不影响主链路): ticket_no={sync_object.ticket_no}, error={exc}"
                )

    @classmethod
    def _merge_update_ticket_extra_data(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        update_data: dict[str, Any],
        pending_extra_data: dict[str, Any],
        ticket_no: str,
    ) -> Ticket:
        """
        延后后处理落库：行锁重读短事务合并 extra_data，修复 1020 行版本冲突。

        实现过程：
        1. 落库前先 rollback 清场：本方法前面同会话经历了 AI 提取、AI 翻译等秒级~分钟级
           外部调用（审计记录走独立 SessionLocal，主会话无未提交写入），期间并发方
           （AI 分析 worker 回写、SN 拉取等）提交同一行后，MariaDB RR 下直接 UPDATE
           会报 1020 Record has changed（行版本冲突）；
        2. rollback 后按主键 with_for_update 锁定并刷新为最新行，基于锁内最新 extra_data
           做键级合并（本轮各链路只覆盖自己写入的键：_ai_extract、log_pull_config 内层键、
           ai_translation 系列等由 pending_extra_data 携带，其余键保留并发方最新值，
           不整包覆盖 external_field_mapping 等并发块），update_data 中的标量字段
           （title 等）仍按原值写入；
        3. 短事务立即 commit 切断长事务；锁外偶发 1020/1213 冲突时 rollback 后重试一次，
           仍失败只告警——本轮回填（门店/翻译/提取元数据）丢失可由下轮同步自愈。

        :param db: 数据库会话。
        :param ticket: 处理过程中的工单对象（可能含旧快照）。
        :param update_data: 标量更新字段（不含 extra_data）。
        :param pending_extra_data: 本轮各链路累计的 extra_data 结果。
        :param ticket_no: 工单号（日志用）。
        :return: 落库后的最新工单对象；失败时返回重读快照或原对象。
        """
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                # 清掉旧读快照事务；锁定并刷新为最新行（.populate_existing 保证对象字段为库内现值）
                db.rollback()
                latest_ticket = TicketDao.get_ticket_for_update_sync(db, ticket.ticket_id)
                if latest_ticket is None:
                    logger.warning(f"外部工单同步延后更新跳过已不存在工单: ticket_no={ticket_no}")
                    return ticket
                latest_extra_data = (
                    latest_ticket.extra_data if isinstance(latest_ticket.extra_data, dict) else {}
                )
                # 键级合并：pending 中新增/变更的键覆盖，其余键保留库内并发最新值
                merged_extra_data = {
                    **dict(latest_extra_data),
                    **{key: value for key, value in pending_extra_data.items() if latest_extra_data.get(key) != value},
                }
                update_data["extra_data"] = merged_extra_data
                latest_ticket.extra_data = merged_extra_data
                for field, value in update_data.items():
                    if field == "extra_data":
                        continue
                    if hasattr(latest_ticket, field):
                        setattr(latest_ticket, field, value)
                # ORM 实体需要 flag_modified 标记 JSON 列变更；非 ORM 对象（测试替身）跳过
                if hasattr(latest_ticket, "_sa_instance_state"):
                    from sqlalchemy.orm.attributes import flag_modified

                    flag_modified(latest_ticket, "extra_data")
                db.add(latest_ticket)
                db.commit()
                return TicketDao.get_ticket_by_id_sync(db, latest_ticket.ticket_id) or latest_ticket
            except Exception as exc:
                last_error = exc
                # 事务已坏必须回滚清场，否则后续环节全部 PendingRollbackError
                try:
                    db.rollback()
                except Exception:
                    pass
                if attempt == 0 and cls._is_row_version_conflict(exc):
                    logger.warning(
                        f"外部工单同步延后更新撞行版本冲突重试: ticket_no={ticket_no}, attempt=1, error={exc}"
                    )
                    continue
        logger.warning(f"外部工单同步延后更新工单失败: ticket_no={ticket_no}, error={last_error}")
        try:
            return TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id) or ticket
        except Exception:
            db.rollback()
            return ticket

    @staticmethod
    def _is_row_version_conflict(exc: Exception) -> bool:
        """识别 MariaDB 1020 行版本冲突与 1213 死锁（重试一次，多次失败属持续并发）。"""
        text = str(exc)
        return "(1020," in text or "(1213," in text

    @classmethod
    def resolve_sync_title(
        cls,
        db: Session,
        *,
        sync_object: TicketExternalSyncUpsertModel,
        ticket_id: int | None,
        current_user: CurrentUserModel,
    ) -> tuple[str, dict[str, Any]]:
        """
        解析外部同步工单标题：优先原始标题，其次轻量AI总结，最后回退描述截断。
        :param db: 数据库会话。
        :param sync_object: 外部同步模型。
        :param ticket_id: 工单ID。
        :param current_user: 当前用户。
        :return: (最终标题, 标题元信息)。
        """
        raw_title = str(sync_object.title or "").strip()
        if raw_title:
            return raw_title, {"mode": "raw", "title": raw_title}
        description = str(sync_object.description or "").strip()
        if not description:
            return sync_object.ticket_no, {"mode": "fallback", "fallback_reason": "description_empty"}
        ai_title, title_meta = TicketLightAiService.summarize_ticket_title(
            db,
            description=description,
            source_type="ticket",
            source_id=ticket_id,
            source_ref=sync_object.ticket_no,
            current_user_name=_user_name(current_user),
        )
        normalized_ai_title = str(ai_title or "").strip()
        if normalized_ai_title:
            return normalized_ai_title, {**title_meta, "mode": "ai"}
        fallback_title = description[:100]
        return fallback_title, {**title_meta, "mode": "fallback", "fallback_title": fallback_title}

    @classmethod
    def should_skip_ai_analysis_for_update_with_title(
        cls,
        *,
        ticket: Ticket | None,
        incoming_title: str,
        meta: dict[str, Any] | None = None,
    ) -> bool:
        """
        判断是否因“更新且已带标题”跳过 AI 分析类任务。
        :param ticket: 当前工单对象。
        :param incoming_title: 本次入参标题。
        :param meta: 可选同步元数据，用于补充判断是否更新场景。
        :return: 是否跳过。
        """
        if not ticket:
            return False
        if not str(incoming_title or "").strip():
            return False
        revision = SyncUtil.safe_int((meta or {}).get("revision"))
        if revision is None:
            return True
        return revision > 1

    @classmethod
    def attach_sync_ai_extract_meta(

        cls,
        extra_data: dict[str, Any],
        *,
        extract_result: dict[str, Any] | None,
        extract_meta: dict[str, Any] | None,
        applied_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        将统一提取执行信息写入 extra_data。
        :param extra_data: 工单扩展字段。
        :param extract_result: 提取结果。
        :param extract_meta: 提取元信息。
        :param applied_meta: 回填摘要。
        :return: 更新后的扩展字段。
        """
        payload = dict(extra_data or {})
        if not isinstance(extract_meta, dict):
            return payload
        payload["ai_sync_extract"] = {
            "executedAt": SyncUtil.now_iso(),
            "result": extract_result if isinstance(extract_result, dict) else {},
            "meta": extract_meta,
            "applied": applied_meta if isinstance(applied_meta, dict) else {},
        }
        return payload

    @classmethod
    def translate_sync_description(
        cls,
        db: Session,
        *,
        title: str,
        description: str,
        ticket_id: int | None,
        ticket_no: str,
        current_user: CurrentUserModel,
        enabled: bool,
    ) -> tuple[str, dict[str, Any], str]:
        """
        按配置翻译外部同步描述。
        :param db: 数据库会话。
        :param title: 工单标题。
        :param description: 原始描述。
        :param ticket_id: 工单ID。
        :param ticket_no: 工单号。
        :param current_user: 当前用户。
        :param enabled: 是否允许翻译。
        :return: (落库描述, 翻译元信息, 原文描述)。
        """
        origin_description = str(description or "").strip()
        if not origin_description:
            return "", {"translated_text": "", "skipped": True}, ""
        if not enabled:
            return origin_description, {"translated_text": "", "skipped": True}, origin_description
        translated_description, translation_meta = TicketLightAiService.translate_ticket_description(
            db,
            title=title,
            content=origin_description,
            source_type="ticket",
            source_id=ticket_id,
            source_ref=ticket_no,
            current_user_name=_user_name(current_user),
        )
        if translation_meta.get("skipped") or not str(translation_meta.get("translated_text") or "").strip():
            return origin_description, {**translation_meta, "skipped": True}, origin_description
        return translated_description, translation_meta, origin_description

    @classmethod
    def has_successful_ai_translation(cls, ticket: Ticket | None, source_description: str | None = None) -> bool:
        """
        判断工单是否已有成功的 AI 翻译结果。
        查重唯一依据是 ai_translation_source_hash（翻译成功时必写）；
        无哈希的存量译文视为不可判定，按未翻译处理（会重翻一次并补齐哈希）。
        :param ticket: 工单对象。
        :param source_description: 本次待翻译原文。
        :return: 是否已存在翻译结果。
        """
        if not ticket or not isinstance(ticket.extra_data, dict):
            return False
        extra_data = ticket.extra_data
        translated_text = str(extra_data.get("ai_translation") or "").strip()
        if not translated_text:
            return False
        normalized_source = str(source_description or "").strip()
        if not normalized_source:
            return True
        stored_source_hash = str(extra_data.get("ai_translation_source_hash") or "").strip()
        if not stored_source_hash:
            return False
        return stored_source_hash == SyncUtil.text_sha256(normalized_source)

    @classmethod
    def _run_sync_status_summary(
        cls,
        db: Session,
        *,
        ticket,
        config: dict[str, Any],
        previous_status: str,
        sync_scene: str,
        ticket_no: str,
        current_user,
    ) -> None:
        """
        同步链路状态变化后按配置触发一句话总结。

        外部推送/拉取把工单状态改到触发状态时，与 AI 分类同点触发；
        失败仅记录日志，不阻断同步后处理主链。
        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param config: 同步自动化配置。
        :param previous_status: 变更前状态。
        :param sync_scene: 同步场景。
        :param ticket_no: 业务工单号。
        :param current_user: 当前用户上下文。
        :return: 无。
        """
        from modules.ticket.service.ai.ticket_status_summary_service import TicketStatusSummaryService

        try:
            triggered, reason = TicketStatusSummaryService.is_auto_summary_triggered_for_sync(
                config,
                previous_status=str(previous_status or ""),
                current_status=str(getattr(ticket, "status", "") or ""),
            )
            if not triggered:
                logger.info(
                    f"外部工单同步状态总结跳过: ticket_no={ticket_no or '-'}, "
                    f"sync_scene={sync_scene}, reason={reason}"
                )
                return
            TicketStatusSummaryService.generate_summary(
                db,
                ticket=ticket,
                trigger_status=str(getattr(ticket, "status", "") or ""),
                current_user=current_user,
                source_type=f"{sync_scene}_status_change_auto_summary",
                source_ref=ticket_no,
            )
            logger.info(f"外部工单同步状态总结完成: ticket_no={ticket_no or '-'}, sync_scene={sync_scene}")
        except Exception as exc:
            logger.warning(f"外部工单同步状态总结失败: ticket_no={ticket_no or '-'}, error={exc}")

    @classmethod
    def resolve_ai_classification_scene_for_sync_status(
        cls,
        config: dict[str, Any],
        *,
        sync_scene: str,
        previous_status: str,
        current_status: str,
    ) -> tuple[str, bool, bool, str]:
        """
        解析同步入库后应使用的 AI 分类场景。
        :param config: 同步自动化配置。
        :param sync_scene: 原始入库场景。
        :param previous_status: 入库前状态。
        :param current_status: 入库后状态。
        :return: (source_type, enabled_by_scene, force_reclassify, reason)。
        """
        ai_config = config.get("aiClassification") if isinstance(config.get("aiClassification"), dict) else {}
        old_status = str(previous_status or "").strip()
        new_status = str(current_status or "").strip()
        trigger_statuses = [
            str(item or "").strip()
            for item in (ai_config.get("statusChangeTriggerStatuses") or [])
            if str(item or "").strip()
        ]
        if (
            old_status
            and new_status
            and old_status != new_status
            and bool(ai_config.get("runOnStatusChange"))
            and new_status in trigger_statuses
        ):
            return (
                f"{sync_scene}_status_change_auto_category",
                True,
                bool(ai_config.get("statusChangeForceReclassify")),
                f"status_changed:{old_status}->{new_status}",
            )
        return (
            f"{sync_scene}_auto_category",
            TicketAutoClassificationService.should_run_ai_classification_for_scene(config, sync_scene),
            False,
            "sync_scene",
        )

    @classmethod
    def _resolve_translate_enabled_for_scene(
        cls,
        *,
        sync_scene: str,
        automation: Any,
        config: dict[str, Any],
        translate_config: dict[str, Any],
    ) -> bool:
        """
        判断当前场景是否需要执行翻译。
        优先级: 任务级 automation.auto_translate > translateConfig 场景开关。
        """
        if automation is not None:
            return bool(automation.auto_translate)
        scene_map = {
            "external_sync": "translateOnExternalSync",
            "remote_pull": "translateOnRemotePull",
            "bitable_pull": "translateOnBitablePull",
            "manual_create": "translateOnManualCreate",
            "snow_pull": "translateOnSnowPull",
            "sg_pull": "translateOnSgPull",
        }
        config_key = scene_map.get(sync_scene)
        if config_key:
            return bool(translate_config.get(config_key, False))
        return False

    @classmethod
    def _resolve_automation_enabled_for_scene(
        cls,
        *,
        sync_scene: str,
        automation: Any,
        config: dict[str, Any],
    ) -> bool:
        """
        判断当前场景是否需要执行自动化（识别/日志拉取/AI分析）。
        优先级: 任务级 automation > automationConfig 场景开关。
        """
        if automation is not None:
            return bool(
                automation.auto_identify
                or automation.auto_log_pull
                or automation.auto_ai_analysis
            )
        auto_config = config.get("automationConfig") if isinstance(config.get("automationConfig"), dict) else {}
        scene_prefix = {
            "external_sync": "ExternalSync",
            "remote_pull": "RemotePull",
            "bitable_pull": "BitablePull",
            "manual_create": "ManualCreate",
            "snow_pull": "SnowPull",
            "sg_pull": "SgPull",
        }.get(sync_scene, "")
        if scene_prefix:
            return bool(
                auto_config.get(f"autoIdentifyOn{scene_prefix}")
                or auto_config.get(f"autoLogPullOn{scene_prefix}")
                or auto_config.get(f"autoAiAnalysisOn{scene_prefix}")
            )
        return False
