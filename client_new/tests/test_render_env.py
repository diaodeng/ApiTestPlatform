"""渲染环境探测测试：版本比较口径、探测结构、Edge 路径探测。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui_web.utils.render_env import (
    WEBVIEW2_DOWNLOAD_URL,
    WEBVIEW2_MIN_VERSION,
    _version_at_least,
    detect_edge_browser,
    detect_webview2_runtime,
)


def test_version_compare_boundary():
    """版本比较：等于/高于/低于最低要求的判定正确。"""
    assert _version_at_least("120.0.1.2", "86.0.622.0") is True
    assert _version_at_least("86.0.622.0", "86.0.622.0") is True
    assert _version_at_least("85.9.9.9", "86.0.622.0") is False
    assert _version_at_least("86.0.621.9", "86.0.622.0") is False
    assert _version_at_least("86.0.622", "86.0.622.0") is True  # 段数少时按已有段比较


def test_version_compare_invalid_segment():
    """非数字段按不可用处理。"""
    assert _version_at_least("abc", "86.0") is False


def test_detect_runtime_returns_expected_shape():
    """探测返回结构完整（Windows 上应能读到本机 WebView2，非 Windows 标记可用）。"""
    info = detect_webview2_runtime()
    assert set(info.keys()) == {"available", "version", "channel", "via_env", "net_release", "net_ok"}
    assert isinstance(info["available"], bool)


def test_detect_edge_browser_returns_string():
    """Edge 路径探测：返回字符串，未安装时为空串（本机装有 Edge 则为合法 exe 路径）。"""
    path = detect_edge_browser()
    assert isinstance(path, str)
    if path:
        assert path.lower().endswith("msedge.exe")
        assert Path(path).is_file()


def test_download_url_constant_valid():
    """官方下载地址常量保持可引用（日志与文档共用）。"""
    assert WEBVIEW2_DOWNLOAD_URL.startswith("https://")
    assert WEBVIEW2_MIN_VERSION.count(".") == 3
