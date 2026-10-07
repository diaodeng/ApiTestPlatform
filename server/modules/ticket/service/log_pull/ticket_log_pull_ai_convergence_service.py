"""日志拉取失败后的自动 AI 排队标记收敛服务。

背景：自动化链路（run_sync_automation）创建日志拉取成功时，会把工单
`sync_state.automation.steps.ai_analysis` 标记为 queued（via=log_pull_auto_ai，
等待日志拉取成功后由拉取链路提交 AI 任务）；但自动 AI 只在拉取成功后才真正创建
任务，拉取失败路径此前不做任何收敛，导致该步骤永久停在 queued，
`TicketSyncGroupPushService.resolve_ai_pending_state` 一直判定"AI 处理中"：
发布状态卡在 processing_ai，内网 pending 拉取与自动群推送被无限期阻塞
（实证工单 INC00002088727：2026-10-07 日志拉取轮询外部平台超时后全程卡死）。

本服务在拉取记录到达失败终态后被调用，先校验记录确为 failed/exception 终态，
再按四重前置条件收敛，任何条件不满足直接跳过，确保不会误伤并行的其他拉取/AI 流程：
1. 失败记录本身 pull_source=automation 且 command_content._automation.autoAiEnabled=true
   （手动拉取记录没有自动化快照，失败时天然不收敛）；
2. 工单 ai_analysis 步骤处于 queued 且 detail.via=log_pull_auto_ai
   （只收敛"等这条拉取完成再提交 AI"的排队标记，已提交/已终态的一律不碰）；
3. 工单无活动 AI 任务（created/running）——自动拉取已成功并触发 AI 时不收敛；
4. 工单无其他进行中的自动化拉取记录（同参数决策矩阵可能并存多条记录，
   任一条失败不收敛，等最后一条终态再判定）。

收敛动作：log_pull 步骤置 failed（修复其永久卡 submitted）、ai_analysis 步骤置
failed（注明日志拉取失败，自动 AI 未触发）、发布状态从 processing_ai 恢复 ready。
不取消任何进行中的拉取记录，也不触发无日志 AI（保持可手动分析）。
"""
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.enums.ticket_enums import TicketLogPullStatus
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from modules.ticket.util.sync_state_util import SyncStateUtil
from utils.log_util import logger


class TicketLogPullAiConvergenceService:
    """日志拉取失败后收敛自动化 ai_analysis 排队标记与同步发布状态。"""

    # 视为"仍在进行中"的日志拉取记录状态，收敛前置条件 4 使用。
    ACTIVE_STATUSES = [
        TicketLogPullStatus.CREATED.value,
        TicketLogPullStatus.SUBMITTING.value,
        TicketLogPullStatus.POLLING.value,
        TicketLogPullStatus.DOWNLOADING.value,
        TicketLogPullStatus.PROCESSING.value,
    ]

    @staticmethod
    def _extract_automation_snapshot(record: TicketLogPullRecord) -> dict[str, Any]:
        """
        读取日志拉取记录命令内容里的自动化快照。

        command_content 是 JSON 列（ORM 读取为 dict），异常容错兜底返回空字典。

        :param record: 日志拉取记录 ORM 对象。
        :return: 自动化快照字典（无则空字典）。
        """
        content = record.command_content if isinstance(record.command_content, dict) else {}
        snapshot = content.get("_automation")
        return dict(snapshot) if isinstance(snapshot, dict) else {}

    @classmethod
    def converge_after_pull_failure(
        cls,
        db: Session,
        record: TicketLogPullRecord,
        *,
        failure_desc: str,
    ) -> bool:
        """
        日志拉取记录到达失败终态后，按前置条件收敛自动化排队标记与发布状态。
        记录必须已处于 failed/exception 终态（异常兜底回滚时可能仍在进行中，跳过）。

        :param db: 数据库会话（调用方保证记录本身已是失败/异常终态并已提交）。
        :param record: 失败的日志拉取记录 ORM 对象。
        :param failure_desc: 失败原因描述，写入步骤 error 与事件留痕。
        :return: 是否实际执行了收敛。
        """
        # 前置 0：仅对失败/异常终态的记录收敛（异常兜底若被回滚，记录可能仍在进行中）。
        if str(record.status or "") not in {
            TicketLogPullStatus.FAILED.value,
            TicketLogPullStatus.EXCEPTION.value,
        }:
            return False
        # 前置 1：仅自动化创建且带自动 AI 意图的记录；手动拉取失败不收敛。
        if str(record.pull_source or "").strip() != "automation":
            return False
        snapshot = cls._extract_automation_snapshot(record)
        if not bool(snapshot.get("autoAiEnabled")):
            return False
        ticket_id = record.ticket_id
        if not ticket_id:
            return False

        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if not ticket:
            return False
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        meta = TicketSyncGroupPushService.build_meta(extra_data)
        sync_state = meta.get("sync_state") if isinstance(meta.get("sync_state"), dict) else {}
        automation = sync_state.get("automation") if isinstance(sync_state.get("automation"), dict) else {}
        steps = automation.get("steps") if isinstance(automation.get("steps"), dict) else {}
        ai_step = steps.get("ai_analysis") if isinstance(steps.get("ai_analysis"), dict) else {}

        # 前置 2：只收敛"等日志拉取完成再提交 AI"的排队标记，已提交/已终态不碰。
        if str(ai_step.get("status") or "").strip().lower() != "queued":
            return False
        ai_detail = ai_step.get("detail") if isinstance(ai_step.get("detail"), dict) else {}
        if str(ai_detail.get("via") or "").strip() != "log_pull_auto_ai":
            return False

        # 前置 3：工单无活动 AI 任务（自动拉取成功已触发 AI 时任务为 created/running）。
        latest_task = TicketAiDao.get_latest_task_by_ticket_id_sync(db, ticket_id)
        latest_status = str(getattr(latest_task, "status", "") or "").strip().lower()
        if latest_status in TicketSyncGroupPushService.AI_PENDING_TASK_STATUSES:
            return False

        # 前置 4：无其他进行中的自动化拉取记录（可能随后成功并触发 AI）。
        active_records = TicketLogPullDao.list_active_records_by_ticket_id(
            db,
            ticket_id,
            cls.ACTIVE_STATUSES,
        )
        for other in active_records:
            if other.id == record.id:
                continue
            if str(other.pull_source or "").strip() != "automation":
                continue
            if bool(cls._extract_automation_snapshot(other).get("autoAiEnabled")):
                logger.info(
                    f"日志拉取失败收敛跳过: ticket_id={ticket_id}, record_id={record.id}, "
                    f"reason=存在其他进行中的自动化拉取记录 other_record_id={other.id}"
                )
                return False

        # 收敛动作：先修 log_pull 步骤（此前永久卡 submitted），再收敛 ai_analysis 排队标记。
        meta = SyncStateUtil.mark_automation_step(
            meta,
            step="log_pull",
            status="failed",
            error=failure_desc,
        )
        meta = SyncStateUtil.mark_automation_step(
            meta,
            step="ai_analysis",
            status="failed",
            detail={"via": "log_pull_auto_ai", "reason": "日志拉取失败，自动AI未触发"},
            error=f"日志拉取失败，自动AI未触发: {failure_desc}",
        )
        # 发布状态：仅当卡在 processing_ai 时恢复 ready（前置 3 已保证无活动 AI 任务），
        # 同时清掉过期的 ai_task_status=pending。
        if str(sync_state.get("publish_status") or "") == TicketSyncGroupPushService.PUBLISH_STATUS_PROCESSING_AI:
            meta = TicketSyncGroupPushService.set_publish_state(
                meta,
                ready=True,
                status=TicketSyncGroupPushService.PUBLISH_STATUS_READY,
                reason="日志拉取失败，自动AI未触发，允许对外发布",
                ai_task_status="",
            )
        TicketSyncGroupPushService.persist_sync_meta(
            db,
            ticket=ticket,
            meta=meta,
            update_by="system",
        )
        logger.info(
            f"日志拉取失败收敛完成: ticket_id={ticket_id}, ticket_no={ticket.ticket_no}, "
            f"record_id={record.id}, failure_desc={failure_desc}"
        )
        return True
