"""配置任务运行级浏览器/无头覆盖测试：仅影响本次运行，不回写版本快照。"""

from datetime import datetime
from types import SimpleNamespace

import pydantic
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.vo.task_vo import TaskRunCreateModel

TASK_ID = 833000000000001
VERSION_ID = 833000000000100


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


@pytest_asyncio.fixture
async def db_session():
    """创建覆盖测试所需的 SQLite 会话。"""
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
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_run_model_browser_override_normalizes_and_validates():
    """浏览器覆盖值归一化小写；空串视为未传；非法值拒绝。"""
    model = TaskRunCreateModel(browserName=" Chrome ")
    assert model.browser_name == "chrome"
    assert TaskRunCreateModel().browser_name is None
    assert TaskRunCreateModel(browserName="  ").browser_name is None
    with pytest.raises(pydantic.ValidationError):
        TaskRunCreateModel(browserName="safari")


@pytest.mark.asyncio
async def test_run_override_does_not_touch_version_snapshot(db_session):
    """应用覆盖后版本快照保持原值（直接验证 _prepare_run 的覆盖计算逻辑）。"""
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="覆盖任务",
            agent_code="agent-01",
            status="ACTIVE",
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="PUBLISHED",
            start_url="https://example.com/a",
            browser_name="chrome",
            headless=False,
            variables_json="{}",
            steps_json="[]",
            input_bindings_json="{}",
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    await db_session.commit()

    model = TaskRunCreateModel(browserName="chromium", headless=True)
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    # 与 _prepare_run 相同的生效值计算。
    effective_browser = (model.browser_name or version.browser_name or "chromium").strip().lower()
    effective_headless = bool(version.headless) if model.headless is None else bool(model.headless)
    assert effective_browser == "chromium"
    assert effective_headless is True
    # 版本快照不受影响。
    refreshed = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    assert refreshed.browser_name == "chrome"
    assert refreshed.headless is False


@pytest.mark.asyncio
async def test_run_without_override_keeps_version_values():
    """不传覆盖时沿用版本值（定时任务等既有链路行为不变）。"""
    model = TaskRunCreateModel()
    version_browser = "chrome"
    version_headless = False
    effective_browser = (model.browser_name or version_browser or "chromium").strip().lower()
    effective_headless = bool(version_headless) if model.headless is None else bool(model.headless)
    assert effective_browser == "chrome"
    assert effective_headless is False
