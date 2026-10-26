"""探活有效性断言评估（evaluate_probe_assertions）单元测试。

场景：浏览器凭证纯请求探活只看 HTTP 200 会误判（SPA 静态壳也返回 200，
rta-os 实测 2026-10-23）。配置探活断言后，服务端对 Agent 回传的探活响应
摘要（status / setCookies / headers / jsonBody）执行断言，全部通过才认定
探活有效；auto 模式失败转页面兜底，probe 模式直接判 session_invalid。

摘要结构由客户端采集（web_test_service._refresh_credential），本测试只覆盖
服务端评估语义，不依赖 httpx.Response。
"""

import pytest

from modules.credential.util.credential_http_util import evaluate_probe_assertions


def _entry(**overrides) -> dict:
    """构造单条探活响应摘要（与客户端回传契约同构）。"""
    entry = {
        "url": "https://manesc.rta-os.com/getCurrUserInfo",
        "status": 200,
        "setCookies": {"__token_": "fresh-token"},
        "headers": {"content-type": "application/json"},
        "jsonBody": {"code": 0, "message": "success", "data": {"userId": "1001"}},
    }
    entry.update(overrides)
    return entry


def test_empty_assertions_passes_without_probe_detail():
    """断言留空 = 旧行为（仅看 200），摘要缺失也不拦截。"""
    evaluate_probe_assertions([], [])
    evaluate_probe_assertions([{"url": "https://x", "status": 200}], [])


def test_cookie_assertion_passes_and_fails():
    """cookie:名 断言：Set-Cookie 有该名通过；无该名失败并报断言序号。"""
    evaluate_probe_assertions(
        [_entry()], [{"source": "cookie:__token_", "operator": "not_empty", "expected": None}]
    )
    with pytest.raises(ValueError, match="cookie:__token_"):
        evaluate_probe_assertions(
            [_entry(setCookies={})],
            [{"source": "cookie:__token_", "operator": "exists", "expected": None}],
        )


def test_json_and_status_assertions():
    """json:路径 与 status 来源按摘要字段取值评估。"""
    evaluate_probe_assertions(
        [_entry()],
        [
            {"source": "json:code", "operator": "equals", "expected": 0},
            {"source": "status", "operator": "equals", "expected": 200},
        ],
    )
    with pytest.raises(ValueError, match="json:code"):
        evaluate_probe_assertions(
            [_entry(jsonBody={"code": 401})],
            [{"source": "json:code", "operator": "equals", "expected": 0}],
        )


def test_any_url_passing_all_assertions_is_valid():
    """多探活 URL：任意一个通过全部断言即有效，失败的 URL 不影响整体判定。"""
    detail = [
        _entry(url="https://partner.rta-os.com/", setCookies={}, jsonBody={}),
        _entry(url="https://manesc.rta-os.com/getCurrUserInfo"),
    ]
    evaluate_probe_assertions(
        detail, [{"source": "cookie:__token_", "operator": "not_empty", "expected": None}]
    )


def test_all_urls_failing_assertions_raises_with_detail():
    """全部 URL 断言失败才整体抛错，错误信息带 URL 与失败原因。"""
    detail = [
        {"url": "https://partner.rta-os.com/", "status": 200, "setCookies": {}, "jsonBody": {}},
        _entry(setCookies={}),
    ]
    with pytest.raises(ValueError, match="探活有效性断言未通过"):
        evaluate_probe_assertions(
            detail, [{"source": "cookie:__token_", "operator": "exists", "expected": None}]
        )


def test_probe_error_entry_counts_as_failed():
    """探活异常条目（error 键）直接记为该 URL 失败；仅剩异常条目时整体判失败。"""
    detail = [{"url": "https://x", "error": "net::ERR_CONNECTION_RESET"}]
    with pytest.raises(ValueError, match="探活请求未完成"):
        evaluate_probe_assertions(
            detail, [{"source": "status", "operator": "equals", "expected": 200}]
        )


def test_empty_probe_detail_with_assertions_raises():
    """配置了断言但摘要为空：无法判定即视为无效（防旧 Agent 静默放行）。"""
    with pytest.raises(ValueError, match="探活响应摘要为空"):
        evaluate_probe_assertions(
            [], [{"source": "status", "operator": "equals", "expected": 200}]
        )


def test_model_like_assertions_supported():
    """断言条目支持 pydantic 模型形态（hasattr model_dump），与 HTTP 刷新断言一致。"""

    class _Stub:
        def __init__(self, source):
            self._data = {"source": source, "operator": "not_empty", "expected": None, "message": ""}

        def model_dump(self):
            return dict(self._data)

    evaluate_probe_assertions([_entry()], [_Stub("cookie:__token_")])
