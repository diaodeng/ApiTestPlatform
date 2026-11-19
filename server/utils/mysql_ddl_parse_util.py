"""
MySQL DDL 解析工具。

把用户粘贴的 `CREATE TABLE` 语句解析成字段字典行列表，供诊断配置
字段字典批量导入使用。纯函数、无数据库与网络副作用：
- 只做文本解析，字段含义取自列 COMMENT，枚举/类型等按原文截断保留；
- 解析失败（不匹配 CREATE TABLE）时抛 ValueError，由调用方转为用户提示；
- 表级描述（__table__ 行）由调用方按需生成，本工具只产出字段行。

解析口径（2026-11-19 设计）：
- 兼容反引号列名、常见 MySQL 类型（含带展示宽度的 int(11)、decimal(12,4)、
  unsigned、生成列 GENERATED ALWAYS AS 等写法）；
- 生成列与 PRIMARY KEY/UNIQUE KEY/KEY/CONSTRAINT 等表级定义行跳过；
- COMMENT 缺失时含义留空，由用户在确认列表里补填后再提交。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 跳过的表级定义行前缀（大小写不敏感匹配）：键/索引/约束不产出字段行
_TABLE_LEVEL_PREFIXES = (
    "primary key",
    "unique key",
    "unique index",
    "key",
    "index",
    "constraint",
    "fulltext",
    "spatial",
)
# 生成列特征：表达式列无法对齐真实存储字段，跳过避免字典出现伪字段
_GENERATED_MARKERS = ("generated always", "as (", "as(")


@dataclass
class ParsedColumn:
    """
    DDL 解析出的单个字段行。

    column_desc 取列 COMMENT；comment 缺失时为空串由用户补填。
    enum_values 从 ENUM('a','b') 类型解析，其他类型为空列表。
    """

    column_name: str
    column_type: str
    column_desc: str
    enum_values: list[dict[str, str]] = field(default_factory=list)


def parse_mysql_create_table(ddl: str) -> tuple[str, list[ParsedColumn]]:
    """
    解析 MySQL CREATE TABLE 语句。
    :param ddl: 用户粘贴的建表语句（允许带 IF NOT EXISTS、ENGINE 尾巴等）
    :return: (表名, 字段行列表)
    :raises ValueError: 文本不包含可识别的 CREATE TABLE 结构时抛出
    """
    text = (ddl or "").strip()
    if not text:
        raise ValueError("DDL 内容为空")
    # 去掉行内/行尾注释，避免 COMMENT 字面量之外的 -- 注释干扰逐行切分
    text = re.sub(r"--(?!\d)[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    # 去掉换行回车统一按逗号+换行切分：MySQL DDL 字段定义以逗号结尾
    text = text.replace("\r\n", "\n")

    # 表名：CREATE TABLE `sale` / CREATE TABLE IF NOT EXISTS sale (
    table_match = re.search(
        r"create\s+table\s+(?:if\s+not\s+exists\s+)?[`]?([\w$]+)[`]?\s*\(",
        text,
        re.I,
    )
    if not table_match:
        raise ValueError("未识别到 CREATE TABLE 语句，请粘贴完整建表 SQL")
    table_name = table_match.group(1)

    # 取括号体内的定义：从表名后的第一个 ( 到与之配对的最后一个 )，
    # 直接贪心取最后一个右括号前的内容，兼容字段 COMMENT 内含括号/逗号
    body_start = table_match.end() - 1
    body_end = text.rfind(")")
    if body_end <= body_start:
        raise ValueError("CREATE TABLE 括号体不完整，请检查粘贴内容")
    body = text[body_start + 1 : body_end]

    columns: list[ParsedColumn] = []
    # 按顶层逗号切分定义项：括号内的逗号（ENUM/SET/decimal/生成列表达式）不算分隔符
    for raw_def in _split_top_level(body):
        definition = raw_def.strip().rstrip(",").strip()
        if not definition:
            continue
        # 表级定义行跳过：按定义项整体小写前缀匹配（前缀含 PRIMARY KEY 等多词形式）
        lowered = definition.lower()
        if lowered.startswith(_TABLE_LEVEL_PREFIXES):
            continue
        parsed = _parse_column_definition(definition)
        if parsed is not None:
            columns.append(parsed)
    if not columns:
        raise ValueError("未从 DDL 中解析出任何字段定义，请检查内容")
    return table_name, columns


def _split_top_level(body: str) -> list[str]:
    """
    按顶层逗号切分括号体：圆括号深度为 0 处的逗号才是分隔符。
    :param body: CREATE TABLE 括号体文本
    :return: 定义项列表
    """
    parts: list[str] = []
    depth = 0
    in_string = False
    quote_char = ""
    current: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        # 字符串字面量内的逗号/括号不参与深度与切分（COMMENT 里常含逗号）
        if in_string:
            current.append(ch)
            if ch == quote_char and (i + 1 >= len(body) or body[i + 1] != quote_char):
                in_string = False
            elif ch == quote_char and i + 1 < len(body) and body[i + 1] == quote_char:
                # SQL 转义的两个连续引号，连同第二个一起消费
                current.append(body[i + 1])
                i += 1
            i += 1
            continue
        if ch in ("'", '"'):
            in_string = True
            quote_char = ch
            current.append(ch)
        elif ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            current.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    if current:
        parts.append("".join(current))
    return parts


def _parse_column_definition(definition: str) -> ParsedColumn | None:
    """
    解析单个字段定义项。
    :param definition: 如 "`org_no` varchar(20) NOT NULL DEFAULT '' COMMENT '门店编号'"
    :return: 字段行；生成列或无法识别的定义返回 None
    """
    lowered = definition.lower()
    # 生成列（VIRTUAL/STORED GENERATED）跳过，避免字典出现表达式伪字段
    if any(marker in lowered for marker in _GENERATED_MARKERS):
        return None
    # 列名：反引号包裹或裸单词
    name_match = re.match(r"[`]?([\w$]+)[`]?\s+(.+)$", definition, re.S)
    if not name_match:
        return None
    column_name = name_match.group(1)
    rest = name_match.group(2).strip()

    # 类型：取到首个空白或行尾；decimal(12,4)/int(11) unsigned 等一并归入
    type_match = re.match(r"([\w]+(?:\s*\([^)]*\))?(?:\s+unsigned)?)", rest, re.I)
    column_type = type_match.group(1).strip() if type_match else ""
    column_type = re.sub(r"\s+", " ", column_type)

    # 含义：COMMENT 'xxx'（支持转义引号 ''）；在原文上按匹配位置截取，保留原始大小写与中文
    desc = ""
    lowered_rest = rest.lower()
    comment_idx = lowered_rest.find("comment")
    if comment_idx >= 0:
        # 从原文（rest）同位置起找第一个引号字面量，大小写以原文为准
        raw_tail = rest[comment_idx:]
        first_quote = raw_tail.find("'")
        first_dquote = raw_tail.find('"')
        if first_quote >= 0 and (first_dquote < 0 or first_quote < first_dquote):
            desc = _extract_quoted_string(raw_tail, "'")
        elif first_dquote >= 0:
            desc = _extract_quoted_string(raw_tail, '"')

    # ENUM/SET 枚举值：ENUM('a','b') → [{"value":"a","meaning":"a"}]（无注释含义时与值相同占位）
    enum_values: list[dict[str, str]] = []
    enum_match = re.match(r"(enum|set)\s*\((.+)\)", column_type, re.I | re.S)
    if enum_match:
        inner_items = _split_sql_strings(enum_match.group(2))
        column_type = enum_match.group(1).upper()
        enum_values = [{"value": item, "meaning": item} for item in inner_items]
    return ParsedColumn(column_name=column_name, column_type=column_type, column_desc=desc, enum_values=enum_values)


def _extract_quoted_string(text: str, quote_char: str) -> str:
    """
    从文本中提取首个以 quote_char 包裹的字符串字面量（支持 '' 转义）。
    :param text: 如 "COMMENT '收银员类型 (''1.正式工'')'"
    :param quote_char: 引号字符（' 或 "）
    :return: 还原转义后的字符串内容；未闭合时返回到文本末尾的内容
    """
    start = text.find(quote_char)
    buf: list[str] = []
    i = start + 1
    while i < len(text):
        ch = text[i]
        if ch == quote_char:
            # 两个连续引号 = 转义的单个引号
            if i + 1 < len(text) and text[i + 1] == quote_char:
                buf.append(quote_char)
                i += 1
            else:
                break
        else:
            buf.append(ch)
        i += 1
    return "".join(buf).strip()


def _split_sql_strings(inner: str) -> list[str]:
    """
    切分 ENUM('a','b') 括号内的字符串字面量列表。
    :param inner: 如 "'a','b','c'"
    :return: 字符串值列表
    """
    values: list[str] = []
    buf: list[str] = []
    in_string = False
    i = 0
    while i < len(inner):
        ch = inner[i]
        if not in_string:
            if ch == "'":
                in_string = True
                buf = []
        else:
            if ch == "'" and i + 1 < len(inner) and inner[i + 1] == "'":
                buf.append("'")
                i += 1
            elif ch == "'":
                values.append("".join(buf))
                in_string = False
            else:
                buf.append(ch)
        i += 1
    return values
