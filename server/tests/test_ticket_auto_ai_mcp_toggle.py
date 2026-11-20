# -*- coding: utf-8 -*-
"""
自动AI分析 MCP 自助取证开关（aiMcpEnabled/mcp_enabled）链路测试。

覆盖四层：
1. logPullDefaults 配置归一化：缺键默认 False、显式值保留（TicketSyncConfigService）。
2. 自动化快照固化：autoAiEnabled=true 时 aiMcpEnabled 随 runtime_config/automation_snapshot 写入
   （TicketSyncAutomationService）。
3. 触发链路透传：_trigger_auto_ai_analysis 从快照读取 aiMcpEnabled 并构造 mcp_enabled=... 请求
   （TicketLogPullService）。
4. 注入尾注剔除：MCP 未启用时 join_injection_blocks 剔除引用 MCP 工具的指引行
   （TicketDiagConfigPromptService）。
"""

from types import SimpleNamespace

from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import (
    TicketDiagConfigPromptService,
)
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


# --- 1. logPullDefaults 归一化 ---


def test_log_pull_defaults_default_without_mcp_key():
    """存量配置缺 aiMcpEnabled 键时归一化为 False，行为与历史一致。"""
    config = {
        "logPullDefaults": {
            "environment": "prod",
            "autoAiEnabled": True,
            "autoAiAnalysisCondition": {"analysisMode": "always"},
        }
    }
    merged = TicketSyncConfigService.normalize_sync_config(config)
    assert merged["logPullDefaults"]["aiMcpEnabled"] is False


def test_log_pull_defaults_keeps_explicit_mcp_enabled():
    """显式配置 aiMcpEnabled=true 时归一化保留，字符串 '1' 等脏值收敛为布尔。"""
    merged = TicketSyncConfigService.normalize_sync_config(
        {"logPullDefaults": {"aiMcpEnabled": True}}
    )
    assert merged["logPullDefaults"]["aiMcpEnabled"] is True

    merged_dirty = TicketSyncConfigService.normalize_sync_config(
        {"logPullDefaults": {"aiMcpEnabled": "true"}}
    )
    assert merged_dirty["logPullDefaults"]["aiMcpEnabled"] is True

    merged_false = TicketSyncConfigService.normalize_sync_config(
        {"logPullDefaults": {"aiMcpEnabled": 0}}
    )
    assert merged_false["logPullDefaults"]["aiMcpEnabled"] is False


def test_default_sync_config_contains_mcp_key():
    """默认配置包含 aiMcpEnabled 键且为 False。"""
    defaults = TicketSyncConfigService.default_sync_config()
    assert defaults["logPullDefaults"]["aiMcpEnabled"] is False


# --- 3. 触发链路透传（快照 -> 请求模型） ---


def _build_pull_record(automation: dict):
    """构造最小拉取记录对象：command_content._automation 快照 + 关联工单。"""
    return SimpleNamespace(
        id=9001,
        ticket_id=1001,
        command_content={"_automation": automation},
        notify_config=None,
    )


def test_trigger_auto_ai_passes_mcp_enabled_to_request(monkeypatch):
    """快照 aiMcpEnabled=true 时，构造 TicketAiAnalysisRequestModel 携带 mcp_enabled=True。"""
    captured: dict = {}

    class FakeRequestModel:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeResult:
        is_success = True
        message = "ok"
        data = {"taskId": "1"}
        result = SimpleNamespace(task_id=111)

    # 函数内延迟导入真实类：必须 patch 定义模块上的类方法才生效
    import modules.ticket.entity.vo.ticket_vo as ticket_vo_module
    import modules.ticket.service.ai.ticket_ai_analysis_service as ai_service_module

    monkeypatch.setattr(ticket_vo_module, "TicketAiAnalysisRequestModel", FakeRequestModel, raising=False)
    monkeypatch.setattr(
        ai_service_module.TicketAiAnalysisService,
        "create_analysis_task_services",
        lambda db, tid, req, user: FakeResult(),
        raising=False,
    )
    monkeypatch.setattr(
        TicketLogPullService, "ensure_ticket_version_id_from_log", lambda *a, **k: 555, raising=False
    )

    ticket = SimpleNamespace(
        ticket_id=1001,
        affected_version_id=555,
        ticket_no="INC-1001",
        title="t",
    )
    import modules.ticket.dao.ticket_dao as ticket_dao_module

    monkeypatch.setattr(
        ticket_dao_module.TicketDao, "get_ticket_by_id_sync", lambda db, tid: ticket, raising=False
    )
    # check_conditions 内查询最新任务（db=None 不能触库）：无历史任务、无条件跳过
    import modules.ticket.dao.ticket_ai_dao as ticket_ai_dao_module

    monkeypatch.setattr(
        ticket_ai_dao_module.TicketAiDao,
        "get_latest_task_by_ticket_id_sync",
        lambda db, tid: None,
        raising=False,
    )
    # 链路步骤事件与自动化通知均落库（db=None）：测试只关心请求模型透传，旁路掉
    monkeypatch.setattr(
        TicketLogPullService, "_add_ticket_event", lambda *a, **k: None, raising=False
    )
    monkeypatch.setattr(
        TicketLogPullService, "_notify_automation", lambda *a, **k: None, raising=False
    )

    record = _build_pull_record(
        {
            "autoAiEnabled": True,
            "aiMcpEnabled": True,
            "aiAgentCode": "agent-a",
            "aiProviderCode": "provider-b",
        }
    )
    import modules.ticket.dao.ticket_log_pull_dao as pull_dao_module

    monkeypatch.setattr(
        pull_dao_module.TicketLogPullDao,
        "get_record_meta_by_id",
        lambda db, rid: record,
        raising=False,
    )

    result = TicketLogPullService.trigger_auto_ai_analysis(db=None, record_id=9001)
    assert result["status"] == "submitted"
    assert captured.get("mcp_enabled") is True
    assert captured.get("agent_code") == "agent-a"
    assert captured.get("ai_provider_code") == "provider-b"


def test_trigger_auto_ai_defaults_mcp_disabled(monkeypatch):
    """存量快照无 aiMcpEnabled 键时透传 mcp_enabled=False，行为与历史一致。"""
    captured: dict = {}

    class FakeRequestModel:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeResult:
        is_success = True
        message = "ok"
        data = {"taskId": "1"}
        result = SimpleNamespace(task_id=111)

    import modules.ticket.entity.vo.ticket_vo as ticket_vo_module
    import modules.ticket.service.ai.ticket_ai_analysis_service as ai_service_module

    monkeypatch.setattr(ticket_vo_module, "TicketAiAnalysisRequestModel", FakeRequestModel, raising=False)
    monkeypatch.setattr(
        ai_service_module.TicketAiAnalysisService,
        "create_analysis_task_services",
        lambda db, tid, req, user: FakeResult(),
        raising=False,
    )

    ticket = SimpleNamespace(ticket_id=1001, affected_version_id=555, ticket_no="INC-1001", title="t")
    import modules.ticket.dao.ticket_dao as ticket_dao_module

    monkeypatch.setattr(
        ticket_dao_module.TicketDao, "get_ticket_by_id_sync", lambda db, tid: ticket, raising=False
    )
    # check_conditions 内查询最新任务（db=None 不能触库）：无历史任务、无条件跳过
    import modules.ticket.dao.ticket_ai_dao as ticket_ai_dao_module

    monkeypatch.setattr(
        ticket_ai_dao_module.TicketAiDao,
        "get_latest_task_by_ticket_id_sync",
        lambda db, tid: None,
        raising=False,
    )
    # 链路步骤事件与自动化通知均落库（db=None）：测试只关心请求模型透传，旁路掉
    monkeypatch.setattr(
        TicketLogPullService, "_add_ticket_event", lambda *a, **k: None, raising=False
    )
    monkeypatch.setattr(
        TicketLogPullService, "_notify_automation", lambda *a, **k: None, raising=False
    )
    record = _build_pull_record({"autoAiEnabled": True, "aiProviderCode": "provider-b"})
    import modules.ticket.dao.ticket_log_pull_dao as pull_dao_module

    monkeypatch.setattr(
        pull_dao_module.TicketLogPullDao,
        "get_record_meta_by_id",
        lambda db, rid: record,
        raising=False,
    )

    result = TicketLogPullService.trigger_auto_ai_analysis(db=None, record_id=9001)
    assert result["status"] == "submitted"
    assert captured.get("mcp_enabled") is False


def test_trigger_auto_ai_mcp_override_wins(monkeypatch):
    """复用他人记录场景：mcp_enabled_override 传入时覆盖记录快照值。"""
    captured: dict = {}

    class FakeRequestModel:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeResult:
        is_success = True
        message = "ok"
        data = {"taskId": "1"}
        result = SimpleNamespace(task_id=111)

    import modules.ticket.entity.vo.ticket_vo as ticket_vo_module
    import modules.ticket.service.ai.ticket_ai_analysis_service as ai_service_module

    monkeypatch.setattr(ticket_vo_module, "TicketAiAnalysisRequestModel", FakeRequestModel, raising=False)
    monkeypatch.setattr(
        ai_service_module.TicketAiAnalysisService,
        "create_analysis_task_services",
        lambda db, tid, req, user: FakeResult(),
        raising=False,
    )

    ticket = SimpleNamespace(ticket_id=1001, affected_version_id=555, ticket_no="INC-1001", title="t")
    import modules.ticket.dao.ticket_dao as ticket_dao_module

    monkeypatch.setattr(
        ticket_dao_module.TicketDao, "get_ticket_by_id_sync", lambda db, tid: ticket, raising=False
    )
    # check_conditions 内查询最新任务（db=None 不能触库）：无历史任务、无条件跳过
    import modules.ticket.dao.ticket_ai_dao as ticket_ai_dao_module

    monkeypatch.setattr(
        ticket_ai_dao_module.TicketAiDao,
        "get_latest_task_by_ticket_id_sync",
        lambda db, tid: None,
        raising=False,
    )
    # 链路步骤事件与自动化通知均落库（db=None）：测试只关心请求模型透传，旁路掉
    monkeypatch.setattr(
        TicketLogPullService, "_add_ticket_event", lambda *a, **k: None, raising=False
    )
    monkeypatch.setattr(
        TicketLogPullService, "_notify_automation", lambda *a, **k: None, raising=False
    )
    # 记录快照未开启 MCP，场景覆盖强制开启
    record = _build_pull_record({"autoAiEnabled": False, "aiProviderCode": "provider-b"})
    import modules.ticket.dao.ticket_log_pull_dao as pull_dao_module

    monkeypatch.setattr(
        pull_dao_module.TicketLogPullDao,
        "get_record_meta_by_id",
        lambda db, rid: record,
        raising=False,
    )

    result = TicketLogPullService.trigger_auto_ai_analysis(
        db=None, record_id=9001, force_enabled=True, mcp_enabled_override=True
    )
    assert result["status"] == "submitted"
    assert captured.get("mcp_enabled") is True


# --- 4. 注入尾注剔除 ---


def _build_injection_payload() -> dict:
    """构造含 MCP 工具引用尾注的注入段落 dict。"""
    return {
        "configDigest": "digest-1",
        "resourceSection": "### 后端应用\n- paycenter：支付中心",
        "dbDictSection": (
            "- [库] pos_db：POS本地库\n\n"
            "字段明细不内嵌（共 12 个字段，pos_db.order(12)），"
            "需要时通过 get_database_schema 工具按 dbKey/table 查询。\n\n"
            "如需查询业务数据佐证（订单/支付/库存状态等），可先用 list_datastore_sources "
            "查看当前授权的可查询数据库，再用 query_datastore(dbKey=..., sql=...) 执行只读查询。"
        ),
        "knowledgeSection": (
            "- TID跨系统排查链路\n\n"
            "以上为排查经验标题清单，正文不内嵌；需要某条经验的详细内容时，"
            "通过 search_knowledge 工具按关键词检索获取。"
        ),
    }


def test_join_injection_strips_mcp_references_when_disabled():
    """MCP 未启用时剔除引用 MCP 工具的指引行，资源正文保留。"""
    text = TicketDiagConfigPromptService.join_injection_blocks(
        _build_injection_payload(), mcp_enabled=False
    )
    assert "get_database_schema" not in text
    assert "list_datastore_sources" not in text
    assert "query_datastore" not in text
    assert "search_knowledge" not in text
    # 资源/库表事实正文不受影响
    assert "paycenter" in text
    assert "pos_db" in text
    assert "TID跨系统排查链路" in text


def test_join_injection_keeps_references_when_enabled():
    """MCP 启用（默认）时尾注原样保留，与历史行为一致。"""
    text = TicketDiagConfigPromptService.join_injection_blocks(_build_injection_payload())
    assert "get_database_schema" in text
    assert "search_knowledge" in text


def test_strip_references_noop_without_tool_names():
    """不含工具名的段落原样返回（无剪切副作用）。"""
    block = "### 后端应用\n- paycenter：支付中心"
    assert TicketDiagConfigPromptService._strip_mcp_tool_references(block) == block
