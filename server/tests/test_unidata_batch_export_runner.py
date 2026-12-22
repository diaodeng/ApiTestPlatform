"""批量导出执行器单元测试：执行节点代理分流、分批取数与 CSV/ZIP 产物（Agent/DB/文件系统全部打桩）。"""
import zipfile
from types import SimpleNamespace

import pytest

from modules.unidata.dao.unidata_export_task_dao import UnidataExportTaskDao
from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.util.unidata_dialect_util import DATASOURCE_TYPE_UNIDATA, DATASOURCE_TYPE_UNIDATA_GRID


class _FakeDb:
    async def commit(self):
        return None


class _FakeSession:
    """AsyncSessionLocal 桩：每次请求返回一个可 commit 的假会话。"""

    async def __aenter__(self):
        return _FakeDb()

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Task:
    """任务行桩：字段与 UnidataExportTask 对齐。"""

    task_id = 99
    create_by = "zhangsan"
    status = "PENDING"
    source_code = "prod"
    engine = "kyuubi"
    agent_code = "node-1"
    sql_text = "SELECT * FROM dmall_order.wm_order WHERE dt = '20260929'"
    target_rows = 10000
    truncate_when_over = "0"


class _FakeClient:
    """网关 httpx 客户端桩：记录是否被关闭。"""

    def __init__(self):
        self.closed = False

    async def aclose(self):
        self.closed = True


@pytest.mark.asyncio
async def test_run_task_routes_each_query_to_agent(monkeypatch, tmp_path):
    """执行节点代理类型：COUNT / 取列 / 每批查询都经 Agent 代执行，服务端仍产出 CSV/ZIP。"""
    runner._CANCELLED_TASK_IDS.discard(99)
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    monkeypatch.setattr(runner, "loop_bound_session_factory", lambda: (lambda: _FakeSession()))

    async def fake_get_task(cls, db, task_id):
        return _Task()

    async def fake_enabled_source(cls, db, source_code):
        return SimpleNamespace(source_type=DATASOURCE_TYPE_UNIDATA_GRID, default_engine="kyuubi")

    async def fake_update_task(cls, db, task_id, values):
        updated.update(values)
        return True

    calls = []
    updated = {}

    async def fake_grid_execute(
        cls, db, source, requester, sql, max_rows, timeout_seconds, engine,
        prefer_agent="", job_kind="query",
    ):
        calls.append(
            {
                "sql": sql,
                "max_rows": max_rows,
                "requester": requester,
                "prefer_agent": prefer_agent,
                "job_kind": job_kind,
                "engine": engine,
            }
        )
        if "COUNT(*)" in sql:
            return {"rows": [{"cnt": 2}]}, {"agent_code": "node-1"}
        if "LIMIT 1" in sql:
            return {"columns": [{"name": "x"}], "rows": [{"x": 1}]}, {"agent_code": "node-1"}
        return {"columns": [{"name": "x"}], "rows": [{"x": 1}, {"x": 2}]}, {"agent_code": "node-1"}

    monkeypatch.setattr(UnidataExportTaskDao, "get_task", classmethod(fake_get_task))
    monkeypatch.setattr(UnidataExportTaskDao, "update_task", classmethod(fake_update_task))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_enabled_source))
    monkeypatch.setattr(UnidataGridAgentService, "execute_query", classmethod(fake_grid_execute))

    await runner.run_task(99)

    # COUNT + 取列 + 1 批 = 3 次代执行；全部固定到页面指定的节点并标记 batch_export 审计类别
    assert len(calls) == 3
    assert all(call["prefer_agent"] == "node-1" for call in calls)
    assert all(call["job_kind"] == "batch_export" for call in calls)
    assert all(call["requester"] == "zhangsan" for call in calls)
    assert all(call["engine"] == "kyuubi" for call in calls)

    # 产物 ZIP：单个 CSV 分片（独立表头），包含两行数据
    zip_path = tmp_path / "task_99.zip"
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path) as archive:
        assert archive.namelist() == ["part_001.csv"]
        content = archive.read("part_001.csv").decode("utf-8-sig")
    lines = [line for line in content.splitlines() if line]
    assert lines[0] == "x"
    assert lines[1:] == ["1", "2"]

    assert updated["status"] == "COMPLETED"
    assert updated["file_rows"] == 2
    assert updated["file_path"].endswith("task_99.zip")


@pytest.mark.asyncio
async def test_run_task_uses_gateway_executor_when_not_proxy(monkeypatch, tmp_path):
    """非代理网关类型：沿用服务端直连 httpx 客户端，任务结束后关闭客户端。"""
    runner._CANCELLED_TASK_IDS.discard(99)
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    monkeypatch.setattr(runner, "loop_bound_session_factory", lambda: (lambda: _FakeSession()))

    client = _FakeClient()
    source = SimpleNamespace(
        source_type=DATASOURCE_TYPE_UNIDATA,
        default_engine="kyuubi",
        workbench_code="ddw_order",
        use_agent_proxy="0",
    )

    async def fake_get_task(cls, db, task_id):
        return _Task()

    async def fake_enabled_source(cls, db, source_code):
        return source

    async def fake_build_client(cls, db, src):
        return client, src

    async def fake_update_task(cls, db, task_id, values):
        updated.update(values)
        return True

    calls = []
    updated = {}

    async def fake_gateway_execute(cls, cli, workbench_code, sql, max_rows, timeout_seconds, engine):
        calls.append({"sql": sql, "workbench_code": workbench_code, "engine": engine})
        if "COUNT(*)" in sql:
            return {"rows": [{"cnt": 1}]}
        if "LIMIT 1" in sql:
            return {"columns": [{"name": "x"}], "rows": [{"x": 1}]}
        return {"columns": [{"name": "x"}], "rows": [{"x": 1}]}

    monkeypatch.setattr(UnidataExportTaskDao, "get_task", classmethod(fake_get_task))
    monkeypatch.setattr(UnidataExportTaskDao, "update_task", classmethod(fake_update_task))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_enabled_source))
    monkeypatch.setattr(UnidataGatewayService, "build_client_for_source", classmethod(fake_build_client))
    monkeypatch.setattr(UnidataGatewayService, "execute_query", classmethod(fake_gateway_execute))

    await runner.run_task(99)

    assert len(calls) == 3
    assert all(call["workbench_code"] == "ddw_order" for call in calls)
    assert all(call["engine"] == "kyuubi" for call in calls)
    assert client.closed is True
    assert updated["status"] == "COMPLETED"
    assert updated["file_rows"] == 1