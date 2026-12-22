"""批量导出产物执行节点留档服务单元测试（Agent 传输与 DAO 全部打桩）。

覆盖：非代理类型跳过、代理类型三段式上传成功（DONE）、老客户端「请求类型错误」
判定 SKIPPED、分片失败 FAILED、commit 失败 FAILED、agent_persist 终态写表。
"""
import hashlib
from types import SimpleNamespace

import pytest

from modules.unidata.dao.unidata_export_task_dao import UnidataExportTaskDao
from modules.unidata.service.unidata_batch_export_persist_service import (
    PERSIST_CHUNK_SIZE,
    PERSIST_STATUS_DONE,
    PERSIST_STATUS_FAILED,
    PERSIST_STATUS_SKIPPED,
    UnidataBatchExportPersistService,
)
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_UNIDATA,
    DATASOURCE_TYPE_UNIDATA_GRID,
)


class _FakeAgentCommandResult:
    def __init__(self, success: bool, data=None, error_code: str = "", error_message: str = ""):
        self.success = success
        self.data = data or {}
        self.error_code = error_code
        self.error_message = error_message


class _FakeDb:
    async def commit(self):
        return None


class _FakeSession:
    async def __aenter__(self):
        return _FakeDb()

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _Task:
    task_id = 77
    status = "COMPLETED"
    source_code = "prod"
    agent_code = "node-1"
    task_name = "飞书统计_订单"
    file_path = ""  # 由 fixture 填充


@pytest.fixture()
def zip_file(tmp_path, monkeypatch):
    """构造产物 ZIP 与会话工厂桩，返回文件路径与写表捕获器。"""
    file_path = tmp_path / "task_77.zip"
    file_path.write_bytes(b"PK\x03\x04" + b"x" * 2048)
    _Task.file_path = str(file_path)
    written = {}
    monkeypatch.setattr(
        "modules.unidata.service.unidata_batch_export_persist_service.loop_bound_session_factory",
        lambda: (lambda: _FakeSession()),
    )

    async def fake_get_task(cls, db, task_id):
        return _Task()

    async def fake_update_task(cls, db, task_id, values):
        written.update(values)
        return True

    monkeypatch.setattr(UnidataExportTaskDao, "get_task", classmethod(fake_get_task))
    monkeypatch.setattr(UnidataExportTaskDao, "update_task", classmethod(fake_update_task))
    return file_path, written


def _patch_source(monkeypatch, source_type: str):
    """打桩数据源解析（uses_agent_proxy 按 source_type 判定）。"""
    from modules.unidata.service.unidata_batch_export_persist_service import UnidataBatchExportPersistService as Svc

    async def fake_resolve(cls, db, source_code):
        return SimpleNamespace(source_type=source_type, default_engine="kyuubi")

    monkeypatch.setattr(Svc, "_resolve_source", classmethod(fake_resolve))


def _patch_retain_hours(monkeypatch, hours: int = 24):
    """打桩保留期配置读取（免 DB）。"""
    from modules.unidata.service.unidata_batch_export_config_service import UnidataBatchExportConfigService

    async def fake_get(cls, db):
        return hours

    monkeypatch.setattr(UnidataBatchExportConfigService, "get_file_retain_hours_async", classmethod(fake_get))


def _patch_transfer(monkeypatch, *, begin=None, chunk=None, commit=None, calls=None):
    """打桩 AgentFileTransferService 三段式命令，按 command 分发。"""
    responses = {"file_publish_begin": begin, "file_chunk": chunk, "file_publish_commit": commit}

    async def fake_send(agent_code, command, payload, *, request_id=None, timeout_seconds=None):
        if calls is not None:
            calls.append({"command": command, "payload": payload})
        result = responses.get(command)
        if result is None:
            return _FakeAgentCommandResult(True, {})
        return result

    async def fake_send_command_async(cls, agent_code, command, payload, *, request_id=None, timeout_seconds=None):
        return await fake_send(agent_code, command, payload, request_id=request_id, timeout_seconds=timeout_seconds)

    monkeypatch.setattr(
        "modules.unidata.service.unidata_batch_export_persist_service.AgentFileTransferService",
        type("Stub", (), {"send_command_async": classmethod(fake_send_command_async)}),
    )


@pytest.mark.asyncio
async def test_persist_skipped_for_gateway_source(monkeypatch, zip_file):
    """网关直连类型：产物只落服务端，不发起留档。"""
    _, written = zip_file
    _patch_source(monkeypatch, DATASOURCE_TYPE_UNIDATA)
    calls = []
    _patch_transfer(monkeypatch, calls=calls)
    await UnidataBatchExportPersistService.persist_completed_task_async(77)
    assert calls == []
    assert written == {}


@pytest.mark.asyncio
async def test_persist_done_for_grid_source(monkeypatch, zip_file):
    """执行节点代理类型：三段式上传成功后写 DONE 终态（resourceId/sha256/TTL）。"""
    _, written = zip_file
    _patch_source(monkeypatch, DATASOURCE_TYPE_UNIDATA_GRID)
    _patch_retain_hours(monkeypatch)
    calls = []
    _patch_transfer(monkeypatch, calls=calls)
    await UnidataBatchExportPersistService.persist_completed_task_async(77)

    commands = [c["command"] for c in calls]
    assert commands[0] == "file_publish_begin"
    assert commands[-1] == "file_publish_commit"
    assert commands.count("file_chunk") == 1  # 2048+4 字节 < 512KB 单片

    begin_payload = calls[0]["payload"]
    assert begin_payload["resource_id"] == "unidata-export-task-77"
    assert begin_payload["size"] == 2052
    assert begin_payload["sha256"] == hashlib.sha256(b"PK\x03\x04" + b"x" * 2048).hexdigest()
    assert begin_payload["expires"].endswith("Z")

    state = written["agent_persist"]
    assert state["status"] == PERSIST_STATUS_DONE
    assert state["agentCode"] == "node-1"
    assert state["resourceId"] == "unidata-export-task-77"
    assert state["resourceSize"] == 2052


@pytest.mark.asyncio
async def test_persist_skipped_for_legacy_client(monkeypatch, zip_file):
    """老客户端（无 requestType=7 分支）：「请求类型错误」前缀 → SKIPPED 而非 FAILED。"""
    _, written = zip_file
    _patch_source(monkeypatch, DATASOURCE_TYPE_UNIDATA_GRID)
    _patch_retain_hours(monkeypatch)
    _patch_transfer(
        monkeypatch,
        begin=_FakeAgentCommandResult(False, error_code="AGENT_TRANSPORT_200", error_message="请求类型错误:file"),
    )
    await UnidataBatchExportPersistService.persist_completed_task_async(77)
    assert written["agent_persist"]["status"] == PERSIST_STATUS_SKIPPED


@pytest.mark.asyncio
async def test_persist_failed_on_chunk_error(monkeypatch, zip_file):
    """分片上传失败：写 FAILED 终态并终止后续分片。"""
    _, written = zip_file
    _patch_source(monkeypatch, DATASOURCE_TYPE_UNIDATA_GRID)
    _patch_retain_hours(monkeypatch)
    calls = []
    _patch_transfer(
        monkeypatch,
        chunk=_FakeAgentCommandResult(False, error_code="CHUNK_TOO_LARGE", error_message="分片超过大小限制"),
        calls=calls,
    )
    await UnidataBatchExportPersistService.persist_completed_task_async(77)
    assert written["agent_persist"]["status"] == PERSIST_STATUS_FAILED
    assert "CHUNK_TOO_LARGE" in written["agent_persist"]["error"]
    assert calls[-1]["command"] == "file_chunk"  # 首片失败即终止，无 commit


@pytest.mark.asyncio
async def test_persist_failed_on_commit_error(monkeypatch, zip_file):
    """commit 校验失败：写 FAILED 终态。"""
    _, written = zip_file
    _patch_source(monkeypatch, DATASOURCE_TYPE_UNIDATA_GRID)
    _patch_retain_hours(monkeypatch)
    _patch_transfer(monkeypatch, commit=_FakeAgentCommandResult(False, error_message="文件校验失败"))
    await UnidataBatchExportPersistService.persist_completed_task_async(77)
    assert written["agent_persist"]["status"] == PERSIST_STATUS_FAILED


def test_chunk_size_matches_agent_limit():
    """分片大小与 agent 侧 DEFAULT_CHUNK_LIMIT 对齐（512KB），保证单片可写入。"""
    assert PERSIST_CHUNK_SIZE == 512 * 1024
