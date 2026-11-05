"""本地文件 Mock 测试：规则匹配口径、附加响应头解析、文件缓存失效、配置模型兼容。"""

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import LocalMockRuleModel, MitmProxyConfigModel
from services.mitmproxy_service.local_mock import (
    build_local_mock_headers,
    local_mock_file_cache,
    match_local_mock_rule,
    parse_extra_headers,
)


def make_rule(**kwargs) -> LocalMockRuleModel:
    """构造测试规则：默认 contains / ANY / enabled。"""
    defaults = dict(path="/pos/goods", match_type="contains", method="ANY", enabled=True)
    defaults.update(kwargs)
    return LocalMockRuleModel(**defaults)


# ===== 规则匹配口径 =====


def test_match_contains_default():
    """contains 为默认口径：路径含关键字即命中，query 不参与匹配。"""
    rule = make_rule(path="/pos/goods")
    assert match_local_mock_rule([rule], "GET", "/pos/goods/list?shopId=1") is rule


def test_match_exact():
    """exact：完全相等才命中，前缀不算。"""
    rule = make_rule(path="/pos/goods", match_type="exact")
    assert match_local_mock_rule([rule], "GET", "/pos/goods") is rule
    assert match_local_mock_rule([rule], "GET", "/pos/goods/list") is None


def test_match_prefix():
    """prefix：以关键字开头即命中。"""
    rule = make_rule(path="/pos/goods", match_type="prefix")
    assert match_local_mock_rule([rule], "GET", "/pos/goods/list") is rule
    assert match_local_mock_rule([rule], "GET", "/api/pos/goods") is None


def test_match_regex():
    """regex：search 语义，任意位置匹配即可。"""
    rule = make_rule(path=r"/goods/\d+", match_type="regex")
    assert match_local_mock_rule([rule], "GET", "/pos/goods/12345/detail") is rule


def test_match_regex_invalid_skipped():
    """正则编译失败应跳过该规则不抛异常，后续规则继续匹配。"""
    bad = make_rule(path="([invalid", match_type="regex", name="bad")
    good = make_rule(path="/pos/goods", name="good")
    assert match_local_mock_rule([bad, good], "GET", "/pos/goods") is good


def test_match_case_insensitive():
    """路径匹配忽略大小写。"""
    rule = make_rule(path="/POS/Goods")
    assert match_local_mock_rule([rule], "GET", "/pos/goods/LIST") is rule


def test_match_method_filter():
    """指定方法时严格比较，ANY 不限。"""
    rule = make_rule(path="/pos/goods", method="POST")
    assert match_local_mock_rule([rule], "POST", "/pos/goods") is rule
    assert match_local_mock_rule([rule], "GET", "/pos/goods") is None
    any_rule = make_rule(path="/pos/goods", method="ANY")
    assert match_local_mock_rule([any_rule], "DELETE", "/pos/goods") is any_rule


def test_match_disabled_and_empty_skipped():
    """停用规则与空路径规则不参与匹配；按顺序取首条命中。"""
    disabled = make_rule(path="/pos/goods", enabled=False)
    first = make_rule(path="/pos/goods", name="first")
    second = make_rule(path="/pos/goods", name="second")
    assert match_local_mock_rule([disabled, first, second], "GET", "/pos/goods") is first
    assert match_local_mock_rule([make_rule(path="")], "GET", "/pos/goods") is None


def test_match_empty_rules():
    """空规则列表返回 None。"""
    assert match_local_mock_rule([], "GET", "/pos/goods") is None
    assert match_local_mock_rule(None, "GET", "/pos/goods") is None


# ===== 附加响应头解析 =====


def test_parse_extra_headers_both_separators():
    """k: v 与 k=v 两种行内写法均可解析，空行跳过。"""
    headers = parse_extra_headers("X-A: 1\n\nX-B=2\ninvalid-line")
    assert headers == [("X-A", "1"), ("X-B", "2")]


def test_build_headers_content_type_and_skip_dup():
    """响应格式写入 content-type；附加头中同名 content-type 被忽略。"""
    rule = make_rule(content_type="text/html", extra_headers="content-type=application/json\nX-Tag=local")
    headers = [(k.decode(), v.decode()) for k, v in build_local_mock_headers(rule)]
    assert headers[0] == ("content-type", "text/html")
    assert ("X-Tag", "local") in headers
    assert sum(1 for k, _ in headers if k.lower() == "content-type") == 1


def test_build_headers_empty_content_type_fallback():
    """响应格式为空时兜底 application/json。"""
    rule = make_rule(content_type="")
    headers = [(k.decode(), v.decode()) for k, v in build_local_mock_headers(rule)]
    assert headers[0] == ("content-type", "application/json")


# ===== 文件缓存 =====


def test_file_cache_reuses_until_mtime_changes(tmp_path: Path):
    """缓存命中复用；文件被编辑（mtime/size 变化）后自动读新内容。"""
    file_path = tmp_path / "mock.json"
    file_path.write_bytes(b'{"v":1}')
    local_mock_file_cache.invalidate()

    assert local_mock_file_cache.get_or_load(str(file_path)) == b'{"v":1}'

    # mtime 精度可能不足，显式触碰文件确保 stat 变化
    time.sleep(0.05)
    file_path.write_bytes(b'{"v":2,"more":true}')
    os.utime(file_path, (time.time() + 1, time.time() + 1))

    assert local_mock_file_cache.get_or_load(str(file_path)) == b'{"v":2,"more":true}'


def test_file_cache_missing_file_raises(tmp_path: Path):
    """文件不存在应抛出原始异常（由调用方转 500 响应）。"""
    local_mock_file_cache.invalidate()
    with pytest.raises(OSError):
        local_mock_file_cache.get_or_load(str(tmp_path / "not_exist.json"))


# ===== 配置模型 =====


def test_config_model_defaults_and_compat():
    """新字段默认关闭；模型 extra=allow，旧配置文件（无新字段）可正常加载。"""
    config = MitmProxyConfigModel()
    assert config.local_mock_enabled is False
    assert config.local_mock_rules == []

    old_config = MitmProxyConfigModel.model_validate({"port": 9080, "is_mock": True})
    assert old_config.port == 9080
    assert old_config.local_mock_enabled is False


def test_rule_model_roundtrip():
    """规则模型可从字典构造并回转，前端传入 camelCase 之外的字段不报错。"""
    rule = LocalMockRuleModel.model_validate({
        "id": "1", "name": "套餐", "path": "/a/b", "file_path": "D:/x.json",
        "unknown_field": 123,
    })
    assert rule.enabled is True
    assert rule.status_code == 200
