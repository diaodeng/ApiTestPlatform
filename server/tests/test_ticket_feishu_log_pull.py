"""使用内存数据库验证从飞书指令到真实日志记录的边界，不调用外部服务。"""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from module_admin.entity.do.menu_do import SysMenu
from module_admin.entity.do.role_do import SysRole, SysRoleMenu
from module_admin.entity.do.user_auth_do import SysUserAuth
from module_admin.entity.do.user_do import SysUser, SysUserRole
from modules.ticket.controller import ticket_controller
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_feishu_log_pull_pending_do import TicketFeishuLogPullPending as Pending
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord as Record
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig as Store
from modules.ticket.entity.vo.ticket_feishu_card_vo import FeishuCardCallback
from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import LogPullIntent, LogPullMessage, LogPullWords
from modules.ticket.entity.vo.ticket_log_pull_vo import (
    TicketLogPullEnvResolveResultModel,
    TicketLogPullVendorStoreOptionsModel,
)
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.collaboration import ticket_feishu_card_action_service as actions
from modules.ticket.service.collaboration import ticket_feishu_log_pull_command_service as command
from modules.ticket.service.collaboration import ticket_feishu_log_pull_execute_service as execute
from modules.ticket.service.collaboration.ticket_feishu_command_service import TicketFeishuCommandService as Bot
from modules.ticket.service.collaboration.ticket_feishu_log_pull_resolve_service import resolve_preview
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService as Messages
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService as Log
from modules.ticket.service.notification import ticket_feishu_log_pull_notification_service as notifications
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService as SyncConfig
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService as Notify
from modules.ticket.util.feishu_log_pull_util import LogPullInputError, resolve_period, verify_words

SENT = datetime(2026, 5, 2, 0, 15)
MESSAGE = LogPullMessage(
    None, "m", "", "group", "user", "帮我拉生产 示例商户 0038店 昨晚的日志 昨天20:00到21:00 POS02", SENT
)
FIELDS = {
    "environment": "生产",
    "vendor": "示例商户",
    "storeCode": "0038",
    "posNo": "02",
    "dateText": "昨天",
    "timeText": "20:00到21:00",
}
CONFIG = {
    "messageSync": {"enabled": True, "cardActionEnabled": True, "aiCommandEnabled": True},
    "groupPush": {"chatIds": ["group"]},
    "logPullDefaults": {"environment": "unrelated", "aiProviderCode": "example"},
}


@pytest.fixture()
def local(monkeypatch):
    """真实的权限、门店、待确认和拉取记录表，仅替换外部配置与网络投递。"""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    with engine.connect() as conn:
        conn.connection.create_collation("utf8_general_ci", lambda a, b: (a > b) - (a < b))
    for model in (Pending, Record, Store, SysUserAuth, SysUser, SysRole, SysUserRole, SysRoleMenu, SysMenu):
        model.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    with factory() as db:
        db.add_all(
            [
                SysUser(user_id=3, user_name="tester", nick_name="测试"),
                SysUserAuth(auth_type="feishu", open_id="user", user_id=3),
                SysRole(role_id=2, role_name="test", role_key="test", role_sort=2, status="0"),
                SysUserRole(user_id=3, role_id=2),
                SysRoleMenu(role_id=2, menu_id=4),
                SysMenu(menu_id=4, perms="ticket:logpull:add"),
                Store(environment="prod", vender_no="7", org_no="99", sap_org_no="0038", org_name="示例店"),
                Store(environment="prod", vender_no="7", org_no="0038", sap_org_no="123", org_name="另一店"),
                Store(environment="test", vender_no="7", org_no="88", sap_org_no="0038", org_name="测试店"),
            ]
        )
        db.commit()
    options = TicketLogPullVendorStoreOptionsModel(
        vendors=[{"venderNo": "7", "vendorName": "示例商户"}], environments=[{"key": "prod", "label": "生产环境"}]
    )
    route = TicketLogPullEnvResolveResultModel(groupKey="prod", groupLabel="生产", itemKey="one", itemLabel="一")
    monkeypatch.setattr(command, "SessionLocal", factory)
    monkeypatch.setattr(execute, "SessionLocal", factory)
    monkeypatch.setattr(Log, "get_vendor_store_options_services", Mock(return_value=options))
    monkeypatch.setattr(Log, "resolve_env_item_services", Mock(return_value=[route]))
    monkeypatch.setattr(Log, "_get_storage_config_dict", Mock(return_value={}))
    monkeypatch.setattr(Log, "queue_record", Mock())
    monkeypatch.setattr(Notify, "resolve_feishu_auth_async", AsyncMock(return_value=("", "")))
    monkeypatch.setattr(Notify, "send_feishu_thread_reply_async", AsyncMock(return_value={"messageId": "card"}))
    yield factory
    engine.dispose()


def click(pending_id, op="confirm", actor="user", chat="group", card="card"):
    """模拟按钮回调，注入假门店值以验证回调不能覆盖快照。"""
    value = {"op": op, "pendingId": str(pending_id), "storeId": "invalid"}
    return execute.handle_log_pull_action(CONFIG, value, chat, card, actor)


async def test_independent_requires_card_and_creates_exactly_once(local):
    """无工单时没有默认补全，操作人、群、卡片、幂等及实际创建参数均受约束。"""
    result = await command.request_confirmation(MESSAGE, {"logPull": FIELDS}, CONFIG)
    pending_id = result["pendingId"]
    card = Notify.send_feishu_thread_reply_async.await_args.kwargs["card"]
    elements = card["body"]["elements"]
    assert [b["behaviors"][0]["value"]["op"] for b in elements[1:]] == ["confirm", "cancel"]
    assert "0038" in str(card) and "99" in str(card) and "未关联" in str(card)
    assert (await command.request_confirmation(MESSAGE, {"logPull": FIELDS}, CONFIG))["skipped"] == "duplicate_message"
    for kw in ({"actor": "other"}, {"chat": "other"}, {"card": "other"}, {"op": "unknown"}):
        assert "card" not in click(pending_id, **kw)
    Log.queue_record.assert_not_called()
    response = click(pending_id)
    assert response["toast"]["type"] == "success", response
    assert "behaviors" not in str(response)
    assert "card" not in click(pending_id)
    with local() as db:
        record = db.scalars(select(Record)).one()
        assert record.ticket_id is None and record.store_id == "99" and record.pos_no == 2
        assert record.command_content["modifyTime"] == "2026-05-01"
        assert record.log_begin_time == datetime(2026, 5, 1, 20)
        assert record.log_end_time == datetime(2026, 5, 1, 21)
        assert db.get(Pending, int(pending_id)).record_ids == [str(record.id)]
        Log.queue_record.assert_called_once_with(record.id)


@pytest.mark.parametrize("field", ["environment", "vendor", "storeCode", "posNo", "dateText"])
def test_no_ticket_never_fills_missing_fields(local, field):
    """伪造工单上下文、默认值均不能补齐无工单消息。"""
    words = {**FIELDS, field: None}
    with local() as db, pytest.raises(LogPullInputError, match="未关联工单"):
        resolve_preview(db, MESSAGE, LogPullIntent(logPull=words, ticketLogPull=FIELDS), CONFIG)


@pytest.mark.parametrize("label,org", [("org_no=", True), ("orgNo为", True), ("sap_org_no=", False), ("门店", False)])
def test_number_space_collision(local, label, org):
    """相同号码命中不同门店，只有独立 org_no 标志才切换。"""
    with local() as db:
        msg = replace(MESSAGE, instruction=MESSAGE.instruction.replace("0038", label + "0038"))
        preview = resolve_preview(db, msg, LogPullIntent(logPull=FIELDS), CONFIG)
        assert preview.target.org_no == ("0038" if org else "99")


def test_no_cross_column_or_ambiguous_fallback(local):
    """SAP 查无和多门店命中均不能选择第一条。"""
    with local() as db:
        with pytest.raises(LogPullInputError, match="未找到"):
            resolve_preview(
                db,
                replace(MESSAGE, instruction=MESSAGE.instruction.replace("0038", "99")),
                LogPullIntent(logPull={**FIELDS, "storeCode": "99"}),
                CONFIG,
            )
        db.add(Store(environment="prod", vender_no="7", org_no="100", sap_org_no="0038"))
        db.flush()
        with pytest.raises(LogPullInputError, match="多个门店"):
            resolve_preview(db, MESSAGE, LogPullIntent(logPull=FIELDS), CONFIG)


@pytest.mark.parametrize("case", ["cancel", "expire", "changed", "revoked", "running"])
async def test_no_execution_after_change_or_cancel(local, case):
    """取消、过期、权限撤回、映射变化和相同在途任务都不能下发。"""
    pending_id = int((await command.request_confirmation(MESSAGE, {"logPull": FIELDS}, CONFIG))["pendingId"])
    with local() as db:
        if case == "expire":
            db.get(Pending, pending_id).expire_time = datetime.now() - timedelta(minutes=1)
        if case == "changed":
            db.query(Store).filter(Store.org_no == "99").update({"org_no": "100"})
        if case == "revoked":
            db.get(SysUser, 3).status = "1"
        if case == "running":
            db.add(
                Record(
                    environment="prod:one",
                    vendor_id=7,
                    store_id="99",
                    pos_no=2,
                    command_content={"modifyTime": "2026-05-01"},
                    log_begin_time=datetime(2026, 5, 1, 20),
                    log_end_time=datetime(2026, 5, 1, 21),
                )
            )
        db.commit()
    response = click(pending_id, "cancel" if case == "cancel" else "confirm")
    assert response["toast"]["type"] != "success"
    assert "card" not in click(pending_id)
    Log.queue_record.assert_not_called()


def test_ticket_hints_and_real_resume_snapshot(local, monkeypatch):
    """本单字段补全，显式日期覆盖旧日期，续析标记通过真实模型保留。"""
    ticket = SimpleNamespace(
        ticket_no="T1",
        merchant_name="",
        title="生产",
        description="",
        extra_data={"log_pull_hints": {"vendorId": 7, "storeId": "99", "posNo": 3, "modifyTime": "2026-04-30"}},
    )
    monkeypatch.setattr(TicketDao, "get_ticket_by_id_sync", Mock(return_value=ticket))
    msg = replace(MESSAGE, ticket_id=1, instruction="拉昨天的日志继续分析")
    intent = LogPullIntent(logPull={"dateText": "昨天"}, ticketLogPull={"environment": "生产"}, resume=True)
    with local() as db:
        preview = resolve_preview(db, msg, intent, CONFIG)
        assert len(preview.supplemented) == 4
        (payload,) = execute.build_payloads(Pending(ticket_id=1, instruction=msg.instruction), preview)
        content = Log._build_command_content(payload)
        assert payload.auto_ai_enabled and payload.ticket_id == 1
        assert content["modifyTime"] == "2026-05-01" and content["logBeginTime"] == "2026-05-01 00:00:00"
        assert content["_automation"]["_pendingResumeCommand"]["instruction"] == msg.instruction
        assert "_automation" not in Log._build_command_content(content, include_internal=False)

        # 验证自动分析入口真正消费快照，而不只是断言卡片显示了续析。
        ticket.affected_version_id = 12
        ticket.ticket_id = 1
        record = Record(
            ticket_id=1,
            vendor_id=7,
            store_id="99",
            pos_no=3,
            status="success",
            pull_source_scene="feishu_command",
            command_content=content,
        )
        db.add(record)
        db.flush()
        monkeypatch.setattr(Log, "_add_ticket_event", Mock())
        service = Mock(return_value=SimpleNamespace(is_success=True, result=SimpleNamespace(task_id=10)))
        monkeypatch.setattr(TicketAiAnalysisService, "create_analysis_task_services", service)
        assert Log.trigger_auto_ai_analysis(db, record.id)["status"] == "submitted"
        request = service.call_args.args[2]
        assert request.resume and request.extra_instruction == msg.instruction


def test_time_and_grounding():
    """拒绝模型杜撰及复用同一数字，校验中文时间、跨日与相对时间。"""
    with pytest.raises(LogPullInputError):
        verify_words(LogPullWords(storeCode="038"), "门店0038")
    with pytest.raises(LogPullInputError):
        verify_words(LogPullWords(storeCode="2", posNo="2"), "门店2")
    assert resolve_period("昨天", "下午三点到四点", SENT) == (datetime(2026, 5, 1, 15), datetime(2026, 5, 1, 16))
    assert resolve_period("昨天", "23:00到次日01:00", SENT) == (datetime(2026, 5, 1, 23), datetime(2026, 5, 2, 1))
    assert resolve_period("", "最近半小时", SENT) == (SENT - timedelta(minutes=30), SENT)
    assert resolve_period("昨晚", "8点左右", SENT) == (datetime(2026, 5, 1, 19, 50), datetime(2026, 5, 1, 20, 10))
    with pytest.raises(LogPullInputError):
        resolve_period("昨天", "18:00到03:00", SENT)


async def test_group_event_through_verified_callback(local, monkeypatch):
    """从群消息入口经过真实卡片分发，确认前无记录，未验证 HTTP 请求不能操作。"""
    cfg = {
        **CONFIG,
        "messageSync": {**CONFIG["messageSync"], "feishuEventEnabled": True, "feishuWsVerificationToken": "mock"},
    }
    for module in (ticket_controller, actions, notifications):
        monkeypatch.setattr(module, "SessionLocal", local)
    monkeypatch.setattr(SyncConfig, "load_sync_config", AsyncMock(return_value=cfg))
    monkeypatch.setattr(SyncConfig, "load_sync_config_sync", Mock(return_value=cfg))
    monkeypatch.setattr(Messages, "_match_ticket_by_message_context_async", AsyncMock(return_value=None))
    monkeypatch.setattr(Bot, "_resolve_bot_open_id_cached", Mock(return_value="bot"))
    monkeypatch.setattr(
        Bot,
        "_resolve_unified_intent_async",
        AsyncMock(return_value={"intent": "logpull", "confidence": 0.99, "logPull": FIELDS}),
    )
    event = {
        "event": {
            "sender": {"sender_id": {"open_id": "user"}},
            "message": {
                "message_id": "message_group_log",
                "chat_id": "group",
                "create_time": SENT.isoformat(),
                "message_type": "text",
                "content": json.dumps({"text": "@_user_1 " + MESSAGE.instruction}),
                "mentions": [{"key": "@_user_1", "name": "机器人", "id": {"open_id": "bot"}}],
            },
        }
    }
    result = await Messages.handle_feishu_message_event_async(AsyncMock(), event)
    assert result["command"]["status"] == "pending"
    Log.queue_record.assert_not_called()
    card = Notify.send_feishu_thread_reply_async.await_args.kwargs["card"]
    value = card["body"]["elements"][1]["behaviors"][0]["value"]
    payload = {
        "header": {},
        "event": {
            "operator": {"open_id": "user"},
            "context": {"open_message_id": "card", "open_chat_id": "group"},
            "action": {"value": value},
        },
    }
    assert ticket_controller.process_card_callback(payload)["code"] == 403
    Log.queue_record.assert_not_called()
    payload["header"]["token"] = "mock"
    response = await ticket_controller.receive_feishu_card_action(FeishuCardCallback.model_validate(payload))
    assert response.toast.type == "success" and response.card.type == "raw"
    Log.queue_record.assert_called_once()
    monkeypatch.setattr(Notify, "send_feishu_thread_reply", Mock())
    monkeypatch.setattr(Notify, "resolve_feishu_auth", Mock(return_value=("", "")))
    with local() as db:
        record = db.scalars(select(Record)).one()
        assert record.log_begin_time == datetime(2026, 5, 1, 20)
        record.status = "success"
        db.commit()
        notifications.reply_log_pull_result(record.id)
        assert Notify.send_feishu_thread_reply.call_args.kwargs["message_id"] == "message_group_log"


async def test_cross_midnight_creates_two_days_only_after_confirm(local):
    """跨天任务展示和提交使用同一拆分结果。"""
    msg = replace(MESSAGE, instruction=MESSAGE.instruction.replace("20:00到21:00", "23:00到次日00:10"))
    result = await command.request_confirmation(msg, {"logPull": {**FIELDS, "timeText": "23:00到次日00:10"}}, CONFIG)
    assert "共 2 个任务" in str(Notify.send_feishu_thread_reply_async.await_args.kwargs["card"])
    Log.queue_record.assert_not_called()
    assert click(result["pendingId"])["toast"]["type"] == "success"
    with local() as db:
        rows = list(db.scalars(select(Record).order_by(Record.log_begin_time)))
        assert [r.command_content["modifyTime"] for r in rows] == ["2026-05-01", "2026-05-02"]
        assert rows[0].log_end_time + timedelta(seconds=1) == rows[1].log_begin_time


async def test_no_permission_or_failed_card_never_submits(local):
    """未授权和发卡失败不能创建任务或被回调补执行。"""
    with pytest.raises(LogPullInputError, match="绑定"):
        await command.request_confirmation(replace(MESSAGE, operator="unbound"), {"logPull": FIELDS}, CONFIG)
    Notify.send_feishu_thread_reply_async.return_value = {}
    with pytest.raises(LogPullInputError, match="发送失败"):
        await command.request_confirmation(MESSAGE, {"logPull": FIELDS}, CONFIG)
    with local() as db:
        row = db.scalars(select(Pending)).one()
        assert row.status == "failed" and row.card_id is None
    Log.queue_record.assert_not_called()


def test_history_is_limited_to_same_ticket(local, monkeypatch):
    """只允许当前工单成功记录补全，不能继承 DB、路径、时间点或自动分析。"""
    ticket = SimpleNamespace(ticket_no="T1", merchant_name="", title="", description="", extra_data={})
    monkeypatch.setattr(TicketDao, "get_ticket_by_id_sync", Mock(return_value=ticket))
    msg = replace(MESSAGE, ticket_id=1, instruction="重新拉昨天的日志")
    intent = LogPullIntent(logPull={"dateText": "昨天"})
    with local() as db:
        db.add(Record(ticket_id=2, environment="prod:one", vendor_id=7, store_id="99", pos_no=8, status="success"))
        db.flush()
        with pytest.raises(LogPullInputError, match="无法补全"):
            resolve_preview(db, msg, intent, CONFIG)
        db.add(
            Record(
                ticket_id=1,
                environment="prod:one",
                vendor_id=7,
                store_id="99",
                pos_no=6,
                status="success",
                command_data_type=2,
                command_content={"path": "example", "modifyTime": "2026-04-01", "logPointTime": "2026-04-01 01:00:00"},
            )
        )
        db.flush()
        preview = resolve_preview(db, msg, intent, CONFIG)
        (payload,) = execute.build_payloads(Pending(ticket_id=1), preview)
        assert payload.command_data_type == 1 and payload.path is None and payload.log_point_time is None
        assert payload.pos_no == 6 and str(payload.modify_time) == "2026-05-01" and not payload.auto_ai_enabled
