from __future__ import annotations

from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from config.env import DataBaseConfig

# OceanBase（MySQL 兼容模式）不支持 NULLS FIRST / NULLS LAST 语法，
# 强制禁用 MySQL 方言编译器中的相应标志，避免生成不支持的关键字。
try:
    from sqlalchemy.dialects.mysql.base import MySQLCompiler

    MySQLCompiler.supports_nulls_first = False
    MySQLCompiler.supports_nulls_last = False
except ImportError:
    pass

DATABASE_BACKEND = (DataBaseConfig.db_type or "mysql").strip().lower()


def _resolve_sqlite_path(raw_path: str) -> str:
    if raw_path == ":memory:":
        return raw_path
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _build_database_url() -> str:
    if DataBaseConfig.db_url:
        return DataBaseConfig.db_url
    if DATABASE_BACKEND == "sqlite":
        sqlite_path = _resolve_sqlite_path(DataBaseConfig.db_sqlite_path)
        if sqlite_path == ":memory:":
            return "sqlite+pysqlite:///:memory:"
        return f"sqlite+pysqlite:///{sqlite_path}"
    return (
        f"mysql+pymysql://{DataBaseConfig.db_username}:{quote_plus(DataBaseConfig.db_password)}@"
        f"{DataBaseConfig.db_host}:{DataBaseConfig.db_port}/{DataBaseConfig.db_database}"
    )


def _build_async_database_url() -> str:
    """
    构建异步驱动连接串：MySQL 使用 aiomysql，SQLite 使用 aiosqlite。
    :return: 异步 SQLAlchemy 连接串
    """
    if DATABASE_BACKEND == "sqlite":
        sqlite_path = _resolve_sqlite_path(DataBaseConfig.db_sqlite_path)
        if sqlite_path == ":memory:":
            return "sqlite+aiosqlite:///:memory:"
        return f"sqlite+aiosqlite:///{sqlite_path}"
    return (
        f"mysql+aiomysql://{DataBaseConfig.db_username}:{quote_plus(DataBaseConfig.db_password)}@"
        f"{DataBaseConfig.db_host}:{DataBaseConfig.db_port}/{DataBaseConfig.db_database}"
    )


SQLALCHEMY_DATABASE_URL = _build_database_url()
SQLALCHEMY_ASYNC_DATABASE_URL = _build_async_database_url()


def _build_engine() -> Engine:
    common_kwargs = {
        "echo": DataBaseConfig.db_echo,
        "pool_pre_ping": True,
    }

    if DATABASE_BACKEND == "sqlite":
        connect_args = {
            "check_same_thread": False,
            "timeout": DataBaseConfig.db_connect_timeout,
        }
        if SQLALCHEMY_DATABASE_URL.endswith(":memory:"):
            return create_engine(
                SQLALCHEMY_DATABASE_URL,
                connect_args=connect_args,
                poolclass=StaticPool,
                **common_kwargs,
            )
        return create_engine(
            SQLALCHEMY_DATABASE_URL,
            connect_args=connect_args,
            **common_kwargs,
        )

    return create_engine(
        SQLALCHEMY_DATABASE_URL,
        max_overflow=DataBaseConfig.db_max_overflow,
        pool_size=DataBaseConfig.db_pool_size,
        pool_recycle=DataBaseConfig.db_pool_recycle,
        pool_timeout=DataBaseConfig.db_pool_timeout,
        connect_args={
            "connect_timeout": DataBaseConfig.db_connect_timeout,
            "read_timeout": DataBaseConfig.db_read_timeout,
            "write_timeout": DataBaseConfig.db_write_timeout,
        },
        **common_kwargs,
    )


def _sqlite_utf8_general_ci(value1: str | None, value2: str | None) -> int:
    left = (value1 or "").casefold()
    right = (value2 or "").casefold()
    if left < right:
        return -1
    if left > right:
        return 1
    return 0


engine = _build_engine()


def build_async_engine() -> AsyncEngine:
    """
    构建异步引擎实例（每次调用返回独立引擎与连接池）。

    使用场景：主服务全局 async_engine 之外，还需要在独立事件循环中访问数据库的
    子系统（如飞书事件派发线程）必须调用本函数创建专属引擎，禁止复用全局
    async_engine —— aiomysql 连接与创建它的事件循环绑定，跨循环复用会抛
    "Task got Future attached to a different loop"。
    """
    common_kwargs = {
        "echo": DataBaseConfig.db_echo,
        "pool_pre_ping": True,
    }

    if DATABASE_BACKEND == "sqlite":
        connect_args = {
            "check_same_thread": False,
            "timeout": DataBaseConfig.db_connect_timeout,
        }
        if SQLALCHEMY_ASYNC_DATABASE_URL.endswith(":memory:"):
            return create_async_engine(
                SQLALCHEMY_ASYNC_DATABASE_URL,
                connect_args=connect_args,
                poolclass=StaticPool,
                **common_kwargs,
            )
        return create_async_engine(
            SQLALCHEMY_ASYNC_DATABASE_URL,
            connect_args=connect_args,
            **common_kwargs,
        )

    return create_async_engine(
        SQLALCHEMY_ASYNC_DATABASE_URL,
        max_overflow=DataBaseConfig.db_max_overflow,
        pool_size=DataBaseConfig.db_pool_size,
        pool_recycle=DataBaseConfig.db_pool_recycle,
        pool_timeout=DataBaseConfig.db_pool_timeout,
        connect_args={
            # aiomysql.connect 只接受 connect_timeout，不接受 pymysql 的
            # read_timeout/write_timeout（异步驱动以 await 控制超时，无 socket 级参数）；
            # 读写超时由 SQLALCHEMY_WARN_20/语句超时机制兜底，此处仅保留连接超时
            "connect_timeout": DataBaseConfig.db_connect_timeout,
        },
        **common_kwargs,
    )


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# 异步引擎：MySQL 走 aiomysql（OceanBase MySQL 兼容模式协议一致），SQLite 走 aiosqlite。
# 会话工厂 expire_on_commit=False 避免 commit 后序列化响应时触发隐式 IO（MissingGreenlet）。
# 事务边界由 async_get_db 统一控制，语义与同步 get_db_pro 保持一致。
async_engine = build_async_engine()
AsyncSessionLocal = async_sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=async_engine,
    expire_on_commit=False,
)

if DATABASE_BACKEND == "sqlite":
    @event.listens_for(engine, "connect")
    def _register_sqlite_compatibility(dbapi_connection, connection_record):  # type: ignore[unused-ignore]
        del connection_record
        dbapi_connection.create_collation("utf8_general_ci", _sqlite_utf8_general_ci)
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

    # 异步引擎同样需要注册排序规则与外键约束：
    # SQLAlchemy 2.0 要求监听器挂在 sync_engine 上且为同步函数，
    # 协程操作通过适配层的 run_async 完成（create_collation 是原生同步 API，
    # 需包一层 async 闭包在驱动事件循环里执行）。
    @event.listens_for(async_engine.sync_engine, "connect")
    def _register_async_sqlite_compatibility(dbapi_connection, connection_record):  # type: ignore[unused-ignore]
        del connection_record

        async def _setup(raw_connection):
            raw_connection._conn.create_collation("utf8_general_ci", _sqlite_utf8_general_ci)

        dbapi_connection.run_async(_setup)
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")
        cursor.close()

my_metadata = MetaData()


class Base(DeclarativeBase):
    metadata = my_metadata
