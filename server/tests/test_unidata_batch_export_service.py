"""大数据批量导出单元测试：分批 SQL 构建、任务创建约束与归属校验（DAO/执行器全部打桩）。"""
from datetime import datetime
from types import SimpleNamespace

import pytest

from modules.unidata.dao.unidata_export_task_dao import UnidataExportTaskDao
from modules.unidata.entity.vo.unidata_vo import UnidataBatchExportCreateModel
from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_batch_export_service import UnidataBatchExportService
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_MYSQL,
    DATASOURCE_TYPE_UNIDATA,
    DATASOURCE_TYPE_UNIDATA_GRID,
)
from modules.unidata.util.unidata_export_util import (
    build_count_sql,
    build_first_batch_sql,
    build_paged_batch_sql,
    normalize_export_cell,
)


class _FakeDb:
    def __init__(self):
        self.commits = 0

    async def commit(self):
        self.commits += 1

    async def execute(self, stmt):
        """惰性清理的 select 打桩：返回空结果集。"""

        class _Result:
            def scalars(self):
                return self

            def all(self):
                return []

            def first(self):
                return None

        return _Result()


class _TaskRow:
    def __init__(self, task_id=99, create_by="zhangsan", status="RUNNING", file_path="", task_name="大数据导出"):
        self.task_id = task_id
        self.create_by = create_by
        self.status = status
        self.file_path = file_path
        self.task_name = task_name
        self.create_time = None
        self.finish_time = None


def _model(**overrides):
    payload = {
        "sql": "SELECT * FROM dmall_order.wm_order WHERE dt = '20260929'",
        "sourceCode": "uat",
        "format": "csv",
        "targetRows": 100000,
        "truncateWhenOver": False,
    }
    payload.update(overrides)
    return UnidataBatchExportCreateModel(**payload)


def _patch_dao(monkeypatch, active_count=0, task_row=None, source_type=DATASOURCE_TYPE_UNIDATA):
    state = {"added": None, "scheduled": None, "cancelled": None, "updated": None}

    async def fake_add(cls, db, values):
        state["added"] = values
        return _TaskRow(task_id=99)

    async def fake_count_active(cls, db, owner):
        return active_count

    async def fake_get(cls, db, task_id):
        return task_row

    async def fake_update(cls, db, task_id, values):
        state["updated"] = (task_id, values)
        return True

    def fake_schedule(task_id):
        state["scheduled"] = task_id

    # 数据源类型校验打桩：网关/执行节点类型放行，直连类型由用例显式指定
    async def fake_enabled_source(cls, db, source_code):
        return SimpleNamespace(source_type=source_type)

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_enabled_source))
    monkeypatch.setattr(UnidataExportTaskDao, "add_task", classmethod(fake_add))
    monkeypatch.setattr(UnidataExportTaskDao, "count_active_by_owner", classmethod(fake_count_active))
    monkeypatch.setattr(UnidataExportTaskDao, "get_task", classmethod(fake_get))
    monkeypatch.setattr(UnidataExportTaskDao, "update_task", classmethod(fake_update))
    monkeypatch.setattr(runner, "schedule_task", fake_schedule)
    return state


def test_build_count_sql_and_first_batch():
    assert build_count_sql("SELECT 1;") == "SELECT COUNT(*) AS cnt FROM (SELECT 1) t_count"
    assert build_first_batch_sql("SELECT 1") == "SELECT * FROM (SELECT 1) t_batch LIMIT 1"


def test_build_paged_batch_sql_prefers_unidata_id():
    columns = ["_unidata_id", "dt", "id"]
    sql = build_paged_batch_sql("SELECT 1", columns, offset=10000, limit=10000)
    assert "ROW_NUMBER() OVER (ORDER BY `_unidata_id`)" in sql
    assert "__rn BETWEEN 10001 AND 20000" in sql
    # 行号列不混入导出投影
    assert sql.startswith("SELECT `_unidata_id`, `dt`, `id` FROM")


def test_build_paged_batch_sql_falls_back_to_all_columns():
    sql = build_paged_batch_sql("SELECT 1", ["dt", "cnt"], offset=0, limit=10000)
    assert "ROW_NUMBER() OVER (ORDER BY `dt`, `cnt`)" in sql
    assert "__rn BETWEEN 1 AND 10000" in sql


def test_build_paged_batch_sql_requires_columns():
    with pytest.raises(ValueError):
        build_paged_batch_sql("SELECT 1", [], 0, 10000)


def test_normalize_export_cell():
    assert normalize_export_cell(None) == ""
    assert normalize_export_cell({"a": 1}) == '{"a": 1}'
    assert normalize_export_cell(3) == 3


@pytest.mark.asyncio
async def test_create_task_schedules_runner_and_trims_custom_name(monkeypatch):
    state = _patch_dao(monkeypatch)
    db = _FakeDb()
    result = await UnidataBatchExportService.create_task(db, "zhangsan", _model(taskName="  月度报表  "))
    assert result == {"taskId": "99"}
    assert state["added"]["create_by"] == "zhangsan"
    assert state["added"]["task_name"] == "月度报表"
    assert state["added"]["status"] == "PENDING"
    assert state["scheduled"] == 99
    assert db.commits == 1


@pytest.mark.asyncio
async def test_create_task_uses_default_name_when_custom_name_is_blank(monkeypatch):
    state = _patch_dao(monkeypatch)
    await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model(taskName="  "))
    assert state["added"]["task_name"] == "大数据导出"


@pytest.mark.asyncio
async def test_create_task_accepts_agent_proxy_source_and_stores_agent_code(monkeypatch):
    """执行节点代理类型放行，并把页面指定的执行节点固定到任务上。"""
    state = _patch_dao(monkeypatch, source_type=DATASOURCE_TYPE_UNIDATA_GRID)
    result = await UnidataBatchExportService.create_task(
        _FakeDb(), "zhangsan", _model(agentCode="node-1")
    )
    assert result == {"taskId": "99"}
    assert state["added"]["agent_code"] == "node-1"
    assert state["scheduled"] == 99


@pytest.mark.asyncio
async def test_create_task_rejects_db_source(monkeypatch):
    """直连数据库类型仍不支持批量导出，创建时提前失败并给出指引。"""
    _patch_dao(monkeypatch, source_type=DATASOURCE_TYPE_MYSQL)
    with pytest.raises(ValueError) as exc:
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model())
    assert "直连类型" in str(exc.value)


@pytest.mark.asyncio
async def test_create_task_rejects_duplicate_active(monkeypatch):
    _patch_dao(monkeypatch, active_count=1)
    with pytest.raises(ValueError) as exc:
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model())
    assert "进行中的导出任务" in str(exc.value)


@pytest.mark.asyncio
async def test_create_task_rejects_invalid_sql(monkeypatch):
    _patch_dao(monkeypatch)
    with pytest.raises(ValueError):
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model(sql="DROP TABLE t"))
    with pytest.raises(ValueError):
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model(sql="SELECT * FORM t"))


@pytest.mark.asyncio
async def test_create_task_rejects_bad_format_and_target(monkeypatch):
    _patch_dao(monkeypatch)
    with pytest.raises(ValueError):
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model(format="xlsx"))
    # 上限 2026-12-02 起默认 1000 万（unidata.batchExport.maxTargetRows 可配），用超硬边界值验证拒绝
    with pytest.raises(ValueError):
        await UnidataBatchExportService.create_task(_FakeDb(), "zhangsan", _model(targetRows=999999999))


@pytest.mark.asyncio
async def test_list_my_tasks_returns_custom_name_and_download_filename(monkeypatch):
    create_time = datetime(2026, 11, 17, 18, 0, 0)
    row = SimpleNamespace(
        task_id=99,
        create_by="zhangsan",
        status="COMPLETED",
        task_name="月度报表",
        source_code="uat",
        sql_text="SELECT 1",
        target_rows=100000,
        total_rows=2,
        exported_rows=2,
        batch_no=1,
        total_batches=1,
        file_rows=2,
        error_message="",
        create_time=create_time,
        finish_time=create_time,
        file_path="",
    )

    async def fake_list_tasks(cls, db, owner):
        return [row]

    monkeypatch.setattr(UnidataExportTaskDao, "list_visible_tasks", classmethod(fake_list_tasks))
    tasks = await UnidataBatchExportService.list_my_tasks(_FakeDb(), "zhangsan")

    assert tasks[0].task_name == "月度报表"
    assert tasks[0].download_filename == "月度报表_99_20261117_180000.zip"
    payload = tasks[0].model_dump(by_alias=True)
    assert payload["taskName"] == "月度报表"
    assert payload["downloadFilename"] == "月度报表_99_20261117_180000.zip"
    # 页面发起任务：origin=web、owner 原样透出
    assert payload["origin"] == "web"
    assert payload["owner"] == "zhangsan"


@pytest.mark.asyncio
async def test_list_my_tasks_includes_feishu_tasks_with_readonly_origin(monkeypatch):
    """可见性扩展：feishu: 前缀任务进入列表且 origin=feishu（前端据此只读）。"""
    web_row = SimpleNamespace(
        task_id=100,
        create_by="zhangsan",
        status="COMPLETED",
        task_name="页面导出",
        source_code="uat",
        sql_text="SELECT 1",
        target_rows=100000,
        total_rows=1,
        exported_rows=1,
        batch_no=1,
        total_batches=1,
        file_rows=1,
        error_message="",
        create_time=None,
        finish_time=None,
        file_path="",
    )
    feishu_row = SimpleNamespace(
        task_id=101,
        create_by="feishu:ou_abc123",
        status="COMPLETED",
        task_name="飞书统计_统计北亚商家voucher（礼券）使用记录",
        source_code="prod",
        sql_text="SELECT 2",
        target_rows=10000000,
        total_rows=7,
        exported_rows=7,
        batch_no=1,
        total_batches=1,
        file_rows=7,
        error_message="",
        create_time=None,
        finish_time=None,
        file_path="",
    )

    async def fake_list_visible(cls, db, owner, limit=100):
        return [feishu_row, web_row]

    monkeypatch.setattr(UnidataExportTaskDao, "list_visible_tasks", classmethod(fake_list_visible))
    tasks = await UnidataBatchExportService.list_my_tasks(_FakeDb(), "zhangsan")

    by_id = {task.task_id: task for task in tasks}
    assert by_id["101"].origin == "feishu"
    assert by_id["101"].owner == "feishu:ou_abc123"
    assert by_id["100"].origin == "web"
    assert by_id["100"].owner == "zhangsan"


@pytest.mark.asyncio
async def test_cancel_rejects_non_owner_and_finished(monkeypatch):
    _patch_dao(monkeypatch, task_row=_TaskRow(create_by="lisi", status="RUNNING"))
    with pytest.raises(ValueError):
        await UnidataBatchExportService.cancel_task(_FakeDb(), "zhangsan", 99)
    _patch_dao(monkeypatch, task_row=_TaskRow(create_by="zhangsan", status="COMPLETED"))
    with pytest.raises(ValueError):
        await UnidataBatchExportService.cancel_task(_FakeDb(), "zhangsan", 99)


@pytest.mark.asyncio
async def test_cancel_running_task_sets_flag_and_status(monkeypatch):
    _patch_dao(monkeypatch, task_row=_TaskRow(create_by="zhangsan", status="RUNNING"))
    db = _FakeDb()
    await UnidataBatchExportService.cancel_task(db, "zhangsan", 99)
    assert 99 in runner._CANCELLED_TASK_IDS
    assert db.commits == 1
    runner._CANCELLED_TASK_IDS.discard(99)


@pytest.mark.asyncio
async def test_get_download_requires_completed_and_existing_file(monkeypatch, tmp_path):
    _patch_dao(monkeypatch, task_row=_TaskRow(create_by="zhangsan", status="RUNNING"))
    with pytest.raises(ValueError):
        await UnidataBatchExportService.get_download(_FakeDb(), "zhangsan", 99)

    file_path = tmp_path / "task_99.zip"
    file_path.write_bytes(b"PK")
    _patch_dao(monkeypatch, task_row=_TaskRow(create_by="zhangsan", status="COMPLETED", file_path=str(file_path)))
    path, filename = await UnidataBatchExportService.get_download(_FakeDb(), "zhangsan", 99)
    assert path == file_path
    assert filename.startswith("大数据导出_99_")

    _patch_dao(
        monkeypatch,
        task_row=_TaskRow(
            create_by="zhangsan", status="COMPLETED", file_path=str(file_path), task_name="月度/报表"
        ),
    )
    _, custom_filename = await UnidataBatchExportService.get_download(_FakeDb(), "zhangsan", 99)
    assert custom_filename.startswith("月度_报表_99_")
