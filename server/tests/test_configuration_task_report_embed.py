"""配置任务报告嵌图自愈测试：AGENT_OFFLINE 产物在嵌图前重探测恢复后应正常嵌入。"""


import hashlib
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.stage_artifact_do import TaskArtifact
from modules.configuration_task.entity.do.task_do import ConfigurationTask
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.service.report_service import ConfigurationTaskReportService

TASK_ID = 820000000000001
RUN_ID = 820000000000002
RESOURCE_ID = 820000000000004
CONTENT = b"report-embed-content"
CONTENT_SHA256 = hashlib.sha256(CONTENT).hexdigest()


@pytest_asyncio.fixture
async def db_session():
    """创建报告嵌图测试所需的 SQLite 会话。"""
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
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _seed_offline_screenshot(db: Session) -> TaskArtifact:
    """写入一张登记时探测超时（AGENT_OFFLINE）的截图产物。"""
    now = datetime.now()
    db.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="报告嵌图任务",
            agent_code="agent-01",
            status="ACTIVE",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    db.add(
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
    db.add(
        ResourceObject(
            resource_id=RESOURCE_ID,
            provider_type="agent_local",
            provider_execution_side="agent",
            agent_code="agent-01",
            object_key="resources/evidence-offline-demo",
            original_file_name="step.png",
            mime_type="image/png",
            file_size=len(CONTENT),
            checksum_algorithm="sha256",
            sha256=CONTENT_SHA256,
            version=1,
            status="FAILED",
            error_code="AGENT_TRANSPORT_407",
            create_by="owner",
            create_time=now,
            update_by="owner",
            update_time=now,
        )
    )
    artifact = TaskArtifact(
        artifact_id=820000000000003,
        task_run_id=RUN_ID,
        run_stage_id=None,
        artifact_type="step_screenshot",
        step_key="step-1",
        step_id="step-1",
        evidence_type="screenshot",
        evidence_key="evidence-offline-demo",
        sequence_no=1,
        availability_status="AGENT_OFFLINE",
        provider_type="agent_local",
        agent_code="agent-01",
        object_key="resources/evidence-offline-demo",
        mime_type="image/png",
        resource_id=RESOURCE_ID,
        original_file_name="step.png",
        file_size=len(CONTENT),
        sha256=CONTENT_SHA256,
        note="测试产物",
        create_by="owner",
        create_time=now,
    )
    db.add(artifact)
    await db.commit()
    return artifact


def _patch_reprobe(monkeypatch, *, success: bool) -> list:
    """替身重探测：记录调用并按 success 返回，避免真实 Agent 通信。"""
    calls = []

    async def _fake_reprobe(cls, db, artifact, resource):  # noqa: ARG001
        calls.append(artifact.artifact_id)
        if not success:
            return False
        artifact.availability_status = "ONLINE"
        resource.status = "READY"
        resource.error_code = ""
        resource.error_message = ""
        await db.commit()
        return True

    monkeypatch.setattr(
        "modules.configuration_task.service.artifact_access_service."
        "ConfigurationTaskArtifactAccessService.reprobe_offline_artifact",
        classmethod(_fake_reprobe),
    )
    return calls


def _patch_read_content(monkeypatch, content: bytes = CONTENT) -> None:
    """替身正文读取：按资源执行侧返回固定内容。"""

    async def _fake_read(cls, db, resource, operator):  # noqa: ARG001
        return content

    monkeypatch.setattr(
        "modules.configuration_task.service.resource_extended_service."
        "ResourceExtendedService.read_resource_content",
        classmethod(_fake_read),
    )


@pytest.mark.asyncio
async def test_embed_reprobes_offline_artifact_and_recovers(db_session, monkeypatch):
    """AGENT_OFFLINE 截图重探测恢复后应嵌入报告，且产物状态落库为 ONLINE。"""
    artifact = await _seed_offline_screenshot(db_session)
    reprobe_calls = _patch_reprobe(monkeypatch, success=True)
    _patch_read_content(monkeypatch)

    embedded = await ConfigurationTaskReportService._load_embedded_images(
        db_session, [artifact]
    )

    assert reprobe_calls == [artifact.artifact_id]
    assert artifact.artifact_id in embedded
    assert embedded[artifact.artifact_id].startswith("data:image/png;base64,")

    row = (
        (await db_session.execute(select(TaskArtifact).where(TaskArtifact.artifact_id == artifact.artifact_id)))
        .scalars()
        .one()
    )
    assert row.availability_status == "ONLINE"


@pytest.mark.asyncio
async def test_embed_skips_artifact_when_reprobe_fails(db_session, monkeypatch):
    """重探测未恢复的产物应跳过并保持 AGENT_OFFLINE，不产出嵌图。"""
    artifact = await _seed_offline_screenshot(db_session)
    reprobe_calls = _patch_reprobe(monkeypatch, success=False)
    _patch_read_content(monkeypatch)

    embedded = await ConfigurationTaskReportService._load_embedded_images(
        db_session, [artifact]
    )

    assert reprobe_calls == [artifact.artifact_id]
    assert artifact.artifact_id not in embedded

    row = (
        (await db_session.execute(select(TaskArtifact).where(TaskArtifact.artifact_id == artifact.artifact_id)))
        .scalars()
        .one()
    )
    assert row.availability_status == "AGENT_OFFLINE"


@pytest.mark.asyncio
async def test_embed_online_artifact_without_reprobe(db_session, monkeypatch):
    """已 ONLINE 的产物不应触发重探测，直接嵌入。"""
    artifact = await _seed_offline_screenshot(db_session)
    artifact.availability_status = "ONLINE"
    await db_session.commit()
    reprobe_calls = _patch_reprobe(monkeypatch, success=True)
    _patch_read_content(monkeypatch)

    embedded = await ConfigurationTaskReportService._load_embedded_images(
        db_session, [artifact]
    )

    assert reprobe_calls == []
    assert artifact.artifact_id in embedded
