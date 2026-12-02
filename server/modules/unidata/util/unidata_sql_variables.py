"""SQL 模板变量替换纯工具（服务端口径，与前端 unidataSqlVariables.js 语义对齐）。

常用 SQL 片段支持 `${变量名}` 占位符；网页端在编辑器内替换后提交，
飞书统计指令链路没有前端编辑器，由本工具在服务端完成替换。
只做纯文本替换，无数据库/网络副作用。
"""
import re
from typing import Any

# 与前端 unidataSqlVariables.js 同口径：${name}，名称不含花括号
_SQL_VARIABLE_PATTERN = re.compile(r"\$\{([^{}]+)\}")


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
