"""大数据查询 SQL 预校验单元测试：单条语句 + 只读白名单 + 注释/字面量掩码。"""
import pytest

from modules.unidata.util.unidata_sql_guard import ensure_single_readonly_statement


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
