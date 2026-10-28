"""工单 DB 在线查看：表数据 / SQL 结果导出服务。

职责边界：只把已校验的数据行整理为 xlsx 或 csv 字节流，不直接访问 SQLite
（取数统一走 `TicketDbQueryService`，避免第二套只读打开与校验逻辑）。
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.entity.vo.ticket_db_vo import (
    TicketDbExportModel,
    TicketDbSqlQueryModel,
)
from modules.ticket.service.db_browse.ticket_db_query_service import TicketDbQueryService
from modules.ticket.util.ticket_excel_export_util import ExportColumn, generate_excel_bytes
from utils.log_util import logger

# 文件名/工作表名中允许保留的字符（中文、字母、数字、下划线、短横线）
_SAFE_NAME_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")
# Excel 工作表名最大长度
_MAX_SHEET_NAME_LENGTH = 31


class TicketDbExportService:
    """
    工单 DB 导出服务：按表导出或按只读 SQL 结果导出。
    """

    # 单次导出最大行数（xlsx/csv 一致），超出提示缩小范围
    MAX_EXPORT_ROWS = 5000
    # 导出时 SQL 执行超时，比交互查询宽松
    EXPORT_SQL_TIMEOUT_SECONDS = 60

    @classmethod
    def export(cls, db: Session, model: TicketDbExportModel) -> tuple[bytes, str]:
        """
        生成导出文件。

        :param db: 数据库会话
        :param model: 导出参数（按表或按 SQL）
        :return: (文件字节流, 建议文件名)
        :raises ValueError: 未指定表或 SQL、结果超过行数上限时抛出
        """
        columns, rows = cls._collect_rows(db, model)
        if not columns:
            raise ValueError("查询结果没有可导出的列，请确认 SQL 是否返回数据")
        filename = cls._build_filename(model)
        if model.file_format == "csv":
            content = cls._to_csv(columns, rows)
        else:
            export_columns = [ExportColumn(key=name, label=name) for name in columns]
            content = generate_excel_bytes(export_columns, rows, sheet_name=cls._sheet_name(model))
        logger.info(
            f"工单 DB 导出完成，ticket_id={model.ticket_id}，record_id={model.record_id}，"
            f"file={model.file}，table={model.table or ''}，format={model.file_format}，"
            f"row_count={len(rows)}，file_name={filename}"
        )
        return content, filename

    @classmethod
    def _collect_rows(
        cls, db: Session, model: TicketDbExportModel
    ) -> tuple[list[str], list[dict[str, Any]]]:
        """
        按"表"或"SQL"两种来源读取待导出行数据。

        :param db: 数据库会话
        :param model: 导出参数
        :return: (列名列表, 行数据列表)
        :raises ValueError: 未指定来源或数据超过上限时抛出
        """
        table_name = str(model.table or "").strip()
        sql_text = str(model.sql or "").strip()
        if table_name:
            return TicketDbQueryService.collect_table_rows(
                db,
                model.ticket_id,
                model.record_id,
                model.file,
                table_name,
                model.order_by,
                model.order,
                cls.MAX_EXPORT_ROWS,
            )
        if not sql_text:
            raise ValueError("请指定要导出的表名或只读 SQL")
        result = TicketDbQueryService.execute_sql(
            db,
            TicketDbSqlQueryModel(
                ticket_id=model.ticket_id,
                record_id=model.record_id,
                file=model.file,
                sql=sql_text,
                max_rows=cls.MAX_EXPORT_ROWS,
                timeout_seconds=cls.EXPORT_SQL_TIMEOUT_SECONDS,
            ),
        )
        if result.truncated:
            raise ValueError(f"导出数据超过上限 {cls.MAX_EXPORT_ROWS} 行，请缩小 SQL 查询范围后重试")
        return result.columns, result.rows

    @classmethod
    def _to_csv(cls, columns: list[str], rows: list[dict[str, Any]]) -> bytes:
        """
        生成 CSV 字节流（UTF-8 BOM，Excel 直接双击不乱码）。

        :param columns: 列名列表
        :param rows: 行数据
        :return: CSV 字节流
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([cls._format_cell(row.get(column)) for column in columns])
        return ("\ufeff" + buffer.getvalue()).encode("utf-8")

    @classmethod
    def _format_cell(cls, value: Any) -> str:
        """
        单元格转文本：None 输出空串，其余按字符串输出。
        :param value: 原始值
        :return: CSV 文本
        """
        if value is None:
            return ""
        return str(value)

    @classmethod
    def _build_filename(cls, model: TicketDbExportModel) -> str:
        """
        构造导出文件名：库名_表名或 query_时间戳.扩展名。

        :param model: 导出参数
        :return: 文件名
        """
        db_stem = Path(str(model.file or "db")).stem
        subject = str(model.table or "query")
        safe_stem = _SAFE_NAME_RE.sub("_", db_stem).strip("_") or "db"
        safe_subject = _SAFE_NAME_RE.sub("_", subject).strip("_") or "query"
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        return f"{safe_stem}_{safe_subject}_{timestamp}.{model.file_format}"

    @classmethod
    def _sheet_name(cls, model: TicketDbExportModel) -> str:
        """
        构造 Excel 工作表名（去非法字符并截断到 31 字符）。

        :param model: 导出参数
        :return: 工作表名
        """
        subject = str(model.table or "query")
        return (_SAFE_NAME_RE.sub("_", subject).strip("_") or "query")[:_MAX_SHEET_NAME_LENGTH]