"""配置任务资源传输状态机测试。"""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from config.database import Base
from module_qtr.service.agent_file_transfer_service import AgentFileCommandResult
from module_qtr.service.agent_service import agent_sessions, agents
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.resource_transfer_do import ResourceTransfer
from modules.configuration_task.entity.vo.resource_vo import (
    ResourceTransferBeginModel,
    ResourceTransferChunkModel,
    ResourceTransferCommitModel,
)
from modules.configuration_task.service.resource_transfer_service import ResourceTransferService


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
RESOURCE_ID = 900000000000001
SHA256 = "a" * 64


@pytest_asyncio.fixture
async def db_session():
    """创建传输状态机测试所需的 SQLite 会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn, tables=[ResourceObject.__table__, ResourceTransfer.__table__]
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _current_user():
    """构造非管理员资源操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


def _resource(status="PENDING", expires_at=None):
    """构造测试资源实体。"""
    now = datetime.now()
    return ResourceObject(
        resource_id=RESOURCE_ID,
        provider_type="agent_local",
        provider_execution_side="agent",
        agent_code="agent-01",
        object_key="inputs/demo.txt",
        original_file_name="demo.txt",
        mime_type="text/plain",
        file_size=3,
        checksum_algorithm="sha256",
        sha256=SHA256,
        version=1,
        status=status,
        expires_at=expires_at,
        create_by="tester",
        create_time=now,
        update_by="tester",
        update_time=now,
    )


async def test_transfer_moves_to_ready_after_agent_commit(db_session, monkeypatch):
    """Agent begin、chunk、commit 成功后资源只能由 commit 置为 READY。"""
    db_session.add(_resource())
    await db_session.commit()
    agent_sessions["agent-01"] = "session-1"
    agents["agent-01"] = object()
    async def _fake_online(db, code):
        return True

    monkeypatch.setattr(ResourceTransferService, "_agent_online", staticmethod(_fake_online))

    async def fake_send(agent_code, command, payload, **kwargs):
        if command == "file_chunk":
            return AgentFileCommandResult(True, {"received": 3, "idempotent": False})
        if command == "file_publish_commit":
            return AgentFileCommandResult(True, {"size": 3, "sha256": SHA256})
        return AgentFileCommandResult(True, {"transfer_id": payload["transfer_id"]})

    monkeypatch.setattr(
        "modules.configuration_task.service.resource_transfer_service.AgentFileTransferService.send_command_async",
        fake_send,
    )
    try:
        begin = await ResourceTransferService.begin(
            db_session, RESOURCE_ID, ResourceTransferBeginModel(transferId="transfer-1"), _current_user()
        )
        assert begin.is_success is True
        assert begin.result.status == "UPLOADING"

        chunk = ResourceTransferChunkModel(
            index=0,
            offset=0,
            totalBytes=3,
            chunkBytes=3,
            chunkSha256="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            data="YWJj",
        )
        chunk_result = await ResourceTransferService.chunk(
            db_session, RESOURCE_ID, "transfer-1", chunk, _current_user()
        )
        assert chunk_result.is_success is True
        assert chunk_result.result.received_bytes == 3

        commit = await ResourceTransferService.commit(
            db_session, RESOURCE_ID, "transfer-1", ResourceTransferCommitModel(), _current_user()
        )
        assert commit.is_success is True
        assert commit.result.status == "COMPLETED"
        assert (await db_session.get(ResourceObject, RESOURCE_ID)).status == "READY"
        assert (await db_session.get(ResourceTransfer, "transfer-1")).status == "COMPLETED"
    finally:
        agents.pop("agent-01", None)
        agent_sessions.pop("agent-01", None)


async def test_transfer_commit_metadata_mismatch_marks_failed(db_session, monkeypatch):
    """Agent commit 返回的摘要不匹配时，资源和传输都进入 FAILED。"""
    db_session.add(_resource())
    await db_session.commit()
    agent_sessions["agent-01"] = "session-1"
    agents["agent-01"] = object()
    async def _fake_online(db, code):
        return True

    monkeypatch.setattr(ResourceTransferService, "_agent_online", staticmethod(_fake_online))
    async def _fake_send(*args, **kwargs):
        return AgentFileCommandResult(
            True,
            {"size": 3, "sha256": "b" * 64} if args[1] == "file_publish_commit" else {},
        )

    monkeypatch.setattr(
        "modules.configuration_task.service.resource_transfer_service.AgentFileTransferService.send_command_async",
        _fake_send,
    )
    try:
        await ResourceTransferService.begin(
            db_session, RESOURCE_ID, ResourceTransferBeginModel(transferId="transfer-bad"), _current_user()
        )
        result = await ResourceTransferService.commit(
            db_session, RESOURCE_ID, "transfer-bad", ResourceTransferCommitModel(), _current_user()
        )
        assert result.is_success is False
        assert result.result.error_code == "RESOURCE_METADATA_MISMATCH"
        assert (await db_session.get(ResourceObject, RESOURCE_ID)).status == "FAILED"
        assert (await db_session.get(ResourceTransfer, "transfer-bad")).status == "FAILED"
    finally:
        agents.pop("agent-01", None)
        agent_sessions.pop("agent-01", None)


async def test_expired_transfer_cannot_accept_chunk(db_session):
    """超过传输 TTL 的活动记录进入 EXPIRED，不再接受分片。"""
    resource = _resource(status="UPLOADING")
    db_session.add(resource)
    db_session.add(
        ResourceTransfer(
            transfer_id="transfer-expired",
            resource_id=RESOURCE_ID,
            agent_code="agent-01",
            session_id="session-1",
            status="UPLOADING",
            expected_size=3,
            expected_sha256=SHA256,
            version=1,
            expires_at=datetime.now() - timedelta(minutes=1),
            create_by="tester",
            update_by="tester",
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    await db_session.commit()
    chunk = ResourceTransferChunkModel(
        index=0,
        offset=0,
        totalBytes=3,
        chunkBytes=3,
        chunkSha256="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        data="YWJj",
    )
    result = await ResourceTransferService.chunk(db_session, RESOURCE_ID, "transfer-expired", chunk, _current_user())
    assert result.is_success is False
    assert result.result.status == "EXPIRED"
    assert (await db_session.get(ResourceObject, RESOURCE_ID)).status == "FAILED"


async def test_maintenance_expires_stale_resources_and_transfers():
    """过期清理任务应把到期资源收敛 EXPIRED、活动传输联动收敛。"""
    from datetime import datetime, timedelta

    from sqlalchemy.pool import StaticPool

    from config.database import Base
    from modules.configuration_task.dao.resource_transfer_dao import ResourceTransferDao
    from modules.configuration_task.entity.do.resource_transfer_do import ResourceTransfer
    from modules.configuration_task.service.task_maintenance_service import ConfigurationTaskMaintenanceService

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn, tables=[ResourceObject.__table__, ResourceTransfer.__table__]
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        past = datetime.now() - timedelta(hours=1)
        session.add(
            ResourceObject(
                resource_id=RESOURCE_ID,
                provider_type="agent_local",
                provider_execution_side="agent",
                agent_code="agent-01",
                object_key="inputs/demo.txt",
                original_file_name="demo.txt",
                mime_type="text/plain",
                file_size=3,
                checksum_algorithm="sha256",
                sha256=SHA256,
                version=1,
                status="READY",
                expires_at=past,
                create_by="tester",
                create_time=now_utc(),
                update_by="tester",
                update_time=now_utc(),
            )
        )
        session.add(
            ResourceTransfer(
                transfer_id="transfer-exp",
                resource_id=RESOURCE_ID,
                agent_code="agent-01",
                session_id="session-1",
                status="UPLOADING",
                expected_size=3,
                expected_sha256=SHA256,
                version=1,
                expires_at=past,
                create_by="tester",
                create_time=now_utc(),
                update_by="tester",
                update_time=now_utc(),
            )
        )
        await session.commit()
        result = await ConfigurationTaskMaintenanceService.cleanup_expired_resources(session)
        assert result["expired"] == 1
        assert result["transfers"] == 1
        assert (await session.get(ResourceObject, RESOURCE_ID)).status == "EXPIRED"
        transfer = await ResourceTransferDao.get_transfer(session, "transfer-exp")
        assert transfer.status == "EXPIRED"
    await engine.dispose()


def now_utc():
    """返回当前时间，供测试夹具使用。"""
    from datetime import datetime

    return datetime.now()
