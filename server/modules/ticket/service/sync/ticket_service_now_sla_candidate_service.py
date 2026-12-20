"""按 SN 当前业务范围选择 SLA 候选，不执行入库、状态或通知链路。"""

import re
from collections.abc import Callable
from heapq import nsmallest
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_service_now_query_util import ServiceNowQueryUtil
from modules.ticket.util.ticket_service_now_sla_util import (
    ServiceNowSlaRecord,
    SlaCandidateSelection,
    SlaRefreshCandidate,
    SlaTicketReference,
    read_sla_scalar,
    snow_references_from_identity,
)
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from utils.log_util import logger


class TicketServiceNowSlaCandidateService:
    """先完整只读扫描 SN，再关联内部实体；网络期间不持有数据库事务。"""

    PAGE_SIZE = 200
    MAX_PAGES = 200
    MATCH_BATCH_SIZE = 200

    @classmethod
    def collect_candidates(
        cls,
        db: Session,
        *,
        snow_config: dict[str, Any],
        instance_url: str,
        headers: dict[str, str],
        max_tickets: int,
        stop_checker: Callable[[], bool] | None = None,
    ) -> SlaCandidateSelection:
        """按外部当前集合取候选；内部状态不参与并集，上限在完整关联和公平排序之后应用。"""
        records, scanned, terminal = cls.fetch_pending_records(
            snow_config=snow_config, instance_url=instance_url, headers=headers, stop_checker=stop_checker
        )
        targets: dict[int, SlaRefreshCandidate] = {}
        unmatched = conflicts = 0
        claimed: set[int] = set()
        for offset in range(0, len(records), cls.MATCH_BATCH_SIZE):
            if stop_checker and stop_checker():
                raise InterruptedError("任务已停止")
            batch = records[offset : offset + cls.MATCH_BATCH_SIZE]
            tickets = TicketServiceNowSlaDao.list_matching_tickets(
                db, record_ids=[row.sys_id for row in batch], ticket_nos=[row.ticket_no for row in batch]
            )
            by_number: dict[str, list[SlaTicketReference]] = {}
            by_source: dict[str, list[SlaTicketReference]] = {}
            for ticket in tickets:
                by_number.setdefault(ticket.ticket_no, []).append(ticket)
                for source_id in {value for _, value in snow_references_from_identity(ticket.source_identity)}:
                    by_source.setdefault(source_id, []).append(ticket)
            for record in batch:
                matched = cls.match_ticket(
                    record, by_source.get(record.sys_id, []), by_number.get(record.ticket_no, [])
                )
                if matched is None:
                    unmatched += 1
                    logger.info(f"SN SLA 跳过无平台工单: table={record.table}, ticket_no={record.ticket_no}")
                    continue
                if isinstance(matched, str):
                    conflicts += 1
                    logger.warning(f"SN SLA 关联冲突跳过: ticket_no={record.ticket_no}, reason={matched}")
                    continue
                ticket_id = int(matched.ticket_id)
                if ticket_id in claimed:
                    # 同一内部工单不能承接本轮两条不同的 SN 记录。
                    conflicts += 1
                    targets.pop(ticket_id, None)
                    logger.warning(f"SN SLA 重复关联跳过: ticket_no={record.ticket_no}, ticket_id={ticket_id}")
                    continue
                claimed.add(ticket_id)
                targets[ticket_id] = SlaRefreshCandidate(
                    ticket_id=ticket_id,
                    ticket_no=str(matched.ticket_no),
                    table=record.table,
                    sys_id=record.sys_id,
                    source_identity=matched.source_identity,
                    last_attempt_at=matched.last_attempt_at,
                )
            # 释放本批读事务，排序仅保留轻量身份与轮转键。
            db.rollback()
            del tickets, by_number, by_source
        ordered = nsmallest(
            max_tickets, targets.values(), key=lambda target: (target.last_attempt_at, target.ticket_id),
        )
        selected_count = min(len(targets), max_tickets)
        logger.info(
            f"SN SLA 候选扫描完成: scanned={scanned}, terminalSkipped={terminal}, "
            f"matched={len(targets)}, unmatched={unmatched}, conflicts={conflicts}, selected={selected_count}"
        )
        return SlaCandidateSelection(
            tickets=ordered,
            scanned_count=scanned,
            terminal_count=terminal,
            unmatched_count=unmatched,
            conflict_count=conflicts,
            matched_count=len(targets),
        )

    @classmethod
    def fetch_pending_records(
        cls,
        *,
        snow_config: dict[str, Any],
        instance_url: str,
        headers: dict[str, str],
        stop_checker: Callable[[], bool] | None = None,
    ) -> tuple[list[ServiceNowSlaRecord], int, int]:
        """按表基础条件完整分页；缺字段、重复页、截断均失败，不基于部分列表回写。"""
        tables = [
            item
            for item in (snow_config.get("tables") or [])
            if isinstance(item, dict)
            and item.get("table") in {"incident", "sc_task"}
            and SyncUtil.to_bool(item.get("enabled"), True)
        ]
        if not tables:
            raise ValueError("SLA 刷新缺少启用的 SN 表配置")
        # 先校验所有表的范围，避免某表缺少条件时误扫整个实例。
        queries_by_table = [(item["table"], ServiceNowQueryUtil.build_business_queries(item)) for item in tables]
        all_records: dict[tuple[str, str], ServiceNowSlaRecord] = {}
        for table, queries in queries_by_table:
            for query in queries:
                page_seen: set[str] = set()
                for page in range(cls.MAX_PAGES):
                    if stop_checker and stop_checker():
                        raise InterruptedError("任务已停止")
                    rows, has_more = ServiceNowTableApiUtil.request_list(
                        instance_url=instance_url,
                        table=table,
                        query=f"{query}^ORDERBYsys_id",
                        page_size=cls.PAGE_SIZE,
                        offset=page * cls.PAGE_SIZE,
                        headers=headers,
                        fields="sys_id,number,state",
                        display_value="all",
                    )
                    if has_more and not rows:
                        raise ValueError("SN SLA 工单分页返回空页但声明有后续，拒绝使用不完整列表")
                    for row in rows:
                        record = cls.parse_record(table, row)
                        if record.sys_id in page_seen:
                            raise ValueError("SN SLA 工单分页重复记录，拒绝使用不完整列表")
                        page_seen.add(record.sys_id)
                        key = (table, record.sys_id)
                        if key in all_records and all_records[key] != record:
                            raise ValueError("SN SLA 多查询返回互相矛盾的工单事实，请下轮重试")
                        all_records[key] = record
                    if not has_more:
                        break
                else:
                    raise RuntimeError("SN SLA 工单查询超过分页上限，拒绝使用截断列表")
        pending: list[ServiceNowSlaRecord] = []
        for record in all_records.values():
            facts = TicketExternalFactsService.from_mapping(
                {
                    "snowTable": record.table,
                    "ticketStatus": record.status_text,
                },
                source="snow_pull",
            )
            if not facts.terminal:
                pending.append(record)
        return pending, len(all_records), len(all_records) - len(pending)

    @staticmethod
    def parse_record(table: str, row: dict[str, Any]) -> ServiceNowSlaRecord:
        """要求来源 ID、编号和状态可读；不把 silent ACL 缺失当作可处理工单。"""
        if not isinstance(row, dict) or any(key not in row for key in ("sys_id", "number", "state")):
            raise ValueError("SN SLA 工单缺少标识或状态字段，可能受 ACL 限制")
        sys_id = read_sla_scalar(row["sys_id"]).strip()
        number = read_sla_scalar(row["number"], display=True).strip()
        state = read_sla_scalar(row["state"], display=True).strip()
        if not re.fullmatch(r"[0-9a-fA-F]{32}", sys_id) or not number or not state:
            raise ValueError("SN SLA 工单标识、编号或状态无效")
        return ServiceNowSlaRecord(table=table, sys_id=sys_id, ticket_no=number, status_text=state)

    @staticmethod
    def match_ticket(
        record: ServiceNowSlaRecord, source_matches: list[SlaTicketReference], number_matches: list[SlaTicketReference],
    ) -> SlaTicketReference | str | None:
        """来源 ID 优先、精确编号兜底；重复 ID、异号、异来源或双命中歧义均跳过。"""
        by_id = [
            ticket
            for ticket in source_matches
            if any(
                source_id == record.sys_id and (not table or table == record.table)
                for table, source_id in snow_references_from_identity(ticket.source_identity)
            )
        ]
        by_no = number_matches
        if len(by_id) > 1 or len(by_no) > 1:
            return "duplicate_source_or_number"
        if by_id and by_no and by_id[0].ticket_id != by_no[0].ticket_id:
            return "source_number_disagree"
        matched = (by_id or by_no or [None])[0]
        if matched is None:
            return None
        if matched.ticket_no != record.ticket_no:
            return "source_number_changed"
        refs = snow_references_from_identity(matched.source_identity)
        if any(source_id != record.sys_id or (table and table != record.table) for table, source_id in refs):
            return "source_identity_conflict"
        return matched
