"""
工单 SG 提取字段映射工具（sgPull 字段映射纯函数）。

只放无副作用的纯函数：Service P 码提取、工单号查重归一化、OTRS 时间文本解析。
字段映射到内部模型走 sgPull.fieldMappings 配置（SN 同款机制），模块/状态/人员
归属由平台公共链路（detect_fields）解析，本文件不承载任何业务路由逻辑。
"""

import re
from datetime import datetime
from typing import Any


def extract_priority_level(service: str) -> str:
    """
    从 Service/优先级文本提取 P1-P4 优先级码。

    :param service: OTRS Service 字段值（如 "P3 INC"）。
    :return: P1/P2/P3/P4；未命中返回空串。
    """
    if not service:
        return ""
    match = re.search(r"P[1-4]", str(service).upper())
    return match.group(0) if match else ""


def normalize_ticket_no(ticket_no: Any) -> str:
    """
    工单号查重归一化（原脚本 normalize_ticket_no 同款）。

    实现过程：转整数比较消除零填充差异（00007955 与 7955 视为同一单），
    非数字原样返回（原脚本口径）。

    :param ticket_no: 工单号（任意来源）。
    :return: 归一化后的查重键。
    """
    if ticket_no is None:
        return ""
    text = str(ticket_no).strip()
    if not text:
        return ""
    try:
        return str(int(text))
    except ValueError:
        return text


def parse_otrs_datetime(value: Any) -> datetime | None:
    """
    解析 OTRS 页面时间文本为 datetime（失败返回 None）。

    OTRS Ticket Information 的 Created 形如 "10/27/2026 09:02 (Asia/Hong_Kong)"；
    兼容毫秒缺失的 "%m/%d/%Y %H:%M" 与带秒的 "%m/%d/%Y %H:%M:%S" 两种形态，
    时区括号部分剥离（页面渲染即当地时区，按原值入库不做时区换算，与原脚本口径一致）。

    :param value: OTRS 时间文本。
    :return: 解析结果；解析失败返回 None。
    """
    text = str(value or "").strip()
    if not text:
        return None
    # 剥掉尾部时区括号与 Solution Time 的相对时长前缀（取最后一个日期时间片段）
    match = re.search(
        r"(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?)",
        text,
    )
    if not match:
        return None
    candidate = match.group(1).strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
        try:
            return datetime.strptime(candidate, fmt)
        except ValueError:
            continue
    return None


def split_otrs_solution_time(value: Any) -> dict[str, str]:
    """
    拆分 OTRS Solution Time 文本为倒计时与绝对时间两个键（纯函数，无副作用）。

    OTRS Ticket Information 的 Solution Time 形如
    "-2 d 0 h 54 m 12/17/2026 15:55 (Asia/Hong_Kong)"：
    - 前段为相对倒计时（负值=已超期），是页面渲染时动态计算的，落库即失真；
    - 后段为 SLA 解决期限绝对时间点，可作为稳定值入库。

    :param value: Solution Time 原始文本（未配置 SLA 的单该行为空或键不存在）。
    :return: {"countdown": 相对倒计时文本或 "", "dueTime": 绝对时间文本或 ""}。
    """
    text = str(value or "").strip()
    if not text:
        return {"countdown": "", "dueTime": ""}
    # 倒计时前段：形如 "-2 d 0 h 54 m"（正负号、d/h/m 单位组合均可）
    countdown = ""
    countdown_match = re.match(
        r"^\s*(-?\s*\d+\s*d(?:\s*\d+\s*h)?(?:\s*\d+\s*m)?)",
        text,
        flags=re.IGNORECASE,
    )
    if countdown_match:
        countdown = re.sub(r"\s+", " ", countdown_match.group(1)).strip()
    # 绝对时间后段：取文本中的日期时间片段（与 parse_otrs_datetime 同款正则）
    due_time = ""
    due_match = re.search(r"(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?)", text)
    if due_match:
        due_time = due_match.group(1).strip()
    return {"countdown": countdown, "dueTime": due_time}
