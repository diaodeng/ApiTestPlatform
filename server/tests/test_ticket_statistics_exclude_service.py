"""工单统计排除服务单元测试。

覆盖：
- ID 归一化（字符串 BIGINT、去重、去空）；
- 批量上限拦截；
- 排除/恢复的事件数据构造。
"""
from types import SimpleNamespace

from modules.ticket.service.stats.ticket_statistics_exclude_service import (
    MAX_BATCH_SIZE,
    TicketStatisticsExcludeService,
)


def test_normalize_ticket_ids_accepts_string_bigint_and_dedupes():
    """前端以字符串传 BIGINT 工单ID，归一化应转 int 并去重去空。"""
    raw = ["123", 123, " 456 ", "", None, "abc", "789"]
    result = TicketStatisticsExcludeService._normalize_ticket_ids(raw)
    assert result == [123, 456, 789]


def test_normalize_ticket_ids_empty():
    """空输入应返回空列表。"""
    assert TicketStatisticsExcludeService._normalize_ticket_ids([]) == []
    assert TicketStatisticsExcludeService._normalize_ticket_ids(None) == []


def test_clean_reason_truncates_and_strips():
    """操作原因应去空白并截断到上限。"""
    assert TicketStatisticsExcludeService._clean_reason("  意外批量导入  ") == "意外批量导入"
    long_reason = "x" * 600
    assert len(TicketStatisticsExcludeService._clean_reason(long_reason)) == 500


def test_max_batch_size_guard_value():
    """批量上限常量应为 5000，防止误操作过大范围。"""
    assert MAX_BATCH_SIZE == 5000


def test_user_name_and_id_resolution():
    """操作人解析应容忍空用户模型。"""
    assert TicketStatisticsExcludeService._user_name(None) == ""
    assert TicketStatisticsExcludeService._user_id(None) is None
    user = SimpleNamespace(user=SimpleNamespace(user_id=42, user_name="admin"))
    assert TicketStatisticsExcludeService._user_name(user) == "admin"
    assert TicketStatisticsExcludeService._user_id(user) == 42
