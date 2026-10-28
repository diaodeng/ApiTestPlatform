"""工单 DB 在线查看：数据分页浏览与只读 SQL 执行服务。

职责边界：
- 表数据分页：表名/排序字段均按元数据白名单校验后拼装，值一律走参数绑定；
- 只读 SQL：先做文本预校验，再由只读会话的 authorizer 兜底拦截写操作；
- 不负责导出文件生成（`ticket_db_export_service`）与目录树构建（`ticket_db_catalog_service`）。
"""
from __future__ import annotations

import time
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.entity.vo.ticket_db_vo import (
    TicketDbColumnModel,
    TicketDbQueryResultModel,
    TicketDbRowPageModel,
    TicketDbRowsQueryModel,
    TicketDbSqlQueryModel,
)
from modules.ticket.service.db_browse.ticket_db_catalog_service import TicketDbCatalogService
from modules.ticket.service.db_browse.ticket_db_file_service import TicketDbFileService
from modules.ticket.util.ticket_db_path_util import quote_identifier
from modules.ticket.util.ticket_db_sql_util import detect_statement_type, ensure_readonly_sql
from modules.ticket.util.ticket_db_sqlite_util import execute, infer_column_types, open_readonly_session
from utils.log_util import logger


class TicketDbQueryService:
    """
    工单 DB 查询服务：表数据分页 + 只读 SQL 执行。
    """

    # 表数据分页查询超时
    ROWS_TIMEOUT_SECONDS = 20
    # 只读 SQL 默认超时（请求可覆盖，范围见 VO 约束）
    DEFAULT_SQL_TIMEOUT_SECONDS = 15
    # 导出时的整表读取超时，比交互查询宽松
    EXPORT_TIMEOUT_SECONDS = 60

    @classmethod
    def fetch_rows(cls, db: Session, query: TicketDbRowsQueryModel) -> TicketDbRowPageModel:
        """
        按页读取指定表/视图的数据行。

        :param db: 数据库会话
        :param query: 分页查询参数
        :return: 分页结果（列信息、行数据、总数、是否还有下一页）
        """
        started_at = time.monotonic()
        path = TicketDbFileService.resolve_path(db, query.ticket_id, query.record_id, query.file)
        with open_readonly_session(path, cls.ROWS_TIMEOUT_SECONDS) as session:
            TicketDbCatalogService.ensure_object_exists(session, query.table)
            columns = TicketDbCatalogService.load_columns(session, query.table)
            column_names = [column.name for column in columns]
            order_column = cls._resolve_order_column(query.order_by, column_names)
            total = TicketDbCatalogService.count_rows(session, query.table)

            select_list = ", ".join(quote_identifier(name) for name in column_names) or "*"
            sql = f"SELECT {select_list} FROM {quote_identifier(query.table)}"
            if order_column:
                direction = "DESC" if str(query.order).lower() == "desc" else "ASC"
                sql = f"{sql} ORDER BY {quote_identifier(order_column)} {direction}"
            sql = f"{sql} LIMIT ? OFFSET ?"
            offset = (int(query.page) - 1) * int(query.page_size)

            session.arm(cls.ROWS_TIMEOUT_SECONDS)
            _, rows, _ = execute(session, sql, (int(query.page_size), offset))

        if not columns:
            # 无字段信息（极少数虚拟表场景）：按结果集首行反推列名
            columns = cls._build_fallback_columns(rows)

        has_next = len(rows) >= int(query.page_size) and (total is None or offset + len(rows) < total)
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.info(
            f"工单 DB 表数据分页完成，ticket_id={query.ticket_id}，record_id={query.record_id}，"
            f"file={query.file}，table={query.table}，page={query.page}，page_size={query.page_size}，"
            f"row_count={len(rows)}，total={total}，elapsed_ms={elapsed_ms}"
        )
        return TicketDbRowPageModel(
            table=query.table,
            columns=columns,
            rows=rows,
            total=total,
            page=int(query.page),
            page_size=int(query.page_size),
            has_next=has_next,
            elapsed_ms=elapsed_ms,
        )

    @classmethod
    def execute_sql(cls, db: Session, model: TicketDbSqlQueryModel) -> TicketDbQueryResultModel:
        """
        执行单条只读 SQL。

        :param db: 数据库会话
        :param model: 查询参数（含最大行数与超时）
        :return: 查询结果（列名、列类型、行数据、是否截断、耗时）
        """
        started_at = time.monotonic()
        sql = ensure_readonly_sql(model.sql)
        path = TicketDbFileService.resolve_path(db, model.ticket_id, model.record_id, model.file)
        timeout_seconds = int(model.timeout_seconds or cls.DEFAULT_SQL_TIMEOUT_SECONDS)
        with open_readonly_session(path, timeout_seconds) as session:
            session.arm(timeout_seconds)
            column_names, rows, truncated = execute(session, sql, max_rows=int(model.max_rows))

        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.info(
            f"工单 DB 只读查询完成，ticket_id={model.ticket_id}，record_id={model.record_id}，"
            f"file={model.file}，sql_type={detect_statement_type(sql)}，row_count={len(rows)}，"
            f"truncated={truncated}，elapsed_ms={elapsed_ms}"
        )
        return TicketDbQueryResultModel(
            columns=column_names,
            column_types=infer_column_types(column_names, rows),
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed_ms,
            sql_type=detect_statement_type(sql),
        )

    @classmethod
    def collect_table_rows(
        cls,
        db: Session,
        ticket_id: int,
        record_id: int | None,
        relative_file: str,
        table: str,
        order_by: str | None,
        order: str,
        row_limit: int,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        """
        读取整表数据用于导出（受行数上限约束）。

        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :param relative_file: 数据库文件相对路径
        :param table: 表名或视图名
        :param order_by: 排序字段，可空
        :param order: 排序方向 asc/desc
        :param row_limit: 允许读取的最大行数
        :return: (列名列表, 行数据列表)
        :raises ValueError: 数据超过上限时抛出，提示缩小范围
        """
        path = TicketDbFileService.resolve_path(db, ticket_id, record_id, relative_file)
        with open_readonly_session(path, cls.EXPORT_TIMEOUT_SECONDS) as session:
            TicketDbCatalogService.ensure_object_exists(session, table)
            columns = TicketDbCatalogService.load_columns(session, table)
            column_names = [column.name for column in columns]
            order_column = cls._resolve_order_column(order_by, column_names)
            select_list = ", ".join(quote_identifier(name) for name in column_names) or "*"
            sql = f"SELECT {select_list} FROM {quote_identifier(table)}"
            if order_column:
                direction = "DESC" if str(order).lower() == "desc" else "ASC"
                sql = f"{sql} ORDER BY {quote_identifier(order_column)} {direction}"
            sql = f"{sql} LIMIT ?"
            session.arm(cls.EXPORT_TIMEOUT_SECONDS)
            result_columns, rows, truncated = execute(session, sql, (int(row_limit) + 1,))
            if truncated or len(rows) > int(row_limit):
                raise ValueError(f"导出数据超过上限 {row_limit} 行，请缩小筛选范围或改用 SQL 查询后导出")
        return (result_columns or column_names), rows[: int(row_limit)]

    @classmethod
    def _resolve_order_column(cls, order_by: str | None, column_names: list[str]) -> str | None:
        """
        校验排序字段必须存在于表中（大小写不敏感匹配，返回原始列名）。

        :param order_by: 前端传入的排序字段
        :param column_names: 表字段列表
        :return: 合法列名，未指定或非法时返回 None
        :raises ValueError: 字段不存在时抛出，避免静默忽略
        """
        target = str(order_by or "").strip()
        if not target:
            return None
        for name in column_names:
            if name.lower() == target.lower():
                return name
        raise ValueError(f"排序字段不存在：{target}")

    @classmethod
    def _build_fallback_columns(cls, rows: list[dict[str, Any]]) -> list[TicketDbColumnModel]:
        """
        结果集无字段元数据时按首行键名构造最小列信息。

        :param rows: 结果行
        :return: TicketDbColumnModel 列表
        """
        if not rows:
            return []
        return [
            TicketDbColumnModel(ordinal=index + 1, name=name, type="")
            for index, name in enumerate(rows[0].keys())
        ]