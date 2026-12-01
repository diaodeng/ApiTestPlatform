"""飞书 @机器人 AI 指令解析服务单元测试。

覆盖：开关关闭、无关键词、未@机器人、关键词映射（继续分析=resume）、
extraInstruction 剔除 @ 占位符、消息幂等、话题限频、机器人 open_id 识别。
"""

from types import SimpleNamespace

import pytest

from module_admin.entity.vo.common_vo import CrudResponseModel
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.collaboration.ticket_feishu_command_service import (
    COMMAND_KEYWORDS,
    TicketFeishuCommandService,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


@pytest.fixture(autouse=True)
def _clear_caches():
    """每个用例前后清理进程内缓存，避免用例间互相污染。"""
    TicketFeishuCommandService._handled_message_at.clear()
    TicketFeishuCommandService._thread_last_trigger_at.clear()
    TicketFeishuCommandService._bot_open_id_cache.clear()
    yield
    TicketFeishuCommandService._handled_message_at.clear()
    TicketFeishuCommandService._thread_last_trigger_at.clear()
    TicketFeishuCommandService._bot_open_id_cache.clear()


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

    monkeypatch.setattr(TicketSyncNotifyService, "send_feishu_thread_reply_async", classmethod(fake_reply))

    config = {
        "messageSync": {"aiCommandEnabled": enabled},
        "feishuAuth": {"appId": creds[0], "appSecret": creds[1]},
        "groupPush": {},
    }
    return config, sent


def _patch_create(monkeypatch, result: CrudResponseModel | None):
    """替换 AI 任务创建，记录入参（calls 为调用次数列表，便于断言触发次数）。"""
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


async def test_disabled_returns_none(monkeypatch):
    """开关关闭时返回 None，走正常落评论链路。"""
    config, _ = _patch_env(monkeypatch, enabled=False)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="分析下这个工单", mentions=[], sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None


async def test_no_keyword_returns_none(monkeypatch):
    """无关键词的消息不算指令。"""
    config, _ = _patch_env(monkeypatch)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 这个问题帮我看看", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None


async def test_no_mention_returns_none(monkeypatch):
    """没 @ 任何人（含机器人）直接说分析不触发。"""
    config, _ = _patch_env(monkeypatch)
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="分析下这个工单", mentions=[], sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None


async def test_keyword_without_bot_mention_requires_bot(monkeypatch):
    """@ 了普通成员 + 关键词不触发（bot open_id 可解析时不降级）。"""
    config, _ = _patch_env(monkeypatch, bot_open_id="ou_bot_1")
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下这个工单", mentions=[{"key": "@_user_1", "openId": "ou_human"}],
        sender_open_id="ou_u", message_id="m1", thread_id="ot_t1",
    )
    assert result is None


async def test_command_triggers_analysis_with_stripped_instruction(monkeypatch):
    """@机器人 + 分析关键词触发：extraInstruction 剔除 @ 占位符，回帖确认。"""
    config, sent = _patch_env(monkeypatch)
    captured = _patch_create(monkeypatch, CrudResponseModel(is_success=True, message="任务已创建"))
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下支付失败的原因 @_user_2",
        mentions=[
            {"key": "@_user_1", "openId": "ou_bot_1"},
            {"key": "@_user_2", "openId": "ou_human"},
        ],
        sender_open_id="ou_sender", message_id="m1", thread_id="ot_t1",
    )
    assert result and result["triggered"] is True
    assert captured["ticket_id"] == 1001
    assert captured["request"].extra_instruction == "分析下支付失败的原因"
    assert captured["request"].resume is False
    assert captured["request"].skip_question_message is True
    assert captured["operator"].startswith("feishu:")
    assert sent and "已接续分析" in sent[0]["content"]


async def test_continue_keyword_maps_resume(monkeypatch):
    """「继续分析」前缀映射 resume=True 复用上次 AI 会话。"""
    config, _ = _patch_env(monkeypatch)
    captured = _patch_create(monkeypatch, CrudResponseModel(is_success=True, message="ok"))
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 继续分析，按补充的文案继续",
        mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_sender", message_id="m2", thread_id="ot_t1",
    )
    assert result and result["resume"] is True
    assert captured["request"].resume is True
    assert "按补充的文案继续" in captured["request"].extra_instruction


async def test_failed_creation_replies_reason(monkeypatch):
    """创建失败（如无映射）时回帖失败原因。"""
    config, sent = _patch_env(monkeypatch)
    _patch_create(monkeypatch, CrudResponseModel(is_success=False, message="未找到可用的项目版本仓库映射"))
    result = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m3", thread_id="ot_t1",
    )
    assert result and result["triggered"] is False
    assert sent and "未接续分析" in sent[0]["content"]


async def test_message_id_dedup(monkeypatch):
    """同一 message_id 重发只触发一次（幂等）。"""
    config, _ = _patch_env(monkeypatch)
    captured = _patch_create(monkeypatch, CrudResponseModel(is_success=True, message="ok"))
    await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m4", thread_id="ot_t1",
    )
    again = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m4", thread_id="ot_t1",
    )
    assert again == {"action": "ai_command", "skipped": "duplicate_message"}
    assert len(captured["calls"]) == 1


async def test_thread_rate_limit(monkeypatch):
    """同话题指令最小间隔内二次触发被限频跳过。"""
    config, _ = _patch_env(monkeypatch)
    _patch_create(monkeypatch, CrudResponseModel(is_success=True, message="ok"))
    first = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m5", thread_id="ot_same_thread",
    )
    second = await TicketFeishuCommandService.detect_and_dispatch_async(
        None, sync_config=config, message_config=config["messageSync"], ticket=_ticket(),
        text="@_user_1 分析下", mentions=[{"key": "@_user_1", "openId": "ou_bot_1"}],
        sender_open_id="ou_u", message_id="m6", thread_id="ot_same_thread",
    )
    assert first and first.get("triggered") is True
    assert second == {"action": "ai_command", "skipped": "rate_limited"}


def test_match_command_keyword_order():
    """关键词按优先级匹配：继续分析 > 重新分析 > 分析。"""
    assert TicketFeishuCommandService._match_command_keyword("@_user_1 继续分析 xxx")[0] == "继续分析"
    assert TicketFeishuCommandService._match_command_keyword("重新分析一下")[0] == "重新分析"
    assert TicketFeishuCommandService._match_command_keyword("分析一下")[0] == "分析"
    assert TicketFeishuCommandService._match_command_keyword("帮我看看")[0] is None
    # 关键词表顺序保证：分析不得排在继续分析之前
    assert COMMAND_KEYWORDS[0][0] == "继续分析"


def test_strip_mention_placeholders():
    """剔除 @ 占位符后保留正文。"""
    assert TicketFeishuCommandService._strip_mention_placeholders("@_user_1 分析 支付 失败") == "分析 支付 失败"
    assert TicketFeishuCommandService._strip_mention_placeholders("分析") == "分析"
    assert TicketFeishuCommandService._strip_mention_placeholders("") == ""
