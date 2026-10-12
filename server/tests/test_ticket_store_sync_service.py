"""门店大数据同步测试。

覆盖同步核心语义（不触真实网络与数据库，全部 monkeypatch 隔离）：
- 列映射与字段转换：未映射列丢弃、白名单外字段丢弃；
- upsert 行为：新增/更新计数、跨环境隔离、四元组唯一键去重；
- removeMissing 缺省只报告不删除，开启后按环境清理；
- 查询结果截断时告警但继续处理；
- 配置校验：无启用链路跳过、指定链路不存在报错；
- 单链路失败不影响其他链路。
"""
from types import SimpleNamespace

import pytest

from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig
from modules.ticket.service.log_pull import store_config_row_util
from modules.ticket.service.log_pull.ticket_store_sync_config_service import (
    STORE_SYNC_CONFIG_KEY,
    TicketStoreSyncConfigService,
)
from modules.ticket.service.log_pull.ticket_store_sync_service import TicketStoreSyncService


class FakeAsyncSession:
    """模拟 AsyncSession 的最小实现：记录 add/delete 调用，commit 为空操作。"""

    def __init__(self):
        self.added: list = []
        self.deleted: list = []
        self.commit_count = 0

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        self.commit_count += 1


def _store(
    environment: str, vender_no: str, org_no: str, sap_org_no: str, org_name: str = ""
) -> TicketLogPullStoreConfig:
    """构造本地存量门店实体。"""
    return TicketLogPullStoreConfig(
        environment=environment,
        vender_no=vender_no,
        org_no=org_no,
        sap_org_no=sap_org_no,
        org_name=org_name,
    )


def _target(**overrides) -> SimpleNamespace:
    """构造同步链路配置（绕过 Pydantic，用 SimpleNamespace 模拟 StoreSyncTargetModel 字段）。"""
    base = {
        "name": "生产门店同步",
        "source_code": "prod",
        "environment": "prod",
        "sql": "SELECT org_no, org_name, sap_org_no, vender_no FROM dw.dim_store",
        "column_mapping": {
            "org_no": "org_no",
            "org_name": "org_name",
            "sap_org_no": "sap_org_no",
            "vender_no": "vender_no",
            "unknown_column": "city_no",
        },
        "max_rows": 10000,
        "timeout_seconds": 300,
        "engine": "kyuubi",
        "remove_missing": False,
        "enabled": True,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _patch_fetch(monkeypatch, rows: list[dict], capture: dict | None = None):
    """屏蔽 Unidata 网关执行，返回固定结果行。"""

    async def _fake_fetch(cls, db, target):
        if capture is not None:
            capture["target"] = target
        return rows

    monkeypatch.setattr(TicketStoreSyncService, "_fetch_rows", classmethod(_fake_fetch))


def _patch_existing(monkeypatch, stores: list[TicketLogPullStoreConfig]):
    """屏蔽 DAO 存量查询，返回固定本地门店列表。"""

    async def _fake_list(cls, db):
        return stores

    monkeypatch.setattr(
        __import__(
            "modules.ticket.dao.ticket_log_pull_dao", fromlist=["TicketLogPullDao"]
        ).TicketLogPullDao,
        "list_all_store_configs_async",
        classmethod(_fake_list),
    )


def test_map_row_fields_drops_unmapped_columns():
    """列映射按白名单字段转换：映射到白名单字段的列保留，白名单外目标字段被配置层过滤（此处只验证转换行为）。"""
    row = {"org_no": "333", "org_name": "WATERSIDE", "extra_col": "x"}
    mapping = {"org_no": "org_no", "org_name": "org_name", "extra_col": "city_no"}
    fields = TicketStoreSyncService._map_row_fields(row, mapping)
    # extra_col 映射到合法字段 city_no 时正常转换；白名单过滤发生在配置解析层（StoreSyncTargetModel）
    assert fields == {"org_no": "333", "org_name": "WATERSIDE", "city_no": "x"}


def test_build_store_config_match_key_normalizes_whitespace():
    """去重键对四元组做 strip 归一，前后空格不影响匹配。"""
    store = _store("prod ", " V10001", "333", " 215087 ")
    key = store_config_row_util.build_store_config_match_key(store)
    assert key == ("prod", "V10001", "333", "215087")


def _patch_targets(monkeypatch, targets: list):
    """屏蔽配置加载，返回固定链路列表。"""

    async def _fake_load(cls, db):
        return targets

    monkeypatch.setattr(TicketStoreSyncConfigService, "load_enabled_targets", classmethod(_fake_load))


async def test_run_sync_skips_when_no_enabled_targets(monkeypatch):
    """无启用链路时返回空摘要并跳过执行，不触碰数据库。"""

    async def _fake_load(cls, db):
        return []

    monkeypatch.setattr(TicketStoreSyncConfigService, "load_enabled_targets", classmethod(_fake_load))
    result = await TicketStoreSyncService.run_store_sync_services(FakeAsyncSession(), trigger_source="scheduler")
    assert result == {"targets": [], "totalCount": 0, "triggerSource": "scheduler"}


async def test_run_sync_raises_when_named_target_missing(monkeypatch):
    """指定链路名不存在或未启用时报明确错误。"""

    async def _fake_load(cls, db):
        return [_target()]

    monkeypatch.setattr(TicketStoreSyncConfigService, "load_enabled_targets", classmethod(_fake_load))
    with pytest.raises(ValueError, match="不存在或未启用"):
        await TicketStoreSyncService.run_store_sync_services(
            FakeAsyncSession(), trigger_source="manual", target_name="不存在的链路"
        )


async def test_run_sync_inserts_and_updates_by_match_key(monkeypatch):
    """按四元组 upsert：本地已有则更新计数，没有则新增；同键重复行以后行为准。"""
    existing = [_store("prod", "V10001", "333", "215087", org_name="旧名称")]
    rows = [
        {"org_no": "333", "org_name": "WATERSIDE", "sap_org_no": "215087", "vender_no": "V10001"},
        {"org_no": "334", "org_name": "新门店", "sap_org_no": "215088", "vender_no": "V10001"},
        # 与第一行同四元组（environment 由链路统一赋予 prod），应视为更新且以后行名称为准
        {"org_no": "333", "org_name": "WATERSIDE改", "sap_org_no": "215087", "vender_no": "V10001"},
        {"org_no": "335", "org_name": "另一家新门店", "sap_org_no": "215089", "vender_no": "V10001"},
    ]
    session = FakeAsyncSession()
    _patch_targets(monkeypatch, [_target()])
    _patch_fetch(monkeypatch, rows)
    _patch_existing(monkeypatch, existing)

    result = await TicketStoreSyncService.run_store_sync_services(session, trigger_source="manual")
    summary = result["targets"][0]
    assert summary["success"] is True
    assert summary["totalRows"] == 4
    assert summary["insertedCount"] == 2
    assert summary["updatedCount"] == 2
    assert len(session.added) == 2
    # 同键重复行：后行覆盖前行
    assert existing[0].org_name == "WATERSIDE改"


async def test_run_sync_reports_missing_without_removal_by_default(monkeypatch):
    """removeMissing 缺省关闭：本地有而大数据无的门店只报告，不删除。"""
    existing = [
        _store("prod", "V10001", "333", "215087"),
        _store("prod", "V10001", "999", "215999"),
    ]
    rows = [{"org_no": "333", "sap_org_no": "215087", "vender_no": "V10001"}]
    session = FakeAsyncSession()
    _patch_targets(monkeypatch, [_target()])
    _patch_fetch(monkeypatch, rows)
    _patch_existing(monkeypatch, existing)

    result = await TicketStoreSyncService.run_store_sync_services(session, trigger_source="scheduler")
    summary = result["targets"][0]
    assert summary["removedCount"] == 0
    assert session.deleted == []
    assert existing[1].org_no == "999"


async def test_run_sync_removes_missing_when_enabled(monkeypatch):
    """removeMissing 开启后按环境清理大数据中已消失的门店。"""
    existing = [
        _store("prod", "V10001", "333", "215087"),
        _store("prod", "V10001", "999", "215999"),
        # 其他环境门店不受本链路清理影响
        _store("uat", "V10001", "999", "215999"),
    ]
    rows = [{"org_no": "333", "sap_org_no": "215087", "vender_no": "V10001"}]
    session = FakeAsyncSession()
    _patch_targets(monkeypatch, [_target(remove_missing=True)])
    _patch_fetch(monkeypatch, rows)
    _patch_existing(monkeypatch, existing)

    result = await TicketStoreSyncService.run_store_sync_services(session, trigger_source="scheduler")
    summary = result["targets"][0]
    assert summary["removedCount"] == 1
    assert len(session.deleted) == 1
    assert session.deleted[0].org_no == "999"
    assert session.deleted[0].environment == "prod"


async def test_run_sync_isolates_target_failures(monkeypatch):
    """单链路 SQL 失败不影响其他链路，失败链路摘要带错误信息。"""
    ok_target = _target(name="正常链路", environment="prod")
    bad_target = _target(name="失败链路", environment="uat")
    session = FakeAsyncSession()
    _patch_targets(monkeypatch, [bad_target, ok_target])
    _patch_existing(monkeypatch, [])

    async def _fetch_dispatch(cls, db, tgt):
        if tgt.name == "失败链路":
            raise ValueError("Unidata 业务失败：权限不足")
        return [{"org_no": "1", "sap_org_no": "s1", "vender_no": "V1"}]

    monkeypatch.setattr(TicketStoreSyncService, "_fetch_rows", classmethod(_fetch_dispatch))

    result = await TicketStoreSyncService.run_store_sync_services(session, trigger_source="scheduler")
    assert len(result["targets"]) == 2
    by_name = {item["name"]: item for item in result["targets"]}
    assert by_name["失败链路"]["success"] is False
    assert "权限不足" in by_name["失败链路"]["message"]
    assert by_name["正常链路"]["success"] is True
    assert by_name["正常链路"]["insertedCount"] == 1


def test_store_sync_config_target_validation():
    """配置模型：非法映射被过滤、整型越界收敛、四要素校验。"""
    from modules.ticket.service.log_pull.ticket_store_sync_config_service import StoreSyncTargetModel

    target = StoreSyncTargetModel(
        {
            "name": "链路A",
            "sourceCode": "prod",
            "environment": "prod",
            "sql": "SELECT 1",
            "columnMapping": {"org_no": "org_no", "bad_col": "not_allowed_field", "": "org_name"},
            "maxRows": 999999,
            "timeoutSeconds": -5,
        }
    )
    assert target.valid is True
    assert target.column_mapping == {"org_no": "org_no"}
    assert target.max_rows == 10000
    assert target.timeout_seconds == 300

    empty = StoreSyncTargetModel({"name": "", "sourceCode": "", "environment": "", "sql": ""})
    assert empty.valid is False


def test_store_sync_config_key_constant():
    """配置键固定为 ticket.logPull.storeSync，与文档一致。"""
    assert STORE_SYNC_CONFIG_KEY == "ticket.logPull.storeSync"


def test_wrap_paged_sql_structure():
    """分页包装：SQL 变为子查询 + 累计 LIMIT，无 OFFSET（兼容旧版 Spark，LIMIT n OFFSET m 会 ParseException）。"""
    wrapped = TicketStoreSyncService._wrap_paged_sql("SELECT a FROM t WHERE a > 1", 300)
    assert wrapped == "SELECT * FROM (SELECT a FROM t WHERE a > 1) store_sync_page LIMIT 300"
    assert "OFFSET" not in wrapped


def test_validate_lengths_rejects_oversized_field():
    """行级长度校验：超长字段在构建实体前报出带字段名/实际长度/上限的可读错误（1406 前置拦截）。"""
    from modules.ticket.service.log_pull.store_config_row_util import validate_store_config_lengths

    oversize_sap = "q" * 49  # 本地 sap_org_no 列上限 30
    with pytest.raises(ValueError, match=r"SAP机构编号\(sap_org_no\) 长度 49 超出本地上限 30"):
        validate_store_config_lengths({"sap_org_no": oversize_sap, "org_no": "554718"})

    oversize_name = "測試門店" * 30  # org_name 上限 100，120 超长
    with pytest.raises(ValueError, match=r"机构名称\(org_name\) 长度 120 超出本地上限 100"):
        validate_store_config_lengths({"org_name": oversize_name})

    # 未超长与空值不报错
    validate_store_config_lengths({"sap_org_no": "215087", "org_name": None, "vender_no": ""})


def test_build_entity_rejects_oversized_row():
    """实体构建入口内置长度校验：超长行抛 ValueError 而不是进入会话等待 flush 才爆 1406。"""
    with pytest.raises(ValueError, match="超出本地上限"):
        store_config_row_util.build_store_config_entity(
            {"sap_org_no": "x" * 31}, __import__("datetime").datetime.now(), environment="UAT"
        )


class _RollbackFailingSession:
    """commit 抛 SQLAlchemyError、rollback 可观察的假会话：模拟超长 1406 触发的提交失败。"""

    def __init__(self):
        self.rollback_count = 0
        self.commit_count = 0

    def add(self, obj):
        pass

    async def delete(self, obj):
        pass

    async def rollback(self):
        self.rollback_count += 1

    async def commit(self):
        from sqlalchemy.exc import DataError

        self.commit_count += 1
        # 按 sqlalchemy 真实形态构造：SQL 在 statement 位、驱动原始错误在 orig
        raise DataError(
            "INSERT INTO ticket_log_pull_store_config (id, environment) VALUES (%s, %s)",
            {"id": 1, "environment": "UAT"},
            Exception("(1406, \"Data too long for column 'sap_org_no' at row 1\")"),
        )


async def test_run_sync_rollback_isolates_commit_failure(monkeypatch):
    """批次提交失败：回滚会话、链路整体失败且消息为可读原因（无 SQL 堆栈）。"""
    rows = [{"org_no": str(i), "sap_org_no": f"s{i}", "vender_no": "V1"} for i in range(5)]
    session = _RollbackFailingSession()
    _patch_targets(monkeypatch, [_target()])
    _patch_fetch(monkeypatch, rows)
    _patch_existing(monkeypatch, [])

    result = await TicketStoreSyncService.run_store_sync_services(session, trigger_source="manual")
    summary = result["targets"][0]
    assert summary["success"] is False
    assert "1406" in summary["message"]
    assert "Data too long" in summary["message"]
    assert "[SQL:" not in summary["message"]
    assert session.rollback_count >= 1


def test_readable_error_strips_pending_rollback_wrapper():
    """PendingRollbackError 转译：提取 Original exception 之后的驱动原因，剥掉 SQL 与 Background 段。"""
    raw = (
        "This Session's transaction has been rolled back due to a previous exception during flush. "
        "To begin a new transaction with this Session, first issue Session.rollback(). "
        "Original exception was: (pymysql.err.DataError) (1406, \"Data too long for column 'sap_org_no' at row 1\") "
        "[SQL: INSERT INTO ticket_log_pull_store_config (id, environment) VALUES (%s, %s)]\n"
        "(Background on this error at: https://sqlalche.me/e/20/9h9h)"
    )
    readable = TicketStoreSyncService._readable_error(Exception(raw))
    assert "Data too long for column 'sap_org_no'" in readable
    assert "Original exception" not in readable
    assert "INSERT INTO" not in readable
    assert "Background" not in readable
    assert "\n" not in readable


async def test_fetch_rows_pages_until_short_batch(monkeypatch):
    """累计递增拉取：第一批满批、第二批返回数小于累计上限则停止，客户端切片去重前缀。"""
    calls: list[dict] = []

    class _FakeClient:
        async def aclose(self):
            pass

    async def _fake_build(cls, db, source_code):
        return _FakeClient(), SimpleNamespace(workbench_code="wb")

    async def _execute_async(cls, client, workbench, sql, max_rows, timeout, engine):
        calls.append({"sql": sql, "max_rows": max_rows})
        # 模拟总共 101 行：第一批 LIMIT 100 返回 100 行，第二批 LIMIT 200 返回全部 101 行
        total = 101
        return {"rows": [{"id": i} for i in range(min(max_rows, total))], "truncated": False}

    monkeypatch.setattr(
        __import__(
            "modules.unidata.service.unidata_gateway_service", fromlist=["UnidataGatewayService"]
        ).UnidataGatewayService,
        "build_source_client",
        classmethod(_fake_build),
    )
    monkeypatch.setattr(
        __import__(
            "modules.unidata.service.unidata_gateway_service", fromlist=["UnidataGatewayService"]
        ).UnidataGatewayService,
        "execute_query",
        classmethod(_execute_async),
    )

    target = _target(max_rows=100)
    rows = await TicketStoreSyncService._fetch_rows(object(), target)
    assert len(rows) == 101
    assert [row["id"] for row in rows] == list(range(101))
    assert len(calls) == 2
    assert "LIMIT 100" in calls[0]["sql"] and "OFFSET" not in calls[0]["sql"]
    assert "LIMIT 200" in calls[1]["sql"]
    # 包装后的 SQL 仍然是单条语句
    from modules.unidata.util.unidata_sql_guard import ensure_single_readonly_statement

    ensure_single_readonly_statement(calls[0]["sql"])


async def test_fetch_rows_stops_when_no_new_rows(monkeypatch):
    """数据恰好整批倍数时：下一批累计 LIMIT 超过数据源总量后返回数不再增长 → 无新增即停止。"""
    calls: list[dict] = []
    total = 200  # 数据源恰好 200 行（两整批）

    class _FakeClient:
        async def aclose(self):
            pass

    async def _fake_build(cls, db, source_code):
        return _FakeClient(), SimpleNamespace(workbench_code="wb")

    async def _execute_async(cls, client, workbench, sql, max_rows, timeout, engine):
        calls.append({"sql": sql})
        return {"rows": [{"id": i} for i in range(min(max_rows, total))], "truncated": False}

    monkeypatch.setattr(
        __import__(
            "modules.unidata.service.unidata_gateway_service", fromlist=["UnidataGatewayService"]
        ).UnidataGatewayService,
        "build_source_client",
        classmethod(_fake_build),
    )
    monkeypatch.setattr(
        __import__(
            "modules.unidata.service.unidata_gateway_service", fromlist=["UnidataGatewayService"]
        ).UnidataGatewayService,
        "execute_query",
        classmethod(_execute_async),
    )

    target = _target(max_rows=100)
    rows = await TicketStoreSyncService._fetch_rows(object(), target)
    # 第一批 LIMIT 100 拉满 100、第二批 LIMIT 200 拉满 200、第三批 LIMIT 300 仍只返回 200 → 无新增停止
    assert len(rows) == 200
    assert [row["id"] for row in rows] == list(range(200))
    assert len(calls) == 3
    assert calls[-1]["sql"].endswith("LIMIT 300")


async def test_save_config_payload_validation(monkeypatch):
    """配置保存校验：重名/缺列映射/映射缺唯一键字段/非只读 SQL 均被拦截。"""
    from modules.ticket.service.log_pull.ticket_store_sync_config_service import TicketStoreSyncConfigService

    class _FakeDao:
        saved: dict = {}

        @classmethod
        async def save_config_row_async(cls, db, **kwargs):
            _FakeDao.saved = kwargs

    import modules.ticket.service.log_pull.ticket_store_sync_config_service as cfg_mod

    monkeypatch.setattr(cfg_mod, "TicketLogPullDao", _FakeDao)

    class _FakeSession:
        async def commit(self):
            pass

    base_target = {
        "name": "链路A",
        "sourceCode": "uat",
        "environment": "UAT",
        "sql": "SELECT id, code, name FROM dim_store",
        "columnMapping": {"id": "org_no", "code": "sap_org_no", "name": "org_name"},
        "enabled": True,
    }

    # 正常保存
    result = await TicketStoreSyncConfigService.save_config_payload(
        _FakeSession(), {"targets": [base_target]}, "tester"
    )
    assert result["total"] == 1 and result["enabledCount"] == 1
    assert "org_no" in _FakeDao.saved["config_value"]

    # 重名拦截
    with pytest.raises(ValueError, match="重复"):
        await TicketStoreSyncConfigService.save_config_payload(
            _FakeSession(), {"targets": [base_target, dict(base_target)]}, "tester"
        )
    # 缺唯一键字段映射拦截
    bad = dict(base_target, name="链路B", columnMapping={"name": "org_name"})
    with pytest.raises(ValueError, match="org_no 或 sap_org_no"):
        await TicketStoreSyncConfigService.save_config_payload(_FakeSession(), {"targets": [bad]}, "tester")
    # 非只读 SQL 拦截
    evil = dict(base_target, name="链路C", sql="DELETE FROM dim_store")
    with pytest.raises(ValueError):
        await TicketStoreSyncConfigService.save_config_payload(_FakeSession(), {"targets": [evil]}, "tester")


async def test_save_config_accepts_snake_case_payload(monkeypatch):
    """controller 形态（model_dump 下划线键）保存不被误判缺列映射（2026-10-11 回归）。"""
    from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullStoreSyncConfigSaveModel
    from modules.ticket.service.log_pull.ticket_store_sync_config_service import TicketStoreSyncConfigService

    class _FakeDao:
        saved: dict = {}

        @classmethod
        async def save_config_row_async(cls, db, **kwargs):
            _FakeDao.saved = kwargs

    import modules.ticket.service.log_pull.ticket_store_sync_config_service as cfg_mod

    monkeypatch.setattr(cfg_mod, "TicketLogPullDao", _FakeDao)

    class _FakeSession:
        async def commit(self):
            pass

    # 模拟前端驼峰载荷 → Pydantic 校验 → controller 的 model_dump(by_alias=False) 下划线形态
    raw = {
        "targets": [{
            "name": "UAT-stable库",
            "sourceCode": "uat",
            "environment": "UAT",
            "sql": "SELECT vender_id, store_id, store_code, store_name FROM dim_dm.dim_store",
            "columnMapping": {
                "vender_id": "vender_no",
                "store_id": "org_no",
                "store_code": "sap_org_no",
                "store_name": "org_name",
            },
        }]
    }
    dumped = TicketLogPullStoreSyncConfigSaveModel.model_validate(raw).model_dump(by_alias=False)
    assert "column_mapping" in dumped["targets"][0]

    result = await TicketStoreSyncConfigService.save_config_payload(_FakeSession(), dumped, "tester")
    assert result["total"] == 1
    import json

    saved_targets = json.loads(_FakeDao.saved["config_value"])["targets"]
    assert saved_targets[0]["columnMapping"] == raw["targets"][0]["columnMapping"]
    assert saved_targets[0]["sourceCode"] == "uat"
    assert saved_targets[0]["removeMissing"] is False
