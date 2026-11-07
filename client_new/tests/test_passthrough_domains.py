"""直通域名（TLS 层 ignore_hosts）配置转换的单元测试。"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.mitmproxy_service.passthrough_domains import (
    build_ignore_hosts,
    normalize_domain_token,
)


def _matches(regex: str, host: str) -> bool:
    """按 mitmproxy 的匹配语义（re.search + IGNORECASE）验证。"""
    return re.search(regex, host, re.IGNORECASE) is not None


def test_single_domain_matches_apex_and_subdomains():
    """单域名应命中裸域与全部子域，不误伤其他域。"""
    regex = build_ignore_hosts("example.com")[0]
    assert _matches(regex, "example.com:443")
    assert _matches(regex, "api.example.com:443")
    assert _matches(regex, "EXAMPLE.COM:8443")
    assert not _matches(regex, "notexample.com:443")
    assert not _matches(regex, "example.org:443")


def test_candidate_format_is_host_port():
    """mitmproxy 候选串固定为 host:port：正则必须兼容端口后缀。"""
    regex = build_ignore_hosts("example.com")[0]
    assert regex.endswith(r"(?::\d+)?$")


def test_ip_literal():
    """IP 字面量按 host:port 形式命中（无 SNI 场景）。"""
    regex = build_ignore_hosts("10.1.2.3")[0]
    assert _matches(regex, "10.1.2.3:443")
    assert not _matches(regex, "10.1.2.31:443")


def test_wildcard_prefix_and_segment():
    """``*.`` 前缀等价于裸域（含全部层级子域）；裸域中的段内 ``*`` 通配一段。"""
    regex = build_ignore_hosts("*.example.com")[0]
    assert _matches(regex, "api.example.com:443")
    assert _matches(regex, "a.b.example.com:443")  # 与裸域口径一致：含全部层级子域
    assert _matches(regex, "example.com:443")
    assert not _matches(regex, "notexample.com:443")

    regex2 = build_ignore_hosts("10.1.2.*")[0]
    assert _matches(regex2, "10.1.2.3:443")
    assert not _matches(regex2, "10.1.3.3:443")


def test_normalize_token_variants():
    """常见手误输入归一化：通配/前导点/协议头/路径/端口/大小写。"""
    assert normalize_domain_token(" *.Example.COM:443 ") == "example.com"
    assert normalize_domain_token(".a.com") == "a.com"
    assert normalize_domain_token("https://a.com/path") == "a.com"
    assert normalize_domain_token("A.COM/") == "a.com"


def test_multi_line_and_dedupe_preserve_order():
    """逗号/换行混排、去重保序、空 token 跳过。"""
    regexes = build_ignore_hosts("a.com, b.com\na.com\n\nc.com,")
    assert len(regexes) == 3
    assert regexes[0] != regexes[1] != regexes[2]


def test_empty_input_returns_empty():
    """空清单返回空列表（mitmproxy 默认全量拦截）。"""
    assert build_ignore_hosts("") == []
    assert build_ignore_hosts("  , \n ,") == []


def test_regex_compiles():
    """生成的所有正则必须可编译（escape 后必然合法，锁定该契约）。"""
    for regex in build_ignore_hosts("a.com,*.b.com,10.0.0.*"):
        re.compile(regex, re.IGNORECASE)
