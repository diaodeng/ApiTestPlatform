"""Resolution SLA 解析与确定性选择；只处理值，不访问网络或数据库。"""

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TrackedSlaTicket:
    """本轮已跟踪工单快照，跨网络阶段不保留 ORM 事务。"""

    ticket_id: int
    ticket_no: str
    table: str
    sys_id: str
    extra_data: dict[str, Any]


@dataclass(frozen=True)
class ServiceNowSlaRecord:
    """SN 当前业务范围内的轻量工单事实，不携带内部流转状态。"""

    table: str
    sys_id: str
    ticket_no: str
    status_text: str


@dataclass(frozen=True)
class SlaCandidateSelection:
    """完整扫描后的候选与统计；上限只约束本轮实际刷新数量。"""

    tickets: list[TrackedSlaTicket]
    scanned_count: int = 0
    terminal_count: int = 0
    unmatched_count: int = 0
    conflict_count: int = 0
    matched_count: int = 0


@dataclass(frozen=True)
class ResolutionSla:
    """完整可读的 task_sla 事实，显示时间保持外部原文。"""

    sys_id: str
    task_id: str
    name: str
    active: bool
    stage: str
    start_time: str
    updated_time: str
    business_time_left: str


def snow_source_identity(extra_data: dict[str, Any]) -> tuple[str, ...]:
    """提取三种已存在来源结构的标识；仅比较身份，不比较其它域的并发变化。"""
    meta = extra_data.get("service_now_pull") or {}
    external = extra_data.get("external_sync") or {}
    source = external.get("source") or {}
    return tuple(
        str(value or "")
        for value in (
            meta.get("table"),
            meta.get("recordId"),
            external.get("sourceSystem"),
            external.get("sourceRecordId"),
            source.get("system"),
            source.get("recordId"),
        )
    )


def snow_source_references(extra_data: dict[str, Any]) -> set[tuple[str, str]]:
    """兼容新旧 SN 来源路径；历史多维表格的记录 ID 不作为 SN sys_id。"""
    table, record_id, system, legacy_id, nested_system, nested_id = snow_source_identity(extra_data)
    refs: set[tuple[str, str]] = set()
    if record_id:
        refs.add((table, record_id))
    if system == "snow_pull" and legacy_id:
        refs.add(("", legacy_id))
    if nested_system == "snow_pull" and nested_id:
        refs.add(("", nested_id))
    return refs


def validate_sla_identity(tracked: TrackedSlaTicket, ticket_no: str, extra_data: dict[str, Any]) -> None:
    """锁定后确认工单身份未变化；允许 legacy 同号关联，但不放宽并发来源校验。"""
    if ticket_no != tracked.ticket_no or snow_source_identity(extra_data) != snow_source_identity(tracked.extra_data):
        raise ValueError("工单编号或来源已变化，拒绝写入过期 SLA")


def read_sla_scalar(value: Any, *, display: bool = False) -> str:
    """读取 display_value=all 的原值或显示值，缺字段立即失败。"""
    if isinstance(value, dict):
        key = "display_value" if display else "value"
        if key not in value or value[key] is None:
            raise ValueError(f"SLA 字段缺少 {key}，可能受字段 ACL 限制")
        value = value[key]
    if value is None or not isinstance(value, (str, int, float, bool)):
        raise ValueError("SLA 字段结构不完整")
    return str(value)


def normalize_business_time_left(display: str, raw: str) -> str:
    """只将明确零时长归一为字符串 0，其余显示字符串原样保存。"""
    if not display.strip():
        raise ValueError("SLA business_time_left 显示值为空，不能覆盖成功快照")
    zero = re.fullmatch(r"0(?:\.0+)?(?:\s+seconds?)?", display.strip(), re.IGNORECASE)
    if zero or raw.strip() in {"0", "0.0", "1970-01-01 00:00:00", "00:00:00"}:
        return "0"
    return display


def parse_resolution_sla(record: dict[str, Any]) -> ResolutionSla:
    """严格校验字段可读性，防止 silent ACL 被当作无适用 SLA。"""
    required = ("sys_id", "task", "sla", "active", "stage", "start_time", "sys_updated_on", "business_time_left")
    if not isinstance(record, dict) or any(key not in record for key in required):
        raise ValueError("task_sla 缺少请求字段，可能受 silent ACL 限制")
    name = read_sla_scalar(record.get("sla.name", record["sla"]), display=True)
    sys_id = read_sla_scalar(record["sys_id"]).strip()
    task_id = read_sla_scalar(record["task"]).strip()
    active = read_sla_scalar(record["active"]).strip().lower()
    stage = read_sla_scalar(record["stage"]).strip().lower()
    if not sys_id or not task_id or not name.strip() or not stage or active not in {"true", "false", "1", "0"}:
        raise ValueError("task_sla 标识、名称或状态不可读")
    return ResolutionSla(
        sys_id=sys_id,
        task_id=task_id,
        name=name,
        active=active in {"true", "1"},
        stage=stage,
        start_time=read_sla_scalar(record["start_time"]),
        updated_time=read_sla_scalar(record["sys_updated_on"]),
        business_time_left=normalize_business_time_left(
            read_sla_scalar(record["business_time_left"], display=True),
            read_sla_scalar(record["business_time_left"]),
        ),
    )


def select_resolution_sla(rows: list[ResolutionSla], keywords: list[str]) -> ResolutionSla | None:
    """排除取消项，名称关键词大小写不敏感；active、开始时间、更新时间、ID 降序定序。"""
    candidates = [
        row
        for row in rows
        if row.stage not in {"cancelled", "canceled"}
        and any(keyword.casefold() in row.name.casefold() for keyword in keywords)
    ]
    return max(candidates, key=lambda row: (row.active, row.start_time, row.updated_time, row.sys_id), default=None)
