"""ServiceNow 对账候选的索引分页读取和短事务实体访问。"""

import json
from dataclasses import dataclass
from datetime import datetime
from heapq import nsmallest

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.ticket_reconcile_number_util import base_number, valid_number
from utils.log_util import logger


@dataclass(frozen=True)
class SnowReconcileCandidate:
    """候选只携带按号核验及锁内版本检查需要的值。"""

    ticket_id: int
    ticket_no: str
    status: str
    tracked: bool
    handling_required: bool | None
    revision: int | None
    checked_at: str
    terminal: bool
    customer_transferred: bool = False


@dataclass(frozen=True)
class SnowReconcileFocus:
    """由 SN 与表格待处理名单形成的候选范围，仍补充本地待处理和失败留痕。"""

    ticket_nos: frozenset[str]
    required_statuses: frozenset[str]
    terminal_states: frozenset[str] = frozenset()
    sheet_numbers: frozenset[str] = frozenset()


class TicketServiceNowReconcileDao:
    """先用工单号索引分页，再在小批结果中解析外部事实，避免全表 JSON 排序。"""

    SCAN_PAGE_SIZE = 128
    META_PATHS = (
        ("external_sync", "sourceSystem"),
        ("service_now_pull", "table"),
        ("external_field_mapping", "handlingRequired"),
        ("external_field_mapping", "customerExternalStatus"),
        ("snowReconcile", "lastCheckedAt"),
        ("external_sync", "revision"),
        ("snowReconcile", "writebackPending"),
        ("snowReconcile", "additionalWritebackPendingFields"),
    )

    @classmethod
    def list_candidates(
        cls,
        db: Session,
        *,
        prefix: str,
        statuses: list[str],
        cutoff: datetime | None,
        legacy_enabled: bool,
        limit: int,
        terminal_statuses: list[str],
        terminal_cutoff: str,
        focus: SnowReconcileFocus | None = None,
    ) -> list[SnowReconcileCandidate]:
        """有界分页扫描；根据上次独立对账时间公平轮转，终态降频。"""
        if limit <= 0:
            return []
        # JSON_ARRAY 显式保留每个缺失路径的位置；MySQL 多路径 JSON_EXTRACT 会省略缺键。
        multi_path = db.get_bind().dialect.name in {"mysql", "mariadb", "sqlite"}
        if multi_path:
            paths = ["$." + ".".join(path) for path in cls.META_PATHS]
            projections = [
                func.json_array(*(func.json_extract(Ticket.extra_data, path) for path in paths)).label("reconcile_meta")
            ]
        else:
            projections = [Ticket.extra_data[path[0]][path[1]].as_string() for path in cls.META_PATHS]
        active: list[SnowReconcileCandidate] = []
        terminal: list[SnowReconcileCandidate] = []
        matched_focus: set[str] = set()
        focused = {base_number(n) for n in focus.ticket_nos} if focus else set()
        cursor = ""
        cutoff_text = cutoff.isoformat(timespec="microseconds") if cutoff else ""
        while True:
            rows = (
                db.query(Ticket.ticket_id, Ticket.ticket_no, Ticket.status, *projections)
                .filter(
                    Ticket.del_flag == "0",
                    Ticket.ticket_no.like(f"{prefix}%"),
                    Ticket.ticket_no > cursor,
                )
                .order_by(Ticket.ticket_no.asc())
                .limit(cls.SCAN_PAGE_SIZE)
                .all()
            )
            for row in rows:
                if multi_path:
                    metadata = row[3]
                    metadata = json.loads(metadata) if isinstance(metadata, str) else metadata
                    values = (
                        metadata
                        if isinstance(metadata, list) and len(metadata) == len(cls.META_PATHS)
                        else [None] * len(cls.META_PATHS)
                    )
                else:
                    values = row[3:]
                source, table, raw_required, customer, checked, revision, pending_write, pending_fields = values
                tracked = source == "snow_pull" or table in {"incident", "sc_task"}
                # JSON 缺键与明确 false 必须区分；历史转出单也允许降频核验是否回流。
                required = cls._optional_bool(raw_required)
                # 兼容 JSON 数组与非 MySQL 方言返回的 JSON 字符串，空列表不参与优先补偿。
                pending = bool(cls._optional_bool(pending_write)) or bool(
                    pending_fields and pending_fields not in ("[]", "null")
                )
                checked_at = str(checked or "").strip()
                if focus is not None:
                    # 外部状态模式不用 RD 状态筛选历史来源；明确客户状态优先于旧 handlingRequired 留痕。
                    if not tracked and not legacy_enabled:
                        continue
                    if not valid_number(row.ticket_no, False):
                        continue
                    listed = base_number(row.ticket_no) in focused
                    if listed:
                        matched_focus.add(row.ticket_no)
                    customer_state = str(customer or "").strip().casefold()
                    local_required = customer_state in focus.required_statuses or (
                        not customer_state and required is True
                    )
                    if focus.terminal_states:
                        local_required = customer_state not in focus.terminal_states
                    if not (listed or local_required or pending):
                        continue
                    # 远端/表格刚出现但本地仍是非在办的回流单，立即核验，不等最小核验间隔。
                    if (
                        not pending
                        and not (listed and not local_required)
                        and cutoff_text
                        and checked_at
                        and checked_at > cutoff_text
                    ):
                        continue
                    terminal_state = customer_state == "transfered" or required is False
                    is_terminal = False
                else:
                    if not tracked and not (legacy_enabled and (row.status in statuses or customer == "transfered")):
                        continue
                    terminal_state = (
                        customer == "transfered"
                        or required is False
                        or (required is None and row.status in terminal_statuses)
                    )
                    is_terminal = terminal_state and not pending
                    if not pending and cutoff_text and checked_at and checked_at > cutoff_text:
                        continue
                    if is_terminal and checked_at and checked_at >= terminal_cutoff:
                        continue
                candidate = SnowReconcileCandidate(
                    row.ticket_id,
                    row.ticket_no,
                    row.status,
                    tracked,
                    required,
                    int(revision) if str(revision or "").isdigit() else None,
                    checked_at,
                    terminal_state,
                    customer == "transfered",
                )
                (terminal if is_terminal else active).append(candidate)
            if len(rows) < cls.SCAN_PAGE_SIZE:
                break
            cursor = rows[-1].ticket_no

        # 先满足在办单，同时为应当降频回查的历史终态保留配额，避免任一侧饥饿。
        def order(item: SnowReconcileCandidate) -> tuple[str, int]:
            return item.checked_at, item.ticket_id

        if focus is not None:
            logger.info(
                f"SN 对账客户状态候选: prefix={prefix}, focus={len(focus.ticket_nos)}, "
                f"matched={len(matched_focus)}, unmatched={len(focus.ticket_nos - matched_focus)}, "
                f"eligible={len(active)}, limit={limit}"
            )
            return nsmallest(limit, active, key=order)
        if limit == 1:
            return nsmallest(1, active + terminal, key=order)
        terminal_quota = min(len(terminal), max(1, limit // 5))
        active_count = min(len(active), limit - terminal_quota)
        terminal_count = min(len(terminal), limit - active_count)
        active_count = min(len(active), limit - terminal_count)
        # 直连活动单优先，同时为待核验的历史活动单留出比例，避免两类工单互相抢占。
        tracked_active = [item for item in active if item.tracked]
        legacy_active = [item for item in active if not item.tracked]
        legacy_quota = min(len(legacy_active), max(1, active_count // 5)) if active_count > 1 else 0
        tracked_count = min(len(tracked_active), active_count - legacy_quota)
        legacy_count = min(len(legacy_active), active_count - tracked_count)
        tracked_count = min(len(tracked_active), active_count - legacy_count)
        # 转出单可能回到处理范围，优先复查到期的转出单；已复查的单按间隔降频。
        return (
            nsmallest(tracked_count, tracked_active, key=order)
            + nsmallest(legacy_count, legacy_active, key=order)
            + nsmallest(terminal_count, terminal, key=lambda item: (not item.customer_transferred, *order(item)))
        )

    @staticmethod
    def _optional_bool(value: object) -> bool | None:
        """兼容数据库 JSON 标量形式，同时保留缺失与未知语义。"""
        if value is True or value == 1 or value == "true":
            return True
        if value is False or value == 0 or value == "false":
            return False
        return None

    @staticmethod
    def get_latest_batch_for_update(db: Session, ticket_ids: list[int]) -> list[Ticket]:
        """按固定主键顺序加锁，一次读取小批工单，避免外部网络阶段占用事务。"""
        if not ticket_ids:
            return []
        return (
            db.query(Ticket)
            .filter(Ticket.ticket_id.in_(ticket_ids), Ticket.del_flag == "0")
            .order_by(Ticket.ticket_id)
            .populate_existing()
            .with_for_update()
            .all()
        )
