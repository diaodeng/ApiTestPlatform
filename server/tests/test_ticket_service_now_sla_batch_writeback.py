"""SLA 批量写回服务回归；网络与记录定位由可验证的客户端契约桩隔离。"""

import asyncio
from unittest.mock import MagicMock

import pytest

from modules.ticket.entity.domain.ticket_bitable_record import BitableWriteResult
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupResult,
    BitableRecordMatch,
)
from modules.ticket.service.sync.ticket_service_now_sla_writeback_service import (
    TicketServiceNowSlaWritebackRequest,
)
from modules.ticket.service.sync.ticket_service_now_sla_writeback_service import (
    TicketServiceNowSlaWritebackService as Writeback,
)
from modules.ticket.util.ticket_service_now_sla_util import TrackedSlaTicket

FIELD = "SLA Remaining"


class FakeBitableService:
    """模拟真实异步 context 的元数据、更新与停止检查契约。"""

    instance = None
    next_write_results = {}

    def __init__(self, target, *, stop_checker=None):
        self.target = target
        self.stop_checker = stop_checker
        self.request_count = 1
        self.metadata_calls = 0
        self.update_calls = []
        FakeBitableService.instance = self
        self.write_results = dict(FakeBitableService.next_write_results)
        FakeBitableService.next_write_results = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def list_fields(self):
        self.metadata_calls += 1
        self.request_count += 1
        return [{"field_name": FIELD, "type": 1}]

    async def update_records(self, updates):
        self.update_calls.append(updates)
        self.request_count += 1
        if self.write_results:
            return self.write_results
        return {item.record_id: BitableWriteResult(item.record_id, updated=True) for item in updates}


def _input(ticket_id, *, value="new", cached=""):
    """构造单票请求和不含 ORM 对象的定位键。"""
    tracked = TrackedSlaTicket(
        ticket_id=ticket_id,
        ticket_no=f"INC{ticket_id}",
        table="incident",
        sys_id=f"sys-{ticket_id}",
        extra_data={"snow_bitable_writeback": {"recordId": cached, "appToken": "app", "tableId": "table"}},
    )
    lookup = Writeback.build_lookup_request(tracked, tracked, str(ticket_id))
    return TicketServiceNowSlaWritebackRequest(ticket_id, tracked, value, lookup)


def _config():
    """返回可用的独立目标凭证与定位字段配置。"""
    return {
        "snowPull": {
            "bitableWriteback": {
                "appToken": "app",
                "tableId": "table",
                "appId": "id",
                "appSecret": "secret",
                "lookup": {"bitableField": "TicketNo"},
            }
        }
    }


def _located(requests, *, current="old", matched=None):
    """构造 locator 的成功唯一匹配回执。"""
    matches = {}
    for request in requests:
        record_id = (matched or {}).get(request.key, f"rec-{request.key}")
        matches[request.key] = BitableRecordMatch(
            record_id=record_id,
            fields={"TicketNo": request.lookup_value, FIELD: current},
            used_cache=bool(request.cached_record_id and request.cached_record_id == record_id),
        )
    return BitableRecordLookupResult(matches=matches, request_count=1)


def _patch_batch(monkeypatch, locators=None):
    """注入内存 Bitable client、locator 回执与缓存 DAO。"""
    FakeBitableService.instance = None
    FakeBitableService.next_write_results = {}
    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_service_now_sla_writeback_service.BitableRecordService",
        FakeBitableService,
    )
    calls = []
    outcomes = list(locators or [])

    async def locate_records(*, service, lookup, requests):
        calls.append((lookup, list(requests)))
        if outcomes:
            outcome = outcomes.pop(0)
            return outcome(requests) if callable(outcome) else outcome
        return _located(requests)

    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_service_now_sla_writeback_service.TicketBitableRecordLocatorService.locate_records",
        locate_records,
    )
    cache_saves = []
    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_service_now_sla_writeback_service.TicketBitableWritebackDao.save_states",
        lambda db, states: cache_saves.append(states),
    )
    return calls, cache_saves


def _run(requests, *, dry_run=False, stop_checker=None, config=None):
    """同步执行 async 批量入口，模拟调度器的 event loop 边界。"""
    return asyncio.run(
        Writeback.write_batch_async(
            db=MagicMock(),
            config=config or _config(),
            requests=requests,
            bitable_field=FIELD,
            dry_run=dry_run,
            stop_checker=stop_checker,
        )
    )


def test_metadata_once_two_tickets_one_batch_write_and_cache(monkeypatch):
    """两个工单共享一次元数据读取和一次批量更新，并分别保存定位缓存。"""
    _, cache_saves = _patch_batch(monkeypatch)
    result = _run([_input(1), _input(2)])
    client = FakeBitableService.instance
    assert client.metadata_calls == 1
    assert len(client.update_calls) == 1
    assert [(item.record_id, item.fields) for item in client.update_calls[0]] == [
        ("rec-1", {FIELD: "new"}),
        ("rec-2", {FIELD: "new"}),
    ]
    assert result.by_ticket_id[1].updated is True
    assert result.by_ticket_id[2].updated is True
    assert len(result.by_ticket_id) == 2
    assert result.request_count >= 3
    assert len(cache_saves) == 1
    assert len(cache_saves[0]) == 2


def test_write_partial_error_is_failed_and_cache_is_preserved(monkeypatch):
    """逐票写入失败可见为 failed 且定位成功的缓存仍留存。"""
    _, cache_saves = _patch_batch(monkeypatch)
    FakeBitableService.next_write_results = {
        "rec-1": BitableWriteResult("rec-1", updated=True),
        "rec-2": BitableWriteResult("rec-2", error="denied"),
    }
    result = _run([_input(1), _input(2)])
    assert result.by_ticket_id[1].updated is True
    assert result.by_ticket_id[2].failed is True
    assert result.by_ticket_id[2].phase == "writeback"
    assert len(cache_saves) == 1
    assert len(cache_saves[0]) == 2


def test_absent_write_clears_cache_then_relocates_once(monkeypatch):
    """明确 absent 会清除旧缓存、强制重新定位一次并再次核对文本差异。"""
    def first(requests):
        return _located(requests, current="old")

    def second(requests):
        return _located(requests, current="new")

    locator_calls, cache_saves = _patch_batch(monkeypatch, [first, second])
    request = _input(1, cached="rec-1")
    FakeBitableService.next_write_results = {"rec-1": BitableWriteResult("rec-1", reason="record_absent")}
    result = _run([request])
    assert len(locator_calls) == 2
    assert len(cache_saves) == 3
    assert cache_saves[1][0].state["recordId"] == ""
    assert result.by_ticket_id[1].no_diff is True
    assert len(FakeBitableService.instance.update_calls) == 1
    assert locator_calls[1][1][0].cached_record_id == ""


def test_dry_run_does_not_write_or_save_cache(monkeypatch):
    """演练可计算差异，但不发 update_records 且不保存 DB 缓存。"""
    _, cache_saves = _patch_batch(monkeypatch)
    result = _run([_input(1)], dry_run=True)
    assert result.by_ticket_id[1].reason == "would_update"
    assert FakeBitableService.instance.update_calls == []
    assert cache_saves == []


def test_stop_before_http_is_normal_stop_without_failure(monkeypatch):
    """停止检查命中时不请求远端也不产生虚假失败。"""
    _patch_batch(monkeypatch)
    with pytest.raises(InterruptedError):
        _run([_input(1)], stop_checker=lambda: True)


def test_missing_credentials_is_failure_without_legacy_fallback(monkeypatch):
    """缺少应用凭证返回稳定配置失败，不走逐票旧回写入口。"""
    _patch_batch(monkeypatch)
    config = _config()
    config["snowPull"]["bitableWriteback"].pop("appSecret")
    result = _run([_input(1)], config=config)
    assert result.by_ticket_id[1].failed is True
    assert result.by_ticket_id[1].reason == "missing_bitable_credentials"
    assert FakeBitableService.instance is None


def test_conflicting_tickets_sharing_record_are_skipped(monkeypatch):
    """两个工单命中同一 recordId 时冲突跳过，不覆盖 update owner。"""
    _patch_batch(monkeypatch, [lambda requests: _located(requests, matched={"1": "same", "2": "same"})])
    result = _run([_input(1), _input(2)])
    assert result.by_ticket_id[1].conflict is True
    assert result.by_ticket_id[2].conflict is True
    assert FakeBitableService.instance.update_calls == []


async def _list_fields_with_type(self, column_type):
    """按指定飞书列类型返回元数据（async 方法桩）。"""
    return [{"field_name": FIELD, "type": column_type}]


def test_number_column_no_diff_and_numeric_write(monkeypatch):
    """数字列（type=2）：文本现值 5230.0 与待写 "5230" 数字口径视为无差异；差异时写 float。"""
    # 第一轮：现值相同 → no_diff 不写
    _patch_batch(monkeypatch, [lambda requests: _located(requests, current=5230.0)])
    monkeypatch.setattr(FakeBitableService, "list_fields", lambda self: _list_fields_with_type(self, "2"))
    result = _run([_input(1, value="5230")])
    assert result.by_ticket_id[1].no_diff is True
    assert FakeBitableService.instance.update_calls == []
    # 第二轮：现值不同 → 写 float
    _patch_batch(monkeypatch)
    monkeypatch.setattr(FakeBitableService, "list_fields", lambda self: _list_fields_with_type(self, "2"))
    result = _run([_input(1, value="42")])
    updates = FakeBitableService.instance.update_calls
    assert updates and updates[0][0].fields == {FIELD: 42.0}
    assert result.by_ticket_id[1].updated is True


def test_date_column_and_number_null(monkeypatch):
    """统一日期写毫秒，无 SLA 时清空数字，不把空误判为零。"""
    _patch_batch(monkeypatch)
    for kind, value, expected in [("5", "1970-01-01T00:00:01+00:00", 1000), ("2", "", None), ("2", "0", 0)]:
        monkeypatch.setattr(FakeBitableService, "list_fields", lambda self, k=kind: _list_fields_with_type(self, k))
        result = _run([_input(1, value=value)])
        assert result.by_ticket_id[1].updated
        assert FakeBitableService.instance.update_calls[0][0].fields == {FIELD: expected}


def test_number_column_unsupported_type_still_rejected(monkeypatch):
    """数字以外的非文本类型（如 17）仍拒绝并跳过。"""
    _patch_batch(monkeypatch)
    monkeypatch.setattr(FakeBitableService, "list_fields", lambda self: _list_fields_with_type(self, "17"))
    result = _run([_input(1)])
    assert result.by_ticket_id[1].skipped is True
    assert result.by_ticket_id[1].reason == "target_field_not_text_or_number"
    assert FakeBitableService.instance.update_calls == []
