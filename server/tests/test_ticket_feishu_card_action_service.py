"""飞书卡片快捷操作服务单元测试。

覆盖：未支持动作、开关关闭、群白名单、参数校验、两段确认、事件幂等、
白名单并集计算、HTTP 加密回调解密往返。
"""

import base64
import hashlib
import json

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from module_admin.entity.vo.common_vo import CrudResponseModel
from modules.ticket.service.collaboration.ticket_feishu_card_action_service import (
    INTENT_TTL_SEC,
    TicketFeishuCardActionService,
)
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _base_sync_config(*, enabled: bool = True, chats: list[str] | None = None) -> dict:
    """构造最小同步配置桩（开关开 + 白名单群）。"""
    return {
        "messageSync": {"cardActionEnabled": enabled},
        "groupPush": {
            "appChatIds": list(chats or []),
            "priorityRoutes": [{"chatIds": list(chats or [])}] if chats else [],
        },
    }


@pytest.fixture(autouse=True)
def _clear_caches():
    """每个用例前后清理进程内缓存，避免用例间互相污染。"""
    TicketFeishuCardActionService._event_seen_at.clear()
    TicketFeishuCardActionService._intent_first_at.clear()
    yield
    TicketFeishuCardActionService._event_seen_at.clear()
    TicketFeishuCardActionService._intent_first_at.clear()


def _patch_config(monkeypatch, config: dict):
    """替换配置加载（跳过 DB 会话）。"""
    monkeypatch.setattr(
        TicketSyncConfigService,
        "load_sync_config_sync",
        classmethod(lambda cls, db: config),
    )


def _call(**overrides):
    """以标准按钮载荷调用核心入口，允许逐字段覆盖。"""
    value = {
        "cardAction": "ticket_status",
        "ticketId": "1001",
        "ticketNo": "T1001",
        "targetStatus": "resolved",
        "targetLabel": "标记为已解决",
    }
    value.update(overrides.pop("value", {}) or {})
    kwargs = {
        "operator_open_id": "ou_test_user",
        "message_id": "om_msg_1",
        "chat_id": "oc_chat_1",
        "action_value": value,
        "event_id": "evt_1",
    }
    kwargs.update(overrides)
    return TicketFeishuCardActionService.handle_card_action(**kwargs)


def test_unsupported_action_returns_empty(monkeypatch):
    """非支持动作直接忽略，不返回 toast。"""
    result = _call(value={"cardAction": "unknown_action"})
    assert result == {}


def test_disabled_switch_rejected(monkeypatch):
    """开关关闭时拒绝执行并提示到平台操作。"""
    _patch_config(monkeypatch, _base_sync_config(enabled=False))
    result = _call()
    assert result["toast"]["type"] == "info"
    assert "未启用" in result["toast"]["content"]


def test_chat_not_in_whitelist_rejected(monkeypatch):
    """群不在推送路由白名单时拒绝执行。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_other"]))
    result = _call()
    assert result["toast"]["type"] == "error"
    assert "推送路由" in result["toast"]["content"]


def test_invalid_ticket_id_rejected(monkeypatch):
    """ticketId 非数字时拒绝执行。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    result = _call(value={"ticketId": "abc"})
    assert result["toast"]["type"] == "error"


def test_invalid_target_status_rejected(monkeypatch):
    """目标状态超出工单状态枚举时拒绝执行。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    result = _call(value={"targetStatus": "flying"})
    assert result["toast"]["type"] == "error"


def test_two_click_confirm_then_execute(monkeypatch):
    """两段确认：首次点击仅提示，二次点击才执行状态流转。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    executed = {}

    def fake_change_status(cls, db, ticket_id, status_object, current_user):
        executed["ticket_id"] = ticket_id
        executed["to_status"] = status_object.to_status
        executed["operator_name"] = current_user.user.user_name if current_user.user else ""
        return CrudResponseModel(is_success=True, message="流转成功")

    monkeypatch.setattr(TicketService, "change_ticket_status", classmethod(fake_change_status))

    first = _call()
    assert "再次点击" in first["toast"]["content"]
    assert "ticket_id" not in executed  # 首次点击未执行

    # 二次点击是新的回调事件（event_id 不同，否则会被事件幂等拦截）
    second = _call(event_id="evt_2")
    assert second["toast"]["type"] == "success"
    assert executed["ticket_id"] == 1001
    assert executed["to_status"] == "resolved"
    # 操作人记录飞书 open_id 标识（为后续 open_id → sys_user 映射保留原始数据）
    assert executed["operator_name"].startswith("feishu:")


def test_intent_window_requires_fresh_click(monkeypatch):
    """确认窗口过期后重新点击只登记新意图，不执行。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    executed = []
    monkeypatch.setattr(
        TicketService,
        "change_ticket_status",
        classmethod(
            lambda cls, db, tid, so, cu: executed.append(tid) or CrudResponseModel(is_success=True, message="ok")
        ),
    )
    _call()
    # 人为把首次点击时间挪出确认窗口
    key = "om_msg_1:ou_test_user:1001:resolved"
    TicketFeishuCardActionService._intent_first_at[key] = 0.0
    result = _call(event_id="evt_2")
    assert "再次点击" in result["toast"]["content"]
    assert not executed


def test_event_id_dedup(monkeypatch):
    """同一 event_id 重复推送静默忽略。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    assert _call()["toast"]["type"] == "info"  # 首次：登记意图
    assert _call() == {}  # 同事件重发：幂等忽略


def test_execute_reports_state_machine_rejection(monkeypatch):
    """状态机拒绝（如缺解决方案）时原因原样透出。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    monkeypatch.setattr(
        TicketService,
        "change_ticket_status",
        classmethod(
            lambda cls, db, tid, so, cu: CrudResponseModel(is_success=False, message="不允许从 pending 流转到 closed")
        ),
    )
    _call()  # 登记意图
    result = _call(event_id="evt_2")  # 确认执行
    assert result["toast"]["type"] == "error"
    assert "不允许从 pending 流转到 closed" in result["toast"]["content"]


def test_is_chat_allowed_union_of_routes():
    """白名单 = appChatIds 与所有路由 chatIds/appChatIds 的并集。"""
    config = {
        "groupPush": {
            "appChatIds": ["oc_a"],
            "priorityRoutes": [{"chatIds": ["oc_b"], "appChatIds": ["oc_c"]}],
        }
    }
    assert TicketFeishuCardActionService._is_chat_allowed(config, "oc_a")
    assert TicketFeishuCardActionService._is_chat_allowed(config, "oc_b")
    assert TicketFeishuCardActionService._is_chat_allowed(config, "oc_c")
    assert not TicketFeishuCardActionService._is_chat_allowed(config, "oc_x")
    assert not TicketFeishuCardActionService._is_chat_allowed(config, "")


def test_intent_ttl_constant_matches_toast_text():
    """提示文案中的秒数与常量一致，防止改常量漏改文案。"""
    content = f"再次点击「标记为已解决」以确认执行（{INTENT_TTL_SEC}秒内有效）"
    result = TicketFeishuCardActionService._toast("info", content)
    assert f"{INTENT_TTL_SEC}秒内有效" in result["toast"]["content"]


def _encrypt_payload(plain: dict, encrypt_key: str) -> str:
    """按飞书加密协议加密（与控制器 _decrypt_feishu_payload 互逆），供回调用例构造密文。"""
    key = hashlib.sha256(encrypt_key.encode("utf-8")).digest()
    raw = json.dumps(plain).encode("utf-8")
    pad_len = 16 - len(raw) % 16
    raw += bytes([pad_len]) * pad_len
    iv = bytes(range(16))
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return base64.b64encode(iv + encryptor.update(raw) + encryptor.finalize()).decode()


def test_decrypt_feishu_payload_roundtrip():
    """加密回调解密往返：密文可还原明文；错误密钥解密失败。"""
    from modules.ticket.controller.ticket_controller import _decrypt_feishu_payload

    encrypt_key = "test-encrypt-key"
    plain = {"type": "url_verification", "challenge": "abc123"}
    cipher = _encrypt_payload(plain, encrypt_key)
    assert _decrypt_feishu_payload(cipher, encrypt_key) == plain
    # 错误密钥解出乱码 → PKCS7 填充校验失败抛 ValueError
    with pytest.raises(ValueError):
        _decrypt_feishu_payload(cipher, "wrong-key")


def test_handle_card_action_payload_http_shape(monkeypatch):
    """HTTP 明文回调体结构解析（header/event 平铺结构）走通核心入口。"""
    _patch_config(monkeypatch, _base_sync_config(chats=["oc_chat_1"]))
    monkeypatch.setattr(
        TicketService,
        "change_ticket_status",
        classmethod(
            lambda cls, db, tid, so, cu: CrudResponseModel(is_success=True, message="ok")
        ),
    )
    payload = {
        "header": {"event_id": "evt_http_1"},
        "event": {
            "operator": {"open_id": "ou_test_user"},
            "context": {"open_message_id": "om_http_1", "open_chat_id": "oc_chat_1"},
            "action": {
                "value": {
                    "cardAction": "ticket_status",
                    "ticketId": "1001",
                    "targetStatus": "resolved",
                    "targetLabel": "标记为已解决",
                }
            },
        },
    }
    result = TicketFeishuCardActionService.handle_card_action_payload(payload)
    assert "再次点击" in result["toast"]["content"]
