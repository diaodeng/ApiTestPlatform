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
        判断已有总结时是否允许重复生成。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param summary_config: 状态总结配置段
        :return: 是否允许生成
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        existing_summary = str(extra_data.get("status_summary") or "").strip()
        if not existing_summary:
            return True
        return bool(summary_config.get("regenerateOnReTrigger", True))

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
    ) -> tuple[str, dict[str, Any]]:
        """
        生成一句话总结并落库（extra_data + 快照 + 消息流），提交事务。

        实现过程：
        1. 组装评论上下文（最近 30 条，含时间与人员前缀）；
        2. 调用轻量 AI 生成总结文本；
        3. 成功时写 extra_data.status_summary / status_summary_meta，
           并创建 TicketSnapshot(source_type=status_summary) 留版本；
        4. 写入工单事件供时间线追溯，提交事务。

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
        :return: (总结文本, 元信息)。
        """
        comments = TicketAutoClassificationService.build_ticket_comment_context(
            query_db, ticket_id=int(getattr(ticket, "ticket_id", 0) or 0), limit=30
        )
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
    ) -> dict[str, Any]:
        """
        手动批量生成一句话总结（异步入口，controller 专用）。

        逐单走独立同步会话执行，单张工单失败不影响其余工单；
        每张工单的结果在摘要中列出，便于前端逐条展示。
        :param query_db: 异步数据库会话（仅用于批量校验查询）。
        :param ticket_ids: 工单ID列表（BIGINT，前端以字符串传递）。
        :param current_user: 当前登录用户。
        :param trigger_status: 触发状态，手动链路一般取工单当前状态。
        :param override_provider_code: 覆盖 Provider 编码。
        :param override_model_name: 覆盖模型名称。
        :param override_prompt_code: 覆盖提示词编码。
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
                    )
                    if summary_text:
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
        message = f"生成完成：成功 {len(success_items)} 张，失败 {len(failed_items)} 张"
        return {
            "isSuccess": True,
            "message": message,
            "successCount": len(success_items),
            "failedCount": len(failed_items),
            "successItems": success_items,
            "failedItems": failed_items,
        }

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
