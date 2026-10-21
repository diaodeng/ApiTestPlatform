"""开机自启（utils/auto_start）单元测试。

通过 monkeypatch 把模块级 _RUN_KEY / _VALUE_NAME 指到独立测试值，
避免测试污染真实 HKCU Run 键；winreg 操作全部走真实注册表（HKCU 可写）。
"""

import winreg

import pytest
import utils.auto_start as auto_start

# 测试专用 Run 键路径与值名（与真实 QTRClientNew 完全隔离）
_TEST_RUN_KEY = r"Software\QTRClientTest\RunTest"
_TEST_VALUE_NAME = "QTRClientNewTest"


@pytest.fixture(autouse=True)
def _patch_run_key(monkeypatch):
    """所有用例统一把 Run 键指向测试路径，并在结束后清理测试键。"""
    monkeypatch.setattr(auto_start, "_RUN_KEY", _TEST_RUN_KEY)
    monkeypatch.setattr(auto_start, "_VALUE_NAME", _TEST_VALUE_NAME)
    yield
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _TEST_RUN_KEY)
    except FileNotFoundError:
        pass


def _read_test_value() -> str:
    """直接读测试键原始值（绕过被测函数，用于断言写入内容）。"""
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _TEST_RUN_KEY, 0, winreg.KEY_QUERY_VALUE
        ) as key:
            value, _ = winreg.QueryValueEx(key, _TEST_VALUE_NAME)
            return str(value or "")
    except FileNotFoundError:
        return ""


def test_initial_state_disabled():
    """未写入过时查询应返回未启用（FileNotFoundError 语义归一）。"""
    assert auto_start.get_auto_start_enabled() is False


def test_enable_writes_quoted_exe_path(monkeypatch):
    """启用应把带引号的 exe 绝对路径写入注册表。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: True)
    auto_start.enable_auto_start()
    raw = _read_test_value()
    assert raw.startswith('"') and raw.endswith('"')
    assert raw.strip('"').lower().endswith(".exe")
    assert auto_start.get_auto_start_enabled() is True


def test_enable_rejected_in_source_mode(monkeypatch):
    """源码运行态（非 frozen）启用必须被拒绝，且不写注册表。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: False)
    with pytest.raises(RuntimeError):
        auto_start.enable_auto_start()
    assert _read_test_value() == ""


def test_disable_idempotent():
    """未启用时停用应幂等成功，不抛异常。"""
    auto_start.disable_auto_start()
    assert auto_start.get_auto_start_enabled() is False


def test_enable_then_disable_roundtrip(monkeypatch):
    """启用后停用应删干净值，注册表恢复无值状态。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: True)
    auto_start.enable_auto_start()
    assert auto_start.get_auto_start_enabled() is True
    auto_start.disable_auto_start()
    assert auto_start.get_auto_start_enabled() is False
    assert _read_test_value() == ""


def test_repair_rewrites_stale_path(monkeypatch):
    """已启用但注册表路径与当前 exe 不一致时，自愈应重写为当前路径。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: True)
    # 模拟用户挪动目录后残留的旧路径
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _TEST_RUN_KEY) as key:
        winreg.SetValueEx(
            key, _TEST_VALUE_NAME, 0, winreg.REG_SZ, r'"D:\old\location\QTRClientNew.exe"'
        )
    auto_start.repair_auto_start_path_if_needed()
    repaired = _read_test_value()
    assert "old" not in repaired.lower()
    assert repaired == f'"{str(auto_start.Path(auto_start.sys.executable).resolve())}"'


def test_repair_keeps_untouched_when_disabled(monkeypatch):
    """未启用时自愈不应写入任何值。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: True)
    auto_start.repair_auto_start_path_if_needed()
    assert _read_test_value() == ""


def test_repair_noop_in_source_mode(monkeypatch):
    """源码态自愈应直接返回，不读不写注册表。"""
    monkeypatch.setattr(auto_start, "is_frozen_client_runtime", lambda: False)
    # 即使真实 Run 键出现脏值也不应动它（这里只验证不抛异常即可）
    auto_start.repair_auto_start_path_if_needed()
