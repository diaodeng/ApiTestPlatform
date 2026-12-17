"""多维表格批量记录领域对象与纯字段文本归一化工具。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def cell_text(value: Any) -> str:
    """将多维表格单元格归一化为文本，便于比较搜索字段。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "name", "value", "title", "email", "display_name", "displayName"):
            if key in value:
                text = cell_text(value.get(key))
                if text:
                    return text
        return ""
    if isinstance(value, (list, tuple)):
        return "".join(cell_text(item) for item in value).strip()
    return str(value)


@dataclass(frozen=True, slots=True)
class BitableTarget:
    """一个多维表格应用及其鉴权配置。"""

    app_token: str
    table_id: str
    app_id: str = ""
    app_secret: str = field(default="", repr=False)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> BitableTarget:
        """从兼容驼峰/下划线键名的配置字典构造目标对象。"""
        if not isinstance(config, dict):
            raise TypeError("多维表格配置必须是字典")

        def read(*keys: str) -> str:
            for key in keys:
                if config.get(key) not in (None, ""):
                    return str(config[key]).strip()
            return ""

        target = cls(
            app_token=read("app_token", "appToken"),
            table_id=read("table_id", "tableId"),
            app_id=read("app_id", "appId"),
            app_secret=read("app_secret", "appSecret"),
        )
        if not target.app_token or not target.table_id:
            raise ValueError("多维表格 app_token/table_id 未配置")
        return target


@dataclass(frozen=True, slots=True)
class BitableRecord:
    """多维表格记录。"""

    record_id: str
    fields: dict[str, Any] = field(default_factory=dict)
    shared_url: str = ""


@dataclass(frozen=True, slots=True)
class BitableReadResult:
    """批量读取结果，按记录状态分组。"""

    records: dict[str, BitableRecord] = field(default_factory=dict)
    absent: set[str] = field(default_factory=set)
    forbidden: set[str] = field(default_factory=set)
    unknown: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class BitableUpdate:
    """一条待写入的多维表格记录。"""

    record_id: str
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BitableWriteResult:
    """一条写入结果。"""

    record_id: str
    updated: bool = False
    reason: str = ""
    error: str = ""


class BitableApiError(RuntimeError):
    """多维表格 API 的结构化错误。"""

    def __init__(self, message: str, *, code: int = 0, http_status: int = 0, uncertain: bool = False) -> None:
        super().__init__(message)
        self.code = int(code or 0)
        self.http_status = int(http_status or 0)
        self.uncertain = bool(uncertain)
