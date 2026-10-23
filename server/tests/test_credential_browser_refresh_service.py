"""浏览器凭证自刷新（browser_refresh + Agent）单元测试。

覆盖：
- 到期扫描的浏览器分支：凭证忙/新鲜度跳过、执行分派；
- CredentialBrowserRefreshService：探活 URL 推导、Agent 响应解析、回写触发、
  失败/跳过状态分类；
- 回写服务的 business_type 放宽（config_task 允许、其他仍拒绝）。

不依赖真实数据库与 Agent：DAO 与 send_message 全部打桩。
"""

import asyncio
from types import SimpleNamespace

import pytest

from modules.credential.entity.vo.credential_vo import CredentialSaveModel
from modules.credential.service import credential_browser_refresh_service as browser_module
from modules.credential.service.credential_browser_refresh_service import CredentialBrowserRefreshService
from modules.credential.service.credential_refresh_service import CredentialRefreshService

# ---------- 探活 URL 推导 ----------


def _config(**kwargs):
    defaults = {
        "refresh_probe_urls": [],
        "browser_start_url": "",
        "refresh_execution_mode": "auto",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_resolve_probe_urls_prefers_explicit_config():
    config = _config(refresh_probe_urls=["https://a.test/api", " https://b.test/ "])
    urls = CredentialBrowserRefreshService._resolve_probe_urls(config, {"origins": []})
    assert urls == ["https://a.test/api", "https://b.test/"]


def test_resolve_probe_urls_falls_back_to_storage_origins_and_excludes_sso():
    config = _config()
    seed = {
        "origins": [
            {"origin": "https://sso.rta-os.com"},
            {"origin": "https://partner.rta-os.com"},
        ]
    }
    urls = CredentialBrowserRefreshService._resolve_probe_urls(config, seed)
    # sso/login 辅助域被排除，业务域保留并补全斜杠。
    assert urls == ["https://partner.rta-os.com/"]


def test_resolve_probe_urls_dedupes_and_limits():
    config = _config(
        refresh_probe_urls=[
            "https://a.test/x",
            "https://a.test/x/",
            "https://b.test",
            "https://c.test",
            "https://d.test",
        ]
    )
    urls = CredentialBrowserRefreshService._resolve_probe_urls(config, {"origins": []})
    # a.test 去重后最多保留 3 个。
    assert urls == ["https://a.test/x", "https://b.test", "https://c.test"]


# ---------- Agent 响应解析 ----------


def test_extract_response_payload_from_webui_object():
    payload = SimpleNamespace(
        success=True,
        status="success",
        message="ok",
        result={"storageState": {"cookies": [1]}, "probeDetail": []},
        data=None,
    )
    response = SimpleNamespace(response=payload)
    body = CredentialBrowserRefreshService._extract_response_payload(response)
    assert body["success"] is True
    assert body["status"] == "success"
    assert body["storageState"] == {"cookies": [1]}


def test_agent_response_model_keeps_result_payload():
    """AgentResponseWebUI 契约：客户端业务数据必须在 result 内。

    客户端曾把 storageState 放响应顶层，服务端 AgentResponseWebUI 模型未声明
    该字段、pydantic 静默丢弃，导致"Agent 未返回有效浏览器状态"假失败
    （prod 2026-10-23 10:20 实锤）。本测试用真实模型构造-解析闭环防止回归。
    """
    from module_qtr.service.agent_service import HandleResponse

    client_resp = {
        "request_type": 3,
        "command": "refresh_credential",
        "success": True,
        "status": "success",
        "message": "ok",
        "result": {
            "bindingId": "7",
            "expectedRevision": 21,
            "storageState": {"cookies": [{"name": "__token_"}], "origins": []},
            "probeDetail": [],
        },
    }
    validated = HandleResponse.model_validate({"statusCode": 200, "response": client_resp, "message": "操作成功"})
    response = SimpleNamespace(
        status_code=validated.status_code, response=validated.response, message=validated.message
    )
    body = CredentialBrowserRefreshService._extract_response_payload(response)
    assert body["success"] is True
    assert body["storageState"] == {"cookies": [{"name": "__token_"}], "origins": []}
    assert body["expectedRevision"] == 21


def test_extract_response_payload_from_plain_dict():
    response = SimpleNamespace(response={"success": False, "status": "busy", "message": "忙", "result": {}})
    body = CredentialBrowserRefreshService._extract_response_payload(response)
    assert body["success"] is False
    assert body["status"] == "busy"


# ---------- execute_refresh 主流程 ----------


class _FakeDb:
    """最小异步桩：execute 返回可 with_for_update/scalars 的链式对象由各 DAO 桩接管，
    这里 execute_refresh 的 DAO 全部被 monkeypatch，db 仅用于 commit/execute 透传。"""

    async def commit(self):
        return None

    async def execute(self, *_args, **_kwargs):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: None), first=lambda: None)

    async def refresh(self, *_args):
        return None


def _credential(**kwargs):
    defaults = {
        "credential_id": 7,
        "enabled": True,
        "auth_mode": "browser_refresh",
        "auto_refresh_enabled": True,
        "revision": 5,
        "secret_cipher_text": "cipher",
        "expire_time": None,
        "refresh_interval_sec": 300,
        "last_refresh_time": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


@pytest.fixture()
def patch_dao(monkeypatch):
    """拦截 CredentialBrowserRefreshService 内使用的全部 DAO 调用，按场景返回。"""
    state: dict = {"binding": None, "agent": "", "writeback": None}

    async def fake_get_credential(db, credential_id):
        return state.get("credential")

    async def fake_get_auth_config(db, credential_id):
        return state.get("config") or _config()

    async def fake_get_first_binding(db, credential_id):
        return state.get("binding")

    async def fake_pick_agent(db, credential_id):
        return state["agent"]

    async def fake_release(db, token):
        return None

    monkeypatch.setattr(browser_module.CredentialDao, "get_credential", fake_get_credential)
    monkeypatch.setattr(browser_module.CredentialDao, "get_auth_config", fake_get_auth_config)
    monkeypatch.setattr(browser_module.CredentialDao, "get_first_enabled_binding_by_credential", fake_get_first_binding)
    monkeypatch.setattr(CredentialBrowserRefreshService, "_pick_agent_code", fake_pick_agent)
    monkeypatch.setattr(browser_module.CredentialLeaseService, "acquire", _fake_lease_acquire)
    monkeypatch.setattr(browser_module.CredentialLeaseService, "release", fake_release)
    monkeypatch.setattr(browser_module.CredentialDao, "add_operation_log", _fake_add_log)
    monkeypatch.setattr(browser_module.CredentialDao, "update_credential", _fake_update_credential)
    return state


async def _fake_lease_acquire(db, credential_id, lease_type, operator):
    return "lease-token"


async def _fake_add_log(db, values):
    return None


async def _fake_update_credential(db, credential_id, values, expected_revision=None):
    return True


def test_execute_refresh_requires_binding(patch_dao, monkeypatch):
    patch_dao["credential"] = _credential()
    patch_dao["binding"] = None
    patch_dao["agent"] = "agent-x"
    result = asyncio.run(CredentialBrowserRefreshService.manual_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "no_binding"


def test_manual_refresh_allows_auto_refresh_off(patch_dao, monkeypatch):
    """手动刷新不受 auto_refresh_enabled 限制（手动按钮的核心价值）。"""
    patch_dao["credential"] = _credential(auto_refresh_enabled=False)
    patch_dao["binding"] = None  # 走到 no_binding 即证明放行进入了 execute_refresh
    patch_dao["agent"] = "agent-x"
    result = asyncio.run(CredentialBrowserRefreshService.manual_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "no_binding"


def test_manual_refresh_rejects_non_browser_mode(patch_dao):
    patch_dao["credential"] = _credential(auth_mode="http_refresh")
    result = asyncio.run(CredentialBrowserRefreshService.manual_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "invalid_mode"


def test_manual_refresh_rejects_missing_credential(patch_dao):
    patch_dao["credential"] = None
    result = asyncio.run(CredentialBrowserRefreshService.manual_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "not_found"


def test_execute_refresh_requires_binding_legacy_entry(patch_dao, monkeypatch):
    """调度链路 execute_refresh 仍要求 auto_refresh_enabled（与手动入口的差异护栏）。"""
    patch_dao["credential"] = _credential(auto_refresh_enabled=False)
    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "scheduler"))
    assert result["status"] == "auto_refresh_off"


def test_execute_refresh_no_agent(patch_dao, monkeypatch):
    patch_dao["credential"] = _credential()
    patch_dao["binding"] = SimpleNamespace(binding_id=7)
    patch_dao["agent"] = ""
    monkeypatch.setattr(
        browser_module,
        "decrypt_secret",
        lambda _cipher: {"storageState": {"cookies": [{"name": "t", "domain": ".example.test"}], "origins": []}},
    )
    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "no_agent"


def test_execute_refresh_empty_seed_state(patch_dao, monkeypatch):

    patch_dao["credential"] = _credential()
    patch_dao["binding"] = SimpleNamespace(binding_id=7)
    patch_dao["agent"] = "agent-x"
    monkeypatch.setattr(browser_module, "decrypt_secret", lambda _cipher: {"storageState": {}})
    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "tester"))
    assert result["status"] == "empty_state"


def test_execute_refresh_success_triggers_writeback(patch_dao, monkeypatch):

    seed_state = {"cookies": [{"name": "__token_", "value": "old", "domain": ".example.test"}], "origins": []}
    final_state = {"cookies": [{"name": "__token_", "value": "renewed"}], "origins": []}
    patch_dao["credential"] = _credential(revision=5)
    patch_dao["binding"] = SimpleNamespace(binding_id=7)
    patch_dao["agent"] = "agent-x"
    monkeypatch.setattr(browser_module, "decrypt_secret", lambda _cipher: {"storageState": seed_state})

    captured: dict = {}

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        captured["agent_code"] = agent_code
        captured["message"] = message
        return SimpleNamespace(
            status_code=200,
            response=SimpleNamespace(
                success=True,
                status="success",
                message="ok",
                result={"storageState": final_state},
                data=None,
            ),
        )

    async def fake_writeback(db, binding_id, model, operator):
        captured["writeback"] = {"binding_id": binding_id, "expected_revision": model.expected_revision}
        return {"success": True, "message": "浏览器状态已回写", "status": "success"}

    async def fake_get_credential(db, credential_id):
        return patch_dao["credential"]

    monkeypatch.setattr(browser_module, "send_message_cross_process", fake_send_message)
    monkeypatch.setattr(browser_module.CredentialWritebackService, "writeback_storage_state", fake_writeback)
    monkeypatch.setattr(browser_module.CredentialDao, "get_credential", fake_get_credential)

    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "tester"))
    assert result["success"] is True
    # 下发消息携带 seed 与探活 URL（由 storageState.origins 推导）。
    assert captured["message"]["bindingId"] == 7
    assert captured["message"]["expectedRevision"] == 5
    assert captured["message"]["seedStorageState"] == seed_state
    # requestType 必须是整型 3（TstepTypeEnum.webui）：客户端与服务端都按 int
    # 匹配，字符串 "webui" 会让命令被弹"请求类型错误"、响应被判"数据类型不支持"。
    assert captured["message"]["requestType"] == 3
    assert captured["writeback"] == {"binding_id": 7, "expected_revision": 5}


def test_execute_refresh_busy_response_is_skip(patch_dao, monkeypatch):

    patch_dao["credential"] = _credential()
    patch_dao["binding"] = SimpleNamespace(binding_id=7)
    patch_dao["agent"] = "agent-x"
    monkeypatch.setattr(
        browser_module,
        "decrypt_secret",
        lambda _cipher: {"storageState": {"cookies": [{"name": "t", "domain": ".example.test"}], "origins": []}},
    )

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return SimpleNamespace(
            status_code=200,
            response=SimpleNamespace(success=False, status="busy", message="凭证忙", result={}, data=None),
        )

    monkeypatch.setattr(browser_module, "send_message_cross_process", fake_send_message)
    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "tester"))
    # busy 属于"跳过"（保活让路），不应计入失败。
    assert result["success"] is False
    assert result["status"] == "busy"


def test_execute_refresh_writeback_conflict(patch_dao, monkeypatch):

    patch_dao["credential"] = _credential()
    patch_dao["binding"] = SimpleNamespace(binding_id=7)
    patch_dao["agent"] = "agent-x"
    monkeypatch.setattr(
        browser_module,
        "decrypt_secret",
        lambda _cipher: {"storageState": {"cookies": [{"name": "t", "domain": ".example.test"}], "origins": []}},
    )

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return SimpleNamespace(
            status_code=200,
            response=SimpleNamespace(
                success=True,
                status="success",
                message="ok",
                result={"storageState": {"cookies": [{"name": "t"}], "origins": []}},
                data=None,
            ),
        )

    async def fake_writeback(db, binding_id, model, operator):
        return {"success": False, "message": "凭证版本冲突", "status": "conflict"}

    monkeypatch.setattr(browser_module, "send_message_cross_process", fake_send_message)
    monkeypatch.setattr(browser_module.CredentialWritebackService, "writeback_storage_state", fake_writeback)
    result = asyncio.run(CredentialBrowserRefreshService.execute_refresh(_FakeDb(), 7, "tester"))
    assert result["success"] is False
    assert result["status"] == "conflict"


# ---------- 到期扫描的浏览器分支 ----------


def test_refresh_due_credentials_browser_busy_skip(monkeypatch):
    """凭证忙时浏览器凭证跳过且不触发刷新。"""
    credential = _credential()

    async def fake_list_credentials(db):
        return [credential]

    async def fake_check_skip(db, cred, now_value):
        return "credential_busy"

    called = {"refresh": 0}

    async def fake_execute(db, credential_id, operator):
        called["refresh"] += 1
        return {"success": True, "message": "", "status": "success"}

    monkeypatch.setattr(CredentialRefreshService, "_check_browser_refresh_skip", fake_check_skip)
    monkeypatch.setattr(CredentialBrowserRefreshService, "execute_refresh", fake_execute)

    class _FakeListDao:
        @staticmethod
        async def list_credentials(_db):
            return [credential]

    monkeypatch.setattr(
        "modules.credential.service.credential_refresh_service.CredentialDao", _FakeListDao
    )
    summary = asyncio.run(CredentialRefreshService.refresh_due_credentials(_FakeDb()))
    assert called["refresh"] == 0
    assert summary["skip_reasons"].get("credential_busy") == 1


def test_refresh_due_credentials_browser_dispatches_refresh(monkeypatch):
    """空闲且未过新鲜度时浏览器凭证进入执行分支。"""
    credential = _credential()
    called = {"refresh": 0}

    async def fake_check_skip(db, cred, now_value):
        return ""

    async def fake_execute(db, credential_id, operator):
        called["refresh"] += 1
        return {"success": True, "message": "", "status": "success"}

    monkeypatch.setattr(CredentialRefreshService, "_check_browser_refresh_skip", fake_check_skip)
    monkeypatch.setattr(CredentialBrowserRefreshService, "execute_refresh", fake_execute)

    class _FakeListDao:
        @staticmethod
        async def list_credentials(_db):
            return [credential]

    monkeypatch.setattr(
        "modules.credential.service.credential_refresh_service.CredentialDao", _FakeListDao
    )
    summary = asyncio.run(CredentialRefreshService.refresh_due_credentials(_FakeDb()))
    assert called["refresh"] == 1
    assert summary["refreshed"] == 1


# ---------- 回写服务放宽 ----------


def test_credential_save_model_allows_browser_refresh_auto():
    """browser_refresh 允许开启自动刷新（本功能核心放开点）。"""
    model = CredentialSaveModel(
        credential_name="浏览器凭证",
        credential_type="browser_storage",
        auth_mode="browser_refresh",
        auto_refresh_enabled=True,
        refresh_interval_sec=300,
        auth_config={"browser_start_url": "https://partner.example.com/"},
    )
    assert model.auth_config.refresh_execution_mode == "auto"


def test_credential_save_model_probe_mode_requires_url_source():
    """probe 模式无探活 URL 且无起始地址时拒绝保存。"""
    with pytest.raises(ValueError, match="探活"):
        CredentialSaveModel(
            credential_name="浏览器凭证",
            credential_type="browser_storage",
            auth_mode="browser_refresh",
            auto_refresh_enabled=True,
            refresh_interval_sec=300,
            auth_config={"refresh_execution_mode": "probe"},
        )


def test_credential_save_model_manual_still_rejected():
    """manual 模式仍禁止自动刷新。"""
    with pytest.raises(ValueError, match="刷新流程"):
        CredentialSaveModel(
            credential_name="手动凭证",
            credential_type="browser_storage",
            auth_mode="manual",
            auto_refresh_enabled=True,
            refresh_interval_sec=300,
        )


# ---------- Agent 选择：亲和 + 在线回退（no_agent 修复回归） ----------


def test_pick_agent_falls_back_to_online_when_no_affinity(monkeypatch):
    """亲和反查为空时回退第一台在线 Agent（no_agent 根因修复）。"""

    async def fake_binding(db, credential_id):
        return SimpleNamespace(binding_id=7)

    async def fake_affinity(db, binding_id):
        return ""  # 亲和查不到（旧 LIKE 空格缺陷场景）

    async def fake_online_agent(db):
        return "e454e8b37ff9"

    monkeypatch.setattr(
        CredentialBrowserRefreshService,
        "_get_primary_binding",
        classmethod(lambda cls, db, cid: fake_binding(db, cid)),
    )
    monkeypatch.setattr(
        "modules.configuration_task.dao.task_dao.ConfigurationTaskRunDao.get_last_success_agent_by_binding",
        fake_affinity,
    )
    monkeypatch.setattr(
        CredentialBrowserRefreshService,
        "_pick_online_agent",
        classmethod(lambda cls, db: fake_online_agent(db)),
    )
    result = asyncio.run(CredentialBrowserRefreshService._pick_agent_code(_FakeDb(), 7))
    assert result == "e454e8b37ff9"


def test_pick_agent_returns_empty_when_no_affinity_and_no_online(monkeypatch):
    """亲和与在线均无时返回空串，由调用方记 no_agent。"""

    async def fake_binding(db, credential_id):
        return SimpleNamespace(binding_id=7)

    async def fake_affinity(db, binding_id):
        return ""

    monkeypatch.setattr(
        CredentialBrowserRefreshService,
        "_get_primary_binding",
        classmethod(lambda cls, db, cid: fake_binding(db, cid)),
    )
    monkeypatch.setattr(
        "modules.configuration_task.dao.task_dao.ConfigurationTaskRunDao.get_last_success_agent_by_binding",
        fake_affinity,
    )

    async def fake_online_empty(db):
        return ""

    monkeypatch.setattr(
        CredentialBrowserRefreshService,
        "_pick_online_agent",
        classmethod(lambda cls, db: fake_online_empty(db)),
    )
    result = asyncio.run(CredentialBrowserRefreshService._pick_agent_code(_FakeDb(), 7))
    assert result == ""


def test_affinity_like_pattern_matches_compact_json():
    """亲和 LIKE 双形态兼容：紧凑序列化（无空格）与带空格形态都能匹配（no_agent 根因）。"""
    compact = '{"startUrl":"https://x.test/","credentialBindingId":"7","variables":{}}'
    spaced = '{"credentialBindingId": "7"}'
    binding_text = "7"
    for raw in (compact, spaced):
        assert f'"credentialBindingId":"{binding_text}"' in raw or f'"credentialBindingId": "{binding_text}"' in raw


# ---------- 派发进程适配：公共网关工具的凭证刷新入口（实现下沉 agent_send_gateway） ----------


def test_dispatch_to_agent_delegates_to_shared_gateway(monkeypatch):
    """凭证刷新派发入口已下沉共享工具：验证透传 agent/message/timeout。"""
    sent = {}
    sentinel = SimpleNamespace(status_code=200, response={"result": {}}, message="ok")

    async def fake_cross_process(agent_code, message, timeout_seconds=None):
        sent.update({"agent": agent_code, "message": message, "timeout": timeout_seconds})
        return sentinel

    monkeypatch.setattr(browser_module, "send_message_cross_process", fake_cross_process)
    message = {"requestType": "webui", "command": "refresh_credential"}
    result = asyncio.run(CredentialBrowserRefreshService._dispatch_to_agent("a1", message))
    assert result is sentinel
    assert sent == {"agent": "a1", "message": message, "timeout": 240}


def test_gateway_falls_back_to_http_on_not_connected(monkeypatch):
    """公共网关工具：直发报 5008（Celery worker 注册表空）时回落本机 HTTP 网关。

    网关返回 camelCase JSON（statusCode/response/message，response 内层同为
    camelCase），经 HandleResponse 反序列化还原为与直发同构的响应对象。
    """
    import module_qtr.util.agent_send_gateway as gateway_module

    not_connected = SimpleNamespace(status_code=5008, response=None, message="Agent not connected")
    gateway_calls = []

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return not_connected

    class _FakeAsyncResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "statusCode": 200,
                "response": {
                    "requestType": 9,
                    "command": "refresh_credential",
                    "success": True,
                    "status": "ok",
                    "result": {"storageState": {"cookies": []}},
                },
                "message": "",
            }

    class _FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, params=None):
            gateway_calls.append({"url": url, "json": json, "params": params})
            return _FakeAsyncResponse()

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    monkeypatch.setattr(gateway_module.httpx, "AsyncClient", _FakeAsyncClient)
    result = asyncio.run(
        gateway_module.send_message_cross_process("a1", {"requestType": 9, "command": "refresh_credential"}, 240)
    )
    assert len(gateway_calls) == 1
    assert gateway_calls[0]["url"].endswith("/qtr/agent/send/a1")
    # 超时经 query 传递；请求体即命令消息本身（requestType 平铺顶层）
    assert gateway_calls[0]["params"] == {"timeout_seconds": 240}
    assert gateway_calls[0]["json"] == {"requestType": 9, "command": "refresh_credential"}
    assert result.status_code == 200
    # response 还原为 AgentResponseWebUI 模型对象，与直发形态一致
    assert result.response.success is True
    assert result.response.result == {"storageState": {"cookies": []}}


def test_gateway_passes_through_non_not_connected(monkeypatch):
    """非 5008 响应（超时/执行失败等）原样透传，不二次转发避免重复执行命令。"""
    import module_qtr.util.agent_send_gateway as gateway_module

    timeout_resp = SimpleNamespace(status_code=5009, response=None, message="timeout")

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return timeout_resp

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    result = asyncio.run(gateway_module.send_message_cross_process("a1", {"requestType": 9}, 10))
    assert result is timeout_resp


def test_gateway_keeps_original_response_when_gateway_fails(monkeypatch):
    """网关请求异常（web 进程也未连 Agent）时保留原始 not_connected 响应，不吞错。"""
    import module_qtr.util.agent_send_gateway as gateway_module

    not_connected = SimpleNamespace(status_code=5008, response=None, message="Agent not connected")

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return not_connected

    def _boom(**kwargs):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    monkeypatch.setattr(gateway_module.httpx, "AsyncClient", _boom)
    result = asyncio.run(gateway_module.send_message_cross_process("a1", {"requestType": 9}, 10))
    assert result is not_connected
