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
class SlaTicketReference:
    """DAO 投影出的本地工单身份，不读取完整扩展 JSON。"""

    ticket_id: int
    ticket_no: str
    source_identity: tuple[str, ...]
    last_attempt_at: str


@dataclass(frozen=True)
class SlaRefreshCandidate:
    """轮转候选仅保留身份和排序键，刷新批次内再读取工单扩展数据。"""

    ticket_id: int
    ticket_no: str
    table: str
    sys_id: str
    source_identity: tuple[str, ...]
    last_attempt_at: str


@dataclass(frozen=True)
class SlaCandidateSelection:
    """完整扫描后的候选与统计；上限只约束本轮实际刷新数量。"""

    tickets: list[SlaRefreshCandidate]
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
    breached: bool | None = None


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
    return snow_references_from_identity(snow_source_identity(extra_data))


def snow_references_from_identity(identity: tuple[str, ...]) -> set[tuple[str, str]]:
    """由投影身份解析有效 SN 来源，与完整 JSON 解析共用同一规则。"""
    table, record_id, system, legacy_id, nested_system, nested_id = identity
    refs: set[tuple[str, str]] = set()
    if record_id:
        refs.add((table, record_id))
    if system == "snow_pull" and legacy_id:
        refs.add(("", legacy_id))
    if nested_system == "snow_pull" and nested_id:
        refs.add(("", nested_id))
    return refs


def validate_sla_identity(candidate: SlaRefreshCandidate, ticket_no: str, extra_data: dict[str, Any]) -> None:
    """锁定后确认工单身份未变化；允许 legacy 同号关联，但不放宽并发来源校验。"""
    if ticket_no != candidate.ticket_no or snow_source_identity(extra_data) != candidate.source_identity:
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
        breached={"true": True, "1": True, "false": False, "0": False}.get(
            read_sla_scalar(
                record.get("has_breached") if record.get("has_breached") is not None else ""
            ).strip().lower()
        ),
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


def business_time_left_to_seconds(business_time_left: str) -> int | None:
    """
    解析 SN business_time_left 文本为秒数（纯函数）。

    支持两种 SN 自带形态（task_sla 查询 display_value="all" 返回）：
    - 显示文本 "x d x h x m x s"（落库口径，normalize_business_time_left 归一零为 "0"）；
    - duration 原始值 "1970-01-01 00:00:xx" / "HH:MM:SS"（value 口径，1970 原点=零）。

    :param business_time_left: business_time_left 文本（"0"/"1 d 2 h 3 m"/"1970-01-01 00:05:00" 等）。
    :return: 剩余秒数（int）；无法解析返回 None。
    """
    text = str(business_time_left or "").strip()
    if not text:
        return None
    if text == "0":
        return 0
    # 形态一：display 文本 "x d x h x m [x s]"（单位可缺省组合）
    total = 0
    matched = False
    for amount, unit in re.findall(
        r"(\d+(?:\.\d+)?)\s*(d(?:ays?)?|h(?:ours?)?|m(?:inutes?)?|s(?:econds?)?)\b", text, flags=re.IGNORECASE,
    ):
        matched = True
        multiplier = {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit[0].lower()]
        total += float(amount) * multiplier
    if matched:
        return int(total)
    # 形态二：duration 原始值 "1970-01-01 HH:MM:SS"（1970 原点）或纯 "HH:MM:SS"
    duration_match = re.search(
        r"(?:1970-01-01\s+)?(\d{1,2}):(\d{2}):(\d{2})$",
        text,
    )
    if duration_match:
        hours, minutes, seconds = (int(part) for part in duration_match.groups())
        return hours * 3600 + minutes * 60 + seconds
    return None


def compute_sla_due_at(
    updated_time: str,
    business_time_left: str,
    now: Any = None,
) -> str | None:
    """
    按"采集时刻 + business 剩余时长"推算 SLA 截止时刻（纯函数，近似口径）。

    实现过程：SN task_sla 不暴露截止时刻字段（business calendar 动态计算），用
    SLA 记录最后更新时刻（sys_updated_on，SN 每次重算 business_time_left 时刷新）
    加上 business_time_left 秒数推算截止点。⚠️business time 按工作日历计（如周一至五
    9:00-18:00），跨非工作时段时推算结果比真实截止时刻偏晚，字段说明必须标注该误差。

    :param updated_time: task_sla.sys_updated_on（UTC "YYYY-MM-DD HH:MM:SS"）。
    :param business_time_left: 业务倒计时文本（解析失败返回空）。
    :param now: 当前时刻（可注入便于测试）；仅用于校验推算时刻异常久远时返回 None。
    :return: 截止时刻 ISO 文本（UTC）；入参不可解析返回 None。
    """
    from datetime import datetime, timedelta

    base_text = str(updated_time or "").strip()
    if not base_text:
        return None
    try:
        base = datetime.strptime(base_text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            base = datetime.fromisoformat(base_text)
        except ValueError:
            return None
    remaining = business_time_left_to_seconds(business_time_left)
    if remaining is None:
        # 明确的 0 秒仍可计算，无法解释的文本不能当作到期。
        return None
    due_at = base + timedelta(seconds=remaining)
    # 防御：入参给了 now 且推算时刻偏离当前超过 10 年，判定数据异常不落值
    if now is not None:
        try:
            current = now if isinstance(now, datetime) else datetime.fromisoformat(str(now))
            if abs((due_at - current).days) > 3650:
                return None
        except ValueError:
            pass
    return due_at.strftime("%Y-%m-%d %H:%M:%S")
