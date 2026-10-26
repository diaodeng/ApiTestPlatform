"""数据查询 DB 直连适配器单元测试：mock DBAPI 连接，覆盖连接参数、元数据 SQL、结果归一与错误转译。"""
from types import SimpleNamespace

import pytest

from modules.unidata.entity.do.unidata_do import UnidataDatasource
from modules.unidata.service import unidata_db_adapter
from modules.unidata.service.unidata_db_adapter import UnidataDbAdapter
from utils.api_key_util import ApiKeyUtil


class _FakeCursor:
    """pymysql cursor 最小桩：按 SQL 前缀路由预置结果，记录执行历史。"""

    def __init__(self, scripted: dict):
        self.scripted = scripted
        self.executed: list[tuple] = []

    @property
    def description(self):
        return self.scripted.get("description") or []

    def execute(self, sql, args=None):
        self.executed.append((sql, args))
        for prefix, rows in self.scripted.get("results", {}).items():
            if sql.startswith(prefix):
                self._rows = rows
                return
        self._rows = []

    def fetchmany(self, size):
        return (getattr(self, "_rows", []) or [])[:size]

    def fetchone(self):
        rows = getattr(self, "_rows", []) or []
        return rows[0] if rows else None

    def fetchall(self):
        return getattr(self, "_rows", []) or []

    def close(self):
        return None


class _FakeConnection:
    """pymysql connection 最小桩：游标工厂 + 关闭标记。"""

    def __init__(self, scripted: dict):
        self.scripted = scripted
        self.cursor_obj = _FakeCursor(scripted)
        self.closed = False
        # 记录 cursor() 收到的参数，用于断言查询使用流式游标
        self.cursor_args: list[tuple] = []

    def cursor(self, *args):
        self.cursor_args.append(args)
        return self.cursor_obj

    def close(self):
        self.closed = True


def _mysql_source(**overrides) -> UnidataDatasource:
    """构造 MySQL 协议类型数据源实体（密码密文可解密为 secret123）。"""
    defaults = {
        "code": "local_mysql",
        "name": "本地 MySQL",
        "source_type": "mysql",
        "host": "127.0.0.1",
        "port": 3306,
        "db_name": "dmall_order",
        "username": "root",
        "password_cipher": ApiKeyUtil.encrypt_api_key("secret123") if overrides.get("with_password", True) else "",
    }
    defaults.update({k: v for k, v in overrides.items() if k != "with_password"})
    return UnidataDatasource(**defaults)


def test_execute_query_sync_normalizes_rows_and_marks_truncated(monkeypatch):
    """查询执行：列类型按 pymysql 类型码归一；bytes/datetime/Decimal 归一为字符串；超行数标记截断。"""
    import datetime as dt
    from decimal import Decimal

    scripted = {
        "description": [("id", 3), ("pin", 253), ("payload", 254)],
        "results": {
            "SELECT": [
                (1, b"abc", dt.datetime(2026, 1, 2, 3, 4, 5)),
                (2, "中文", Decimal("1.5")),
                (3, None, None),
            ]
        },
    }
    conn = _FakeConnection(scripted)
    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", lambda **kwargs: conn)
    ds = _mysql_source()
    result = UnidataDbAdapter.execute_query_sync(ds, "SELECT 1", max_rows=2, timeout_seconds=30)
    assert [column.name for column in result.columns] == ["id", "pin", "payload"]
    assert result.columns[1].type == "VARCHAR"  # VAR_STRING(253) 展示为 VARCHAR
    assert result.truncated is True and result.row_count == 2
    assert result.rows[0] == {"id": 1, "pin": "abc", "payload": "2026-01-02 03:04:05"}
    assert result.rows[1] == {"id": 2, "pin": "中文", "payload": "1.5"}
    # 会话只读 best-effort 已尝试执行
    assert any(sql.startswith("SET SESSION TRANSACTION READ ONLY") for sql, _ in conn.cursor_obj.executed)
    # 查询必须走流式游标（SSCursor），避免大结果集整体读入内存
    assert (unidata_db_adapter.pymysql.cursors.SSCursor,) in conn.cursor_args


def test_execute_query_sync_survives_read_only_failure(monkeypatch):
    """会话只读设置失败（如 Doris 不支持）不应影响查询结果。"""
    scripted = {
        "description": [("id", 3)],
        "results": {"SELECT": [(1,)]},
    }

    class _ReadOnlyFailCursor(_FakeCursor):
        def execute(self, sql, args=None):
            if sql.startswith("SET SESSION"):
                raise RuntimeError("not supported")
            return super().execute(sql, args)

    conn = _FakeConnection(scripted)
    conn.cursor_obj = _ReadOnlyFailCursor(scripted)
    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", lambda **kwargs: conn)
    result = UnidataDbAdapter.execute_query_sync(_mysql_source(), "SELECT 1", max_rows=10, timeout_seconds=30)
    assert result.row_count == 1 and result.truncated is False


def test_list_databases_sync_filters_system_databases(monkeypatch):
    """默认过滤 MySQL 系系统库；showSystemDatabases=true 时返回全量。"""
    scripted = {
        "description": [("schema_name", 253)],
        "results": {
            "SELECT schema_name": [("information_schema",), ("mysql",), ("performance_schema",), ("dmall_order",)]
        },
    }
    conn = _FakeConnection(scripted)
    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", lambda **kwargs: conn)
    result = UnidataDbAdapter.list_databases_sync(_mysql_source())
    assert [item.name for item in result] == ["dmall_order"]
    ds_show_system = _mysql_source()
    ds_show_system.connect_params_json = '{"showSystemDatabases": true}'
    result_all = UnidataDbAdapter.list_databases_sync(ds_show_system)
    assert len(result_all) == 4


def test_list_tables_sync_paginates_with_keyword(monkeypatch):
    """表清单走 COUNT + LIKE + LIMIT/OFFSET，表全名携带库名前缀。"""
    scripted = {
        "description": [("cnt", 3)],
        "results": {
            "SELECT COUNT": [(2,)],
            "SELECT table_name": [("wm_order", "订单表"), ("wm_order_ware", "")],
        },
    }
    conn = _FakeConnection(scripted)
    captured = {}

    def fake_connect(**kwargs):
        captured["database"] = kwargs.get("database")
        return conn

    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", fake_connect)
    result = UnidataDbAdapter.list_tables_sync(_mysql_source(), "dmall_order", "order", 1, 20)
    assert result["total"] == 2
    assert result["rows"][0].name == "dmall_order.wm_order"
    assert result["rows"][0].comment == "订单表"
    # 未传库名时回退数据源默认库
    UnidataDbAdapter.list_tables_sync(_mysql_source(), "", "", 1, 20)
    assert captured["database"] == "dmall_order"


def test_translate_error_messages():
    """常见 DBAPI 错误转译为带中文指引的失败原因。"""
    ds = _mysql_source(with_password=False)
    assert "认证失败" in UnidataDbAdapter._translate_error(ds, RuntimeError("Access denied for user 'root'"))
    assert "无法连接" in UnidataDbAdapter._translate_error(ds, RuntimeError("Can't connect to MySQL server"))
    assert "无法连接" in UnidataDbAdapter._translate_error(ds, RuntimeError("ORA-12170: TNS:connect timed out"))
    assert "服务名" in UnidataDbAdapter._translate_error(
        ds, RuntimeError("ORA-12514: TNS:listener does not currently know")
    )
    assert "数据库执行失败" in UnidataDbAdapter._translate_error(ds, RuntimeError("some other failure"))


def test_runtime_errors_are_classified():
    """运行期错误要分类（表不存在/权限不足/语法错误），不能一律报「连接失败」。"""
    ds = _mysql_source(with_password=False)
    assert "表或视图不存在" in UnidataDbAdapter._translate_error(
        ds, RuntimeError("(1146, \"Table 'dmall_order.no_such' doesn't exist\")")
    )
    assert "表或视图不存在" in UnidataDbAdapter._translate_error(
        ds, RuntimeError("ORA-00942: table or view does not exist")
    )
    assert "字段不存在" in UnidataDbAdapter._translate_error(ds, RuntimeError("(1054, \"Unknown column 'x'\")"))
    assert "权限不足" in UnidataDbAdapter._translate_error(
        ds, RuntimeError("(1142, \"SELECT command denied to user 'ro'@'10.0.0.1'\")")
    )
    assert "SQL 语法错误" in UnidataDbAdapter._translate_error(
        ds, RuntimeError("(1064, \"You have an error in your SQL syntax; check the manual\")")
    )


def test_query_runtime_error_raises_value_error(monkeypatch):
    """查询期 DBAPI 异常必须转成 ValueError，否则控制器只捕获 ValueError，接口会返回 500。"""
    class _FailCursor(_FakeCursor):
        def execute(self, sql, args=None):
            raise RuntimeError("(1146, \"Table 'dmall_order.no_such' doesn't exist\")")

    conn = _FakeConnection({})
    conn.cursor_obj = _FailCursor({})
    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", lambda **kwargs: conn)
    with pytest.raises(ValueError, match="表或视图不存在"):
        UnidataDbAdapter.execute_query_sync(_mysql_source(), "SELECT 1", 10, 30)


def test_metadata_error_raises_value_error(monkeypatch):
    """元数据库清单失败同样要转成 ValueError（库表树加载失败给中文提示而非 500）。"""
    class _FailCursor(_FakeCursor):
        def execute(self, sql, args=None):
            raise RuntimeError("Access denied for user 'root'@'10.0.0.1'")

    conn = _FakeConnection({})
    conn.cursor_obj = _FailCursor({})
    monkeypatch.setattr(unidata_db_adapter.pymysql, "connect", lambda **kwargs: conn)
    with pytest.raises(ValueError, match="认证失败"):
        UnidataDbAdapter.list_databases_sync(_mysql_source())


def test_oracle_connect_requires_oracledb_dependency(monkeypatch):
    """oracledb 未安装时 Oracle 直连给明确的依赖安装指引。"""
    monkeypatch.setattr(unidata_db_adapter, "oracledb", None)
    ds = _mysql_source()
    ds.source_type = "oracle"
    ds.host, ds.port, ds.db_name, ds.username = "127.0.0.1", 1521, "orcl", "scott"
    ok, message = UnidataDbAdapter.test_connection_sync(ds, timeout_seconds=5)
    assert ok is False
    assert "python-oracledb" in message


def test_oracle_metadata_and_query(monkeypatch):
    """Oracle 直连走 ALL_* 系统视图与 :bind 参数，查询结果归一保持一致。"""
    calls = []
    ds_cursor_holder = {"executed": []}

    class _OracleCursor:
        def __init__(self):
            self.executed = []
            ds_cursor_holder["cursor"] = self

        @property
        def description(self):
            return [("OWNER", SimpleNamespace(name="VARCHAR2"))]

        def execute(self, sql, args=None):
            self.executed.append((sql, args))
            ds_cursor_holder["executed"].append((sql, args))

        def fetchmany(self, size):
            return [(1,)]

        def fetchall(self):
            return [("SCOTT",)]

        def close(self):
            return None

    class _OracleConnection:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            self.call_timeout = 0
            self.cursor_obj = _OracleCursor()

        def cursor(self):
            return self.cursor_obj

        def close(self):
            return None

    fake_oracledb = SimpleNamespace(connect=lambda **kwargs: _OracleConnection(**kwargs))
    monkeypatch.setattr(unidata_db_adapter, "oracledb", fake_oracledb)
    ds = _mysql_source(with_password=True)
    ds.source_type = "oracle"
    ds.host, ds.port, ds.db_name, ds.username = "127.0.0.1", 1521, "orcl", "scott"
    databases = UnidataDbAdapter.list_databases_sync(ds)
    assert [item.name for item in databases] == ["SCOTT"]
    # 库清单 SQL 必须来自 all_tables（按权限过滤 schema），参数用 Oracle 绑定风格
    executed_sql = " | ".join(sql for sql, _ in ds_cursor_holder["executed"])
    assert "all_tables" in executed_sql
    result = UnidataDbAdapter.execute_query_sync(ds, "SELECT 1 FROM DUAL", max_rows=5, timeout_seconds=30)
    assert result.row_count == 1
