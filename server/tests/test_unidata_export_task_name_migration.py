"""批量导出任务自定义名称字段的存量数据库迁移测试。"""
import importlib

from sqlalchemy import create_engine, inspect, text

get_db_module = importlib.import_module("config.get_db")


def test_sqlite_migration_adds_task_name_column_idempotently(monkeypatch):
    """SQLite 存量任务表应自动增加 task_name，已有任务默认名称为空串。"""
    migration_engine = create_engine("sqlite://")
    try:
        with migration_engine.begin() as connection:
            connection.execute(text("CREATE TABLE unidata_export_task (task_id INTEGER PRIMARY KEY)"))
            connection.execute(text("INSERT INTO unidata_export_task (task_id) VALUES (1)"))

        monkeypatch.setattr(get_db_module, "DATABASE_BACKEND", "sqlite")
        monkeypatch.setattr(get_db_module, "engine", migration_engine)
        get_db_module._ensure_unidata_export_task_name_column()
        # 再执行一次，确认已存在列时迁移保持幂等。
        get_db_module._ensure_unidata_export_task_name_column()

        columns = {column["name"] for column in inspect(migration_engine).get_columns("unidata_export_task")}
        assert "task_name" in columns
        with migration_engine.connect() as connection:
            task_name = connection.execute(
                text("SELECT task_name FROM unidata_export_task WHERE task_id = 1")
            ).scalar_one()
        assert task_name == ""
    finally:
        migration_engine.dispose()
