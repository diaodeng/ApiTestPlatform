"""飞书日志指令的原文核对、编号空间和时间解析。"""

import re
from datetime import date, datetime, time, timedelta

from modules.ticket.entity.vo.ticket_feishu_log_pull_vo import LogPullWords


class LogPullInputError(ValueError):
    """可直接回帖的业务校验提示。"""


def verify_words(words: LogPullWords, source: str) -> bool:
    """核对原文片段，不允许同一数字同时充当商家、门店、时间或机台。"""
    if words.ambiguous:
        raise LogPullInputError("检测到多个目标或时间，请每次只指定一家门店、一台机和一个时段。")
    remaining = source
    for name, value in (
        ("日期", words.date_text),
        ("时段", words.time_text),
        ("环境", words.environment),
        ("商家", words.vendor),
        ("门店", words.store_code),
        ("机台", words.pos_no),
    ):
        if not value:
            continue
        pattern = re.escape(value)
        if value.isascii() and value.isdigit():
            pattern = rf"(?<![0-9]){pattern}(?![0-9])"
        remaining, count = re.subn(pattern, "\x00", remaining, count=1, flags=re.I)
        if not count:
            raise LogPullInputError(f"无法从原文独立核实{name}，请明确写出并重新发送。")
    # 只有与当前编号相邻的独立 org_no / orgNo 标记才改变查询列，sap_org_no 不匹配。
    if not words.store_code:
        return False
    code = re.escape(words.store_code)
    marker = r"(?<![a-z0-9_])(?<!sap )org_?no(?![a-z_])"
    return bool(
        re.search(
            rf"(?:{marker}[\s:：=为是#]*{code}(?![0-9a-z])|(?<![0-9a-z]){code}\s*[（(]{marker}[)）])",
            source,
            re.I,
        )
    )


def parse_day(value: str, today: date) -> date:
    """相对日期以消息发送日为准，月日缺年、日缺年月时按当前年月解析。"""
    offsets = {"今天": 0, "今日": 0, "今早": 0, "今晚": 0, "昨天": 1, "昨日": 1, "昨晚": 1, "昨早": 1, "前天": 2}
    if value in offsets:
        return today - timedelta(days=offsets[value])
    matched = re.fullmatch(r"(?:(?:(\d{4})[-年/.])?(\d{1,2})[-月/.])?(\d{1,2})[日号]?", value)
    if not matched or (not matched[2] and not value.endswith(("号", "日"))):
        raise LogPullInputError("请明确日志日期，例如昨天、11号或 YYYY-MM-DD。")
    try:
        return date(int(matched[1] or today.year), int(matched[2] or today.month), int(matched[3]))
    except ValueError as exc:
        raise LogPullInputError("日志日期无效，请检查年月日。") from exc


def clock_time(text: str, period: str = "") -> tuple[time, str]:
    """解析 24 小时制、中文上下午、整点和半点。"""
    text = text.replace(" ", "").replace("：", ":")
    numbers = dict(zip("零一二三四五六七八九", range(10), strict=True))
    numbers["两"] = 2

    def digits(match: re.Match) -> str:
        """把中文钟点转成数字。"""
        raw = match[0]
        tens, sep, ones = raw.partition("十")
        if sep:
            return str(numbers.get(tens, 1) * 10 + numbers.get(ones, 0))
        return "".join(str(numbers[c]) for c in raw)

    text = re.sub("[一二两三四五六七八九十零]+", digits, text)
    match = re.fullmatch(
        r"(凌晨|早上|上午|中午|下午|晚上)?(\d{1,2})(?:(?:点|时)(半|\d{1,2}分?)?|:(\d{1,2})(?::(\d{1,2}))?)", text
    )
    if not match:
        raise LogPullInputError("请明确时间，例如上午10点到11点或 14:00-15:30。")
    period = match[1] or period
    hour = int(match[2])
    if period in ("下午", "晚上", "中午") and hour < 12 and not (period == "中午" and hour >= 10):
        hour += 12
    if period in ("凌晨", "晚上") and hour == 12:
        hour = 0
    minutes = 30 if match[3] == "半" else int((match[3] or match[4] or "0").rstrip("分"))
    try:
        return time(hour, minutes, int(match[5] or 0)), period
    except ValueError as exc:
        raise LogPullInputError("时分秒超出范围，请检查日志时间。") from exc


def resolve_period(day: str, interval: str, sent_at: datetime) -> tuple[datetime, datetime]:
    """只有日期时按全天，单点前后十分钟，跨午夜按自然日拆分。"""
    interval = interval.strip()
    recent = re.fullmatch(r"(?:最近|近|过去)(半小时|(\d{1,3})分钟)", interval)
    if recent and not day:
        minutes = int(recent[2] or 30)
        if minutes:
            return sent_at - timedelta(minutes=minutes), sent_at
    target = parse_day(day, sent_at.date())
    if target > sent_at.date():
        raise LogPullInputError("日志日期不能晚于消息发送日。")
    if not interval or interval in ("全天", "整天", "一整天"):
        return datetime.combine(target, time.min), datetime.combine(target, time(23, 59, 59))
    parts = re.split(r"\s*(?:到|至|[-~～—])\s*", interval.removeprefix("从"), maxsplit=1)
    if len(parts) == 2 and re.search(r"\d$", parts[0]) and "点" in parts[1] and ":" not in parts[0]:
        parts[0] += "点"
    inherited = "晚上" if day in ("昨晚", "今晚") else ""
    start, period = clock_time(parts[0].removesuffix("左右").removesuffix("附近"), inherited)
    begin = datetime.combine(target, start)
    if len(parts) == 1:
        return begin - timedelta(minutes=10), begin + timedelta(minutes=10)
    next_day = parts[1].startswith(("次日", "第二天", "翌日"))
    end_text = re.sub(r"^(次日|第二天|翌日)", "", parts[1])
    finish, _ = clock_time(end_text, "" if next_day else period)
    end = datetime.combine(target + timedelta(days=int(next_day)), finish)
    if end <= begin or end - begin > timedelta(days=1):
        raise LogPullInputError("结束时间应晚于开始时间且跨度不超过一天，跨天请写明次日。")
    return begin, end


def split_days(begin: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """外部接口按日期拉取，跨午夜时同步拆分拉取日期和截取范围。"""
    if begin.date() == end.date():
        return [(begin, end)]
    midnight = datetime.combine(end.date(), time.min)
    return [(begin, midnight - timedelta(seconds=1)), (midnight, end)]
