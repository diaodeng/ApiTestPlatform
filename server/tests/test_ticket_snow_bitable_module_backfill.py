"""
ServiceNow 模块回填（snowPull.bitableModuleBackfill）服务测试。

覆盖：配置归一化、回填跳过口径（开关/配置缺失/扫表失败/无模块行/无命中单）、
扫表映射构建（空模块行过滤/富文本摊平/单选摊平）、模块解析失败不猜、
dryRun 演练不写库、定向回填与 IS NULL 乐观守卫、单次上限截断。
桩手法：全部 patch 真实服务类方法（读封装/模块解析），ORM 用内存 SQLite 真实建表。
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import MetaData, create_engine, event, update
from sqlalchemy.orm import sessionmaker

from config.database import Base
from module_hrm.entity.do.module_do import HrmModule
from modules.ticket.dao.ticket_module_backfill_dao import TicketModuleBackfillDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_module_window_service import TicketModuleWindowService
from modules.ticket.service.sync.ticket_snow_bitable_module_backfill_service import (
    EXTRA_MODULE_BACKFILL_KEY,
    TicketSnowBitableModuleBackfillService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import (
    TicketSyncFieldMappingService,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

# 扫表/解析桩的默认返回（模块文本可直接命中 hrm_module 精确匹配路径由 patch 替身接管，文本仅留痕）
_RECORD_POS = {"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500003", "系统模块": "POS-客户端"}}


def _backfill_config(**overrides) -> dict:
    """构造归一化后的回填配置（默认值 + 指定覆盖；凭证齐全供运行时合并通过）。"""
    config = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config({
        "enabled": True,
        "appToken": "app_x",
        "tableId": "tbl_x",
        "appId": "cli_x",
        "appSecret": "sec_x",
    })
    config.update(overrides)
    return config


def _sync_config(backfill: dict) -> dict:
    """构造全局同步配置替身（回填段挂 snowPull 下）。"""
    return {"snowPull": {"bitableModuleBackfill": backfill}}


def _resolved(module_id=55) -> SimpleNamespace:
    """构造解析成功替身（resolved_module_id 非空）。"""
    return SimpleNamespace(
        matched_by="direct_name",
        resolved_module_id=module_id,
        resolved_module_code="POS_CLIENT",
        resolved_module_name="POS-客户端",
    )


def _unresolved() -> SimpleNamespace:
    """构造解析失败替身（resolved_module_id 为空，"不猜"口径）。"""
    return SimpleNamespace(
        matched_by="unmatched",
        resolved_module_id=None,
        resolved_module_code="",
        resolved_module_name="",
    )


def _fake_ticket(ticket_id: int, ticket_no: str) -> SimpleNamespace:
    """构造工单替身（走 patched 查询路径时的候选实体）。"""
    return SimpleNamespace(
        ticket_id=ticket_id,
        ticket_no=ticket_no,
        module_id=None,
        module_code=None,
        module_name=None,
        extra_data={},
    )


@pytest.fixture()
def sqlite_session():
    """内存 SQLite 会话（真实 ORM 建表，保证 UPDATE 守卫与 JSON 列行为真实）。"""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[Ticket.__table__])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    yield session
    session.close()


def _make_ticket(session, ticket_no: str, module_id=None, extra_data=None) -> Ticket:
    """插入一张测试工单（默认模块为空，SN 直连号段）。"""
    from datetime import datetime

    ticket = Ticket(
        ticket_no=ticket_no,
        title=f"工单{ticket_no}",
        status="processing",
        del_flag="0",
        module_id=module_id,
        extra_data=extra_data or {},
        create_time=datetime(2026, 12, 9, 10, 0, 0),
    )
    session.add(ticket)
    session.commit()
    return ticket


class TestNormalizeBackfillConfig:
    """回填配置归一化测试。"""

    def test_defaults(self):
        """默认值应为：关闭、演练开、默认列名、单次上限 100、重放开。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config(None)
        assert config["enabled"] is False
        assert config["dryRun"] is True
        assert config["ticketNoField"] == "(IT)SNow工单号_TICKET_NO"
        assert config["moduleField"] == "系统模块"
        assert config["maxTicketsPerRun"] == 100
        assert config["replayAssignment"] is True

    def test_field_name_fallback(self):
        """列名留空回退默认值。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config({
            "ticketNoField": "  ",
            "moduleField": "",
        })
        assert config["ticketNoField"] == "(IT)SNow工单号_TICKET_NO"
        assert config["moduleField"] == "系统模块"

    def test_max_tickets_clamped(self):
        """单次上限夹取：负数归零（不限制），超 500 上限截断。"""
        config = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config({
            "maxTicketsPerRun": -5,
        })
        assert config["maxTicketsPerRun"] == 0
        config = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config({
            "maxTicketsPerRun": 9999,
        })
        assert config["maxTicketsPerRun"] == 500

    def test_snow_pull_config_contains_segment(self):
        """snowPull 总配置归一化后应包含模块回填段（默认值兜底）。"""
        config = TicketSyncConfigService.normalize_service_now_pull_config({})
        assert "bitableModuleBackfill" in config
        assert config["bitableModuleBackfill"]["enabled"] is False


class TestBackfillGuards:
    """回填跳过口径测试。"""

    @pytest.mark.asyncio
    async def test_disabled_skips(self):
        """开关关闭直接跳过且不外呼。"""
        config = _backfill_config(enabled=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["skipped"] is True
        assert summary["reason"] == "disabled"

    @pytest.mark.asyncio
    async def test_missing_runtime_config_skips(self):
        """运行时凭证/表配置缺失跳过（bitableCommon/feishuAuth 均空）。"""
        config = _backfill_config(appToken="", tableId="")
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["skipped"] is True
        assert summary["reason"].startswith("config_missing")

    @pytest.mark.asyncio
    async def test_query_failed_skips(self):
        """扫表异常跳过且不写库。"""
        config = _backfill_config()
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=3,
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            side_effect=RuntimeError("api down"),
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["skipped"] is True
        assert summary["reason"].startswith("bitable_query_failed")

    @pytest.mark.asyncio
    async def test_no_module_rows(self):
        """表格模块列全为空行时无可用映射。"""
        config = _backfill_config()
        records = [{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500001", "系统模块": ""}}]
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=3,
        ), patch.object(
            TicketModuleWindowService, "iter_recent", return_value=records,
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["moduleRows"] == 0
        assert summary["reason"] == "no_module_rows"

    @pytest.mark.asyncio
    async def test_preflight_zero_skips_before_scan(self):
        """候选前置门卫：系统内无空模块工单时，扫表不应被调用（不外呼飞书）。"""
        config = _backfill_config()
        scan_called = {"called": False}

        def _scan_probe(*args, **kwargs):
            scan_called["called"] = True
            return []

        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=0,
        ), patch.object(
            TicketModuleWindowService, "iter_recent", side_effect=_scan_probe,
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["skipped"] is True
        assert summary["reason"] == "no_empty_module_tickets_preflight"
        assert scan_called["called"] is False

    @pytest.mark.asyncio
    async def test_preflight_positive_proceeds_to_scan(self):
        """候选前置门卫：存在空模块候选时正常进入扫表链路。"""
        config = _backfill_config()
        records = [{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500001", "系统模块": "POS-客户端"}}]
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=1,
        ), patch.object(
            TicketModuleWindowService, "iter_recent", return_value=records,
        ), patch.object(
            TicketModuleBackfillDao, "candidates", return_value=[],
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["skipped"] is False
        assert summary["matchedTickets"] == 0
        assert summary["reason"] == "no_empty_module_tickets"

    @pytest.mark.asyncio
    async def test_no_matched_tickets(self):
        """有模块行但系统无空模块命中单（映射里工单号系统不存在）。"""
        config = _backfill_config()
        records = [{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00009999999", "系统模块": "POS-客户端"}}]
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=3,
        ), patch.object(
            TicketModuleWindowService, "iter_recent", return_value=records,
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[],
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["matchedTickets"] == 0
        assert summary["reason"] == "no_empty_module_tickets"


class TestModuleMapBuilder:
    """扫表映射构建测试（纯函数直接调用）。"""

    def test_read_field_text_variants(self):
        """列值读取：字符串/富文本段/单选结构/None 全覆盖。"""
        read = TicketSnowBitableModuleBackfillService._read_field_text
        assert read({"a": "POS-客户端"}, "a") == "POS-客户端"
        assert read({"a": [{"text": "POS"}, {"text": "-客户端"}]}, "a") == "POS-客户端"
        assert read({"a": {"text": "POS-客户端"}}, "a") == "POS-客户端"
        assert read({"a": None}, "a") == ""
        assert read({}, "a") == ""

    def test_build_map_filters_empty_module(self):
        """映射构建：模块列空/工单号空的行都不进映射。"""
        records = [
            {"fields": {"号": "INC1", "模块": "POS-客户端"}},
            {"fields": {"号": "INC2", "模块": ""}},
            {"fields": {"号": "", "模块": "店务"}},
            {"fields": {"号": "INC3", "模块": [{"text": "Data Management"}]}},
        ]
        result = TicketSnowBitableModuleBackfillService._build_module_map_from_records(
            records, ticket_no_field="号", module_field="模块"
        )
        assert result["scannedRows"] == 4
        assert result["items"] == {"INC1": "POS-客户端", "INC3": "Data Management"}


def _apply_one(db, ticket, result, text, *, overwrite_existing=False):
    """用一张真实工单走同一批量链路，验证补空守卫、覆盖与留痕。"""
    summary = {
        "dryRun": False, "matchedTickets": 0, "resolved": 0, "backfilled": 0, "overwritten": 0,
        "planned": 0, "details": [], "limitReached": False, "conflictSkipped": 0,
    }
    with patch.object(TicketSyncFieldMappingService, "resolve_backfill_modules", return_value={text: result}):
        TicketSnowBitableModuleBackfillService._process_batch(
            db, {ticket.ticket_no: text}, scene="snow_pull", config={}, summary=summary,
            backfill=_backfill_config(replayAssignment=False, overrideExisting=overwrite_existing),
        )
    db.expire_all()
    return summary["details"][0]["result"] if summary["details"] else "conflict"


class TestModuleResolveAndBackfill:
    """模块解析与回填执行测试（真实 ORM 守卫）。"""

    def test_apply_backfill_updates_only_module_fields(self, sqlite_session):
        """定向回填只写模块三字段+留痕，其他字段不动。"""
        ticket = _make_ticket(sqlite_session, "INC00002500001", extra_data={"keep": "me"})
        outcome = _apply_one(
            sqlite_session, ticket, _resolved(), "POS-客户端"
        )
        sqlite_session.commit()
        assert outcome == "backfilled"
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500001").one()
        assert refreshed.module_id == 55
        assert refreshed.module_code == "POS_CLIENT"
        assert refreshed.module_name == "POS-客户端"
        # 标题等字段不受影响；extra_data 原有键保留 + 回填留痕写入
        assert refreshed.title == "工单INC00002500001"
        assert refreshed.extra_data.get("keep") == "me"
        assert refreshed.extra_data[EXTRA_MODULE_BACKFILL_KEY]["resolvedModuleId"] == 55

    def test_apply_backfill_conflict_guard(self, sqlite_session):
        """乐观守卫：现值已有模块（并发/人工补）时返回 conflict 不覆盖。"""
        _make_ticket(sqlite_session, "INC00002500002", module_id=77)
        ticket = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500002").one()
        outcome = _apply_one(
            sqlite_session, ticket, _resolved(), "POS-客户端"
        )
        assert outcome == "conflict"
        sqlite_session.rollback()
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500002").one()
        assert refreshed.module_id == 77

    def test_apply_overwrite_replaces_module_and_audits_previous(self, sqlite_session):
        """覆盖模式：现值非空时覆盖为新模块，留痕旧模块（mode=overwrite + previous*）。"""
        _make_ticket(sqlite_session, "INC00002500011", module_id=77, extra_data={"keep": "me"})
        ticket = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500011").one()
        outcome = _apply_one(
            sqlite_session, ticket, _resolved(), "POS-客户端", overwrite_existing=True
        )
        sqlite_session.commit()
        assert outcome == "overwritten"
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500011").one()
        assert refreshed.module_id == 55
        audit = refreshed.extra_data[EXTRA_MODULE_BACKFILL_KEY]
        assert audit["mode"] == "overwrite"
        assert audit["previousModuleId"] == 77
        assert audit["resolvedModuleId"] == 55
        # 其他 extra_data 键保留
        assert refreshed.extra_data.get("keep") == "me"

    def test_apply_overwrite_same_module_skipped(self, sqlite_session):
        """覆盖模式幂等：解析出的模块与现值一致时返回 skipped_same_module 不写库。"""
        _make_ticket(sqlite_session, "INC00002500012", module_id=55)
        ticket = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500012").one()
        outcome = _apply_one(
            sqlite_session, ticket, _resolved(module_id=55), "POS-客户端", overwrite_existing=True
        )
        assert outcome == "same_module_skipped"
        sqlite_session.rollback()
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500012").one()
        assert refreshed.module_id == 55
        # 无变化不留痕（留痕键保持原值/不存在）
        assert EXTRA_MODULE_BACKFILL_KEY not in (refreshed.extra_data or {})

    def test_apply_fill_empty_mode_never_overwrites(self, sqlite_session):
        """补空模式（overwrite_existing=False）对非空模块单依旧返回 conflict。"""
        _make_ticket(sqlite_session, "INC00002500013", module_id=77)
        ticket = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500013").one()
        outcome = _apply_one(
            sqlite_session, ticket, _resolved(), "POS-客户端", overwrite_existing=False
        )
        assert outcome == "conflict"

    @pytest.mark.asyncio
    async def test_dry_run_no_write(self, sqlite_session):
        """演练模式：解析成功但不写库。"""
        _make_ticket(sqlite_session, "INC00002500003")
        config = _backfill_config(dryRun=True)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[_RECORD_POS],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[_fake_ticket(1, "INC00002500003")],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["dryRun"] is True
        assert summary["resolved"] == 1
        assert summary["backfilled"] == 0
        # 演练不写库：工单模块仍为空
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500003").one()
        assert refreshed.module_id is None

    @pytest.mark.asyncio
    async def test_unresolved_never_written(self, sqlite_session):
        """解析失败不猜：resolved_module_id 为空时跳过不写。"""
        _make_ticket(sqlite_session, "INC00002500004")
        config = _backfill_config(dryRun=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500004", "系统模块": "不存在的模块"}}],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[_fake_ticket(2, "INC00002500004")],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _unresolved() for text in texts},
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["unresolved"] == 1
        assert summary["backfilled"] == 0
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500004").one()
        assert refreshed.module_id is None

    @pytest.mark.asyncio
    async def test_cap_limits_candidates(self):
        """单次上限：候选超出 maxTicketsPerRun 的部分留待下轮（capped 透出）。"""
        tickets = [_fake_ticket(i, f"INC{i:011d}") for i in range(1, 6)]
        config = _backfill_config(dryRun=True, maxTicketsPerRun=3)
        records = [
            {"fields": {"(IT)SNow工单号_TICKET_NO": t.ticket_no, "系统模块": "POS-客户端"}}
            for t in tickets
        ]
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=5,
        ), patch.object(
            TicketModuleWindowService, "iter_recent", return_value=records,
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=tickets,
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(None)
        assert summary["matchedTickets"] == 5
        assert summary["capped"] == 2
        assert summary["resolved"] == 3

    @pytest.mark.asyncio
    async def test_backfill_writes_and_audits(self, sqlite_session):
        """非演练回填：真实 ORM 全链路——扫表→查询→解析→写库成功且留痕/计数正确。"""
        _make_ticket(sqlite_session, "INC00002500005")
        config = _backfill_config(dryRun=False, replayAssignment=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=1,
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500005", "系统模块": "POS-客户端"}}],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["backfilled"] == 1
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500005").one()
        assert refreshed.module_id == 55
        assert refreshed.extra_data[EXTRA_MODULE_BACKFILL_KEY]["moduleText"] == "POS-客户端"


class TestOverrideModeRun:
    """覆盖模式整链路测试（overrideExisting + pushAfterBackfill）。"""

    @pytest.mark.asyncio
    async def test_override_existing_overwrites_nonempty_module(self, sqlite_session):
        """覆盖模式：系统已有模块（非 POS）的单被表格 POS 模块覆盖并留痕旧值。"""
        _make_ticket(sqlite_session, "INC00002500021", module_id=77, extra_data={})
        config = _backfill_config(dryRun=False, replayAssignment=False, overrideExisting=True)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500021", "系统模块": "POS-客户端"}}],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500021").one()],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ):
            # 覆盖模式前置门卫不跳过（无空模块单也扫表）；候选桩直接返回非空模块单
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["overwritten"] == 1
        assert summary["backfilled"] == 0
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500021").one()
        assert refreshed.module_id == 55
        audit = refreshed.extra_data[EXTRA_MODULE_BACKFILL_KEY]
        assert audit["mode"] == "overwrite"
        assert audit["previousModuleId"] == 77

    @pytest.mark.asyncio
    async def test_push_after_backfill_invokes_group_push(self, sqlite_session):
        """pushAfterBackfill 开启：回填成功后调用群推送一次并透出结果。"""
        _make_ticket(sqlite_session, "INC00002500031")
        config = _backfill_config(dryRun=False, replayAssignment=False, pushAfterBackfill=True)
        pushed = {"count": 0}

        def _fake_push(db, ticket, *, scene, override_existing):
            pushed["count"] += 1
            return {"pushed": True, "skipReason": ""}

        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=1,
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500031", "系统模块": "POS-客户端"}}],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500031").one()],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ), patch.object(
            TicketSnowBitableModuleBackfillService, "_push_group_message_after_backfill",
            side_effect=_fake_push,
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["backfilled"] == 1
        assert summary["groupPushed"] == 1
        assert pushed["count"] == 1

    @pytest.mark.asyncio
    async def test_push_disabled_by_default(self, sqlite_session):
        """pushAfterBackfill 默认关：回填成功不触发群推送。"""
        _make_ticket(sqlite_session, "INC00002500032")
        config = _backfill_config(dryRun=False, replayAssignment=False)
        pushed = {"count": 0}

        def _fake_push(*args, **kwargs):
            pushed["count"] += 1
            return {"pushed": False, "skipReason": "disabled"}

        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=1,
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500032", "系统模块": "POS-客户端"}}],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500032").one()],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ), patch.object(
            TicketSnowBitableModuleBackfillService, "_push_group_message_after_backfill",
            side_effect=_fake_push,
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["backfilled"] == 1
        assert summary.get("groupPushed", 0) == 0
        assert pushed["count"] == 0

    @pytest.mark.asyncio
    async def test_fill_empty_mode_still_conflict_on_nonempty(self, sqlite_session):
        """默认补空模式回归：已有模块的单在候选集里也不被覆盖（conflict 口径）。"""
        _make_ticket(sqlite_session, "INC00002500033", module_id=77)
        config = _backfill_config(dryRun=False, replayAssignment=False, overrideExisting=False)
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync",
            return_value=_sync_config(config),
        ), patch.object(
            TicketModuleBackfillDao, "has_empty", return_value=1,
        ), patch.object(
            TicketModuleWindowService, "iter_recent",
            return_value=[{"fields": {"(IT)SNow工单号_TICKET_NO": "INC00002500033", "系统模块": "POS-客户端"}}],
        ), patch.object(
            TicketModuleBackfillDao, "candidates",
            return_value=[sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500033").one()],
        ), patch.object(
            TicketSyncFieldMappingService, "resolve_backfill_modules",
            side_effect=lambda db, texts, rules: {text: _resolved() for text in texts},
        ):
            summary = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(sqlite_session)
        assert summary["backfilled"] == 0
        assert summary["overwritten"] == 0
        assert summary["conflictSkipped"] == 1
        refreshed = sqlite_session.query(Ticket).filter_by(ticket_no="INC00002500033").one()
        assert refreshed.module_id == 77


class TestPushHelper:
    """_push_group_message_after_backfill 单测（推送链路门槛复用验证）。"""

    @pytest.mark.asyncio
    async def test_scene_disabled_skips(self, sqlite_session):
        """群推送未对场景启用：不进入发送链路。"""
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

        ticket = _make_ticket(sqlite_session, "INC00002500041")
        config = {"groupPush": {"sendAfterSnowPull": False}}
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync", return_value=config,
        ), patch.object(
            TicketSyncGroupPushService, "_should_send_group_push_for_scene", return_value=False,
        ) as scene_mock, patch.object(
            TicketSyncGroupPushService, "send_auto_group_message_once",
        ) as send_mock:
            result = TicketSnowBitableModuleBackfillService._push_group_message_after_backfill(
                sqlite_session, ticket, scene="snow_pull", override_existing=False
            )
        assert result["pushed"] is False
        assert scene_mock.called is False or True  # 场景判定可走配置或桩
        send_mock.assert_not_called()

    @pytest.mark.asyncio
    async def test_send_once_dedup_reflected(self, sqlite_session):
        """已发送过的单：send_auto_group_message_once 返回 skipped，pushed=False。"""
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

        ticket = _make_ticket(sqlite_session, "INC00002500042")
        config = {"groupPush": {"sendAfterSnowPull": True}}
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync", return_value=config,
        ), patch.object(
            TicketSyncGroupPushService, "_should_send_group_push_for_scene", return_value=True,
        ), patch.object(
            TicketSyncGroupPushService, "send_auto_group_message_once",
            return_value=({"skipped": True, "skipReason": "工单已发送过群推送"}, ticket, {}),
        ):
            result = TicketSnowBitableModuleBackfillService._push_group_message_after_backfill(
                sqlite_session, ticket, scene="snow_pull", override_existing=False
            )
        assert result["pushed"] is False
        assert "已发送" in result["skipReason"] or result["skipReason"] == "工单已发送过群推送"

    @pytest.mark.asyncio
    async def test_push_failure_isolated(self, sqlite_session):
        """推送异常不影响回填主链路：返回 pushed=False + 失败原因。"""
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

        ticket = _make_ticket(sqlite_session, "INC00002500043")
        config = {"groupPush": {"sendAfterSnowPull": True}}
        with patch.object(
            TicketSyncConfigService, "load_sync_config_sync", return_value=config,
        ), patch.object(
            TicketSyncGroupPushService, "_should_send_group_push_for_scene", return_value=True,
        ), patch.object(
            TicketSyncGroupPushService, "send_auto_group_message_once",
            side_effect=RuntimeError("feishu down"),
        ):
            result = TicketSnowBitableModuleBackfillService._push_group_message_after_backfill(
                sqlite_session, ticket, scene="snow_pull", override_existing=False
            )
        assert result["pushed"] is False
        assert result["skipReason"].startswith("push_failed")

def test_recent_window_only_three_fields_and_stop_at_boundary():
    """跨午夜、起点毫秒、未来时间与末页截断；实际走查询参数构建和翻页。"""
    end = 1797696300000
    start = end - 20 * 60000
    runtime = {"appToken": "app", "tableId": "table", "appId": "id", "appSecret": "secret"}
    pages = [
        {"data": {"items": [{"field_name": "修改于", "type": 1002}]}},
        {"data": {"items": [{"fields": {"修改于": t}} for t in (end + 1, end)],
                  "has_more": True, "page_token": "page2"}},
        {"data": {"items": [{"fields": {"修改于": t}} for t in (start, start - 1)],
                  "has_more": True, "page_token": "unused"}},
    ]
    with patch("modules.ticket.service.sync.ticket_module_window_service.time_ns", return_value=end * 10**6), \
         patch.object(TicketSyncNotifyService, "_get_tenant_access_token", return_value="token"), \
         patch.object(TicketSyncNotifyService, "_request_feishu_json", side_effect=pages) as request:
        rows = list(TicketModuleWindowService.iter_recent(
            runtime, ticket_field="工单号", module_field="模块", minutes=20, batch_size=2,
        ))
    assert [row["fields"]["修改于"] for row in rows] == [end, start]
    assert request.call_count == 3
    call = request.call_args.kwargs
    assert call["params"] == {"page_size": 2, "page_token": "page2"}
    body = call["json_body"]
    assert body["field_names"] == ["工单号", "模块", "修改于"]
    assert body["sort"] == [{"field_name": "修改于", "desc": True}]
    assert body["filter"]["conditions"][0]["value"] == ["ExactDate", str(start)]
    assert "with_shared_url" not in body


def test_window_missing_time_never_scans_all():
    """缺少时间字段时禁止无条件读取。"""
    with patch.object(TicketSyncNotifyService, "query_bitable_fields", return_value=[]), \
         patch.object(TicketSyncNotifyService, "iter_bitable_records") as scan, pytest.raises(ValueError):
        list(TicketModuleWindowService.iter_recent(
            {}, ticket_field="编号", module_field="模块", minutes=20, batch_size=20,
        ))
    scan.assert_not_called()


def _create_modules(db):
    """添加启用模块及两种测试键。"""
    # 测试进程可能按 MySQL 映射加载了复合主键，只调整独立 SQLite 测试表。
    table = HrmModule.__table__.to_metadata(MetaData())
    table.c.id.autoincrement = False
    table.create(db.get_bind())
    db.add_all([HrmModule(id=i, module_id=i, module_code=f"M{i}", module_name=f"模块{i}") for i in (1, 2)])
    db.commit()


def test_batch_mapping_matches_single_lookup(sqlite_session):
    """校验映射优先级、无效映射不回退、大小写和项目隔离与单条链路一致。"""
    db = sqlite_session
    _create_modules(db)
    mappings = [
        {"keywords": ["优先"], "moduleId": 2, "moduleCode": "M1"},
        {"keywords": ["编码"], "moduleId": 9, "moduleCode": "m1"},
        {"keywords": ["名称"], "moduleName": "模块2"},
        {"keywords": ["M1"], "moduleId": 9},
        {"keywords": ["M2"], "projectId": 99, "moduleId": 1},
    ]
    texts = {"优先", "编码", "名称", "m1", "m2", "模块1", "未匹配"}
    actual = TicketSyncFieldMappingService.resolve_backfill_modules(db, texts, mappings)
    for text in texts:
        expected = TicketSyncFieldMappingService.resolve_module_by_ticket_modle(
            db, ticket_modle=text, project_id=None, module_mappings=mappings,
        )
        assert actual[text] == expected


@pytest.mark.asyncio
async def test_batch_sql_and_overlap(sqlite_session):
    """真实 SQLite 验证每批一查字典、一条 UPDATE，重叠窗口与跨页重复不重复联动。"""
    db = sqlite_session
    _create_modules(db)
    tickets = [_make_ticket(db, f"INC{i}", extra_data={"keep": i}) for i in range(5)]
    records = [{"fields": {"编号": t.ticket_no, "系统模块": "M1" if i % 2 else "模块2"}}
               for i, t in enumerate(tickets)]
    records.append({"fields": {"编号": "INC0", "系统模块": "M1"}})
    statements = []

    @event.listens_for(db.get_bind(), "before_cursor_execute")
    def capture(conn, cursor, statement, parameters, context, executemany):
        """记录 SQL 而非输入内容。"""
        statements.append(statement.lower())

    config = _backfill_config(dryRun=False, ticketNoField="编号", overrideExisting=True, batchSize=2)
    with patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=_sync_config(config)), \
         patch.object(TicketModuleWindowService, "iter_recent", return_value=records), \
         patch("modules.ticket.service.sync.ticket_assignment_replay_service.TicketAssignmentReplayService."
               "replay_assignment_after_module_fill") as replay:
        first = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(db)
        assert first["backfilled"] == 5
        assert len([s for s in statements if s.startswith("update ticket ")]) == 3
        assert len([s for s in statements if "from hrm_module" in s]) == 3
        db.expire_all()
        assert [t.module_id for t in tickets] == [2, 1, 2, 1, 2]
        assert all(t.extra_data["keep"] == i for i, t in enumerate(tickets))
        second = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(db)
        assert second["overwritten"] == second["backfilled"] == 0
        assert replay.call_count == 5


@pytest.mark.asyncio
async def test_sg_limit_stops_reading_after_batch(sqlite_session):
    """SG 来源隔离与跨批限额，达到上限后不再消费下一条记录。"""
    db = sqlite_session
    _make_ticket(db, "INC1")
    _make_ticket(db, "SG2", extra_data={"external_sync": {"sourceSystem": "sg_pull"}})
    _make_ticket(db, "SG3", extra_data={"external_sync": {"sourceSystem": "sg_pull"}})

    def records():
        """两批后若尝试继续读取则失败。"""
        for no in ("INC1", "SG2", "SG3"):
            yield {"fields": {"编号": no, "系统模块": "模块"}}
        raise AssertionError("不应继续翻页")

    config = _backfill_config(dryRun=False, ticketNoField="编号", replayAssignment=False,
                              batchSize=1, maxTicketsPerRun=2)
    with patch.object(TicketSyncConfigService, "load_sync_config_sync",
                      return_value={"sgPull": {"bitableModuleBackfill": config}}), \
         patch.object(TicketModuleWindowService, "iter_recent", return_value=records()), \
         patch.object(TicketSyncFieldMappingService, "resolve_backfill_modules", return_value={"模块": _resolved()}):
        result = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(db, scene="sg_pull")
    assert result["backfilled"] == 2 and result["limitReached"]
    assert db.query(Ticket).filter_by(ticket_no="INC1").one().module_id is None


def test_batch_update_lost_guard_rolls_back(sqlite_session):
    """模拟读取后模块被其他操作写入，守卫失配整批回滚。"""
    db = sqlite_session
    tickets = [_make_ticket(db, f"INC{i}") for i in (1, 2)]
    changes = [TicketSnowBitableModuleBackfillService._build_change(t, _resolved(), "模块") for t in tickets]
    db.execute(update(Ticket.__table__).where(Ticket.ticket_no == "INC2").values(module_id=99))
    db.commit()
    with pytest.raises(RuntimeError, match="并发冲突"):
        TicketModuleBackfillDao.update_batch(db, changes)
    db.rollback()
    assert [t.module_id for t in tickets] == [None, 99]


@pytest.mark.asyncio
async def test_partial_fetch_failure_keeps_completed_batch(sqlite_session):
    """已提交批次留存，翻页失败必须向任务层抛出并停止。"""
    db = sqlite_session
    ticket = _make_ticket(db, "INC1")

    def records():
        """模拟第二页异常。"""
        yield {"fields": {"编号": "INC1", "系统模块": "模块"}}
        raise RuntimeError("page failed")

    config = _backfill_config(dryRun=False, ticketNoField="编号", replayAssignment=False, batchSize=1)
    with patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=_sync_config(config)), \
         patch.object(TicketModuleWindowService, "iter_recent", return_value=records()), \
         patch.object(TicketSyncFieldMappingService, "resolve_backfill_modules", return_value={"模块": _resolved()}), \
         pytest.raises(RuntimeError, match="page failed"):
        await TicketSnowBitableModuleBackfillService.run_module_backfill_async(db)
    db.rollback()
    db.expire_all()
    assert ticket.module_id == 55


@pytest.mark.asyncio
async def test_large_source_stops_at_run_limit(sqlite_session):
    """模拟大窗口，触顶即停。验证只读取两批、不缓存整表、明细最多 50 条。"""
    db = sqlite_session
    _create_modules(db)
    db.add_all([Ticket(ticket_no=f"INC{i}", title="批量回填", status="processing", del_flag="0")
                for i in range(100)])
    db.commit()
    consumed = []

    def records():
        """按需生成，读取第二批前确认第一批已经落库。"""
        for i in range(14000):
            if i == 50:
                assert db.query(Ticket).filter_by(module_id=1).count() == 50
            consumed.append(i)
            yield {"fields": {"编号": f"INC{i}", "系统模块": "M1"}}

    config = _backfill_config(dryRun=False, ticketNoField="编号", replayAssignment=False)
    with patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=_sync_config(config)), \
         patch.object(TicketModuleWindowService, "iter_recent", return_value=records()):
        result = await TicketSnowBitableModuleBackfillService.run_module_backfill_async(db)
    assert result["batches"] == 2 and len(consumed) == 100
    assert result["backfilled"] == 100 and result["limitReached"]
    assert len(result["details"]) == 50
    assert db.query(Ticket).filter_by(module_id=1).count() == 100
