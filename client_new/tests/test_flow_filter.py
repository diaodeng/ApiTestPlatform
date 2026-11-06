"""流量过滤规则测试：规则拆分、host 判定、ignore_hosts 推导、匹配。"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils.flow_filter import (
    derive_ignore_hosts,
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


def test_derive_ignore_hosts_only_host_rules():
    patterns = derive_ignore_hosts(".png,/health,img.rtacdn-os.com,*.uat-src.rtacdn-os.com")
    assert len(patterns) == 2
    # 按 mitmproxy 的匹配方式（re.search 匹配 host:port）验证行为，不锁定转义细节
    assert any(re.search(p, "img.rtacdn-os.com:443", re.I) for p in patterns)
    assert any(re.search(p, "uat-src.rtacdn-os.com:443", re.I) for p in patterns)
    assert not any(re.search(p, "/health:443", re.I) for p in patterns)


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