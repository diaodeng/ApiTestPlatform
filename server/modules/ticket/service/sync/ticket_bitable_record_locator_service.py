"""飞书多维表格记录定位策略，共享缓存验证与按工单号批量反查。"""

from __future__ import annotations

from dataclasses import dataclass, field
from time import perf_counter
from typing import Any

from modules.ticket.entity.domain.ticket_bitable_record import BitableRecord, cell_text
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from utils.log_util import logger


@dataclass(frozen=True)
class BitableRecordLookupRequest:
    """单张工单的定位输入，不持有 ORM 对象，便于网络批处理。"""

    key: str
    lookup_value: str
    cached_record_id: str = ""
    cached_app_token: str = ""
    cached_table_id: str = ""


@dataclass(frozen=True)
class BitableRecordMatch:
    """已唯一确认的多维表格记录和本次定位方式。"""

    record_id: str
    fields: dict[str, Any]
    used_cache: bool
    shared_url: str = ""


@dataclass
class BitableRecordLookupResult:
    """按调用方工单键返回定位结果和逐条跳过原因。"""

    matches: dict[str, BitableRecordMatch] = field(default_factory=dict)
    duplicates: dict[str, list[BitableRecordMatch]] = field(default_factory=dict)
    missing: set[str] = field(default_factory=set)
    conflicts: dict[str, list[str]] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    request_count: int = 0
    elapsed_ms: int = 0


class TicketBitableRecordLocatorService:
    """共享批量记录定位器：校验缓存、按需反查并拒绝重复命中歧义。"""

    LOOKUP_CHUNK_SIZE = 40

    @classmethod
    def build_request(cls, ticket: Any, key: str, lookup_value: str) -> BitableRecordLookupRequest:
        """只读快照工单主键、定位值及写回缓存，不修改 ORM/dataclass 实体。"""
        extra_data = getattr(ticket, "extra_data", None)
        extra_data = extra_data if isinstance(extra_data, dict) else {}
        cached = extra_data.get("snow_bitable_writeback")
        cached = cached if isinstance(cached, dict) else {}
        return BitableRecordLookupRequest(
            key=str(key or "").strip(),
            lookup_value=cell_text(lookup_value).strip(),
            cached_record_id=str(cached.get("recordId") or "").strip(),
            cached_app_token=str(cached.get("appToken") or "").strip(),
            cached_table_id=str(cached.get("tableId") or "").strip(),
        )

    @classmethod
    async def locate_records(
        cls,
        *,
        service: BitableRecordService,
        lookup: dict[str, Any],
        requests: list[BitableRecordLookupRequest],
        reconcile_numbers: bool = False,
    ) -> BitableRecordLookupResult:
        """验证可用缓存，再按需完整搜索；只有成功搜索无命中才标为 missing。"""
        started = perf_counter()
        result = BitableRecordLookupResult()
        bitable_field = str(lookup.get("bitableField") or "工单编号").strip()
        mode = str(lookup.get("mode") or "field_match").strip().lower()
        # 对账必须遍历同号全部行，单记录缓存不能证明唯一。其它链路仍严格拒绝歧义。
        all_rows = reconcile_numbers and mode == "field_match" and lookup.get("ticketField", "ticket_no") == "ticket_no"
        target = service.target
        unique_requests: dict[str, BitableRecordLookupRequest] = {}
        for item in requests:
            key = str(item.key or "").strip()
            value = cell_text(item.lookup_value)
            if not key or not value:
                result.failures[key or "<empty>"] = "lookup_field_or_value_missing"
                continue
            if key in unique_requests:
                result.failures[key] = "duplicate_request_key"
                unique_requests.pop(key, None)
                continue
            unique_requests[key] = BitableRecordLookupRequest(
                key=key,
                lookup_value=value,
                cached_record_id="" if all_rows else str(item.cached_record_id or "").strip(),
                cached_app_token=str(item.cached_app_token or "").strip(),
                cached_table_id=str(item.cached_table_id or "").strip(),
            )

        # 一个记录 ID 同时属于多张工单时，缓存归属不确定，既不读缓存也不用于优先命中。
        record_id_owners: dict[str, list[str]] = {}
        for item in unique_requests.values():
            if item.cached_record_id:
                record_id_owners.setdefault(item.cached_record_id, []).append(item.key)
        collided_keys: set[str] = set()
        for record_id, keys in record_id_owners.items():
            if len(keys) > 1:
                collided_keys.update(keys)
                for key in keys:
                    result.conflicts[key] = [record_id]

        pending: dict[str, BitableRecordLookupRequest] = {}
        cached: dict[str, BitableRecordLookupRequest] = {}
        for item in unique_requests.values():
            if item.key in collided_keys:
                continue
            if not item.cached_record_id:
                pending[item.key] = item
                continue
            has_scoped_target = bool(item.cached_app_token and item.cached_table_id)
            cache_target_matches = (
                has_scoped_target
                and item.cached_app_token == target.app_token
                and item.cached_table_id == target.table_id
            )
            cache_target_foreign = has_scoped_target and not cache_target_matches
            if cache_target_foreign:
                # 跨 app/table 缓存不得参与验证、复用或搜索结果优先选择。
                pending[item.key] = item
                continue
            cached[item.cached_record_id] = item

        if cached:
            before_count = service.request_count
            try:
                cached_records = await service.get_records(list(cached))
            except InterruptedError:
                raise
            except Exception as exc:
                result.request_count += service.request_count - before_count
                for item in cached.values():
                    result.failures[item.key] = f"cache_validation_failed: {exc}"
                cached_records = None
            else:
                result.request_count += service.request_count - before_count
            if cached_records is not None:
                for record_id, item in cached.items():
                    if record_id in cached_records.forbidden:
                        result.failures[item.key] = "cached_record_forbidden"
                        continue
                    if record_id in cached_records.unknown:
                        result.failures[item.key] = "cached_record_validation_incomplete"
                        continue
                    if record_id in cached_records.absent:
                        pending[item.key] = item
                        continue
                    record = cached_records.records.get(record_id)
                    if record is None:
                        result.failures[item.key] = "cached_record_validation_incomplete"
                        continue
                    current_value = cell_text(record.fields.get(bitable_field)).strip()
                    scoped_record_mode = mode == "record_id" and bool(item.cached_app_token and item.cached_table_id)
                    if scoped_record_mode or current_value == item.lookup_value:
                        result.matches[item.key] = BitableRecordMatch(
                            record_id=record_id,
                            fields=record.fields,
                            used_cache=True,
                            shared_url=record.shared_url,
                        )
                    else:
                        # field_match 与无目标的 legacy cache 均须匹配定位字段才可复用。
                        pending[item.key] = item

        value_to_keys: dict[str, list[str]] = {}
        for key, item in pending.items():
            if key not in result.failures and key not in result.conflicts:
                value_to_keys.setdefault(item.lookup_value, []).append(key)
        values = list(value_to_keys)
        record_buckets: dict[str, list[BitableRecord]] = {value: [] for value in values}
        for offset in range(0, len(values), cls.LOOKUP_CHUNK_SIZE):
            chunk = values[offset : offset + cls.LOOKUP_CHUNK_SIZE]
            before_count = service.request_count
            try:
                records = await service.search_records(bitable_field, chunk)
            except InterruptedError:
                raise
            except Exception as exc:
                result.request_count += service.request_count - before_count
                for value in chunk:
                    for key in value_to_keys[value]:
                        result.failures[key] = f"lookup_failed_no_create: {exc}"
                continue
            else:
                result.request_count += service.request_count - before_count
            allowed_values = set(chunk)
            for record in records:
                record_value = cell_text(record.fields.get(bitable_field)).strip()
                if record_value not in allowed_values:
                    logger.warning(f"飞书批量反查忽略范围外记录: field={bitable_field}, record_id={record.record_id}")
                    continue
                record_buckets[record_value].append(record)

        for value, keys in value_to_keys.items():
            records = record_buckets.get(value, [])
            by_id: dict[str, BitableRecord] = {}
            duplicate_ids: set[str] = set()
            for record in records:
                if record.record_id in by_id:
                    duplicate_ids.add(record.record_id)
                else:
                    by_id[record.record_id] = record
            for key in keys:
                if key in result.failures or key in result.conflicts:
                    continue
                if duplicate_ids:
                    result.conflicts[key] = sorted(set(by_id) | duplicate_ids)
                    continue
                if all_rows and len(by_id) > 1 and len(keys) == 1:
                    result.duplicates[key] = [
                        BitableRecordMatch(row.record_id, row.fields, False, row.shared_url)
                        for row in list(by_id.values())[1:]
                    ]
                if len(by_id) == 1 or key in result.duplicates:
                    record = next(iter(by_id.values()))
                    result.matches[key] = BitableRecordMatch(
                        record_id=record.record_id,
                        fields=record.fields,
                        used_cache=False,
                        shared_url=record.shared_url,
                    )
                elif len(by_id) > 1:
                    result.conflicts[key] = sorted(by_id)
                else:
                    result.missing.add(key)

        result.elapsed_ms = int((perf_counter() - started) * 1000)
        return result


__all__ = [
    "BitableRecordLookupRequest",
    "BitableRecordLookupResult",
    "BitableRecordMatch",
    "TicketBitableRecordLocatorService",
]
