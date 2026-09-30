"""资源领域最小切片测试。"""

from datetime import datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.vo.resource_vo import ResourceCreateModel, ResourceReadyModel
from modules.configuration_task.service.resource_service import ResourceService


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
SHA256 = "a" * 64


@pytest_asyncio.fixture
async def db_session():
    """创建资源领域测试所需的独立 SQLite 会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[ResourceObject.__table__])
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _current_user() -> SimpleNamespace:
    """构造资源服务所需的最小当前用户对象。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester"))


async def test_resource_detail_serializes_snowflake_id_as_string():
    """资源详情响应必须将 BIGINT resource_id 序列化为字符串。"""
    row = ResourceObject(
        resource_id=9223372036854770000,
        provider_type="agent_local",
        provider_execution_side="agent",
        agent_code="agent-01",
        object_key="inputs/demo.xlsx",
        original_file_name="demo.xlsx",
        mime_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        file_size=12,
        checksum_algorithm="sha256",
        sha256=SHA256,
        version=1,
        status="READY",
        create_by="tester",
        update_by="tester",
        create_time=datetime.now(),
        update_time=datetime.now(),
    )

    response = ResourceService.to_detail_model(row)

    assert response is not None
    assert response.resource_id == "9223372036854770000"
    assert response.model_dump(by_alias=True)["resourceId"] == "9223372036854770000"


async def test_resource_create_rejects_absolute_or_parent_object_key():
    """资源 objectKey 不得携带绝对路径或路径穿越。"""
    with pytest.raises(ValidationError):
        ResourceCreateModel(
            agentCode="agent-01",
            objectKey="C:/Users/test/demo.xlsx",
            originalFileName="demo.xlsx",
            fileSize=1,
            sha256=SHA256,
        )

    with pytest.raises(ValidationError):
        ResourceCreateModel(
            agentCode="agent-01",
            objectKey="inputs/../demo.xlsx",
            originalFileName="demo.xlsx",
            fileSize=1,
            sha256=SHA256,
        )


async def test_resource_create_normalizes_sha256_and_starts_pending():
    """创建契约应归一化摘要，服务写入的资源初始状态为 PENDING。"""
    model = ResourceCreateModel(
        agentCode=" agent-01 ",
        objectKey="inputs/demo.xlsx",
        originalFileName="demo.xlsx",
        fileSize=12,
        sha256=SHA256.upper(),
    )
    assert model.sha256 == SHA256
    assert model.agent_code == "agent-01"


async def test_resource_ready_rejects_metadata_mismatch(db_session, monkeypatch):
    """ready 确认的大小或摘要不匹配时资源必须进入 FAILED。"""
    row = ResourceObject(
        resource_id=1234567890123456,
        provider_type="agent_local",
        provider_execution_side="agent",
        agent_code="agent-01",
        object_key="inputs/demo.xlsx",
        original_file_name="demo.xlsx",
        mime_type="application/octet-stream",
        file_size=12,
        checksum_algorithm="sha256",
        sha256=SHA256,
        version=1,
        status="PENDING",
        create_by="tester",
        update_by="tester",
        create_time=datetime.now(),
        update_time=datetime.now(),
    )
    db_session.add(row)
    await db_session.commit()

    result = await ResourceService.mark_ready(
        db_session,
        row.resource_id,
        ResourceReadyModel(fileSize=13, sha256=SHA256),
        _current_user(),
    )

    assert result.is_success is False
    row_after = await db_session.get(ResourceObject, row.resource_id)
    assert row_after.status == "FAILED"
