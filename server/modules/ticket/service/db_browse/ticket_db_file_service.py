"""工单 DB 在线查看：数据库文件发现与路径解析服务。

职责边界：
- 只负责"在日志解压目录里找出可读的 SQLite 文件"和"把前端相对路径解析为安全绝对路径"；
- 记录归属校验通过 DAO 完成，不做业务状态机、不发送通知；
- 具体表结构与数据查询由 catalog/query 子服务承担。
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.vo.ticket_db_vo import TicketDbFileModel
from modules.ticket.service.log_pull.ticket_log_service import LogService
from modules.ticket.util.ticket_db_path_util import is_db_file_name, is_sqlite_file, resolve_db_path
from modules.ticket.util.ticket_db_sqlite_util import execute, open_readonly_session
from utils.log_util import logger


class TicketDbFileService:
    """
    工单 DB 文件服务：列出解压目录中的 SQLite 文件并解析安全路径。
    """

    # 单个数据库文件大小上限，与日志解压总字节上限（2GB）保持一致
    MAX_DB_FILE_BYTES = 2 * 1024 ** 3
    # 单次列出的数据库文件数量上限，避免异常压缩包（成千上万个 .db）拖垮页面
    MAX_DB_FILE_COUNT = 50

    @classmethod
    def list_files(
        cls, db: Session, ticket_id: int, record_id: int | None = None
    ) -> list[TicketDbFileModel]:
        """
        列出指定工单/拉取记录解压目录下可在线查看的数据库文件。

        :param db: 数据库会话，用于校验拉取记录归属
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID，为空时使用工单级目录
        :return: 数据库文件列表（按相对路径排序）
        """
        started_at = time.monotonic()
        cls.ensure_record_accessible(db, ticket_id, record_id)
        extract_dir = LogService.extract_dir(ticket_id, record_id)
        if not extract_dir.exists():
            logger.info(f"工单 DB 查看未找到解压目录，ticket_id={ticket_id}，record_id={record_id}，dir={extract_dir}")
            return []

        result: list[TicketDbFileModel] = []
        for path in sorted(extract_dir.rglob("*")):
            if len(result) >= cls.MAX_DB_FILE_COUNT:
                logger.warning(
                    f"工单 DB 文件数量超过上限，已截断，ticket_id={ticket_id}，record_id={record_id}，"
                    f"limit={cls.MAX_DB_FILE_COUNT}"
                )
                break
            if not path.is_file() or path.is_symlink() or not is_db_file_name(path):
                continue
            stat = path.stat()
            if stat.st_size <= 0:
                continue
            # 文件头不匹配或超过大小上限的伪 .db 文件不进入列表，避免用户点到打不开的条目
            if stat.st_size > cls.MAX_DB_FILE_BYTES or not is_sqlite_file(path):
                logger.warning(
                    f"跳过非法 DB 文件，ticket_id={ticket_id}，record_id={record_id}，"
                    f"file={path.name}，size={stat.st_size}"
                )
                continue
            result.append(
                TicketDbFileModel(
                    file=path.relative_to(extract_dir).as_posix(),
                    size=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime),
                    table_count=cls.count_tables(path),
                )
            )
        logger.info(
            f"工单 DB 文件列表加载完成，ticket_id={ticket_id}，record_id={record_id}，"
            f"file_count={len(result)}，elapsed_ms={int((time.monotonic() - started_at) * 1000)}"
        )
        return result

    @classmethod
    def count_tables(cls, path: Path) -> int:
        """
        统计数据库中的表与视图数量，打开失败时返回 0（不阻断文件列表）。

        :param path: 数据库文件路径
        :return: 表与视图数量
        """
        try:
            with open_readonly_session(path, timeout_seconds=3) as session:
                session.arm(3)
                _, rows, _ = execute(
                    session,
                    "SELECT name FROM sqlite_master "
                    "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'",
                )
                return len(rows)
        except Exception as exc:
            logger.warning(f"统计 DB 表数量失败，path={path}，reason={exc}")
            return 0

    @classmethod
    def resolve_path(
        cls, db: Session, ticket_id: int, record_id: int | None, relative_file: str
    ) -> Path:
        """
        把前端传入的相对路径解析为解压目录内的真实数据库文件路径。

        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :param relative_file: 相对路径
        :return: 数据库文件绝对路径
        :raises ValueError: 记录不可访问、路径越权或文件非法时抛出
        """
        cls.ensure_record_accessible(db, ticket_id, record_id)
        extract_dir = LogService.extract_dir(ticket_id, record_id)
        if not extract_dir.exists():
            raise ValueError("日志尚未准备完成，请先点击查看并等待解压完成")
        path = resolve_db_path(extract_dir, relative_file)
        size = path.stat().st_size
        if size > cls.MAX_DB_FILE_BYTES:
            raise ValueError("数据库文件超过在线查看上限（2GB），请下载压缩包后本地查看")
        logger.info(
            f"工单 DB 文件路径解析成功，ticket_id={ticket_id}，record_id={record_id}，"
            f"file={relative_file}，size={size}"
        )
        return path

    @classmethod
    def ensure_record_accessible(cls, db: Session, ticket_id: int, record_id: int | None) -> None:
        """
        校验日志拉取记录存在且属于当前工单，防止跨工单读取他人数据。

        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID，为空时不做校验（工单级目录）
        :return: 无
        :raises ValueError: 记录不存在或不属于当前工单时抛出
        """
        if not record_id:
            return
        record = TicketLogPullDao.get_record_meta_by_id(db, int(record_id))
        if not record:
            raise ValueError("日志拉取记录不存在")
        record_ticket_id = int(record.ticket_id or 0)
        if record_ticket_id > 0 and record_ticket_id != int(ticket_id or 0):
            logger.warning(
                f"DB 查看拒绝跨工单访问，ticket_id={ticket_id}，record_id={record_id}，"
                f"record_ticket_id={record_ticket_id}"
            )
            raise ValueError("日志拉取记录不属于当前工单")