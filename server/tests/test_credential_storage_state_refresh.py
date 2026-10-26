"""HTTP 刷新写回 storageState cookie（浏览器状态凭证的纯 HTTP 保活）单元测试。

场景：browser_storage / playwright_storage 投影凭证无法用既有 http_refresh
映射目标（headerValue/cookies）更新 storageState 内部 cookie，导致浏览器
凭证只能依赖 Agent 浏览器刷新。新增 storageState.cookies.<名称> 写回目标后，
纯 HTTP 请求拿到的新 token 即可滑进 storageState，任务执行链零改动。

rta-os 实测背景（2026-10-23）：__token_ 为 15 分钟滑动窗口（Max-Age=900），
业务接口响应 Set-Cookie 重新颁发，纯 httpx 请求即可续期。
"""

from modules.credential.util.credential_http_util import extract_response_secret


def _state_with_token(value: str, expires: float) -> dict:
    return {
        "storageState": {
            "cookies": [
                {
                    "name": "__token_", "value": value, "domain": ".rta-os.com", "path": "/",
                    "expires": expires, "httpOnly": True, "secure": True, "sameSite": "Lax",
                },
                {
                    "name": "dmall-locale", "value": "en_US", "domain": ".rta-os.com", "path": "/",
                    "expires": -1, "httpOnly": False, "secure": False, "sameSite": "Lax",
                },
            ],
            "origins": [
                {
                    "origin": "https://partner.rta-os.com",
                    "localStorage": [{"name": "user_id", "value": "1"}],
                    "indexedDB": [],
                }
            ],
        }
    }


class _FakeResponse:
    """最小 httpx.Response 桩：json() 与 Set-Cookie 多头。"""

    def __init__(self, set_cookies: list[str], payload: dict | None = None):
        self._set_cookies = set_cookies
        self._payload = payload or {}
        self.headers = _Headers(set_cookies)
        self.status_code = 200
        self.content = b"{}"

    def json(self):
        return self._payload


class _Headers:
    def __init__(self, set_cookies: list[str]):
        self._items = [("set-cookie", v) for v in set_cookies]

    def get_list(self, key):
        return [v for k, v in self._items if k.lower() == key.lower()]

    def get(self, key, default=None):
        values = self.get_list(key)
        return values[0] if values else default

    def items(self):
        return self._items


def test_extract_maps_response_cookie_into_storage_state():
    """storageState.cookies.<名> 映射：值更新、持久 cookie expires 推进、其余属性保留。"""
    secret = _state_with_token("old-token", 1000.0)
    sc = (
        '__token_="new-token"; Domain=rta-os.com; Max-Age=900; '
        "Expires=Mon, 26-Oct-2026 08:00:00 GMT; Path=/; Secure; HttpOnly"
    )
    response = _FakeResponse([sc])
    result, extracted = extract_response_secret(
        secret, response, {"storageState.cookies.__token_": "cookie:__token_"}
    )
    assert extracted is True
    token = next(c for c in result["storageState"]["cookies"] if c["name"] == "__token_")
    assert token["value"] == "new-token"
    # expires 被推进（不再是从前值 1000）
    assert token["expires"] != 1000.0 and token["expires"] > 1000.0
    # 其余属性与其它 cookie 不受影响
    assert token["domain"] == ".rta-os.com"
    locale = next(c for c in result["storageState"]["cookies"] if c["name"] == "dmall-locale")
    assert locale["value"] == "en_US" and locale["expires"] == -1
    assert result["storageState"]["origins"][0]["origin"] == "https://partner.rta-os.com"


def test_extract_appends_cookie_when_missing():
    """storageState 里没有目标 cookie 时新增兜底条目（带 expires，避免被浏览器丢弃）。"""
    secret = {"storageState": {"cookies": [], "origins": []}}
    response = _FakeResponse(['__token_="fresh"; Domain=rta-os.com; Max-Age=900; Path=/'])
    result, extracted = extract_response_secret(secret, response, {"storageState.cookies.__token_": "cookie:__token_"})
    assert extracted is True
    cookies = result["storageState"]["cookies"]
    assert len(cookies) == 1
    assert cookies[0]["name"] == "__token_" and cookies[0]["value"] == "fresh"
    assert cookies[0]["expires"] not in (None, -1)


def test_extract_rejects_object_value_for_single_cookie():
    """目标只允许单值：dict 值直接报错，防止整体覆盖语义被误用。"""
    import pytest

    secret = _state_with_token("old", 1000.0)
    response = _FakeResponse(['__token_="x"; Path=/'])
    with pytest.raises(ValueError, match="只能写入单个 Cookie 值"):
        extract_response_secret(secret, response, {"storageState.cookies.__token_": "cookies"})


def test_extract_without_rule_keeps_storage_state_untouched():
    """无映射规则时（extracted=False）storageState 原样保留（禁止隐式更新语义）。"""
    secret = _state_with_token("old", 1000.0)
    response = _FakeResponse(['__token_="sneaky"; Path=/'])
    result, extracted = extract_response_secret(secret, response, {})
    assert extracted is False
    token = next(c for c in result["storageState"]["cookies"] if c["name"] == "__token_")
    assert token["value"] == "old"
