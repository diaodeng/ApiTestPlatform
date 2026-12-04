"""飞书统计指令链路单元测试。

覆盖：SQL 变量替换 util、意图 JSON 解析、候选构建、意图未命中回帖、
统计方案分支执行、SQL 片段分支（变量缺失/数据源歧义/待确认落库+确认卡）、
卡片回调 stats_execute 分支（占坑/过期/取消/群不一致）与 DAO 状态迁移
（真实 ORM 内存库）。
"""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.dao.ticket_feishu_stats_pending_dao import (
    PENDING_EXPIRE_MINUTES,
    TicketFeishuStatsPendingDao,
)
from modules.ticket.entity.do.ticket_feishu_stats_pending_do import TicketFeishuStatsPending
from modules.ticket.service.collaboration.ticket_feishu_card_action_service import (
    TicketFeishuCardActionService,
)
from modules.ticket.service.collaboration.ticket_feishu_stats_command_service import (
    INTENT_CONFIDENCE_THRESHOLD,
    TicketFeishuStatsCommandService,
)
from modules.unidata.util.unidata_sql_variables import (
    apply_sql_variables,
    extract_sql_variables,
    normalize_list_value,
    sanitize_scalar_value,
    split_list_values,
)

# ======================================================================
# 变量替换 util
# ======================================================================


def test_extract_sql_variables():
    """提取变量名：去重保序。"""
    assert extract_sql_variables("SELECT * FROM t WHERE dt='${dt}' AND org='${org}' AND x='${dt}'") == ["dt", "org"]
    assert extract_sql_variables("SELECT 1") == []
    assert extract_sql_variables("") == []


def test_apply_sql_variables_replaces_and_reports_missing():
    """替换命中变量、缺失变量保持原样并上报。"""
    sql, missing = apply_sql_variables("SELECT 1 FROM t WHERE dt='${dt}' AND org='${org}'", {"dt": "20261201"})
    assert sql == "SELECT 1 FROM t WHERE dt='20261201' AND org='${org}'"
    assert missing == ["org"]
    # 值为 None 视为缺失
    sql2, missing2 = apply_sql_variables("WHERE a=${a}", {"a": None})
    assert sql2 == "WHERE a=${a}" and missing2 == ["a"]


def test_split_list_values():
    """列表值拆分：中英文分隔符/空白/换行拆项，去空去重保序。"""
    assert split_list_values("30000500035727017921\n30000500035727024080, 30000500035727030241") == [
        "30000500035727017921",
        "30000500035727024080",
        "30000500035727030241",
    ]
    assert split_list_values("a,b,,c") == ["a", "b", "c"]
    # 含引号/括号/注释等结构字符 → 整体拒绝（拆分前守卫，防注入片段原子化绕过）
    assert split_list_values('"a"; "b"') == []
    assert split_list_values("1,2); -- x") == []
    assert split_list_values("") == []
    assert split_list_values(None) == []


def test_sanitize_scalar_value():
    """单值清洗：成对包裹引号剥离、去空白；含 SQL 结构字符返回空串。"""
    assert sanitize_scalar_value(' "20261202" ') == "20261202"
    assert sanitize_scalar_value("'20261201'") == "20261201"
    assert sanitize_scalar_value("2026-12-02") == "2026-12-02"
    assert sanitize_scalar_value('abc" OR "1') == ""
    assert sanitize_scalar_value("a;b--") == ""
    assert sanitize_scalar_value("") == ""
    assert sanitize_scalar_value(None) == ""


def test_normalize_list_value():
    """IN 列表归一化：拆项校验后双引号拼接；脏项整体失败；超限整体失败。"""
    assert normalize_list_value("30000500035727017921\n30000500035727024080") == (
        '"30000500035727017921","30000500035727024080"'
    )
    # 含脏项（引号注入形态）→ 整体空串
    assert normalize_list_value('123, abc" OR "1') == ""
    # 超过 max_items → 整体空串
    assert normalize_list_value("1,2,3", max_items=2) == ""
    assert normalize_list_value("1,2", max_items=2) == '"1","2"'
    assert normalize_list_value("") == ""


# ======================================================================
# 意图解析
# ======================================================================


def test_parse_intent_json_plain_and_fenced():
    """意图 JSON 解析兼容裸 JSON 与 ```json 包裹。"""
    plain = TicketFeishuStatsCommandService._parse_intent_json('{"type":"profile","code":"p1"}')
    assert plain == {"type": "profile", "code": "p1"}
    fenced = TicketFeishuStatsCommandService._parse_intent_json('```json\n{"type":"snippet","snippetId":"9"}\n```')
    assert fenced == {"type": "snippet", "snippetId": "9"}
    assert TicketFeishuStatsCommandService._parse_intent_json("不是JSON") is None
    assert TicketFeishuStatsCommandService._parse_intent_json("[1,2]") is None


def test_extract_source_code():
    """指令尾部数据源显式指定解析。"""
    svc = TicketFeishuStatsCommandService
    assert svc._extract_source_code("统计 门店日活 数据源:doris_main") == "doris_main"
    assert svc._extract_source_code("统计 门店日活 数据源：big_query") == "big_query"
    assert svc._extract_source_code("统计 门店日活") == ""
    assert svc._extract_source_code("") == ""


def test_build_ticket_context_block():
    """工单上下文块：标题/快照/描述截断齐全；空工单与空内容返回空串。"""
    svc = TicketFeishuStatsCommandService
    ticket = SimpleNamespace(
        ticket_id=1,
        title="HKVMS GV 差异",
        description="voucherNumber\n30000500035727017921",
        merchant_name="万宁",
        module_name="优惠券",
    )
    block = svc._build_ticket_context_block(ticket)
    assert "工单标题：HKVMS GV 差异" in block
    assert "商家=万宁" in block
    assert "voucherNumber" in block
    # 描述超长截断
    long_ticket = SimpleNamespace(
        ticket_id=1, title="t", description="x" * (svc.TICKET_CONTEXT_DESC_LIMIT + 100),
        merchant_name="", module_name="",
    )
    long_block = svc._build_ticket_context_block(long_ticket)
    assert "…（已截断）" in long_block
    # 空工单/无标题无描述 → 空串
    assert svc._build_ticket_context_block(None) == ""
    assert svc._build_ticket_context_block(SimpleNamespace(ticket_id=1, title="", description="")) == ""


def test_normalize_intent_variables():
    """变量归一化：列表名按 IN 拼接、标量安全清洗、脏值/空值处理。"""
    svc = TicketFeishuStatsCommandService
    normalized = svc.normalize_intent_variables(
        {
            "voucherNumbers": "30000500035727017921\n30000500035727024080",
            "startDate": '"20261201"',
            "endDate": "20261202",
            "empty": "",
        }
    )
    assert normalized["voucherNumbers"] == '"30000500035727017921","30000500035727024080"'
    assert normalized["startDate"] == "20261201"
    assert normalized["endDate"] == "20261202"
    assert normalized["empty"] == ""
    # 脏值（注入形态）→ 空串（apply_sql_variables 视为已提供但嵌入空值前还有缺失提示链路）
    dirty = svc.normalize_intent_variables({"voucherNumbers": '123, abc" OR "1'})
    assert dirty["voucherNumbers"] == ""


def test_build_intent_candidates():
    """候选构建：方案与片段各自带类型，片段带变量清单。"""
    profiles = [
        {"profileCode": "p1", "profileLabel": "本周故障统计", "enabled": True},
        {"profileCode": "", "profileLabel": "无效", "enabled": True},
    ]
    snippets = [SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="按天", sql_text="WHERE dt='${dt}'")]
    candidates, index = TicketFeishuStatsCommandService.build_intent_candidates(profiles, snippets)
    assert [c["type"] for c in candidates] == ["profile", "snippet"]
    assert index["profile:p1"]["label"] == "本周故障统计"
    assert index["snippet:9"]["variables"] == ["dt"]


# ======================================================================
# 统计指令分支（打桩回帖）
# ======================================================================


def _make_ticket():
    return SimpleNamespace(ticket_id=1001, ticket_no="T1001")


@pytest.fixture()
def reply_capture(monkeypatch):
    """打桩回帖：收集文本回帖与卡片回帖。"""
    texts: list[str] = []
    cards: list[dict] = []

    async def fake_text(cls, sync_config, message_id, content):
        texts.append(content)

    async def fake_card(cls, sync_config, *, message_id, card):
        cards.append(card)

    async def fake_file(cls, sync_config, **kwargs):
        texts.append(kwargs.get("summary") or "")

    monkeypatch.setattr(TicketFeishuStatsCommandService, "_reply_text_async", classmethod(fake_text))
    monkeypatch.setattr(TicketFeishuStatsCommandService, "_reply_card_async", classmethod(fake_card))
    monkeypatch.setattr(TicketFeishuStatsCommandService, "_send_file_async", classmethod(fake_file))
    # 默认片段查询为空（需要片段的用例单独覆盖）
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao

    async def fake_list(cls, db, owner=None):
        return []

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    return texts, cards


def _patch_intent(monkeypatch, intent: dict | None):
    """打桩意图识别结果。"""

    async def fake_intent(cls, db, candidates, instruction):
        return intent

    monkeypatch.setattr(TicketFeishuStatsCommandService, "resolve_intent_async", classmethod(fake_intent))


async def test_stats_no_candidates_replies_hint(monkeypatch, reply_capture):
    """无任何候选（无方案无片段）时回帖引导配置。"""
    texts, _ = reply_capture
    sync_config = {"customStatisticsProfiles": []}
    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config=sync_config, ticket=_make_ticket(),
        instruction="统计本周故障", sender_open_id="ou_u", message_id="m1", thread_id="ot_t",
    )
    assert result["skipped"] == "no_candidates"
    assert texts and "统计目标" in texts[0]


async def test_stats_intent_unmatched_replies_candidates(monkeypatch, reply_capture):
    """意图未命中（低置信/无匹配）回帖候选清单。"""
    texts, _ = reply_capture
    _patch_intent(monkeypatch, {"type": None, "confidence": 0.9})
    sync_config = {
        "customStatisticsProfiles": [{"profileCode": "p1", "profileLabel": "本周故障统计", "enabled": True}],
    }
    monkeypatch.setattr(
        TicketFeishuStatsCommandService, "build_intent_candidates",
        classmethod(lambda cls, profiles, snippets: (
            [{"type": "profile", "code": "p1", "label": "本周故障统计"}],
            {"profile:p1": {"type": "profile", "code": "p1", "label": "本周故障统计"}},
        )),
    )
    # 片段查询返回空（打桩 DAO）
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao

    async def fake_list(cls, db, owner=None):
        return []

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config=sync_config, ticket=_make_ticket(),
        instruction="统计个不存在的", sender_open_id="ou_u", message_id="m2", thread_id="ot_t",
    )
    assert result["skipped"] == "intent_unmatched"
    assert texts and "本周故障统计" in texts[0]


async def test_stats_profile_branch_replies_card(monkeypatch, reply_capture):
    """统计方案分支：执行方案后直接回 2.0 卡片（分组计数表格，不发文件）。"""
    texts, cards = reply_capture
    intent = {"type": "profile", "code": "p1", "confidence": 0.95, "variables": {}}
    _patch_intent(monkeypatch, intent)
    sync_config = {"customStatisticsProfiles": [{"profileCode": "p1", "profileLabel": "本周故障统计", "enabled": True}]}

    # 打桩统计方案执行（返回内存结果对象）
    from modules.ticket.service.stats.ticket_custom_statistics_service import TicketCustomStatisticsService

    fake_result = SimpleNamespace(
        profile_code="p1", profile_label="本周故障统计", start_time="2026-11-24 00:00",
        end_time="2026-12-01 00:00", total_count=42, unmatched_count=2,
        groups=[SimpleNamespace(code="g1", label="POS", count=30), SimpleNamespace(code="g2", label="门店", count=10)],
        executed_at="2026-12-01 18:00:00",
    )

    async def fake_run(cls, db, *, profile):
        assert profile["profileCode"] == "p1"
        return fake_result

    monkeypatch.setattr(TicketCustomStatisticsService, "run_profile_async", classmethod(fake_run))
    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config=sync_config, ticket=_make_ticket(),
        instruction="统计本周故障", sender_open_id="ou_u", message_id="m3", thread_id="ot_t",
    )
    assert result["triggered"] is True and result["totalCount"] == 42
    assert len(cards) == 1
    markdowns = [e.get("content", "") for e in cards[0]["body"]["elements"] if e.get("tag") == "markdown"]
    assert any("| POS | 30 |" in m for m in markdowns)
    assert any("工单总数：42" in m for m in markdowns)


async def test_stats_snippet_branch_creates_pending_and_card(monkeypatch, reply_capture):
    """SQL 片段分支：变量替换 → 落待确认记录 → 回确认卡片。"""
    texts, cards = reply_capture
    intent = {
        "type": "snippet", "snippetId": "9", "confidence": 0.9,
        "variables": {"dt": "20261201"},
    }
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(
        snippet_id=9, snippet_name="门店日活", remark="",
        sql_text="SELECT 1 FROM t WHERE dt='${dt}'",
    )
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao

    async def fake_list(cls, db, owner=None):
        return [snippet]

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    # 单一数据源兜底
    from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService

    async def fake_options(cls, db):
        return [SimpleNamespace(code="doris_main", name="主库", source_type="unidata", use_agent_proxy=False)]

    monkeypatch.setattr(UnidataDatasourceService, "list_enabled_options", classmethod(fake_options))

    async def fake_get_ds(cls, db, source_code):
        return SimpleNamespace(source_type="unidata", source_code=source_code)

    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_ds))

    created: dict = {}

    async def fake_create(cls, db, **kwargs):
        created.update(kwargs)
        return SimpleNamespace(id=555, **{k: v for k, v in kwargs.items() if k != "expire_minutes"})

    monkeypatch.setattr(TicketFeishuStatsPendingDao, "create_pending_async", classmethod(fake_create))

    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计门店日活", sender_open_id="ou_u", message_id="m4", thread_id="ot_t",
    )
    assert result["triggered"] is True and result["sourceCode"] == "doris_main"
    # 待确认记录：SQL 已替换变量
    assert created["sql_text"] == "SELECT 1 FROM t WHERE dt='20261201'"
    assert created["snippet_id"] == "9"
    assert created["variables_json"] == json.dumps({"dt": "20261201"}, ensure_ascii=False)
    # 确认卡：按钮携带 pendingId + op
    assert len(cards) == 1
    buttons = [e for e in cards[0]["body"]["elements"] if e.get("tag") == "button"]
    assert [b["behaviors"][0]["value"]["op"] for b in buttons] == ["confirm", "cancel"]
    assert all(b["behaviors"][0]["value"]["pendingId"] == "555" for b in buttons)


async def test_stats_snippet_missing_variables(monkeypatch, reply_capture):
    """LLM 没填齐变量时回帖缺失提示，不落待确认。"""
    texts, cards = reply_capture
    intent = {"type": "snippet", "snippetId": "9", "confidence": 0.9, "variables": {}}
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="", sql_text="WHERE dt='${dt}'")
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao

    async def fake_list(cls, db, owner=None):
        return [snippet]

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计门店日活", sender_open_id="ou_u", message_id="m5", thread_id="ot_t",
    )
    assert result["skipped"] == "variables_missing" and result["missing"] == ["dt"]
    assert cards == []
    assert texts and "缺少变量值" in texts[0]


async def test_stats_snippet_multiple_sources_require_explicit(monkeypatch, reply_capture):
    """多数据源、无语义无默认源时回帖数据源清单。"""
    texts, cards = reply_capture
    intent = {"type": "snippet", "snippetId": "9", "confidence": 0.9, "variables": {"dt": "1"}}
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="", sql_text="WHERE dt='${dt}'")
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
    from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService

    async def fake_list(cls, db, owner=None):
        return [snippet]

    async def fake_options(cls, db):
        return [
            SimpleNamespace(code="src_a", name="A", source_type="doris", use_agent_proxy=False),
            SimpleNamespace(code="src_b", name="B", source_type="mysql", use_agent_proxy=False),
        ]

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    monkeypatch.setattr(UnidataDatasourceService, "list_enabled_options", classmethod(fake_options))
    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计门店日活", sender_open_id="ou_u", message_id="m6", thread_id="ot_t",
    )
    assert result["skipped"] == "source_ambiguous"
    assert texts and "请在指令中指定" in texts[0] and "数据源:src_a" in texts[0]


async def test_stats_snippet_semantic_source_resolution(monkeypatch, reply_capture):
    """多数据源：统一意图层语义提取的数据源（生产→prod）作为第二级解析命中。"""
    texts, cards = reply_capture
    intent = {
        "type": "snippet", "snippetId": "9", "confidence": 0.9,
        "variables": {"dt": "1"}, "source": "prod",
    }
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="", sql_text="WHERE dt='${dt}'")
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
    from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService

    async def fake_list(cls, db, owner=None):
        return [snippet]

    async def fake_options(cls, db):
        return [
            SimpleNamespace(code="prod", name="PROD大数据", source_type="unidata", use_agent_proxy=True),
            SimpleNamespace(code="loca", name="test", source_type="mysql", use_agent_proxy=False),
        ]

    async def fake_get_ds(cls, db, source_code):
        return SimpleNamespace(source_type="unidata", source_code=source_code)

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    monkeypatch.setattr(UnidataDatasourceService, "list_enabled_options", classmethod(fake_options))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_ds))

    created: dict = {}

    async def fake_create(cls, db, **kwargs):
        created.update(kwargs)
        return SimpleNamespace(id=666, **{k: v for k, v in kwargs.items() if k != "expire_minutes"})

    monkeypatch.setattr(TicketFeishuStatsPendingDao, "create_pending_async", classmethod(fake_create))

    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计生产门店日活", sender_open_id="ou_u", message_id="m7", thread_id="ot_t",
    )
    # LLM 语义提取的 source 命中 prod，不再 source_ambiguous
    assert result["triggered"] is True and result["sourceCode"] == "prod"
    assert created["source_code"] == "prod"


async def test_stats_snippet_default_source_fallback(monkeypatch, reply_capture):
    """多数据源：语义未提及时走 sys_config 默认数据源兜底（第三级）。"""
    texts, cards = reply_capture
    intent = {"type": "snippet", "snippetId": "9", "confidence": 0.9, "variables": {"dt": "1"}}
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="", sql_text="WHERE dt='${dt}'")
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
    from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
    from modules.unidata.service.unidata_stats_command_config_service import UnidataStatsCommandConfigService

    async def fake_list(cls, db, owner=None):
        return [snippet]

    async def fake_options(cls, db):
        return [
            SimpleNamespace(code="prod", name="PROD大数据", source_type="unidata", use_agent_proxy=True),
            SimpleNamespace(code="loca", name="test", source_type="mysql", use_agent_proxy=False),
        ]

    async def fake_get_ds(cls, db, source_code):
        return SimpleNamespace(source_type="unidata", source_code=source_code)

    async def fake_default(cls, db):
        return "prod"

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    monkeypatch.setattr(UnidataDatasourceService, "list_enabled_options", classmethod(fake_options))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_ds))
    monkeypatch.setattr(
        UnidataStatsCommandConfigService, "get_default_source_async", classmethod(fake_default),
    )

    created: dict = {}

    async def fake_create(cls, db, **kwargs):
        created.update(kwargs)
        return SimpleNamespace(id=667, **{k: v for k, v in kwargs.items() if k != "expire_minutes"})

    monkeypatch.setattr(TicketFeishuStatsPendingDao, "create_pending_async", classmethod(fake_create))

    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计门店日活", sender_open_id="ou_u", message_id="m8", thread_id="ot_t",
    )
    # 无语义、无显式语法 → 默认数据源 prod 兜底，不再 source_ambiguous
    assert result["triggered"] is True and result["sourceCode"] == "prod"
    assert created["source_code"] == "prod"


async def test_stats_explicit_source_overrides_semantic(monkeypatch, reply_capture):
    """显式「数据源:xxx」语法优先于语义提取（第一级）。"""
    texts, cards = reply_capture
    intent = {
        "type": "snippet", "snippetId": "9", "confidence": 0.9,
        "variables": {"dt": "1"}, "source": "prod",
    }
    _patch_intent(monkeypatch, intent)
    snippet = SimpleNamespace(snippet_id=9, snippet_name="门店日活", remark="", sql_text="WHERE dt='${dt}'")
    from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
    from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService

    async def fake_list(cls, db, owner=None):
        return [snippet]

    async def fake_get_ds(cls, db, source_code):
        return SimpleNamespace(source_type="unidata", source_code=source_code)

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    monkeypatch.setattr(UnidataDatasourceService, "get_enabled_datasource", classmethod(fake_get_ds))

    created: dict = {}

    async def fake_create(cls, db, **kwargs):
        created.update(kwargs)
        return SimpleNamespace(id=668, **{k: v for k, v in kwargs.items() if k != "expire_minutes"})

    monkeypatch.setattr(TicketFeishuStatsPendingDao, "create_pending_async", classmethod(fake_create))

    result = await TicketFeishuStatsCommandService.handle_stats_command_async(
        None, sync_config={"customStatisticsProfiles": []}, ticket=_make_ticket(),
        instruction="统计门店日活 数据源:loca", sender_open_id="ou_u", message_id="m9", thread_id="ot_t",
    )
    # 显式语法 loca 优先于 LLM 语义 prod
    assert result["triggered"] is True and result["sourceCode"] == "loca"
    assert created["source_code"] == "loca"


def test_intent_confidence_threshold_constant():
    """置信度阈值常量在 0~1 之间，供文档口径对齐。"""
    assert 0 < INTENT_CONFIDENCE_THRESHOLD < 1


# ======================================================================
# DAO 状态迁移 + 卡片回调 stats_execute 分支（真实 ORM 内存库）
# ======================================================================


@pytest.fixture()
def pending_db(monkeypatch):
    """真实 ORM 内存库：建待确认表，并把 DAO 与卡片回调服务的 SessionLocal 打桩到同一内存库。"""

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[TicketFeishuStatsPending.__table__])
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(
        "modules.ticket.dao.ticket_feishu_stats_pending_dao.SessionLocal", session_factory
    )
    monkeypatch.setattr(
        "modules.ticket.service.collaboration.ticket_feishu_card_action_service.SessionLocal", session_factory
    )
    yield session_factory
    engine.dispose()


def _insert_pending(session_factory, **overrides):
    """在内存库插入一条 pending 记录，返回主键。"""
    now = datetime.now()
    with session_factory() as db:
        record = TicketFeishuStatsPending(
            ticket_id=1001, chat_id=overrides.get("chat_id", "oc_chat_1"),
            thread_id="ot_t", message_id="m_cmd", source_code="doris_main",
            sql_text="SELECT 1", variables_json="{}", snippet_id="9", snippet_name="门店日活",
            status=overrides.get("status", "pending"), operator_open_id="ou_u",
            expire_time=overrides.get("expire_time", now + timedelta(minutes=PENDING_EXPIRE_MINUTES)),
            create_time=now, update_time=now,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record.id


def test_confirm_pending_optimistic_occupy(pending_db):
    """占坑确认：pending→confirmed 仅一次成功，重复确认拿不到 pending 态。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory)
    first = TicketFeishuStatsPendingDao.confirm_pending_sync(record_id)
    assert first is not None and first.status == "confirmed"
    second = TicketFeishuStatsPendingDao.confirm_pending_sync(record_id)
    assert second is None or second.status != "confirmed"


def test_cancel_pending_only_from_pending(pending_db):
    """取消只在 pending 态生效。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory)
    cancelled = TicketFeishuStatsPendingDao.cancel_pending_sync(record_id)
    assert cancelled is not None and cancelled.status == "cancelled"
    # 已取消的记录再次取消：状态迁移不命中，返回记录保持 cancelled
    again = TicketFeishuStatsPendingDao.cancel_pending_sync(record_id)
    assert again is None or again.status == "cancelled"


def test_handle_stats_execute_confirm_submits_task(monkeypatch, pending_db):
    """卡片确认回调：占坑成功并提交导数任务（经主循环提交入口）。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory)
    submitted: list[int] = []
    monkeypatch.setattr(
        "modules.ticket.service.collaboration.ticket_feishu_card_action_service.TicketFeishuStatsExecuteService.submit_batch_export_sync",
        classmethod(lambda cls, rid: submitted.append(rid) or {"taskId": str(rid * 10)}),
    )
    _patch_config_for_card(monkeypatch)
    result = TicketFeishuCardActionService.handle_card_action(
        operator_open_id="ou_clicker",
        message_id="om_card",
        chat_id="oc_chat_1",
        action_value={"cardAction": "stats_execute", "pendingId": str(record_id), "op": "confirm"},
        event_id="evt_stats_1",
    )
    assert result["toast"]["type"] == "success"
    assert submitted == [record_id]
    # 记录状态已置 confirmed（任务创建由 submit 打桩，不再直跑 SQL）
    record = TicketFeishuStatsPendingDao.get_pending_sync(record_id)
    assert record.status == "confirmed"


def test_handle_stats_execute_submit_failure_reverts_to_pending(monkeypatch, pending_db):
    """提交失败（如校验不过）：状态回退 pending，允许重新点击确认。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory)

    def fake_submit(cls, rid):
        raise ValueError("目标行数超过当前上限")

    monkeypatch.setattr(
        "modules.ticket.service.collaboration.ticket_feishu_card_action_service.TicketFeishuStatsExecuteService.submit_batch_export_sync",
        classmethod(fake_submit),
    )
    _patch_config_for_card(monkeypatch)
    result = TicketFeishuCardActionService.handle_card_action(
        operator_open_id="ou_clicker",
        message_id="om_card",
        chat_id="oc_chat_1",
        action_value={"cardAction": "stats_execute", "pendingId": str(record_id), "op": "confirm"},
        event_id="evt_stats_5",
    )
    assert result["toast"]["type"] == "error" and "上限" in result["toast"]["content"]
    record = TicketFeishuStatsPendingDao.get_pending_sync(record_id)
    assert record.status == "pending"


def test_handle_stats_execute_chat_mismatch_rejected(monkeypatch, pending_db):
    """确认卡片被转发到其他群执行时拒绝。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory)
    _patch_config_for_card(monkeypatch)
    result = TicketFeishuCardActionService.handle_card_action(
        operator_open_id="ou_clicker",
        message_id="om_card",
        chat_id="oc_other_chat",
        action_value={"cardAction": "stats_execute", "pendingId": str(record_id), "op": "confirm"},
        event_id="evt_stats_2",
    )
    assert result["toast"]["type"] == "error"


def test_handle_stats_execute_expired(monkeypatch, pending_db):
    """过期记录确认被拒并置 expired。"""
    session_factory = pending_db
    record_id = _insert_pending(session_factory, expire_time=datetime.now() - timedelta(minutes=1))
    _patch_config_for_card(monkeypatch)
    result = TicketFeishuCardActionService.handle_card_action(
        operator_open_id="ou_clicker",
        message_id="om_card",
        chat_id="oc_chat_1",
        action_value={"cardAction": "stats_execute", "pendingId": str(record_id), "op": "confirm"},
        event_id="evt_stats_3",
    )
    assert result["toast"]["type"] == "error" and "过期" in result["toast"]["content"]
    record = TicketFeishuStatsPendingDao.get_pending_sync(record_id)
    assert record.status == "expired"


def _patch_config_for_card(monkeypatch):
    """卡片回调共用打桩：配置加载（开关开+群白名单）。"""
    from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

    config = {
        "messageSync": {"cardActionEnabled": True},
        "groupPush": {"appChatIds": ["oc_chat_1"], "priorityRoutes": []},
    }
    monkeypatch.setattr(
        TicketSyncConfigService, "load_sync_config_sync", classmethod(lambda cls, db: config)
    )
