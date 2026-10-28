"""工单 DB 在线查看的 SQLite 只读访问工具。

职责边界：只负责"以只读方式打开本地 SQLite 数据库文件、限制语句能力、控制执行时长、
把底层异常和二进制值整理成可展示结果"，不包含业务编排（由 db_browse 子服务负责）。

安全策略（四层）：
1. 连接层：`mode=ro` 只读打开，拒绝任何写事务；
2. 会话层：`PRAGMA query_only=1`，即使 SQL 绕过白名单也无法写入；
3. 语句层：`set_authorizer` 仅放行 SELECT / READ / FUNCTION / RECURSIVE 与只读 PRAGMA；
4. 时长层：`set_progress_handler` + 截止时间，超时中断失控查询。
"""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from modules.ticket.util.ticket_db_path_util import DB_COMPANION_SUFFIXES, build_friendly_size

# 单值最大展示字符数：超出后截断，避免单行 BLOB/TEXT 撑爆 JSON 响应
MAX_CELL_TEXT_LENGTH = 4096

# 允许在只读会话中执行的 PRAGMA 名称白名单（仅元数据查询类）
ALLOWED_PRAGMAS = {
    "table_info",
    "table_xinfo",
    "table_list",
    "index_list",
    "index_info",
    "index_xinfo",
    "foreign_key_list",
    "database_list",
    "collation_list",
    "encoding",
    "page_count",
    "page_size",
    "schema_version",
    "user_version",
    "compile_options",
}

# authorizer 放行的动作：只读查询与函数调用
_ALLOWED_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


class DbQueryTimeoutError(ValueError):
    """数据库查询超时错误，继承 ValueError 便于控制器统一转业务提示。"""


class ReadonlySqliteSession:
    """
    只读 SQLite 会话：包装连接、查询截止时间与热备副本清理。

    调用方在每个语句执行前调用 `arm(seconds)` 重新设定截止时间，
    避免建目录这类"多次短查询"场景被第一次的截止时间误伤。
    """

    def __init__(self, connection: sqlite3.Connection, temp_dir: Path | None = None):
        """
        初始化只读会话。
        :param connection: 已设置只读与白名单的 sqlite3 连接
        :param temp_dir: WAL 兜底复制时产生的临时目录，关闭时清理
        """
        self.connection = connection
        self.temp_dir = temp_dir
        self._deadline = 0.0
        self._timeout_seconds = 0

    def arm(self, timeout_seconds: float) -> None:
        """
        设定本次语句的截止时间。
        :param timeout_seconds: 允许执行的最大秒数
        :return: 无
        """
        seconds = max(float(timeout_seconds or 0), 1.0)
        self._timeout_seconds = int(seconds)
        self._deadline = time.monotonic() + seconds

    def timeout_message(self) -> str:
        """
        生成超时提示文本。
        :return: 中文提示
        """
        return f"查询超时（超过 {self._timeout_seconds} 秒已自动中断），请加条件或 LIMIT 后重试"

    def _on_progress(self) -> int:
        """
        SQLite 进度回调：超时返回非 0 值中断当前语句。
        :return: 0 继续执行，1 中断
        """
        return 1 if self._deadline and time.monotonic() > self._deadline else 0

    def close(self) -> None:
        """
        关闭连接并清理临时副本目录。
        :return: 无
        """
        try:
            self.connection.set_progress_handler(None, 0)
        except Exception:
            pass
        try:
            self.connection.close()
        except Exception:
            pass
        if self.temp_dir is not None:
            shutil.rmtree(self.temp_dir, ignore_errors=True)


@contextmanager
def open_readonly_session(path: Path, timeout_seconds: float = 15.0) -> Iterator[ReadonlySqliteSession]:
    """
    以只读方式打开 SQLite 数据库文件，失败时回退到"复制副本再读"。

    为什么需要副本兜底：WAL 模式数据库在缺少可写 -shm 时无法被 `mode=ro` 打开，
    直接报 `unable to open database file`；复制 db + -wal + -shm 到临时目录后按普通方式
    只读（query_only）打开即可读到未 checkpoint 的数据。

    :param path: 数据库文件绝对路径
    :param timeout_seconds: 打开与首次语句的默认超时秒数
    :return: 只读会话上下文
    :raises ValueError: 文件不可读或不是合法 SQLite 文件时抛出中文提示
    """
    session = _connect_readonly(path)
    session.arm(timeout_seconds)
    try:
        yield session
    finally:
        session.close()


def _connect_readonly(path: Path) -> ReadonlySqliteSession:
    """
    建立只读连接：先尝试原文件只读打开并试探读取，失败后复制副本打开。

    WAL 模式数据库在只读目录下可能在 connect 阶段成功、读取 schema 阶段才报错，
    因此打开后必须执行一次 `sqlite_master` 试探查询才能确认真正可读。

    :param path: 数据库文件绝对路径
    :return: 只读会话
    :raises ValueError: 打开失败时抛出中文提示
    """
    original: ReadonlySqliteSession | None = None
    try:
        original = _build_session(_open_uri(path))
        _probe(original)
        return original
    except sqlite3.Error:
        if original is not None:
            original.close()
    temp_dir: Path | None = None
    try:
        temp_dir = Path(tempfile.mkdtemp(prefix="ticket_db_"))
        copied = _copy_with_companions(path, temp_dir)
        return _build_session(_open_uri(copied, read_only=False), temp_dir=temp_dir)
    except sqlite3.Error as exc:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise ValueError(_format_open_error(path, exc)) from exc


def _open_uri(path: Path, read_only: bool = True) -> sqlite3.Connection:
    """
    按 URI 方式打开 SQLite 文件。
    :param path: 数据库文件路径
    :param read_only: 是否使用 mode=ro 只读打开
    :return: sqlite3 连接
    """
    # as_uri 负责 Windows 盘符与中文/空格路径的百分号编码，避免 URI 解析失败
    query = "mode=ro" if read_only else "mode=rw"
    uri = f"{path.resolve().as_uri()}?{query}"
    # timeout 控制锁等待；check_same_thread=False 允许在 FastAPI 线程池中跨线程读取
    return sqlite3.connect(uri, uri=True, timeout=5.0, check_same_thread=False)


def _probe(session: ReadonlySqliteSession) -> None:
    """
    试探性读取 sqlite_master，确认数据库真实可读。
    :param session: 只读会话
    :return: 无
    :raises sqlite3.Error: 无法读取时抛出，由调用方触发副本兜底
    """
    session.connection.execute("SELECT name FROM sqlite_master LIMIT 1").fetchall()


def _build_session(connection: sqlite3.Connection, temp_dir: Path | None = None) -> ReadonlySqliteSession:
    """
    为连接安装只读约束与超时回调。
    :param connection: 原始连接
    :param temp_dir: 副本临时目录
    :return: 只读会话
    """
    # 顺序要求：先设置 query_only，再安装 authorizer——authorizer 会拒绝 PRAGMA query_only 本身
    connection.execute("PRAGMA query_only = 1")
    connection.row_factory = sqlite3.Row
    connection.set_authorizer(_authorize)
    session = ReadonlySqliteSession(connection, temp_dir)
    connection.set_progress_handler(session._on_progress, 2000)
    return session


def _authorize(action: int, arg1: str | None, arg2: str | None, db_name: str | None, trigger: str | None) -> int:
    """
    SQLite authorizer 回调：只放行只读动作与只读 PRAGMA。

    :param action: SQLite 动作码
    :param arg1: 动作参数（PRAGMA 名称、函数名等）
    :param arg2: 动作参数（PRAGMA 参数等）
    :param db_name: 数据库名
    :param trigger: 触发器名
    :return: sqlite3.SQLITE_OK 放行 / sqlite3.SQLITE_DENY 拒绝
    """
    del arg2, db_name, trigger
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_PRAGMA:
        name = str(arg1 or "").strip().lower()
        if name in ALLOWED_PRAGMAS:
            return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _copy_with_companions(path: Path, target_dir: Path) -> Path:
    """
    复制数据库文件及其 -wal/-shm/-journal 附带文件到临时目录。
    :param path: 源数据库文件
    :param target_dir: 目标目录
    :return: 目标数据库文件路径
    """
    target = target_dir / path.name
    shutil.copy2(path, target)
    for suffix in DB_COMPANION_SUFFIXES:
        companion = path.with_name(path.name + suffix)
        if companion.exists():
            shutil.copy2(companion, target_dir / (path.name + suffix))
    return target


def _format_open_error(path: Path, exc: BaseException) -> str:
    """
    把打开失败的底层异常翻译成中文提示。
    :param path: 数据库文件路径
    :param exc: 底层异常
    :return: 中文错误提示
    """
    detail = str(exc).strip()
    if "not a database" in detail.lower() or "file is encrypted" in detail.lower():
        return "该文件不是可识别的 SQLite 数据库（可能已加密或损坏），无法在线打开"
    if "unable to open database file" in detail.lower():
        size = path.stat().st_size if path.exists() else 0
        return f"数据库文件无法以只读方式打开（文件 {build_friendly_size(size)}），可能被占用或缺少读取权限"
    return f"打开数据库失败：{detail or '未知错误'}"


def execute(
    session: ReadonlySqliteSession,
    sql: str,
    params: tuple[Any, ...] = (),
    max_rows: int | None = None,
    max_cell_length: int = MAX_CELL_TEXT_LENGTH,
) -> tuple[list[str], list[dict[str, Any]], bool]:
    """
    执行只读语句并按需限制返回行数。

    :param session: 只读会话
    :param sql: 单条只读 SQL
    :param params: 绑定参数，禁止用字符串拼接传值
    :param max_rows: 最大返回行数，None 表示读取全部（调用方需自行控制）
    :param max_cell_length: 单个单元格文本最大保留长度，超出会截断并标注原长度
    :return: (列名列表, 行字典列表, 是否被截断)
    :raises ValueError: SQL 被拒绝、超时或语法错误时抛出中文提示
    """
    try:
        cursor = session.connection.execute(sql, params)
    except sqlite3.DatabaseError as exc:
        raise ValueError(_format_sql_error(exc, session)) from exc

    columns = [str(item[0]) for item in (cursor.description or [])]
    truncated = False
    try:
        if not columns:
            return columns, [], truncated
        if max_rows is None:
            fetched = cursor.fetchall()
        else:
            fetched = cursor.fetchmany(int(max_rows) + 1)
            if len(fetched) > int(max_rows):
                truncated = True
                fetched = fetched[: int(max_rows)]
        rows = [
            {
                columns[index]: normalize_cell(record[index], max_length=max_cell_length)
                for index in range(len(columns))
            }
            for record in fetched
        ]
    except sqlite3.DatabaseError as exc:
        raise ValueError(_format_sql_error(exc, session)) from exc
    finally:
        try:
            cursor.close()
        except Exception:
            pass
    return columns, rows, truncated


def _format_sql_error(exc: BaseException, session: ReadonlySqliteSession) -> str:
    """
    把 SQL 执行异常翻译成中文提示。
    :param exc: 底层异常
    :param session: 只读会话，用于生成超时提示
    :return: 中文错误提示
    """
    detail = str(exc).strip()
    lowered = detail.lower()
    if "interrupted" in lowered:
        return session.timeout_message()
    if "not authorized" in lowered:
        return "当前仅允许只读查询（SELECT / WITH / EXPLAIN / 只读 PRAGMA）"
    if "query_only" in lowered:
        return "数据库以只读方式打开，不支持写入、修改或删除"
    if "you can only execute one statement at a time" in lowered:
        return "仅支持单条 SQL，请去掉多余语句或分多次执行"
    if "no such table" in lowered:
        return f"数据表不存在：{detail}"
    if "no such column" in lowered:
        return f"字段不存在：{detail}"
    return f"SQL 执行失败：{detail or '未知错误'}"


def fetch_first_row(
    session: ReadonlySqliteSession,
    sql: str,
    params: tuple[Any, ...] = (),
) -> tuple[Any, ...] | None:
    """
    执行只读语句并返回首行原始元组，不做长度截断（供单元格详情按需取完整值）。

    :param session: 只读会话
    :param sql: 单条只读 SQL
    :param params: 绑定参数
    :return: 首行元组；无数据时返回 None
    :raises ValueError: SQL 被拒绝、超时或语法错误时抛出中文提示
    """
    cursor = None
    try:
        cursor = session.connection.execute(sql, params)
        return cursor.fetchone()
    except sqlite3.DatabaseError as exc:
        raise ValueError(_format_sql_error(exc, session)) from exc
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:
                pass


def normalize_cell(value: Any, max_length: int = MAX_CELL_TEXT_LENGTH) -> Any:
    """
    把 SQLite 原始值转成可安全 JSON 序列化的值。

    :param value: SQLite 返回值（None/int/float/str/bytes）
    :param max_length: 文本最大保留长度，超出时截断并标注原长度
    :return: 归一化后的值
    """
    limit = max(int(max_length or MAX_CELL_TEXT_LENGTH), 1)
    if value is None or isinstance(value, (int, float, str)):
        if isinstance(value, str) and len(value) > limit:
            return f"{value[:limit]}…（已截断，原长度 {len(value)}）"
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"0x{raw.hex()}"
        if len(text) > limit:
            return f"{text[:limit]}…（已截断，原长度 {len(text)}）"
        return text
    return str(value)


def infer_column_types(columns: list[str], rows: list[dict[str, Any]]) -> list[str]:
    """
    按首个非空值推断结果列类型，用于前端表头展示。
    :param columns: 列名列表
    :param rows: 结果行
    :return: 与列顺序一致的类型名列表
    """
    types: list[str] = []
    for name in columns:
        inferred = ""
        for row in rows:
            value = row.get(name)
            if value is None:
                continue
            if isinstance(value, bool):
                inferred = "BOOLEAN"
            elif isinstance(value, int):
                inferred = "INTEGER"
            elif isinstance(value, float):
                inferred = "REAL"
            else:
                inferred = "TEXT"
            break
        types.append(inferred)
    return types