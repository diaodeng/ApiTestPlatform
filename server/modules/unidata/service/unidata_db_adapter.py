"""数据查询 DB 直连适配器（同步 DBAPI 实现，异步调用方必须经 run_in_threadpool 包装）。

覆盖数据源类型与驱动：
- mysql / doris / oceanbase：MySQL 协议，pymysql（Doris FE 与 OB MySQL 租户均兼容 information_schema）
- oracle：python-oracledb thin 模式（免 Oracle Client 安装），元数据走 ALL_* 系统视图

只负责协议细节（连接参数、元数据 SQL、结果归一），不做业务编排；
所有异常统一转译为带中文指引的 ValueError 或 (False, message) 元组。
"""
import json
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

import pymysql
from pymysql.constants import FIELD_TYPE

from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.entity.vo.unidata_vo import (
    UnidataColumnModel,
    UnidataDatabaseModel,
    UnidataQueryColumnModel,
    UnidataQueryResultModel,
    UnidataTableModel,
)
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_ORACLE,
    is_mysql_protocol_type,
)
from utils.api_key_util import ApiKeyUtil
from utils.log_util import logger

try:
    # oracledb 为可选直连依赖：未安装时仅 Oracle 类型不可用，其余类型不受影响
    import oracledb
except ImportError:  # pragma: no cover - 取决于部署环境是否安装
    oracledb = None

# 建连超时秒数：与网关链路一致，网络不通时快速失败而不是跟随读超时挂起
_CONNECT_TIMEOUT_SECONDS = 10
# 元数据/探活查询的读超时兜底秒数
_METADATA_TIMEOUT_SECONDS = 30
# 默认字符集（MySQL 系）
_DEFAULT_CHARSET = "utf8mb4"
# 默认过滤的 MySQL 系系统库（OB MySQL 租户的 oceanbase 库一并隐藏）
_MYSQL_SYSTEM_DATABASES = {"information_schema", "mysql", "performance_schema", "sys", "oceanbase"}
# pymysql 字段类型码 -> 类型名反查表（cursor.description 的 type_code 是整数）
_MYSQL_TYPE_NAMES: dict[int, str] = {
    code: name for name, code in FIELD_TYPE.__dict__.items() if isinstance(code, int)
}
# VAR_STRING 在 MySQL 8 中即 VARCHAR，展示更直观
_MYSQL_TYPE_NAME_OVERRIDES = {"VAR_STRING": "VARCHAR"}


class UnidataDbAdapter:
    """DBAPI 直连适配器：连接、元数据浏览、只读查询执行。"""

    # ---------------------------------------------------------------- 探活

    @classmethod
    def test_connection_sync(cls, ds: UnidataDatasource, timeout_seconds: int) -> tuple[bool, str]:
        """真实建连探活（SELECT 1 / SELECT 1 FROM DUAL），返回 (是否可用, 失败原因)。

        :param ds: 数据源 ORM 实体（含密码密文）
        :param timeout_seconds: 建连与探活的超时秒数
        """
        started = time.monotonic()
        try:
            conn = cls._connect(ds, timeout_seconds=timeout_seconds)
        except Exception as exc:  # 建连失败的错误转译是本方法的核心职责
            return False, cls._translate_error(ds, exc)
        try:
            cursor = conn.cursor()
            try:
                probe_sql = "SELECT 1 FROM DUAL" if ds.source_type == DATASOURCE_TYPE_ORACLE else "SELECT 1"
                cursor.execute(probe_sql)
                cursor.fetchall()
            finally:
                cursor.close()
        except Exception as exc:
            return False, cls._translate_error(ds, exc)
        finally:
            cls._close_quietly(conn)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        logger.info(f"数据源探活成功: code={ds.code} type={ds.source_type} host={ds.host} elapsedMs={elapsed_ms}")
        return True, ""

    # ---------------------------------------------------------------- 元数据

    @classmethod
    @contextmanager
    def _error_translation(cls, ds: UnidataDatasource):
        """把 DBAPI 抛出的原生异常统一转译为带中文指引的 ValueError。

        DBAPI 异常（表不存在、权限不足、语法错误、网络断开等）若不转译，会穿透到
        控制器（只捕获 ValueError）而变成 500；这里统一转成业务错误，与网关链路口径一致。
        """
        try:
            yield
        except ValueError:
            # 已是业务错误（如库名为空）直接透传，避免被二次包装
            raise
        except Exception as exc:
            logger.warning(
                f"直连数据源操作失败: code={ds.code} type={ds.source_type} error={type(exc).__name__}: {exc}"
            )
            raise ValueError(cls._translate_error(ds, exc)) from exc

    @classmethod
    def list_databases_sync(cls, ds: UnidataDatasource) -> list[UnidataDatabaseModel]:
        """枚举库清单（Oracle 为有权限的 schema）。默认隐藏系统库，可用 connectParams.showSystemDatabases 打开。"""
        with cls._error_translation(ds):
            return cls._list_databases_impl(ds)

    @classmethod
    def _list_databases_impl(cls, ds: UnidataDatasource) -> list[UnidataDatabaseModel]:
        """库清单实现（异常转译由 list_databases_sync 统一包裹）。"""
        params = cls._parse_connect_params(ds)
        show_system = bool(params.get("showSystemDatabases"))
        rows: list[tuple] = []
        if is_mysql_protocol_type(ds.source_type):
            conn = cls._connect(ds, timeout_seconds=_METADATA_TIMEOUT_SECONDS)
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT schema_name FROM information_schema.schemata ORDER BY schema_name")
                rows = cursor.fetchall()
                cursor.close()
            finally:
                cls._close_quietly(conn)
            databases = [
                UnidataDatabaseModel(name=str(row[0]), layer="", auth_types=[], wildcard=False)
                for row in rows
                if show_system or str(row[0]) not in _MYSQL_SYSTEM_DATABASES
            ]
        else:
            conn = cls._connect(ds, timeout_seconds=_METADATA_TIMEOUT_SECONDS)
            try:
                cursor = conn.cursor()
                # 只展示当前账号能看到的 schema（all_tables 的 owner 去重），避免 all_users 全量系统用户噪声
                cursor.execute("SELECT DISTINCT owner FROM all_tables ORDER BY owner")
                rows = cursor.fetchall()
                cursor.close()
            finally:
                cls._close_quietly(conn)
            databases = [
                UnidataDatabaseModel(name=str(row[0]), layer="", auth_types=[], wildcard=False)
                for row in rows
                if row[0]
            ]
        logger.info(f"已获取直连数据源库清单: code={ds.code} type={ds.source_type} databases={len(databases)}")
        return databases

    @classmethod
    def list_tables_sync(
        cls, ds: UnidataDatasource, db_name: str, keyword: str, page_no: int, page_size: int
    ) -> dict:
        """分页枚举指定库下的表；返回 {total, rows}（rows 为 UnidataTableModel 列表）。

        :param db_name: 库名（MySQL 系）或 schema（Oracle）；为空时回退数据源默认库/登录用户
        """
        with cls._error_translation(ds):
            return cls._list_tables_impl(ds, db_name, keyword, page_no, page_size)

    @classmethod
    def _list_tables_impl(
        cls, ds: UnidataDatasource, db_name: str, keyword: str, page_no: int, page_size: int
    ) -> dict:
        """表清单实现（异常转译由 list_tables_sync 统一包裹）。"""
        normalized_db = (db_name or "").strip()
        if not normalized_db:
            normalized_db = ds.db_name if is_mysql_protocol_type(ds.source_type) else ds.username.upper()
        if not normalized_db:
            raise ValueError("库名不能为空，且数据源未配置默认库")
        filtered_keyword = (keyword or "").strip()
        rows: list[UnidataTableModel] = []
        total = 0
        if is_mysql_protocol_type(ds.source_type):
            where = ["table_schema = %s"]
            args: list = [normalized_db]
            if filtered_keyword:
                where.append("(table_name LIKE %s OR table_comment LIKE %s)")
                like = f"%{filtered_keyword}%"
                args.extend([like, like])
            where_sql = " AND ".join(where)
            conn = cls._connect(ds, timeout_seconds=_METADATA_TIMEOUT_SECONDS)
            try:
                cursor = conn.cursor()
                cursor.execute(f"SELECT COUNT(*) FROM information_schema.tables WHERE {where_sql}", args)
                total = int(cursor.fetchone()[0])
                cursor.execute(
                    "SELECT table_name, table_comment FROM information_schema.tables "
                    f"WHERE {where_sql} ORDER BY table_name LIMIT %s OFFSET %s",
                    [*args, page_size, (page_no - 1) * page_size],
                )
                for table_name, table_comment in cursor.fetchall():
                    rows.append(
                        UnidataTableModel(
                            name=f"{normalized_db}.{table_name}",
                            table_name=str(table_name),
                            chinese_name="",
                            comment=str(table_comment or ""),
                            owner="",
                        )
                    )
                cursor.close()
            finally:
                cls._close_quietly(conn)
        else:
            owner = normalized_db.upper()
            where = ["t.owner = :owner"]
            bind: dict = {"owner": owner}
            if filtered_keyword:
                where.append("t.table_name LIKE :kw")
                bind["kw"] = f"%{filtered_keyword.upper()}%"
            where_sql = " AND ".join(where)
            conn = cls._connect(ds, timeout_seconds=_METADATA_TIMEOUT_SECONDS)
            try:
                cursor = conn.cursor()
                cursor.execute(f"SELECT COUNT(*) FROM all_tables t WHERE {where_sql}", bind)
                total = int(cursor.fetchone()[0])
                # 分页使用 OFFSET/FETCH（Oracle 12c+ 语法）
                cursor.execute(
                    "SELECT t.table_name, c.comments FROM all_tables t "
                    "LEFT JOIN all_tab_comments c ON c.owner = t.owner AND c.table_name = t.table_name "
                    f"WHERE {where_sql} ORDER BY t.table_name "
                    "OFFSET :offset ROWS FETCH NEXT :limit_rows ROWS ONLY",
                    {**bind, "offset": (page_no - 1) * page_size, "limit_rows": page_size},
                )
                for table_name, comment in cursor.fetchall():
                    rows.append(
                        UnidataTableModel(
                            name=f"{owner}.{table_name}",
                            table_name=str(table_name),
                            chinese_name="",
                            comment=str(comment or ""),
                            owner=owner,
                        )
                    )
                cursor.close()
            finally:
                cls._close_quietly(conn)
        logger.info(
            f"已获取直连数据源表清单: code={ds.code} db={normalized_db} keyword={filtered_keyword or '-'} "
            f"total={total} page={page_no}/{page_size}"
        )
        return {"total": total, "rows": rows}

    @classmethod
    def list_columns_sync(cls, ds: UnidataDatasource, table_full_name: str) -> list[UnidataColumnModel]:
        """枚举表字段（名称/类型/备注），表全名 db.table；缺库时回退默认库/登录用户 schema。"""
        with cls._error_translation(ds):
            return cls._list_columns_impl(ds, table_full_name)

    @classmethod
    def _list_columns_impl(cls, ds: UnidataDatasource, table_full_name: str) -> list[UnidataColumnModel]:
        """表字段实现（异常转译由 list_columns_sync 统一包裹）。"""
        normalized = (table_full_name or "").strip()
        if "." in normalized:
            db_part, table_part = normalized.split(".", 1)
        else:
            db_part, table_part = "", normalized
        if is_mysql_protocol_type(ds.source_type):
            schema = (db_part or ds.db_name).strip()
            if not schema:
                raise ValueError(f"表全名格式错误：'{normalized}'，应为 db.table 格式（数据源也未配置默认库）")
            sql = (
                "SELECT column_name, column_type, column_comment FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position"
            )
            args: list = [schema, table_part]
        else:
            schema = (db_part or ds.username).strip().upper()
            if not schema:
                raise ValueError(f"表全名格式错误：'{normalized}'，应为 schema.table 格式（数据源也未配置登录用户）")
            sql = (
                "SELECT c.column_name, c.data_type, cm.comments FROM all_tab_columns c "
                "LEFT JOIN all_col_comments cm ON cm.owner = c.owner AND cm.table_name = c.table_name "
                "AND cm.column_name = c.column_name "
                "WHERE c.owner = :owner AND c.table_name = :table_name ORDER BY c.column_id"
            )
            args = {"owner": schema, "table_name": table_part.upper()}
        conn = cls._connect(ds, timeout_seconds=_METADATA_TIMEOUT_SECONDS)
        try:
            cursor = conn.cursor()
            cursor.execute(sql, args)
            raw_rows = cursor.fetchall()
            cursor.close()
        finally:
            cls._close_quietly(conn)
        columns = [
            UnidataColumnModel(name=str(row[0]), type=str(row[1] or ""), comment=str(row[2] or ""))
            for row in raw_rows
            if row[0]
        ]
        logger.info(f"已获取直连数据源表字段: code={ds.code} table={normalized} columns={len(columns)}")
        return columns

    # ---------------------------------------------------------------- 查询执行

    @classmethod
    def execute_query_sync(
        cls, ds: UnidataDatasource, sql: str, max_rows: int, timeout_seconds: int
    ) -> UnidataQueryResultModel:
        """执行只读 SQL 并归一结果（只读白名单校验已在异步编排层完成）。

        :param ds: 数据源 ORM 实体
        :param sql: 已通过方言校验的单条只读 SQL
        :param max_rows: 最大返回行数（多取一行判断截断标记）
        :param timeout_seconds: 查询超时秒数
        """
        with cls._error_translation(ds):
            return cls._execute_query_impl(ds, sql, max_rows, timeout_seconds)

    @classmethod
    def _execute_query_impl(
        cls, ds: UnidataDatasource, sql: str, max_rows: int, timeout_seconds: int
    ) -> UnidataQueryResultModel:
        """查询执行实现（异常转译由 execute_query_sync 统一包裹）。"""
        started = time.monotonic()
        conn = cls._connect(ds, timeout_seconds=timeout_seconds)
        try:
            # MySQL 系 best-effort 开启会话只读：Doris/OB 可能不支持，失败仅记日志不阻断
            # （必须早于流式游标：流式游标同一时刻只允许一条活动语句）
            if is_mysql_protocol_type(ds.source_type):
                cls._try_set_read_only(conn)
            cursor = cls._query_cursor(conn, ds.source_type)
            try:
                cursor.execute(sql)
                description = cursor.description or []
                columns = [
                    UnidataQueryColumnModel(
                        name=str(item[0] or f"col_{index + 1}"),
                        type=cls._normalize_column_type(ds.source_type, item[1]),
                    )
                    for index, item in enumerate(description)
                ]
                fetched = cursor.fetchmany(max_rows + 1) if description else []
                truncated = len(fetched) > max_rows
                names = [item.name for item in columns]
                rows = [
                    {name: cls._normalize_value(value) for name, value in zip(names, row, strict=False)}
                    for row in fetched[:max_rows]
                ]
            finally:
                cursor.close()
        finally:
            cls._close_quietly(conn)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        result = UnidataQueryResultModel(
            sql_type="SELECT",
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed_ms,
        )
        logger.info(
            f"直连数据源查询执行完成: code={ds.code} type={ds.source_type} "
            f"rowCount={result.row_count} elapsedMs={elapsed_ms} truncated={truncated}"
        )
        return result

    # ---------------------------------------------------------------- 连接与归一（私有）

    @classmethod
    def _connect(cls, ds: UnidataDatasource, timeout_seconds: int):
        """按数据源类型构造 DBAPI 连接（每次短连接，执行完由调用方关闭）。

        :param timeout_seconds: 读超时秒数（业务查询传入请求配置；探活/元数据传固定短超时）
        """
        password = cls._decrypt_password(ds)
        if is_mysql_protocol_type(ds.source_type):
            params = cls._parse_connect_params(ds)
            extra: dict = {}
            charset = str(params.get("charset") or "").strip()
            extra["charset"] = charset or _DEFAULT_CHARSET
            try:
                return pymysql.connect(
                    host=ds.host,
                    port=int(ds.port or 3306),
                    user=ds.username,
                    password=password,
                    database=ds.db_name or None,
                    connect_timeout=_CONNECT_TIMEOUT_SECONDS,
                    read_timeout=max(int(timeout_seconds), 1),
                    write_timeout=_CONNECT_TIMEOUT_SECONDS,
                    **extra,
                )
            except TypeError as exc:
                raise ValueError(f"连接参数不合法: {exc}") from exc
        if ds.source_type == DATASOURCE_TYPE_ORACLE:
            if oracledb is None:
                raise ValueError(
                    "Oracle 直连依赖 python-oracledb 库，请在 server 目录执行 uv sync 安装依赖后重启服务"
                )
            dsn = f"{ds.host}:{int(ds.port or 1521)}/{ds.db_name}"
            conn = oracledb.connect(user=ds.username, password=password, dsn=dsn)
            # call_timeout 覆盖每次数据库往返（毫秒），用于限制失控查询
            conn.call_timeout = max(int(timeout_seconds), 1) * 1000
            return conn
        raise ValueError(f"不支持的数据源类型: {ds.source_type}")

    @staticmethod
    def _decrypt_password(ds: UnidataDatasource) -> str:
        """解密密码密文；密文为空返回空串（匿名/免密场景），解密失败给明确指引。"""
        if not ds.password_cipher:
            return ""
        try:
            return ApiKeyUtil.decrypt_api_key(ds.password_cipher)
        except Exception as exc:
            logger.warning(f"数据源密码解密失败: code={ds.code}，error={type(exc).__name__}")
            raise ValueError("数据源密码密文无法解密，请在数据查询配置中重新保存密码") from exc

    @staticmethod
    def _parse_connect_params(ds: UnidataDatasource) -> dict:
        """解析扩展连接参数 JSON；非法 JSON 返回空 dict 并记告警（不做静默兜底掩盖配置错误）。"""
        try:
            parsed = json.loads(ds.connect_params_json or "{}")
        except (TypeError, ValueError) as exc:
            logger.warning(f"数据源扩展连接参数 JSON 解析失败已忽略: code={ds.code}，error={exc}")
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _query_cursor(conn, source_type: str):
        """构造查询游标。

        MySQL 系必须用流式游标（SSCursor）：pymysql 默认游标会在 execute 时把**整个结果集**
        读入内存，无 LIMIT 的大表查询会直接打爆服务进程内存；流式游标只在 fetchmany 时按需拉取。
        Oracle（oracledb）默认游标本身按月/批预取，无需额外处理。
        """
        if is_mysql_protocol_type(source_type):
            return conn.cursor(pymysql.cursors.SSCursor)
        return conn.cursor()

    @staticmethod
    def _try_set_read_only(conn) -> None:
        """MySQL 系会话级只读 best-effort：失败不影响查询（依赖 SQL 白名单兜底）。"""
        try:
            cursor = conn.cursor()
            try:
                cursor.execute("SET SESSION TRANSACTION READ ONLY = 1")
            finally:
                cursor.close()
        except Exception as exc:
            logger.debug(f"会话只读设置失败（已忽略，仅 SQL 白名单防护）: {type(exc).__name__}: {exc}")

    @staticmethod
    def _close_quietly(conn) -> None:
        """静默关闭连接（关闭失败不影响主流程结果）。"""
        try:
            conn.close()
        except Exception as exc:  # noqa: BLE001 - 关闭异常仅需记录
            logger.debug(f"数据源连接关闭异常（已忽略）: {type(exc).__name__}: {exc}")

    @staticmethod
    def _translate_error(ds: UnidataDatasource, exc: Exception) -> str:
        """把 DBAPI 异常转译为带中文指引的失败原因（保留原始信息便于排查）。

        覆盖四类高频场景：认证失败、网络不可达、对象不存在（表/列/库）、SQL 执行被拒（权限/语法）。
        分类顺序按「越具体越先」排列，避免表不存在被笼统归为连接失败。
        """
        text = " ".join(str(exc).split())
        lowered = text.lower()
        if "access denied" in lowered or "ora-01017" in lowered:
            return f"认证失败（用户名或密码错误）：{text}"
        if "unknown database" in lowered:
            return f"默认库不存在，请检查数据源库名配置：{text}"
        if "ora-12514" in lowered:
            return f"Oracle 服务名不存在或未注册监听，请检查服务名配置：{text}"
        if (
            "can't connect" in lowered
            or "timed out" in lowered
            or "getaddrinfo failed" in lowered
            or "name or service not known" in lowered
            or "connection refused" in lowered
            or "ora-12545" in lowered
            or "ora-12170" in lowered
        ):
            return f"无法连接数据库主机（请检查网络连通性与 host/port）：{text}"
        # 对象不存在：MySQL「doesn't exist」/ Oracle ORA-00942
        if "doesn't exist" in lowered or "does not exist" in lowered or "ora-00942" in lowered:
            return f"表或视图不存在（请检查库名/表名，以及账号是否有该对象的权限）：{text}"
        # 列不存在：MySQL 1054 / Oracle ORA-00904
        if "unknown column" in lowered or "ora-00904" in lowered or "invalid identifier" in lowered:
            return f"字段不存在（请检查列名拼写）：{text}"
        # 权限不足：MySQL「command denied」/ Oracle ORA-01031
        if "command denied" in lowered or "ora-01031" in lowered or "insufficient privileges" in lowered:
            return f"账号权限不足（请为该数据源账号授予只读权限）：{text}"
        # 语法错误：MySQL 1064 / Oracle ORA-00900 系列
        if "you have an error in your sql syntax" in lowered or "ora-00900" in lowered or "ora-00933" in lowered:
            return f"SQL 语法错误（来自数据库）：{text}"
        return f"数据库执行失败：{text}"

    @staticmethod
    def _normalize_column_type(source_type: str, type_code) -> str:
        """把 cursor.description 的类型码归一为可读类型名。"""
        if type_code is None:
            return ""
        if is_mysql_protocol_type(source_type) and isinstance(type_code, int):
            name = _MYSQL_TYPE_NAMES.get(type_code, str(type_code))
            return _MYSQL_TYPE_NAME_OVERRIDES.get(name, name)
        # oracledb 的 type_code 是 DbType 对象，自带可读 name
        return str(getattr(type_code, "name", type_code))

    @staticmethod
    def _normalize_value(value):
        """把 DBAPI 返回值归一为可 JSON 序列化的标量（与网关链路返回保持一致的展示形态）。"""
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, bytes):
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                return f"<binary {len(value)}B>"
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S") if not value.microsecond else value.isoformat(sep=" ")
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, timedelta):
            return str(value)
        if isinstance(value, Decimal):
            return str(value)
        return str(value)
