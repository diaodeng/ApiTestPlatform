"""飞书话题 @机器人 统一意图层单元测试。

覆盖：总开关门控、未@机器人、意图识别失败/低置信度回帖候选、help 帮助卡片、
analysis 触发（resume 透传）、stats 委托执行、chat 开关门控（开=自由问答/关=落评论）、
自由问答独立 Provider 配置、logpull 参数准备（日期覆盖/待续析注入/无历史记录提示）、
友好异常文案映射、消息幂等。
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.collaboration.ticket_feishu_command_service import (
    INTENT_CONFIDENCE_THRESHOLD,
    TicketFeishuCommandService,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


@pytest.fixture(autouse=True)
def _clear_caches():
    """每个用例前后清理进程内缓存，避免用例间互相污染。"""
    for cache in (
        TicketFeishuCommandService._handled_message_at,
        TicketFeishuCommandService._thread_last_trigger_at,
        TicketFeishuCommandService._bot_open_id_cache,
    ):
        cache.clear()
    yield
    for cache in (
        TicketFeishuCommandService._handled_message_at,
        TicketFeishuCommandService._thread_last_trigger_at,
        TicketFeishuCommandService._bot_open_id_cache,
    ):
        cache.clear()


def _patch_env(monkeypatch, *, enabled: bool = True, bot_open_id: str = "ou_bot_1", creds: tuple = ("app", "sec")):
    """统一打桩：配置开关 / 机器人 open_id / 飞书凭证与回帖记录。"""
    sent: list[dict] = []

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_resolve_bot_open_id_cached",
        classmethod(lambda cls, sync_config: bot_open_id),
    )
    monkeypatch.setattr(
        TicketSyncNotifyService,
        "resolve_feishu_auth",
        classmethod(lambda cls, config: creds),
    )

    async def fake_reply(cls, **kwargs):
        sent.append(kwargs)
        return {}

    async def fake_card_reply(cls, *args, **kwargs):
        sent.append({"card": kwargs.get("card"), "content": str(kwargs.get("content") or "")})
        return {}

    monkeypatch.setattr(TicketSyncNotifyService, "send_feishu_thread_reply_async", classmethod(fake_reply))
    monkeypatch.setattr(TicketFeishuCommandService, "_reply_command_card_async", classmethod(fake_card_reply))

    config = {
        "messageSync": {
            "aiCommandEnabled": enabled,
            "aiFreeCommandEnabled": False,
            "aiFreeCommandConfig": {"providerCode": "", "modelName": "", "timeoutSec": 60},
        },
        "feishuAuth": {"appId": creds[0], "appSecret": creds[1]},
        "groupPush": {},
    }
    return config, sent


def _patch_intent(monkeypatch, intent: dict | None):
    """替换统一意图识别（intent=None 模拟识别失败且已回帖提示）。"""

    async def fake_resolve(cls, db, sync_config, ticket, instruction, message_id):
        if intent is None:
            # 模拟真实实现：识别失败先回帖友好提示再返回 None
            await cls._reply_command_ack_async(
                sync_config, message_id=message_id, text="⚠️ 指令识别失败：AI 调用超时"
            )
            return None
        return intent

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_resolve_unified_intent_async",
        classmethod(fake_resolve),
    )


def _patch_create(monkeypatch, result):
    """替换 AI 任务创建，记录入参。"""
    captured: dict = {"calls": []}

    async def fake_create(cls, db, ticket_id, request, current_user):
        captured["calls"].append(ticket_id)
        captured["ticket_id"] = ticket_id
        captured["request"] = request
        captured["operator"] = current_user.user.user_name if current_user.user else ""
        return result

    monkeypatch.setattr(
        TicketAiAnalysisService,
        "create_analysis_task_services_async",
        classmethod(fake_create),
    )
    return captured


def _ticket():
    return SimpleNamespace(ticket_id=1001, ticket_no="T1001")


def _ok_result():
    return SimpleNamespace(is_success=True, message="ok")


async def test_disabled_returns_none(monkeypatch):
    """总开关关闭时返回 None，走正常落评论链路。"""
    config, _ = _patch_env(monkeypatch, enabled=False)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="分析下这个工单", mentions=[], sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None


async def test_no_mention_returns_none(monkeypatch):
    """没 @ 机器人（@ 了别人）不触发意图识别。"""
    config, _ = _patch_env(monkeypatch)
    resolve_calls: list = []

    async def fake_resolve(cls, db, sync_config, ticket, instruction, message_id):
        resolve_calls.append(1)
        return {"intent": "analysis", "confidence": 0.9, "resume": False, "instruction": "分析"}

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_resolve_unified_intent_async",
        classmethod(fake_resolve),
    )
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_2 分析一下", mentions=[{"key": "@_user_2", "openId": "ou_other"}],
        sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None
    assert resolve_calls == []


async def test_bot_open_id_unresolved_no_fallback_trigger(monkeypatch):
    """机器人 open_id 解析失败不再降级为任意@触发（2026-12-03 修复 @ 同事误触发）。"""
    config, _ = _patch_env(monkeypatch, bot_open_id="")
    resolve_calls: list = []

    async def fake_resolve(cls, db, sync_config, ticket, instruction, message_id):
        resolve_calls.append(1)
        return {"intent": "analysis", "confidence": 0.9, "resume": False, "instruction": "分析"}

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_resolve_unified_intent_async",
        classmethod(fake_resolve),
    )
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_2 分析一下", mentions=[{"key": "@_user_2", "openId": "ou_other"}],
        sender_open_id="ou_u", message_id="m2", thread_id="ot_t2",
    )
    # 解析失败 → 直接不触发（而不是降级为任意 @ 触发）
    assert result is None
    assert resolve_calls == []


async def test_intent_unresolved_replies_and_falls_back(monkeypatch):
    """意图识别失败（已回帖提示）→ 返回 None，消息按普通评论落库不丢失。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(monkeypatch, None)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 随便说说", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None
    assert any("指令识别失败" in item.get("content", "") for item in sent)


async def test_low_confidence_replies_candidates(monkeypatch):
    """置信度低于阈值：回帖候选让用户改说法，不执行不落评论。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "analysis",
            "confidence": INTENT_CONFIDENCE_THRESHOLD - 0.1,
            "resume": False,
        },
    )
    captured = _patch_create(monkeypatch, None)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 可能是分析", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result["action"] == "intent_ambiguous"
    assert captured["calls"] == []
    assert any("不太确定" in item.get("content", "") for item in sent)


async def test_help_intent_replies_card(monkeypatch):
    """help 意图：回帖帮助 2.0 卡片。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(monkeypatch, {"intent": "help", "confidence": 0.95})
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 help", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_help", thread_id="ot_t1",
    )
    assert result["action"] == "help_command"
    card_items = [item for item in sent if isinstance(item.get("card"), dict)]
    assert card_items, "帮助应以卡片回帖"
    assert card_items[0]["card"]["schema"] == "2.0"


async def test_analysis_intent_triggers_with_resume(monkeypatch):
    """analysis 意图：resume 透传到分析创建请求，补充说明=用户原话。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "analysis",
            "confidence": 0.9,
            "resume": True,
            "instruction": "继续分析，重点看超时",
        },
    )
    captured = _patch_create(monkeypatch, _ok_result())
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 继续分析，重点看超时", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_a", thread_id="ot_t1",
    )
    assert result["action"] == "ai_command"
    assert result["resume"] is True
    assert captured["request"].resume is True
    assert "重点看超时" in captured["request"].extra_instruction


async def test_stats_intent_delegates_to_executor(monkeypatch):
    """stats 意图：委托统计执行层（统一意图已识别出目标，不再二次识别）。"""
    config, _ = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "stats",
            "confidence": 0.9,
            "statsTarget": {"type": "profile", "code": "P1", "variables": {}},
        },
    )
    delegated: dict = {}

    async def fake_execute(cls, db, **kwargs):
        delegated.update(kwargs)
        return {"skipped": False}

    stats_target = "modules.ticket.service.collaboration.ticket_feishu_stats_command_service"
    with patch(
        f"{stats_target}.TicketFeishuStatsCommandService.execute_resolved_stats_async",
        classmethod(fake_execute),
    ):
        result = await TicketFeishuCommandService.detect_and_dispatch_async(
            None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
            text="@_user_1 统计各个优先级的工单数量", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
            sender_open_id="ou_u", message_id="m_s", thread_id="ot_t1",
        )
    assert result["action"] == "stats_command"
    assert delegated["intent"]["statsTarget"]["code"] == "P1"


async def test_chat_intent_disabled_falls_back_to_comment(monkeypatch):
    """chat 意图 + 自由问答开关关闭 → 落普通评论（历史行为）。"""
    config, sent = _patch_env(monkeypatch)
    config["messageSync"]["aiFreeCommandEnabled"] = False
    _patch_intent(monkeypatch, {"intent": "chat", "confidence": 0.9, "instruction": "这个单子什么问题"})
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 这个单子什么问题", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_c", thread_id="ot_t1",
    )
    assert result is None


async def test_chat_intent_enabled_calls_free_command(monkeypatch):
    """chat 意图 + 自由问答开关开启 → 走自由问答（独立配置 Provider 直接生效）。"""
    config, sent = _patch_env(monkeypatch)
    config["messageSync"]["aiFreeCommandEnabled"] = True
    config["messageSync"]["aiFreeCommandConfig"]["providerCode"] = "glm"
    _patch_intent(monkeypatch, {"intent": "chat", "confidence": 0.9, "instruction": "这个单子什么问题"})

    class _GenerationResult:
        text = "这是一个支付回调超时问题。"

    async def fake_generate(cls, **kwargs):
        assert kwargs["provider_code"] if "provider_code" in kwargs else True
        return _GenerationResult()

    provider_stub = SimpleNamespace(enabled=True)
    resolve_calls: list = []

    async def fake_get_provider(cls, db, code):
        resolve_calls.append(code)
        return provider_stub

    monkeypatch.setattr(
        "modules.ticket.service.collaboration.ticket_feishu_command_service.AiProviderDao.get_ai_provider_by_code_async",
        classmethod(fake_get_provider),
    )
    protocol_target = "modules.ticket.service.collaboration.ticket_feishu_command_service.AiProviderProtocolService"
    monkeypatch.setattr(
        f"{protocol_target}.generate_text_with_usage_async",
        classmethod(fake_generate),
    )
    capability_target = "modules.ticket.service.collaboration.ticket_feishu_command_service.AiProviderCapabilityService"
    monkeypatch.setattr(
        f"{capability_target}.require_provider_eligibility",
        classmethod(lambda cls, provider, **kwargs: None),
    )
    ticket = SimpleNamespace(
        ticket_id=1002, ticket_no="T1002", title="支付超时", module_name="支付",
        status="processing", internal_priority="P3", description="回调超时",
    )
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=ticket,
        text="@_user_1 这个单子什么问题", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_f", thread_id="ot_t1",
    )
    assert result["action"] == "free_command"
    assert result["triggered"] is True
    # 独立配置生效：直接按配置的 providerCode 取 Provider，未走 AI 分类回退
    assert resolve_calls == ["glm"]
    assert any("支付回调超时" in item.get("content", "") for item in sent)


async def test_logpull_intent_creates_task_with_resume(monkeypatch):
    """logpull 意图：重建参数覆盖日期 + resume 注入待续析标记并回帖确认。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "logpull",
            "confidence": 0.9,
            "resume": True,
            "date": "2026-12-11",
            "instruction": "拉取11号的日志继续分析",
        },
    )
    prepared: dict = {}

    def fake_prepare(cls, **kwargs):
        prepared.update(kwargs)
        return {"ok": True, "beginTime": "2026-12-11 00:00:00", "endTime": "2026-12-11 23:59:59", "recordId": "9"}

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_prepare_logpull_rebuild_sync",
        classmethod(fake_prepare),
    )
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 拉取11号的日志继续分析", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_l", thread_id="ot_t1",
    )
    assert result["action"] == "logpull_command"
    assert result["triggered"] is True
    assert result["resume"] is True
    assert prepared["date_text"] == "2026-12-11"
    assert prepared["resume"] is True
    assert any(
        "已创建" in item.get("content", "")
        and "自动复用上次会话继续分析" in item.get("content", "")
        for item in sent
    )


async def test_logpull_intent_without_history_replies_hint(monkeypatch):
    """无历史拉取记录：回帖提示先在工单详情页发起。"""
    config, sent = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "logpull",
            "confidence": 0.9,
            "resume": False,
            "date": "2026-12-11",
            "instruction": "拉取11号的日志",
        },
    )

    def fake_prepare(cls, **kwargs):
        return {"ok": False, "reason": "no_history_record", "message": "⚠️ 该工单还没有日志拉取记录"}

    monkeypatch.setattr(
        TicketFeishuCommandService,
        "_prepare_logpull_rebuild_sync",
        classmethod(fake_prepare),
    )
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 拉取11号的日志", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_l2", thread_id="ot_t1",
    )
    assert result["triggered"] is False
    assert any("还没有日志拉取记录" in item.get("content", "") for item in sent)


def test_build_intent_user_prompt_injects_ticket_context():
    """意图用户提示词：工单上下文块注入在候选清单之前；无内容工单不注入。"""
    ticket = SimpleNamespace(
        ticket_id=1001,
        ticket_no="T1001",
        title="HKVMS GV 差异",
        description="voucherNumber\n30000500035727017921",
        merchant_name="万宁",
        module_name="优惠券",
    )
    prompt = TicketFeishuCommandService._build_intent_user_prompt([], "统计工单中的礼券使用记录", ticket)
    assert "【工单上下文】" in prompt
    assert "30000500035727017921" in prompt
    assert "【统计目标候选】" in prompt
    # 空工单 → 不注入上下文块
    bare_prompt = TicketFeishuCommandService._build_intent_user_prompt(
        [], "统计门店日活", SimpleNamespace(ticket_id=1, ticket_no="T1", title="", description="")
    )
    assert "【工单上下文】" not in bare_prompt
    assert "【统计目标候选】" in bare_prompt


def test_friendly_error_message_mapping():
    """异常映射友好文案：超时/Provider/配额/其他。"""
    assert "超时" in TicketFeishuCommandService.friendly_error_message(Exception("request timeout"))
    assert "Provider" in TicketFeishuCommandService.friendly_error_message(Exception("AI Provider 未配置"))
    assert "配额" in TicketFeishuCommandService.friendly_error_message(Exception("429 too many requests"))
    assert "执行失败" in TicketFeishuCommandService.friendly_error_message(Exception("未知错误xyz"))


def test_prepare_logpull_rebuild_sync_overrides_day_range():
    """同步参数准备（内存桩）：日期覆盖全天 + resume 注入待续析标记 + 提交参数透传。"""

    class _FakeRecord:
        id = 9
        ticket_id = 1001
        status = "success"
        vendor_id = 1
        store_id = ""
        pos_no = None
        command_data_type = 1
        environment = "prod"
        storage_mode = "local"
        log_begin_time = None
        log_end_time = None
        command_content = json.dumps({"logBeginTime": "2026-12-10 00:00:00", "logEndTime": "2026-12-10 23:59:59"})

    class _FakeQuery:
        def options(self, *args, **kwargs):
            return self

        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def first(self):
            return _FakeRecord()

    class _FakeSession:
        def query(self, *args, **kwargs):
            return _FakeQuery()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    captured: dict = {}

    class _FakePayload:
        def model_dump(self, exclude_unset=True):
            return {
                "vendorId": 1, "commandDataType": 1, "environment": "prod",
                "storageMode": "local", "ticketId": 1001, "posNo": "001", "path": "/logs/app", "storeId": "333",
                "logBeginTime": "2026-12-10 00:00:00", "logEndTime": "2026-12-10 23:59:59",
                "_automation": {},
            }

    def fake_create(cls, db, tid, model, user, **kwargs):
        captured["model"] = model
        captured["kwargs"] = kwargs
        return SimpleNamespace(is_success=True, message="ok")

    with (
        patch("config.database.SessionLocal", return_value=_FakeSession()),
        patch(
            "modules.ticket.service.log_pull.ticket_log_pull_service.TicketLogPullService._build_retry_payload",
            classmethod(lambda cls, record: (_FakePayload(), "")),
        ),
        patch(
            "modules.ticket.service.log_pull.ticket_log_pull_service.TicketLogPullService.create_log_pull_services",
            classmethod(fake_create),
        ),
    ):
        result = TicketFeishuCommandService._prepare_logpull_rebuild_sync(
            ticket_id=1001, date_text="2026-12-11", instruction="拉取11号的日志继续分析",
            resume=True, sender_open_id="ou_u", message_id="m_l", thread_id="ot_t1",
        )
    assert result["ok"] is True
    assert result["beginTime"] == "2026-12-11 00:00:00"
    assert result["endTime"] == "2026-12-11 23:59:59"
    # 覆盖日期为当天全天（原 12-10 范围被替换）
    assert captured["model"].log_begin_time == "2026-12-11 00:00:00"
    assert captured["kwargs"]["pull_source_scene"] == "feishu_command"


async def test_message_id_dedup(monkeypatch):
    """同消息重发幂等：只处理一次。"""
    config, _ = _patch_env(monkeypatch)
    _patch_intent(
        monkeypatch,
        {
            "intent": "analysis",
            "confidence": 0.9,
            "resume": False,
            "instruction": "分析",
        },
    )
    _patch_create(monkeypatch, _ok_result())
    first = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_dup", thread_id="ot_t1",
    )
    second = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m_dup", thread_id="ot_t1",
    )
    assert first is not None
    assert second["skipped"] == "duplicate_message"
