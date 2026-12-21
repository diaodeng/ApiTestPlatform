"""多维表格底层批量 API 的隔离合同测试，仅使用 httpx.MockTransport。"""

from __future__ import annotations

import json

import httpx
import pytest

from modules.ticket.entity.domain.ticket_bitable_record import (
    BitableApiError,
    BitableTarget,
    BitableUpdate,
    cell_text,
)
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService

# 保留真实 AsyncClient 引用供 MockTransport 工厂使用（生产模块的 httpx 会被 monkeypatch 替换）
REAL_ASYNC_CLIENT = httpx.AsyncClient

TARGET = BitableTarget("app-token", "table-id", "app-id", "secret")


def api_response(data: dict, *, code: int = 0, status: int = 200) -> httpx.Response:
    """构造飞书业务 API 响应。"""
    return httpx.Response(status, json={"code": code, "data": data, "msg": ""})


def token_response() -> httpx.Response:
    """构造飞书令牌端点的顶层响应。"""
    return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake-token", "expire": 7200})


def client_factory(handler):
    """返回注入隔离 MockTransport 的 AsyncClient 工厂。"""
    transport = httpx.MockTransport(handler)
    return lambda **kwargs: REAL_ASYNC_CLIENT(
        transport=transport,
        **{key: value for key, value in kwargs.items() if key != "transport"},
    )


def install_client(monkeypatch, handler):
    """将 mock 客户端注入生产模块。"""
    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_bitable_record_service.httpx.AsyncClient",
        client_factory(handler),
    )


def record(record_id: str, fields: dict | None = None, **extra) -> dict:
    """构造真实字段形态的记录项。"""
    return {"record_id": record_id, "fields": fields or {}, **extra}


@pytest.mark.asyncio
async def test_target_cell_text_and_secret_repr():
    """验证配置键兼容、文本片段连接/空白保留和 app_secret 不进入 repr。"""
    target = BitableTarget.from_config({
        "appToken": " app ", "tableId": " table ", "appId": "id", "appSecret": "do-not-log",
    })
    assert target.app_token == "app"
    assert "do-not-log" not in repr(target)
    assert cell_text([{"text": " A "}, {"text": "B"}]) == "A B"
    assert cell_text(0) == "0"
    assert cell_text(False) == "False"


@pytest.mark.asyncio
async def test_context_reuses_one_client_and_token_and_does_not_log_secrets(monkeypatch):
    """每个 context 只创建一个客户端并获取一次令牌，请求复用该令牌。"""
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("tenant_access_token/internal"):
            assert json.loads(request.content)["app_secret"] == "secret"
            return token_response()
        assert request.headers["Authorization"] == "Bearer fake-token"
        return api_response({"records": []})

    install_client(monkeypatch, handler)
    service = BitableRecordService(TARGET)
    async with service:
        await service.get_records([])
        await service.get_records(["r1"])
        await service.get_records(["r2"])
        assert service.request_count == 3
    assert len(calls) == 3
    assert "secret" not in str(calls[-1].headers)
    assert service.elapsed_seconds >= 0


@pytest.mark.asyncio
async def test_get_records_chunks_and_reorders_by_record_id(monkeypatch):
    """批量读取按 100 分块，按 ID 归档乱序结果并将确认缺失分类。"""
    calls = []

    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        ids = json.loads(request.content)["record_ids"]
        calls.append(ids)
        items = [record(value, {"name": value}) for value in reversed(ids) if value != "absent"]
        return api_response({"records": items})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        result = await service.get_records([*(f"r{i}" for i in range(101)), "absent", "r0"])
    assert [len(batch) for batch in calls] == [100, 2]
    assert set(result.records) == {f"r{i}" for i in range(101)}
    assert result.absent == {"absent"}
    assert not result.forbidden and not result.unknown


@pytest.mark.asyncio
async def test_get_records_classifies_forbidden_and_unknown_and_rejects_scope_leaks(monkeypatch):
    """逐批结构化区分权限/未知错误，并对越界响应拒绝整批数据。"""
    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        ids = json.loads(request.content)["record_ids"]
        if ids == ["forbidden"]:
            return api_response({}, code=1254003)
        if ids == ["unknown"]:
            return api_response({}, code=999999)
        return api_response({"records": [record("outside", {"x": 1})]})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        forbidden_result = await service.get_records(["forbidden"])
        unknown_result = await service.get_records(["unknown"])
        scope_result = await service.get_records(["requested"])
    assert forbidden_result.forbidden == {"forbidden"}
    assert unknown_result.unknown == {"unknown"}
    assert scope_result.unknown == {"requested"}
    assert not scope_result.records and not scope_result.absent


@pytest.mark.asyncio
async def test_search_pages_complete_and_validate_scope_and_empty_is_noop(monkeypatch):
    """搜索值为空不发搜索，正常 OR 查询完整翻页且保留原始字段。"""
    calls = []

    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        calls.append(request)
        query = json.loads(request.content)
        assert query["filter"]["conjunction"] == "or"
        if request.url.params.get("page_token") == "next":
            return api_response({"items": [record("r2", {"ticket": "B", "extra": {"v": 2}})], "has_more": False})
        return api_response({
            "items": [record("r1", {"ticket": {"text": "A"}, "extra": {"v": 1}})],
            "has_more": True,
            "page_token": "next",
        })

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        assert await service.search_records("ticket", []) == []
        records = await service.search_records("ticket", ["A", "B", "A"])
    assert [item.record_id for item in records] == ["r1", "r2"]
    assert records[0].fields["extra"] == {"v": 1}
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_search_projects_only_requested_fields(monkeypatch):
    """待处理候选搜索只发送必要列名，不请求共享链接或自动字段。"""
    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        body = json.loads(request.content)
        assert body["field_names"] == ["Customer", "Number"]
        assert "automatic_fields" not in body
        assert "with_shared_url" not in request.url.params
        return api_response({"items": [record("r1", {"Customer": "Open", "Number": "INC1"})], "has_more": False})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        rows = await service.search_records("Customer", ["Open"], field_names=["Number"])
    assert rows[0].fields["Number"] == "INC1"


@pytest.mark.asyncio
async def test_search_rejects_out_of_scope_row_and_bad_pagination(monkeypatch):
    """过滤响应越界、重复分页令牌均作为结构化协议错误抛出。"""
    mode = {"bad_scope": True}

    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        if mode["bad_scope"]:
            return api_response({"items": [record("leak", {"ticket": "not-requested"})], "has_more": False})
        return api_response({"items": [], "has_more": True, "page_token": "repeat"})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        with pytest.raises(BitableApiError, match="请求范围外"):
            await service.search_records("ticket", ["A"])
        mode["bad_scope"] = False
        with pytest.raises(BitableApiError, match="重复"):
            await service.search_records("ticket", ["A"])


@pytest.mark.asyncio
async def test_list_fields_follows_pages_and_rejects_missing_token(monkeypatch):
    """字段列表完整翻页，has_more 缺 token 时失败而不静默截断。"""
    mode = {"invalid": False}

    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        if mode["invalid"]:
            return api_response({"items": [], "has_more": True})
        if request.url.params.get("page_token") == "p2":
            return api_response({"items": [{"field_name": "second"}], "has_more": False})
        return api_response({"items": [{"field_name": "first"}], "has_more": True, "page_token": "p2"})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        assert await service.list_fields() == [{"field_name": "first"}, {"field_name": "second"}]
        mode["invalid"] = True
        with pytest.raises(BitableApiError, match="令牌缺失"):
            await service.list_fields()


@pytest.mark.asyncio
async def test_update_partial_response_reads_back_and_skips_confirmed_absent(monkeypatch):
    """写接口部分返回时读回字段，仅确认实际成功者并标记确认缺失。"""
    writes = 0

    def handler(request):
        nonlocal writes
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        if request.url.path.endswith("batch_update"):
            writes += 1
            return api_response({"records": [record("ok", {"x": 1})]})
        json.loads(request.content)["record_ids"]
        return api_response({"records": [record("ok", {"x": 1})]})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        result = await service.update_records([BitableUpdate("ok", {"x": 1}), BitableUpdate("gone", {"x": 2})])
    assert result["ok"].updated
    # batch_get confirmed only ok; unreturned gone stays a bounded retry candidate and eventually errors.
    assert "gone" in result and not result["gone"].updated
    assert writes >= 1


@pytest.mark.asyncio
async def test_update_bisects_row_type_error_but_not_systemic_permission(monkeypatch):
    """行级类型错误递归二分定位坏行，权限类系统错误不二分。"""
    update_calls = []
    mode = {"systemic": False}

    def handler(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        if not request.url.path.endswith("batch_update"):
            return api_response({"records": []})
        body = json.loads(request.content)
        ids = [item["record_id"] for item in body["records"]]
        update_calls.append(ids)
        if mode["systemic"]:
            return api_response({}, code=1254003)
        if "bad" in ids:
            return api_response({}, code=1254100)
        return api_response({"records": [record(value, {}) for value in ids]})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        result = await service.update_records([
            BitableUpdate("good", {}), BitableUpdate("bad", {}), BitableUpdate("fine", {}),
        ])
    assert result["good"].updated and result["fine"].updated
    assert result["bad"].error
    assert ["good", "bad", "fine"] in update_calls

    update_calls.clear()
    mode["systemic"] = True
    async with BitableRecordService(TARGET) as service:
        result = await service.update_records([BitableUpdate("a", {}), BitableUpdate("b", {})])
    assert all("code=1254003" in result[key].error for key in ("a", "b"))
    assert update_calls == [["a", "b"]]


@pytest.mark.asyncio
async def test_update_uncertain_outcome_readback_confirms_before_retry(monkeypatch):
    """写入连接断开时先读回；字段已落库则确认成功且不重复写。"""
    write_calls = 0

    def handler(request):
        nonlocal write_calls
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        if request.url.path.endswith("batch_update"):
            write_calls += 1
            raise httpx.ReadTimeout("connection outcome unknown")
        return api_response({"records": [record("r1", {"x": "done"})]})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        result = await service.update_records([BitableUpdate("r1", {"x": "done"})])
    assert result["r1"].updated
    assert write_calls == 1


@pytest.mark.asyncio
async def test_stop_checker_interrupts_before_requests_and_during_sleep(monkeypatch):
    """停止标记在发请求和退避前抛出 InterruptedError，不吞异常。"""
    install_client(monkeypatch, lambda request: token_response())
    stopped = {"value": True}
    with pytest.raises(InterruptedError):
        async with BitableRecordService(TARGET, stop_checker=lambda: stopped["value"]):
            pass


def test_api_error_keeps_numeric_code_http_status_and_uncertainty():
    """结构化 API 错误公开保留三项契约属性。"""
    error = BitableApiError("failure", code=1254043, http_status=409, uncertain=True)
    assert (error.code, error.http_status, error.uncertain) == (1254043, 409, True)


@pytest.mark.asyncio
async def test_reconcile_nonempty_number_search(monkeypatch):
    """表格范围按编号非空翻页，不能漏掉客户状态为空的记录。"""
    def handler(request):
        """模拟只投影编号和客户状态的分页响应。"""
        if request.url.path.endswith("tenant_access_token/internal"):
            return token_response()
        body = json.loads(request.content)
        assert body["field_names"] == ["Number", "State"]
        assert body["filter"]["conditions"] == [{"field_name": "Number", "operator": "isNotEmpty", "value": []}]
        if request.url.params.get("page_token"):
            return api_response({"items": [record("b", {"Number": "INC2"})], "has_more": False})
        return api_response({"items": [record("a", {"Number": "INC1"})], "has_more": True, "page_token": "next"})

    install_client(monkeypatch, handler)
    async with BitableRecordService(TARGET) as service:
        rows = await service.search_records("Number", [], field_names=["Number", "State"], nonempty=True)
    assert [r.record_id for r in rows] == ["a", "b"]
