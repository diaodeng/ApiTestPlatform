"""定时任务 cron 表达式归一化解析测试。

覆盖 Quartz 遗留语法向 Celery 兼容语法的转换：
- "数字/步长"（如 0/1）必须转换为 "数字-上限/步长"（如 0-23/1）
- 原生 `*/step`、`a-b/step` 保持不变
- Quartz 6/7 位表达式的秒字段与星期字段转换
"""

import pytest

from module_task.celery_schedule_parser import (
    normalize_cron_expression,
    parse_cron_to_schedule,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # 用户报告场景：每小时执行一次，旧组件生成 0/1 形式
        ("0 0/1 * * *", "0 0-23/1 * * *"),
        # 每 2 小时
        ("0 0/2 * * *", "0 0-23/2 * * *"),
        # 分钟字段步长 + 小时字段起点步长混用
        ("*/5 0/1 * * *", "*/5 0-23/1 * * *"),
        # 日字段"从1号每3天"（Quartz 遗留）
        ("0 9 1/3 * *", "0 9 1-31/3 * *"),
        # 月字段"从1月每3月"（Quartz 遗留）
        ("0 0 1 1/3 *", "0 0 1 1-12/3 *"),
        # 新版组件生成的"起点-上限/步长"应原样保留
        ("0 9 1-31/3 * *", "0 9 1-31/3 * *"),
        # Celery 原生 */step 保持不变
        ("0 0 1 */3 *", "0 0 1 */3 *"),
        # 多字段混合
        ("0/10 8-18/2 1 1 1-5", "0-59/10 8-18/2 1 1 1-5"),
        # 普通表达式不受影响
        ("30 8 1 1 *", "30 8 1 1 *"),
    ],
)
def test_normalize_converts_quartz_step_to_range_step(raw, expected):
    """遗留"数字/步长"形式必须转换为 Celery 支持的"数字-上限/步长"形式。"""
    assert normalize_cron_expression(raw) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "0 0/1 * * *",
        "0 0/2 * * *",
        "*/5 0/1 * * *",
        "0 9 1/3 * *",
        "0 0 1 1/3 *",
        "0/10 8-18/2 1 1 1-5",
        "0 9 1-31/3 * *",
    ],
)
def test_parse_legacy_step_expression_succeeds(expression):
    """含遗留"数字/步长"的表达式必须能被解析为 Celery schedule（此前直接抛异常）。"""
    schedule = parse_cron_to_schedule(expression)
    assert schedule is not None


def test_parse_legacy_step_semantics_equal_native_range():
    """转换后的表达式与手写原生区间的语义必须一致。"""
    legacy = parse_cron_to_schedule("0 0/2 * * *")
    native = parse_cron_to_schedule("0 0-23/2 * * *")
    assert set(legacy.hour) == set(native.hour) == {0, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22}


def test_normalize_quartz_week_field_to_celery():
    """6 位 Quartz 表达式的星期 1=周日…7=周六 应转换为 Celery 0=周日…6=周六（数字-1）。"""
    assert normalize_cron_expression("0 0 9 * * 1") == "0 9 * * 0"
    assert normalize_cron_expression("0 0 9 * * 2") == "0 9 * * 1"
    assert normalize_cron_expression("0 0 9 * * 2-6") == "0 9 * * 1-5"
    assert normalize_cron_expression("0 0 9 * * 7") == "0 9 * * 6"
    assert normalize_cron_expression("0 0 9 * * 0") == "0 9 * * 0"


def test_normalize_celery_week_field_passthrough():
    """5 位表达式的星期字段仅做 7→0 归一化，其余透传。"""
    assert normalize_cron_expression("0 9 * * 1-5") == "0 9 * * 1-5"
    assert normalize_cron_expression("0 9 * * 7") == "0 9 * * 0"


def test_normalize_quartz_six_field():
    """6 位 Quartz 表达式秒字段固定为 0 时可归一化为 5 位。"""
    assert normalize_cron_expression("0 0/1 * * * ?") == "0-59/1 * * * *"


def test_normalize_rejects_invalid_inputs():
    """秒字段非 0、年份字段、L/W/# 语法必须拒绝。"""
    with pytest.raises(ValueError):
        normalize_cron_expression("30 0 0/1 * * ?")
    with pytest.raises(ValueError):
        normalize_cron_expression("0 0 0/1 * * ? 2026")
    with pytest.raises(ValueError):
        normalize_cron_expression("0 9 L * *")
    with pytest.raises(ValueError):
        normalize_cron_expression("")


def test_parse_5_field_ignores_day_week_conflict_marker():
    """日/周字段中的 Quartz 占位符 ? 应按 * 处理。"""
    assert normalize_cron_expression("0 9 ? * *") == "0 9 * * *"
    assert normalize_cron_expression("0 9 * * ?") == "0 9 * * *"
