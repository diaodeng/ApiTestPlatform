"""凭证通用提醒服务单测（不触网不落库：事件收集/模板渲染/配置校验/扫描编排打桩）。"""

import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from modules.credential.service.credential_alert_service import (
    ALERT_EVENT_EXPIRING,
    ALERT_EVENT_REFRESH_FAILED,
    CredentialAlertService,
)


def _credential(**overrides) -> SimpleNamespace:
    """构造凭证对象（与 AuthCredential 字段子集同构）。"""
    base = {
        "credential_id": 101,
        "credential_name": "测试凭证",
        "revision": 3,
        "expire_time": None,
        "last_refresh_status": "success",
        "last_refresh_message": "",
        "last_refresh_time": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


# ---------- _collect_alert_events ----------


def test_expiring_event_hit_within_window():
    now = datetime.now()
    cred = _credential(expire_time=now + timedelta(hours=20))
    config = {"expiringEnabled": True, "refreshFailedEnabled": True, "expiringAheadHours": 48}
    events = {e[0]: (e[1], e[2]) for e in CredentialAlertService._collect_alert_events(cred, config, now)}
    hit, detail = events[ALERT_EVENT_EXPIRING]
    assert hit is True
    assert "20 小时" in detail["event_detail"]
    assert detail["remaining_hours"] == "20"


def test_expiring_event_miss_outside_window():
    now = datetime.now()
    cred = _credential(expire_time=now + timedelta(hours=100))
    config = {"expiringAheadHours": 48}
    events = {e[0]: (e[1], e[2]) for e in CredentialAlertService._collect_alert_events(cred, config, now)}
    assert events[ALERT_EVENT_EXPIRING][0] is False


def test_expiring_already_expired_not_alerted():
    # 已过期（remaining < 0）不触发临期提醒：过期处理走刷新/人工，不属于"临期"
    now = datetime.now()
    cred = _credential(expire_time=now - timedelta(hours=5))
    config = {"expiringAheadHours": 48}
    events = {e[0]: (e[1], e[2]) for e in CredentialAlertService._collect_alert_events(cred, config, now)}
    assert events[ALERT_EVENT_EXPIRING][0] is False


def test_refresh_failed_event_hit():
    now = datetime.now()
    cred = _credential(last_refresh_status="failed", last_refresh_message="401 未授权",
                       last_refresh_time=now - timedelta(hours=1))
    config = {"refreshFailedEnabled": True}
    events = {e[0]: (e[1], e[2]) for e in CredentialAlertService._collect_alert_events(cred, config, now)}
    hit, detail = events[ALERT_EVENT_REFRESH_FAILED]
    assert hit is True
    assert "401" in detail["event_detail"]


def test_event_disabled_by_config():
    now = datetime.now()
    cred = _credential(expire_time=now + timedelta(hours=10), last_refresh_status="failed")
    config = {"expiringEnabled": False, "refreshFailedEnabled": False, "expiringAheadHours": 48}
    events = {e[0]: (e[1], e[2]) for e in CredentialAlertService._collect_alert_events(cred, config, now)}
    assert events[ALERT_EVENT_EXPIRING][0] is False
    assert events[ALERT_EVENT_REFRESH_FAILED][0] is False


# ---------- _render_template ----------


def test_render_template_custom_variables():
    now = datetime.now()
    cred = _credential(credential_name="rta-os 登录态")
    config = {"messageTemplate": "【$event_label】$credential_name：$event_detail（剩 $remaining_hours 小时）"}
    content = CredentialAlertService._render_template(
        config, cred, ALERT_EVENT_EXPIRING,
        {"event_detail": "临期", "remaining_hours": "20", "expire_time": "2026-11-05"},
        now,
    )
    assert "【凭证临期】" in content
    assert "rta-os 登录态" in content
    assert "剩 20 小时" in content


def test_render_template_missing_var_keeps_placeholder():
    now = datetime.now()
    cred = _credential()
    config = {"messageTemplate": "凭证 $credential_name 缺失变量 $not_exist"}
    content = CredentialAlertService._render_template(config, cred, ALERT_EVENT_EXPIRING, {}, now)
    assert "测试凭证" in content
    assert "$not_exist" in content  # safe_substitute：缺变量保留原文不抛


# ---------- save_notify_config 校验 ----------


def _base_valid_config() -> dict:
    return {
        "enabled": True,
        "sendMode": "push_config",
        "pushIds": [1],
        "expiringAheadHours": 48,
        "throttleHours": 24,
        "messageTemplate": "【$event_label】$credential_name",
    }


def test_save_config_valid_passes():
    import anyio

    async def _run():
        # 保存走 DAO 打桩：这里只验证校验逻辑（ValueError 不抛即过）
        captured = {}

        async def _fake_save(db, **kwargs):
            captured.update(kwargs)

        from modules.ticket.dao import ticket_log_pull_dao as dao_mod
        original = dao_mod.TicketLogPullDao.save_config_row_async
        dao_mod.TicketLogPullDao.save_config_row_async = classmethod(lambda cls, db, **kw: _fake_save(db, **kw))
        try:
            await CredentialAlertService.save_notify_config(None, _base_valid_config(), "tester")
        finally:
            dao_mod.TicketLogPullDao.save_config_row_async = original
        assert captured["config_key"] == "credential.notify"

    anyio.run(_run)


def test_save_config_rejects_missing_push_ids():
    import anyio

    async def _run():
        bad = _base_valid_config()
        bad["pushIds"] = []
        with pytest.raises(ValueError, match="推送配置"):
            await CredentialAlertService.save_notify_config(None, bad, "tester")

    anyio.run(_run)


def test_save_config_rejects_bad_ahead_hours():
    import anyio

    async def _run():
        bad = _base_valid_config()
        bad["expiringAheadHours"] = 0
        with pytest.raises(ValueError, match="提前量"):
            await CredentialAlertService.save_notify_config(None, bad, "tester")

    anyio.run(_run)


def test_save_config_rejects_feishu_missing_secret():
    import anyio

    async def _run():
        bad = _base_valid_config()
        bad["sendMode"] = "feishu_app"
        bad["appChatIds"] = ["oc_x"]
        bad["appId"] = "cli_x"
        bad["appSecret"] = ""
        with pytest.raises(ValueError, match="飞书应用"):
            await CredentialAlertService.save_notify_config(None, bad, "tester")

    anyio.run(_run)


# ---------- check_and_notify 编排（全打桩） ----------


def test_check_and_notify_disabled_returns_empty_summary():
    import anyio

    async def _run():
        async def _fake_config(db):
            return {"enabled": False}

        original_get = CredentialAlertService.get_notify_config
        CredentialAlertService.get_notify_config = classmethod(lambda cls, db: _fake_config(db))
        try:
            summary = await CredentialAlertService.check_and_notify(None)
        finally:
            CredentialAlertService.get_notify_config = original_get
        assert summary["checked"] == 0 and summary["sent"] == 0

    anyio.run(_run)


def test_check_and_notify_sends_and_throttles():
    import anyio

    now = datetime.now()
    expiring_cred = _credential(expire_time=now + timedelta(hours=10))
    failed_cred = _credential(credential_id=202, credential_name="失败凭证",
                              last_refresh_status="failed", last_refresh_message="401")

    async def _run():
        sent_contents: list[str] = []

        async def _fake_config(db):
            return {
                "enabled": True, "expiringEnabled": True, "refreshFailedEnabled": True,
                "expiringAheadHours": 48, "throttleHours": 24,
                "sendMode": "push_config", "pushIds": [1],
                "messageTemplate": "【$event_label】$credential_name: $event_detail",
            }

        async def _fake_list(db):
            return [expiring_cred, failed_cred]

        async def _fake_throttled(db, cred, event, now_arg, config):
            return False  # 未节流

        async def _fake_send(db, config, content):
            sent_contents.append(content)
            return {"skipped": False, "pushSuccessCount": 1, "chatSuccessCount": 0}

        async def _fake_record(db, cred, event, content, now_arg):
            return None

        import modules.credential.service.credential_alert_service as alert_mod

        # monkeypatch 式覆盖：classmethod 覆盖须接 (cls, ...) 签名，async 辅助经闭包转发
        original_get = CredentialAlertService.get_notify_config
        original_throttled = CredentialAlertService._throttled
        original_record = CredentialAlertService._record_alert_log
        original_list = alert_mod.CredentialDao.list_credentials
        original_send = alert_mod.send_via_channels
        CredentialAlertService.get_notify_config = classmethod(lambda cls, db: _fake_config(db))
        CredentialAlertService._throttled = classmethod(
            lambda cls, db, c, e, n, cfg: _fake_throttled(db, c, e, n, cfg)
        )
        CredentialAlertService._record_alert_log = classmethod(
            lambda cls, db, c, e, ct, n: _fake_record(db, c, e, ct, n)
        )
        alert_mod.CredentialDao.list_credentials = classmethod(lambda cls, db: _fake_list(db))
        alert_mod.send_via_channels = _fake_send
        try:
            summary = await CredentialAlertService.check_and_notify(None)
        finally:
            CredentialAlertService.get_notify_config = original_get
            CredentialAlertService._throttled = original_throttled
            CredentialAlertService._record_alert_log = original_record
            alert_mod.CredentialDao.list_credentials = original_list
            alert_mod.send_via_channels = original_send
        assert summary["expiringAlerts"] == 1
        assert summary["refreshFailedAlerts"] == 1
        assert summary["sent"] == 2
        assert len(sent_contents) == 2
        assert any("凭证临期" in c for c in sent_contents)
        assert any("凭证刷新失败" in c for c in sent_contents)

    anyio.run(_run)


# ---------- controller 引用完整性（防 TEMPLATE_VARIABLES 类属性误引用回归） ----------

def test_controller_template_variables_reference_resolves():
    """controller 必须以模块常量方式引用模板变量说明，而不是类属性。

    prod 曾因 CredentialAlertService.TEMPLATE_VARIABLES（实际是模块级常量）
    AttributeError 500；用 AST 静态检查避免导入 controller 拖入重型依赖链。
    """
    import ast

    from modules.credential.service.credential_alert_service import TEMPLATE_VARIABLES

    assert TEMPLATE_VARIABLES, "模板变量说明不能为空"
    assert "credential_name" in TEMPLATE_VARIABLES
    assert "event_detail" in TEMPLATE_VARIABLES

    controller_path = Path(__file__).resolve().parents[1] / "modules/credential/controller/credential_controller.py"
    tree = ast.parse(controller_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "TEMPLATE_VARIABLES":
            owner = node.value
            assert not (isinstance(owner, ast.Name) and owner.id == "CredentialAlertService"), (
                "TEMPLATE_VARIABLES 是模块级常量，禁止以 CredentialAlertService 类属性引用"
            )
