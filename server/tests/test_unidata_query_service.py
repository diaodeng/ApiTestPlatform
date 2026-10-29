"""大数据查询模块单元测试：格式化纯工具、查询服务编排（网关/直连分流）与引擎探测（外部调用全部 mock）。"""
import pytest
from pydantic import ValidationError

from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.entity.vo.unidata_vo import (
    UnidataQueryRequestModel,
    UnidataQueryResultModel,
    UnidataTableQueryModel,
)
from modules.unidata.service import unidata_db_adapter
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_engine_service import UnidataEngineService
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_query_service import UnidataQueryService
from modules.unidata.util.unidata_format_util import extract_payload_rows, resolve_db_layer, strip_highlight


class _FakeClient:
    """替代 httpx.AsyncClient 的最小桩：仅提供 aclose 行为。"""

    def __init__(self):
        self.closed = False

    async def aclose(self):
        self.closed = True


def _fake_db_source(source_type: str = "unidata", credential_binding_id: str = "3") -> UnidataDatasource:
    """构造不入库的数据源 ORM 实体桩（字段与网关链路既有命名保持一致）。"""
    return UnidataDatasource(
        code="uat",
        name="UAT 大数据",
        source_type=source_type,
        base_url="https://uatopen-d.rta-os.com",
        workbench_code="ddw_trade",
        credential_binding_id=credential_binding_id,
        default_engine="kyuubi",
    )


def _patch_datasource_loader(monkeypatch, ds: UnidataDatasource | None = None):
    """打桩数据源解析：查询编排按 source_type 分流前的唯一数据源入口。"""
    async def _fake_get(cls, db, code):
        return ds or _fake_db_source()

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(_fake_get))


def _patch_client_for_source(monkeypatch):
    """打桩网关客户端构造（查询编排传入已加载数据源实体的入口）。"""
    async def _fake_build(cls, db, source):
        return _FakeClient(), source

    monkeypatch.setattr(UnidataGatewayService, "build_client_for_source", classmethod(_fake_build))


def _patch_build_client(monkeypatch, source=None):
    """打桩网关 build_source_client（引擎探测等仍按编码解析数据源的链路）。"""
    async def _fake_build(cls, db, code):
        return _FakeClient(), source or _fake_db_source()

    monkeypatch.setattr(
        UnidataGatewayService,
        "build_source_client",
        classmethod(_fake_build),
    )


def test_strip_highlight_removes_html_tags():
    assert strip_highlight("<span style='color:red' >dim_dm</span>.dim_supplier") == "dim_dm.dim_supplier"
    assert strip_highlight(None) == ""
    assert strip_highlight("  plain_name  ") == "plain_name"


def test_resolve_db_layer_matches_prefix_and_infix():
    assert resolve_db_layer("gray06_cpos_df") == "gray06"
    assert resolve_db_layer("dmall_order") == "stable"


def test_extract_payload_rows_supports_common_pagination_fields():
    assert extract_payload_rows({"data": {"list": [1]}}) == [1]
    assert extract_payload_rows({"data": {"records": [2]}}) == [2]
    assert extract_payload_rows({"data": [{"a": 1}]}) == [{"a": 1}]
    assert extract_payload_rows(None) == []


async def test_build_client_rejects_missing_credential_binding(monkeypatch):
    async def _fake_source_loader(cls, db, code):
        return _fake_db_source(credential_binding_id="")

    monkeypatch.setattr(
        UnidataDatasourceService,
        "get_enabled_unidata_source",
        classmethod(_fake_source_loader),
    )
    with pytest.raises(ValueError, match="未绑定统一凭证"):
        await UnidataGatewayService.build_source_client(db=None, source_code="uat")


async def test_list_databases_merges_privileges_and_sorts_stable_first(monkeypatch):
    privilege_rows = [
        {"dbName": "gray06_cpos_df", "tableName": "*", "authType": "RW"},
        {"dbName": "dmall_order", "tableName": "wm_order", "authType": "R"},
        {"dbName": "dmall_order", "tableName": "*", "authType": "R"},
        {"dbName": "dmall_order", "tableName": "wm_order_ware", "authType": "RW"},
        {"dbName": "<span style='color:red' >dim_dm</span>", "tableName": "*", "authType": "R"},
        {"dbName": "", "tableName": "*", "authType": "R"},
    ]

    async def _fake_permissions(cls, client, wb):
        return privilege_rows

    _patch_datasource_loader(monkeypatch)
    _patch_client_for_source(monkeypatch)
    monkeypatch.setattr(
        UnidataGatewayService,
        "list_database_permissions",
        classmethod(_fake_permissions),
    )
    result = await UnidataQueryService.list_databases(db=None, source_code="uat")
    names = [item.name for item in result]
    assert names == ["dim_dm", "dmall_order", "gray06_cpos_df"]
    dmall = result[1]
    assert dmall.layer == "stable" and dmall.wildcard is True and dmall.auth_types == ["R", "RW"]
    assert result[2].layer == "gray06" and result[2].auth_types == ["RW"]


async def test_execute_query_normalizes_result(monkeypatch):
    captured = {}

    async def fake_execute(cls, client, workbench_code, sql, max_rows, timeout_seconds, engine):
        captured.update({"sql": sql, "maxRows": max_rows, "engine": engine, "workbench": workbench_code})
        return {
            "sqlType": "SELECT",
            "columns": [{"name": "id", "type": "bigint"}, {"name": "pin", "type": "string"}],
            "rows": [{"id": 1, "pin": "a"}, {"id": 2, "pin": None}],
            "rowCount": 2,
            "truncated": False,
            "elapsedMs": 870,
        }

    _patch_datasource_loader(monkeypatch)
    _patch_client_for_source(monkeypatch)
    monkeypatch.setattr(UnidataGatewayService, "execute_query", classmethod(fake_execute))
    model = UnidataQueryRequestModel(sql="select 1", max_rows=50)
    result = await UnidataQueryService.execute_query(db=None, source_code="uat", model=model)
    assert isinstance(result, UnidataQueryResultModel)
    assert captured["engine"] == "kyuubi" and captured["maxRows"] == 50 and captured["workbench"] == "ddw_trade"
    assert [column.name for column in result.columns] == ["id", "pin"]
    assert result.row_count == 2 and result.elapsed_ms == 870 and result.truncated is False


async def test_execute_query_routes_db_source_to_adapter(monkeypatch):
    """直连类型数据源应分流到 DBAPI 适配器执行，且走工作线程，结果保持统一模型。"""
    captured = {}

    def fake_execute(cls, ds, sql, max_rows, timeout_seconds):
        captured.update({"code": ds.code, "type": ds.source_type, "maxRows": max_rows})
        return UnidataQueryResultModel(
            sqlType="SELECT",
            columns=[{"name": "id", "type": "INT"}],
            rows=[{"id": 1}],
            row_count=1,
            truncated=False,
            elapsed_ms=5,
        )

    ds = _fake_db_source(source_type="mysql")
    ds.host, ds.port, ds.username = "127.0.0.1", 3306, "root"
    _patch_datasource_loader(monkeypatch, ds)
    monkeypatch.setattr(unidata_db_adapter.UnidataDbAdapter, "execute_query_sync", classmethod(fake_execute))
    model = UnidataQueryRequestModel(sql="SELECT 1", max_rows=10)
    result = await UnidataQueryService.execute_query(db=None, source_code="uat", model=model)
    assert captured == {"code": "uat", "type": "mysql", "maxRows": 10}
    assert result.row_count == 1 and result.columns[0].type == "INT"


async def test_execute_query_db_source_rejects_multi_statement_by_guard(monkeypatch):
    """直连类型同样受单条只读白名单约束：多条语句在平台侧直接拒绝，不建连。"""
    ds = _fake_db_source(source_type="mysql")
    ds.host, ds.port, ds.username = "127.0.0.1", 3306, "root"
    _patch_datasource_loader(monkeypatch, ds)

    def _unexpected(cls, *args, **kwargs):
        raise AssertionError("不应触发适配器执行")

    monkeypatch.setattr(unidata_db_adapter.UnidataDbAdapter, "execute_query_sync", classmethod(_unexpected))
    model = UnidataQueryRequestModel(sql="SELECT 1; DELETE FROM t")
    with pytest.raises(ValueError, match="单条"):
        await UnidataQueryService.execute_query(db=None, source_code="uat", model=model)


async def test_execute_query_oracle_source_rejects_show(monkeypatch):
    """Oracle 直连无 SHOW 语句：白名单按方言画像拒绝并给中文指引。"""
    ds = _fake_db_source(source_type="oracle")
    ds.host, ds.port, ds.username, ds.db_name = "127.0.0.1", 1521, "scott", "orcl"
    _patch_datasource_loader(monkeypatch, ds)

    def _unexpected(cls, *args, **kwargs):
        raise AssertionError("不应触发适配器执行")

    monkeypatch.setattr(unidata_db_adapter.UnidataDbAdapter, "execute_query_sync", classmethod(_unexpected))
    model = UnidataQueryRequestModel(sql="SHOW CREATE TABLE T1")
    with pytest.raises(ValueError, match="不支持 SHOW"):
        await UnidataQueryService.execute_query(db=None, source_code="uat", model=model)


async def test_list_databases_routes_db_source_to_adapter(monkeypatch):
    """直连类型库清单应来自适配器（information_schema / all_tables 枚举）。"""
    ds = _fake_db_source(source_type="doris")
    ds.host, ds.port, ds.username = "10.0.0.8", 9030, "root"
    _patch_datasource_loader(monkeypatch, ds)

    from modules.unidata.entity.vo.unidata_vo import UnidataDatabaseModel

    def fake_list_models(cls, entity):
        assert entity is ds
        return [
            UnidataDatabaseModel(name="dmall_order", layer="", auth_types=[], wildcard=False),
            UnidataDatabaseModel(name="dim_dm", layer="", auth_types=[], wildcard=False),
        ]

    monkeypatch.setattr(unidata_db_adapter.UnidataDbAdapter, "list_databases_sync", classmethod(fake_list_models))
    result = await UnidataQueryService.list_databases(db=None, source_code="uat")
    assert [item.name for item in result] == ["dmall_order", "dim_dm"]
    assert all(item.layer == "" for item in result)


def test_query_request_rejects_blank_sql():
    with pytest.raises(ValidationError):
        UnidataQueryRequestModel(sql="   ")


def test_table_query_accepts_frontend_chunk_page_size():
    """回归：前端按 200 条分块加载库下表，page_size 上限放宽到 1000（网关收集上限），
    不应再触发依赖解析阶段的 Pydantic 校验 500。"""
    model = UnidataTableQueryModel(dbName="dmall_bpcs", pageNo=1, pageSize=200)
    assert model.page_size == 200
    with pytest.raises(ValidationError):
        UnidataTableQueryModel(dbName="dmall_bpcs", pageNo=1, pageSize=1001)


async def test_engine_service_probes_candidates_and_uses_cache(monkeypatch):
    """探测应覆盖全部候选引擎；缓存有效期内第二次调用不再真实探测。"""
    UnidataEngineService.reset_cache()
    probe_calls = []

    async def fake_probe(cls, client, workbench_code, engine):
        probe_calls.append(engine)
        # kyuubi 可用，starrocks 未配置（模拟 UAT 现状）
        return (True, "") if engine == "kyuubi" else (False, "Unidata 业务失败：当前公司未配置可用的StarRocks资源")

    # 引擎探测入口先解析数据源类型（区分网关/执行节点链路），需打桩数据源解析
    _patch_datasource_loader(monkeypatch)
    _patch_build_client(monkeypatch)
    monkeypatch.setattr(UnidataGatewayService, "probe_engine", classmethod(fake_probe))
    first = await UnidataEngineService.list_engine_statuses(db=None, source_code="uat")
    second = await UnidataEngineService.list_engine_statuses(db=None, source_code="uat")
    UnidataEngineService.reset_cache()
    assert [item.engine for item in first] == ["kyuubi", "starrocks"]
    assert first[0].available is True and first[1].available is False
    assert "StarRocks" in first[1].message
    assert probe_calls == ["kyuubi", "starrocks"]  # 第二次命中缓存，未新增探测
    assert first == second


async def test_engine_service_refresh_forces_reprobe(monkeypatch):
    """refresh=True 应跳过缓存强制重新探测。"""
    UnidataEngineService.reset_cache()
    probe_calls = []

    async def fake_probe(cls, client, workbench_code, engine):
        probe_calls.append(engine)
        return True, ""

    _patch_datasource_loader(monkeypatch)
    _patch_build_client(monkeypatch)
    monkeypatch.setattr(UnidataGatewayService, "probe_engine", classmethod(fake_probe))
    await UnidataEngineService.list_engine_statuses(db=None, source_code="uat")
    await UnidataEngineService.list_engine_statuses(db=None, source_code="uat", refresh=True)
    UnidataEngineService.reset_cache()
    assert probe_calls == ["kyuubi", "starrocks", "kyuubi", "starrocks"]


async def test_list_columns_parses_table_detail(monkeypatch):
    """表字段清单应从 table-detail 的 fields 解析出名称/类型/备注。"""
    async def fake_detail(cls, client, workbench_code, table_full_name):
        assert table_full_name == "dim_dm.dim_supplier"
        return {"fields": [
            {"name": "vender_id", "type": "bigint", "comment": "商家id"},
            {"name": "pin", "type": "string", "comment": None},
        ]}

    _patch_datasource_loader(monkeypatch)
    _patch_client_for_source(monkeypatch)
    monkeypatch.setattr(UnidataGatewayService, "get_table_detail", classmethod(fake_detail))
    result = await UnidataQueryService.list_columns(db=None, source_code="uat", table_full_name="dim_dm.dim_supplier")
    assert [column.name for column in result] == ["vender_id", "pin"]
    assert result[0].type == "bigint" and result[0].comment == "商家id"
    assert result[1].comment == ""


async def test_list_columns_rejects_invalid_full_name():
    with pytest.raises(ValueError, match="db.table"):
        await UnidataQueryService.list_columns(db=None, source_code="uat", table_full_name="dim_supplier")


async def test_gateway_translates_network_error():
    """部署服务器连不上 Unidata 网关时应转为带指引的业务错误，而不是裸 500。"""
    import httpx

    class _BrokenTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, inner_request):
            raise httpx.ConnectError("connection refused", request=inner_request)

    client = httpx.AsyncClient(transport=_BrokenTransport(), base_url="https://uatopen-d.rta-os.com")
    try:
        with pytest.raises(ValueError, match="无法访问 Unidata 网关"):
            await UnidataGatewayService.list_database_permissions(client, "ddw_trade")
    finally:
        await client.aclose()


async def test_gateway_translates_upstream_error():
    import httpx

    request = httpx.Request("GET", "https://uatopen-d.rta-os.com/api/v1/assets/databases")
    response = httpx.Response(
        502,
        json={
            "success": False,
            "code": "UPSTREAM_BAD_RESPONSE",
            "message": "当前用户无权限查看表样例数据",
            "data": None,
        },
        request=request,
    )

    class _StubTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, inner_request):
            return response

    client = httpx.AsyncClient(transport=_StubTransport(), base_url="https://uatopen-d.rta-os.com")
    try:
        with pytest.raises(ValueError, match="当前用户无权限"):
            await UnidataGatewayService.list_database_permissions(client, "ddw_trade")
    finally:
        await client.aclose()
