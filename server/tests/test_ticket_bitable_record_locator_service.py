from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from modules.ticket.entity.domain.ticket_bitable_record import BitableReadResult, BitableRecord, BitableTarget
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupRequest,
    TicketBitableRecordLocatorService,
)


class _Service:
    """定位器测试用最小 BitableRecordService 替身。"""

    def __init__(self, *, reads=None, searches=None, read_error=None, search_error=None):
        self.target = BitableTarget("app", "table")
        self.request_count = 0
        self.reads = reads or BitableReadResult()
        self.searches = searches or []
        self.read_error = read_error
        self.search_error = search_error
        self.get_records = AsyncMock(side_effect=self._get_records)
        self.search_records = AsyncMock(side_effect=self._search_records)

    async def _get_records(self, record_ids):
        self.request_count += 1
        if self.read_error:
            raise self.read_error
        return self.reads

    async def _search_records(self, field_name, values):
        self.request_count += 1
        if self.search_error:
            raise self.search_error
        return self.searches


def _req(key="ticket-1", value="INC-1", **kwargs):
    return BitableRecordLookupRequest(key, value, **kwargs)


def _record(record_id="rec-1", value="INC-1"):
    return BitableRecord(record_id, {"编号": value})


def _cache(record_id="rec-1", app="app", table="table"):
    return BitableReadResult(records={record_id: BitableRecord(record_id, {"编号": "INC-1"})})


@pytest.mark.asyncio
async def test_valid_scoped_cache_skips_search():
    service = _Service(reads=_cache())
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号", "mode": "field_match"},
        requests=[_req(cached_record_id="rec-1", cached_app_token="app", cached_table_id="table")],
    )
    assert result.matches["ticket-1"].used_cache
    service.search_records.assert_not_awaited()
    assert result.request_count == 1


@pytest.mark.asyncio
async def test_legacy_cache_mismatch_searches_and_refreshes():
    service = _Service(
        reads=BitableReadResult(records={"rec-1": BitableRecord("rec-1", {"编号": "INC-OLD"})}),
        searches=[_record("rec-2")],
    )
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号", "mode": "field_match"},
        requests=[_req(cached_record_id="rec-1")],
    )
    assert result.matches["ticket-1"].record_id == "rec-2"
    assert not result.matches["ticket-1"].used_cache


@pytest.mark.asyncio
async def test_scoped_record_id_cache_keeps_record_when_lookup_value_changed():
    service = _Service(reads=_cache())
    req = _req(value="INC-EDITED", cached_record_id="rec-1", cached_app_token="app", cached_table_id="table")
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号", "mode": "record_id"}, requests=[req],
    )
    assert result.matches["ticket-1"].record_id == "rec-1"
    service.search_records.assert_not_awaited()


@pytest.mark.asyncio
async def test_field_match_scoped_cache_with_changed_value_refreshes():
    service = _Service(reads=_cache(), searches=[_record("rec-2", "INC-EDITED")])
    req = _req(value="INC-EDITED", cached_record_id="rec-1", cached_app_token="app", cached_table_id="table")
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号", "mode": "field_match"}, requests=[req],
    )
    assert result.matches["ticket-1"].record_id == "rec-2"


@pytest.mark.asyncio
async def test_absent_cache_falls_back_to_search():
    service = _Service(reads=BitableReadResult(absent={"rec-1"}), searches=[_record("rec-2")])
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号"}, requests=[_req(cached_record_id="rec-1")],
    )
    assert result.matches["ticket-1"].record_id == "rec-2"


@pytest.mark.parametrize("state", ["unknown", "forbidden"])
@pytest.mark.asyncio
async def test_cached_unknown_or_forbidden_is_failure_not_missing(state):
    kwargs = {state: {"rec-1"}}
    service = _Service(reads=BitableReadResult(**kwargs))
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号"}, requests=[_req(cached_record_id="rec-1")],
    )
    assert "ticket-1" in result.failures
    assert "ticket-1" not in result.missing
    service.search_records.assert_not_awaited()


@pytest.mark.asyncio
async def test_multi_match_is_conflict_not_match():
    service = _Service(searches=[_record("rec-1"), _record("rec-2")])
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号"}, requests=[_req()],
    )
    assert result.conflicts == {"ticket-1": ["rec-1", "rec-2"]}
    assert not result.matches


@pytest.mark.asyncio
async def test_duplicate_cache_id_is_conflict_for_both_tickets():
    service = _Service(reads=_cache(), searches=[_record()])
    requests = [
        _req("ticket-1", cached_record_id="rec-1", cached_app_token="app", cached_table_id="table"),
        _req("ticket-2", cached_record_id="rec-1", cached_app_token="app", cached_table_id="table"),
    ]
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号"}, requests=requests,
    )
    assert result.conflicts == {"ticket-1": ["rec-1"], "ticket-2": ["rec-1"]}
    service.get_records.assert_not_awaited()
    service.search_records.assert_not_awaited()


@pytest.mark.asyncio
async def test_interrupted_error_propagates():
    service = _Service(read_error=InterruptedError("stop"))
    with pytest.raises(InterruptedError):
        await TicketBitableRecordLocatorService.locate_records(
            service=service, lookup={"bitableField": "编号"}, requests=[_req(cached_record_id="rec-1")],
        )


@pytest.mark.asyncio
async def test_api_search_error_is_failure_not_missing():
    service = _Service(search_error=RuntimeError("forbidden"))
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号"}, requests=[_req()],
    )
    assert "ticket-1" in result.failures
    assert "ticket-1" not in result.missing


@pytest.mark.asyncio
async def test_cross_table_cache_not_reused_or_preferred():
    service = _Service(reads=_cache(), searches=[_record("rec-2")])
    req = _req(cached_record_id="rec-1", cached_app_token="another-app", cached_table_id="another-table")
    result = await TicketBitableRecordLocatorService.locate_records(
        service=service, lookup={"bitableField": "编号", "mode": "record_id"}, requests=[req],
    )
    assert result.matches["ticket-1"].record_id == "rec-2"
    service.get_records.assert_not_awaited()


def test_build_request_snapshots_writeback_cache_without_mutating_ticket():
    ticket = SimpleNamespace(extra_data={"snow_bitable_writeback": {
        "recordId": "rec-1", "appToken": "app", "tableId": "table",
    }})
    request = TicketBitableRecordLocatorService.build_request(ticket, "key", "  INC-1  ")
    assert request == _req("key", "INC-1", cached_record_id="rec-1", cached_app_token="app", cached_table_id="table")
    assert ticket.extra_data["snow_bitable_writeback"]["recordId"] == "rec-1"


def test_cell_text_joins_rich_text_fragments():
    from modules.ticket.entity.domain.ticket_bitable_record import cell_text

    assert cell_text([{"text": " INC"}, {"text": "-1 "}]) == "INC-1"
