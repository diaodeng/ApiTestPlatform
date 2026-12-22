from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import quote_plus

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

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


def build_async_engine(poolclass: type | None = None) -> AsyncEngine:
    """
    构建异步引擎实例（每次调用返回独立引擎与连接池）。

    使用场景：主服务全局 async_engine 之外，还需要在独立事件循环中访问数据库的
    子系统（如飞书事件派发线程）必须调用本函数创建专属引擎，禁止复用全局
    async_engine —— aiomysql 连接与创建它的事件循环绑定，跨循环复用会抛
    "Task got Future attached to a different loop"。

    :param poolclass: 连接池类；传 NullPool 时引擎不保留任何连接（取用新建、
                      归还即关闭），适用于会反复以 asyncio.run 新建临时事件循环
                      访问数据库的同步桥接链路（如工单附件识别同步桥接），
                      从根本上杜绝跨事件循环复用连接；默认 None 走常规连接池。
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
            # 内存库必须 StaticPool：所有连接共享同一内存库，NullPool 会导致
            # 每个连接看到空库。内存库仅测试使用，不存在跨循环复用问题。
            return create_async_engine(
                SQLALCHEMY_ASYNC_DATABASE_URL,
                connect_args=connect_args,
                poolclass=StaticPool,
                **common_kwargs,
            )
        return create_async_engine(
            SQLALCHEMY_ASYNC_DATABASE_URL,
            connect_args=connect_args,
            poolclass=poolclass,
            **common_kwargs,
        )

    mysql_kwargs: dict = {
        "connect_args": {
            # aiomysql.connect 只接受 connect_timeout，不接受 pymysql 的
            # read_timeout/write_timeout（异步驱动以 await 控制超时，无 socket 级参数）；
            # 读写超时由 SQLALCHEMY_WARN_20/语句超时机制兜底，此处仅保留连接超时
            "connect_timeout": DataBaseConfig.db_connect_timeout,
        },
        **common_kwargs,
    }
    if poolclass is None:
        # 常规路径：QueuePool 系列参数仅在非 NullPool 时传入，
        # NullPool 不支持 pool_size/pool_recycle 等参数（传入会 TypeError）
        mysql_kwargs.update(
            max_overflow=DataBaseConfig.db_max_overflow,
            pool_size=DataBaseConfig.db_pool_size,
            pool_recycle=DataBaseConfig.db_pool_recycle,
            pool_timeout=DataBaseConfig.db_pool_timeout,
        )
    else:
        mysql_kwargs["poolclass"] = poolclass
    return create_async_engine(SQLALCHEMY_ASYNC_DATABASE_URL, **mysql_kwargs)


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

# 同步桥接专用异步引擎（NullPool）：工单附件识别等同步链路桥接会在定时任务
# 运行中途反复以 asyncio.run 新建临时事件循环访问数据库，而任务主循环本身
# 也持有全局 async_engine 的连接池——两个循环交替向同一个池写入/取出连接，
# 会取到绑定在已销毁旧循环上的连接，抛 "Task got Future attached to a
# different loop"（任务前 dispose 只能保证启动瞬间池为空，防不住运行期交叉）。
# NullPool 不保留任何连接（取用新建、归还即关闭），从根本上隔离该问题；
# 桥接链路低频触发，无池化带来的建连开销可接受。
bridge_async_engine = build_async_engine(poolclass=NullPool)
BridgeAsyncSessionLocal = async_sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=bridge_async_engine,
    expire_on_commit=False,
)

# 定时任务专用异步引擎（NullPool）：定时任务协程由 celery_tasks 的
# _execute_job_function 以 asyncio.run 驱动，每个任务一个临时事件循环；
# 多个任务循环交替共用全局 async_engine 池时，任务运行中途连接失效触发
# reconnect，会 checkout 到其他任务循环归还的旧连接，pool_pre_ping 对
# 已销毁旧循环上的 Future 发 ping 抛 "Task got Future attached to a
# different loop"（2026-12-17 refresh_credentials 每小时整点必现）。
# 任务前 dispose 只能清空启动瞬间的池，防不住运行期交叉复用。
# 与 bridge 引擎同理改用 NullPool：连接即用即建、用完即关，物理上
# 消除跨循环复用；定时任务频次低，建连开销可接受。
job_async_engine = build_async_engine(poolclass=NullPool)
JobAsyncSessionLocal = async_sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=job_async_engine,
    expire_on_commit=False,
)

# ---------------------------------------------------------------------------
# 循环感知会话工厂（注册制）：根治业务服务嵌套会话的跨事件循环复用
#
# 背景：aiomysql 连接与创建它的事件循环绑定（连接内 await 的 Future 属于
# 该循环）。带连接池的引擎（QueuePool）绝不能跨循环共享——B 循环 checkout
# 到 A 循环归还的空闲连接后，pool_pre_ping 在 B 循环 await A 循环的 Future，
# 必抛 "Task got Future attached to a different loop"。三次线上实锤：
# 2026-10-13 派发循环复用全局池、2026-12-17 celery 临时循环间交叉复用、
# 2026-12-22 派发循环经业务服务嵌套的全局 AsyncSessionLocal 复用主循环池。
#
# 现有三套引擎（全局/Bridge/Job）本质是"长寿命循环专属池 + 临时循环
# NullPool"的手工先例，但业务服务内部 `async with AsyncSessionLocal()` 的
# 嵌套点写死全局工厂，哪条链路（派发循环/celery）调到就绑到主循环的池。
#
# 本机制把"按循环选池"下沉为唯一事实源：
# - 常驻循环启动时调用 register_persistent_loop 登记专属工厂
#   （主循环=全局工厂、派发循环=其 start_consumer 自建工厂，不新建引擎）；
# - 业务嵌套点统一改用 loop_bound_session_factory()：调用方无需感知自己
#   跑在哪个循环上，同一行业务代码被任何链路调用都取到正确的池；
# - 未登记循环（celery 临时循环、同步桥接 asyncio.run 等）统一回退
#   NullPool 工厂——NullPool 取用新建、归还即关，池内永不驻留连接，
#   任何循环用都安全，物理上消除跨循环复用。
# ---------------------------------------------------------------------------

# 常驻事件循环登记表：id(loop) -> 该循环专属的会话工厂
_persistent_loop_factories: dict[int, async_sessionmaker] = {}


def register_persistent_loop(loop: asyncio.AbstractEventLoop, session_factory: async_sessionmaker) -> None:
    """
    登记常驻事件循环与其专属异步会话工厂。

    实现过程：以 id(loop) 为键登记；循环是进程级长寿命对象，id 稳定；
    重复登记同一循环时后者覆盖前者（允许工厂替换，如派发服务重建）。
    :param loop: 常驻事件循环（主服务循环、飞书事件派发循环）
    :param session_factory: 绑定该循环专属引擎的会话工厂
    :return: 无
    """
    _persistent_loop_factories[id(loop)] = session_factory


def unregister_persistent_loop(loop: asyncio.AbstractEventLoop) -> None:
    """
    取消常驻事件循环登记（循环关闭前调用，防止 id 复用后误命中）。

    :param loop: 已登记的常驻事件循环
    :return: 无
    """
    _persistent_loop_factories.pop(id(loop), None)


def loop_bound_session_factory() -> async_sessionmaker:
    """
    返回当前运行事件循环所属的异步会话工厂（业务嵌套会话统一入口）。

    实现过程：
    1. 无运行中事件循环（同步上下文误用）→ 显式报错，提示改用同步 SessionLocal；
    2. 当前循环已登记 → 返回其专属工厂（连接池复用，主循环=全局工厂）；
    3. 未登记循环（celery 临时循环/同步桥接 asyncio.run）→ 返回 NullPool
       共享工厂，连接即用即建、用完即关，杜绝跨循环复用。
    :return: 当前循环可安全使用的 async_sessionmaker
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError as exc:
        raise RuntimeError(
            "loop_bound_session_factory 必须在异步上下文内调用；"
            "同步链路请使用 SessionLocal（同步会话）"
        ) from exc
    return _persistent_loop_factories.get(id(loop), BridgeAsyncSessionLocal)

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
    def _attach_async_sqlite_compat(sync_engine) -> None:
        """为指定异步引擎的 sync_engine 挂载 sqlite 兼容监听器（排序规则+外键）。"""

        @event.listens_for(sync_engine, "connect")
        def _register_async_sqlite_compatibility(dbapi_connection, connection_record):  # type: ignore[unused-ignore]
            del connection_record

            async def _setup(raw_connection):
                raw_connection._conn.create_collation("utf8_general_ci", _sqlite_utf8_general_ci)

            dbapi_connection.run_async(_setup)
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.close()

    _attach_async_sqlite_compat(async_engine.sync_engine)
    # 桥接引擎（NullPool）同样注册，保证 sqlite 测试环境下桥接链路行为一致
    _attach_async_sqlite_compat(bridge_async_engine.sync_engine)
    # Job 引擎（NullPool）同 Bridge：loop_bound_session_factory 的临时循环
    # 回退路径在 sqlite 测试环境同样需要排序规则与外键约束
    _attach_async_sqlite_compat(job_async_engine.sync_engine)

my_metadata = MetaData()


class Base(DeclarativeBase):
    metadata = my_metadata
