"""版本步骤覆盖保存后阶段幽灵引用清理测试（update_version 步骤覆盖 → prune）。"""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.entity.do.stage_artifact_do import ConfigurationTaskStage
from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.vo.task_vo import TaskVersionUpdateModel
from modules.configuration_task.service.task_service import ConfigurationTaskService

TASK_ID = 832000000000001
VERSION_ID = 832000000000100


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


def _policy_json() -> str:
    """构造合法证据策略 JSON。"""
    return json.dumps(
        {
            "mode": "NONE",
            "required_types": [],
            "required_evidence_keys": [],
            "completeness_policy": "WARN",
            "retention_days": 90,
            "mask_profile_id": "",
        }
    )


@pytest_asyncio.fixture
async def db_session():
    """创建幽灵引用清理测试所需的 SQLite 会话。"""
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
                    ConfigurationTaskStage.__table__,
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _seed_version_with_stage(db_session, steps: list[dict], stage_ids: list[str], stage_indexes: list[int]):
    """写入草稿版本和一个引用给定步骤的阶段。"""
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="幽灵引用清理任务",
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
            status="DRAFT",
            start_url="https://example.com/a",
            browser_name="chromium",
            headless=False,
            variables_json="{}",
            steps_json=json.dumps(steps, ensure_ascii=False),
            input_bindings_json="{}",
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    db_session.add(
        ConfigurationTaskStage(
            version_id=VERSION_ID,
            stage_key="ware_info",
            stage_name="商品检查",
            mode="READ",
            stage_order=1,
            step_range_json=json.dumps(stage_indexes),
            step_ids_json=json.dumps(stage_ids),
            evidence_policy_json=_policy_json(),
            create_time=datetime.now(),
        )
    )
    await db_session.commit()


async def _list_stages(db_session) -> list[ConfigurationTaskStage]:
    """按顺序读取版本阶段。"""
    rows = (
        (
            await db_session.execute(
                select(ConfigurationTaskStage).where(ConfigurationTaskStage.version_id == VERSION_ID)
            )
        )
        .scalars()
        .all()
    )
    return sorted(rows, key=lambda row: row.stage_order)


@pytest.mark.asyncio
async def test_update_version_steps_prunes_ghost_stage_refs(db_session):
    """编辑器旧快照保存删掉阶段引用的步骤后，幽灵 stepId 应被清理且保留有效引用。"""
    steps = [
        {"stepId": f"step-{i}", "actionType": "click", "stepName": f"s{i}", "stepIndex": i + 1}
        for i in range(6)
    ]
    # 阶段引用 step-2..step-5；随后保存的快照只保留前 3 步（模拟旧快照覆盖追加内容）。
    await _seed_version_with_stage(
        db_session,
        steps,
        stage_ids=["step-2", "step-3", "step-4", "step-5"],
        stage_indexes=[1, 2, 3, 4],
    )
    old_snapshot = steps[:3]

    result = await ConfigurationTaskService.update_version(
        db_session,
        VERSION_ID,
        TaskVersionUpdateModel(steps=old_snapshot),
        _user(),
    )
    assert result.is_success, result.message

    stages = await _list_stages(db_session)
    assert len(stages) == 1
    saved_ids = json.loads(stages[0].step_ids_json)
    saved_indexes = json.loads(stages[0].step_range_json)
    # 快照只保留前 3 步（step-0/1/2）：阶段引用的 step-3/4/5 已不存在被剔除，
    # step-2 引用保留且索引更新为在新快照中的位置 2。
    assert saved_ids == ["step-2"]
    assert saved_indexes == [2]


@pytest.mark.asyncio
async def test_update_version_steps_drops_stage_without_valid_refs(db_session):
    """阶段引用的所有步骤都被删除时，整个阶段随之移除。"""
    steps = [
        {"stepId": f"step-{i}", "actionType": "click", "stepName": f"s{i}", "stepIndex": i + 1}
        for i in range(4)
    ]
    await _seed_version_with_stage(
        db_session,
        steps,
        stage_ids=["step-3", "step-4"],
        stage_indexes=[2, 3],
    )
    # 保存只保留前 2 步，阶段引用的步骤全部消失。
    result = await ConfigurationTaskService.update_version(
        db_session,
        VERSION_ID,
        TaskVersionUpdateModel(steps=steps[:2]),
        _user(),
    )
    assert result.is_success, result.message
    stages = await _list_stages(db_session)
    assert stages == []


@pytest.mark.asyncio
async def test_update_version_without_steps_keeps_stages(db_session):
    """不涉及步骤的保存（如改浏览器类型）不触发阶段清理。"""
    steps = [
        {"stepId": f"step-{i}", "actionType": "click", "stepName": f"s{i}", "stepIndex": i + 1}
        for i in range(3)
    ]
    await _seed_version_with_stage(
        db_session,
        steps,
        stage_ids=["step-1", "step-2"],
        stage_indexes=[0, 1],
    )
    result = await ConfigurationTaskService.update_version(
        db_session,
        VERSION_ID,
        TaskVersionUpdateModel(browserName="firefox"),
        _user(),
    )
    assert result.is_success, result.message
    stages = await _list_stages(db_session)
    assert len(stages) == 1
    assert json.loads(stages[0].step_ids_json) == ["step-1", "step-2"]
