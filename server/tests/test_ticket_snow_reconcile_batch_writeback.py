"""SN 对账附带字段的批量写入、研发状态保护和逐票结果回归。"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableWriteResult
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupResult,
    BitableRecordMatch,
    TicketBitableRecordLocatorService,
)
from modules.ticket.service.sync.ticket_snow_reconcile_writeback_service import (
    SnowReconcileFieldWriteback,
    TicketSnowReconcileWritebackService,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [False, True])
async def test_reconcile_batch_preserves_status_policy_clear_and_partial_results(dry_run):
    """多个工单只定位和更新一次，被保护的研发状态不写，失败决策不消费。"""
    config = {
        "snowPull": {
            "bitableWriteback": {
                "enabled": True,
                "dryRun": dry_run,
                "appToken": "app",
                "tableId": "table",
                "appId": "id",
                "appSecret": "secret",
                "lookup": {"bitableField": "Number", "ticketField": "ticket_no"},
                "fieldMappings": [
                    {"ticketField": "status", "bitableField": "Internal", "valueType": "text"},
                    {
                        "ticketField": "resolved_at",
                        "bitableField": "Resolved",
                        "valueType": "date",
                        "clearWhenEmpty": True,
                    },
                    {"ticketField": "title", "bitableField": "Title", "valueType": "text"},
                ],
            }
        }
    }
    ticket_time = datetime(2026, 1, 1, 9)
    tickets = [
        Ticket(
            ticket_id=i,
            ticket_no=f"INC{i}",
            title="T",
            status="closed",
            resolved_at=ticket_time,
            extra_data={
                "internal_status_sync": {
                    "writebackAllowed": True,
                    "writebackId": f"decision{i}",
                    "targetInternalStatus": "closed",
                }
            },
        )
        for i in range(1, 5)
    ]
    tickets[1].resolved_at = None
    tickets[0].extra_data["external_field_mapping"] = {"handlingRequired": False}
    tickets[1].extra_data = {"external_field_mapping": {"handlingRequired": True, "resolutionClearId": "reopen"}}
    requests = [SnowReconcileFieldWriteback(ticket, frozenset({"status", "resolved_at"})) for ticket in tickets]
    service = MagicMock()
    service.__aenter__ = AsyncMock(return_value=service)
    service.__aexit__ = AsyncMock()
    service.request_count = 4
    service.list_fields = AsyncMock(
        return_value=[{"field_name": "Internal", "type": 1}, {"field_name": "Resolved", "type": 5}]
    )
    service.update_records = AsyncMock(
        return_value={
            "r1": BitableWriteResult("r1", updated=True),
            "r2": BitableWriteResult("r2", reason="failed"),
            "r2b": BitableWriteResult("r2b", updated=True),
        }
    )
    located = BitableRecordLookupResult(
        matches={
            "1": BitableRecordMatch("r1", {"Internal": "processing", "Resolved": None}, False),
            "2": BitableRecordMatch("r2", {"Internal": "manual", "Resolved": 123}, False),
        },
        duplicates={"2": [BitableRecordMatch("r2b", {"Internal": "other", "Resolved": 345}, False)]},
        conflicts={"3": ["a", "b"]},
        missing={"4"},
    )
    db = MagicMock()
    with (
        patch(
            "modules.ticket.service.sync.ticket_snow_reconcile_writeback_service.BitableRecordService",
            return_value=service,
        ),
        patch.object(
            TicketBitableRecordLocatorService, "locate_records", new_callable=AsyncMock, return_value=located
        ) as locator,
        patch(
            "modules.ticket.service.sync.ticket_snow_reconcile_writeback_service.TicketBitableWritebackDao.save_states"
        ) as save,
    ):
        result = await TicketSnowReconcileWritebackService.write_batch_async(db, config=config, requests=requests)
    service.list_fields.assert_awaited_once()
    locator.assert_awaited_once()
    assert result[3].failed and result[4].reason == "record_not_found"
    if dry_run:
        service.update_records.assert_not_called()
        save.assert_not_called()
        assert result[1].reason == result[2].reason == "dry_run"
    else:
        service.update_records.assert_awaited_once()
        updates = {item.record_id: item.fields for item in service.update_records.await_args.args[0]}
        assert updates["r1"]["Internal"] == "closed" and isinstance(updates["r1"]["Resolved"], int)
        assert updates["r2"] == updates["r2b"] == {"Resolved": None}
        assert result[1].updated and result[2].failed
        save.assert_called_once()
        assert save.call_args.args[1][0].state["statusDecisionId"] == "decision1"
