"""两种来源共享的类型与 SLA 快照格式。"""

from datetime import datetime, timezone
from typing import Any

SN_SLA_KEYS = (
    "resolutionBusinessTimeLeft",
    "resolutionSlaFetchedAt",
    "resolutionSlaDueAt",
    "resolutionSlaRemainingSeconds",
    "slaName",
    "slaDueAt",
    "slaCountdown",
    "slaRemainingSeconds",
    "slaTimeBasis",
    "slaDueAtEstimated",
    "slaFetchedAt",
    "slaOverdue",
    "slaRawText",
)


def ticket_type_fields(raw: str) -> dict[str, str]:
    """保留原始值，识别两类常用工单，未知类型不猜测。"""
    raw = raw.strip()
    code = raw.casefold().replace(" ", "_")
    if code == "sc_task":
        code = "service_request"
    label = {"incident": "Incident", "service_request": "Service Request"}.get(code, raw)
    return {"externalTicketType": code, "externalTicketTypeName": label, "externalTicketTypeRaw": raw}


def sla_fields(
    *,
    due: datetime | None,
    seconds: int | None,
    fetched: datetime,
    raw: str,
    name: str,
    business: bool,
    overdue: bool | None = None,
) -> dict[str, Any]:
    """统一使用带偏移的 ISO 时间、整数秒和固定倒计时文本，未知值不填零。"""
    countdown = None
    if seconds is not None:
        days, rest = divmod(abs(seconds), 86400)
        hours, rest = divmod(rest, 3600)
        minutes, remaining = divmod(rest, 60)
        countdown = f"{'-' if seconds < 0 else ''}{days}d {hours:02}h {minutes:02}m {remaining:02}s"
        if not business:
            overdue = seconds < 0
    return {
        "slaName": name or None,
        "slaDueAt": due.astimezone(timezone.utc).isoformat(timespec="seconds") if due else None,
        "slaCountdown": countdown,
        "slaRemainingSeconds": seconds,
        "slaTimeBasis": "business" if business else "calendar",
        "slaDueAtEstimated": business if due else None,
        "slaOverdue": overdue,
        "slaFetchedAt": fetched.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "slaRawText": raw or None,
    }
