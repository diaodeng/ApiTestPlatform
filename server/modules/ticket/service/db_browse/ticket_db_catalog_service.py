"""工单 DB 在线查看：数据库目录（表 / 视图 / 字段）服务。

职责边界：只读取 SQLite 元数据（sqlite_master + PRAGMA table_info），不读取业务数据行，
不做导出与 SQL 执行；行数统计失败只降级为"未知"，不阻断目录展示。
"""
from __future__ import annotations

import time
from datetime import datetime

from sqlalchemy.orm import Session

from modules.ticket.entity.vo.ticket_db_vo import (
    TicketDbCatalogModel,
    TicketDbColumnModel,
    TicketDbTableModel,
)
from modules.ticket.service.db_browse.ticket_db_file_service import TicketDbFileService
from modules.ticket.util.ticket_db_path_util import quote_identifier
from modules.ticket.util.ticket_db_sqlite_util import execute, open_readonly_session
from utils.log_util import logger


class TicketDbCatalogService:
    """
    工单 DB 目录服务：构建"表/视图 + 字段 + 行数"的完整目录树。
    """

    # 目录构建整体超时（多次短查询合计），超过后按现有结果返回
    CATALOG_TIMEOUT_SECONDS = 20
    # 单表行数统计超时，大表统计慢时降级为未知，不拖慢整个目录
    ROW_COUNT_TIMEOUT_SECONDS = 3
    # 单库最多返回的对象数，避免异常库（数百张系统表）撑大响应
    MAX_OBJECTS = 500

    @classmethod
    def get_catalog(
        cls, db: Session, ticket_id: int, record_id: int | None, relative_file: str
    ) -> TicketDbCatalogModel:
        """
        读取指定数据库文件的完整目录。

        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :param relative_file: 数据库文件相对路径
        :return: 目录模型（表/视图、字段、行数）
        """
        started_at = time.monotonic()
        path = TicketDbFileService.resolve_path(db, ticket_id, record_id, relative_file)
        tables: list[TicketDbTableModel] = []
        with open_readonly_session(path, cls.CATALOG_TIMEOUT_SECONDS) as session:
            objects = cls._load_objects(session)
            if len(objects) > cls.MAX_OBJECTS:
                logger.warning(
                    f"DB 对象数量超过上限，已截断，file={relative_file}，total={len(objects)}，"
                    f"limit={cls.MAX_OBJECTS}"
                )
                objects = objects[: cls.MAX_OBJECTS]
            for name, object_type in objects:
                tables.append(
                    TicketDbTableModel(
                        name=name,
                        type=object_type,
                        row_count=cls.count_rows(session, name),
                        columns=cls.load_columns(session, name),
                    )
                )
        stat = path.stat()
        elapsed_ms = int((time.monotonic() - started_at) * 1000)
        logger.info(
            f"工单 DB 目录构建完成，ticket_id={ticket_id}，record_id={record_id}，file={relative_file}，"
            f"object_count={len(tables)}，elapsed_ms={elapsed_ms}"
        )
        return TicketDbCatalogModel(
            file=relative_file,
            size=stat.st_size,
            modified_at=datetime.fromtimestamp(stat.st_mtime),
            tables=tables,
            elapsed_ms=elapsed_ms,
        )

    @classmethod
    def _load_objects(cls, session) -> list[tuple[str, str]]:
        """
        读取库中的表与视图清单（排除 sqlite_ 内部表）。

        :param session: 只读会话
        :return: (名称, 类型) 元组列表，表在前、视图在后
        """
        session.arm(cls.CATALOG_TIMEOUT_SECONDS)
        _, rows, _ = execute(
            session,
            "SELECT name, type FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name",
        )
        return [(str(row.get("name") or ""), str(row.get("type") or "table")) for row in rows if row.get("name")]

    @classmethod
    def load_columns(cls, session, object_name: str) -> list[TicketDbColumnModel]:
        """
        读取表或视图的字段列表。

        :param session: 只读会话
        :param object_name: 表名或视图名
        :return: 字段模型列表
        """
        session.arm(cls.CATALOG_TIMEOUT_SECONDS)
        try:
            _, rows, _ = execute(session, f"PRAGMA table_info({quote_identifier(object_name)})")
        except ValueError as exc:
            logger.warning(f"读取 DB 字段失败，name={object_name}，reason={exc}")
            return []
        columns: list[TicketDbColumnModel] = []
        for row in rows:
            default_value = row.get("dflt_value")
            columns.append(
                TicketDbColumnModel(
                    ordinal=int(row.get("cid") or 0) + 1,
                    name=str(row.get("name") or ""),
                    type=str(row.get("type") or ""),
                    not_null=bool(row.get("notnull")),
                    primary_key=bool(row.get("pk")),
                    default_value=None if default_value is None else str(default_value),
                )
            )
        return columns

    @classmethod
    def count_rows(cls, session, object_name: str) -> int | None:
        """
        统计表或视图行数，统计超时或失败时返回 None。

        :param session: 只读会话
        :param object_name: 表名或视图名
        :return: 行数，未知时为 None
        """
        session.arm(cls.ROW_COUNT_TIMEOUT_SECONDS)
        try:
            _, rows, _ = execute(session, f"SELECT COUNT(*) AS total FROM {quote_identifier(object_name)}")
        except ValueError as exc:
            logger.info(f"DB 行数统计跳过，name={object_name}，reason={exc}")
            return None
        if not rows:
            return 0
        total = rows[0].get("total")
        return int(total) if isinstance(total, int) else None

    @classmethod
    def ensure_object_exists(cls, session, object_name: str) -> None:
        """
        校验表/视图存在，避免把任意标识符拼进 SQL。

        :param session: 只读会话
        :param object_name: 表名或视图名
        :return: 无
        :raises ValueError: 对象不存在时抛出
        """
        session.arm(cls.CATALOG_TIMEOUT_SECONDS)
        _, rows, _ = execute(
            session,
            "SELECT name FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')",
            (str(object_name or ""),),
        )
        if not rows:
            raise ValueError(f"数据表不存在：{object_name}")