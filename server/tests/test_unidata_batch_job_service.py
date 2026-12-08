"""大数据导数作业编排服务单元测试：矩阵展开落库、渠道/归属/护栏校验（DAO/调度全部打桩）。"""
from types import SimpleNamespace

import pytest

import modules.unidata.service.unidata_batch_job_service as service_module
from modules.storage.dao.data_storage_dao import DataStorageDao
from modules.unidata.dao.unidata_batch_job_dao import UnidataBatchJobDao
from modules.unidata.entity.vo.unidata_job_vo import (
    UnidataBatchJobCreateModel,
    UnidataBatchJobPreviewModel,
)
from modules.unidata.service import unidata_batch_job_runner as runner
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.util.unidata_dialect_util import DATASOURCE_TYPE_UNIDATA_GRID

_STORAGE_ROW = SimpleNamespace(
    config_id=5, storage_name="审计SFTP", storage_type="sftp", enabled="1", secret_cipher="x"
)


def _create_model(**overrides) -> UnidataBatchJobCreateModel:
    """构造万宁惠康式的最小作业请求：2 模板 × 2 商家 × 2 月 = 8 实例。"""
    payload = {
        "job_name": "万宁惠康审计",
        "source_code": "prod",
        "channel": "local",
        "templates": [
            {"name": "销售", "sql": "SELECT * FROM t_sale WHERE mid='${mid}' AND dt LIKE '${month}%'"},
            {"name": "售后", "sql": "SELECT * FROM t_refund WHERE mid='${mid}' AND dt LIKE '${month}%'"},
        ],
        "variables": [
            {"name": "mid", "kind": "list", "values": ["M01", "M02"]},
            {"name": "month", "kind": "date", "start": "2025-01", "end": "2025-02", "step": 1, "unit": "month"},
        ],
        "file_name_tpl": "${mid}_${month}_${template}",
    }
    payload.update(overrides)
    return UnidataBatchJobCreateModel(**payload)


def _patch_common(monkeypatch, *, active=0, storage_row=_STORAGE_ROW):
    """打桩公共依赖，返回收集到的作业与实例。"""
    captured: dict = {"job": None, "items": [], "scheduled": []}

    async def fake_count_active(cls, db, owner):
        return active

    async def fake_add_job(cls, db, values):
        captured["job"] = SimpleNamespace(job_id=77, **values)
        return captured["job"]

    async def fake_add_items(cls, db, items):
        captured["items"].extend(items)

    async def fake_purge(cls, db):
        return None

    async def fake_enabled_source(cls, db, source_code):
        return SimpleNamespace(source_type=DATASOURCE_TYPE_UNIDATA_GRID, default_engine="kyuubi")

    async def fake_storage_get(cls, db, config_id):
        return storage_row

    monkeypatch.setattr(UnidataBatchJobDao, "count_active_by_owner", classmethod(fake_count_active))
    monkeypatch.setattr(UnidataBatchJobDao, "add_job", classmethod(fake_add_job))
    monkeypatch.setattr(UnidataBatchJobDao, "add_items", classmethod(fake_add_items))
    monkeypatch.setattr(DataStorageDao, "get_by_id", classmethod(fake_storage_get))
    monkeypatch.setattr(service_module.UnidataBatchJobService, "purge_expired_jobs", classmethod(fake_purge))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_enabled_source))
    monkeypatch.setattr(service_module, "ensure_sql_checks", lambda sql: None)
    monkeypatch.setattr(runner, "schedule_job", lambda job_id: captured["scheduled"].append(job_id))

    class _FakeDb:
        async def commit(self):
            return None

    captured["db"] = _FakeDb()
    return captured


@pytest.mark.asyncio
async def test_create_job_expands_matrix_and_schedules(monkeypatch):
    """创建作业：实例数=模板×变量组合，SQL/文件名渲染快照落库并调度执行。"""
    captured = _patch_common(monkeypatch)
    result = await service_module.UnidataBatchJobService.create_job(captured["db"], "zhangsan", _create_model())
    assert result == {"jobId": "77", "totalItems": 8}
    assert len(captured["items"]) == 8
    first = captured["items"][0]
    assert "M01" in first["sql_text"] and "${" not in first["sql_text"]
    assert first["file_name"] == "M01_2025-01_销售.csv"
    # 变量组合快照与文件名模板判重（同实例快照保留原始 combo）
    assert first["variables_json"] == '{"mid": "M01", "month": "2025-01"}'
    assert captured["scheduled"] == [77]


@pytest.mark.asyncio
async def test_create_job_rejects_active_owner_job(monkeypatch):
    """单用户进行中约束：已有进行中作业时拒绝创建。"""
    captured = _patch_common(monkeypatch, active=1)
    with pytest.raises(ValueError, match="进行中"):
        await service_module.UnidataBatchJobService.create_job(captured["db"], "zhangsan", _create_model())


@pytest.mark.asyncio
async def test_create_job_sftp_requires_storage_config(monkeypatch):
    """sftp 渠道必须选择存在且启用的 SFTP 存储配置。"""
    captured = _patch_common(monkeypatch)
    with pytest.raises(ValueError, match="数据存储配置"):
        await service_module.UnidataBatchJobService.create_job(
            captured["db"], "zhangsan", _create_model(channel="sftp", storage_config_id="")
        )

    async def fake_storage_missing(cls, db, config_id):
        return None

    monkeypatch.setattr(DataStorageDao, "get_by_id", classmethod(fake_storage_missing))
    with pytest.raises(ValueError, match="不存在"):
        await service_module.UnidataBatchJobService.create_job(
            captured["db"], "zhangsan", _create_model(channel="sftp", storage_config_id="999")
        )


@pytest.mark.asyncio
async def test_create_job_rejects_duplicate_rendered_file_names(monkeypatch):
    """文件名模板产生重名实例时拒绝（防产物互相覆盖）。"""
    captured = _patch_common(monkeypatch)
    with pytest.raises(ValueError, match="重名"):
        await service_module.UnidataBatchJobService.create_job(
            captured["db"], "zhangsan", _create_model(file_name_tpl="fixed")
        )


@pytest.mark.asyncio
async def test_create_job_rejects_missing_variable_in_sql(monkeypatch):
    """SQL 引用了未定义变量时创建即失败。"""
    captured = _patch_common(monkeypatch)
    model = _create_model(templates=[{"name": "销售", "sql": "SELECT ${unknown} FROM t"}])
    with pytest.raises(ValueError, match="未定义变量"):
        await service_module.UnidataBatchJobService.create_job(captured["db"], "zhangsan", model)


def test_preview_count():
    """预览：总数 = 模板数 × 组合数；超上限报错。"""
    model = UnidataBatchJobPreviewModel(
        template_count=6,
        variables=[
            {"name": "mid", "kind": "list", "values": ["A", "B"]},
            {"name": "month", "kind": "date", "start": "2025-01", "end": "2025-12", "step": 1, "unit": "month"},
        ],
    )
    data = service_module.UnidataBatchJobService.preview_count(model)
    assert data == {"totalItems": 144, "perVariable": {"mid": 2, "month": 12}}
