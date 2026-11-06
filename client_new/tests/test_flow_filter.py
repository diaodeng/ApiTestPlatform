"""流量过滤规则测试：规则拆分、host 判定、匹配。

历史说明：master 曾在此将域名规则同步到 mitmproxy ignore_hosts（derive_ignore_hosts），
合并后该职责移交给独立的直通域名配置（services/mitmproxy_service/passthrough_domains.py）——
过滤是观察层（解密但不记录），直通是不解密直连，语义不混用。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.flow_filter import (
    is_host_rule,
    match_flow_rule,
    split_rules,
)


def test_split_rules_by_comma_and_newline():
    assert split_rules(".png, .jpg\n/img/a\n\nimg.rtacdn-os.com") == [
        ".png",
        ".jpg",
        "/img/a",
        "img.rtacdn-os.com",
    ]


def test_is_host_rule():
    assert is_host_rule("img.rtacdn-os.com") is True
    assert is_host_rule("*.rtacdn-os.com") is True
    assert is_host_rule(".png") is False
    assert is_host_rule("/health") is False
    assert is_host_rule("health") is False


def test_match_flow_rule_path_suffix():
    assert match_flow_rule("/static/app.js?v=1", "example.com", ".js") is True
    assert match_flow_rule("/static/app.css", "example.com", ".js") is False


def test_match_flow_rule_host():
    raw = "img.rtacdn-os.com"
    assert match_flow_rule("/20260706/abc_250x250", "img.rtacdn-os.com", raw) is True
    assert match_flow_rule("/20260706/abc_250x250", "uat-src.rtacdn-os.com", raw) is False


def test_match_flow_rule_host_wildcard_and_case():
    assert match_flow_rule("/x", "IMG.RTACDN-OS.COM", "*.rtacdn-os.com") is True


def test_match_flow_rule_path_substring_and_query_ignored():
    assert match_flow_rule("/hrm/heartbeat?x=1", "a.com", "heartbeat") is True
    assert match_flow_rule("/hrm/heart?x=heartbeat", "a.com", "heartbeat") is False