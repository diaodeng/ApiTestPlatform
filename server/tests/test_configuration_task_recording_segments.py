"""配置任务分段录制转模板测试：多段拼接步骤并按段边界自动生成阶段。"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from module_hrm.entity.vo.web_case_vo import WebRecordingDetailModel, WebStepModel
from modules.configuration_task.entity.do.stage_artifact_do import ConfigurationTaskStage
from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.vo.task_vo import (
    RecordingToTemplateModel,
)
from modules.configuration_task.service.task_schedule_service import (
    ConfigurationTaskTemplateService,
)

TASK_ID = 830000000000001
REC_A = 101
REC_B = 102


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


def _recording_detail(recording_id: int, actions: list[str], start_url: str) -> WebRecordingDetailModel:
    """构造录制详情替身：按动作类型生成步骤列表。"""
    steps = [
        WebStepModel(stepIndex=index + 1, stepName=f"{action}-{index}", actionType=action)
        for index, action in enumerate(actions)
    ]
    return WebRecordingDetailModel(
        recordingId=recording_id,
        sessionName=f"录制-{recording_id}",
        startUrl=start_url,
        browserName="chromium",
        headless=False,
        status=3,
        steps=steps,
    )


@pytest_asyncio.fixture
async def db_session():
    """创建分段转换测试所需的 SQLite 会话。"""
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


async def _seed_task(db_session):
    """写入测试任务。"""
    from datetime import datetime

    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="分段转换任务",
            agent_code="agent-01",
            status="ACTIVE",
            create_time=datetime.now(),
            update_time=datetime.now(),
        )
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_segmented_conversion_merges_steps_and_creates_stages(db_session):
    """两段录制应拼接为一个版本草稿，并按段边界生成两个阶段。"""
    await _seed_task(db_session)
    detail_a = _recording_detail(REC_A, ["goto", "click"], "https://example.com/a")
    detail_b = _recording_detail(REC_B, ["fill", "click", "click"], "https://example.com/a")

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        side_effect=[detail_a, detail_b],
    ):
        model = RecordingToTemplateModel(
            taskId=str(TASK_ID),
            recordings=[
                {"recordingId": str(REC_A), "stageKey": "login", "stageName": "登录", "mode": "READ"},
                {
                    "recordingId": str(REC_B),
                    "stageKey": "config",
                    "stageName": "配置",
                    "mode": "WRITE",
                    "markVariables": {"0": "store.id"},
                },
            ],
        )
        result = await ConfigurationTaskTemplateService.convert_recording_to_version(
            db_session, model, _user()
        )

    assert result.is_success, result.message
    version = result.result
    assert version.version_no == 1
    # 5 个步骤按段顺序拼接，fill 步骤 value 已被段内标记替换为变量占位符。
    assert len(version.steps) == 5
    fill_step = version.steps[2]
    assert fill_step["actionType"] == "fill"
    assert fill_step["params"]["value"] == "${store.id}"
    assert fill_step["stepId"]

    version_id = int(version.version_id)
    rows = (
        (
            await db_session.execute(
                select(ConfigurationTaskStage).where(ConfigurationTaskStage.version_id == version_id)
            )
        )
        .scalars()
        .all()
    )
    rows.sort(key=lambda row: row.stage_order)
    assert [row.stage_key for row in rows] == ["login", "config"]
    assert [row.mode for row in rows] == ["READ", "WRITE"]
    assert [len(row.step_ids_json) for row in rows]  # 两段都有步骤 ID 快照
    import json

    ids_first = json.loads(rows[0].step_ids_json)
    ids_second = json.loads(rows[1].step_ids_json)
    assert len(ids_first) == 2
    assert len(ids_second) == 3
    # 阶段步骤 ID 与版本步骤 stepId 一一对应且不重叠。
    all_step_ids = {step["stepId"] for step in version.steps}
    assert set(ids_first) | set(ids_second) == all_step_ids


@pytest.mark.asyncio
async def test_segmented_conversion_fails_without_half_version_when_segment_missing(db_session):
    """任一段录制不存在时整体失败，不产生版本草稿。"""
    await _seed_task(db_session)
    detail_a = _recording_detail(REC_A, ["goto"], "https://example.com/a")

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        side_effect=[detail_a, None],
    ):
        model = RecordingToTemplateModel(
            taskId=str(TASK_ID),
            recordings=[
                {"recordingId": str(REC_A), "stageKey": "login"},
                {"recordingId": str(REC_B), "stageKey": "config"},
            ],
        )
        result = await ConfigurationTaskTemplateService.convert_recording_to_version(
            db_session, model, _user()
        )

    assert not result.is_success
    assert "录制会话不存在" in result.message
    versions = (await db_session.execute(select(ConfigurationTaskVersion))).scalars().all()
    assert versions == []


@pytest.mark.asyncio
async def test_segmented_conversion_rejects_duplicate_stage_keys(db_session):
    """阶段标识重复时应失败且不产生版本草稿。"""
    await _seed_task(db_session)
    detail_a = _recording_detail(REC_A, ["goto"], "https://example.com/a")
    detail_b = _recording_detail(REC_B, ["click"], "https://example.com/a")

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        side_effect=[detail_a, detail_b],
    ):
        model = RecordingToTemplateModel(
            taskId=str(TASK_ID),
            recordings=[
                {"recordingId": str(REC_A), "stageKey": "same"},
                {"recordingId": str(REC_B), "stageKey": "same"},
            ],
        )
        result = await ConfigurationTaskTemplateService.convert_recording_to_version(
            db_session, model, _user()
        )

    assert not result.is_success
    versions = (await db_session.execute(select(ConfigurationTaskVersion))).scalars().all()
    assert versions == []


@pytest.mark.asyncio
async def test_single_segment_form_still_works(db_session):
    """单段形态（recording_id）保持兼容，不自动生成阶段。"""
    await _seed_task(db_session)
    detail = _recording_detail(REC_A, ["goto", "click"], "https://example.com/a")

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=detail,
    ):
        model = RecordingToTemplateModel(taskId=str(TASK_ID), recordingId=str(REC_A))
        result = await ConfigurationTaskTemplateService.convert_recording_to_version(
            db_session, model, _user()
        )

    assert result.is_success, result.message
    stages = (await db_session.execute(select(ConfigurationTaskStage))).scalars().all()
    assert stages == []
