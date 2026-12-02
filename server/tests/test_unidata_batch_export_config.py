"""大数据批量导出配置服务与完成回调机制单元测试。

覆盖：配置合并/钳制/非法回退、runner 主循环引用登记、终态回调注册与触发
（真实事件循环内执行，回调异常互不影响、注册表触发后清空）。
"""

import asyncio

import pytest

from modules.unidata.service import unidata_batch_export_runner as runner
from modules.unidata.service.unidata_batch_export_config_service import (
    MAX_RETAIN_HOURS,
    MAX_TARGET_ROWS_LIMIT,
    MIN_TARGET_ROWS,
    UnidataBatchExportConfigService,
)

# ======================================================================
# 配置服务
# ======================================================================


def test_config_merge_defaults_when_absent():
    """未配置（None）时返回默认值：上限 1000 万、保留 24h。"""
    config = UnidataBatchExportConfigService._merge_config(None)
    assert config["maxTargetRows"] == 10_000_000
    assert config["fileRetainHours"] == 24


def test_config_merge_clamps_out_of_range():
    """越界值钳制到硬边界（下限 1 万 / 上限 1 亿；保留期 1h~720h）。"""
    config = UnidataBatchExportConfigService._merge_config('{"maxTargetRows": 500, "fileRetainHours": 99999}')
    assert config["maxTargetRows"] == MIN_TARGET_ROWS
    assert config["fileRetainHours"] == MAX_RETAIN_HOURS
    config2 = UnidataBatchExportConfigService._merge_config('{"maxTargetRows": 999999999}')
    assert config2["maxTargetRows"] == MAX_TARGET_ROWS_LIMIT


def test_config_merge_invalid_json_falls_back():
    """JSON 解析失败回退默认值，不抛异常。"""
    config = UnidataBatchExportConfigService._merge_config("不是JSON")
    assert config["maxTargetRows"] == 10_000_000 and config["fileRetainHours"] == 24


def test_config_merge_ignores_unknown_keys():
    """未知配置键不进入结果（白名单合并）。"""
    config = UnidataBatchExportConfigService._merge_config('{"maxTargetRows": 20000000, "evil": 1}')
    assert config["maxTargetRows"] == 20_000_000
    assert "evil" not in config


# ======================================================================
# runner 主循环引用与完成回调
# ======================================================================


@pytest.fixture(autouse=True)
def _restore_runner_state():
    """用例前后恢复 runner 全局状态（主循环引用/回调注册表），避免用例间污染。"""
    original_loop = runner._MAIN_LOOP
    yield
    runner._MAIN_LOOP = original_loop
    runner._COMPLETION_CALLBACKS.clear()


def test_main_loop_register_and_get():
    """主循环引用登记/读取。"""
    runner.set_main_loop(None)
    assert runner.get_main_loop() is None
    sentinel = object()
    runner.set_main_loop(sentinel)
    assert runner.get_main_loop() is sentinel


async def test_completion_callback_invoked_and_cleared():
    """任务终态触发回调：参数透传、注册表清空、只触发一次。"""
    runner._COMPLETION_CALLBACKS.clear()
    received: list[dict] = []

    async def fake_callback(**kwargs):
        received.append(kwargs)

    runner.register_completion_callback(1001, fake_callback)
    runner.register_completion_callback(1001, fake_callback)  # 同一任务注册两次回调都应执行
    runner._notify_completion(
        task_id=1001, status="COMPLETED", error_message="", file_path="/tmp/x.zip", file_rows=42
    )
    # _notify_completion 以 create_task 调度回调，让出事件循环等待执行完成
    await asyncio.sleep(0.05)
    assert len(received) == 2
    assert received[0]["task_id"] == 1001 and received[0]["status"] == "COMPLETED"
    assert received[0]["file_rows"] == 42 and received[0]["file_path"] == "/tmp/x.zip"
    # 注册表已清空：再次通知无回调（幂等防重）
    runner._notify_completion(task_id=1001, status="COMPLETED", error_message="", file_path="", file_rows=0)
    await asyncio.sleep(0.05)
    assert len(received) == 2


async def test_completion_callback_exception_isolated():
    """单个回调异常不影响其余回调执行。"""
    runner._COMPLETION_CALLBACKS.clear()
    ok_calls: list[int] = []

    async def bad_callback(**kwargs):
        raise RuntimeError("回调炸了")

    async def good_callback(**kwargs):
        ok_calls.append(kwargs["task_id"])

    runner.register_completion_callback(2002, bad_callback)
    runner.register_completion_callback(2002, good_callback)
    runner._notify_completion(task_id=2002, status="FAILED", error_message="boom", file_path="", file_rows=0)
    await asyncio.sleep(0.05)
    assert ok_calls == [2002]
