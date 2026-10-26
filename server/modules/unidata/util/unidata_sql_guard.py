"""大数据查询 SQL 预校验纯工具：单条语句 + 只读白名单 + Spark 方言语法解析。

与 Unidata 服务端约束保持一致；不合法时在平台侧直接报错，不再发起上游请求。
只做无副作用的文本校验，不解析执行计划；字符串字面量与注释会被掩码处理，
避免 `SELECT ';'` 被误判为多语句、`SELECT 'a--b'` 被行注释截断这类误报。
"""
import re

import sqlglot
from sqlglot.errors import ParseError

# 允许的首关键字白名单（SHOW 单独要求跟随 CREATE）
_ALLOWED_LEADING_KEYWORDS = {"SELECT", "WITH", "EXPLAIN"}
_ALLOWED_SHOW_FOLLOWERS = {"CREATE"}
# 报错里展示的首关键字截断长度
_MAX_KEYWORD_DISPLAY = 20
# 语法解析方言：kyuubi 网关实际执行引擎为 Spark SQL
_SPARK_DIALECT = "spark"
# 语法错误信息展示截断长度
_MAX_SYNTAX_ERROR_DISPLAY = 300
# sqlglot 报错文本里混有 ANSI 颜色转义（高亮出错 token），透传到浏览器会乱码
_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def _mask_comments_and_literals(sql: str) -> str:
    """把注释与字符串/标识符字面量内容替换为空格，保留结构与首关键字。

    扫描规则：`--` 行注释、`/* */` 块注释（含 Spark `/*+ hint */`）、单引号字符串
    （`''` 转义）、双引号字符串（`""` 转义）、反引号标识符。未闭合的字面量吞到结尾。
    """
    chars: list[str] = []
    index = 0
    length = len(sql)
    while index < length:
        current = sql[index]
        next_char = sql[index + 1] if index + 1 < length else ""
        if current == "-" and next_char == "-":
            # 行注释：吞到行尾（换行符保留，交给后续 strip/split 处理）
            while index < length and sql[index] != "\n":
                chars.append(" ")
                index += 1
            continue
        if current == "/" and next_char == "*":
            # 块注释：吞到 */
            chars.extend([" ", " "])
            index += 2
            while index < length and not (sql[index] == "*" and index + 1 < length and sql[index + 1] == "/"):
                chars.append("\n" if sql[index] == "\n" else " ")
                index += 1
            if index < length:
                chars.extend([" ", " "])
                index += 2
            continue
        if current in ("'", '"', "`"):
            # 字面量：吞到配对引号（'' / "" 转义按两个连续引号处理）
            quote = current
            chars.append(" ")
            index += 1
            while index < length:
                if sql[index] == quote:
                    if quote in ("'", '"') and index + 1 < length and sql[index + 1] == quote:
                        chars.append(" ")
                        index += 2
                        continue
                    index += 1
                    break
                chars.append("\n" if sql[index] == "\n" else " ")
                index += 1
            continue
        chars.append(current)
        index += 1
    return "".join(chars)


def ensure_single_readonly_statement(sql: str, *, allow_show_create: bool = True) -> None:
    """校验 SQL 为单条只读语句，不合法抛 ValueError（中文业务提示，控制器转业务错误）。

    :param sql: 原始 SQL 文本（只校验不改写，上游收到的仍是原文）
    :param allow_show_create: 是否允许 SHOW CREATE TABLE；Oracle 无 SHOW 语句，直连 Oracle 传 False
    """
    if not sql or not sql.strip():
        raise ValueError("SQL 不能为空")
    masked = _mask_comments_and_literals(sql)
    stripped = masked.strip()
    if not stripped:
        raise ValueError("SQL 不能为空（只有注释）")
    # 允许一个收尾分号；掩码后内部再出现分号即视为多条语句
    body = stripped[:-1].rstrip() if stripped.endswith(";") else stripped
    if ";" in body:
        raise ValueError("仅支持单条 SQL，请去掉多余分号或拆成多次查询")
    tokens = body.split()
    leading = tokens[0].upper()
    if leading == "SHOW":
        if not allow_show_create:
            raise ValueError("当前数据源不支持 SHOW 语句，请使用 SELECT 查询系统视图")
        if len(tokens) < 2 or tokens[1].upper() not in _ALLOWED_SHOW_FOLLOWERS:
            raise ValueError("SHOW 仅支持 SHOW CREATE TABLE")
        return
    if leading not in _ALLOWED_LEADING_KEYWORDS:
        raise ValueError(
            f"仅支持单条只读查询（SELECT / WITH / EXPLAIN / SHOW CREATE TABLE），"
            f"当前语句以「{tokens[0][: _MAX_KEYWORD_DISPLAY]}」开头"
        )


def ensure_parseable_sql(sql: str, dialect: str = _SPARK_DIALECT) -> None:
    """用指定 sqlglot 方言做本地语法解析（parse 不执行、不访问元数据），语法错误抛 ValueError。

    :param sql: 原始 SQL 文本
    :param dialect: sqlglot 方言标识；unidata 网关为 spark，MySQL 系为 mysql，Oracle 为 oracle
    :raises ValueError: 语法解析失败时抛出，附带解析器给出的位置与原因（截断展示）
    """
    stripped = sql.strip()
    # parse_one 不接受收尾分号，去掉（白名单校验已保证至多一个）
    if stripped.endswith(";"):
        stripped = stripped[:-1]
    try:
        sqlglot.parse_one(stripped, dialect=dialect)
    except ParseError as exc:
        # ParseError 文本自带 "Line x, Col: y" 与原因：剥 ANSI 转义、压成单行展示
        detail = _ANSI_ESCAPE_RE.sub("", " ".join(str(exc).split()))
        raise ValueError(f"SQL 语法错误：{detail[: _MAX_SYNTAX_ERROR_DISPLAY]}") from exc
