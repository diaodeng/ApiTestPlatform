"""已有多维表格记录的客户状态批量核验与回写。"""

from dataclasses import dataclass
from typing import Any

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget, BitableUpdate, cell_text
from modules.ticket.service.sync.ticket_bitable_record_locator_service import TicketBitableRecordLocatorService
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.util.ticket_bitable_writeback_util import (
    read_ticket_field_text,
    resolve_ticket_bitable_writeback_runtime_config,
)
from utils.log_util import logger


@dataclass(frozen=True)
class CustomerStatusWritebackResult:
    """逐票回写结果，用于轮转、失败留痕及任务汇总。"""

    reason: str
    updated: bool = False
    failed: bool = False


class TicketCustomerStatusWritebackService:
    """使用单次元数据读取、批量定位、差异更新，独立于 SLA 和其它字段。"""

    @staticmethod
    def customer_mapping(pull: dict[str, Any]) -> dict[str, Any] | None:
        """支持历史的扩展字段路径配置，客户状态列不与研发状态列混用。"""
        for item in (pull.get("bitableWriteback") or {}).get("fieldMappings") or []:
            name = str(item.get("ticketField") or item.get("internalField") or "")
            if name.replace(".", "_").casefold() in {
                "customerexternalstatus",
                "external_field_mapping_customerexternalstatus",
            }:
                return item
        return None

    @classmethod
    async def write_batch_async(
        cls,
        *,
        config: dict[str, Any],
        tickets: list[Ticket],
        scene: str,
    ) -> dict[int, CustomerStatusWritebackResult]:
        """逐行核验同号记录；无差异、演练和未找到记录均不写。"""
        if not tickets:
            return {}
        pull = config.get("sgPull" if scene == "sg_pull" else "snowPull") or {}
        wb = pull.get("bitableWriteback") or {}
        mapping = cls.customer_mapping(pull)
        if not wb.get("enabled") or not mapping:
            return {}
        field = str(mapping.get("bitableField") or "").strip()
        runtime = resolve_ticket_bitable_writeback_runtime_config(config, wb)
        if not field or not runtime.get("appToken") or not runtime.get("tableId"):
            return {t.ticket_id: CustomerStatusWritebackResult("missing_target_or_field", failed=True) for t in tickets}
        target = BitableTarget.from_config(runtime)
        lookup = dict(wb.get("lookup") or {})
        # 沿用已有定位模式、字段和共享缓存验证，不对表格工单号进行改写。
        if not field or not target.app_token or not target.table_id or not target.app_id or not target.app_secret:
            return {t.ticket_id: CustomerStatusWritebackResult("missing_target_or_field", failed=True) for t in tickets}
        lookup_key = str(lookup.get("ticketField") or "ticket_no")
        results: dict[int, CustomerStatusWritebackResult] = {}
        try:
            async with BitableRecordService(target) as service:
                fields = await service.list_fields()
                meta = next((f for f in fields if str(f.get("field_name") or "").strip() == field), None)
                if not meta or str(meta.get("type")) not in {"1", "3"}:
                    return {
                        t.ticket_id: CustomerStatusWritebackResult("invalid_customer_status_field", failed=True)
                        for t in tickets
                    }
                choices = (
                    {
                        str(item.get("name") or "").strip()
                        for item in (meta.get("property") or {}).get("options") or []
                        if isinstance(item, dict)
                    }
                    if str(meta.get("type")) == "3"
                    else set()
                )
                requests = [
                    TicketBitableRecordLocatorService.build_request(
                        t, str(t.ticket_id), read_ticket_field_text(t, lookup_key)
                    )
                    for t in tickets
                ]
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service,
                    lookup=lookup,
                    reconcile_numbers=True,
                    requests=requests,
                )
                record_owners: dict[str, list[int]] = {}
                for t in tickets:
                    key = str(t.ticket_id)
                    for match in [located.matches.get(key), *located.duplicates.get(key, [])]:
                        if match:
                            record_owners.setdefault(match.record_id, []).append(t.ticket_id)
                updates: list[BitableUpdate] = []
                owners: dict[str, int] = {}
                for t in tickets:
                    key = str(t.ticket_id)
                    facts = (t.extra_data or {}).get("external_field_mapping") or {}
                    raw = str(facts.get("customerExternalStatus") or "").strip()
                    for match in [located.matches.get(key), *located.duplicates.get(key, [])]:
                        if t.ticket_id in results and results[t.ticket_id].failed:
                            continue
                        if not raw:
                            results[t.ticket_id] = CustomerStatusWritebackResult("customer_status_unavailable")
                        elif key in located.failures or key in located.conflicts:
                            results[t.ticket_id] = CustomerStatusWritebackResult(
                                located.failures.get(key) or "record_lookup_conflict",
                                failed=True,
                            )
                        elif match is None:
                            results[t.ticket_id] = CustomerStatusWritebackResult(
                                "record_not_found" if key in located.missing else "record_lookup_incomplete",
                                failed=key not in located.missing,
                            )
                        elif len(record_owners[match.record_id]) != 1:
                            results[t.ticket_id] = CustomerStatusWritebackResult("record_id_shared", failed=True)
                        else:
                            current = cell_text(match.fields.get(field)).strip()
                            value = str((mapping.get("valueMap") or {}).get(raw) or raw).strip()
                            if current == value:
                                results[t.ticket_id] = CustomerStatusWritebackResult("no_diff")
                            elif mapping.get("fillIfEmpty") and current:
                                results[t.ticket_id] = CustomerStatusWritebackResult("fill_if_empty")
                            elif choices and value not in choices:
                                results[t.ticket_id] = CustomerStatusWritebackResult(
                                    "single_select_option_missing", failed=True
                                )
                            elif wb.get("dryRun", True):
                                results[t.ticket_id] = CustomerStatusWritebackResult("dry_run")
                            else:
                                updates.append(BitableUpdate(match.record_id, {field: value}))
                                owners[match.record_id] = t.ticket_id
                if updates:
                    written = await service.update_records(updates)
                    for record_id, ticket_id in owners.items():
                        item = written.get(record_id)
                        ok = bool(item and item.updated)
                        if ticket_id in results and results[ticket_id].failed:
                            continue
                        results[ticket_id] = CustomerStatusWritebackResult(
                            "updated" if ok else (item.reason if item else "missing_write_result"),
                            updated=ok,
                            failed=not ok,
                        )
                logger.info(
                    f"客户状态批量回写: scene={scene}, tickets={len(tickets)}, "
                    f"updated={sum(r.updated for r in results.values())}, "
                    f"failed={sum(r.failed for r in results.values())}, requests={service.request_count}"
                )
        except Exception as exc:
            logger.warning(f"客户状态批量回写失败: scene={scene}, error={exc}")
            for t in tickets:
                results[t.ticket_id] = CustomerStatusWritebackResult(str(exc), failed=True)
        return results
