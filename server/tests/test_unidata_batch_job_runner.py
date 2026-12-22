"""导数作业执行协程单元测试：实例隔离、渠道投递与作业收尾（Agent/DB/SFTP 全部打桩）。"""
import json
import zipfile
from types import SimpleNamespace

import pytest

from modules.storage.util.sftp_provider import SftpConfig
from modules.unidata.dao.unidata_batch_job_dao import UnidataBatchJobDao
from modules.unidata.service import unidata_batch_job_runner as runner
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.util.unidata_dialect_util import DATASOURCE_TYPE_UNIDATA_GRID


class _FakeDb:
    async def commit(self):
        return None


class _FakeSession:
    """AsyncSessionLocal 桩：每次请求返回可 commit 的假会话。"""

    async def __aenter__(self):
        return _FakeDb()

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _job(**overrides) -> SimpleNamespace:
    payload = {
        "job_id": 77,
        "job_name": "万宁惠康审计",
        "create_by": "zhangsan",
        "source_code": "prod",
        "engine": "",
        "agent_code": "node-1",
        "channel": "local",
        "storage_config_id": None,
        "remote_dir": "",
        "status": "PENDING",
        "zip_path": "",
    }
    payload.update(overrides)
    return SimpleNamespace(**payload)


def _item(item_id: int, seq: int, mid: str, template: str = "销售") -> SimpleNamespace:
    return SimpleNamespace(
        item_id=item_id,
        seq=seq,
        template_name=template,
        variables_json=json.dumps({"mid": mid, "month": "2025-01"}, ensure_ascii=False),
        sql_text=f"SELECT * FROM t WHERE mid='{mid}'",
        file_name=f"{mid}_{seq:04d}.csv",
        status="PENDING",
    )


def _patch_job_load(monkeypatch, job, items, updates):
    """打桩作业加载与进度推进，updates 收集作业/实例的状态写入序列。"""
    runner._CANCELLED_JOB_IDS.discard(job.job_id)

    async def fake_get_job(cls, db, job_id):
        return job

    async def fake_list_items(cls, db, job_id, statuses=None, keyword="", limit=0):
        return items

    async def fake_update_job(cls, db, job_id, values):
        updates.setdefault("job", []).append(values)
        return True

    async def fake_update_item(cls, db, item_id, values):
        updates.setdefault(item_id, []).append(values)
        return True

    async def fake_counts(cls, db, job_id):
        final = {}
        for item in items:
            states = updates.get(item.item_id, [])
            status = next((s["status"] for s in reversed(states) if "status" in s), item.status)
            final[status] = final.get(status, 0) + 1
        return final

    monkeypatch.setattr(UnidataBatchJobDao, "get_job", classmethod(fake_get_job))
    monkeypatch.setattr(UnidataBatchJobDao, "list_items", classmethod(fake_list_items))
    monkeypatch.setattr(UnidataBatchJobDao, "update_job", classmethod(fake_update_job))
    monkeypatch.setattr(UnidataBatchJobDao, "update_item", classmethod(fake_update_item))
    monkeypatch.setattr(UnidataBatchJobDao, "count_items_by_status", classmethod(fake_counts))
    monkeypatch.setattr(runner, "loop_bound_session_factory", lambda: (lambda: _FakeSession()))


def _patch_grid_source(monkeypatch, fail_mids=()):
    """数据源固定为执行节点代理；返回收集到的查询 SQL 列表，命中 fail_mids 的抛错。"""

    async def fake_enabled_source(cls, db, source_code):
        return SimpleNamespace(source_type=DATASOURCE_TYPE_UNIDATA_GRID, default_engine="kyuubi")

    queries: list[str] = []

    async def fake_execute(
        cls, db, source, requester, sql, max_rows, timeout_seconds, engine, prefer_agent="", job_kind="query"
    ):
        queries.append(sql)
        if any(mid in sql for mid in fail_mids):
            raise RuntimeError("网关超时")
        return {"columns": [{"name": "x"}], "rows": [{"x": 1}]}, {"agent_code": "node-1"}

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_enabled_source))
    monkeypatch.setattr(UnidataGridAgentService, "execute_query", classmethod(fake_execute))
    return queries


@pytest.mark.asyncio
async def test_run_job_local_success_and_zip(monkeypatch, tmp_path):
    """local 渠道：两实例全部成功 -> 作业 COMPLETED，CSV 打包 ZIP，工作目录清理。"""
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    job = _job()
    items = [_item(1, 1, "M01"), _item(2, 2, "M02")]
    updates: dict = {}
    _patch_job_load(monkeypatch, job, items, updates)
    queries = _patch_grid_source(monkeypatch)

    await runner.run_job(job.job_id)

    # 每实例：取列探针 1 次 + 分页 1 次（首批不足 BATCH_SIZE 即结束）
    assert len(queries) == 4
    assert updates["job"][-1]["status"] == "COMPLETED"
    assert updates["job"][-1]["success_items"] == 2
    assert updates[1][-1]["status"] == "SUCCESS"
    zip_path = tmp_path / "job_77.zip"
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path) as archive:
        assert sorted(archive.namelist()) == ["M01_0001.csv", "M02_0002.csv"]
    assert not (tmp_path / "job_77").exists()


@pytest.mark.asyncio
async def test_run_job_item_failure_isolated(monkeypatch, tmp_path):
    """单实例失败不中断作业：M01 网关报错记 FAILED，M02 继续，作业 PARTIAL。"""
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    job = _job()
    items = [_item(1, 1, "M01"), _item(2, 2, "M02")]
    updates: dict = {}
    _patch_job_load(monkeypatch, job, items, updates)
    _patch_grid_source(monkeypatch, fail_mids=("M01",))

    await runner.run_job(job.job_id)

    assert updates[1][-1]["status"] == "FAILED"
    assert "网关超时" in updates[1][-1]["error_message"]
    assert updates[2][-1]["status"] == "SUCCESS"
    assert updates["job"][-1]["status"] == "PARTIAL"
    assert updates["job"][-1]["success_items"] == 1
    # 失败实例半成品已清理，仅 M02 产物入包
    assert not (tmp_path / "job_77" / "M01_0001.csv").exists()
    with zipfile.ZipFile(tmp_path / "job_77.zip") as archive:
        assert archive.namelist() == ["M02_0002.csv"]


@pytest.mark.asyncio
async def test_run_job_sftp_channel_uploads_and_drops_local(monkeypatch, tmp_path):
    """sftp 渠道：remote_dir 渲染 ${var}，上传成功后删本地 CSV，作业不留 ZIP。"""
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    job = _job(channel="sftp", storage_config_id=5, remote_dir="audit/${mid}/2025")
    items = [_item(1, 1, "M01")]
    updates: dict = {}
    _patch_job_load(monkeypatch, job, items, updates)
    _patch_grid_source(monkeypatch)

    async def fake_resolve(cls, db, config_id):
        assert config_id == 5
        return SftpConfig(host="10.0.0.9", username="audit", password="p", base_directory="/data")

    uploads = []
    monkeypatch.setattr(runner.DataStorageService, "resolve_sftp_config_by_id", classmethod(fake_resolve))
    monkeypatch.setattr(runner, "_upload_via_sftp", lambda config, key, path: uploads.append((config.host, key)))

    await runner.run_job(job.job_id)

    assert uploads == [("10.0.0.9", "audit/M01/2025/M01_0001.csv")]
    assert updates[1][-1]["status"] == "SUCCESS"
    assert updates[1][-1]["remote_path"] == "audit/M01/2025/M01_0001.csv"
    # sftp 渠道本地不留文件、不打 ZIP
    assert "zip_path" not in updates["job"][-1]
    assert not (tmp_path / "job_77").exists()


@pytest.mark.asyncio
async def test_run_job_cancel_breaks_at_item_boundary(monkeypatch, tmp_path):
    """取消登记后在实例边界退出：剩余实例保持 PENDING，作业落 CANCELED。"""
    monkeypatch.setattr(runner, "EXPORT_BASE_DIR", tmp_path)
    job = _job()
    items = [_item(1, 1, "M01"), _item(2, 2, "M02")]
    updates: dict = {}
    _patch_job_load(monkeypatch, job, items, updates)
    queries = _patch_grid_source(monkeypatch)
    runner._CANCELLED_JOB_IDS.add(job.job_id)

    await runner.run_job(job.job_id)

    assert updates["job"][-1]["status"] == "CANCELED"
    # 取消在第一个实例边界生效，未发起任何取数
    assert queries == []
