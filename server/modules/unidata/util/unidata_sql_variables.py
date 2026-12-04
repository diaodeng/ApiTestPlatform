"""SQL 模板变量替换纯工具（服务端口径，与前端 unidataSqlVariables.js 语义对齐）。

常用 SQL 片段支持 `${变量名}` 占位符；网页端在编辑器内替换后提交，
飞书统计指令链路没有前端编辑器，由本工具在服务端完成替换。
只做纯文本替换，无数据库/网络副作用。
"""
import re
from typing import Any

# 与前端 unidataSqlVariables.js 同口径：${name}，名称不含花括号
_SQL_VARIABLE_PATTERN = re.compile(r"\$\{([^{}]+)\}")
# 变量值内的分隔符（中英文逗号/分号/空白/换行）：用于把列表值拆成干净项
_LIST_VALUE_SPLIT_PATTERN = re.compile(r"[,，;；\s]+")
# IN 列表原始值的结构字符黑名单：引号/括号/分号/注释符在列表值里无合法场景
# （LLM 应提取裸值），原始串含任一即整体拒绝——必须放在拆分前，否则引号被
# 拆分剥掉后注入片段会原子化成"干净"项绕过逐项校验
_LIST_FORBIDDEN_CHARS = "\"'();"
_LIST_FORBIDDEN_MARKERS = ("--", "/*")
# 单个纯值（数字/字母/下划线/短横线/点）：IN 列表与普通值的安全字符白名单，
# 拦截引号/括号/分号等 SQL 结构字符，防止工单描述噪音或注入字符混入模板
_SAFE_VALUE_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]+$")


def _contains_forbidden_structure(text: str) -> bool:
    """判断原始值是否含 SQL 结构字符/注释标记（引号/括号/分号/--/块注释）。"""
    return any(ch in text for ch in _LIST_FORBIDDEN_CHARS) or any(
        marker in text for marker in _LIST_FORBIDDEN_MARKERS
    )


def extract_sql_variables(sql: str) -> list[str]:
    """提取 SQL 模板中的全部变量名（按出现顺序去重）。"""
    seen: set[str] = set()
    result: list[str] = []
    for match in _SQL_VARIABLE_PATTERN.finditer(str(sql or "")):
        name = match.group(1).strip()
        if name and name not in seen:
            seen.add(name)
            result.append(name)
    return result


def apply_sql_variables(sql: str, variables: dict[str, Any]) -> tuple[str, list[str]]:
    """按变量字典替换 SQL 模板占位符。

    实现过程：逐个占位符按变量名查值；值为 None/缺失的占位符保持原样
    （由调用方决定缺失处理策略），其余转成字符串原样嵌入（不做 SQL 转义——
    只读校验与方言语法解析是执行前的独立防线，且片段是可信白名单模板）。
    :param sql: 含 `${变量}` 占位符的 SQL 模板
    :param variables: 变量名 -> 值
    :return: (替换后的 SQL, 缺失值的变量名列表)
    """
    source = str(sql or "")
    provided = variables if isinstance(variables, dict) else {}
    missing: list[str] = []

    def _replace(match: re.Match) -> str:
        name = match.group(1).strip()
        if name in provided and provided[name] is not None:
            value = provided[name]
            return value if isinstance(value, str) else str(value)
        missing.append(name)
        return match.group(0)

    replaced = _SQL_VARIABLE_PATTERN.sub(_replace, source)
    return replaced, missing


def split_list_values(value: Any) -> list[str]:
    """把变量值按分隔符拆成干净项列表（去空去重保序）。

    使用场景：IN 类变量值来自工单描述提取（如多个 voucherNumber 用换行/
    逗号/空格分隔），先拆项再逐项校验，避免整串带分隔符直接嵌入 SQL。
    :param value: 原始值（字符串或其他标量）
    :return: 拆分后的非空项列表
    """
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    # 结构字符守卫在拆分前执行：引号被拆分剥掉后注入片段会原子化成"干净"项
    if _contains_forbidden_structure(text):
        return []
    seen: set[str] = set()
    items: list[str] = []
    for item in _LIST_VALUE_SPLIT_PATTERN.split(text):
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            items.append(item)
    return items


def sanitize_scalar_value(value: Any) -> str:
    """清洗单值变量：剥离包裹引号、剔除空白；含不安全字符返回空串。

    安全口径：只放行数字/字母/下划线/短横线/点（日期、券号、门店号、
    编码类均在此范围）；出现引号/括号/分号等结构字符时返回空串（调用方
    按变量缺失处理回帖提示），不做转义兜底——片段模板是可信白名单，
    值不可信时宁可缺失也不嵌入。
    :param value: 原始值
    :return: 清洗后的安全字符串；不可用时返回空串
    """
    if value is None:
        return ""
    text = str(value).strip()
    # 成对包裹引号是 LLM 取值的常见包装产物（如 "20261202"）：先剥一对再校验；
    # 非成对引号（如 abc" OR "1）剥不掉，落入结构字符守卫被整体拒绝
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    if not text or _contains_forbidden_structure(text):
        return ""
    if not _SAFE_VALUE_PATTERN.match(text):
        return ""
    return text


def normalize_list_value(value: Any, *, max_items: int = 0) -> str:
    """把变量值归一化为 IN 列表嵌入值：`"a","b","c"` 双引号包裹逐项拼接。

    实现过程：split_list_values 拆项 → 逐项 sanitize_scalar_value 校验，
    任一项不安全即整体返回空串（宁可缺失不嵌入脏值）；max_items>0 时
    超限直接返回空串（防止工单大表格把 SQL 撑爆，调用方按缺失提示）。
    :param value: 原始值（含分隔符的字符串或标量）
    :param max_items: 允许的最大项数；0=不限制
    :return: 可直接嵌入 IN (...) 的字符串；不可用返回空串
    """
    items = split_list_values(value)
    if not items:
        return ""
    if max_items > 0 and len(items) > max_items:
        return ""
    sanitized = [sanitize_scalar_value(item) for item in items]
    if not all(sanitized):
        return ""
    return ",".join(f'"{item}"' for item in sanitized)
