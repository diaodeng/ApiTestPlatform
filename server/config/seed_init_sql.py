"""初始化 SQL 种子数据导入（正式模块，2026-12-01 由临时目录 scripts/seed_init_sql.py 迁入 config 包）。

来源与定位：
- 2026-11-28 由 seed_sqlite_from_init_sql.py 改造成通用版（sqlite/mysql 统一管线，cf91c8b8）；
- 该文件是 AUTO_SEED 自动种子导入的正式实现（服务启动链路 config/get_db.py 依赖），
  并非临时脚本；11-30 临时脚本目录治理（2e96e8fc）曾把 server/scripts/ 整目录退出
  git 跟踪时将其连带删除，导致按仓库代码构建的容器启动即 ModuleNotFoundError，
  因此迁入正式包 config 并随 git 跟踪。

能力说明：
- 从 MySQL 风格的初始化 SQL（sql/apitest.sql）中只解析出 INSERT 语句，表结构交给启动时的
  Base.metadata.create_all 负责，绝不执行脚本里的 drop table / create table，避免清库事故；
- 同时支持 sqlite 与 mysql：统一走 SQLAlchemy 引擎执行（之前 sqlite 用裸 sqlite3、mysql 无法导入）；
- 幂等保护：目标表（默认 sys_ 前缀）中只要有一张已有数据，就整批跳过导入，保证重复启动安全。

入口有两个：
1. 服务启动自动导入：config/get_db.py 的 init_create_table() 末尾调用 auto_seed_if_needed()；
2. 命令行手动导入：python -m config.seed_init_sql [--create-schema] [--clear-existing]
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import re
import sys
from collections import OrderedDict
from pathlib import Path

from sqlalchemy.engine import Engine

# 项目根目录（config/ 的上一级），供 SQL 文件相对路径解析与模型模块扫描使用
BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


CREATE_TABLE_RE = re.compile(r"^\s*create\s+table\s+`?([A-Za-z0-9_]+)`?\s*(\()?\s*$", re.IGNORECASE)
INSERT_RE = re.compile(
    r"^\s*insert\s+into\s+`?([A-Za-z0-9_]+)`?\s+values\s*(\(.*\))\s*;\s*$",
    re.IGNORECASE,
)
FUNCTION_REPLACEMENTS = (
    (re.compile(r"\bsysdate\s*\(\s*\)", re.IGNORECASE), "CURRENT_TIMESTAMP"),
    (re.compile(r"`"), ""),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="将初始化 SQL 中的种子数据导入当前配置的数据库（sqlite/mysql 均可）。")
    parser.add_argument(
        "--env",
        default=os.environ.get("APP_ENV", "dev") or "dev",
        help="读取项目配置时使用的环境名，对应 .env.<env>。",
    )
    parser.add_argument(
        "--sql-file",
        default="sql/apitest.sql",
        help="初始化 SQL 文件路径，默认 server/sql/apitest.sql。",
    )
    parser.add_argument(
        "--create-schema",
        action="store_true",
        help="导入前先按当前项目 ORM 创建表结构（等价于启动时的 init_create_table）。",
    )
    parser.add_argument(
        "--clear-existing",
        action="store_true",
        help="导入前先清空 SQL 文件中涉及到的目标表数据（危险操作，谨慎使用）。",
    )
    parser.add_argument(
        "--table-prefix",
        default="",
        help="仅导入指定前缀的表数据，默认读取项目配置（sys_）。",
    )
    return parser.parse_args()


def prepare_project_env(env_name: str) -> None:
    """命令行入口用：把环境名写回 APP_ENV 并裁剪 sys.argv，保证后续加载 .env.<env> 配置正确。"""
    os.environ["APP_ENV"] = env_name
    sys.argv = [sys.argv[0], "--env", env_name]


def normalize_sql_fragment(fragment: str) -> str:
    """sqlite 方言归一化：sysdate() 换成 CURRENT_TIMESTAMP、去掉 MySQL 反引号。

    mysql 执行原始语句（sysdate()/反引号原生支持），不做替换。
    """
    result = fragment
    for pattern, replacement in FUNCTION_REPLACEMENTS:
        result = pattern.sub(replacement, result)
    return result


def resolve_sql_file_path(raw_path: str) -> Path:
    """解析初始化 SQL 路径：相对路径按项目根目录（server/）锚定。"""
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


def parse_table_columns(sql_text: str) -> dict[str, list[str]]:
    """从初始化 SQL 中解析各表的列名顺序（按 create table 定义），用于给 INSERT 补全列清单。"""
    table_columns: dict[str, list[str]] = {}
    current_table: str | None = None
    current_columns: list[str] = []
    pending_table: str | None = None

    for raw_line in sql_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("--"):
            continue

        if current_table is None:
            if pending_table is not None and line == "(":
                current_table = pending_table
                pending_table = None
                current_columns = []
                continue
            match = CREATE_TABLE_RE.match(line)
            if match:
                if match.group(2):
                    # 行内直接带左括号的写法：create table xxx (
                    current_table = match.group(1)
                    current_columns = []
                else:
                    pending_table = match.group(1)
            continue

        if line.startswith(")"):
            table_columns[current_table] = current_columns[:]
            current_table = None
            current_columns = []
            continue

        lowered = line.lower()
        if lowered.startswith(("primary key", "unique key", "unique ", "key ", "constraint ", "index ")):
            continue

        column_name = line.split(None, 1)[0].rstrip(",").strip("`")
        if column_name:
            current_columns.append(column_name)

    return table_columns


def build_insert_statements(
    sql_text: str, table_columns: dict[str, list[str]], table_prefix: str, backend: str
) -> list[tuple[str, str]]:
    """提取目标前缀表的所有单行 INSERT 语句并补全列清单。

    backend=sqlite 时做方言归一化（去反引号、sysdate() 替换），mysql 保持原始语句。
    返回 [(表名, 可执行 SQL), ...]，保持文件中的书写顺序。
    """
    statements: list[tuple[str, str]] = []
    for raw_line in sql_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        match = INSERT_RE.match(line)
        if not match:
            continue

        table_name = match.group(1)
        if table_prefix and not table_name.startswith(table_prefix):
            continue

        columns = table_columns.get(table_name)
        if not columns:
            raise ValueError(f"在初始化 SQL 中找不到表 {table_name} 的列定义，无法安全重写 INSERT。")

        values_clause = match.group(2)
        if backend == "sqlite":
            values_clause = normalize_sql_fragment(values_clause)
        column_clause = ", ".join(columns)
        statement = f"INSERT INTO {table_name} ({column_clause}) VALUES {values_clause};"
        statements.append((table_name, statement))

    return statements


def load_model_modules() -> None:
    """按目录扫描导入全部 ORM 实体模块，保证 Base.metadata 汇总完整（建表依赖）。"""
    model_packages = {
        "module_admin.entity.do": BASE_DIR / "module_admin" / "entity" / "do",
        "module_hrm.entity.do": BASE_DIR / "module_hrm" / "entity" / "do",
        "modules.configuration_task.entity.do": BASE_DIR / "modules" / "configuration_task" / "entity" / "do",
    }
    for package_name, package_dir in model_packages.items():
        for file_path in sorted(package_dir.glob("*_do.py")):
            if file_path.name == "__init__.py":
                continue
            importlib.import_module(f"{package_name}.{file_path.stem}")


def create_schema_if_needed() -> None:
    """命令行 --create-schema 用：先加载全部 ORM 模型再走启动同款建表流程。"""
    load_model_modules()
    from config.get_db import init_create_table

    asyncio.run(init_create_table())


def get_engine() -> Engine:
    """取当前配置（.env.<APP_ENV>）下的全局 SQLAlchemy 引擎。"""
    from config.database import engine

    return engine


def get_missing_tables(engine: Engine, table_names: list[str]) -> list[str]:
    """检查目标表是否都已存在（create_all 之后理论上不会缺，防御性校验）。"""
    from sqlalchemy import inspect

    existing_tables = set(inspect(engine).get_table_names())
    return [table for table in table_names if table not in existing_tables]


def get_non_empty_tables(engine: Engine, table_names: list[str]) -> list[str]:
    """返回已有数据的目标表列表：任一非空即整批跳过导入（幂等保护）。"""
    engine_obj = engine
    missing_tables = get_missing_tables(engine_obj, table_names)
    if missing_tables:
        missing_display = ", ".join(missing_tables)
        raise RuntimeError(
            f"数据库中缺少目标表：{missing_display}。请先执行建表（启动 init_create_table），再导入初始化数据。"
        )

    non_empty_tables = []
    with engine_obj.connect() as connection:
        for table_name in table_names:
            row = connection.exec_driver_sql(f"SELECT 1 FROM {table_name} LIMIT 1").first()
            if row is not None:
                non_empty_tables.append(table_name)
    return non_empty_tables


def import_seed_data(
    engine: Engine, statements: list[tuple[str, str]], clear_existing: bool
) -> tuple[int, int]:
    """按文件书写顺序执行种子 INSERT，整个导入放在一个事务中，任一语句失败即整体回滚。"""
    tables_in_order = list(OrderedDict.fromkeys(table for table, _ in statements))

    with engine.begin() as connection:
        if clear_existing:
            for table_name in reversed(tables_in_order):
                connection.exec_driver_sql(f"DELETE FROM {table_name}")

        success_count = 0
        for table_name, statement in statements:
            try:
                # exec_driver_sql 走驱动原生执行，不做绑定参数解析：
                # 种子数据里的 JSON 字符串含 ":useHash"/":true" 形态，text() 会误判为 bind 参数报错
                connection.exec_driver_sql(statement)
                success_count += 1
            except Exception as exc:
                raise RuntimeError(
                    f"导入 {table_name} 失败（通常是重复主键或唯一键冲突）：{exc}\nSQL: {statement}"
                ) from exc

    return len(tables_in_order), success_count


def auto_seed_if_needed() -> tuple[int, int] | None:
    """服务启动时的自动初始化数据入口（config/get_db.py 的 init_create_table 末尾调用）。

    条件全部满足才导入：开关开启 + sqlite 非 :memory: + SQL 文件存在 + 目标表全部为空。
    """
    from config.database import DATABASE_BACKEND, SQLALCHEMY_DATABASE_URL
    from config.env import DataBaseConfig
    from utils.log_util import logger

    if DATABASE_BACKEND not in {"sqlite", "mysql"}:
        return None
    if not DataBaseConfig.auto_seed:
        return None
    if DATABASE_BACKEND == "sqlite" and SQLALCHEMY_DATABASE_URL.endswith(":memory:"):
        logger.info("当前 SQLite 为 :memory:，跳过自动导入初始化数据")
        return None

    sql_file = resolve_sql_file_path(DataBaseConfig.seed_sql_file)
    if not sql_file.exists():
        logger.warning(f"自动导入已开启，但初始化 SQL 不存在：{sql_file}")
        return None

    sql_text = sql_file.read_text(encoding="utf-8")
    table_columns = parse_table_columns(sql_text)
    statements = build_insert_statements(
        sql_text, table_columns, DataBaseConfig.seed_table_prefix, DATABASE_BACKEND
    )
    if not statements:
        logger.info("自动导入未发现可导入的初始化数据，已跳过")
        return None

    engine = get_engine()
    table_names = list(OrderedDict.fromkeys(table_name for table_name, _ in statements))
    non_empty_tables = get_non_empty_tables(engine, table_names)
    if non_empty_tables:
        preview = ", ".join(non_empty_tables[:3])
        suffix = "..." if len(non_empty_tables) > 3 else ""
        logger.info(f"初始化数据已存在，跳过自动导入：{preview}{suffix}")
        return None

    table_count, statement_count = import_seed_data(engine, statements, clear_existing=False)
    logger.info(f"初始化数据导入完成：backend={DATABASE_BACKEND}, tables={table_count}, statements={statement_count}")
    return table_count, statement_count


def main() -> None:
    """命令行手动导入入口：python -m config.seed_init_sql [--create-schema] [--clear-existing]。"""
    args = parse_args()
    prepare_project_env(args.env)
    from config.database import DATABASE_BACKEND
    from config.env import DataBaseConfig

    sql_file = resolve_sql_file_path(args.sql_file)
    if not sql_file.exists():
        raise SystemExit(f"初始化 SQL 文件不存在：{sql_file}")

    if args.create_schema:
        create_schema_if_needed()

    sql_text = sql_file.read_text(encoding="utf-8")
    table_columns = parse_table_columns(sql_text)
    statements = build_insert_statements(
        sql_text, table_columns, args.table_prefix or DataBaseConfig.seed_table_prefix, DATABASE_BACKEND
    )

    if not statements:
        raise SystemExit("没有找到可导入的 INSERT 语句。")

    engine = get_engine()
    table_names = list(OrderedDict.fromkeys(table for table, _ in statements))
    if not args.clear_existing:
        # 与启动自动导入同口径的幂等守卫：目标表已有数据时不重复导入
        #（--create-schema 会先走 init_create_table，其内部已做过一次自动 seed，避免二次导入撞主键）
        non_empty_tables = get_non_empty_tables(engine, table_names)
        if non_empty_tables:
            preview = ", ".join(non_empty_tables[:3])
            suffix = "..." if len(non_empty_tables) > 3 else ""
            print(f"seed_skip 目标表已有数据，未导入：{preview}{suffix}")
            return

    table_count, statement_count = import_seed_data(engine, statements, args.clear_existing)
    print(f"seed_ok backend={DATABASE_BACKEND}")
    print(f"tables={table_count} statements={statement_count}")


if __name__ == "__main__":
    main()
