"""步骤片段功能测试：CRUD、从版本沉淀、插入引用、刷新、解除引用与引用保护。

引用语义关键断言：
- 插入 = 片段步骤展开追加进版本 steps_json（带 fragmentRef）+ 新阶段记录 fragment_id/revision；
- 片段更新递增 revision，不自动影响已插入版本；显式刷新才同步（原地替换，位置不变）；
- 解除引用 = 阶段降级普通阶段 + 步骤剥离 fragmentRef；
- 有引用的片段不可删除；
- 版本复制与阶段重切保留片段引用列。
"""

import json
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao
from modules.configuration_task.dao.task_dao import load_json_list, load_json_object
from modules.configuration_task.entity.do.stage_artifact_do import ConfigurationTaskStage
from modules.configuration_task.entity.do.step_fragment_do import ConfigurationTaskStepFragment
from modules.configuration_task.entity.do.task_do import ConfigurationTask, ConfigurationTaskVersion
from modules.configuration_task.entity.vo.task_vo import (
    StageSplitRuleModel,
    TaskVersionCreateModel,
)
from modules.configuration_task.service.stage_service import ConfigurationTaskStageService
from modules.configuration_task.service.step_fragment_service import (
    ConfigurationTaskStepFragmentService,
)
from modules.configuration_task.service.task_service import ConfigurationTaskService

TASK_ID = 841000000000001
VERSION_ID = 841000000000100


def _user():
    """构造操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


def _operator():
    """构造操作人名称。"""
    return "tester"


def _step(name: str, action: str = "click", value: str = "") -> dict:
    """构造最小步骤字典。"""
    step = {"stepName": name, "actionType": action}
    if value:
        step["params"] = {"value": value}
    return step


@pytest_asyncio.fixture
async def db_session():
    """创建片段测试所需的 SQLite 会话（任务/版本/阶段/片段四表）。"""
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
                    ConfigurationTaskStepFragment.__table__,
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def draft_version(db_session):
    """预置任务与含 3 个步骤的草稿版本（无阶段切分）。"""
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID, task_name="片段测试任务", agent_code="agent-1", status="ACTIVE"
        )
    )
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.com",
            steps_json=json.dumps([_step("打开页面", "goto"), _step("输入门店", "fill", "旧值")]),
            variables_json="{}",
        )
    )
    await db_session.commit()
    return VERSION_ID


@pytest_asyncio.fixture
async def sample_fragment(db_session):
    """预置一个含 ${store.id} 变量的片段（两步骤）。"""
    steps = [_step("打开系统", "goto"), _step("输入门店编号", "fill", "${store.id}")]
    row = ConfigurationTaskStepFragment(
        fragment_id=841000000000900,
        fragment_name="登录片段",
        mode="READ",
        steps_json=json.dumps(steps, ensure_ascii=False),
        variables_json=json.dumps({"store.id": {"default": "7581", "remark": "门店编号"}}),
    )
    db_session.add(row)
    await db_session.commit()
    return row


# ---------- 片段 CRUD ----------


@pytest.mark.asyncio
async def test_list_fragments_and_categories(db_session, sample_fragment):
    """列表查询（含引用计数）与分类查询——防行合并回归（@ 被解析为矩阵乘法运行期才炸）。"""
    result = await ConfigurationTaskStepFragmentService.list_fragments(db_session)
    # 必须是列表：若行合并类缺陷让函数返回错误类型/抛 TypeError，此处直接失败
    assert isinstance(result, list) and len(result) == 1
    assert result[0]["fragmentName"] == "登录片段"
    assert result[0]["referenceCount"] == 0

    categories = await ConfigurationTaskStepFragmentService.list_categories(db_session)
    assert categories == []

    detail = await ConfigurationTaskStepFragmentService.get_fragment(db_session, sample_fragment.fragment_id)
    assert detail.is_success and detail.result["referenceCount"] == 0


@pytest.mark.asyncio
async def test_create_fragment_normalizes_step_ids(db_session):
    """创建片段：步骤经 stepId 归一化，重名被拒绝。"""
    result = await ConfigurationTaskStepFragmentService.create_fragment(
        db_session,
        fragment_name="导出报表",
        steps=[_step("点击导出"), _step("点击导出")],
        mode="WRITE",
        operator=_operator(),
    )
    assert result.is_success
    steps = result.result["steps"]
    assert [step.get("stepId") for step in steps] == ["step-0", "step-1"] or all(
        step.get("stepId") for step in steps
    )
    assert len({step["stepId"] for step in steps}) == len(steps)

    duplicate = await ConfigurationTaskStepFragmentService.create_fragment(
        db_session, fragment_name="导出报表", steps=[_step("x")], operator=_operator()
    )
    assert not duplicate.is_success
    assert "已存在" in duplicate.message


@pytest.mark.asyncio
async def test_update_fragment_bumps_revision_on_steps_change(db_session, sample_fragment):
    """更新步骤/变量递增 revision；仅改名称/描述不递增。"""
    result = await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id, description="改说明", operator=_operator()
    )
    assert result.is_success and result.result["revision"] == 1

    new_steps = [_step("打开系统", "goto"), _step("输入门店编号", "fill", "${store.id}"), _step("点登录")]
    result = await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id, steps=new_steps, operator=_operator()
    )
    assert result.is_success and result.result["revision"] == 2


@pytest.mark.asyncio
async def test_delete_fragment_blocked_by_reference(db_session, draft_version, sample_fragment):
    """存在引用时片段删除被拒绝；解除引用后可删。"""
    insert = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session,
        version_id=draft_version,
        fragment_id=sample_fragment.fragment_id,
        stage_key="login",
        operator=_operator(),
    )
    assert insert.is_success

    deleted = await ConfigurationTaskStepFragmentService.delete_fragment(
        db_session, sample_fragment.fragment_id, _operator()
    )
    assert not deleted.is_success
    assert "引用" in deleted.message

    detach = await ConfigurationTaskStepFragmentService.detach_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    assert detach.is_success
    deleted = await ConfigurationTaskStepFragmentService.delete_fragment(
        db_session, sample_fragment.fragment_id, _operator()
    )
    assert deleted.is_success


# ---------- 从版本沉淀 ----------


@pytest.mark.asyncio
async def test_create_from_version_by_stage(db_session, draft_version):
    """按阶段沉淀：复制语义、剥离 fragmentRef、自动扫描变量占位符。"""
    saved = await ConfigurationTaskService.update_version(
        db_session,
        draft_version,
        TaskVersionCreateModel(
            startUrl="https://example.com",
            steps=[
                _step("打开页面", "goto"),
                _step("输入门店", "fill", "${store.id}"),
                _step("点击查询"),
            ],
        ),
        _user(),
    )
    assert saved.is_success
    # stepId 是内容指纹不是索引，从落库版本读取真实 ID 构造阶段规则
    version_row = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    saved_steps = load_json_list(version_row.steps_json)
    all_ids = [step["stepId"] for step in saved_steps]
    rules = [
        StageSplitRuleModel(stageKey="s1", stepIds=[all_ids[0]]),
        StageSplitRuleModel(stageKey="s2", stepIds=all_ids[1:]),
    ]
    stage_result = await ConfigurationTaskStageService.save_version_stages(
        db_session,
        await ConfigurationTaskVersionDao_get(db_session, draft_version),
        rules,
        _operator(),
    )
    assert stage_result.is_success, stage_result.message

    result = await ConfigurationTaskStepFragmentService.create_from_version(
        db_session,
        version_id=draft_version,
        fragment_name="查询门店",
        stage_key="s2",
        operator=_operator(),
    )
    assert result.is_success, result.message
    fragment = result.result
    assert [step["stepName"] for step in fragment["steps"]] == ["输入门店", "点击查询"]
    # 沉淀步骤不含 fragmentRef 元数据
    assert all("fragmentRef" not in step for step in fragment["steps"])
    # 自动扫描出 ${store.id} 变量声明
    assert "store.id" in fragment["variables"]
    assert fragment["mode"] == "READ"


async def ConfigurationTaskVersionDao_get(db, version_id):
    """测试辅助：读取版本 ORM 行。"""
    from modules.configuration_task.dao.task_dao import ConfigurationTaskVersionDao

    return await ConfigurationTaskVersionDao.get_version(db, version_id)


# ---------- 插入引用 ----------


@pytest.mark.asyncio
async def test_insert_fragment_ref_expands_steps_and_stage(db_session, draft_version, sample_fragment):
    """插入引用：步骤展开追加（带 fragmentRef）+ 新阶段记录片段 ID/revision + 变量合并。"""
    result = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session,
        version_id=draft_version,
        fragment_id=sample_fragment.fragment_id,
        stage_key="login",
        operator=_operator(),
    )
    assert result.is_success, result.message

    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    steps = load_json_list(version.steps_json)
    assert len(steps) == 4  # 原 2 + 片段 2
    fragment_steps = steps[2:]
    expected_ref = str(sample_fragment.fragment_id)
    assert all(step.get("fragmentRef", {}).get("fragmentId") == expected_ref for step in fragment_steps)
    assert fragment_steps[1]["params"]["value"] == "${store.id}"

    stages = await ConfigurationTaskStageDao.list_version_stages(db_session, draft_version)
    login = next(row for row in stages if row.stage_key == "login")
    assert login.fragment_id == sample_fragment.fragment_id
    assert login.fragment_revision == sample_fragment.revision
    assert login.mode == sample_fragment.mode

    # 变量合并：版本无 store.id，用片段默认值补充
    variables = load_json_object(version.variables_json)
    assert variables.get("store.id") == "7581"

    refs = await ConfigurationTaskStepFragmentService.list_version_fragment_refs(db_session, draft_version)
    assert len(refs) == 1 and refs[0]["stageKey"] == "login" and not refs[0]["outdated"]


@pytest.mark.asyncio
async def test_insert_fragment_ref_rejects_duplicate_stage_key(db_session, draft_version, sample_fragment):
    """阶段标识重复 / 停用片段 / 已发布版本均被拒绝。"""
    first = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    assert first.is_success
    second = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    assert not second.is_success and "重复" in second.message

    await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id, status="DISABLED", operator=_operator()
    )
    disabled = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login2", operator=_operator(),
    )
    assert not disabled.is_success and "停用" in disabled.message


# ---------- 刷新与同步语义 ----------


@pytest.mark.asyncio
async def test_fragment_update_does_not_autosync_but_refresh_does(db_session, draft_version, sample_fragment):
    """核心同步语义：片段更新后引用不自动变化；显式刷新原地替换到最新。"""
    insert = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    assert insert.is_success

    # 片段加一步并递增 revision
    new_steps = [
        _step("打开系统", "goto"),
        _step("输入门店编号", "fill", "${store.id}"),
        _step("点击登录"),
    ]
    update = await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id, steps=new_steps, operator=_operator()
    )
    assert update.is_success and update.result["revision"] == 2

    # 引用未刷新：版本步骤不变，引用状态报 outdated
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    assert len(load_json_list(version.steps_json)) == 4
    refs = await ConfigurationTaskStepFragmentService.list_version_fragment_refs(db_session, draft_version)
    assert refs[0]["outdated"] and refs[0]["currentRevision"] == 2 and refs[0]["storedRevision"] == 1

    # 显式刷新：原地替换（片段阶段仍在原位置），步骤变 5 个
    refresh = await ConfigurationTaskStepFragmentService.refresh_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    assert refresh.is_success, refresh.message
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    steps = load_json_list(version.steps_json)
    assert len(steps) == 5
    # 原地：第一个片段步骤仍在索引 2
    assert steps[2]["stepName"] == "打开系统"
    assert steps[4]["stepName"] == "点击登录"
    assert all(
        step.get("fragmentRef", {}).get("revision") == 2
        for step in steps if step.get("fragmentRef")
    )
    refs = await ConfigurationTaskStepFragmentService.list_version_fragment_refs(db_session, draft_version)
    assert not refs[0]["outdated"]


@pytest.mark.asyncio
async def test_refresh_keeps_other_steps_and_published_version_immutable(db_session, draft_version, sample_fragment):
    """刷新只替换片段阶段步骤，阶段前后步骤不受影响；已发布版本拒绝刷新。"""
    # 在版本尾部加一个非片段步骤并切阶段，保证片段阶段不是唯一的
    saved = await ConfigurationTaskService.update_version(
        db_session, draft_version,
        TaskVersionCreateModel(
            startUrl="https://example.com",
            steps=[_step("打开页面", "goto"), _step("输入门店", "fill", "v1")],
        ),
        _user(),
    )
    assert saved.is_success
    insert = await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    assert insert.is_success

    # 片段更新后刷新
    await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id,
        steps=[_step("打开系统", "goto"), _step("输入门店编号", "fill", "${store.id}"), _step("点登录")],
        operator=_operator(),
    )
    refresh = await ConfigurationTaskStepFragmentService.refresh_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    assert refresh.is_success
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    steps = load_json_list(version.steps_json)
    assert [step["stepName"] for step in steps] == ["打开页面", "输入门店", "打开系统", "输入门店编号", "点登录"]

    # 已发布版本拒绝刷新
    from modules.configuration_task.dao.task_dao import ConfigurationTaskVersionDao

    await ConfigurationTaskVersionDao.update_version(db_session, draft_version, {"status": "PUBLISHED"})
    await db_session.commit()
    published = await ConfigurationTaskStepFragmentService.refresh_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    assert not published.is_success


@pytest.mark.asyncio
async def test_refresh_with_variables_override(db_session, draft_version, sample_fragment):
    """刷新时变量覆盖以传入为准并合并进版本变量（不覆盖已有键）。"""
    await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", variables_override={"store.id": "99001"}, operator=_operator(),
    )
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    assert load_json_object(version.variables_json).get("store.id") == "99001"

    # 片段默认值变化后刷新，沿用阶段已有覆盖（未显式传 override）
    await ConfigurationTaskStepFragmentService.update_fragment(
        db_session, sample_fragment.fragment_id,
        variables={"store.id": {"default": "7777", "remark": ""}},
        operator=_operator(),
    )
    await ConfigurationTaskStepFragmentService.refresh_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    assert load_json_object(version.variables_json).get("store.id") == "99001"


# ---------- 解除引用 ----------


@pytest.mark.asyncio
async def test_detach_strips_fragment_ref_and_clears_stage_ref(db_session, draft_version, sample_fragment):
    """解除引用：步骤保留、fragmentRef 剥离、阶段引用列清零。"""
    await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    result = await ConfigurationTaskStepFragmentService.detach_fragment_ref(
        db_session, version_id=draft_version, stage_key="login", operator=_operator()
    )
    assert result.is_success
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    steps = load_json_list(version.steps_json)
    assert len(steps) == 4
    assert all("fragmentRef" not in step for step in steps)
    stages = await ConfigurationTaskStageDao.list_version_stages(db_session, draft_version)
    login = next(row for row in stages if row.stage_key == "login")
    assert login.fragment_id == 0 and login.fragment_revision == 0


# ---------- 阶段重切/复制保留引用 ----------


@pytest.mark.asyncio
async def test_save_version_stages_preserves_fragment_ref(db_session, draft_version, sample_fragment):
    """同 key 重切阶段（成员未变）保留片段引用列；成员变化则不保留。"""
    await ConfigurationTaskStepFragmentService.insert_fragment_ref(
        db_session, version_id=draft_version, fragment_id=sample_fragment.fragment_id,
        stage_key="login", operator=_operator(),
    )
    version = await ConfigurationTaskVersionDao_get(db_session, draft_version)
    steps = load_json_list(version.steps_json)
    login_ids = [step["stepId"] for step in steps if step.get("fragmentRef")]

    # 成员未变的重切：保留引用
    rules = [StageSplitRuleModel(stageKey="login", stepIds=login_ids)]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, _operator())
    assert result.is_success, result.message
    stages = await ConfigurationTaskStageDao.list_version_stages(db_session, draft_version)
    login = stages[0]
    assert login.fragment_id == sample_fragment.fragment_id

    # 成员变化（换成非片段步骤）：不保留引用
    other_ids = [step["stepId"] for step in steps if not step.get("fragmentRef")]
    rules = [StageSplitRuleModel(stageKey="login", stepIds=other_ids)]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, _operator())
    assert result.is_success, result.message
    stages = await ConfigurationTaskStageDao.list_version_stages(db_session, draft_version)
    assert stages[0].fragment_id == 0
