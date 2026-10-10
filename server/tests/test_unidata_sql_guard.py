"""大数据查询 SQL 预校验单元测试：单条语句 + 只读白名单 + 注释/字面量掩码 + Spark 方言语法解析。"""
import pytest

from modules.unidata.util.unidata_sql_guard import ensure_parseable_sql, ensure_single_readonly_statement


def test_allows_supported_statements():
    """白名单语句与常见写法（大小写/注释前缀/收尾分号/多行）应全部通过。"""
    cases = [
        "SELECT 1",
        "  select order_id from dwd.order_detail where dt = '2026-09-30'  ",
        "WITH t AS (SELECT 1 AS id) SELECT * FROM t",
        "EXPLAIN SELECT 1",
        "SHOW CREATE TABLE dmall_order.wm_order",
        "SELECT 1;",
        "SELECT 1 ;",
        "-- 查昨日订单\nSELECT * FROM dwd.order_detail",
        "/* 说明 */ SELECT /*+ BROADCAST(t) */ * FROM t",
        "SELECT\n  id,\n  amount\nFROM dwd.order_detail",
        "SELECT 'a;b--c' AS mixed",
        "SELECT 'it''s; ok' AS escaped",
        "SELECT `weird;name` FROM t",
    ]
    for sql in cases:
        ensure_single_readonly_statement(sql)  # 不抛异常即通过


def test_rejects_empty_and_comment_only():
    with pytest.raises(ValueError) as blank:
        ensure_single_readonly_statement("   ")
    assert "SQL 不能为空" in str(blank.value)
    with pytest.raises(ValueError) as comment:
        ensure_single_readonly_statement("-- 只有注释\n/* 占位 */")
    assert "只有注释" in str(comment.value)


def test_rejects_multiple_statements():
    with pytest.raises(ValueError) as exc:
        ensure_single_readonly_statement("SELECT 1; DROP TABLE x")
    assert "单条" in str(exc.value)
    with pytest.raises(ValueError):
        ensure_single_readonly_statement("SELECT 1;;")


def test_rejects_non_readonly_leading_keyword():
    for sql in (
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET id = 1",
        "DELETE FROM t",
        "drop table t",
        "TRUNCATE TABLE t",
        "SET key = value",
        "USE dmall_order",
        "CREATE TABLE t (id int)",
        "GRANT SELECT ON t TO u",
    ):
        with pytest.raises(ValueError) as exc:
            ensure_single_readonly_statement(sql)
        assert "只读查询" in str(exc.value)


def test_rejects_show_without_create():
    with pytest.raises(ValueError) as exc:
        ensure_single_readonly_statement("SHOW TABLES")
    assert "SHOW 仅支持 SHOW CREATE TABLE" in str(exc.value)


def test_masked_string_semicolon_not_treated_as_multiple():
    """字符串里的分号/注释符不应触发多语句或截断误报（合法查询必须放行）。"""
    ensure_single_readonly_statement("SELECT split(name, ';') FROM t -- 说明; 带分号注释")
    ensure_single_readonly_statement("SELECT 'http://x?a=1--b' AS url")


def test_parse_allows_valid_spark_sql():
    """合法 Spark SQL（CTE/hint/窗口函数/CAST/JOIN/分号收尾）应全部通过语法解析。"""
    cases = [
        "SELECT 1",
        "WITH t AS (SELECT 1 AS id) SELECT * FROM t",
        "EXPLAIN SELECT order_id FROM dwd.order_detail WHERE dt = '2026-09-30'",
        "SHOW CREATE TABLE dmall_order.wm_order",
        "SELECT /*+ BROADCAST(t) */ * FROM t",
        "SELECT split(name, ';') FROM t",
        "SELECT ROW_NUMBER() OVER (PARTITION BY id ORDER BY dt) rn FROM t",
        "SELECT CAST(amount AS DECIMAL(18,2)) FROM t",
        "SELECT * FROM a JOIN b ON a.id = b.id WHERE a.dt > '2026-01-01' GROUP BY a.id HAVING COUNT(*) > 1",
        "SELECT 1;",
    ]
    for sql in cases:
        ensure_parseable_sql(sql)


def test_parse_rejects_syntax_errors_with_position():
    """语法错误（拼写/不完整/括号不配对/悬空子句）应报「SQL 语法错误」并带行号位置。"""
    for sql in (
        "SELECT * FORM t",  # FROM 拼错
        "SELECT * FROM",  # 不完整
        "SELECT (1",  # 括号不配对
        "SELECT * FROM t WHERE",  # 悬空 WHERE
        "WITH t AS SELECT 1) SELECT * FROM t",  # 缺左括号
    ):
        with pytest.raises(ValueError) as exc:
            ensure_parseable_sql(sql)
        message = str(exc.value)
        assert "SQL 语法错误" in message
        assert "Line" in message  # sqlglot 报错自带位置
        assert "\x1b" not in message  # ANSI 转义已剥离


def test_parse_lenient_cases_do_not_block():
    """sqlglot 对个别宽松写法（列名后跟别名形态）不拦截，交由上游执行时判定。"""
    ensure_parseable_sql("SELECT FROM t")
    ensure_parseable_sql("SELECT id name FROM t")
