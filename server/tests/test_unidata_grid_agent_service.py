"""生产查询执行节点池单元测试：类型归一、节点选择、派发重试、响应校验与编排分流（Agent 通道全部打桩）。"""
import pytest

from module_qtr.service import agent_service as agent_service_module
from module_qtr.service.agent_service import AgentResponseEnum, AgentResponseWebUI, HandleResponse
from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.entity.vo.unidata_datasource_vo import UnidataDatasourceSaveModel
from modules.unidata.entity.vo.unidata_vo import UnidataQueryRequestModel, UnidataQueryResultModel
from modules.unidata.service import unidata_grid_agent_service as grid_module
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_engine_service import UnidataEngineService
from modules.unidata.service.unidata_query_service import UnidataQueryService
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_UNIDATA_GRID,
    is_db_source_type,
    is_gateway_request_type,
    sqlglot_dialect_of,
)


class _FakeDb:
    """审计 DAO 桩：捕获 add 对象与 execute 语句，用于断言审计状态流转。"""

    def __init__(self):
        self.added = []
        self.executed = []
        self.commits = 0

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        return None

    async def commit(self):
        self.commits += 1

    async def execute(self, stmt):
        self.executed.append(stmt)

        class _Result:
            rowcount = 1

        return _Result()


def _grid_source() -> UnidataDatasource:
    """构造不入库的执行节点类型数据源实体桩。"""
    return UnidataDatasource(
        code="prod",
        name="生产大数据",
        source_type=DATASOURCE_TYPE_UNIDATA_GRID,
        base_url="https://open-d.rta-os.com",
        workbench_code="ddw_order",
        credential_binding_id="7",
    )


def _set_online_agents(*codes, capable: bool = True):
    """重写 Agent 在线注册表内容（grid 服务按引用共享同一 dict/set 对象）。

    :param capable: True 时同步注册执行节点能力（模拟新版客户端连接后上报 grid_register，
                    主机名暂空，由「在线 ∩ 已注册」过滤逻辑覆盖）
    """
    agent_service_module.agents.clear()
    agent_service_module.agents.update({code: object() for code in codes})
    agent_service_module.grid_capable_agents.clear()
    if capable:
        agent_service_module.grid_capable_agents.update(dict.fromkeys(codes, ""))


def _stub_credential(monkeypatch, headers=None):
    """打桩统一凭证投影：返回固定鉴权头。"""

    async def _fake(cls, db, binding_id, target_url=None):
        return headers if headers is not None else {"Authorization": "Bearer test-key"}

    monkeypatch.setattr(grid_module.CredentialResolveService, "resolve_http_headers", staticmethod(_fake))


def _ok_response(payload: dict) -> HandleResponse:
    """构造节点执行成功（网关 HTTP 200）的 HandleResponse（统一走生产构造器 handle_response）。"""
    return agent_service_module.handle_response(
        (
            AgentResponseEnum.SUCCESS.value,
            AgentResponseWebUI(success=True, data={"status_code": 200, "body": payload, "elapsed_ms": 5}),
            "操作成功",
        )
    )


def _stmt_params(stmt):
    """提取语句的绑定参数（用于断言审计回写状态）；无法编译时返回空 dict。"""
    try:
        return dict(stmt.compile().params or {})
    except Exception:
        return {}


def _finish_params(db: _FakeDb):
    """从捕获的语句中筛出审计回写（UPDATE）参数列表。"""
    return [_stmt_params(stmt) for stmt in db.executed if "UPDATE" in str(stmt).upper()]


# ---------------------------------------------------------------- 类型归一与配置校验


def test_grid_type_is_gateway_request_type():
    """执行节点类型属网关协议家族（引擎探测/权限树开放），非 DBAPI 直连，方言为 Spark。"""
    assert is_gateway_request_type(DATASOURCE_TYPE_UNIDATA_GRID) is True
    assert is_gateway_request_type("unidata") is True
    assert is_gateway_request_type("mysql") is False
    assert is_db_source_type(DATASOURCE_TYPE_UNIDATA_GRID) is False
    assert sqlglot_dialect_of(DATASOURCE_TYPE_UNIDATA_GRID) == "spark"


def test_validate_typed_fields_grid_requires_gateway_fields():
    """执行节点类型按网关字段校验（地址/工作台/凭证绑定），默认引擎非必填。"""
    base = {"sourceCode": "prod", "sourceName": "生产大数据", "sourceType": "unidata_grid"}
    with pytest.raises(ValueError, match="网关地址"):
        UnidataDatasourceService.validate_typed_fields(UnidataDatasourceSaveModel(**base))
    with pytest.raises(ValueError, match="工作台"):
        UnidataDatasourceService.validate_typed_fields(
            UnidataDatasourceSaveModel(**{**base, "baseUrl": "https://open-d.rta-os.com"})
        )
    with pytest.raises(ValueError, match="凭证绑定"):
        UnidataDatasourceService.validate_typed_fields(
            UnidataDatasourceSaveModel(**{**base, "baseUrl": "https://open-d.rta-os.com", "workbenchCode": "ddw_order"})
        )
    UnidataDatasourceService.validate_typed_fields(
        UnidataDatasourceSaveModel(
            **{**base, "baseUrl": "https://open-d.rta-os.com", "workbenchCode": "ddw_order", "credentialBindingId": "7"}
        )
    )


# ---------------------------------------------------------------- 节点选择与派发


def test_pick_agent_excludes_tried_and_requires_online(monkeypatch):
    _set_online_agents("agent-a", "agent-b")
    monkeypatch.setattr(grid_module.random, "choice", lambda seq: seq[0])
    assert grid_module.UnidataGridAgentService._pick_agent({"agent-a"}) == "agent-b"
    with pytest.raises(ValueError, match="没有支持生产查询"):
        grid_module.UnidataGridAgentService._pick_agent({"agent-a", "agent-b"})
    _set_online_agents()
    with pytest.raises(ValueError, match="没有支持生产查询"):
        grid_module.UnidataGridAgentService._pick_agent(set())


def test_pick_agent_skips_online_but_uncapable_clients(monkeypatch):
    """旧版本客户端在线但未注册能力：不参与派发（用户反馈场景：找到了也转发不了）。"""
    _set_online_agents("new-agent")
    agent_service_module.agents["old-agent"] = object()  # 在线但未注册执行节点能力
    monkeypatch.setattr(grid_module.random, "choice", lambda seq: seq[0])
    assert grid_module.UnidataGridAgentService._pick_agent(set()) == "new-agent"
    assert set(grid_module.UnidataGridAgentService.list_online_agent_codes()) == {"new-agent"}
    agent_service_module.grid_capable_agents.clear()
    with pytest.raises(ValueError, match="升级到支持执行节点的版本"):
        grid_module.UnidataGridAgentService._pick_agent(set())


async def test_request_gateway_happy_path_writes_audit(monkeypatch):
    """派发成功：载荷透传、鉴权头进网关请求、审计行 DONE 收尾。"""
    db = _FakeDb()
    _set_online_agents("agent-a")
    _stub_credential(monkeypatch)
    captured = {}

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        captured.update({"agent": agent_code, "message": message, "timeout": timeout_seconds})
        return _ok_response({"success": True, "message": "", "data": {"columns": [], "rows": []}})

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    payload, meta = await grid_module.UnidataGridAgentService.request_gateway(
        db,
        _grid_source(),
        "zhangsan",
        job_kind="query",
        method="POST",
        path="/api/v1/assets/query/execute",
        params={"workbenchCode": "ddw_order"},
        json_body={"sql": "SELECT 1"},
        read_timeout_seconds=30,
        sql_text="SELECT 1",
    )
    assert payload["success"] is True
    assert meta["agent_code"] == "agent-a" and meta["attempts"] == 1
    assert captured["agent"] == "agent-a"
    assert captured["message"]["requestType"] == 10
    gateway_request = captured["message"]["gateway_request"]
    assert gateway_request["headers"] == {"Authorization": "Bearer test-key"}
    assert gateway_request["base_url"] == "https://open-d.rta-os.com"
    assert gateway_request["path"] == "/api/v1/assets/query/execute"
    assert captured["timeout"] >= 30
    assert len(db.added) == 1
    assert db.added[0].status == "RUNNING" and db.added[0].request_user == "zhangsan"
    finish_rows = [params for params in _finish_params(db) if params.get("status") == "DONE"]
    assert finish_rows and finish_rows[0].get("agent_code") == "agent-a"


async def test_request_gateway_requires_credential_binding(monkeypatch):
    """未绑定统一凭证的执行节点数据源直接拒绝，且不产生审计行。"""
    db = _FakeDb()
    source = _grid_source()
    source.credential_binding_id = ""
    _set_online_agents("agent-a")
    with pytest.raises(ValueError, match="未绑定统一凭证"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db, source, "zhangsan", job_kind="query", method="GET", path="/api/v1/assets/databases"
        )
    assert db.added == []


async def test_request_gateway_no_online_nodes_marks_failed(monkeypatch):
    """无在线节点：立即给中文指引并把审计行标记 FAILED。"""
    db = _FakeDb()
    _set_online_agents()
    _stub_credential(monkeypatch)
    with pytest.raises(ValueError, match="没有支持生产查询的在线执行节点"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db,
            _grid_source(),
            "zhangsan",
            job_kind="databases",
            method="GET",
            path="/api/v1/assets/table-privileges/my",
        )
    assert len(db.added) == 1
    assert any(params.get("status") == "FAILED" for params in _finish_params(db))


async def test_request_gateway_skips_online_but_uncapable_clients(monkeypatch):
    """旧版本客户端在线但未注册能力：不派发、直接给升级指引并审计 FAILED。"""
    db = _FakeDb()
    _set_online_agents("old-agent", capable=False)
    _stub_credential(monkeypatch)

    def _unexpected(agent_code, message, request_id=None, timeout_seconds=None):
        raise AssertionError("不应向未注册能力的旧版本客户端派发")

    monkeypatch.setattr(grid_module, "send_message", _unexpected)
    with pytest.raises(ValueError, match="升级到支持执行节点的版本"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db,
            _grid_source(),
            "zhangsan",
            job_kind="databases",
            method="GET",
            path="/api/v1/assets/databases",
        )
    assert len(db.added) == 1
    assert any(params.get("status") == "FAILED" for params in _finish_params(db))


async def test_request_gateway_retries_on_disconnected_node(monkeypatch):
    """派发时节点恰好掉线（5008）：换一台重试一次并在审计行记录实际尝试次数。"""
    db = _FakeDb()
    _set_online_agents("agent-a", "agent-b")
    _stub_credential(monkeypatch)
    monkeypatch.setattr(grid_module.random, "choice", lambda seq: seq[0])
    calls = []

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        calls.append(agent_code)
        if agent_code == "agent-a":
            return agent_service_module.handle_response(
                (AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value, None, "not connected")
            )
        return _ok_response({"success": True, "message": "", "data": {}})

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    payload, meta = await grid_module.UnidataGridAgentService.request_gateway(
        db, _grid_source(), "zhangsan", job_kind="databases", method="GET", path="/api/v1/assets/databases"
    )
    assert payload["success"] is True
    assert meta["agent_code"] == "agent-b" and meta["attempts"] == 2
    assert calls[0] == "agent-a" and "agent-b" in calls
    assert any(params.get("attempt") == 2 for params in _finish_params(db))


# ---------------------------------------------------------------- 响应校验（与网关链路失败语义对齐）


async def test_request_gateway_translates_http_error(monkeypatch):
    """节点回传网关 HTTP 非 200：按网关链路口径转译为带 message 的业务错误。"""
    db = _FakeDb()
    _set_online_agents("agent-a")
    _stub_credential(monkeypatch)

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        return agent_service_module.handle_response(
            (
                AgentResponseEnum.SUCCESS.value,
                AgentResponseWebUI(
                    success=True,
                    data={
                        "status_code": 502,
                        "body": {
                            "success": False,
                            "code": "UPSTREAM_BAD_RESPONSE",
                            "message": "当前用户无权限查看表样例数据",
                        },
                        "elapsed_ms": 3,
                    },
                ),
                "操作成功",
            )
        )

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    with pytest.raises(ValueError, match="HTTP 502.*当前用户无权限"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db, _grid_source(), "zhangsan", job_kind="databases", method="GET", path="/api/v1/assets/databases"
        )


async def test_request_gateway_translates_business_error(monkeypatch):
    """网关 HTTP 200 但业务 success=false：按业务失败口径报错。"""
    db = _FakeDb()
    _set_online_agents("agent-a")
    _stub_credential(monkeypatch)

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        return _ok_response({"success": False, "message": "仅支持单条 SELECT", "data": None})

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    with pytest.raises(ValueError, match="Unidata 业务失败：仅支持单条 SELECT"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db, _grid_source(), "zhangsan", job_kind="query", method="POST", path="/api/v1/assets/query/execute"
        )


async def test_request_gateway_translates_node_failure(monkeypatch):
    """节点本机执行失败（如到网关网络不通）：报执行节点代执行失败并带原因。"""
    db = _FakeDb()
    _set_online_agents("agent-a")
    _stub_credential(monkeypatch)

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        return agent_service_module.handle_response(
            (
                AgentResponseEnum.SUCCESS.value,
                AgentResponseWebUI(success=False, error_message="无法访问大数据网关（ConnectError）"),
                "Agent 执行失败",
            )
        )

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    with pytest.raises(ValueError, match="执行节点代执行失败：无法访问大数据网关"):
        await grid_module.UnidataGridAgentService.request_gateway(
            db, _grid_source(), "zhangsan", job_kind="databases", method="GET", path="/api/v1/assets/databases"
        )


# ---------------------------------------------------------------- 语义化请求与编排分流


async def test_list_database_permissions_pages_until_short_page(monkeypatch):
    """权限清单分页：整页（100 行）继续翻页，短页停止。"""
    db = _FakeDb()
    _set_online_agents("agent-a")
    _stub_credential(monkeypatch)
    seen_pages = []

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        page = message["gateway_request"]["params"]["pageNo"]
        seen_pages.append(page)
        rows = (
            [{"dbName": "db", "tableName": "t", "authType": "R"}] * 100
            if page == 1
            else [{"dbName": "db2", "tableName": "t", "authType": "R"}]
        )
        return _ok_response({"success": True, "message": "", "data": {"list": rows}})

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    rows = await grid_module.UnidataGridAgentService.list_database_permissions(db, _grid_source(), "zhangsan")
    assert seen_pages == [1, 2]
    assert len(rows) == 101


async def test_engine_service_grid_branch_probes_via_agent(monkeypatch):
    """执行节点数据源的引擎探测走节点代执行，且探测结果带缓存语义。"""
    UnidataEngineService.reset_cache()
    probes = []

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_probe(cls, db, source, requester, engine, prefer_agent=""):
        probes.append((source.code, requester, engine, prefer_agent))
        return (True, "") if engine == "kyuubi" else (False, "StarRocks 未配置")

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    monkeypatch.setattr(grid_module.UnidataGridAgentService, "probe_engine", classmethod(fake_probe))
    statuses = await UnidataEngineService.list_engine_statuses(db=None, source_code="prod", requester="zhangsan")
    UnidataEngineService.reset_cache()
    assert [item.engine for item in statuses] == ["kyuubi", "starrocks"]
    assert statuses[0].available is True and statuses[1].available is False
    assert probes == [("prod", "zhangsan", "kyuubi", ""), ("prod", "zhangsan", "starrocks", "")]


async def test_engine_service_grid_branch_honors_preferred_agent(monkeypatch):
    """手动指定执行节点：探测派发到该节点，且结果不写缓存（各节点可达性可能不同）。"""
    UnidataEngineService.reset_cache()
    probes = []

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_probe(cls, db, source, requester, engine, prefer_agent=""):
        probes.append((engine, prefer_agent))
        return True, ""

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    monkeypatch.setattr(grid_module.UnidataGridAgentService, "probe_engine", classmethod(fake_probe))
    statuses = await UnidataEngineService.list_engine_statuses(
        db=None, source_code="prod", requester="zhangsan", agent_code="agent-a"
    )
    assert [item.available for item in statuses] == [True, True]
    assert probes == [("kyuubi", "agent-a"), ("starrocks", "agent-a")]
    # 指定节点的结果不入缓存：切回自动选择时应重新探测
    assert UnidataEngineService._cache == {}
    UnidataEngineService.reset_cache()


async def test_query_service_grid_list_databases(monkeypatch):
    """执行节点数据源的库清单：经节点取权限行后与网关链路共用映射（剥高亮/分层/排序）。"""

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_permissions(cls, db, source, requester, prefer_agent=""):
        assert source.code == "prod" and requester == "zhangsan"
        return [
            {"dbName": "dmall_order", "tableName": "*", "authType": "R"},
            {"dbName": "<span style='color:red'>dim_dm</span>", "tableName": "*", "authType": "R"},
        ]

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    monkeypatch.setattr(grid_module.UnidataGridAgentService, "list_database_permissions", classmethod(fake_permissions))
    result = await UnidataQueryService.list_databases(db=None, source_code="prod", requester="zhangsan")
    assert [item.name for item in result] == ["dim_dm", "dmall_order"]
    assert result[0].layer == "stable"


async def test_query_service_grid_execute_query(monkeypatch):
    """执行节点数据源的查询执行：结果映射与网关链路一致，且结果携带执行节点描述。"""

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_execute(cls, db, source, requester, sql, max_rows, timeout_seconds, engine, prefer_agent=""):
        assert requester == "zhangsan" and max_rows == 50
        return (
            {
                "sqlType": "SELECT",
                "columns": [{"name": "id", "type": "bigint"}],
                "rows": [{"id": 1}],
                "rowCount": 1,
                "truncated": False,
                "elapsedMs": 12,
            },
            {"agent_code": "agent-a", "attempts": 1},
        )

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    monkeypatch.setattr(grid_module.UnidataGridAgentService, "execute_query", classmethod(fake_execute))
    # 注册节点主机名：执行节点描述应为「主机名（编码）」（setitem 避免跨用例泄漏）
    monkeypatch.setitem(agent_service_module.grid_capable_agents, "agent-a", "PC-ZHANG")
    result = await UnidataQueryService.execute_query(
        db=None,
        source_code="prod",
        model=UnidataQueryRequestModel(sql="SELECT 1", max_rows=50),
        requester="zhangsan",
    )
    assert isinstance(result, UnidataQueryResultModel)
    assert result.row_count == 1 and result.elapsed_ms == 12
    assert result.executor_agent == "PC-ZHANG（agent-a）"

    def _unexpected(cls, *args, **kwargs):
        raise AssertionError("多条语句应在本地预校验被拦截，不应派发到执行节点")

    monkeypatch.setattr(grid_module.UnidataGridAgentService, "execute_query", classmethod(_unexpected))
    with pytest.raises(ValueError, match="单条"):
        await UnidataQueryService.execute_query(
            db=None,
            source_code="prod",
            model=UnidataQueryRequestModel(sql="SELECT 1; DELETE FROM t", max_rows=10),
            requester="zhangsan",
        )


async def test_query_service_honors_agent_code_selection(monkeypatch):
    """查询页手动选择的执行节点必须透传到派发链路（控制层查询参数优先）。"""
    captured = {}

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_execute(cls, db, source, requester, sql, max_rows, timeout_seconds, engine, prefer_agent=""):
        captured["prefer_agent"] = prefer_agent
        return (
            {"sqlType": "SELECT", "columns": [], "rows": [], "rowCount": 0, "truncated": False, "elapsedMs": 1},
            {"agent_code": prefer_agent or "auto-agent", "attempts": 1},
        )

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    monkeypatch.setattr(grid_module.UnidataGridAgentService, "execute_query", classmethod(fake_execute))
    result = await UnidataQueryService.execute_query(
        db=None,
        source_code="prod",
        model=UnidataQueryRequestModel(sql="SELECT 1", max_rows=10),
        requester="zhangsan",
        agent_code="agent-a",
    )
    assert captured["prefer_agent"] == "agent-a"
    assert result.executor_agent == "agent-a"


def test_uses_agent_proxy_follows_flag_and_type():
    """「是否走代理」双条件判定：unidata_grid 恒真；unidata 看开关；直连类型恒假。"""
    from modules.unidata.util.unidata_dialect_util import uses_agent_proxy

    class _Row:
        def __init__(self, source_type, flag="0"):
            self.source_type = source_type
            self.use_agent_proxy = flag

    assert uses_agent_proxy(_Row("unidata_grid")) is True
    assert uses_agent_proxy(_Row("unidata", "1")) is True
    assert uses_agent_proxy(_Row("unidata", "0")) is False
    assert uses_agent_proxy(_Row("mysql", "1")) is False


def test_validate_typed_fields_grid_rejects_blank_gateway_fields_for_proxy_source():
    """开启代理的 unidata 数据源仍按网关字段校验（代理不改变连接信息要求）。"""
    with pytest.raises(ValueError, match="统一凭证绑定"):
        UnidataDatasourceService.validate_typed_fields(
            UnidataDatasourceSaveModel(
                sourceCode="prod",
                sourceName="PROD",
                sourceType="unidata",
                baseUrl="https://open-d.rta-os.com",
                workbenchCode="ddw_order",
                useAgentProxy=True,
            )
        )


def test_register_and_unregister_grid_capability_is_idempotent():
    """能力登记的注册/移除必须幂等：移除走 pop（grid_capable_agents 是 dict 存主机名）。

    回归：该清理曾用 set 的 discard，dict 上抛 AttributeError，进而中断 WebSocket 端点
    finally 中的 manager.disconnect 与在线状态回写（线上报错）。
    """
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.register_grid_capability("agent-a", "PC-A")
    agent_service_module.register_grid_capability("agent-b", "")
    assert agent_service_module.grid_capable_agents == {"agent-a": "PC-A", "agent-b": ""}
    # 重复注册（客户端重连重发 grid_register）不重复、不报错
    agent_service_module.register_grid_capability("agent-a", "PC-A")
    assert len(agent_service_module.grid_capable_agents) == 2
    # 移除幂等且不抛异常（同一 Agent 多次断开/未注册时移除）
    agent_service_module.unregister_grid_capability("agent-a")
    agent_service_module.unregister_grid_capability("agent-a")
    agent_service_module.unregister_grid_capability("not-exist")
    assert agent_service_module.grid_capable_agents == {"agent-b": ""}
    # 空编码不产生脏数据
    agent_service_module.register_grid_capability("", "PC-X")
    assert "" not in agent_service_module.grid_capable_agents


def test_unregister_keeps_other_agents_capability():
    """一台客户端断开不影响其他节点的能力登记与派发可见性。"""
    agent_service_module.agents.clear()
    agent_service_module.agents.update({"agent-a": object(), "agent-b": object()})
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.register_grid_capability("agent-a", "PC-A")
    agent_service_module.register_grid_capability("agent-b", "PC-B")
    agent_service_module.unregister_grid_capability("agent-a")
    payload = grid_module.UnidataGridAgentService.list_online_nodes()
    assert [node["agentCode"] for node in payload["nodes"]] == ["agent-b"]
    assert payload["nodes"][0]["label"] == "PC-B（agent-b）"
    # 诊断字段：在线 2 台、已注册 1 台、未注册 1 台（前端据此区分「没连上」与「需升级客户端」）
    assert payload["onlineCount"] == 2
    assert payload["registeredCount"] == 1
    assert payload["unregisteredCount"] == 1


async def test_sync_capabilities_detects_client_without_register(monkeypatch):
    """服务端主动探测兜底：客户端在线但没上报 grid_register，也要能被识别为执行节点。

    判定口径覆盖三代客户端：新版返回 pong（success=True）；中间版本返回「未知 action」；
    老版本返回「请求类型错误」→ 只有最后一种不被登记。
    """
    agent_service_module.agents.clear()
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.agents.update({"new-agent": object(), "mid-agent": object(), "old-agent": object()})
    grid_module.UnidataGridAgentService._capability_cache.clear()
    calls = []

    def _resp(success: bool, message: str) -> object:
        return agent_service_module.handle_response(
            (AgentResponseEnum.SUCCESS.value, AgentResponseWebUI(success=success, message=message), "ok")
        )

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        calls.append((agent_code, message.get("action")))
        if agent_code == "new-agent":
            return _resp(True, "pong")
        if agent_code == "mid-agent":
            return _resp(False, "未知 action: ping")
        return _resp(True, "请求类型错误:None")

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    added = await grid_module.UnidataGridAgentService.sync_capabilities()
    assert added == 2
    assert set(agent_service_module.grid_capable_agents) == {"new-agent", "mid-agent"}
    assert all(action == "ping" for _, action in calls)
    # 已登记的不再重复探测；不支持的结果命中缓存也不重复探测
    calls.clear()
    assert await grid_module.UnidataGridAgentService.sync_capabilities() == 0
    assert calls == []
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.agents.clear()
    grid_module.UnidataGridAgentService._capability_cache.clear()


async def test_request_gateway_auto_registers_undiscovered_client(monkeypatch):
    """查询前先做惰性探测：未上报的客户端在首次查询时被自动登记并正常接单。"""
    db = _FakeDb()
    agent_service_module.agents.clear()
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.agents["mid-agent"] = object()
    grid_module.UnidataGridAgentService._capability_cache.clear()
    _stub_credential(monkeypatch)
    seen = []

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        action = message.get("action")
        seen.append(action)
        if action == "ping":
            return agent_service_module.handle_response(
                (AgentResponseEnum.SUCCESS.value, AgentResponseWebUI(success=False, message="未知 action: ping"), "ok")
            )
        return _ok_response({"success": True, "message": "", "data": {}})

    monkeypatch.setattr(grid_module, "send_message", fake_send)
    payload, meta = await grid_module.UnidataGridAgentService.request_gateway(
        db, _grid_source(), "zhangsan", job_kind="databases", method="GET", path="/api/v1/assets/databases"
    )
    assert payload["success"] is True
    assert meta["agent_code"] == "mid-agent"
    assert seen == ["ping", "gateway_request"]
    agent_service_module.grid_capable_agents.clear()
    agent_service_module.agents.clear()
    grid_module.UnidataGridAgentService._capability_cache.clear()


async def test_query_service_grid_list_tables_and_columns_real_signature(monkeypatch):
    """库下表清单/表字段走执行节点链路时，必须真实调用到 grid 服务（参数名不匹配会立即 TypeError）。

    回归：`_fetch_table_rows` 曾用 `agent_code=` 调 `list_tables_by_database`（形参是 prefer_agent），
    线上表现为点开库节点即 500；此前测试只 mock 了 list_database_permissions，没覆盖这两条路径。
    """
    captured = []

    async def fake_get_enabled(cls, db, code):
        return _grid_source()

    async def fake_send(agent_code, message, request_id=None, timeout_seconds=None):
        captured.append((agent_code, message["gateway_request"]["path"]))
        path = message["gateway_request"]["path"]
        if path == "/api/v1/assets/tables":
            body = {
                "success": True,
                "message": "",
                "data": {
                    "list": [
                        {
                            "dbName": "dmall_order",
                            "tableName": "wm_order",
                            "fullName": "dmall_order.wm_order",
                            "chineseName": "订单",
                        }
                    ]
                },
            }
        else:
            body = {"success": True, "message": "", "data": {"fields": [{"name": "id", "type": "bigint"}]}}
        return _ok_response(body)

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_enabled))
    _stub_credential(monkeypatch)
    monkeypatch.setattr(grid_module, "send_message", fake_send)
    _set_online_agents("agent-a")

    tables = await UnidataQueryService.list_tables(
        db=_FakeDb(),
        source_code="prod",
        db_name="dmall_order",
        keyword="",
        page_no=1,
        page_size=20,
        requester="zhangsan",
        agent_code="agent-a",
    )
    assert tables["total"] == 1
    assert tables["rows"][0].table_name == "wm_order"
    assert tables["rows"][0].chinese_name == "订单"

    columns = await UnidataQueryService.list_columns(
        db=_FakeDb(),
        source_code="prod",
        table_full_name="dmall_order.wm_order",
        requester="zhangsan",
        agent_code="agent-a",
    )
    assert [column.name for column in columns] == ["id"]
    # 两次调用都派发到用户指定的节点
    assert [agent for agent, _ in captured] == ["agent-a", "agent-a"]
