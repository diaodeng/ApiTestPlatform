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
