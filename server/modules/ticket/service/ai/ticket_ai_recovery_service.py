"""
工单 AI 分析连接中断恢复扫描服务。

职责单一：周期扫描 pending_recovery（连接中断等待补交）状态的 AI 分析任务，
- Agent 重连补交的结果已写入 Redis 结果缓存且为成功信封时，重新排队任务走迟到结果写回（不重复消耗 token）；
- 超过恢复期限（任务上下文 pendingRecoveryDeadline）仍无可用补交结果时置为失败并发送失败通知
  （含"缓存中只有非成功信封"的情况，期限兜底自动收尾，不允许空转循环）。

断连瞬间的 pending_recovery 状态写入由 TicketAiAnalysisService._enter_pending_recovery 完成，
本服务只负责后续的自动写回与超期兜底，不实现其他业务逻辑。
"""

from datetime import datetime

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask
from modules.ticket.enums.ticket_enums import TicketAiAnalysisStatus
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.ai.ticket_ai_slice_service import TicketAiSliceService
from modules.ticket.service.notification.ticket_notify_service import TicketNotifyService
from utils.log_util import logger


class TicketAiRecoveryService:
    """
    工单 AI 分析连接中断恢复扫描服务。
    """

    # 任务上下文中恢复期限的键名，与 TicketAiAnalysisService._enter_pending_recovery 写入口径一致
    RECOVERY_DEADLINE_CONTEXT_KEY = "pendingRecoveryDeadline"

    @classmethod
    def scan_pending_recovery_tasks(cls, db: Session) -> dict:
        """
        扫描所有 pending_recovery 任务并推进恢复流程。

        :param db: 数据库会话
        :return: 扫描摘要字典（scanned/recovered/expired/waiting/failed）
        """
        tasks = TicketAiDao.list_recoverable_tasks(db, [TicketAiAnalysisStatus.PENDING_RECOVERY.value])
        summary: dict = {"scanned": len(tasks), "recovered": 0, "expired": 0, "waiting": 0, "failed": 0}
        now = datetime.now()
        for task in tasks:
            try:
                # 重读最新状态防并发：扫描期间任务可能已被其他流程处理（取消/写回）
                fresh_task = TicketAiDao.get_task_by_id(db, task.task_id)
                if not fresh_task or fresh_task.status != TicketAiAnalysisStatus.PENDING_RECOVERY.value:
                    continue
                cls._process_one_task(db, fresh_task, now, summary)
            except Exception as exc:
                summary["failed"] += 1
                db.rollback()
                logger.exception(
                    f"AI分析恢复扫描处理任务异常 | task_id={getattr(task, 'task_id', None)}, error={exc}"
                )
        summary["sliceScanned"] = 0
        summary["sliceRepaired"] = 0
        # 独立有界查询，只补偿已具备终态条件的拆分父任务；沿用聚合服务的父任务行锁。
        for parent in TicketAiDao.list_incomplete_slice_parent_tasks(db, limit=100):
            summary["sliceScanned"] += 1
            try:
                result = TicketAiSliceService.aggregate_parent_status(
                    db, parent.task_id, queue_task=TicketAiAnalysisService.queue_task_after_active
                )
                if result["action"] in ("failed", "canceled", "merge_created", "merge_finalized", "fallback"):
                    summary["sliceRepaired"] += 1
                logger.info(f"AI拆分恢复扫描: parent_task_id={parent.task_id}, action={result['action']}")
            except Exception as exc:
                db.rollback()
                summary["failed"] += 1
                logger.exception(f"AI拆分恢复扫描失败: parent_task_id={parent.task_id}, error={exc}")
        return summary

    @classmethod
    def _process_one_task(cls, db: Session, task: TicketAiAnalysisTask, now: datetime, summary: dict) -> None:
        """
        处理单个恢复等待中的任务：成功补交则重新排队，超期则置败，否则继续等待。

        缓存判定用三态探测（_inspect_agent_result_cache）：只有成功信封才重新排队；
        存在缓存但为非成功信封（如 Agent 补交的失败契约）时落入恢复期限检查，
        到期置败自动收尾——不能因"缓存 key 存在"就绕过期限检查，否则失败信封
        会让任务在"排队→继续等待"之间死循环（2026-12-07 任务 2079748338658304 教训）。

        :param db: 数据库会话
        :param task: AI 分析任务（全量加载）
        :param now: 当前时间
        :param summary: 扫描摘要字典（原地累加）
        :return: 无
        """
        task_id = task.task_id
        has_success_cache, _has_any_cache = TicketAiAnalysisService._inspect_agent_result_cache(task_id, task)
        if has_success_cache:
            # 补交结果已就位且业务成功：重新排队，执行入口命中迟到结果缓存直接写回成功
            TicketAiAnalysisService.queue_task(task_id)
            summary["recovered"] += 1
            logger.info(f"AI分析任务[{task_id}] 检测到补交结果（成功信封），重新排队恢复写回")
            return

        deadline = cls._resolve_recovery_deadline(task)
        if deadline is not None and now > deadline:
            cls._mark_recovery_expired(db, task)
            summary["expired"] += 1
            return
        # 尚未超期且无可写回的成功补交结果：继续等待 Agent 重连补交
        summary["waiting"] += 1

    @classmethod
    def _resolve_recovery_deadline(cls, task: TicketAiAnalysisTask) -> datetime | None:
        """
        从任务上下文解析恢复截止时间。

        :param task: AI 分析任务
        :return: 恢复截止时间；上下文缺失或格式非法时返回 None（视为无限等待，仅人工介入）
        """
        context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        deadline_text = str(context.get(cls.RECOVERY_DEADLINE_CONTEXT_KEY) or "").strip()
        if not deadline_text:
            return None
        try:
            return datetime.fromisoformat(deadline_text)
        except Exception as exc:
            logger.warning(
                f"AI分析任务[{task.task_id}] 恢复期限格式非法，按无期限处理: value={deadline_text}, error={exc}"
            )
            return None

    @classmethod
    def _mark_recovery_expired(cls, db: Session, task: TicketAiAnalysisTask) -> None:
        """
        恢复超期置败：任务置 failed、审计置 failed、回写发布状态并发送失败通知。

        :param db: 数据库会话
        :param task: AI 分析任务
        :return: 无
        """
        task_id = task.task_id
        locked_task = TicketAiDao.get_task_by_id_for_update(db, task_id)
        if locked_task is None or locked_task.status != TicketAiAnalysisStatus.PENDING_RECOVERY.value:
            db.commit()
            logger.info(f"AI分析恢复超期收尾跳过: task_id={task_id}, reason=任务状态已推进")
            return
        task = locked_task
        # 期限到期的任务里有一类真实场景：Agent Worker 实际执行成功（工作区
        # result.json 已落盘），但结果回传失败/补交的是失败契约，缓存中没有
        # 可写回的成功信封。置败消息必须点明该可能并给出取回结果的路径，
        # 避免用户误以为分析从未执行而盲目重试、重复消耗 token。
        failure_message = (
            "Agent 未在恢复期限内补交可用的分析结果，任务已标记失败，请手动重试；"
            "若 Agent 侧任务实际已执行完成（结果回传失败），可在 Agent 工作区目录"
            "对应任务文件夹下查看 result.json 取回结果，或重新发起分析"
        )
        TicketAiAnalysisService._log_task_step(task_id, "FAIL", "恢复等待超时", error=failure_message)
        TicketAiAnalysisService._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.FAILED.value,
            status_desc="恢复超时失败",
            error_code="AI_RECOVERY_DEADLINE_EXCEEDED",
            error_message=failure_message,
            finished_at=datetime.now(),
        )
        TicketAiAnalysisService._update_execution_record(
            db,
            getattr(task, "audit_execution_id", None),
            status="failed",
            error_code="AI_RECOVERY_DEADLINE_EXCEEDED",
            error_message=failure_message,
        )
        db.commit()
        terminal_task = TicketAiDao.get_task_by_id(db, task_id)
        if terminal_task is not None:
            TicketAiSliceService.finalize_task_terminal(
                db, terminal_task, queue_task=TicketAiAnalysisService.queue_task_after_active
            )
        ticket = TicketDao.get_ticket_by_id_sync(db, task.ticket_id)
        if not ticket:
            logger.warning(f"AI分析任务[{task_id}] 恢复超时置败，但工单不存在: ticket_id={task.ticket_id}")
            return
        TicketAiAnalysisService._finalize_sync_publish_after_ai(
            db,
            ticket_id=ticket.ticket_id,
            status=TicketAiAnalysisStatus.FAILED.value,
            task_id=task_id,
            error_message=failure_message,
        )
        TicketNotifyService.send_ticket_notification(
            db,
            ticket,
            title="工单AI分析结果通知",
            status="failed",
            message="AI分析恢复超时失败",
            detail=f"task_id={task_id}, error={failure_message}",
            notify_config=cls._resolve_notify_config(db, task),
            stage="ai_analysis",
        )
        logger.warning(f"AI分析任务[{task_id}] 恢复等待超时，已置为失败: ticket_id={task.ticket_id}")

    @classmethod
    def _resolve_notify_config(cls, db: Session, task: TicketAiAnalysisTask) -> dict | None:
        """
        解析任务的通知配置快照：与主执行链路同口径，从来源日志拉取记录读取。

        :param db: 数据库会话
        :param task: AI 分析任务
        :return: 通知配置字典，无来源记录时返回 None
        """
        if not getattr(task, "source_log_pull_record_id", None):
            return None
        record = TicketLogPullDao.get_record_meta_by_id(db, int(task.source_log_pull_record_id))
        if record and isinstance(record.command_content, dict):
            return record.command_content.get("notifyConfig") or record.command_content.get("notify_config")
        return None
