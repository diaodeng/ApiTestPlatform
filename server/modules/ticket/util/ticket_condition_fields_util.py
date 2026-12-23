"""工单条件表达式字段构建工具。

将工单 ORM 实体转换为条件表达式求值用的字段字典，供自动推送条件、
群推送优先级路由条件、圈人规则等所有使用条件引擎的链路复用。
"""
from datetime import date, datetime

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_external_facts_service import (
    ExternalTicketFacts,
    TicketExternalFactsService,
)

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

    实现过程：
    1. 按 _CONDITION_FIELD_NAMES 从 ORM 实体取模型业务列（字段缺失按 None 处理，
       便于测试桩与部分加载场景）；
    2. 注入 status_name 工作流状态显示名；
    3. 从 extra_data.external_field_mapping 快照派生外部事实键（external_status_text/
       external_state_is_terminal 等），保证推送条件/路由条件/圈人规则三条 ORM 链路
       与人员映射规则链路（_build_assignment_condition_fields）字段集一致——
       外部终态（Canceled/Resolved 等）只存在于外部状态快照，不在内部 status 里，
       不注入则条件表达式无法按外部工单状态拦截（2026-12-23 取消老单批量发话题教训）；
    4. datetime/date 类型字段统一转为 ISO 字符串，确保与条件表达式中的
       字符串字面量（如 submit_time >= "2026-07-20"）可正常比较；
       ISO 格式字符串字典序等于时间序，>= / <= 比较结果正确。

    :param ticket: 工单 ORM 实体（字段缺失时按 None 处理，便于测试桩与部分加载场景）。
    :param status_name: 工作流状态显示名。
    :return: 条件表达式字段字典。
    """
    raw = {name: getattr(ticket, name, None) for name in _CONDITION_FIELD_NAMES}
    raw["status_name"] = str(status_name or "").strip()
    # 外部事实键：与人员映射规则链同源同口径（TicketExternalFactsService.from_mapping），
    # 不覆盖已有键（模型字段与快照键优先），extra_data 缺 external_field_mapping 时返回 None
    # 值键（None 与字符串比较安全返回 False，不会误命中）。
    external_facts = _extract_external_facts(getattr(ticket, "extra_data", None))
    if external_facts is not None:
        for key, value in external_facts.condition_fields().items():
            raw.setdefault(key, value)
    # 将 datetime/date 类型字段转为 ISO 字符串，确保与条件表达式中的字符串比较正常
    for key, value in raw.items():
        if isinstance(value, (datetime, date)):
            raw[key] = value.isoformat()
    return raw


def _extract_external_facts(extra_data) -> ExternalTicketFacts | None:
    """
    从工单 extra_data 提取外部事实；无快照时返回 None（不注入任何键）。

    实现过程：
    1. extra_data 非 dict 或无 external_field_mapping 快照时返回 None；
    2. 有快照时用 TicketExternalFactsService.from_mapping 按标准快照还原外部事实；
    3. source_system 取 external_sync.system 快照（snow_pull/sg_pull 等拉取链路各自独立），
       与 _build_assignment_condition_fields 的取值口径一致。

    :param extra_data: 工单 extra_data（dict 或 None）。
    :return: 外部事实对象；无快照返回 None。
    """
    if not isinstance(extra_data, dict):
        return None
    mapping = extra_data.get("external_field_mapping")
    if not isinstance(mapping, dict):
        return None
    source_snapshot = extra_data.get("external_sync") if isinstance(extra_data.get("external_sync"), dict) else {}
    source_system = str(source_snapshot.get("system") or "").strip()
    return TicketExternalFactsService.from_mapping(mapping, source_system)
