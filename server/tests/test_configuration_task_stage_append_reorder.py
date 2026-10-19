"""配置任务录制追加为阶段与阶段排序测试。"""

import json
from datetime import datetime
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
    RecordingAppendStageModel,
    StageReorderModel,
)
from modules.configuration_task.service.task_schedule_service import (
    ConfigurationTaskTemplateService,
)

TASK_ID = 831000000000001
VERSION_ID = 831000000000100
REC_A = 201
REC_B = 202


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


def _recording_detail(recording_id: int, actions: list[str]) -> WebRecordingDetailModel:
    """构造录制详情替身：按动作类型生成步骤列表。"""
    steps = [
        WebStepModel(stepIndex=index + 1, stepName=f"{action}-{index}", actionType=action)
        for index, action in enumerate(actions)
    ]
    return WebRecordingDetailModel(
        recordingId=recording_id,
        sessionName=f"录制-{recording_id}",
        startUrl="https://example.com/a",
        browserName="chromium",
        headless=False,
        status=3,
        steps=steps,
    )


@pytest_asyncio.fixture
async def db_session():
    """创建追加阶段测试所需的 SQLite 会话。"""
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


async def _seed_draft_version(db_session, steps: list[dict], stage_rows: list[dict] | None = None):
    """写入测试任务与草稿版本，可选预置阶段。"""
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="追加阶段任务",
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
    for order, stage in enumerate(stage_rows or [], start=1):
        db_session.add(
            ConfigurationTaskStage(
                version_id=VERSION_ID,
                stage_key=stage["stage_key"],
                stage_name=stage.get("stage_name") or stage["stage_key"],
                mode=stage.get("mode") or "READ",
                stage_order=order,
                step_range_json=json.dumps(stage["indexes"]),
                step_ids_json=json.dumps(stage["step_ids"]),
                evidence_policy_json=json.dumps(
                    {"mode": "NONE", "requiredTypes": [], "requiredEvidenceKeys": [],
                     "completenessPolicy": "WARN", "retentionDays": 90, "maskProfileId": ""}
                ),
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
async def test_append_recording_stage_appends_steps_and_stage(db_session):
    """追加应把录制步骤拼到版本末尾并生成最后顺序的新阶段。"""
    existing_steps = [
        {"stepId": "step-login-1", "actionType": "goto", "stepName": "s1", "stepIndex": 1},
        {"stepId": "step-login-2", "actionType": "click", "stepName": "s2", "stepIndex": 2},
    ]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [{"stage_key": "login", "indexes": [0, 1], "step_ids": ["step-login-1", "step-login-2"]}],
    )
    detail = _recording_detail(REC_A, ["fill", "click"])

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=detail,
    ):
        model = RecordingAppendStageModel(
            recordingId=str(REC_A),
            stageKey="config",
            stageName="配置",
            mode="WRITE",
            markVariables={"0": "store.id"},
        )
        result = await ConfigurationTaskTemplateService.append_recording_stage(
            db_session, str(VERSION_ID), model, _user()
        )

    assert result.is_success, result.message
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    steps = json.loads(version.steps_json)
    # 原步骤保留，新增 2 步在末尾；fill 值被段内标记替换为占位符。
    assert len(steps) == 4
    assert steps[0]["stepId"] == "step-login-1"
    assert steps[2]["params"]["value"] == "${store.id}"
    assert steps[2]["stepId"]

    rows = await _list_stages(db_session)
    assert [row.stage_key for row in rows] == ["login", "config"]
    assert [row.stage_order for row in rows] == [1, 2]
    assert [row.mode for row in rows] == ["READ", "WRITE"]
    assert json.loads(rows[1].step_ids_json) == [steps[2]["stepId"], steps[3]["stepId"]]
    assert json.loads(rows[1].step_range_json) == [2, 3]
    # 原阶段步骤引用不受追加影响。
    assert json.loads(rows[0].step_ids_json) == ["step-login-1", "step-login-2"]


@pytest.mark.asyncio
async def test_append_recording_stage_rejects_duplicate_key_and_published(db_session):
    """阶段标识重复或版本非草稿时应失败且不落库。"""
    existing_steps = [{"stepId": "step-a", "actionType": "goto", "stepName": "s1", "stepIndex": 1}]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [{"stage_key": "login", "indexes": [0], "step_ids": ["step-a"]}],
    )
    detail = _recording_detail(REC_A, ["click"])

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=detail,
    ):
        model = RecordingAppendStageModel(recordingId=str(REC_A), stageKey="login")
        result = await ConfigurationTaskTemplateService.append_recording_stage(
            db_session, str(VERSION_ID), model, _user()
        )
    assert not result.is_success
    assert "阶段标识重复" in result.message
    assert len(await _list_stages(db_session)) == 1

    # 版本改为 PUBLISHED 后再追加应被拒绝。
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    version.status = "PUBLISHED"
    await db_session.commit()
    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=detail,
    ):
        model = RecordingAppendStageModel(recordingId=str(REC_A), stageKey="config")
        result = await ConfigurationTaskTemplateService.append_recording_stage(
            db_session, str(VERSION_ID), model, _user()
        )
    assert not result.is_success
    assert "不允许追加" in result.message
    # 失败路径不能改动步骤。
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    assert len(json.loads(version.steps_json)) == 1


@pytest.mark.asyncio
async def test_append_recording_stage_fails_when_recording_missing(db_session):
    """录制不存在时整体失败，版本步骤与阶段保持不变。"""
    existing_steps = [{"stepId": "step-a", "actionType": "goto", "stepName": "s1", "stepIndex": 1}]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [{"stage_key": "login", "indexes": [0], "step_ids": ["step-a"]}],
    )
    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=None,
    ):
        model = RecordingAppendStageModel(recordingId=str(REC_A), stageKey="config")
        result = await ConfigurationTaskTemplateService.append_recording_stage(
            db_session, str(VERSION_ID), model, _user()
        )
    assert not result.is_success
    assert "录制会话不存在" in result.message
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    assert len(json.loads(version.steps_json)) == 1
    assert len(await _list_stages(db_session)) == 1


@pytest.mark.asyncio
async def test_reorder_version_stages_updates_order_only(db_session):
    """重排只改变 stage_order，各阶段步骤引用与模式原样保留。"""
    existing_steps = [
        {"stepId": "step-a", "actionType": "goto", "stepName": "s1", "stepIndex": 1},
        {"stepId": "step-b", "actionType": "click", "stepName": "s2", "stepIndex": 2},
        {"stepId": "step-c", "actionType": "fill", "stepName": "s3", "stepIndex": 3},
    ]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [
            {"stage_key": "first", "indexes": [0], "step_ids": ["step-a"], "mode": "READ"},
            {"stage_key": "second", "indexes": [1, 2], "step_ids": ["step-b", "step-c"], "mode": "WRITE"},
        ],
    )
    model = StageReorderModel(stageKeys=["second", "first"])
    result = await ConfigurationTaskTemplateService.reorder_version_stages(
        db_session, str(VERSION_ID), model.stage_keys, _user()
    )

    assert result.is_success, result.message
    rows = await _list_stages(db_session)
    assert [(row.stage_key, row.stage_order, row.mode) for row in rows] == [
        ("second", 1, "WRITE"),
        ("first", 2, "READ"),
    ]
    assert json.loads(rows[0].step_ids_json) == ["step-b", "step-c"]
    assert json.loads(rows[1].step_ids_json) == ["step-a"]


@pytest.mark.asyncio
async def test_reorder_version_stages_rejects_incomplete_keys(db_session):
    """key 列表与现有阶段不一致时应失败。"""
    existing_steps = [
        {"stepId": "step-a", "actionType": "goto", "stepName": "s1", "stepIndex": 1},
        {"stepId": "step-b", "actionType": "click", "stepName": "s2", "stepIndex": 2},
    ]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [
            {"stage_key": "first", "indexes": [0], "step_ids": ["step-a"]},
            {"stage_key": "second", "indexes": [1], "step_ids": ["step-b"]},
        ],
    )
    model = StageReorderModel(stageKeys=["first"])
    result = await ConfigurationTaskTemplateService.reorder_version_stages(
        db_session, str(VERSION_ID), model.stage_keys, _user()
    )
    assert not result.is_success
    rows = await _list_stages(db_session)
    assert [row.stage_order for row in rows] == [1, 2]


@pytest.mark.asyncio
async def test_append_recording_stage_regen_colliding_step_id(db_session):
    """追加录制步骤的 stepId 与版本已有步骤撞号时应自动重新生成，阶段引用完整。

    回归背景：录制重建步骤自带 stepId（录制事件序号，跨录制易撞号，如多段录制
    都有"窗口最大化"），旧实现 ensure_step_ids 孤立调用不查已有步骤，撞号步骤
    被排除在新阶段之外且版本内出现同 ID 步骤，后续勾选联动放大、保存报
    "步骤索引被多个阶段重复覆盖"。
    """
    # 版本已有步骤里有一个 stepId='901' 的历史步骤（上一段录制带入）。
    existing_steps = [
        {"stepId": "901", "actionType": "maximize", "stepName": "窗口最大化-旧", "stepIndex": 1},
        {"stepId": "step-a", "actionType": "goto", "stepName": "s2", "stepIndex": 2},
    ]
    await _seed_draft_version(
        db_session,
        existing_steps,
        [{"stage_key": "login", "indexes": [0, 1], "step_ids": ["901", "step-a"]}],
    )
    # 新录制重建步骤同样带 stepId='901'（撞号），再带一个正常步骤。
    detail = _recording_detail(REC_A, ["maximize", "click"])

    with patch(
        "modules.configuration_task.service.task_schedule_service.WebCaseService.recording_detail_services",
        return_value=detail,
    ):
        model = RecordingAppendStageModel(recordingId=str(REC_A), stageKey="config")
        result = await ConfigurationTaskTemplateService.append_recording_stage(
            db_session, str(VERSION_ID), model, _user()
        )

    assert result.is_success, result.message
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    steps = json.loads(version.steps_json)
    assert len(steps) == 4
    # 撞号的新步骤被重新生成 ID，不再与旧步骤同 ID；已有步骤 ID 不变。
    step_ids = [step["stepId"] for step in steps]
    assert step_ids[0] == "901" and step_ids[1] == "step-a"
    assert len(set(step_ids)) == 4, f"版本内 stepId 应全部唯一: {step_ids}"

    rows = await _list_stages(db_session)
    config_stage = next(row for row in rows if row.stage_key == "config")
    config_ids = json.loads(config_stage.step_ids_json)
    # 新阶段必须完整包含两个新步骤（撞号的那个也要在内）。
    assert config_ids == [steps[2]["stepId"], steps[3]["stepId"]]
    assert "901" not in config_ids or steps[2]["stepId"] == "901"
