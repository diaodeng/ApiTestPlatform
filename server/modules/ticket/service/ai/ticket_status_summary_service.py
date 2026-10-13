from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent
from modules.ticket.enums.ticket_enums import TicketEventType
from modules.ticket.service.ai.ticket_auto_classification_service import TicketAutoClassificationService
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.collaboration.ticket_comment_core_service import TicketCommentCoreService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from utils.log_util import logger

# 手动批量生成单次上限：一句话总结是逐单调模型的轻量任务，防止误操作批量打爆 Provider 配额。
MAX_BATCH_SIZE = 100
# 按筛选条件批量生成的受理上限：筛选命中的工单数超过该值时拒绝受理，避免无界任务长期占用后台线程。
MAX_QUERY_BATCH_SIZE = 2000


class TicketStatusSummaryService:
    """
    工单状态一句话总结服务。

    面向"给人看"的场景：工单流转到配置的触发状态（默认关闭）后，用轻量 AI 基于
    标题、描述、根因、解决方案和评论生成一句话问题说明，供打开工单时快速了解。
    结果落库到 extra_data.status_summary（当前值）并写入 TicketSnapshot（版本留痕），
    不新增主表字段、不参与统计口径。同时提供手动单条/批量生成能力，手动生成
    可覆盖 Provider/模型/提示词并跳过自动链路总开关。
    """

    @classmethod
    def run_status_change_summary(
        cls,
        query_db: Session,
        *,
        ticket_id: int,
        from_status: str,
        to_status: str,
        current_user: CurrentUserModel | None = None,
    ) -> None:
        """
        状态流转完成后按配置触发一句话总结（自动链路入口，失败不抛出异常）。

        语义与 `_run_status_change_ai_classification` 一致：只在
        `ticket.sync.automation.statusSummaryConfig` 开启状态变更触发且目标状态
        命中配置列表时执行；已生成过且未开启重复生成时跳过。
        :param query_db: 数据库会话。
        :param ticket_id: 工单ID。
        :param from_status: 原状态。
        :param to_status: 目标状态。
        :param current_user: 当前登录用户（同步链路可能为空）。
        :return: 无。
        """
        try:
            config = TicketSyncConfigService.load_sync_config_sync(query_db)
            summary_config = config.get("statusSummaryConfig")
            summary_config = summary_config if isinstance(summary_config, dict) else {}
            if not bool(summary_config.get("enabled")):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结跳过: reason=总开关未开启, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}"
                )
                return
            if not bool(summary_config.get("runOnStatusChange")):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结跳过: reason=状态变更触发未开启, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}"
                )
                return
            trigger_statuses = [
                str(item or "").strip()
                for item in (summary_config.get("statusChangeTriggerStatuses") or [])
                if str(item or "").strip()
            ]
            if str(to_status or "").strip() not in trigger_statuses:
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结跳过: reason=目标状态未命中配置, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}, "
                    f"trigger_statuses={','.join(trigger_statuses) or '-'}"
                )
                return
            ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
            if not ticket:
                logger.info(f"工单[{ticket_id}]状态变更AI总结跳过: reason=工单不存在")
                return
            if not cls._should_regenerate(query_db, ticket, summary_config):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结跳过: reason=已有总结且未开启重复生成, "
                    f"to_status={to_status or '-'}"
                )
                return
            _, meta = cls.generate_summary(
                query_db,
                ticket=ticket,
                trigger_status=to_status,
                current_user=current_user,
                source_type="ticket_status_change_auto_summary",
                source_ref=f"{getattr(ticket, 'ticket_no', '')}:{from_status}->{to_status}",
            )
            if meta.get("skipped"):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结跳过: reason={meta.get('skipReason') or '-'}, "
                    f"to_status={to_status or '-'}"
                )
            elif meta.get("status") == "success":
                logger.info(
                    f"工单[{ticket_id}]状态变更AI总结完成: to_status={to_status or '-'}, "
                    f"summary={str(meta.get('summary_text') or '')[:80]}"
                )
            else:
                logger.warning(
                    f"工单[{ticket_id}]状态变更AI总结失败: to_status={to_status or '-'}, "
                    f"error={meta.get('error') or '-'}"
                )
        except Exception as exc:
            query_db.rollback()
            logger.warning(f"工单[{ticket_id}]状态变更AI总结异常: from_status={from_status or '-'}, "
                           f"to_status={to_status or '-'}, error={exc}")

    @classmethod
    def _should_regenerate(cls, query_db: Session, ticket: Ticket, summary_config: dict[str, Any]) -> bool:
        """
        判断已有总结时是否允许重复生成（自动链路）。

        内容变化判断：已有总结且带输入指纹时，与当前内容指纹一致则跳过
        （内容没变不重复总结）；无指纹的历史记录视为内容未知，仍按
        regenerateOnReTrigger 决定是否重新生成，生成后自然补上指纹。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param summary_config: 状态总结配置段
        :return: 是否允许生成
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        existing_summary = str(extra_data.get("status_summary") or "").strip()
        if not existing_summary:
            return True
        if not bool(summary_config.get("regenerateOnReTrigger", True)):
            return False
        stored_fingerprint = cls._stored_summary_fingerprint(extra_data)
        if not stored_fingerprint:
            return True
        prompt_code = str(summary_config.get("promptCode") or "").strip()
        current_fingerprint = cls.build_summary_fingerprint(ticket=ticket, prompt_code=prompt_code)
        return current_fingerprint != stored_fingerprint

    @staticmethod
    def _stored_summary_fingerprint(extra_data: dict[str, Any]) -> str:
        """
        读取已落库的总结输入指纹。
        :param extra_data: 工单扩展字段
        :return: 指纹字符串；历史记录无指纹时返回空串
        """
        meta = extra_data.get("status_summary_meta") if isinstance(extra_data.get("status_summary_meta"), dict) else {}
        return str(meta.get("sourceFingerprint") or "").strip()

    @classmethod
    def build_summary_fingerprint(cls, *, ticket: Ticket, prompt_code: str) -> str:
        """
        构建总结输入指纹：标题+描述+根因+方案+评论+提示词编码的 SHA256。

        指纹口径与模型输入一致（评论由调用方在生成前组装后传入）；
        提示词编码参与指纹——提示词换了，即使原文没变也应重新总结。
        :param ticket: 工单对象
        :param prompt_code: 本次使用的提示词编码
        :return: SHA256 十六进制指纹
        """
        return cls.build_summary_fingerprint_from_parts(
            title=str(getattr(ticket, "title", "") or ""),
            description=str(getattr(ticket, "description", "") or ""),
            root_cause=str(getattr(ticket, "root_cause", "") or ""),
            solution=str(getattr(ticket, "solution", "") or ""),
            prompt_code=prompt_code,
            comments=[],
        )

    @classmethod
    def build_summary_fingerprint_from_parts(
        cls,
        *,
        title: str,
        description: str,
        root_cause: str,
        solution: str,
        prompt_code: str,
        comments: list[str],
    ) -> str:
        """
        按输入分片构建总结指纹（生成链路与复用判断共用的唯一口径）。
        :param title: 工单标题
        :param description: 工单描述
        :param root_cause: 根因
        :param solution: 解决方案
        :param prompt_code: 提示词编码
        :param comments: 评论上下文行（已拼好前缀）
        :return: SHA256 十六进制指纹
        """
        import hashlib

        fingerprint_source = "\n\x1f\n".join(
            [
                str(prompt_code or "").strip(),
                str(title or "").strip(),
                str(description or "").strip(),
                str(root_cause or "").strip(),
                str(solution or "").strip(),
                "\n".join(str(item or "").strip() for item in comments),
            ]
        )
        return hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()

    @classmethod
    def find_reusable_summary(
        cls,
        query_db: Session,
        *,
        ticket: Ticket,
        prompt_code: str,
    ) -> str:
        """
        判断工单已有总结是否可直接复用：指纹一致且有效即返回总结文本。

        覆盖用户明确的三个例外：之前生成失败（extra_data 无成功总结落库）、
        从未生成过、内容已变化——三者指纹都无法命中，均会继续走真实生成。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param prompt_code: 本次使用的提示词编码
        :return: 可复用的总结文本；不可复用返回空串
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        existing_summary = str(extra_data.get("status_summary") or "").strip()
        if not existing_summary:
            return ""
        stored_fingerprint = cls._stored_summary_fingerprint(extra_data)
        if not stored_fingerprint:
            return ""
        comments = TicketAutoClassificationService.build_ticket_comment_context(
            query_db, ticket_id=int(getattr(ticket, "ticket_id", 0) or 0), limit=30
        )
        current_fingerprint = cls.build_summary_fingerprint_from_parts(
            title=str(getattr(ticket, "title", "") or ""),
            description=str(getattr(ticket, "description", "") or ""),
            root_cause=str(getattr(ticket, "root_cause", "") or ""),
            solution=str(getattr(ticket, "solution", "") or ""),
            prompt_code=prompt_code,
            comments=comments,
        )
        if current_fingerprint != stored_fingerprint:
            return ""
        return existing_summary

    @classmethod
    def generate_summary(
        cls,
        query_db: Session,
        *,
        ticket: Ticket,
        trigger_status: str = "",
        current_user: CurrentUserModel | None = None,
        source_type: str = "ticket_manual_summary",
        source_ref: str | None = None,
        override_provider_code: str | None = None,
        override_model_name: str | None = None,
        override_prompt_code: str | None = None,
        skip_enabled_check: bool = False,
        force: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        """
        生成一句话总结并落库（extra_data + 快照 + 消息流），提交事务。

        实现过程：
        1. 组装评论上下文（最近 30 条，含时间与人员前缀）；
        2. 非强制时先做指纹复用判断：已有总结且输入未变化直接返回，
           不调模型、不写快照/消息/事件（meta 标记 reused）；
        3. 调用轻量 AI 生成总结文本；
        4. 成功时写 extra_data.status_summary / status_summary_meta（含输入指纹），
           并创建 TicketSnapshot(source_type=status_summary) 留版本；
        5. 写入工单事件供时间线追溯，提交事务。

        :param query_db: 数据库会话。
        :param ticket: 工单对象。
        :param trigger_status: 触发状态。
        :param current_user: 当前登录用户。
        :param source_type: 来源类型（自动/手动链路不同）。
        :param source_ref: 来源引用。
        :param override_provider_code: 手动覆盖 Provider。
        :param override_model_name: 手动覆盖模型。
        :param override_prompt_code: 手动覆盖提示词。
        :param skip_enabled_check: 手动生成时跳过总开关。
        :param force: 强制覆盖；True 时跳过指纹复用判断无条件重新生成。
        :return: (总结文本, 元信息)。
        """
        config = TicketSyncConfigService.load_sync_config_sync(query_db)
        summary_config = config.get("statusSummaryConfig")
        summary_config = summary_config if isinstance(summary_config, dict) else {}
        effective_prompt_code = str(override_prompt_code or "").strip() or str(
            summary_config.get("promptCode") or ""
        ).strip()
        comments = TicketAutoClassificationService.build_ticket_comment_context(
            query_db, ticket_id=int(getattr(ticket, "ticket_id", 0) or 0), limit=30
        )
        if not force:
            reusable = cls.find_reusable_summary(
                query_db, ticket=ticket, prompt_code=effective_prompt_code
            )
            if reusable:
                logger.info(
                    f"工单[{getattr(ticket, 'ticket_id', '')}]状态总结指纹一致，复用已有总结: "
                    f"summary={reusable[:60]}"
                )
                return reusable, {
                    "provider_code": "",
                    "prompt_code": effective_prompt_code,
                    "summary_text": reusable,
                    "reused": True,
                    "status": "reused",
                }
        summary_text, meta = TicketLightAiService.summarize_ticket_status(
            query_db,
            ticket=ticket,
            comments=comments,
            trigger_status=str(trigger_status or ""),
            source_type=source_type,
            source_id=int(getattr(ticket, "ticket_id", 0) or 0),
            source_ref=str(source_ref or getattr(ticket, "ticket_no", "") or ""),
            current_user_name=cls._user_name(current_user),
            override_provider_code=override_provider_code,
            override_model_name=override_model_name,
            override_prompt_code=override_prompt_code,
            skip_enabled_check=skip_enabled_check,
        )
        if not summary_text:
            return "", meta

        now = datetime.now()
        ticket_id = int(getattr(ticket, "ticket_id", 0) or 0)
        summary_meta = {
            "summaryText": summary_text,
            "triggerStatus": str(trigger_status or ""),
            "providerCode": meta.get("provider_code") or "",
            "promptCode": meta.get("prompt_code") or "",
            "generatedBy": cls._user_name(current_user) or "system",
            "generatedAt": now.strftime("%Y-%m-%d %H:%M:%S"),
            "sourceType": source_type,
            "sourceFingerprint": cls.build_summary_fingerprint_from_parts(
                title=str(getattr(ticket, "title", "") or ""),
                description=str(getattr(ticket, "description", "") or ""),
                root_cause=str(getattr(ticket, "root_cause", "") or ""),
                solution=str(getattr(ticket, "solution", "") or ""),
                prompt_code=str(meta.get("prompt_code") or effective_prompt_code),
                comments=comments,
            ),
        }
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        extra_data["status_summary"] = summary_text
        extra_data["status_summary_meta"] = summary_meta
        TicketDao.update_ticket_sync(
            query_db,
            ticket_id,
            {"extra_data": extra_data, "update_by": cls._user_name(current_user) or "system", "update_time": now},
        )
        cls._create_summary_snapshot(query_db, ticket, summary_text, summary_meta, current_user)
        TicketDao.add_event_sync(
            query_db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.TICKET_UPDATED.value,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user) or "system",
                content=f"AI状态总结: {summary_text}",
                event_data={
                    "action": "status_summary_generated",
                    "triggerStatus": str(trigger_status or ""),
                    "sourceType": source_type,
                    "providerCode": summary_meta.get("providerCode") or "",
                    "promptCode": summary_meta.get("promptCode") or "",
                },
                create_time=now,
            ),
        )
        TicketCommentCoreService.add_message(
            query_db,
            ticket_id=ticket_id,
            role="system",
            message_type="status_summary",
            content=f"AI状态总结：{summary_text}",
            created_by_name=cls._user_name(current_user) or "system",
            create_time=now,
        )
        query_db.commit()
        return summary_text, meta

    @classmethod
    def _create_summary_snapshot(
        cls,
        query_db: Session,
        ticket: Ticket,
        summary_text: str,
        summary_meta: dict[str, Any],
        current_user: CurrentUserModel | None,
    ) -> None:
        """
        写入一句话总结快照，与 AI 分析快照同表不同来源，便于版本留痕。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param summary_text: 总结文本
        :param summary_meta: 总结元信息
        :param current_user: 当前登录用户
        :return: 无
        """
        from modules.ticket.entity.do.ticket_do import TicketSnapshot

        now = datetime.now()
        version = TicketDao.get_next_snapshot_version_sync(query_db, int(getattr(ticket, "ticket_id", 0) or 0))
        TicketDao.add_snapshot_sync(
            query_db,
            TicketSnapshot(
                ticket_id=int(getattr(ticket, "ticket_id", 0) or 0),
                version=version,
                summary=summary_text,
                source_type="status_summary",
                structured_data={
                    "triggerStatus": summary_meta.get("triggerStatus") or "",
                    "providerCode": summary_meta.get("providerCode") or "",
                    "promptCode": summary_meta.get("promptCode") or "",
                    "sourceType": summary_meta.get("sourceType") or "",
                },
                created_by_id=cls._user_id(current_user),
                created_by_name=cls._user_name(current_user) or "system",
                create_time=now,
            ),
        )

    @classmethod
    async def generate_for_tickets(
        cls,
        query_db: AsyncSession,
        ticket_ids: list[int],
        current_user: CurrentUserModel,
        *,
        trigger_status: str = "",
        override_provider_code: str | None = None,
        override_model_name: str | None = None,
        override_prompt_code: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        手动批量生成一句话总结（异步入口，controller 专用）。

        逐单走独立同步会话执行，单张工单失败不影响其余工单；
        每张工单的结果在摘要中列出，便于前端逐条展示。
        非强制时按输入指纹复用：内容未变化的已有总结直接记 reused，
        不调模型不写快照/消息/事件。
        :param query_db: 异步数据库会话（仅用于批量校验查询）。
        :param ticket_ids: 工单ID列表（BIGINT，前端以字符串传递）。
        :param current_user: 当前登录用户。
        :param trigger_status: 触发状态，手动链路一般取工单当前状态。
        :param override_provider_code: 覆盖 Provider 编码。
        :param override_model_name: 覆盖模型名称。
        :param override_prompt_code: 覆盖提示词编码。
        :param force: 强制覆盖；True 时无视指纹无条件重新生成。
        :return: 操作摘要。
        """
        from config.database import SessionLocal

        normalized_ids = cls._normalize_ticket_ids(ticket_ids)
        if not normalized_ids:
            return {"isSuccess": False, "message": "未提供有效的工单ID"}
        if len(normalized_ids) > MAX_BATCH_SIZE:
            return {
                "isSuccess": False,
                "message": f"单次生成工单数量不能超过 {MAX_BATCH_SIZE}，请分批操作",
            }
        tickets = await TicketDao.get_tickets_by_ids_async(query_db, normalized_ids)
        if not tickets:
            return {"isSuccess": False, "message": "工单不存在或已删除"}

        success_items: list[dict[str, Any]] = []
        reused_items: list[dict[str, Any]] = []
        failed_items: list[dict[str, Any]] = []
        for ticket_row in tickets:
            ticket_id = int(ticket_row.ticket_id)
            try:
                # 逐单独立同步会话：模型调用与落库在会话内完成，失败回滚单张工单
                with SessionLocal() as work_db:
                    ticket = TicketDao.get_ticket_by_id_sync(work_db, ticket_id)
                    if not ticket:
                        failed_items.append({"ticketId": str(ticket_id), "message": "工单不存在"})
                        continue
                    trigger = str(
                        trigger_status or getattr(ticket, "status", "") or ""
                    ).strip()
                    summary_text, meta = cls.generate_summary(
                        work_db,
                        ticket=ticket,
                        trigger_status=trigger,
                        current_user=current_user,
                        source_type="ticket_manual_summary",
                        source_ref=str(getattr(ticket, "ticket_no", "") or ""),
                        override_provider_code=override_provider_code,
                        override_model_name=override_model_name,
                        override_prompt_code=override_prompt_code,
                        skip_enabled_check=True,
                        force=force,
                    )
                    if meta.get("reused"):
                        reused_items.append(
                            {
                                "ticketId": str(ticket_id),
                                "ticketNo": str(getattr(ticket, "ticket_no", "") or ""),
                            }
                        )
                    elif summary_text:
                        success_items.append(
                            {
                                "ticketId": str(ticket_id),
                                "ticketNo": str(getattr(ticket, "ticket_no", "") or ""),
                                "summaryText": summary_text,
                            }
                        )
                    else:
                        failed_items.append(
                            {
                                "ticketId": str(ticket_id),
                                "ticketNo": str(getattr(ticket, "ticket_no", "") or ""),
                                "message": str(meta.get("error") or meta.get("skipReason") or "生成失败"),
                            }
                        )
            except Exception as exc:
                logger.warning(f"工单[{ticket_id}]手动生成状态总结失败: error={exc}")
                failed_items.append({"ticketId": str(ticket_id), "message": str(exc)})
        reused_text = f"，内容未变化复用 {len(reused_items)} 张" if reused_items else ""
        message = f"生成完成：新生成 {len(success_items)} 张{reused_text}，失败 {len(failed_items)} 张"
        return {
            "isSuccess": True,
            "message": message,
            "successCount": len(success_items),
            "reusedCount": len(reused_items),
            "failedCount": len(failed_items),
            "successItems": success_items,
            "reusedItems": reused_items,
            "failedItems": failed_items,
        }

    @classmethod
    async def generate_by_query(
        cls,
        query_db: AsyncSession,
        query,
        current_user: CurrentUserModel,
        *,
        override_provider_code: str | None = None,
        override_model_name: str | None = None,
        override_prompt_code: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """
        按列表筛选条件批量生成一句话总结（受理模式，后台执行）。

        实现过程：
        1. 复用导出链路的筛选查询构建方法解析当前筛选条件（不分页）；
        2. 校验命中工单数量上限后受理任务：Celery 可用走 Celery，否则降级
           本地后台线程（与外部同步延后处理同一降级模式）；
        3. 受理即返回，前端轮询列表刷新查看生成进度。
        非强制时后台执行按指纹复用，内容未变化的工单不重复调模型。

        :param query_db: 异步数据库会话（仅用于筛选解析与数量校验）。
        :param query: 当前列表筛选条件（TicketQueryModel）。
        :param current_user: 当前登录用户。
        :param override_provider_code: 覆盖 Provider 编码。
        :param override_model_name: 覆盖模型名称。
        :param override_prompt_code: 覆盖提示词编码。
        :param force: 强制覆盖；True 时后台执行无视指纹全部重新生成。
        :return: 受理结果摘要（matchedCount/dispatchMode）。
        """
        from modules.ticket.service.core.ticket_service import TicketService

        export_query = query.model_copy(update={"page_num": 1, "page_size": 1, "is_page": True})
        export_query = await TicketService._build_ticket_list_filter_query(query_db, export_query)
        result = await TicketDao.get_ticket_list(query_db, export_query)
        rows = cls._extract_ticket_rows(result)
        # 命中数取分页 total（筛选范围全量），不受受理页 page_size=1 影响
        total = int(getattr(result, "total", 0) or 0)
        matched_count = total if total else len(rows)
        if matched_count == 0:
            return {"isSuccess": False, "message": "当前筛选条件没有命中的工单"}
        if matched_count > MAX_QUERY_BATCH_SIZE:
            return {
                "isSuccess": False,
                "message": (
                    f"当前筛选命中 {matched_count} 张工单，超过单次受理上限 "
                    f"{MAX_QUERY_BATCH_SIZE}，请缩小筛选范围后重试"
                ),
            }
        if total and total > len(rows):
            # 受理请求只取 1 行确认命中；全量 ID 交给后台任务按同一筛选条件自行查询，
            # 避免受理请求一次性拉取上千行数据。
            task_mode = "query"
            task_ids: list[str] = []
            # 模型字段别名为 camelCase 且未开启按名填充，必须按别名导出，
            # 否则二次构造时 module_codes 等蛇形≠驼峰的字段会被静默丢弃。
            task_query = query.model_dump(by_alias=True)
        else:
            task_mode = "ids"
            task_ids = [str(item.get("ticketId")) for item in rows if item.get("ticketId")]
            task_query = {}
        user_payload = current_user.model_dump()
        task_payload = {
            "ticketIds": task_ids,
            "providerCode": str(override_provider_code or ""),
            "modelName": str(override_model_name or ""),
            "promptCode": str(override_prompt_code or ""),
            "force": bool(force),
            "mode": task_mode,
            "query": task_query,
        }
        dispatch_mode = cls.dispatch_summary_batch_task(task_payload, user_payload)
        logger.info(
            f"按筛选批量生成状态总结已受理: matched={matched_count}, mode={task_mode}, "
            f"force={bool(force)}, dispatch_mode={dispatch_mode}"
        )
        mode_text = "Celery后台任务" if dispatch_mode == "celery" else "本地后台任务"
        reuse_text = "（内容未变化的工单将自动跳过）" if not force else "（强制覆盖全部工单）"
        return {
            "isSuccess": True,
            "message": (
                f"已受理，共 {matched_count} 张工单，将在后台逐张生成（{mode_text}）{reuse_text}，"
                f"生成结果可在列表或详情中查看"
            ),
            "matchedCount": matched_count,
            "dispatchMode": dispatch_mode,
            "force": bool(force),
        }

    @staticmethod
    def _extract_ticket_rows(result: Any) -> list[dict[str, Any]]:
        """
        从查询结果中提取工单行（兼容 PageResponseModel / 列表 / 字典三种形态）。

        DAO 分页查询返回 PageResponseModel（pydantic 模型），直接按 dict/list
        处理会把行全部滤掉导致"没有命中"误报，须先取 .rows 属性。
        :param result: DAO 查询结果
        :return: 工单字典列表
        """
        if result is None:
            return []
        if hasattr(result, "rows"):
            rows = result.rows or []
        elif isinstance(result, list):
            rows = result
        elif isinstance(result, dict):
            rows = result.get("rows") or []
        else:
            logger.warning(f"状态总结受理: DAO 返回了不支持的结果类型 {type(result).__name__}")
            return []
        return [row for row in rows if isinstance(row, dict)]

    @classmethod
    def dispatch_summary_batch_task(
        cls,
        task_payload: dict[str, Any],
        current_user_payload: dict[str, Any],
    ) -> str:
        """
        分发批量生成后台任务：Celery 可用优先投递，否则降级本地后台线程。

        与外部同步延后处理使用同一可用性判断；本地降级用守护线程执行，
        避免阻塞受理请求的事件循环。
        :param task_payload: 任务载荷（ticketIds + 覆盖配置）。
        :param current_user_payload: 当前用户载荷字典。
        :return: 分发模式（celery/background）。
        """
        try:
            from config.celery_app import celery_app
            from module_task.celery_contract import CELERY_TICKET_STATUS_SUMMARY_BATCH_TASK

            async_result = celery_app.send_task(
                CELERY_TICKET_STATUS_SUMMARY_BATCH_TASK,
                args=[task_payload, current_user_payload],
            )
            task_id = str(getattr(async_result, "id", "") or "").strip()
            logger.info(
                f"状态总结批量任务已投递Celery: count={len(task_payload.get('ticketIds') or [])}, "
                f"celery_task_id={task_id or '-'}"
            )
            return "celery"
        except Exception as exc:
            logger.warning(f"状态总结批量任务投递Celery失败，降级本地后台线程: error={exc}")
        import threading

        thread = threading.Thread(
            target=cls.run_summary_batch_task,
            args=(task_payload, current_user_payload),
            name="ticket-status-summary-batch",
            daemon=True,
        )
        thread.start()
        return "background"

    @classmethod
    def _resolve_ticket_ids_by_query(cls, db: Session, task_query: dict[str, Any]) -> list[int]:
        """
        按受理时的筛选条件同步查询全量工单ID（后台任务专用，上限受 MAX_QUERY_BATCH_SIZE 约束）。

        筛选解析在同步会话上完成：统计枚举筛选的编码/显示名兼容展开逻辑简单
        复刻 `_build_ticket_list_filter_query`（该方法为 async 版本，后台任务
        不能跨事件循环调用）。
        :param db: 同步数据库会话（由调用方传入并负责关闭）。
        :param task_query: 受理时前端的筛选条件字典（camelCase）。
        :return: 工单ID列表。
        """
        from modules.ticket.entity.vo.ticket_vo import TicketQueryModel
        from modules.ticket.service.core.ticket_service import TicketService, _normalize_text_list
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

        try:
            query = TicketQueryModel(**task_query)
        except Exception as exc:
            logger.warning(f"状态总结批量任务筛选条件解析失败，跳过: error={exc}")
            return []
        # 统计枚举筛选兼容展开：与列表链路的异步构建方法保持同一语义
        if any(
            _normalize_text_list(value)
            for value in (query.root_cause_types, query.root_cause_type, query.solution_types, query.solution_type)
        ):
            try:
                stat_config = TicketSyncConfigService.get_ticket_stat_classification_options_sync(db)
                query = query.model_copy(
                    update={
                        "root_cause_types": TicketService._expand_stat_filter_values(
                            query.root_cause_types, stat_config.get("rootCauseTypes") or []
                        ),
                        "root_cause_type": TicketService._expand_stat_filter_values(
                            query.root_cause_type, stat_config.get("rootCauseTypes") or []
                        ),
                        "solution_types": TicketService._expand_stat_filter_values(
                            query.solution_types, stat_config.get("solutionTypes") or []
                        ),
                        "solution_type": TicketService._expand_stat_filter_values(
                            query.solution_type, stat_config.get("solutionTypes") or []
                        ),
                    }
                )
            except Exception as exc:
                logger.warning(f"状态总结批量任务统计枚举筛选展开失败，按原值查询: error={exc}")
        query = query.model_copy(update={"page_num": 1, "page_size": MAX_QUERY_BATCH_SIZE + 1, "is_page": True})
        result = TicketDao.get_ticket_list_sync(db, query)
        rows = cls._extract_ticket_rows(result)
        total = int(getattr(result, "total", 0) or 0)
        if total > MAX_QUERY_BATCH_SIZE:
            logger.warning(
                f"状态总结批量任务命中 {total} 张超过上限 {MAX_QUERY_BATCH_SIZE}，截断处理前 {MAX_QUERY_BATCH_SIZE} 张"
            )
        ids = []
        for row in rows:
            try:
                value = int(row.get("ticketId") or 0)
            except (TypeError, ValueError):
                continue
            if value > 0:
                ids.append(value)
        return ids[:MAX_QUERY_BATCH_SIZE]

    @classmethod
    def run_summary_batch_task(
        cls,
        task_payload: dict[str, Any],
        current_user_payload: dict[str, Any] | None,
    ) -> None:
        """
        执行按筛选批量生成任务（Celery 任务与本地后台线程共用入口）。

        逐单独立会话生成，与 generate_for_tickets 的单张隔离语义一致；
        只汇总日志不逐单返回，进度通过列表/详情数据体现。
        :param task_payload: 任务载荷。
        :param current_user_payload: 当前用户载荷字典。
        :return: 无。
        """
        from config.database import SessionLocal

        raw_ids = task_payload.get("ticketIds") or []
        task_query = task_payload.get("query")
        ticket_ids: list[int] = []
        if not raw_ids and isinstance(task_query, dict) and task_query:
            # query 模式：大范围受理时只传筛选条件，后台按同一条件自行查询全量 ID
            with SessionLocal() as query_db:
                ticket_ids = cls._resolve_ticket_ids_by_query(query_db, task_query)
        else:
            ticket_ids = cls._normalize_ticket_ids(raw_ids)
        if not ticket_ids:
            logger.warning("状态总结批量任务未包含有效工单ID，跳过")
            return
        from modules.ticket.service.sync.ticket_sync_post_process_service import TicketSyncPostProcessService

        current_user = CurrentUserModel.model_validate(
            TicketSyncPostProcessService.normalize_current_user_payload(current_user_payload)
        )
        force = bool(task_payload.get("force"))
        success_count = 0
        reused_count = 0
        failed_count = 0
        for ticket_id in ticket_ids:
            try:
                with SessionLocal() as work_db:
                    ticket = TicketDao.get_ticket_by_id_sync(work_db, ticket_id)
                    if not ticket:
                        failed_count += 1
                        continue
                    summary_text, _meta = cls.generate_summary(
                        work_db,
                        ticket=ticket,
                        trigger_status=str(getattr(ticket, "status", "") or ""),
                        current_user=current_user,
                        source_type="ticket_manual_summary_batch",
                        source_ref=str(getattr(ticket, "ticket_no", "") or ""),
                        override_provider_code=str(task_payload.get("providerCode") or "") or None,
                        override_model_name=str(task_payload.get("modelName") or "") or None,
                        override_prompt_code=str(task_payload.get("promptCode") or "") or None,
                        skip_enabled_check=True,
                        force=force,
                    )
                    if _meta.get("reused"):
                        reused_count += 1
                    elif summary_text:
                        success_count += 1
                    else:
                        failed_count += 1
            except Exception as exc:
                failed_count += 1
                logger.warning(f"状态总结批量任务工单[{ticket_id}]生成失败: error={exc}")
        logger.info(
            f"状态总结批量任务执行完成: total={len(ticket_ids)}, success={success_count}, "
            f"reused={reused_count}, failed={failed_count}, force={force}"
        )

    @classmethod
    def get_status_summary_sync(cls, query_db: Session, ticket_id: int) -> dict[str, Any] | None:
        """
        读取工单当前一句话总结及元信息。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 总结信息字典；未生成时返回 None
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return None
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        summary_text = str(extra_data.get("status_summary") or "").strip()
        if not summary_text:
            return None
        meta = extra_data.get("status_summary_meta") if isinstance(extra_data.get("status_summary_meta"), dict) else {}
        return {
            "ticketId": str(ticket_id),
            "summaryText": summary_text,
            "triggerStatus": str(meta.get("triggerStatus") or ""),
            "providerCode": str(meta.get("providerCode") or ""),
            "promptCode": str(meta.get("promptCode") or ""),
            "generatedBy": str(meta.get("generatedBy") or ""),
            "generatedAt": str(meta.get("generatedAt") or ""),
            "sourceType": str(meta.get("sourceType") or ""),
        }

    @staticmethod
    def _normalize_ticket_ids(ticket_ids: list[int | str]) -> list[int]:
        """
        归一化工单ID列表：去空、去重、转整数。
        :param ticket_ids: 原始ID列表
        :return: 整数ID列表
        """
        normalized: list[int] = []
        for item in ticket_ids or []:
            try:
                value = int(str(item).strip())
            except (TypeError, ValueError):
                continue
            if value > 0 and value not in normalized:
                normalized.append(value)
        return normalized

    @staticmethod
    def _user_id(current_user: CurrentUserModel | None) -> int | None:
        """
        提取当前用户ID，自动链路无用户上下文时返回 None。
        """
        return getattr(current_user, "user_id", None) if current_user else None

    @staticmethod
    def _user_name(current_user: CurrentUserModel | None) -> str:
        """
        提取当前用户名，自动链路无用户上下文时返回空串。
        """
        return str(getattr(current_user, "user_name", "") or "") if current_user else ""

    @classmethod
    def is_auto_summary_triggered_for_sync(
        cls,
        config: dict[str, Any],
        *,
        previous_status: str,
        current_status: str,
    ) -> tuple[bool, str]:
        """
        同步链路判断状态变化是否命中一句话总结触发条件。

        与 `resolve_ai_classification_scene_for_sync_status` 同构：外部推送/拉取
        改变工单状态时，同步后处理链路调用本方法决定是否生成总结。
        :param config: 同步自动化配置。
        :param previous_status: 变更前状态。
        :param current_status: 变更后状态。
        :return: (是否触发, 原因说明)。
        """
        summary_config = config.get("statusSummaryConfig")
        summary_config = summary_config if isinstance(summary_config, dict) else {}
        old_status = str(previous_status or "").strip()
        new_status = str(current_status or "").strip()
        if not bool(summary_config.get("enabled")) or not bool(summary_config.get("runOnStatusChange")):
            return False, "状态总结未开启状态变更触发"
        trigger_statuses = [
            str(item or "").strip()
            for item in (summary_config.get("statusChangeTriggerStatuses") or [])
            if str(item or "").strip()
        ]
        if old_status and new_status and old_status != new_status and new_status in trigger_statuses:
            return True, f"status_changed:{old_status}->{new_status}"
        return False, "目标状态未命中配置"
