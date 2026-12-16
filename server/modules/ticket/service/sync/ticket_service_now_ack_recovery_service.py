"""ServiceNow 首次接单意图持久化与有界恢复，所有事务均短于远端请求。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_ack_write_dao import TicketServiceNowAckWriteDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


@dataclass(frozen=True)
class AckWriteCandidate:
    """接单编排所需的固定结构；不携带可过期的整份工单 JSON。"""

    ticket_id: int
    sys_id: str
    ticket_no: str
    recovery: bool = False


class TicketServiceNowAckRecoveryService:
    """保存首次意图、领取执行次数和结果；不负责外部 HTTP。"""

    @staticmethod
    def bounded(config: dict, key: str, default: int, minimum: int, maximum: int) -> int:
        """读取可缺省的数字配置，保留合法零值。"""
        value = SyncUtil.safe_int(config.get(key))
        return min(max(default if value is None else value, minimum), maximum)

    @staticmethod
    def now() -> str:
        """返回可按字符串比较的 UTC 时间。"""
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @classmethod
    def prepare_intent(
        cls, db: Session, *, candidate: AckWriteCandidate, instance_url: str, table: str, ack_config: dict
    ) -> bool:
        """首次同步成功后立即保存接单意图；已存在任何接单状态时不重新激活。"""
        if (
            not SyncUtil.to_bool(ack_config.get("enabled"), False)
            or SyncUtil.to_bool(ack_config.get("dryRun"), True)
            or not str(ack_config.get("assignTo") or "").strip()
        ):
            return False
        if candidate.ticket_id <= 0 or not candidate.sys_id:
            raise ValueError("ack_candidate_identity_missing")
        with Session(bind=db.get_bind(), expire_on_commit=False) as tx:
            with tx.begin():
                ticket = cls._lock_ticket(tx, candidate.ticket_id)
                extra = dict(ticket.extra_data or {})
                meta = dict(extra.get("service_now_pull") or {})
                if meta.get("ackState"):
                    return False
                meta.update(
                    {
                        "ackIntentVersion": 1,
                        "ackState": "pending",
                        "ackAttempts": 0,
                        "ackInstanceUrl": instance_url.rstrip("/"),
                        "ackTable": table,
                        "ackRecordId": candidate.sys_id,
                        "ackTarget": str(ack_config.get("assignTo") or "").strip(),
                        "ackTargetIsDisplayValue": SyncUtil.to_bool(ack_config.get("assignToIsDisplayValue"), False),
                        "ackIntentAt": cls.now(),
                        "ackNextAttemptAt": cls.now(),
                    }
                )
                extra["service_now_pull"] = meta
                ticket.extra_data = extra
        logger.info(f"ServiceNow 首次接单意图已保存: ticket_id={candidate.ticket_id}, table={table}")
        return True

    @staticmethod
    def _lock_ticket(tx: Session, ticket_id: int) -> Ticket:
        """锁定并重新加载最新行，保证只合并本域字段，不覆盖 SLA/同步/人员等并发 JSON。"""
        ticket = TicketServiceNowAckWriteDao.lock_ticket(tx, ticket_id)
        if ticket is None:
            raise ValueError("ack_ticket_not_found")
        return ticket

    @classmethod
    def claim_attempt(
        cls, db: Session, *, candidate: AckWriteCandidate, instance_url: str, table: str, ack_config: dict
    ) -> tuple[bool, str]:
        """短事务领取一次执行并推进下次时间，崩溃后也不会无限快速重试。"""
        with Session(bind=db.get_bind(), expire_on_commit=False) as tx:
            with tx.begin():
                ticket = cls._lock_ticket(tx, candidate.ticket_id)
                extra = dict(ticket.extra_data or {})
                meta = dict(extra.get("service_now_pull") or {})
                if meta.get("ackState") == "written":
                    return False, "already_acked"
                if (
                    meta.get("ackState") != "pending"
                    or meta.get("ackIntentVersion") != 1
                    or meta.get("ackInstanceUrl") != instance_url.rstrip("/")
                    or meta.get("ackTable") != table
                    or meta.get("ackRecordId") != candidate.sys_id
                ):
                    return False, "intent_identity_mismatch"
                attempts = int(meta.get("ackAttempts") or 0)
                limit = cls.bounded(ack_config, "recoveryMaxAttempts", 5, 1, 20)
                if attempts >= limit:
                    return False, "recovery_attempts_exhausted"
                if attempts and str(meta.get("ackNextAttemptAt") or "") > cls.now():
                    return False, "recovery_not_due"
                if meta.get("ackTarget") != str(ack_config.get("assignTo") or "").strip() or meta.get(
                    "ackTargetIsDisplayValue"
                ) != SyncUtil.to_bool(ack_config.get("assignToIsDisplayValue"), False):
                    meta.update(ackState="failed", ackNote="target_config_changed")
                    extra["service_now_pull"] = meta
                    ticket.extra_data = extra
                    return False, "target_config_changed"
                interval = cls.bounded(ack_config, "recoveryIntervalSeconds", 300, 60, 86400)
                meta.update(
                    ackAttempts=attempts + 1,
                    ackAt=cls.now(),
                    ackNextAttemptAt=(datetime.now(timezone.utc) + timedelta(seconds=interval)).isoformat(
                        timespec="seconds"
                    ),
                )
                extra["service_now_pull"] = meta
                ticket.extra_data = extra
        return True, ""

    @classmethod
    def save_outcome(
        cls, db: Session, *, candidate: AckWriteCandidate, state: str, reason: str, target_sys_id: str = ""
    ) -> None:
        """重新读取当前 JSON，仅合并接单结果；提交失败向上传播，禁止假报成功。"""
        with Session(bind=db.get_bind(), expire_on_commit=False) as tx:
            with tx.begin():
                ticket = cls._lock_ticket(tx, candidate.ticket_id)
                extra = dict(ticket.extra_data or {})
                meta = dict(extra.get("service_now_pull") or {})
                # 其他执行已核验成功时禁止降级；written 是单调终态。
                if meta.get("ackState") == "written" and state != "written":
                    raise RuntimeError("ack_written_state_conflict")
                meta.update(ackState=state, ackNote=reason[:200], ackAt=cls.now())
                if state == "written":
                    meta["ackAssignedTo"] = target_sys_id
                extra["service_now_pull"] = meta
                ticket.extra_data = extra
        logger.info(f"ServiceNow 接单结果已保存: ticket_id={candidate.ticket_id}, state={state}, reason={reason}")

    @classmethod
    def list_candidates(
        cls, db: Session, *, instance_url: str, table: str, ack_config: dict, exclude_ids: list[int]
    ) -> list[AckWriteCandidate]:
        """独立恢复段读取到期首次意图，不依赖本轮拉取窗口或快照是否变化。"""
        if (
            not SyncUtil.to_bool(ack_config.get("enabled"), False)
            or SyncUtil.to_bool(ack_config.get("dryRun"), True)
            or not SyncUtil.to_bool(ack_config.get("recoveryEnabled"), True)
        ):
            return []
        with Session(bind=db.get_bind(), expire_on_commit=False) as tx:
            tickets = TicketServiceNowAckWriteDao.list_recovery_candidates(
                tx,
                instance_url=instance_url.rstrip("/"),
                table=table,
                due_at=cls.now(),
                max_attempts=cls.bounded(ack_config, "recoveryMaxAttempts", 5, 1, 20),
                exclude_ids=exclude_ids,
                limit=cls.bounded(ack_config, "recoveryBatchSize", 50, 1, 200),
            )
            return [
                AckWriteCandidate(
                    int(ticket.ticket_id),
                    str(ticket.extra_data["service_now_pull"].get("ackRecordId") or ""),
                    ticket.ticket_no,
                    recovery=True,
                )
                for ticket in tickets
            ]
