"""渲染环境探测测试：版本比较口径、探测结构、提示文本含下载地址。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui_web.utils.render_env import (
    WEBVIEW2_DOWNLOAD_URL,
    WEBVIEW2_MIN_VERSION,
    _version_at_least,
    confirm_continue_without_webview2,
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


def test_confirm_dialog_message_contains_download_url(monkeypatch):
    """弹窗文案必须包含官方下载地址（用户要求给出下载地址）。"""
    captured = {}

    class FakeUser32:
        @staticmethod
        def MessageBoxW(hwnd, text, title, style):
            captured["text"] = text
            return 6  # IDYES

    import types

    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(user32=FakeUser32()))
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)

    info = {
        "available": False, "version": "0", "channel": "",
        "via_env": False, "net_release": None, "net_ok": False,
    }
    assert confirm_continue_without_webview2(info) is True
    assert WEBVIEW2_DOWNLOAD_URL in captured["text"]
    assert "Evergreen" not in captured["text"] or "WebView2" in captured["text"]


def test_confirm_dialog_cancel_returns_false(monkeypatch):
    """用户选否（IDNO=7）时返回 False，调用方应退出启动。"""

    class FakeUser32:
        @staticmethod
        def MessageBoxW(hwnd, text, title, style):
            return 7  # IDNO

    import types

    fake_ctypes = types.SimpleNamespace(windll=types.SimpleNamespace(user32=FakeUser32()))
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)

    info = {
        "available": False, "version": "0", "channel": "",
        "via_env": False, "net_release": None, "net_ok": False,
    }
    assert confirm_continue_without_webview2(info) is False
