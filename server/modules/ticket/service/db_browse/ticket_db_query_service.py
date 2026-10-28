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
    TicketDbCellModel,
    TicketDbCellQueryModel,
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
from modules.ticket.util.ticket_db_sqlite_util import (
    execute,
    fetch_first_row,
    infer_column_types,
    open_readonly_session,
)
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
    # 分页结果里行标识的键名：仅在表具备 rowid 时返回，供前端按行拉取单元格完整内容
    ROW_ID_KEY = "__rowid__"
    # 行标识探测超时
    ROW_ID_PROBE_TIMEOUT_SECONDS = 3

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
            # 视图与 WITHOUT ROWID 表没有 rowid：探测失败时不下发 row_id_key，前端据此提示"无法加载完整内容"
            has_row_id = cls._has_row_id(session, query.table)

            select_parts = [f'_rowid_ AS "{cls.ROW_ID_KEY}"'] if has_row_id else []
            select_parts.extend(quote_identifier(name) for name in column_names)
            select_list = ", ".join(select_parts) or "*"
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
            f"row_count={len(rows)}，total={total}，has_row_id={has_row_id}，elapsed_ms={elapsed_ms}"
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
            row_id_key=cls.ROW_ID_KEY if has_row_id else "",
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
    def fetch_cell(cls, db: Session, model: TicketDbCellQueryModel) -> TicketDbCellModel:
        """
        按行标识读取单元格完整内容（列表接口会按 4096 字符截断，双击查看时用本接口取全文）。

        :param db: 数据库会话
        :param model: 单元格参数（文件、表、字段、行标识、最大字符数）
        :return: 单元格完整内容
        :raises ValueError: 表/字段不存在、表无 rowid、行不存在或超时时抛出
        """
        path = TicketDbFileService.resolve_path(db, model.ticket_id, model.record_id, model.file)
        with open_readonly_session(path, cls.ROWS_TIMEOUT_SECONDS) as session:
            TicketDbCatalogService.ensure_object_exists(session, model.table)
            column_name = cls._resolve_column_name(
                TicketDbCatalogService.load_columns(session, model.table), model.column
            )
            if not cls._has_row_id(session, model.table):
                raise ValueError("当前表或视图不支持按行定位（无 rowid），请用 SQL 查询该字段完整值")
            sql = (
                f"SELECT {quote_identifier(column_name)} FROM {quote_identifier(model.table)} "
                "WHERE _rowid_ = ? LIMIT 1"
            )
            session.arm(cls.ROWS_TIMEOUT_SECONDS)
            row = fetch_first_row(session, sql, (int(model.row_id),))

        if row is None:
            raise ValueError("未找到指定行，数据可能已变化，请刷新后重试")
        value, length, truncated = cls._build_cell_value(row[0], int(model.max_chars))
        logger.info(
            f"工单 DB 单元格完整内容读取完成，ticket_id={model.ticket_id}，file={model.file}，"
            f"table={model.table}，column={column_name}，length={length}，truncated={truncated}"
        )
        return TicketDbCellModel(column=column_name, value=value, length=length, truncated=truncated)

    @classmethod
    def _build_cell_value(cls, raw: Any, max_chars: int) -> tuple[str | None, int, bool]:
        """
        把原始值转成文本并计算长度/是否截断。

        :param raw: SQLite 原始值
        :param max_chars: 最大返回字符数
        :return: (文本, 原始字符长度, 是否截断)
        """
        if raw is None:
            return None, 0, False
        if isinstance(raw, (bytes, bytearray, memoryview)):
            raw_bytes = bytes(raw)
            try:
                text = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                text = f"0x{raw_bytes.hex()}"
        else:
            text = raw if isinstance(raw, str) else str(raw)
        length = len(text)
        truncated = length > max_chars
        if truncated:
            text = f"{text[:max_chars]}…（已截断，原长度 {length}）"
        return text, length, truncated

    @classmethod
    def _resolve_column_name(cls, columns: list[TicketDbColumnModel], column: str) -> str:
        """
        校验字段存在并返回原始列名（大小写不敏感），避免把任意标识符拼进 SQL。

        :param columns: 表字段列表
        :param column: 前端提交的字段名
        :return: 原始列名
        :raises ValueError: 字段不存在时抛出
        """
        target = str(column or "").strip()
        if not target:
            raise ValueError("字段名不能为空")
        for item in columns:
            if item.name.lower() == target.lower():
                return item.name
        raise ValueError(f"字段不存在：{target}")

    @classmethod
    def _has_row_id(cls, session, table: str) -> bool:
        """
        探测表是否具备 rowid（视图与 WITHOUT ROWID 表返回 False）。

        :param session: 只读会话
        :param table: 表名或视图名
        :return: 是否支持按 rowid 定位行
        """
        session.arm(cls.ROW_ID_PROBE_TIMEOUT_SECONDS)
        try:
            fetch_first_row(session, f"SELECT _rowid_ FROM {quote_identifier(table)} LIMIT 1")
            return True
        except ValueError:
            return False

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
        # 行标识是内部列，不进入展示列
        column_names = [name for name in rows[0].keys() if name != cls.ROW_ID_KEY]
        return [
            TicketDbColumnModel(ordinal=index + 1, name=name, type="")
            for index, name in enumerate(column_names)
        ]