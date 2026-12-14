"""ServiceNow 评论聚合文本解析工具（纯函数，无数据库/网络副作用）。

背景：SN journal 底表 sys_journal_field 受表级 ACL 限制静默返回空（2026-12-10/12-14
两次实测定案），评论改从记录本体 Table API 读取 comments/work_notes 字段——该字段
在 sysparm_display_value=true 时返回"时间戳 - 人 (类型)"头部行拼接的聚合文本。

实测聚合文本形态（SCTASK000000672796，2026-12-14）：

    2026-12-09 12:39:23 - Romel Pagsibigan (Additional comments)
    Updated Region

    2026-12-08 17:49:57 - Ze Chen Quah (Additional comments)
    Attaching flat key images

本 util 只负责把聚合文本拆成结构化条目；查询、幂等入库在拉取服务评论同步段。
"""
import re
from dataclasses import dataclass, field
from typing import Any

# 头部行："2026-12-09 12:39:23 - Romel Pagsibigan (Additional comments)"
# 时间戳与人名之间用 " - " 分隔；类型括号在行尾（人名本身可能含括号，用贪婪匹配到最后的括号对）
_HEADER_PATTERN = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+-\s+(.+?)\s+\(([^()]*)\)\s*$"
)
# SN journal 类型 → 内部 element 口径
_ELEMENT_ALIASES = {
    "additional comments": "comments",
    "comments": "comments",
    "work notes": "work_notes",
    "work_notes": "work_notes",
}
# journal 类型展示文本（写入评论内容前缀不再使用，仅留痕/测试断言用）
ELEMENT_DISPLAY_NAMES = {
    "comments": "Additional comments",
    "work_notes": "Work notes",
}


@dataclass
class SnowParsedComment:
    """聚合文本拆出的单条评论条目。"""

    created_on: str  # SN 侧时间戳原文（YYYY-MM-DD HH:MM:SS，UTC 口径与界面一致）
    author: str  # 操作人显示名（如 Romel Pagsibigan / zquah@dairy-farm.com.my）
    raw_element: str  # SN 原始类型文本（如 Additional comments / Work notes / 未知类型）
    element: str  # 归一化类型：comments（外部可见）/ work_notes（内部）；未知类型归 comments
    content: str  # 评论正文（头部行之后的全部行，strip 首尾空白）
    content_hash: str = field(default="")


def normalize_journal_element(raw_element: str) -> str:
    """
    归一化 SN journal 类型文本为内部 element 口径。

    未知类型（如 "Additional comments" 以外的自定义 journal 类型）保守归 comments
    （外部可见），避免把客户可见内容误标为内部备注。

    :param raw_element: SN 原始类型文本。
    :return: comments / work_notes。
    """
    return _ELEMENT_ALIASES.get(str(raw_element or "").strip().lower(), "comments")


def parse_comment_aggregate_text(text: str) -> list[SnowParsedComment]:
    """
    把 dv=true 的 comments/work_notes 聚合文本拆成结构化条目列表。

    实现过程：
    1. 按行扫描，命中头部行正则即开启新条目；头部行后的所有行（含空行）归上一条正文；
    2. 尾部空白行不并入任何条目；条目正文 strip 首尾；
    3. 整块文本一条头部行都拆不出时，返回单条降级条目（author/时间戳为空串、
       element=comments、content=整块原文），调用方按降级键幂等入库——宁可条目边界
       不精确也不丢内容；
    4. 空文本/纯空白返回空列表（工单本体字段为空串=无评论，非解析失败）。

    :param text: SN 返回的聚合文本（display_value=true 形态）。
    :return: 解析条目列表（按文本原顺序，SN 聚合文本本身倒序=最新在前）。
    """
    raw_text = str(text or "")
    if not raw_text.strip():
        return []
    entries: list[SnowParsedComment] = []
    current: dict[str, Any] | None = None
    body_lines: list[str] = []
    for line in raw_text.splitlines():
        match = _HEADER_PATTERN.match(line)
        if match:
            # 命中新头部行：先封存上一条
            if current is not None:
                entries.append(_build_entry(current, body_lines))
            current = {"created_on": match.group(1), "author": match.group(2), "raw_element": match.group(3)}
            body_lines = []
        elif current is not None:
            body_lines.append(line)
        # 未遇到任何头部行的行：暂存不住（等扫描完统一降级）
    if current is not None:
        entries.append(_build_entry(current, body_lines))
    if entries:
        return entries
    # 降级：一条头部行都没有，整块作为单条（保留原始内容，不丢数据）
    fallback = SnowParsedComment(
        created_on="",
        author="",
        raw_element="",
        element="comments",
        content=raw_text.strip(),
    )
    fallback.content_hash = _hash_entry(fallback)
    return [fallback]


def _build_entry(header: dict[str, Any], body_lines: list[str]) -> SnowParsedComment:
    """用头部信息与正文行构建条目（正文去掉尾部空行后 strip）。"""
    entry = SnowParsedComment(
        created_on=str(header.get("created_on") or ""),
        author=str(header.get("author") or "").strip(),
        raw_element=str(header.get("raw_element") or "").strip(),
        element=normalize_journal_element(str(header.get("raw_element") or "")),
        content="\n".join(body_lines).strip(),
    )
    entry.content_hash = _hash_entry(entry)
    return entry


def _hash_entry(entry: SnowParsedComment) -> str:
    """条目内容哈希：时间戳+作者+类型+正文（UTF-8 sha256 十六进制）。"""
    import hashlib

    raw = "|".join([entry.created_on, entry.author, entry.raw_element, entry.content])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
