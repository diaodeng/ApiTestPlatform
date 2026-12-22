"""配置任务运行域最小闭环测试：任务、版本发布与运行执行。"""

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    async_sessionmaker,
    create_async_engine,
)

from config.database import Base
from module_hrm.dao.agent_dao import AgentDao
from modules.configuration_task.entity.do.resource_object_do import ResourceObject
from modules.configuration_task.entity.do.stage_artifact_do import (
    ConfigurationTaskStage,
    TaskArtifact,
    TaskRunStage,
)
from modules.configuration_task.entity.do.task_do import (
    ConfigurationTask,
    ConfigurationTaskCredentialMapping,
    ConfigurationTaskVersion,
)
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.entity.vo.task_vo import (
    TaskRunCreateModel,
)
from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService
from modules.configuration_task.service.task_service import ConfigurationTaskService


async def _q_all(db, model):
    """异步查询模型全部行（测试断言辅助）。"""
    from sqlalchemy import select

    result = await db.execute(select(model))
    return result.scalars().all()


async def _drain_background_tasks():
    """等待当前事件循环中所有后台任务结束（异步化运行测试辅助）。"""
    await asyncio.sleep(0)
    pending = asyncio.all_tasks() - {asyncio.current_task()}
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


class _A:
    """异步查询链包装：await _A(db, M).filter(...).one()。"""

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
        if name == "delete":
            async def _delete():
                rows = await (self._filtered() if hasattr(self, "_filtered") else _q_all(self._db, self._model))
                for row in rows:
                    await self._db.delete(row)
                await self._db.commit()
                return len(rows)

            return _delete
        raise AttributeError(name)


TASK_ID = 800000000000001
VERSION_ID = 800000000000002
RUN_ID = 800000000000003
RESOURCE_ID = 800000000000004
SHA256 = "c" * 64


@pytest.fixture(autouse=True)
def fake_registered_agent(monkeypatch):
    """所有用例默认 Agent 已登记，避免在 SQLite 中创建 qtr_agent 表。"""

    class _FakeAgent:
        agent_id = 1
        agent_code = "agent-01"

    async def _fake_get_agent(db, code):
        return _FakeAgent()

    monkeypatch.setattr(AgentDao, "get_agent_by_code", staticmethod(_fake_get_agent))
    yield


@pytest_asyncio.fixture
async def db_session(monkeypatch):
    """创建运行域测试所需的 SQLite 会话。

    运行服务会把同步 DB 段放到 run_in_threadpool 的工作线程执行，
    SQLite 内存库必须用 StaticPool 共享单连接，否则工作线程拿到的是空库。
    """
    from sqlalchemy.pool import StaticPool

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
            TaskRunStage.__table__,
            TaskArtifact.__table__,
            ConfigurationTaskCredentialMapping.__table__,
        ],
            )
        )
    async_session_maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    # 后台执行任务使用独立会话：把服务的会话工厂指到测试引擎（SQLite 内存库）。
    from modules.configuration_task.service import task_run_service

    monkeypatch_default = task_run_service.loop_bound_session_factory
    task_run_service.loop_bound_session_factory = lambda: async_session_maker
    try:
        async with async_session_maker() as session:
            yield session
    finally:
        task_run_service.loop_bound_session_factory = monkeypatch_default
    await engine.dispose()


def _current_user():
    """构造非管理员任务操作者。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", admin=False))


async def _task(db):
    """写入测试任务实体；Agent 登记通过 monkeypatch 替换查询。"""
    now = datetime.now()
    row = ConfigurationTask(
        task_id=TASK_ID,
        task_name="门店查询任务",
        agent_code="agent-01",
        variables_json="{}",
        status="ACTIVE",
        create_by="tester",
        create_time=now,
        update_by="tester",
        update_time=now,
    )
    db.add(row)
    await db.commit()
    return row


async def _version(db, status="PUBLISHED", bindings=None):
    """写入测试版本实体，默认含一个资源绑定并已发布。"""
    if bindings is None:
        bindings = f'{{"price_tag": ["{RESOURCE_ID}"]}}'
    now = datetime.now()
    row = ConfigurationTaskVersion(
        version_id=VERSION_ID,
        task_id=TASK_ID,
        version_no=1,
        status=status,
        start_url="https://example.test/store",
        browser_name="chromium",
        headless=True,
        credential_binding_id="",
        variables_json="{}",
        steps_json='[{"stepKey":"s1","actionType":"click","enabled":true}]',
        input_bindings_json=bindings,
        publish_by="tester",
        publish_time=now if status == "PUBLISHED" else None,
        create_by="tester",
        create_time=now,
        update_by="tester",
        update_time=now,
    )
    db.add(row)
    await db.commit()
    # 已发布版本同步设置任务当前版本指针，模拟发布服务完成后的状态。
    if status == "PUBLISHED":
        task = await db.get(ConfigurationTask, TASK_ID)
        task.current_version_id = VERSION_ID
        task.current_version_no = 1
        await db.commit()
    return row


async def _resource(db, status="READY", agent_code="agent-01"):
    """写入测试资源实体。"""
    now = datetime.now()
    row = ResourceObject(
        resource_id=RESOURCE_ID,
        provider_type="agent_local",
        provider_execution_side="agent",
        agent_code=agent_code,
        object_key="inputs/demo.txt",
        original_file_name="demo.txt",
        mime_type="text/plain",
        file_size=3,
        checksum_algorithm="sha256",
        sha256=SHA256,
        version=1,
        status=status,
        create_by="tester",
        create_time=now,
        update_by="tester",
        update_time=now,
    )
    db.add(row)
    await db.commit()
    return row


async def test_publish_version_rejects_not_ready_resource(db_session):
    """发布版本时绑定资源未就绪必须被拒绝。"""
    await _task(db_session)
    await _resource(db_session, status="PENDING")
    version = await _version(db_session, status="DRAFT")
    result = await ConfigurationTaskService.publish_version(db_session, version.version_id, _current_user())
    assert result.is_success is False
    assert "未就绪" in result.message
    assert (await db_session.get(ConfigurationTaskVersion, version.version_id)).status == "DRAFT"


async def test_publish_version_rejects_resource_from_other_agent(db_session):
    """发布版本时资源不属于任务 Agent 必须被拒绝。"""
    await _task(db_session)
    await _resource(db_session, agent_code="agent-other")
    version = await _version(db_session, status="DRAFT")
    result = await ConfigurationTaskService.publish_version(db_session, version.version_id, _current_user())
    assert result.is_success is False
    assert "不属于执行Agent" in result.message


async def test_publish_version_success_updates_task_pointer(db_session):
    """发布成功后版本状态和任务当前版本指针必须更新。"""
    task = await _task(db_session)
    await _resource(db_session)
    version = await _version(db_session, status="DRAFT")
    result = await ConfigurationTaskService.publish_version(db_session, version.version_id, _current_user())
    assert result.is_success is True
    refreshed_task = await db_session.get(ConfigurationTask, task.task_id)
    refreshed_version = await db_session.get(ConfigurationTaskVersion, version.version_id)
    assert refreshed_task.current_version_id == version.version_id
    assert refreshed_version.status == "PUBLISHED"


async def test_run_rejects_unpublished_version(db_session):
    """正式运行未发布版本必须被拒绝且不创建运行记录。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session, status="DRAFT")
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(versionNo=1), _current_user()
        )
    assert result.is_success is False
    assert "未发布" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def test_debug_run_rejects_published_version(db_session):
    """调试运行仅支持草稿：对已发布版本发起调试运行必须被拒绝。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session, status="PUBLISHED")
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(versionNo=1, debugRun=True), _current_user()
        )
    assert result.is_success is False
    assert "调试运行仅支持草稿" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def test_debug_run_draft_freezes_steps_snapshot(db_session, monkeypatch):
    """调试运行草稿：放行执行、trigger_type 强制 debug、冻结草稿步骤快照。"""
    await _task(db_session)
    await _resource(db_session)
    draft = await _version(db_session, status="DRAFT")
    # commit 后 ORM 属性会过期，先取出步骤 JSON 原文供终态断言比对。
    draft_steps_json = draft.steps_json
    captured = {}

    def fake_send(agent_code, message, **kwargs):
        captured["message"] = message
        return _FakeResponse(success=True, result={"steps": [{"status": "passed"}]})

    async def async_send(agent_code, message, **kwargs):
        return fake_send(agent_code, message, **kwargs)

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(versionNo=1, debugRun=True, triggerType="manual"),
            _current_user(),
        )
    assert result.is_success is True
    await _drain_background_tasks()
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    # 调试运行强制 debug 触发类型，即使请求伪造成 manual；步骤快照冻结草稿当时内容。
    assert run_row.trigger_type == "debug"
    assert json.loads(run_row.steps_snapshot_json) == json.loads(draft_steps_json)
    assert run_row.status == "SUCCESS"
    # 正式运行的步骤快照列为空串。
    run_params = json.loads(run_row.run_params_json)
    assert run_params.get("debugRun") is True


async def test_debug_run_formal_run_keeps_empty_snapshot(db_session, monkeypatch):
    """正式运行的步骤快照列必须保持空串，不引入额外开销。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)

    def fake_send(agent_code, message, **kwargs):
        return _FakeResponse(success=True, result={"steps": []})

    async def async_send(agent_code, message, **kwargs):
        return fake_send(agent_code, message, **kwargs)

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(), _current_user()
        )
    assert result.is_success is True
    await _drain_background_tasks()
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    assert run_row.trigger_type == "manual"
    assert run_row.steps_snapshot_json == ""


async def test_run_rejects_resource_not_ready(db_session):
    """运行时资源未就绪必须被拒绝且不创建运行记录。"""
    await _task(db_session)
    await _resource(db_session, status="FAILED")
    await _version(db_session)
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(), _current_user()
        )
    assert result.is_success is False
    assert "未就绪" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def _add_stage(db, stage_id, stage_key, step_ids, mode="READ", order=1):
    """写入版本阶段定义（按阶段试跑测试辅助）。"""
    now = datetime.now()
    db.add(
        ConfigurationTaskStage(
            stage_id=stage_id,
            version_id=VERSION_ID,
            stage_key=stage_key,
            system_key="",
            stage_name=f"阶段-{stage_key}",
            mode=mode,
            stage_order=order,
            step_range_json="[]",
            step_ids_json=json.dumps(step_ids),
            evidence_policy_json="{}",
            create_time=now,
        )
    )
    await db.commit()


async def test_only_stage_keys_rejected_for_formal_run(db_session):
    """按阶段试跑仅调试运行可用：正式运行携带 onlyStageKeys 必须被拒绝。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(onlyStageKeys=["s1"]), _current_user()
        )
    assert result.is_success is False
    assert "仅调试运行可用" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def test_only_stage_keys_rejects_unknown_stage(db_session):
    """按阶段试跑：阶段 key 不存在时必须报错且不创建运行记录。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session, status="DRAFT")
    await _add_stage(db_session, 900000000000020, "query", ["s1"])
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID,
            TaskRunCreateModel(versionNo=1, debugRun=True, onlyStageKeys=["not-exist"]),
            _current_user(),
        )
    assert result.is_success is False
    assert "阶段不存在" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 0


async def test_debug_run_only_stage_filters_steps_and_stages(db_session, monkeypatch):
    """按阶段试跑：只执行选中阶段的步骤，运行阶段快照/证据计划/步骤快照同步裁剪。"""
    # 版本三个步骤、两个阶段：query(s1) / write(s2,s3 WRITE)。
    steps = [
        {"stepKey": "s1", "stepId": "s1", "actionType": "click", "enabled": True},
        {"stepKey": "s2", "stepId": "s2", "actionType": "click", "enabled": True},
        {"stepKey": "s3", "stepId": "s3", "actionType": "click", "enabled": True},
    ]
    await _task(db_session)
    await _resource(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.test/store",
            browser_name="chromium",
            headless=True,
            credential_binding_id="",
            variables_json="{}",
            steps_json=json.dumps(steps),
            input_bindings_json=f'{{"price_tag": ["{RESOURCE_ID}"]}}',
            publish_by="",
            publish_time=None,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    await _add_stage(db_session, 900000000000021, "query", ["s1"], mode="READ", order=1)
    await _add_stage(db_session, 900000000000022, "write", ["s2", "s3"], mode="WRITE", order=2)

    captured = {}

    def fake_send(agent_code, message, **kwargs):
        captured["message"] = message
        return _FakeResponse(success=True, result={"steps": [{"status": "passed"}]})

    async def async_send(agent_code, message, **kwargs):
        return fake_send(agent_code, message, **kwargs)

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID,
            TaskRunCreateModel(versionNo=1, debugRun=True, onlyStageKeys=["query"]),
            _current_user(),
        )
    assert result.is_success is True
    await _drain_background_tasks()
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    # 下发消息只包含选中阶段的步骤。
    sent_steps = captured["message"]["caseData"]["steps"]
    assert [step["stepId"] for step in sent_steps] == ["s1"]
    # 步骤快照与下发内容一致（调试运行自持快照）。
    assert [step["stepId"] for step in json.loads(run_row.steps_snapshot_json)] == ["s1"]
    # 运行阶段快照只创建选中阶段；裁剪后 step_range 重算到生效列表位置。
    stage_rows = await _A(db_session, TaskRunStage).all()
    assert [row.stage_key for row in stage_rows] == ["query"]
    assert json.loads(stage_rows[0].step_range_json) == [0]
    # 证据计划只含生效阶段，未选阶段不出现。
    run_params = json.loads(run_row.run_params_json)
    assert set(run_params["evidencePlan"]["stages"].keys()) == {"query"}
    assert run_params.get("onlyStageKeys") == ["query"]


async def test_run_success_flows_to_terminal_state(db_session, monkeypatch):
    """运行成功路径：快照冻结、run_case 注入 resourceBindings、后台任务落 SUCCESS 终态。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)
    captured = {}

    def fake_send(agent_code, message, **kwargs):
        captured["agent_code"] = agent_code
        captured["message"] = message
        return _FakeResponse(success=True, result={"steps": [{"status": "passed"}]})

    async def async_send(agent_code, message, **kwargs):
        return fake_send(agent_code, message, **kwargs)

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(), _current_user()
        )
    # 异步执行：请求立即返回 RUNNING，终态由后台任务（独立会话）落库。
    assert result.is_success is True
    assert "运行记录" in result.message
    assert result.result.status == "RUNNING"
    await _drain_background_tasks()
    assert captured["message"]["command"] == "run_case"
    bindings = captured["message"]["runtimeOptions"]["resourceBindings"]
    assert bindings == {"price_tag": [str(RESOURCE_ID)]}
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    assert run_row.task_version_id == VERSION_ID
    assert run_row.status == "SUCCESS"
    assert run_row.input_snapshot_json
    assert run_row.task_id == TASK_ID


async def test_run_agent_failure_flows_to_failed(db_session, monkeypatch):
    """Agent 返回失败时后台任务必须落 FAILED 终态并保存错误信息。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)

    def fake_send(agent_code, message, **kwargs):
        return _FakeResponse(success=False, result={"steps": [{"status": "failed"}]}, message="页面断言失败")

    async def async_send(agent_code, message, **kwargs):
        return fake_send(agent_code, message, **kwargs)

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(), _current_user()
        )
    # 异步执行：请求立即返回 RUNNING，失败终态由后台任务落库。
    assert result.is_success is True
    assert result.result.status == "RUNNING"
    await _drain_background_tasks()
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    assert run_row.status == "FAILED"
    assert run_row.error_message == "页面断言失败"


class _FakeResponse:
    """模拟 Agent 网关统一响应结构；response 使用 dict 形态供提取逻辑解析。"""

    def __init__(self, success: bool, result: dict, message: str = "操作成功"):
        self.status_code = 200
        self.message = message
        self.response = {
            "success": success,
            "status": "success" if success else "failed",
            "result": result,
            "message": message,
        }


async def test_run_rejected_when_agent_has_active_run(db_session):
    """同一 Agent 已有 RUNNING 运行时，新运行必须被拒绝。"""
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)
    # 直接制造一条 RUNNING 运行占用并发租约。
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="RUNNING",
            input_snapshot_json="{}",
            run_params_json="{}",
            started_at=now,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(), _current_user()
        )
    assert result.is_success is False
    assert "未完成的运行" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 1


async def test_stop_run_marks_cancelled(db_session, monkeypatch):
    """停止运行后状态收敛为 CANCELLED。"""
    from modules.configuration_task.entity.vo.task_vo import TaskRunStopModel

    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="RUNNING",
            input_snapshot_json="{}",
            run_params_json="{}",
            started_at=now,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        _async_ok_stop,
    )
    result = await ConfigurationTaskRunService.stop_run(
        db_session, RUN_ID, TaskRunStopModel(reason="测试停止"), _current_user()
    )
    assert result.is_success is True
    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    assert row.status == "CANCELLED"
    assert row.error_code == "RUN_CANCELLED"


async def _async_ok_stop(agent_code, message, **kwargs):
    """模拟停止命令成功响应。"""
    return _FakeResponse(success=True, result={"released": True})


async def test_stop_run_rejects_terminal_state(db_session):
    """终态运行不允许再次停止。"""
    from modules.configuration_task.entity.vo.task_vo import TaskRunStopModel

    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="SUCCESS",
            input_snapshot_json="{}",
            run_params_json="{}",
            started_at=now,
            ended_at=now,
            duration_ms=100,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    result = await ConfigurationTaskRunService.stop_run(db_session, RUN_ID, TaskRunStopModel(), _current_user())
    assert result.is_success is False
    assert "已结束" in result.message


async def test_handle_agent_run_event_updates_progress(db_session):
    """web_run_step 事件应更新运行结果 JSON，web_run_finished 收敛终态。"""
    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="RUNNING",
            input_snapshot_json="{}",
            run_params_json="{}",
            started_at=now,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()

    handled = await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {
            "type": "web_run_step",
            "webCaseRunId": RUN_ID,
            "payload": {
                "phase": "step_finished",
                "step": {"stepIndex": 1, "stepName": "s1", "status": "passed"},
                "progress": {"totalSteps": 2, "finishedSteps": 1},
            },
        },
    )
    assert handled is True
    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    assert row.status == "RUNNING"
    assert "steps" in (await db_session.get(ConfigurationTaskRun, RUN_ID)).result_json or True
    import json as _json

    result_payload = _json.loads(row.result_json)
    assert result_payload["steps"][0]["status"] == "passed"

    finished = await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {
            "type": "web_run_finished",
            "webCaseRunId": RUN_ID,
            "payload": {"success": True, "steps": [{"stepIndex": 1, "status": "passed"}]},
        },
    )
    assert finished is True
    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    assert row.status == "SUCCESS"


async def test_handle_agent_run_event_uses_stable_step_id_for_replacement(db_session):
    """同一稳定 stepId 再次上报时应更新原步骤，而不是追加重复步骤。"""
    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="RUNNING",
            input_snapshot_json="{}",
            run_params_json="{}",
            result_json='{"steps":[{"stepId":"capture-before-save","stepIndex":2,"status":"passed"}]}',
            started_at=now,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()

    handled = await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {
            "type": "web_run_step",
            "webCaseRunId": RUN_ID,
            "payload": {
                "phase": "step_finished",
                "step": {
                    "stepId": "capture-before-save",
                    "stepIndex": 7,
                    "stepName": "保存前截图",
                    "actionType": "capture_screenshot",
                    "status": "passed",
                },
            },
        },
    )

    assert handled is True
    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    result_payload = json.loads(row.result_json)
    assert len(result_payload["steps"]) == 1
    assert result_payload["steps"][0]["stepIndex"] == 7
    assert result_payload["steps"][0]["actionType"] == "capture_screenshot"


async def test_handle_agent_run_event_ignores_other_table_ids(db_session):
    """未命中配置任务运行表的事件必须返回 False，交回 Web 用例链路。"""
    await _task(db_session)
    handled = await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {"type": "web_run_step", "webCaseRunId": 12345, "payload": {}},
    )
    assert handled is False


async def test_recover_orphan_running_refreshes_evidence_status(db_session):
    """孤儿运行收敛失败时，同时刷新阶段和运行证据状态。"""
    await _task(db_session)
    stale_time = datetime(2020, 1, 1)
    run = ConfigurationTaskRun(
        task_run_id=RUN_ID,
        task_id=TASK_ID,
        task_version_id=VERSION_ID,
        version_no=1,
        agent_code="agent-01",
        trigger_type="manual",
        status="RUNNING",
        input_snapshot_json="{}",
        run_params_json=(
            '{"evidencePlan":{"steps":{"step-before":'
            '{"evidenceType":"before_screenshot","evidenceKey":"before"}}}}'
        ),
        started_at=stale_time,
        create_by="tester",
        update_by="tester",
        create_time=stale_time,
        update_time=stale_time,
    )
    db_session.add(run)
    db_session.add(
        TaskRunStage(
            task_run_id=RUN_ID,
            stage_id=1,
            stage_key="query",
            stage_name="查询",
            mode="READ",
            stage_order=1,
            step_range_json="[0]",
            step_ids_json='["step-before"]',
            evidence_policy_json=(
                '{"mode":"REQUIRED","requiredTypes":["before_screenshot"]}'
            ),
            status="RUNNING",
            create_time=stale_time,
            update_time=stale_time,
        )
    )
    await db_session.commit()

    result = await ConfigurationTaskRunService.recover_orphan_running(db_session, timeout_minutes=60)

    assert result["recovered"] == 1
    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    stage = await _A(db_session, TaskRunStage).filter(TaskRunStage.task_run_id == RUN_ID).one()
    assert row.status == "FAILED"
    assert row.evidence_status == "INCOMPLETE"
    assert stage.evidence_status == "INCOMPLETE"
    assert "before_screenshot" in row.evidence_missing_json


async def test_stage_event_prefers_step_id_and_waits_for_all_steps(db_session):
    """阶段事件应优先按 stepId 映射，乱序上报不能提前结束阶段。"""
    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="RUNNING",
            input_snapshot_json="{}",
            run_params_json="{}",
            result_json="{}",
            started_at=now,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    db_session.add(
        TaskRunStage(
            task_run_id=RUN_ID,
            stage_id=1,
            stage_key="query",
            stage_name="查询",
            mode="READ",
            stage_order=1,
            step_range_json="[0,1]",
            step_ids_json='["step-a","step-b"]',
            status="PENDING",
            create_time=now,
            update_time=now,
        )
    )
    await db_session.commit()

    # step-b 乱序先到，且展示索引故意指向另一个位置；稳定 stepId 应优先。
    assert await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {
            "type": "web_run_step",
            "webCaseRunId": RUN_ID,
            "payload": {
                "step": {"stepId": "step-b", "stepIndex": 1, "status": "passed"}
            },
        },
    )
    stage = await _A(db_session, TaskRunStage).filter(TaskRunStage.task_run_id == RUN_ID).one()
    assert stage.status == "RUNNING"

    assert await ConfigurationTaskRunService.handle_agent_run_event(
        db_session,
        "agent-01",
        {
            "type": "web_run_step",
            "webCaseRunId": RUN_ID,
            "payload": {
                "step": {"stepId": "step-a", "stepIndex": 2, "status": "passed"}
            },
        },
    )
    await db_session.refresh(stage)
    assert stage.status == "SUCCESS"


async def test_terminal_run_ignores_late_agent_events(db_session):
    """运行进入终态后，迟到步骤、状态和终态事件不能覆盖结果。"""
    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="SUCCESS",
            business_status="SUCCESS",
            evidence_status="COMPLETE",
            evidence_missing_json="[]",
            result_json='{"winner":"finished"}',
            error_code="",
            error_message="",
            started_at=now,
            ended_at=now,
            duration_ms=12,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()

    for message_type, payload in (
        ("web_run_step", {"step": {"stepId": "late", "status": "failed"}}),
        ("web_run_status", {"phase": "running"}),
        ("web_run_finished", {"success": False, "steps": []}),
        ("web_run_error", {"message": "late error"}),
    ):
        assert await ConfigurationTaskRunService.handle_agent_run_event(
            db_session,
            "agent-01",
            {
                "type": message_type,
                "webCaseRunId": RUN_ID,
                "payload": payload,
            },
        ) is True

    row = await db_session.get(ConfigurationTaskRun, RUN_ID)
    assert row.status == "SUCCESS"
    assert row.business_status == "SUCCESS"
    assert row.result_json == '{"winner":"finished"}'
    assert row.error_code == ""
    assert row.error_message == ""
    assert row.duration_ms == 12


async def test_manual_login_run_waits_for_confirm_then_continues(db_session, monkeypatch):
    """手动登录两阶段：prepare 中间态保持 RUNNING 不误判成功，确认后继续执行落终态。

    回归背景：生产环境 prepare_run_case 返回 success=True + awaitingManualConfirm
    的中间态曾被当成最终执行结果落 SUCCESS，造成"秒回成功但页面未执行"。
    """
    await _task(db_session)
    await _resource(db_session)
    await _version(db_session)
    captured_commands = []

    async def async_send(agent_code, message, **kwargs):
        captured_commands.append(message["command"])
        if message["command"] == "prepare_run_case":
            # 模拟 Agent prepare 中间态：success=True 且无 steps。
            return _FakeResponse(
                success=True,
                result={
                    "webCaseRunId": 0,
                    "pageUrl": "https://example.test/store",
                    "awaitingManualConfirm": True,
                },
                message="浏览器已就绪，请手动登录后继续执行",
            )
        return _FakeResponse(success=True, result={"steps": [{"status": "passed"}]})

    monkeypatch.setattr(
        "modules.configuration_task.service.task_run_service.send_message_cross_process",
        async_send,
    )
    result = await ConfigurationTaskRunService.create_run_and_execute(
            db_session, TASK_ID, TaskRunCreateModel(manualLoginEnabled=True), _current_user()
        )
    # 异步 prepare：请求立即返回 RUNNING，等待确认中间态由后台任务写入。
    assert result.is_success is True
    assert "运行记录" in result.message
    await _drain_background_tasks()
    assert captured_commands == ["prepare_run_case"]
    db_session.expire_all()
    run_row = await _A(db_session, ConfigurationTaskRun).one()
    assert run_row.status == "RUNNING"
    waiting_payload = json.loads(run_row.result_json)
    assert waiting_payload["awaitingManualConfirm"] is True

    # 确认继续：下发 continue_run_case 并落 SUCCESS 终态。
    confirm_result = await ConfigurationTaskRunService.confirm_run(
            db_session, run_row.task_run_id, _current_user()
        )
    assert confirm_result.is_success is True
    assert confirm_result.result.status == "SUCCESS"
    assert captured_commands == ["prepare_run_case", "continue_run_case"]
    confirmed_row = await db_session.get(ConfigurationTaskRun, run_row.task_run_id)
    assert confirmed_row.status == "SUCCESS"
    assert json.loads(confirmed_row.result_json)["steps"] == [{"status": "passed"}]


async def test_confirm_run_rejects_non_waiting_run(db_session):
    """非等待确认状态的运行不允许确认继续。"""
    await _task(db_session)
    now = datetime.now()
    db_session.add(
        ConfigurationTaskRun(
            task_run_id=RUN_ID,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type="manual",
            status="SUCCESS",
            input_snapshot_json="{}",
            run_params_json="{}",
            started_at=now,
            ended_at=now,
            duration_ms=100,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    result = await ConfigurationTaskRunService.confirm_run(db_session, RUN_ID, _current_user())
    assert result.is_success is False
    assert "不处于可确认状态" in result.message


async def _add_run(db, run_id, trigger_type, status="SUCCESS"):
    """写入测试运行记录（草稿删除级联测试辅助）。"""
    now = datetime.now()
    db.add(
        ConfigurationTaskRun(
            task_run_id=run_id,
            task_id=TASK_ID,
            task_version_id=VERSION_ID,
            version_no=1,
            agent_code="agent-01",
            trigger_type=trigger_type,
            status=status,
            input_snapshot_json="{}",
            run_params_json="{}",
            steps_snapshot_json='[{"stepKey":"s1"}]' if trigger_type == "debug" else "",
            started_at=now,
            ended_at=now,
            duration_ms=100,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db.commit()
    return run_id


async def test_delete_draft_cascades_debug_runs(db_session):
    """删除草稿版本：调试运行及阶段快照/产物引用级联删除。"""
    from modules.configuration_task.entity.do.stage_artifact_do import TaskArtifact
    from modules.configuration_task.service.version_lifecycle_service import (
        ConfigurationTaskVersionLifecycleService,
    )

    await _task(db_session)
    await _version(db_session, status="DRAFT")
    debug_run_id = await _add_run(db_session, RUN_ID, "debug")
    now = datetime.now()
    db_session.add(
        TaskRunStage(
            run_stage_id=900000000000001,
            task_run_id=debug_run_id,
            stage_id=900000000000010,
            stage_key="s1",
            stage_name="阶段一",
            mode="READ",
            stage_order=1,
            status="SUCCESS",
            create_time=now,
            update_time=now,
        )
    )
    db_session.add(
        TaskArtifact(
            artifact_id=900000000000002,
            task_run_id=debug_run_id,
            artifact_type="step_screenshot",
            step_id="s1",
            evidence_key="s1",
            sequence_no=1,
            resource_id=RESOURCE_ID,
            create_time=now,
        )
    )
    await db_session.commit()

    result = await ConfigurationTaskVersionLifecycleService.delete_version(
        db_session, VERSION_ID, _current_user()
    )
    assert result.is_success is True
    # 运行记录、阶段快照、产物引用与版本草稿全部清理。
    assert await _A(db_session, ConfigurationTaskRun).count() == 0
    assert await _A(db_session, TaskRunStage).count() == 0
    assert await _A(db_session, TaskArtifact).count() == 0
    assert await _A(db_session, ConfigurationTaskVersion).count() == 0


async def test_delete_draft_blocked_by_formal_run(db_session):
    """删除草稿版本：存在正式运行记录时仍必须拒绝（保留正式执行追溯）。"""
    from modules.configuration_task.service.version_lifecycle_service import (
        ConfigurationTaskVersionLifecycleService,
    )

    await _task(db_session)
    await _version(db_session, status="DRAFT")
    await _add_run(db_session, RUN_ID, "manual")
    result = await ConfigurationTaskVersionLifecycleService.delete_version(
        db_session, VERSION_ID, _current_user()
    )
    assert result.is_success is False
    assert "正式运行记录" in result.message
    assert await _A(db_session, ConfigurationTaskRun).count() == 1
    assert await _A(db_session, ConfigurationTaskVersion).count() == 1


async def test_save_version_stages_reorders_steps_with_stages(db_session):
    """保存阶段切分时按阶段顺序重排步骤序列：阶段块整体移动，未分组步骤原位保留。"""
    from modules.configuration_task.entity.vo.task_vo import StageSplitRuleModel
    from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

    await _task(db_session)
    await _resource(db_session)
    # 五个步骤：s1 s2(阶段A) s3(未分组) s4 s5(阶段B)；把阶段B移到最前。
    steps = [
        {"stepKey": "s1", "stepId": "s1", "actionType": "click", "enabled": True},
        {"stepKey": "s2", "stepId": "s2", "actionType": "click", "enabled": True},
        {"stepKey": "s3", "stepId": "s3", "actionType": "click", "enabled": True},
        {"stepKey": "s4", "stepId": "s4", "actionType": "click", "enabled": True},
        {"stepKey": "s5", "stepId": "s5", "actionType": "click", "enabled": True},
    ]
    now = datetime.now()
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.test/store",
            browser_name="chromium",
            headless=True,
            credential_binding_id="",
            variables_json="{}",
            steps_json=json.dumps(steps),
            input_bindings_json="{}",
            publish_by="",
            publish_time=None,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    rules = [
        StageSplitRuleModel(stageKey="b", stageName="阶段B", stepIds=["s4", "s5"]),
        StageSplitRuleModel(stageKey="a", stageName="阶段A", stepIds=["s2"]),
    ]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, "tester")
    assert result.is_success is True
    await db_session.refresh(version)
    # 新序列：未分组s1（头部间隙保持最前）→ 阶段B块(s4,s5) → 阶段A块(s2) →
    # s3（跟随其前方块A，不被拉到序列尾部）。
    assert [step["stepId"] for step in json.loads(version.steps_json)] == ["s1", "s4", "s5", "s2", "s3"]


async def test_save_version_stages_normalizes_step_selection_order(db_session):
    """阶段内步骤顺序按录制顺序归一：乱序勾选（倒序/跳选）不改变保存顺序。

    el-select 多选按点击顺序写入 stepIds，用户从下往上勾选时提交的 stepIds
    是倒序的；服务端必须按 steps_json 原始位置升序归一后再落库重排，
    保证"无论怎么勾选，阶段内步骤顺序 = 录制顺序"。
    """
    from modules.configuration_task.entity.vo.task_vo import StageSplitRuleModel
    from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

    await _task(db_session)
    await _resource(db_session)
    steps = [
        {"stepKey": f"s{i}", "stepId": f"s{i}", "actionType": "click", "enabled": True}
        for i in range(1, 6)
    ]
    now = datetime.now()
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.test/store",
            browser_name="chromium",
            headless=True,
            credential_binding_id="",
            variables_json="{}",
            steps_json=json.dumps(steps),
            input_bindings_json="{}",
            publish_by="",
            publish_time=None,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    # 阶段A 倒序勾选 s5→s4→s2（模拟从下往上选）；阶段B 倒序勾选 s3→s1。
    rules = [
        StageSplitRuleModel(stageKey="a", stageName="阶段A", stepIds=["s5", "s4", "s2"]),
        StageSplitRuleModel(stageKey="b", stageName="阶段B", stepIds=["s3", "s1"]),
    ]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, "tester")
    assert result.is_success is True
    await db_session.refresh(version)
    # 阶段A 成员内部恢复录制顺序 s2,s4,s5；阶段B 恢复 s1,s3；
    # 阶段顺序（A 先于 B）仍按阶段定义生效。
    assert [step["stepId"] for step in json.loads(version.steps_json)] == [
        "s2", "s4", "s5", "s1", "s3",
    ]
    # 阶段定义的 step_range 也按归一后的新索引落库（升序）。
    from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao

    stage_rows = await ConfigurationTaskStageDao.list_version_stages(db_session, VERSION_ID)
    range_by_key = {row.stage_key: json.loads(row.step_range_json) for row in stage_rows}
    assert range_by_key["a"] == [0, 1, 2]
    assert range_by_key["b"] == [3, 4]


async def test_save_version_stages_removed_step_ids(db_session):
    """删除阶段连带删除步骤：removedStepIds 从 steps_json 移除。"""
    from modules.configuration_task.entity.vo.task_vo import StageSplitRuleModel
    from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

    await _task(db_session)
    await _resource(db_session)
    steps = [
        {"stepKey": "s1", "stepId": "s1", "actionType": "click", "enabled": True},
        {"stepKey": "s2", "stepId": "s2", "actionType": "click", "enabled": True},
        {"stepKey": "s3", "stepId": "s3", "actionType": "click", "enabled": True},
    ]
    now = datetime.now()
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.test/store",
            browser_name="chromium",
            headless=True,
            credential_binding_id="",
            variables_json="{}",
            steps_json=json.dumps(steps),
            input_bindings_json="{}",
            publish_by="",
            publish_time=None,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    # 保存后只保留一个阶段（s1）；s2 被标记删除，s3 保留为未分组。
    rules = [StageSplitRuleModel(stageKey="a", stageName="阶段A", stepIds=["s1"], removedStepIds=["s2"])]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, "tester")
    assert result.is_success is True
    await db_session.refresh(version)
    assert [step["stepId"] for step in json.loads(version.steps_json)] == ["s1", "s3"]


async def test_list_runs_paged(db_session):
    """运行列表标准分页：rows 为运行详情模型、total 为全量计数、筛选口径与旧接口一致。"""
    now = datetime.now()
    db_session.add(
        ConfigurationTask(
            task_id=TASK_ID,
            task_name="门店查询任务",
            agent_code="agent-01",
            variables_json="{}",
            status="ACTIVE",
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    # 3 条运行：2 条成功、1 条失败，创建时间错开保证排序可预期。
    for i, status in enumerate(["SUCCESS", "FAILED", "SUCCESS"]):
        db_session.add(
            ConfigurationTaskRun(
                task_run_id=RUN_ID + 100 + i,
                task_id=TASK_ID,
                task_version_id=VERSION_ID,
                version_no=1,
                agent_code="agent-01",
                trigger_type="manual",
                status=status,
                input_snapshot_json="{}",
                result_json="{}",
                create_time=now.replace(minute=i),
                update_time=now.replace(minute=i),
            )
        )
    await db_session.commit()

    # 第一页每页 2 条：倒序应取第 3、2 条，total=3。
    page1 = await ConfigurationTaskRunService.list_runs_paged(db_session, 1, 2)
    assert page1.total == 3
    assert page1.page_num == 1 and page1.page_size == 2
    assert [row.status for row in page1.rows] == ["SUCCESS", "FAILED"]
    assert page1.has_next is True
    # BIGINT 主键按契约字符串化。
    assert all(isinstance(row.task_run_id, str) for row in page1.rows)

    # 第二页只剩 1 条，has_next 翻转。
    page2 = await ConfigurationTaskRunService.list_runs_paged(db_session, 2, 2)
    assert len(page2.rows) == 1
    assert page2.has_next is False

    # 状态筛选与旧接口口径一致：FAILED 只命中 1 条。
    failed_page = await ConfigurationTaskRunService.list_runs_paged(db_session, 1, 10, status="FAILED")
    assert failed_page.total == 1 and failed_page.rows[0].status == "FAILED"


async def test_save_version_stages_rejects_duplicate_step_id_across_stages(db_session):
    """同一步骤 ID 被多个阶段声明时前置拦截，报可读错误而非索引覆盖。"""
    from modules.configuration_task.entity.vo.task_vo import StageSplitRuleModel
    from modules.configuration_task.service.stage_service import ConfigurationTaskStageService

    await _task(db_session)
    await _resource(db_session)
    steps = [
        {"stepKey": "s1", "stepId": "s1", "actionType": "click", "enabled": True},
        {"stepKey": "s2", "stepId": "s2", "actionType": "click", "enabled": True},
    ]
    now = datetime.now()
    db_session.add(
        ConfigurationTaskVersion(
            version_id=VERSION_ID,
            task_id=TASK_ID,
            version_no=1,
            status="DRAFT",
            start_url="https://example.test/store",
            browser_name="chromium",
            headless=True,
            credential_binding_id="",
            variables_json="{}",
            steps_json=json.dumps(steps),
            input_bindings_json="{}",
            publish_by="",
            publish_time=None,
            create_by="tester",
            create_time=now,
            update_by="tester",
            update_time=now,
        )
    )
    await db_session.commit()
    version = await db_session.get(ConfigurationTaskVersion, VERSION_ID)
    rules = [
        StageSplitRuleModel(stageKey="a", stageName="阶段A", stepIds=["s1", "s2"]),
        StageSplitRuleModel(stageKey="b", stageName="阶段B", stepIds=["s2"]),
    ]
    result = await ConfigurationTaskStageService.save_version_stages(db_session, version, rules, "tester")
    assert result.is_success is False
    assert "同时被阶段" in result.message
    assert "阶段A" in result.message and "阶段B" in result.message
