"""配置任务定时触发与调度配置测试。"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from config.database import Base
from module_hrm.dao.agent_dao import AgentDao
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.stage_artifact_do import ConfigurationTaskStage, TaskRunStage
from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskCredentialMapping,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.entity.vo.task_vo import TaskScheduleModel
from modules.configuration_task.service.task_schedule_service import (
    ConfigurationTaskScheduleService,
)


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

TASK_ID = 500000000000001


@pytest.fixture(autouse=True)
def fake_registered_agent(monkeypatch):
    """默认 Agent 已登记。"""

    class _FakeAgent:
        agent_id = 1
        agent_code = "agent-01"

    # task_run_service 迁移后调用同步变体 get_agent_by_code_sync，mock 目标同步更新。
    async def _fake_get_agent(db, code):
        return _FakeAgent()

    monkeypatch.setattr(AgentDao, "get_agent_by_code", staticmethod(_fake_get_agent))
    yield


@pytest_asyncio.fixture
async def db_session():
    """创建调度测试所需的 SQLite 会话。"""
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
            ConfigurationTaskVersion.__table__,
            ConfigurationTaskRun.__table__,
            ResourceObject.__table__,
            ConfigurationTaskStage.__table__,
            ConfigurationTaskCredentialMapping.__table__,
            TaskRunStage.__table__,
        ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    # 后台执行任务使用独立会话：把服务的会话工厂指到测试引擎（SQLite 内存库）。
    import modules.configuration_task.service.task_run_service as run_module

    original_factory = run_module.loop_bound_session_factory
    run_module.loop_bound_session_factory = lambda: maker
    try:
        async with maker() as session:
            yield session
    finally:
        run_module.loop_bound_session_factory = original_factory
    await engine.dispose()


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


async def _task(db, remark=""):
    """写入测试任务。"""
    from datetime import datetime

    now = datetime.now()
    row = ConfigurationTask(
        task_id=TASK_ID,
        task_name="调度任务",
        agent_code="agent-01",
        status="ACTIVE",
        remark=remark,
        create_time=now,
        update_time=now,
    )
    db.add(row)
    await db.commit()
    return row


async def test_cron_validation_requires_five_fields():
    """cron 必须是 5 字段表达式。"""
    import pydantic

    with pytest.raises(pydantic.ValidationError):
        TaskScheduleModel(enabled=True, cron="0 9 * *")
    model = TaskScheduleModel(enabled=True, cron="0 9 * * *")
    assert model.cron == "0 9 * * *"


async def _published_version(db, version_no=1):
    """写入已发布版本并设置任务当前版本指针。"""
    from datetime import datetime

    db.add(
        ConfigurationTaskVersion(
            version_id=version_no,
            task_id=TASK_ID,
            version_no=version_no,
            status="PUBLISHED",
            start_url="https://example.test/",
            steps_json='[{"stepKey":"s1","actionType":"click","enabled":true}]',
            publish_time=datetime.now(),
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    task = await db.get(ConfigurationTask, TASK_ID)
    task.current_version_id = version_no
    task.current_version_no = version_no
    await db.commit()


async def test_save_and_get_schedule_roundtrip(db_session):
    """调度配置保存后可完整读回，且保留 remark 其他内容。"""
    await _task(db_session, remark="业务备注")
    await _published_version(db_session)
    result = await ConfigurationTaskScheduleService.save_schedule(
        db_session,
        TASK_ID,
        TaskScheduleModel(enabled=True, cron="0 9 * * 1-5"),
        _user(),
    )
    assert result.is_success is True
    schedule = await ConfigurationTaskScheduleService.get_schedule(db_session, TASK_ID)
    assert schedule.enabled is True
    assert schedule.cron == "0 9 * * 1-5"
    # remark 业务内容保留在调度段之后。
    task = await db_session.get(ConfigurationTask, TASK_ID)
    assert "业务备注" in task.remark


async def test_save_schedule_requires_published_version(db_session):
    """启用定时时引用未发布版本必须被拒绝。"""
    await _task(db_session)
    result = await ConfigurationTaskScheduleService.save_schedule(
        db_session,
        TASK_ID,
        TaskScheduleModel(enabled=True, cron="0 9 * * *", versionNo=9),
        _user(),
    )
    assert result.is_success is False
    assert "未发布" in result.message


async def test_save_schedule_requires_cron_when_enabled(db_session):
    """启用定时时 cron 必填。"""
    await _task(db_session)
    result = await ConfigurationTaskScheduleService.save_schedule(
        db_session,
        TASK_ID,
        TaskScheduleModel(enabled=True),
        _user(),
    )
    assert result.is_success is False
    assert "cron" in result.message


async def test_trigger_skips_when_disabled(db_session, monkeypatch):
    """未启用定时触发时直接跳过，不创建运行。"""
    await _task(db_session)
    summary = await ConfigurationTaskScheduleService.trigger_scheduled_run(db_session, TASK_ID)
    assert summary["is_success"] is False
    assert "未启用" in summary["message"]
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def test_trigger_executes_run_when_enabled(db_session, monkeypatch):
    """启用定时触发后按调度配置创建运行；后台任务落终态。"""
    await _task(db_session)
    # 先有已发布版本才能启用定时。
    await _published_version(db_session)
    await ConfigurationTaskScheduleService.save_schedule(
        db_session,
        TASK_ID,
        TaskScheduleModel(enabled=True, cron="0 9 * * *"),
        _user(),
    )

    # 拦截 Agent 下发，直接返回成功响应。
    import asyncio

    import modules.configuration_task.service.task_run_service as run_module

    class _FakeResponse:
        status_code = 200
        message = "操作成功"
        response = {"success": True, "status": "success", "result": {"steps": []}, "message": "操作成功"}

    async def fake_send(agent_code, message, **kwargs):
        return _FakeResponse()

    monkeypatch.setattr(run_module, "send_message_cross_process", fake_send)
    summary = await ConfigurationTaskScheduleService.trigger_scheduled_run(db_session, TASK_ID)
    assert summary["is_success"] is True
    assert summary["taskRunId"]
    await asyncio.sleep(0)
    pending = asyncio.all_tasks() - {asyncio.current_task()}
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    assert run_row.trigger_type == "scheduled"
    assert run_row.status == "SUCCESS"
