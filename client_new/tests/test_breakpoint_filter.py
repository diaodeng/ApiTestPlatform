"""断点匹配（过滤表达式 + 关键字兼容）与改写规则解析的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.http import Request, Response
from mitmproxy.test import tflow

from services.mitmproxy_service.helper_process import HelperRuntime
from services.mitmproxy_service.mock_handle import MockHandle, _flowfilter_matches


def _make_flow(host: str = "api.example.com", path: str = "/pos/token", method: str = "POST") -> object:
    """构造真实 mitmproxy 测试流（tflow 提供 hooks 所需的连接上下文）。"""
    flow = tflow.tflow()
    flow.request = Request.make(method, f"https://{host}{path}", b"")
    flow.response = None
    return flow


class _Cfg:
    """最小配置替身：断点开关与规则文本。"""

    def __init__(self, pattern: str, enabled: bool = True):
        self.breakpoint_enabled = enabled
        self.breakpoint_pattern = pattern


class TestBreakpointMatch:
    """断点匹配两种写法与兼容口径。"""

    def test_legacy_keyword_substring(self):
        """旧口径：关键字子串匹配（URL 或 path），逗号分隔多个。"""
        handle = MockHandle()
        flow = _make_flow(path="/pos/token", host="api.example.com")
        assert handle._is_breakpoint_match(_Cfg("/pos/token"), flow) is True
        assert handle._is_breakpoint_match(_Cfg("api.example.com,/other"), flow) is True
        assert handle._is_breakpoint_match(_Cfg("/nope,/other"), flow) is False

    def test_filter_expression_by_host_and_method(self):
        """~ 表达式：域名 + 方法组合命中。"""
        handle = MockHandle()
        flow = _make_flow(path="/pos/token", host="api.example.com", method="POST")
        assert handle._is_breakpoint_match(_Cfg("~d api.example.com & ~m POST"), flow) is True
        assert handle._is_breakpoint_match(_Cfg("~d api.example.com & ~m GET"), flow) is False

    def test_filter_expression_by_url(self):
        """~u 正则匹配 URL。"""
        handle = MockHandle()
        flow = _make_flow(path="/pos/token")
        assert handle._is_breakpoint_match(_Cfg("~u /pos/token"), flow) is True
        assert handle._is_breakpoint_match(_Cfg("~u /other/token"), flow) is False

    def test_mixed_lines_filter_and_keyword(self):
        """多行混合：关键字行与表达式行任一命中即暂停。"""
        handle = MockHandle()
        flow = _make_flow(path="/pos/token", host="api.example.com")
        pattern = "/never-match\n~d api.example.com"
        assert handle._is_breakpoint_match(_Cfg(pattern), flow) is True

    def test_invalid_filter_treated_as_no_match(self):
        """非法表达式按不命中处理，不抛异常中断链路。"""
        assert _flowfilter_matches("~nonexistent-filter-xyz", _make_flow()) is False
        handle = MockHandle()
        flow = _make_flow()
        # 非法表达式行不应导致整体匹配失败；合法关键字行仍生效
        assert handle._is_breakpoint_match(_Cfg("~badexpr[\n/pos/token"), flow) is True

    def test_disabled_or_empty(self):
        """开关关闭/规则为空不命中。"""
        handle = MockHandle()
        flow = _make_flow()
        assert handle._is_breakpoint_match(_Cfg("/pos/token", enabled=False), flow) is False
        assert handle._is_breakpoint_match(_Cfg(""), flow) is False


class TestModifyRuleParsing:
    """改写规则文本解析。"""

    def test_parse_lines_skip_blank_and_comment(self):
        rules = HelperRuntime._parse_modify_rules(
            "~u /api|X-Debug|1\n\n# 注释行\n  \n~d a.com|X-Token|"
        )
        assert rules == ["~u /api|X-Debug|1", "~d a.com|X-Token|"]

    def test_parse_empty(self):
        assert HelperRuntime._parse_modify_rules("") == []
        assert HelperRuntime._parse_modify_rules(None) == []

    def test_parsed_rules_accepted_by_mitmproxy_spec(self):
        """解析产物应能被 mitmproxy 的 spec 解析器接受（锁定分隔符在首字符的格式契约）。"""
        from mitmproxy.addons.modifyheaders import parse_modify_spec

        # 全部流量加头（首字符 / 作分隔符）；带过滤表达式（含 / 的 URL 换用 | 分隔）
        rules = HelperRuntime._parse_modify_rules("/X-Debug/1\n|~u /api/login|X-Trace|abc")
        parsed = [parse_modify_spec(rule, False) for rule in rules]
        assert parsed[0].subject == b"X-Debug" and parsed[0].replacement_str == "1"
        assert parsed[1].subject == b"X-Trace" and parsed[1].replacement_str == "abc"
        assert parsed[1].matches is not None

    def test_response_replaced_for_modify(self):
        """端到端：带响应的 flow 走断点匹配不受改写影响（断点只看请求侧规则）。"""
        handle = MockHandle()
        flow = _make_flow()
        flow.response = Response.make(200, b"{}")
        assert handle._is_breakpoint_match(_Cfg("~d api.example.com"), flow) is True
