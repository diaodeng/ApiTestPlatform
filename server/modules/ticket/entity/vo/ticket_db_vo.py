from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class TicketDbModel(BaseModel):
    """
    工单 DB 在线查看通用模型：统一 camelCase 别名，兼容 Python 下划线字段名。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)


class TicketDbFileModel(TicketDbModel):
    """
    解压目录中可在线查看的 SQLite 数据库文件。
    """

    file: str = Field(description="数据库文件在解压目录下的相对路径")
    size: int = Field(default=0, description="数据库文件字节数")
    modified_at: datetime | None = Field(default=None, description="数据库文件修改时间")
    table_count: int = Field(default=0, description="表与视图数量，用于前端展示")


class TicketDbColumnModel(TicketDbModel):
    """
    数据表字段元信息。
    """

    ordinal: int = Field(default=0, description="字段序号，从 1 开始")
    name: str = Field(description="字段名")
    type: str = Field(default="", description="字段声明类型")
    not_null: bool = Field(default=False, description="是否非空约束")
    primary_key: bool = Field(default=False, description="是否主键字段")
    default_value: str | None = Field(default=None, description="字段默认值，SQL 原文")


class TicketDbTableModel(TicketDbModel):
    """
    数据表或视图的元信息。
    """

    name: str = Field(description="表名或视图名")
    type: str = Field(default="table", description="对象类型：table 表 / view 视图")
    row_count: int | None = Field(default=None, description="行数；统计超时或视图不可统计时为 None")
    columns: list[TicketDbColumnModel] = Field(default_factory=list, description="字段列表")


class TicketDbCatalogModel(TicketDbModel):
    """
    单个数据库文件的完整目录（表/视图/字段）。
    """

    file: str = Field(description="数据库文件相对路径")
    size: int = Field(default=0, description="数据库文件字节数")
    modified_at: datetime | None = Field(default=None, description="数据库文件修改时间")
    tables: list[TicketDbTableModel] = Field(default_factory=list, description="表与视图列表")
    elapsed_ms: int = Field(default=0, description="目录构建耗时毫秒数")


@as_query
class TicketDbRowsQueryModel(TicketDbModel):
    """
    数据表分页浏览参数模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示未关联工单的独立记录")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    file: str = Field(description="数据库文件相对路径")
    table: str = Field(description="表名或视图名")
    page: int = Field(default=1, ge=1, description="页码，从 1 开始")
    page_size: int = Field(default=50, ge=1, le=200, description="每页行数，1-200")
    order_by: str | None = Field(default=None, description="排序字段，必须是该表已有字段")
    order: Literal["asc", "desc"] = Field(default="asc", description="排序方向")


class TicketDbRowPageModel(TicketDbModel):
    """
    数据表分页浏览结果。
    """

    table: str = Field(description="表名或视图名")
    columns: list[TicketDbColumnModel] = Field(default_factory=list, description="结果列信息")
    rows: list[dict[str, Any]] = Field(default_factory=list, description="当前页数据行")
    total: int | None = Field(default=None, description="总行数；统计超时为 None")
    page: int = Field(default=1, description="当前页码")
    page_size: int = Field(default=50, description="每页行数")
    has_next: bool = Field(default=False, description="是否还有下一页")
    elapsed_ms: int = Field(default=0, description="查询耗时毫秒数")
    row_id_key: str = Field(
        default="",
        description="行标识在行数据中的键名；为空表示该表/视图不支持按行定位（无法加载单元格完整内容）",
    )


class TicketDbCellQueryModel(TicketDbModel):
    """
    单元格完整内容读取参数模型（列表展示会按 4096 字符截断，双击查看时单独取完整值）。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示未关联工单的独立记录")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    file: str = Field(description="数据库文件相对路径")
    table: str = Field(description="表名或视图名")
    column: str = Field(description="字段名")
    row_id: int = Field(description="分页结果中的行标识（row_id_key 对应值）")
    max_chars: int = Field(default=200000, ge=1, le=1000000, description="最大返回字符数，1-1000000")


class TicketDbCellModel(TicketDbModel):
    """
    单元格完整内容。
    """

    column: str = Field(description="字段名")
    value: str | None = Field(default=None, description="字段完整内容，二进制按 UTF-8 或十六进制呈现")
    length: int = Field(default=0, description="原始字符长度")
    truncated: bool = Field(default=False, description="是否超过 max_chars 被截断")


class TicketDbSqlQueryModel(TicketDbModel):
    """
    只读 SQL 查询参数模型。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示未关联工单的独立记录")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    file: str = Field(description="数据库文件相对路径")
    sql: str = Field(description="只读 SQL，仅支持 SELECT / WITH / EXPLAIN / 白名单 PRAGMA")
    max_rows: int = Field(default=500, ge=1, le=5000, description="最大返回行数，1-5000")
    timeout_seconds: int = Field(default=15, ge=1, le=60, description="查询超时秒数，1-60")


class TicketDbQueryResultModel(TicketDbModel):
    """
    只读 SQL 查询结果。
    """

    columns: list[str] = Field(default_factory=list, description="结果列名")
    column_types: list[str] = Field(default_factory=list, description="结果列类型，未知时为空串")
    rows: list[dict[str, Any]] = Field(default_factory=list, description="结果数据行")
    row_count: int = Field(default=0, description="本次返回行数")
    truncated: bool = Field(default=False, description="是否因达到最大行数而截断")
    elapsed_ms: int = Field(default=0, description="查询耗时毫秒数")
    sql_type: str = Field(default="", description="语句类型，如 SELECT")


class TicketDbExportModel(TicketDbModel):
    """
    DB 数据导出参数模型：按表导出或按只读 SQL 导出。
    """

    ticket_id: int = Field(default=0, description="工单ID，0 表示未关联工单的独立记录")
    record_id: int | None = Field(default=None, description="日志拉取记录ID")
    file: str = Field(description="数据库文件相对路径")
    table: str | None = Field(default=None, description="按表导出时的表名；与 sql 二选一")
    sql: str | None = Field(default=None, description="按只读 SQL 导出时的语句；与 table 二选一")
    order_by: str | None = Field(default=None, description="按表导出时的排序字段")
    order: Literal["asc", "desc"] = Field(default="asc", description="排序方向")
    file_format: Literal["xlsx", "csv"] = Field(default="xlsx", description="导出格式：xlsx 或 csv")