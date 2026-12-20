"""ServiceNow Resolution SLA 的多维表格批量写回服务。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_bitable_writeback_dao import BitableWritebackState, TicketBitableWritebackDao
from modules.ticket.entity.domain.ticket_bitable_record import (
    BitableTarget,
    BitableUpdate,
    cell_text,
)
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupRequest,
    BitableRecordLookupResult,
    TicketBitableRecordLocatorService,
)
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.util.ticket_bitable_writeback_util import (
    resolve_ticket_bitable_writeback_runtime_config,
)
from modules.ticket.util.ticket_service_now_sla_util import TrackedSlaTicket
from utils.log_util import logger


@dataclass(frozen=True)
class TicketServiceNowSlaWritebackRequest:
    """一张工单的 SLA 写回输入；批量结果始终按 ticket_id 关联。"""

    ticket_id: int
    tracked: TrackedSlaTicket
    value: str
    lookup: BitableRecordLookupRequest


@dataclass(frozen=True)
class TicketServiceNowSlaWritebackResult:
    """一张工单的批量写回结果与阶段诊断。"""

    ticket_id: int
    updated: bool = False
    no_diff: bool = False
    skipped: bool = False
    failed: bool = False
    stopped: bool = False
    reason: str = ""
    phase: str = ""
    error: str = ""
    cache_hit: bool = False
    lookup: bool = False
    conflict: bool = False
    request_count: int = 0


@dataclass
class TicketServiceNowSlaWritebackBatchResult:
    """一次 SLA 批量写回的逐票结果和可观测计数。"""

    by_ticket_id: dict[int, TicketServiceNowSlaWritebackResult] = field(default_factory=dict)
    cache_hit_count: int = 0
    lookup_count: int = 0
    conflict_count: int = 0
    no_diff_count: int = 0
    request_count: int = 0
    elapsed_ms: int = 0
    phase_timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def failed_count(self) -> int:
        """返回需要上层记录失败留痕的票数。"""
        return sum(1 for item in self.by_ticket_id.values() if item.failed)


class TicketServiceNowSlaWritebackService:
    """在一个 Bitable context 内完成 SLA 元数据、定位和串行批量写回。"""

    MAX_BATCH_SIZE = 50

    @staticmethod
    def build_lookup_request(
        tracked: TrackedSlaTicket, refreshed: TrackedSlaTicket, key: str
    ) -> BitableRecordLookupRequest:
        """构造批量定位输入并读取 SLA 快照中已有的共享缓存。"""
        return TicketBitableRecordLocatorService.build_request(refreshed, key, tracked.ticket_no)

    @classmethod
    async def write_batch_async(
        cls,
        *,
        db: Session,
        config: dict[str, Any],
        requests: list[TicketServiceNowSlaWritebackRequest],
        bitable_field: str,
        dry_run: bool,
        stop_checker: Callable[[], bool] | None = None,
    ) -> TicketServiceNowSlaWritebackBatchResult:
        """批量写回已存在的文本列，不创建记录且网络阶段不持有数据库事务。

        实现过程：先校验配置并读取一次字段元数据，再批量定位；成功定位的无差异、成功写入
        以及明确写失败均保存 recordId 缓存。记录缺失只清除缓存并重新定位一次，未知、权限和
        冲突结果直接失败关闭，不回查、不新增。
        """
        started = perf_counter()
        result = TicketServiceNowSlaWritebackBatchResult()
        requests = list(requests)
        if not requests:
            return result
        if len(requests) > cls.MAX_BATCH_SIZE:
            raise ValueError(f"SLA 批量写回最多支持 {cls.MAX_BATCH_SIZE} 条")
        field_name = str(bitable_field or "").strip()
        if not field_name:
            cls._fill_failure(result, requests, "config", "missing_bitable_field")
            return result
        runtime_config = cls._runtime_config(config)
        if not runtime_config.get("appToken") or not runtime_config.get("tableId"):
            cls._fill_failure(result, requests, "config", "missing_bitable_target")
            return result
        if not runtime_config.get("appId") or not runtime_config.get("appSecret"):
            cls._fill_failure(result, requests, "config", "missing_bitable_credentials")
            return result
        cls._check_stop(stop_checker)
        phase = "metadata"
        try:
            target = BitableTarget.from_config(runtime_config)
            async with BitableRecordService(target, stop_checker=stop_checker) as service:
                phase_started = perf_counter()
                fields = await service.list_fields()
                result.phase_timings_ms["metadata"] = int((perf_counter() - phase_started) * 1000)
                metadata = [
                    item
                    for item in fields
                    if str(item.get("field_name") or "").strip() == field_name
                ]
                if len(metadata) != 1:
                    cls._fill_skip(result, requests, "metadata", "target_field_missing")
                    return result
                # 日期列转毫秒后复用数字比较，错误格式抛出，避免将无效值写为 0。
                column_type = str(metadata[0].get("type") or "").strip()
                if column_type not in {"1", "2", "5"}:
                    cls._fill_skip(result, requests, "metadata", "target_field_not_text_or_number")
                    return result
                is_number_column = column_type in {"2", "5"}
                if column_type == "5":
                    requests = [replace(item, value=cls.date_millis(item.value)) for item in requests]

                phase = "lookup"
                lookup_config = cls._lookup_config(config)
                phase_started = perf_counter()
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service,
                    lookup=lookup_config,
                    requests=[item.lookup for item in requests],
                )
                result.phase_timings_ms["lookup"] = int((perf_counter() - phase_started) * 1000)
                result.lookup_count = sum(
                    1
                    for item in requests
                    if item.lookup.key in located.matches and not located.matches[item.lookup.key].used_cache
                )
                result.cache_hit_count = sum(
                    1
                    for item in requests
                    if item.lookup.key in located.matches and located.matches[item.lookup.key].used_cache
                )
                result.request_count += located.request_count
                pending, matches = cls._apply_lookup_results(
                    db, target, field_name, requests, located, result, dry_run,
                    is_number_column=is_number_column,
                )
                cls._check_stop(stop_checker)
                phase = "writeback"
                await cls._write_pending_async(
                    service=service,
                    db=db,
                    target=target,
                    field_name=field_name,
                    pending=pending,
                    matches=matches,
                    result=result,
                    dry_run=dry_run,
                    lookup_config=lookup_config,
                    stop_checker=stop_checker,
                    is_number_column=is_number_column,
                )
                result.request_count = service.request_count
                logger.info(
                    f"SN SLA 批量回写结束: cacheHit={result.cache_hit_count}, lookup={result.lookup_count}, "
                    f"conflict={result.conflict_count}, noDiff={result.no_diff_count}, "
                    f"requestCount={result.request_count}, phase={result.phase_timings_ms}"
                )
        except InterruptedError as exc:
            logger.info(f"SN SLA 批量回写正常停止: phase={phase}, error={exc}")
            for item in requests:
                result.by_ticket_id.setdefault(
                    item.ticket_id,
                    TicketServiceNowSlaWritebackResult(
                        ticket_id=item.ticket_id, stopped=True, reason="stopped", phase=phase
                    ),
                )
        except Exception as exc:
            logger.warning(f"SN SLA 批量回写异常: phase={phase}, error={exc}")
            cls._fill_failure(result, requests, phase, "bitable_batch_failed", str(exc))
        result.elapsed_ms = int((perf_counter() - started) * 1000)
        return result

    @staticmethod
    def _runtime_config(config: dict[str, Any]) -> dict[str, str]:
        """读取 SLA 使用的公共目标表配置。"""
        snow = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
        writeback = snow.get("bitableWriteback") if isinstance(snow.get("bitableWriteback"), dict) else {}
        return resolve_ticket_bitable_writeback_runtime_config(config, writeback)

    @staticmethod
    def _lookup_config(config: dict[str, Any]) -> dict[str, Any]:
        """读取记录定位配置，缺省只定位既有工单编号列。"""
        snow = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
        writeback = snow.get("bitableWriteback") if isinstance(snow.get("bitableWriteback"), dict) else {}
        lookup = writeback.get("lookup") if isinstance(writeback.get("lookup"), dict) else {}
        return dict(lookup)

    @staticmethod
    def _check_stop(stop_checker: Callable[[], bool] | None) -> None:
        """在每个批量阶段边界检查停止信号。"""
        if stop_checker and stop_checker():
            raise InterruptedError("SLA 批量写回已请求停止")

    @classmethod
    def _apply_lookup_results(
        cls,
        db: Session,
        target: BitableTarget,
        field_name: str,
        requests: list[TicketServiceNowSlaWritebackRequest],
        located: BitableRecordLookupResult,
        result: TicketServiceNowSlaWritebackBatchResult,
        dry_run: bool,
        *,
        is_number_column: bool = False,
    ) -> tuple[list[TicketServiceNowSlaWritebackRequest], dict[int, str]]:
        """处理定位结果并保留待写票到 recordId 的映射（数值列时现值比较按数字口径归一）。"""
        matches_by_record: dict[str, list[TicketServiceNowSlaWritebackRequest]] = {}
        pending: list[TicketServiceNowSlaWritebackRequest] = []
        pending_record_ids: dict[int, str] = {}
        cache_updates: list[tuple[TicketServiceNowSlaWritebackRequest, str]] = []
        for item in requests:
            match = located.matches.get(item.lookup.key)
            if match is not None:
                matches_by_record.setdefault(match.record_id, []).append(item)
        for owners in matches_by_record.values():
            if len(owners) > 1:
                for item in owners:
                    result.conflict_count += 1
                    result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                        ticket_id=item.ticket_id,
                        skipped=True,
                        conflict=True,
                        reason="record_id_shared_by_tickets",
                        phase="lookup",
                    )
        for item in requests:
            if item.ticket_id in result.by_ticket_id:
                continue
            key = item.lookup.key
            if key in located.conflicts:
                result.conflict_count += 1
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id,
                    skipped=True,
                    conflict=True,
                    reason="record_lookup_conflict",
                    phase="lookup",
                )
                continue
            if key in located.failures:
                detail = located.failures[key]
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, failed=True, reason="record_lookup_failed", phase="lookup", error=detail
                )
                continue
            match = located.matches.get(key)
            if match is None:
                reason = "record_not_found" if key in located.missing else "record_lookup_incomplete"
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, skipped=True, reason=reason, phase="lookup"
                )
                continue
            cache_updates.append((item, match.record_id))
            if cls._cell_value_equals(match.fields.get(field_name), item.value, is_number_column):
                result.no_diff_count += 1
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id,
                    no_diff=True,
                    reason="no_diff",
                    phase="compare",
                    cache_hit=match.used_cache,
                    lookup=not match.used_cache,
                )
                continue
            pending.append(item)
            pending_record_ids[item.ticket_id] = match.record_id
        if not dry_run:
            # 所有已验证定位（含无差异或后续写失败）一次保存；网络写前已结束事务。
            cls._save_caches(db, target, cache_updates)
        return pending, pending_record_ids

    @staticmethod
    def date_millis(value: str) -> str:
        """SN 原始时间按 UTC 解释，标准 ISO 时间尊重其自身偏移。"""
        if not value:
            return ""
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return str(int(parsed.timestamp() * 1000))

    @staticmethod
    def _cell_value_equals(cell_value: Any, item_value: str, is_number_column: bool) -> bool:
        """
        目标列现值与待写值相等性判断（纯函数）。

        实现过程：
        - 文本列：沿用 cell_text 文本比较（原口径不变）；
        - 数值列：现值转 float 与待写值转 float 比较，规避 "5230" vs 5230.0 文本不等造成的重复写；
          任一侧无法转数字时退回文本比较。

        :param cell_value: 位表单元格现值。
        :param item_value: 待写值（字符串形态）。
        :param is_number_column: 目标列是否数字类型。
        :return: 是否视为无差异。
        """
        if not is_number_column:
            return cell_text(cell_value) == item_value
        try:
            return float(cell_value) == float(str(item_value).strip())
        except (TypeError, ValueError):
            return cell_text(cell_value) == item_value

    @classmethod
    async def _write_pending_async(
        cls,
        *,
        service: BitableRecordService,
        db: Session,
        target: BitableTarget,
        field_name: str,
        pending: list[TicketServiceNowSlaWritebackRequest],
        matches: dict[int, str],
        result: TicketServiceNowSlaWritebackBatchResult,
        dry_run: bool,
        lookup_config: dict[str, Any],
        stop_checker: Callable[[], bool] | None,
        is_number_column: bool = False,
    ) -> None:
        """只提交差异更新；dryRun 仅返回预览，不调用写 API（数值列写数字值）。"""
        if not pending:
            return
        if dry_run:
            for item in pending:
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id,
                    skipped=False,
                    reason="would_update",
                    phase="compare",
                    lookup=True,
                )
            return

        def _write_value(value: str) -> Any:
            """空值写 null，保留真正的零秒。"""
            if not is_number_column:
                return value
            return float(value) if value else None

        updates = [
            BitableUpdate(matches[item.ticket_id], {field_name: _write_value(item.value)})
            for item in pending
        ]
        owners = {matches[item.ticket_id]: item for item in pending}
        cls._check_stop(stop_checker)
        phase_started = perf_counter()
        write_results = await service.update_records(updates)
        result.phase_timings_ms["writeback"] = int((perf_counter() - phase_started) * 1000)
        retry_items: list[TicketServiceNowSlaWritebackRequest] = []
        for update in updates:
            item = owners[update.record_id]
            write_result = write_results.get(update.record_id)
            if write_result and write_result.updated:
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, updated=True, reason="updated", phase="writeback"
                )
            elif write_result and write_result.reason == "record_absent":
                retry_items.append(item)
            else:
                error = write_result.error if write_result else "missing_write_result"
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id,
                    failed=True,
                    reason="bitable_update_failed",
                    phase="writeback",
                    error=error,
                )
        if retry_items:
            await cls._retry_absent_async(
                service=service,
                db=db,
                target=target,
                field_name=field_name,
                items=retry_items,
                result=result,
                lookup_config=lookup_config,
                stop_checker=stop_checker,
                is_number_column=is_number_column,
            )

    @classmethod
    async def _retry_absent_async(
        cls,
        *,
        service: BitableRecordService,
        db: Session,
        target: BitableTarget,
        field_name: str,
        items: list[TicketServiceNowSlaWritebackRequest],
        result: TicketServiceNowSlaWritebackBatchResult,
        lookup_config: dict[str, Any],
        stop_checker: Callable[[], bool] | None,
        is_number_column: bool = False,
    ) -> None:
        """缺失回执仅清缓存并重新定位一次，随后再次核对差异再写入（数值列按数字口径）。"""
        cls._check_stop(stop_checker)
        cls._save_caches(db, target, [(item, "") for item in items])
        forced_requests = [
            replace(item.lookup, cached_record_id="", cached_app_token="", cached_table_id="") for item in items
        ]
        located = await TicketBitableRecordLocatorService.locate_records(
            service=service, lookup=lookup_config, requests=forced_requests
        )
        result.request_count += located.request_count
        updates: list[BitableUpdate] = []
        owners: dict[str, TicketServiceNowSlaWritebackRequest] = {}
        cache_updates = []
        for item, forced in zip(items, forced_requests, strict=True):
            match = located.matches.get(forced.key)
            if forced.key in located.failures:
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, failed=True, reason="record_lookup_failed", phase="retry_lookup",
                    error=located.failures[forced.key],
                )
                continue
            if forced.key in located.conflicts:
                result.conflict_count += 1
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, skipped=True, conflict=True, reason="record_lookup_conflict",
                    phase="retry_lookup",
                )
                continue
            if match is None:
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id,
                    skipped=True,
                    reason="record_absent" if forced.key in located.missing else "record_lookup_incomplete",
                    phase="retry_lookup",
                )
                continue
            cache_updates.append((item, match.record_id))
            if cls._cell_value_equals(match.fields.get(field_name), item.value, is_number_column):
                result.no_diff_count += 1
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, no_diff=True, reason="no_diff", phase="retry_compare"
                )
                continue
            retry_write_value = item.value
            if is_number_column:
                retry_write_value = float(item.value) if item.value else None
            updates.append(BitableUpdate(match.record_id, {field_name: retry_write_value}))
            owners[match.record_id] = item
        cls._save_caches(db, target, cache_updates)
        if not updates:
            return
        cls._check_stop(stop_checker)
        write_results = await service.update_records(updates)
        result.request_count = service.request_count
        for update in updates:
            item = owners[update.record_id]
            write_result = write_results.get(update.record_id)
            if write_result and write_result.updated:
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, updated=True, reason="updated", phase="retry_writeback"
                )
            else:
                error = write_result.error if write_result else "missing_retry_write_result"
                result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                    ticket_id=item.ticket_id, failed=True, reason="bitable_update_failed", phase="retry_writeback",
                    error=error,
                )

    @staticmethod
    def _save_caches(
        db: Session,
        target: BitableTarget,
        updates: list[tuple[TicketServiceNowSlaWritebackRequest, str]],
    ) -> None:
        """批量保存已验证缓存；失败只记录日志，不改变远端回执。"""
        if not updates:
            return
        try:
            TicketBitableWritebackDao.save_states(db, [
                BitableWritebackState(
                    item.ticket_id, item.tracked.ticket_no,
                    {"recordId": record_id, "appToken": target.app_token, "tableId": target.table_id},
                )
                for item, record_id in updates
            ])
        except Exception as exc:
            db.rollback()
            logger.warning(f"SN SLA 写回缓存批量保存失败: count={len(updates)}, error={exc}")

    @staticmethod
    def _fill_failure(
        result: TicketServiceNowSlaWritebackBatchResult,
        requests: list[TicketServiceNowSlaWritebackRequest],
        phase: str,
        reason: str,
        error: str = "",
    ) -> None:
        """为配置或批量异常填充逐票失败，避免健康失败被伪装为 skipped。"""
        for item in requests:
            result.by_ticket_id.setdefault(item.ticket_id, TicketServiceNowSlaWritebackResult(
                ticket_id=item.ticket_id, failed=True, reason=reason, phase=phase, error=error
            ))

    @staticmethod
    def _fill_skip(
        result: TicketServiceNowSlaWritebackBatchResult,
        requests: list[TicketServiceNowSlaWritebackRequest],
        phase: str,
        reason: str,
    ) -> None:
        """为目标列不可写等业务跳过填充逐票结果。"""
        for item in requests:
            result.by_ticket_id[item.ticket_id] = TicketServiceNowSlaWritebackResult(
                ticket_id=item.ticket_id, skipped=True, reason=reason, phase=phase
            )


__all__ = [
    "TicketServiceNowSlaWritebackRequest",
    "TicketServiceNowSlaWritebackResult",
    "TicketServiceNowSlaWritebackBatchResult",
    "TicketServiceNowSlaWritebackService",
]
