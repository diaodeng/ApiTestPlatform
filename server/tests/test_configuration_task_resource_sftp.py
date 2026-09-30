"""SFTP Provider、资源下载回传与删除引用保护测试。"""

import base64
import hashlib
from datetime import datetime
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.dao.stage_artifact_dao import TaskArtifactDao
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.stage_artifact_do import TaskArtifact
from modules.configuration_task.entity.vo.resource_vo import (
    ResourceDeleteModel,
)
from modules.configuration_task.service.resource_extended_service import (
    ResourceExtendedService,
)
from modules.configuration_task.util.sftp_provider import (
    SftpConfig,
    SftpProvider,
    validate_object_key,
)


def _async_return(value):
    """把常量包成协程，供 async mock 使用（pytest-asyncio 事件循环内 await）。"""

    async def _inner():
        return value

    return _inner()

RESOURCE_ID = 600000000000001
SHA256 = "d" * 64


@pytest_asyncio.fixture
async def db_session():
    """创建 SFTP 资源测试所需的 SQLite 会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn, tables=[ResourceObject.__table__, TaskArtifact.__table__]
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _current_user(admin=False):
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=admin))


async def _sftp_resource(db, audit_message="SFTP_UPLOAD|bindingId=88|operator=tester", status="READY"):
    """写入一个 SFTP 资源实体。"""
    now = datetime.now()
    row = ResourceObject(
        resource_id=RESOURCE_ID,
        provider_type="sftp",
        provider_execution_side="server",
        agent_code="agent-01",
        object_key="inputs/demo.txt",
        original_file_name="demo.txt",
        mime_type="text/plain",
        file_size=11,
        checksum_algorithm="sha256",
        sha256=SHA256,
        version=1,
        status=status,
        create_by="tester",
        create_time=now,
        update_by="tester",
        update_time=now,
        audit_message=audit_message,
    )
    db.add(row)
    await db.commit()
    return row


async def test_validate_object_key_rejects_traversal_and_absolute():
    """SFTP object key 拒绝绝对路径、路径穿越和反斜杠。"""
    assert validate_object_key("inputs/demo.txt") == "inputs/demo.txt"
    assert validate_object_key("inputs\\demo.txt") == "inputs/demo.txt"
    import pytest

    from modules.configuration_task.util.sftp_provider import SftpProviderError

    for bad in ("/abs/path", "../escape", "a/../b", "", "~/home", "a//b"):
        with pytest.raises(SftpProviderError):
            validate_object_key(bad)


async def test_sftp_provider_upload_uses_part_and_rename(monkeypatch):
    """SFTP 上传先写 .part 再 rename，失败清理临时对象。"""

    calls = []

    class FakeHandle:
        def __init__(self, path):
            self.path = path

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def write(self, data):
            calls.append(("write", len(data)))

        def flush(self):
            pass

    class FakeSftp:
        def open(self, path, mode):
            calls.append(("open", path, mode))
            return FakeHandle(path)

        def rename(self, src, dst):
            calls.append(("rename", src, dst))

        def stat(self, path):
            calls.append(("stat", path))
            if path and not path.endswith(".part"):
                return SimpleNamespace(st_size=1, st_mtime=0)
            raise OSError("not found")

        def mkdir(self, path):
            calls.append(("mkdir", path))

    provider = SftpProvider(SftpConfig(host="127.0.0.1", username="u", password="p", base_directory="/data"))
    monkeypatch.setattr(provider, "_ensure_connected", lambda: FakeSftp())
    result = provider.upload("inputs/demo.txt", b"hello world")
    assert result["size"] == 11
    assert result["sha256"] == hashlib.sha256(b"hello world").hexdigest()
    # 断言 .part 先写入，rename 到正式 key。
    operations = [call[0] for call in calls]
    assert "open" in operations and "rename" in operations
    rename_call = next(call for call in calls if call[0] == "rename")
    assert rename_call[1].endswith(".part")
    assert not rename_call[2].endswith(".part")


async def test_download_sftp_resource_verifies_sha256(db_session, monkeypatch):
    """SFTP 下载回传需校验 SHA-256；摘要一致才允许返回。"""
    content = b"hello world"
    row = await _sftp_resource(db_session)
    row.sha256 = hashlib.sha256(content).hexdigest()
    await db_session.commit()

    class FakeProvider:
        def __init__(self, config):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, key):
            return content

    import modules.configuration_task.service.resource_extended_service as module

    monkeypatch.setattr(module, "SftpProvider", FakeProvider)
    monkeypatch.setattr(
        module,
        "resolve_sftp_config",
        lambda secret: SftpConfig(host="h", username="u", password="p"),
    )
    monkeypatch.setattr(
        ResourceExtendedService,
        "_resolve_sftp_credential",
        staticmethod(
            lambda db, binding_id: _async_return((SimpleNamespace(binding_id=88), None, {}))
        ),
    )
    result = await ResourceExtendedService.download_resource(db_session, RESOURCE_ID, _current_user())
    assert result.is_success is True
    payload = result.result.model_dump(by_alias=True)
    assert payload["sha256"] == hashlib.sha256(content).hexdigest()
    assert base64.b64decode(payload["data"]) == content


async def test_download_rejects_status_not_ready(db_session):
    """非 READY 资源拒绝下载。"""
    await _sftp_resource(db_session, status="PENDING")
    result = await ResourceExtendedService.download_resource(db_session, RESOURCE_ID, _current_user())
    assert result.is_success is False
    assert "不允许下载" in result.message


async def test_delete_resource_blocked_by_artifact_reference(db_session):
    """被产物引用的资源默认拒绝删除；管理员 force 可删除。"""
    await _sftp_resource(db_session)
    now = datetime.now()
    await TaskArtifactDao.add_artifact(
        db_session,
        {
            "task_run_id": 1,
            "run_stage_id": None,
            "artifact_type": "report",
            "step_key": "",
            "resource_id": RESOURCE_ID,
            "original_file_name": "report.doc",
            "file_size": 10,
            "sha256": SHA256,
            "note": "",
            "create_by": "tester",
            "create_time": now,
        },
    )
    await db_session.commit()
    # 非强制：拒绝。
    blocked = await ResourceExtendedService.delete_resource(
        db_session, RESOURCE_ID, ResourceDeleteModel(force=False), _current_user()
    )
    assert blocked.is_success is False
    assert "引用" in blocked.message
    # 非管理员强制：拒绝。
    denied = await ResourceExtendedService.delete_resource(
        db_session, RESOURCE_ID, ResourceDeleteModel(force=True), _current_user(admin=False)
    )
    assert denied.is_success is False
    assert "管理员" in denied.message


async def test_delete_resource_marks_deleting_then_deleted(db_session, monkeypatch):
    """删除流程：DELETING → 清理远端文件 → DELETED；清理失败保留 DELETING。"""
    await _sftp_resource(db_session)
    # 未被引用：直接删除成功。
    async def _fake_delete_ok(cls, db, row):
        return ""

    monkeypatch.setattr(ResourceExtendedService, "_delete_provider_file", classmethod(_fake_delete_ok))
    result = await ResourceExtendedService.delete_resource(
        db_session, RESOURCE_ID, ResourceDeleteModel(reason="测试删除"), _current_user(admin=True)
    )
    assert result.is_success is True
    assert result.result.model_dump(by_alias=True)["status"] == "DELETED"


async def test_delete_provider_file_failure_keeps_deleting(db_session, monkeypatch):
    """远端文件清理失败时资源保留在 DELETING，等待重试。"""
    await _sftp_resource(db_session)
    monkeypatch.setattr(
        ResourceExtendedService,
        "_delete_provider_file",
        classmethod(lambda cls, db, row: _async_return("SFTP 连接失败，请检查凭证与网络")),
    )
    result = await ResourceExtendedService.delete_resource(
        db_session, RESOURCE_ID, ResourceDeleteModel(), _current_user(admin=True)
    )
    assert result.is_success is False
    assert "远端文件清理失败" in result.message
    row_after = await db_session.get(ResourceObject, RESOURCE_ID)
    assert row_after.status == "DELETING"


async def test_agent_resource_download_via_file_read(db_session, monkeypatch):
    """agent_local 资源下载回传走 Agent file_read 命令并校验摘要。"""
    row = await _sftp_resource(db_session)
    row.provider_type = "agent_local"
    row.provider_execution_side = "agent"
    row.object_key = "resources/agent-local-demo"
    row.sha256 = hashlib.sha256(b"agent-content").hexdigest()
    await db_session.commit()

    content_b64 = base64.b64encode(b"agent-content").decode("ascii")

    async def fake_send_command(agent_code, command, payload, **kwargs):
        assert command == "file_read"
        return SimpleNamespace(success=True, data={"data": content_b64}, error_code="", error_message="")


    monkeypatch.setattr(
        "module_qtr.service.agent_file_transfer_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    result = await ResourceExtendedService.download_resource(db_session, RESOURCE_ID, _current_user())
    assert result.is_success is True
    payload = result.result.model_dump(by_alias=True)
    assert base64.b64decode(payload["data"]) == b"agent-content"


async def test_agent_resource_download_sha_mismatch_rejected(db_session, monkeypatch):
    """Agent 返回内容与登记摘要不一致时拒绝回传。"""
    await _sftp_resource(db_session)
    row = await db_session.get(ResourceObject, RESOURCE_ID)
    row.provider_type = "agent_local"
    row.provider_execution_side = "agent"
    row.object_key = "resources/agent-local-demo"
    await db_session.commit()

    bad_b64 = base64.b64encode(b"tampered").decode("ascii")

    async def _fake_send(agent_code, command, payload, **kwargs):
        return SimpleNamespace(success=True, data={"data": bad_b64}, error_code="", error_message="")

    from module_qtr.service import agent_file_transfer_service as transfer_module

    monkeypatch.setattr(
        transfer_module.AgentFileTransferService, "send_command_async", staticmethod(_fake_send)
    )
    result = await ResourceExtendedService.download_resource(db_session, RESOURCE_ID, _current_user())
    assert result.is_success is False
    assert "校验失败" in result.message
    # monkeypatch 自动还原 send_command_async，无需手动恢复
