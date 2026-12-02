"""配置任务运行产物受控访问与 metadata-only 状态测试。"""


import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio


async def _async_fail(message):
    return pytest.fail(message)


from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.entity.do.artifact_access_audit_do import (
    ConfigurationTaskArtifactAccessAudit,
)
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.stage_artifact_do import TaskArtifact, TaskRunStage
from modules.configuration_task.entity.do.task_do import ConfigurationTask
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.entity.vo.task_vo import AgentStepScreenshotModel
from modules.configuration_task.service.artifact_access_service import (
    ConfigurationTaskArtifactAccessService,
)
from modules.configuration_task.service.artifact_service import ConfigurationTaskArtifactService
from modules.configuration_task.service.resource_extended_service import ResourceExtendedService


def _async_return(value):
    """把常量包成协程，供 async mock 使用。"""

    async def _inner():
        return value

    return _inner()


async def _q_all(db, model):
    """异步查询模型全部行（测试断言辅助）。"""
    from sqlalchemy import select

    result = await db.execute(select(model))
    return result.scalars().all()


class _A:
    """同步查询链的异步替身：_A(db_session, Model).filter(...).one() 等。"""

    def __init__(self, db, model):
        self._db = db
        self._model = model

    async def all(self):
        return await _q_all(self._db, self._model)

    async def count(self):
        return len(await self.all())

    async def one(self):
        return (await self.all())[0]

    async def first(self):
        rows = await self.all()
        return rows[0] if rows else None

    async def get(self, pk):
        return await self._db.get(self._model, pk)

    def filter(self, *conds):
        async def _filtered():
            from sqlalchemy import select

            stmt = select(self._model)
            for cond in conds:
                stmt = stmt.where(cond)
            result = await self._db.execute(stmt)
            return result.scalars().all()

        self._filtered = _filtered
        return self

    def __getattr__(self, name):
        # delete() 等其余链式调用按全表/过滤结果执行
        if name == "delete":
            async def _delete():
                rows = await (self._filtered() if hasattr(self, "_filtered") else _q_all(self._db, self._model))
                for row in rows:
                    await self._db.delete(row)
                await self._db.commit()
                return len(rows)

            return _delete
        raise AttributeError(name)
TASK_ID = 810000000000001
RUN_ID = 810000000000002
ARTIFACT_ID = 810000000000003
RESOURCE_ID = 810000000000004
CONTENT = b"artifact-content"
CONTENT_SHA256 = hashlib.sha256(CONTENT).hexdigest()


@pytest_asyncio.fixture
async def db_session():
    """创建产物访问测试所需的 SQLite 会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
            ConfigurationTask.__table__,
            ConfigurationTaskRun.__table__,
            ResourceObject.__table__,
            TaskArtifact.__table__,
            TaskRunStage.__table__,
            ConfigurationTaskArtifactAccessAudit.__table__,
        ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _current_user(name: str, admin: bool = False):
    """构造访问操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name=name, admin=admin))


async def _seed_artifact(
    db: Session,
    *,
    task_owner: str = "task-owner",
    run_owner: str = "run-owner",
    artifact_owner: str = "artifact-owner",
    resource_owner: str = "resource-owner",
    artifact_id: int = ARTIFACT_ID,
    run_id: int = RUN_ID,
    resource_id: int = RESOURCE_ID,
    provider_type: str = "agent_local",
    provider_execution_side: str = "agent",
    object_key: str = "resources/agent-local-demo",
    mime_type: str = "text/plain",
    file_name: str = "result.txt",
    file_size: int = len(CONTENT),
    sha256: str = CONTENT_SHA256,
    resource_status: str = "READY",
    availability_status: str = "ONLINE",
    expires_at: datetime | None = None,
):
    """写入一组可独立修改归属和元数据的任务、运行、资源和产物。"""
    now = datetime.now()
    db.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="产物访问任务",
            agent_code="agent-01",
            status="ACTIVE",
            create_by=task_owner,
            create_time=now,
            update_by=task_owner,
            update_time=now,
        )
    )
    db.add(
        ConfigurationTaskRun(
            task_run_id=run_id,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="SUCCESS",
            create_by=run_owner,
            create_time=now,
            update_by=run_owner,
            update_time=now,
        )
    )
    db.add(
        ResourceObject(
            resource_id=resource_id,
            provider_type=provider_type,
            provider_execution_side=provider_execution_side,
            agent_code="agent-01",
            object_key=object_key,
            original_file_name=file_name,
            mime_type=mime_type,
            file_size=file_size,
            checksum_algorithm="sha256",
            sha256=sha256,
            version=1,
            status=resource_status,
            expires_at=expires_at,
            create_by=resource_owner,
            create_time=now,
            update_by=resource_owner,
            update_time=now,
        )
    )
    db.add(
        TaskArtifact(
            artifact_id=artifact_id,
            task_run_id=run_id,
            run_stage_id=None,
            artifact_type="execution_log",
            step_key="",
            step_id="",
            evidence_type="execution_log",
            evidence_key="execution-log",
            sequence_no=1,
            availability_status=availability_status,
            provider_type=provider_type,
            agent_code="agent-01",
            object_key=object_key,
            mime_type=mime_type,
            resource_id=resource_id,
            original_file_name=file_name,
            file_size=file_size,
            sha256=sha256,
            note="测试产物",
            create_by=artifact_owner,
            create_time=now,
        )
    )
    await db.commit()


def _patch_read_content(monkeypatch, content: bytes = CONTENT):
    """隔离正文读取 Provider，只验证访问服务的后置校验。"""
    monkeypatch.setattr(
        ResourceExtendedService,
        "read_resource_content",
        staticmethod(lambda db, row, operator: _async_return(content)),
    )


async def test_artifact_access_allows_task_run_artifact_and_admin_owners(db_session, monkeypatch):
    """任务、运行、产物和资源任一归属者以及管理员均可访问。"""
    await _seed_artifact(db_session)
    _patch_read_content(monkeypatch)

    for operator in ("task-owner", "run-owner", "artifact-owner", "resource-owner"):
        result = await ConfigurationTaskArtifactAccessService.access_artifact(
            db_session, ARTIFACT_ID, _current_user(operator), "download"
        )
        assert result.is_success is True
        assert result.result is not None
        assert result.result.disposition == "attachment"

    admin_result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("admin", admin=True), "download"
    )
    assert admin_result.is_success is True
    assert await _A(db_session, ConfigurationTaskArtifactAccessAudit).count() == 5


async def test_artifact_access_denies_unrelated_user_and_records_audit(db_session, monkeypatch):
    """无关用户不能仅凭 artifact_id 读取正文，失败也要写审计。"""
    await _seed_artifact(db_session)
    _patch_read_content(monkeypatch)

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("unrelated"), "preview"
    )

    assert result.is_success is False
    assert result.error_code == "ACCESS_DENIED"
    assert result.result is None
    audit = await _A(db_session, ConfigurationTaskArtifactAccessAudit).one()
    assert audit.action == "preview"
    assert audit.success is False
    assert audit.error_code == "ACCESS_DENIED"
    assert "unrelated" == audit.operator


async def test_artifact_access_unknown_artifact_records_failure_audit(db_session):
    """未知产物返回稳定错误码，并保留可追踪的失败审计。"""
    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, 899999999999999, _current_user("tester"), "download"
    )

    assert result.is_success is False
    assert result.error_code == "ARTIFACT_NOT_FOUND"
    audit = await _A(db_session, ConfigurationTaskArtifactAccessAudit).one()
    assert audit.artifact_id == 899999999999999
    assert audit.task_run_id is None
    assert audit.resource_id is None


async def test_artifact_access_rejects_missing_run_and_resource(db_session):
    """运行不存在或资源不存在时不能继续读取 Provider。"""
    now = datetime.now()
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="产物访问任务",
            agent_code="agent-01",
            status="ACTIVE",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    db_session.add(
        TaskArtifact(
            artifact_id=ARTIFACT_ID,
            task_run_id=999999999999998,
            artifact_type="execution_log",
            evidence_type="execution_log",
            evidence_key="missing-run",
            provider_type="agent_local",
            agent_code="agent-01",
            object_key="resources/missing",
            mime_type="text/plain",
            resource_id=RESOURCE_ID,
            original_file_name="missing.txt",
            file_size=1,
            sha256="a" * 64,
            create_by="owner",
            create_time=now,
        )
    )
    await db_session.commit()

    missing_run = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("owner"), "download"
    )
    assert missing_run.error_code == "RUN_NOT_FOUND"

    await _A(db_session, TaskArtifact).delete()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="SUCCESS",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    db_session.add(
        TaskArtifact(
            artifact_id=ARTIFACT_ID,
            task_run_id=RUN_ID,
            artifact_type="execution_log",
            evidence_type="execution_log",
            evidence_key="missing-resource",
            availability_status="ONLINE",
            provider_type="agent_local",
            agent_code="agent-01",
            object_key="resources/missing",
            mime_type="text/plain",
            resource_id=RESOURCE_ID,
            original_file_name="missing.txt",
            file_size=1,
            sha256="a" * 64,
            create_by="owner",
            create_time=now,
        )
    )
    await db_session.commit()

    missing_resource = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("owner"), "download"
    )
    assert missing_resource.error_code == "RESOURCE_NOT_FOUND"


async def test_artifact_access_rejects_inconsistent_metadata(db_session):
    """产物和资源的大小、摘要、MIME、Agent、定位键不一致均拒绝。"""
    mismatch_cases = (
        ("file_size", "SIZE_MISMATCH"),
        ("sha256", "CHECKSUM_MISMATCH"),
        ("mime_type", "METADATA_MISMATCH"),
        ("agent_code", "METADATA_MISMATCH"),
        ("object_key", "METADATA_MISMATCH"),
    )
    for index, (field, expected_code) in enumerate(mismatch_cases, start=1):
        await db_session.rollback()
        await _A(db_session, TaskArtifact).delete()
        await _A(db_session, ResourceObject).delete()
        await _A(db_session, ConfigurationTaskRun).delete()
        await _A(db_session, ConfigurationTask).delete()
        await db_session.commit()
        await _seed_artifact(
            db_session,
            artifact_id=ARTIFACT_ID + index,
            run_id=RUN_ID + index,
            resource_id=RESOURCE_ID + index,
        )
        artifact = await db_session.get(TaskArtifact, ARTIFACT_ID + index)
        if field == "file_size":
            artifact.file_size += 1
        elif field == "sha256":
            artifact.sha256 = "b" * 64
        elif field == "mime_type":
            artifact.mime_type = "application/json"
        elif field == "agent_code":
            artifact.agent_code = "agent-other"
        else:
            artifact.object_key = "resources/other"
        await db_session.commit()

        result = await ConfigurationTaskArtifactAccessService.access_artifact(
            db_session, ARTIFACT_ID + index, _current_user("task-owner"), "download"
        )
        assert result.error_code == expected_code


async def test_preview_requires_safe_mime_and_download_sanitizes_file_name(db_session, monkeypatch):
    """预览只允许安全 MIME，下载文件名不得携带路径或控制字符。"""
    await _seed_artifact(db_session, mime_type="application/pdf", file_name="../report<>.pdf")
    _patch_read_content(monkeypatch)

    preview = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "preview"
    )
    assert preview.is_success is False
    assert preview.error_code == "PREVIEW_UNSUPPORTED"

    download = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert download.is_success is True
    assert download.result is not None
    assert download.result.file_name == "report_.pdf"
    assert download.result.disposition == "attachment"


async def test_artifact_access_rejects_unavailable_expired_and_read_checksum_mismatch(
    db_session, monkeypatch
):
    """不可用、过期和读取后摘要不一致均拒绝正文。"""
    await _seed_artifact(db_session, resource_status="FAILED", availability_status="AGENT_OFFLINE")
    unavailable = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert unavailable.error_code == "ARTIFACT_UNAVAILABLE"

    await _A(db_session, TaskArtifact).delete()
    await _A(db_session, ResourceObject).delete()
    await _A(db_session, ConfigurationTaskRun).delete()
    await _A(db_session, ConfigurationTask).delete()
    await db_session.commit()
    await _seed_artifact(db_session, expires_at=datetime.now() - timedelta(minutes=1))
    expired = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert expired.error_code == "RESOURCE_EXPIRED"

    await _A(db_session, TaskArtifact).delete()
    await _A(db_session, ResourceObject).delete()
    await _A(db_session, ConfigurationTaskRun).delete()
    await _A(db_session, ConfigurationTask).delete()
    await db_session.commit()
    await _seed_artifact(db_session)
    _patch_read_content(monkeypatch, b"tampered")
    mismatch = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert mismatch.error_code == "CHECKSUM_MISMATCH"
    assert mismatch.result is None


async def test_report_provider_reads_fixed_directory_without_agent(monkeypatch, db_session, tmp_path: Path):
    """服务端报告只能从固定目录读取，不应调用 Agent。"""
    import modules.configuration_task.service.resource_extended_service as resource_module

    report_hash = "a" * 16
    report_path = tmp_path / f"{RUN_ID}_{report_hash}.doc"
    report_path.write_bytes(CONTENT)
    monkeypatch.setattr(resource_module, "RUN_REPORTS_DIR", tmp_path)
    monkeypatch.setattr(
        resource_module.AgentFileTransferService,
        "send_command",
        staticmethod(lambda *args, **kwargs: _async_fail("服务端报告不应调用 Agent")),
    )
    await _seed_artifact(
        db_session,
        provider_type="report",
        provider_execution_side="server",
        object_key=f"reports/{RUN_ID}/{report_hash}",
        file_name="report.doc",
    )

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert result.is_success is True
    assert result.result is not None
    assert result.result.content == CONTENT


async def test_sftp_provider_is_selected_before_server_side_report(monkeypatch, db_session):
    """SFTP 虽然在服务端执行，也必须走 SFTP Provider 而不是报告目录。"""
    import modules.configuration_task.service.resource_extended_service as resource_module

    calls = []

    class FakeProvider:
        def __init__(self, config):
            calls.append(("init", config))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def download(self, object_key):
            calls.append(("download", object_key))
            return CONTENT

    monkeypatch.setattr(resource_module, "SftpProvider", FakeProvider)
    monkeypatch.setattr(
        resource_module,
        "resolve_sftp_config",
        lambda secret: SimpleNamespace(secret=secret),
    )
    monkeypatch.setattr(
        ResourceExtendedService,
        "_resolve_sftp_credential",
        staticmethod(lambda db, binding_id: _async_return((SimpleNamespace(binding_id=88), None, {}))),
    )
    await _seed_artifact(
        db_session,
        provider_type="sftp",
        provider_execution_side="server",
        object_key="inputs/demo.txt",
        file_name="demo.txt",
    )
    resource = await db_session.get(ResourceObject, RESOURCE_ID)
    resource.audit_message = "SFTP_UPLOAD|bindingId=88|operator=task-owner"
    await db_session.commit()

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert result.is_success is True
    assert ("download", "inputs/demo.txt") in calls


async def test_agent_provider_sends_expected_size_and_sha256(monkeypatch, db_session):
    """Agent file_read 使用受控本地 ID，并携带 expected size/hash。"""
    calls = []

    async def fake_send_command(agent_code, command, payload, **kwargs):
        calls.append((agent_code, command, payload, kwargs))
        return SimpleNamespace(
            success=True,
            data={"data": "YXJ0aWZhY3QtY29udGVudA=="},
            error_code="",
            error_message="",
        )

    monkeypatch.setattr(
        "module_qtr.service.agent_file_transfer_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    await _seed_artifact(db_session)

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert result.is_success is True
    assert calls[0][1] == "file_read"
    # 资源 ID 按登记行主键下发（Agent 定位键固定 resources/{resourceId}），
    # 不再从 objectKey 末段解析。
    assert calls[0][2] == {
        "resource_id": str(RESOURCE_ID),
        "expected_size": len(CONTENT),
        "expected_sha256": CONTENT_SHA256,
    }


@pytest.mark.parametrize(
    ("error_code", "expected_availability"),
    [
        ("AGENT_OFFLINE", "AGENT_OFFLINE"),
        ("RESOURCE_NOT_FOUND", "NOT_FOUND"),
        ("RESOURCE_EXPIRED", "NOT_FOUND"),
        ("CHECKSUM_MISMATCH", "CHECKSUM_MISMATCH"),
        ("SIZE_MISMATCH", "CHECKSUM_MISMATCH"),
    ],
)
async def test_metadata_only_file_stat_failure_states(
    db_session, monkeypatch, error_code: str, expected_availability: str
):
    """metadata-only file_stat 失败时资源不可 READY，产物保留明确不可用状态。"""
    calls = []

    async def fake_send_command(agent_code, command, payload, **kwargs):
        calls.append((agent_code, command, payload, kwargs))
        return SimpleNamespace(
            success=False,
            data={},
            error_code=error_code,
            error_message=f"模拟 {error_code}",
        )

    monkeypatch.setattr(
        "modules.configuration_task.service.artifact_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="RUNNING",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    await db_session.commit()
    model = AgentStepScreenshotModel(
        taskRunId=str(RUN_ID),
        artifactType="step_screenshot",
        providerType="agent_local",
        agentCode="agent-01",
        objectKey="resources/agent-local-demo",
        fileName="capture.png",
        mimeType="image/png",
        fileSize=len(CONTENT),
        sha256=CONTENT_SHA256,
    )

    result = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model, _current_user("owner")
    )

    assert result.is_success is True
    assert calls[0][1] == "file_stat"
    assert calls[0][2]["resource_id"] == "agent-local-demo"
    assert calls[0][2]["expected_size"] == len(CONTENT)
    assert calls[0][2]["expected_sha256"] == CONTENT_SHA256
    resource = await _A(db_session, ResourceObject).one()
    artifact = await _A(db_session, TaskArtifact).one()
    assert resource.status == "FAILED"
    assert resource.error_code == error_code
    assert artifact.availability_status == expected_availability


async def test_metadata_only_file_stat_success_marks_ready_and_online(db_session, monkeypatch):
    """file_stat 返回真实匹配摘要时才允许 READY/ONLINE。"""
    calls = []

    async def fake_send_command(agent_code, command, payload, **kwargs):
        calls.append((agent_code, command, payload, kwargs))
        return SimpleNamespace(
            success=True,
            data={"size": len(CONTENT), "sha256": CONTENT_SHA256},
            error_code="",
            error_message="",
        )

    monkeypatch.setattr(
        "modules.configuration_task.service.artifact_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="RUNNING",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    await db_session.commit()
    model = AgentStepScreenshotModel(
        taskRunId=str(RUN_ID),
        artifactType="step_screenshot",
        providerType="agent_local",
        agentCode="agent-01",
        objectKey="resources/agent-local-demo",
        fileName="capture.png",
        mimeType="image/png",
        fileSize=len(CONTENT),
        sha256=CONTENT_SHA256,
    )

    result = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model, _current_user("owner")
    )

    assert result.is_success is True
    assert calls[0][1] == "file_stat"
    resource = await _A(db_session, ResourceObject).one()
    artifact = await _A(db_session, TaskArtifact).one()
    assert resource.status == "READY"
    assert artifact.availability_status == "ONLINE"


async def test_metadata_only_register_persists_expires_from_report_and_probe(db_session, monkeypatch):
    """登记链路 expires 落库：优先取上报值，缺省回退 file_stat 响应值。"""
    captured = {}

    async def fake_send_command(agent_code, command, payload, **kwargs):
        captured["payload"] = payload
        return SimpleNamespace(
            success=True,
            data={"size": len(CONTENT), "sha256": CONTENT_SHA256, "expires": "2026-11-20T00:00:00+00:00"},
            error_code="",
            error_message="",
        )

    monkeypatch.setattr(
        "modules.configuration_task.service.artifact_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="RUNNING",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    await db_session.commit()

    # 场景1：上报带 expires（驼峰别名），优先使用上报值
    model = AgentStepScreenshotModel(
        taskRunId=str(RUN_ID),
        artifactType="step_screenshot",
        providerType="agent_local",
        agentCode="agent-01",
        objectKey="resources/agent-local-demo",
        fileName="capture.png",
        mimeType="image/png",
        fileSize=len(CONTENT),
        sha256=CONTENT_SHA256,
        expires="2026-11-20T08:00:00Z",
    )
    result = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model, _current_user("owner")
    )
    assert result.is_success is True
    resource = await _A(db_session, ResourceObject).one()
    assert resource.expires_at is not None
    assert resource.expires_at.year == 2026 and resource.expires_at.month == 11

    # 场景2：上报不带 expires，回退 file_stat 响应中的 expires
    # （stepId/evidenceKey 区分开，避免命中同证据身份的重复登记回查分支）
    model2 = AgentStepScreenshotModel(
        taskRunId=str(RUN_ID),
        artifactType="step_screenshot",
        providerType="agent_local",
        agentCode="agent-01",
        objectKey="resources/agent-local-demo-2",
        stepId="step-second",
        evidenceKey="step-second",
        fileName="capture2.png",
        mimeType="image/png",
        fileSize=len(CONTENT),
        sha256=CONTENT_SHA256,
    )
    result2 = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model2, _current_user("owner")
    )
    assert result2.is_success is True
    resources = await _q_all(db_session, ResourceObject)
    second = next(r for r in resources if r.object_key == "resources/agent-local-demo-2")
    # 探测响应 expires 为 2026-11-20T00:00:00+00:00（UTC），落库转为本地时区的 naive datetime
    assert second.expires_at is not None


async def test_register_idempotent_duplicate_returns_existing_without_error(db_session, monkeypatch):
    """相同证据身份重复上报命中幂等分支：返回"产物已登记"且不抛 MissingGreenlet。

    既有缺陷回归用例：幂等分支原先先 rollback 再读 ORM 实体，rollback 使实体
    过期触发同步 IO（MissingGreenlet 500），幂等去重实际一打就炸。
    """
    async def fake_send_command(agent_code, command, payload, **kwargs):
        return SimpleNamespace(
            success=True,
            data={"size": len(CONTENT), "sha256": CONTENT_SHA256, "expires": "2026-11-20T00:00:00+00:00"},
            error_code="",
            error_message="",
        )

    monkeypatch.setattr(
        "modules.configuration_task.service.artifact_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=1,
            version_no=1,
            agent_code="agent-01",
            status="RUNNING",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    await db_session.commit()

    model = AgentStepScreenshotModel(
        taskRunId=str(RUN_ID),
        artifactType="step_screenshot",
        providerType="agent_local",
        agentCode="agent-01",
        objectKey="resources/agent-local-demo",
        fileName="capture.png",
        mimeType="image/png",
        fileSize=len(CONTENT),
        sha256=CONTENT_SHA256,
    )
    first = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model, _current_user("owner")
    )
    assert first.is_success is True

    # 完全相同证据身份再次上报：命中幂等分支，成功返回且产物不重复
    second = await ConfigurationTaskArtifactService.register_agent_screenshot(
        db_session, model, _current_user("owner")
    )
    assert second.is_success is True
    assert second.message == "产物已登记"
    assert second.result.artifact_id == first.result.artifact_id
    artifacts = await _q_all(db_session, TaskArtifact)
    assert len(artifacts) == 1


async def test_resource_not_found_converges_status_and_blocks_repeat_agent_calls(db_session, monkeypatch):
    """Agent 报 RESOURCE_NOT_FOUND 时收敛资源/产物状态，后续访问不再打 Agent。"""
    call_count = {"read": 0}

    async def fake_send_command(agent_code, command, payload, **kwargs):
        if command == "file_read":
            call_count["read"] += 1
            return SimpleNamespace(
                success=False,
                data={},
                error_code="RESOURCE_NOT_FOUND",
                error_message="资源不存在",
            )
        return SimpleNamespace(success=False, data={}, error_code="AGENT_TRANSPORT_5008", error_message="离线")

    monkeypatch.setattr(
        "module_qtr.service.agent_file_transfer_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    await _seed_artifact(db_session)

    first = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert first.is_success is False
    assert first.error_code == "RESOURCE_NOT_FOUND"
    resource = await _A(db_session, ResourceObject).one()
    artifact = await _A(db_session, TaskArtifact).one()
    assert resource.status == "FAILED"
    assert resource.error_code == "RESOURCE_NOT_FOUND"
    assert artifact.availability_status == "NOT_FOUND"

    # 收敛后第二次访问走"产物当前不可取回"，不再向 Agent 发 file_read
    second = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert second.is_success is False
    assert second.error_code == "ARTIFACT_UNAVAILABLE"
    assert call_count["read"] == 1


async def test_expired_agent_resource_self_heals_via_file_stat(db_session, monkeypatch):
    """服务端已判过期的 agent_local 资源：file_stat 仍有效则同步新 expires 并放行读取。"""
    # 续期时间用「当前时间 + 7 天」动态生成（硬编码日期随时间推移会过期导致断言腐烂）
    new_expires = (
        (datetime.now(timezone.utc) + timedelta(days=7))
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )

    async def fake_send_command(agent_code, command, payload, **kwargs):
        assert command == "file_stat"
        return SimpleNamespace(
            success=True,
            data={"size": len(CONTENT), "sha256": CONTENT_SHA256, "expires": new_expires},
            error_code="",
            error_message="",
        )

    monkeypatch.setattr(
        "module_qtr.service.agent_file_transfer_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )
    monkeypatch.setattr(
        "modules.configuration_task.service.resource_extended_service.ResourceExtendedService.read_resource_content",
        staticmethod(lambda db, row, operator: _async_content(CONTENT)),
    )
    await _seed_artifact(
        db_session,
        expires_at=datetime.now() - timedelta(days=1),
    )

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert result.is_success is True
    resource = await _A(db_session, ResourceObject).one()
    assert resource.status == "READY"
    assert resource.expires_at is not None
    assert resource.expires_at > datetime.now()


async def test_expired_agent_resource_stays_expired_when_agent_confirms_gone(db_session, monkeypatch):
    """Agent 端文件已被清理（file_stat 失败）时保持过期判定，不放行读取。"""
    read_attempts = []

    async def fake_send_command(agent_code, command, payload, **kwargs):
        return SimpleNamespace(
            success=False,
            data={},
            error_code="RESOURCE_NOT_FOUND",
            error_message="资源不存在",
        )

    monkeypatch.setattr(
        "module_qtr.service.agent_file_transfer_service.AgentFileTransferService.send_command_async",
        staticmethod(fake_send_command),
    )

    async def fail_read(db, row, operator):
        read_attempts.append(1)
        raise AssertionError("过期自愈失败后不应继续读取资源")

    monkeypatch.setattr(
        "modules.configuration_task.service.resource_extended_service.ResourceExtendedService.read_resource_content",
        staticmethod(fail_read),
    )
    await _seed_artifact(
        db_session,
        expires_at=datetime.now() - timedelta(days=1),
    )

    result = await ConfigurationTaskArtifactAccessService.access_artifact(
        db_session, ARTIFACT_ID, _current_user("task-owner"), "download"
    )
    assert result.is_success is False
    assert result.error_code == "RESOURCE_EXPIRED"
    assert not read_attempts


def _async_content(content: bytes):
    """构造 awaitable 内容，替身 read_resource_content 使用。"""
    async def _inner():
        return content

    return _inner()
