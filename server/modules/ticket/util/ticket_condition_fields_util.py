"""工单条件表达式字段构建工具。

将工单 ORM 实体转换为条件表达式求值用的字段字典，供自动推送条件、
群推送优先级路由条件、圈人规则等所有使用条件引擎的链路复用。
"""
from datetime import date, datetime

from modules.ticket.entity.do.ticket_do import Ticket

# 条件表达式可引用的工单字段名（与 Ticket 模型业务列一一对应）。
_CONDITION_FIELD_NAMES = (
    "ticket_id",
    "ticket_no",
    "ticket_url",
    "title",
    "description",
    "project_id",
    "merchant_name",
    "module_id",
    "module_name",
    "category_id",
    "category_name",
    "issue_type_id",
    "issue_type_name",
    "status",
    "customer_priority",
    "internal_priority",
    "severity",
    "source",
    "reporter_id",
    "reporter_name",
    "current_assignee_id",
    "current_assignee_name",
    "first_line_assignee_id",
    "first_line_assignee_name",
    "internal_owner_id",
    "internal_owner_name",
    "is_problem",
    "root_cause_type",
    "solution_type",
    "resolution_code",
    "resolution_name",
    "problem_pattern_code",
    "problem_pattern_name",
    "problem_pattern_confidence",
    "problem_pattern_source",
    "problem_pattern_verified",
    "issue_id",
    "issue_relation_type",
    "issue_confirmed",
    "affected_version_id",
    "planned_fix_version_id",
    "fixed_version_id",
    "released_version_id",
    "root_cause",
    "solution",
    "submit_time",
    "started_at",
    "resolved_at",
    "closed_at",
    "first_response_at",
    "processed_at",
    "released_at",
    "verified_at",
    "total_process_seconds",
    "tags",
    "del_flag",
    "create_by",
    "update_by",
)


def ticket_to_condition_fields(ticket: Ticket, *, status_name: str = "") -> dict:
    """
    将工单对象转为条件表达式求值用的字段字典。
    字段名与表达式中的引用名一致；status_name 为工作流状态显示名。

    :param ticket: 工单 ORM 实体（字段缺失时按 None 处理，便于测试桩与部分加载场景）。
    :param status_name: 工作流状态显示名。
    :return: 条件表达式字段字典。

    注意：datetime/date 类型字段统一转为 ISO 字符串，确保与条件表达式中的
    字符串字面量（如 submit_time >= "2026-07-20"）可正常比较。
    ISO 格式字符串字典序等于时间序，>= / <= 比较结果正确。
    """
    raw = {name: getattr(ticket, name, None) for name in _CONDITION_FIELD_NAMES}
    raw["status_name"] = str(status_name or "").strip()
    # 将 datetime/date 类型字段转为 ISO 字符串，确保与条件表达式中的字符串比较正常
    for key, value in raw.items():
        if isinstance(value, (datetime, date)):
            raw[key] = value.isoformat()
    return raw
