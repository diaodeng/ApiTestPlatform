"""
异步链路 defer 地雷回归防线。

背景（批9 结论 + 2026-09-30 prod 第四次复现）：
异步 DAO 查询若对大 TEXT 列做 defer()，而下游用 CamelCaseUtil.transform_result
遍历 ORM 全部列（包括 AsyncPageUtil.paginate 在会话内做的全列转换），
getattr 触碰被 defer 的列会发起同步懒加载，在 AsyncSession/aiomysql 上下文
抛 MissingGreenlet。

规则：async 方法体内禁止出现 defer(...) 调用。确实需要轻量列的异步查询，
要么不带 defer（与同步版语义一致），要么下游显式逐字段取值——这两种情况
都不需要 defer 出现在异步方法里；需要 defer 的查询请留在同步域。
"""
import ast
import os

SERVER_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_SKIP_DIRS = {".venv", "__pycache__", "tests", "scripts", ".git"}


def _find_defer_in_async_methods():
    """AST 扫描全仓 async 方法体内的 defer(...) 调用，返回违规位置列表。"""
    violations = []
    for root, dirs, files in os.walk(SERVER_ROOT):
        dirs[:] = [d for d in dirs if d not in SCAN_SKIP_DIRS]
        for filename in files:
            if not filename.endswith(".py"):
                continue
            path = os.path.join(root, filename)
            try:
                with open(path, encoding="utf-8") as fp:
                    tree = ast.parse(fp.read())
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.AsyncFunctionDef):
                    continue
                seen = set()
                for inner in ast.walk(node):
                    if (
                        isinstance(inner, ast.Call)
                        and isinstance(inner.func, ast.Name)
                        and inner.func.id == "defer"
                    ):
                        key = inner.lineno
                        if key not in seen:
                            seen.add(key)
                            violations.append((path, node.lineno, node.name))
    return violations


def test_no_defer_inside_async_methods():
    """异步方法体内禁止 defer：防 MissingGreenlet 回归（批9 结论，prod 四次复现）。"""
    violations = _find_defer_in_async_methods()
    # 三个白名单方法：defer 是有意保留的，且下游序列化均显式逐字段取值、
    # 从不触碰被延迟的大列（list_latest_* 由 _serialize/_to_record_summary
    # 显式取轻量字段；get_record_meta_by_id_async 的 retry/stop 链路只读元数据）。
    # 若未来这些对象的下游改用全列遍历序列化，必须先移除对应 defer。
    whitelist = {
        "list_latest_tasks_by_ticket_ids",
        "list_latest_records_by_ticket_ids",
        "get_record_meta_by_id_async",
    }
    violations = [(p, ln, name) for p, ln, name in violations if name not in whitelist]
    assert not violations, (
        "async 方法体内发现 defer() 调用，会在序列化触碰延迟列时抛 MissingGreenlet：\n"
        + "\n".join(f"  {path}:{lineno}  {name}" for path, lineno, name in violations)
        + "\n异步查询请去掉 defer（与同步版语义一致），或把查询留在同步域、下游显式逐字段取值。"
    )
