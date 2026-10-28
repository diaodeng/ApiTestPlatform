"""工单 DB 在线查看的 SQL 文本预校验纯工具。

本工具只做"先给人看得懂的报错"这一层：
- 语句必须非空且以只读关键字开头（SELECT / WITH / EXPLAIN / PRAGMA）；
- PRAGMA 只允许元数据查询白名单，避免 `PRAGMA writable_schema=1` 这类危险开关。

真正的写保护在 `ticket_db_sqlite_util`：只读连接 + `query_only` + authorizer，
即使这里被绕过也无法写入数据库。全注释语句、字符串字面量不做语义解析，
多语句交由 sqlite3 自身报错并翻译成中文提示。
"""
from __future__ import annotations

import re

from modules.ticket.util.ticket_db_sqlite_util import ALLOWED_PRAGMAS

# 允许的只读语句首关键字
ALLOWED_LEADING_KEYWORDS = ("SELECT", "WITH", "EXPLAIN", "PRAGMA")

# 首关键字提取正则（跳过空白后取第一个单词）
_LEADING_KEYWORD_RE = re.compile(r"[A-Za-z]+")
# PRAGMA 名称提取正则，支持 PRAGMA table_info('t') / PRAGMA main.table_info(t)
_PRAGMA_NAME_RE = re.compile(r"^PRAGMA\s+(?:[A-Za-z_][\w]*\s*\.\s*)?([A-Za-z_][\w]*)", re.IGNORECASE)


def strip_leading_comments(sql: str) -> str:
    """
    去掉 SQL 开头连续的空白与注释，便于准确识别首关键字。

    :param sql: 原始 SQL
    :return: 去掉前导注释后的 SQL
    """
    text = sql.lstrip()
    while text:
        if text.startswith("--"):
            line_end = text.find("\n")
            if line_end < 0:
                return ""
            text = text[line_end + 1 :].lstrip()
            continue
        if text.startswith("/*"):
            block_end = text.find("*/")
            if block_end < 0:
                return ""
            text = text[block_end + 2 :].lstrip()
            continue
        break
    return text


def ensure_readonly_sql(sql: str) -> str:
    """
    校验 SQL 为单条只读语句，并返回去掉尾部空白的 SQL 文本。

    :param sql: 前端提交的原始 SQL
    :return: 可用于执行的 SQL 文本
    :raises ValueError: 语句为空、非只读或 PRAGMA 不在白名单时抛出中文提示
    """
    text = str(sql or "").strip()
    if not text:
        raise ValueError("SQL 不能为空")
    body = strip_leading_comments(text)
    if not body:
        raise ValueError("SQL 不能为空（内容只有注释）")
    match = _LEADING_KEYWORD_RE.match(body)
    keyword = match.group(0).upper() if match else ""
    if keyword not in ALLOWED_LEADING_KEYWORDS:
        display = (match.group(0) if match else body[:20]) or body[:20]
        raise ValueError(
            "仅支持只读查询（SELECT / WITH / EXPLAIN / 只读 PRAGMA），"
            f"当前语句以「{display[:20]}」开头"
        )
    if keyword == "PRAGMA":
        pragma_match = _PRAGMA_NAME_RE.match(body)
        pragma_name = (pragma_match.group(1) if pragma_match else "").lower()
        if pragma_name not in ALLOWED_PRAGMAS:
            raise ValueError(f"不支持执行 PRAGMA {pragma_name or '(未知)'}，仅支持表结构类只读 PRAGMA")
    return body.rstrip()


def detect_statement_type(sql: str) -> str:
    """
    识别语句类型，用于前端结果区标签展示。

    :param sql: 已通过校验的 SQL
    :return: SELECT / WITH / EXPLAIN / PRAGMA，无法识别时返回空串
    """
    body = strip_leading_comments(str(sql or ""))
    match = _LEADING_KEYWORD_RE.match(body)
    return match.group(0).upper() if match else ""