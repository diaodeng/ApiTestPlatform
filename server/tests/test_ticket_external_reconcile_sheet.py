"""SN/SG 以外部结果核验非终态工单，数据库和表格仅提供候选。"""

from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileFocus, TicketServiceNowReconcileDao
from modules.ticket.dao.ticket_sg_tracking_dao import TicketSgTrackingDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableRecord, BitableWriteResult
from modules.ticket.service.sync.ticket_customer_status_writeback_service import TicketCustomerStatusWritebackService
from modules.ticket.service.sync.ticket_external_reconcile_sheet_service import (
    TicketExternalReconcileSheetService as Sheet,
)
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService as Snow
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import TicketSgOtrsOpenPullService as Search
from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from modules.ticket.service.sync.ticket_sg_tracking_service import TicketSgTrackingService as Sg
from modules.ticket.util.ticket_reconcile_number_util import base_number, valid_number


@pytest.fixture
def db():
    """仅使用内存工单表，验证表格独有记录不会落库。"""
    engine = create_engine("sqlite://")
    Ticket.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


@pytest.mark.parametrize("first_ok", [True, False])
@pytest.mark.asyncio
async def test_duplicate_rows_ignore_cache_and_aggregate_failures(first_ok):
    """缓存行无差异也要更新其余行，首行失败不能被下一行成功掩盖。"""
    wb = {
        "enabled": True,
        "dryRun": False,
        "appToken": "a",
        "tableId": "t",
        "appId": "id",
        "appSecret": "s",
        "lookup": {"bitableField": "Number", "ticketField": "ticket_no"},
        "fieldMappings": [{"ticketField": "customerExternalStatus", "bitableField": "State"}],
    }
    ticket = Ticket(
        ticket_id=1,
        ticket_no="INC1",
        extra_data={
            "snow_bitable_writeback": {"recordId": "a"},
            "external_field_mapping": {"customerExternalStatus": "Closed"},
        },
    )
    service = MagicMock(request_count=0)
    service.__aenter__ = AsyncMock(return_value=service)
    service.__aexit__ = AsyncMock()
    service.list_fields = AsyncMock(return_value=[{"field_name": "State", "type": 1}])
    service.search_records = AsyncMock(
        return_value=[
            BitableRecord(key, {"Number": "INC1", "State": state})
            for key, state in [("a", "Closed"), ("b", "Open"), ("c", "")]
        ]
    )
    service.update_records = AsyncMock(
        return_value={"b": BitableWriteResult("b", first_ok, "error"), "c": BitableWriteResult("c", True)}
    )
    with patch(
        "modules.ticket.service.sync.ticket_customer_status_writeback_service.BitableRecordService",
        return_value=service,
    ):
        result = await TicketCustomerStatusWritebackService.write_batch_async(
            config={"snowPull": {"bitableWriteback": wb}}, tickets=[ticket], scene="snow_pull"
        )
    service.get_records.assert_not_called()
    assert {r.record_id: r.fields for r in service.update_records.await_args.args[0]} == {
        "b": {"State": "Closed"},
        "c": {"State": "Closed"},
    }
    assert result[1].failed is not first_ok


@pytest.mark.parametrize("dry", [True, False])
def test_snow_only_sheet_original_first_then_fallback(db, dry):
    """外部原号命中优先，未命中只查一次去后缀号码，未确认不写。"""
    numbers = frozenset({"INC1AB", "INC2X", "INC3"})
    with (
        patch.object(
            Snow,
            "_probe_service_now_records",
            side_effect=[
                {"INC2X": {"number": "INC2X", "state": "Open"}},
                {"INC1": {"number": "INC1", "state": "Closed"}},
            ],
        ) as probe,
        patch.object(Sheet, "write_confirmed", return_value=0) as writer,
    ):
        result = Snow._reconcile_single_table(
            db,
            table="incident",
            table_config={},
            pull_config={},
            reconcile_config={"dryRun": dry},
            instance_url="example",
            request_headers={},
            config={},
            focus=SnowReconcileFocus(numbers, frozenset(), frozenset({"closed"}), numbers),
        )
    assert result["failedCount"] == 0 and result["probedCount"] == 3
    assert probe.call_args_list[1].kwargs["candidate_nos"] == ["INC1"]
    if dry:
        writer.assert_not_called()
    else:
        writer.assert_called_once_with({}, {"INC1AB": "Closed", "INC2X": "Open"}, sg=False)
    assert db.query(Ticket).count() == 0


@pytest.mark.parametrize("dry", [True, False])
def test_sg_sheet_only_and_leading_zero(db, dry):
    """db 为内存库，dry 控制演练。基础号确认缺失才转出，尾号保留原号，不建内部单。"""
    pull = {"handlingMode": "external", "reconcileEnabled": True, "host": "example", "timeoutSec": 3, "dryRun": dry}
    with (
        patch.object(Sheet, "read_pending", return_value=frozenset({"001Ab", "002", "003X"})),
        patch.object(TicketSgOtrsSessionService, "build_http_client", return_value=nullcontext(None)),
        patch.object(Search, "state_by_number", return_value=None) as probe,
        patch.object(Sheet, "write_confirmed", return_value=0) as writer,
    ):
        stats = Sg.run(db, pull=pull, config={}, cookie="", seen=set(), visible_states={"001": "Closed"})
    assert stats["checked"] == 3 and stats["missing"] == 2 and stats["failed"] == 0
    assert [c.args[-1] for c in probe.call_args_list] == ["001Ab", "002", "003X", "003"]
    if dry:
        writer.assert_not_called()
    else:
        assert writer.call_args.args[1] == {"001Ab": "Closed", "002": "transfered"}
    assert db.query(Ticket).count() == 0


def test_sg_sheet_queue_filter_and_unknown(db):
    """用内存库 db 验证按号查询及尾号补查均受队列限制，异常不判转出。"""
    pull = {
        "handlingMode": "external",
        "reconcileEnabled": True,
        "host": "example",
        "timeoutSec": 3,
        "dryRun": False,
        "searchQueues": ["A", "B"],
    }
    client = MagicMock()
    empty = httpx.Response(200, text="TicketNumber;State\n")
    client.post.side_effect = [
        empty,
        httpx.Response(200, text="<html>Login</html>"),
        empty,
        httpx.Response(200, text="TicketNumber;State\n003;Open"),
        httpx.ReadTimeout("timeout"),
    ]
    with (
        patch.object(Sheet, "read_pending", return_value=frozenset({"001", "002", "003X", "004"})),
        patch.object(TicketSgOtrsSessionService, "build_http_client", return_value=nullcontext(client)),
        patch.object(Sheet, "write_confirmed", return_value=0) as writer,
    ):
        stats = Sg.run(db, pull=pull, config={}, cookie="", seen=set(), visible_states={})
    requests = [parse_qs(c.kwargs["content"]) for c in client.post.call_args_list]
    assert [r["TicketNumber"][0] for r in requests] == ["001", "002", "003X", "003", "004"]
    assert all(r["Queues"] == ["A", "B"] for r in requests)
    assert stats["missing"] == 1 and stats["failed"] == 2
    assert writer.call_args.args[1] == {"001": "transfered", "003X": "Open"}
    assert db.query(Ticket).count() == 0


def test_suffix_rejects_partial_or_failed_lookup():
    """禁止把网络错误当成原号缺失，禁止截断人工备注。"""
    assert base_number("001aB") == "001"
    assert not valid_number("INC1-X", False)
    assert not valid_number("INC1A2", False)
    with patch.object(Search, "state_by_number", side_effect=RuntimeError("timeout")) as probe:
        with pytest.raises(RuntimeError):
            Sg.probe_state(None, "", "example", "001A", "", {})
    probe.assert_called_once()


def test_database_and_sheet_union(db):
    """两侧任一非终态都需核验，外部终态不受内部流程状态影响。"""
    for i, number in enumerate(["INC1", "INC2", "INC3", "INC4", "001", "002", "003", "004"], 1):
        state = ["Closed", "Unknown", "", "Closed"][(i - 1) % 4]
        db.add(
            Ticket(
                ticket_id=i,
                ticket_no=number,
                title="t",
                status="closed",
                extra_data={
                    "external_sync": {"sourceSystem": "feishu_bitable_pull"},
                    "external_field_mapping": {"customerExternalStatus": state},
                },
            )
        )
    db.commit()
    terminal = frozenset({"closed", "transfered"})
    sg = TicketSgTrackingDao.external_candidates(db, {}, frozenset({"001R"}), terminal, 10)
    assert {x.number for x in sg} == {"001", "002", "003"}
    sn = TicketServiceNowReconcileDao.list_candidates(
        db,
        prefix="INC",
        statuses=[],
        cutoff=None,
        legacy_enabled=True,
        limit=10,
        terminal_statuses=[],
        terminal_cutoff="",
        focus=SnowReconcileFocus(frozenset({"INC1R"}), frozenset({"open"}), terminal),
    )
    assert {x.ticket_no for x in sn} == {"INC1", "INC2", "INC3"}


def test_sheet_quota_rotates_without_starvation():
    """单轮只允许一张时交替选择，表格游标与拉取隔离。"""
    rotation = {"sheetScope": "test", "dryRun": False}
    with patch("modules.ticket.service.sync.ticket_pull_rotation_service.CACHE_BACKEND", "memory"):
        first = Sheet.select_batch(["INC1"], rotation, 1, 3)
        second = Sheet.select_batch(["INC1"], rotation, 1, 3)
        assert len(first) + len(second) == 1
        assert len(Sheet.select_batch(["INC1", "INC2"], rotation, 5, 5)) == 1
