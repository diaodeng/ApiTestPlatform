"""工单 DB 在线查看服务单元测试：文件发现、目录、分页、只读 SQL、导出与路径防护。

运行环境：临时目录 + 真实 SQLite 文件，不依赖外部数据库。
"""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from config.get_db import get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.ticket.controller.ticket_db_controller import ticketDbController
from modules.ticket.entity.vo.ticket_db_vo import (
    TicketDbCellQueryModel,
    TicketDbExportModel,
    TicketDbRowsQueryModel,
    TicketDbSqlQueryModel,
)
from modules.ticket.service.db_browse.ticket_db_catalog_service import TicketDbCatalogService
from modules.ticket.service.db_browse.ticket_db_export_service import TicketDbExportService
from modules.ticket.service.db_browse.ticket_db_file_service import TicketDbFileService
from modules.ticket.service.db_browse.ticket_db_query_service import TicketDbQueryService
from modules.ticket.service.log_pull.ticket_log_service import LogService
from modules.ticket.util.ticket_db_path_util import resolve_db_path


class TicketDbBrowseTests(unittest.TestCase):
    """验证 DB 在线查看核心链路：列表、目录、分页、只读 SQL、导出、路径防护。"""

    def setUp(self):
        """构造临时工单解压目录与样例 SQLite 数据库。"""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.extract_dir = self.base_dir / "ticket_1" / "extract"
        self.extract_dir.mkdir(parents=True)
        self.db_path = self.extract_dir / "sample.db"
        self._build_sample_db()

    def tearDown(self):
        """清理临时目录。"""
        self.temp_dir.cleanup()

    def _build_sample_db(self):
        """写入样例表、视图与数据。"""
        connection = sqlite3.connect(self.db_path)
        try:
            connection.executescript(
                """
                CREATE TABLE pos_order (id INTEGER PRIMARY KEY, name TEXT NOT NULL, amount REAL);
                CREATE TABLE store (id INTEGER PRIMARY KEY, store_name TEXT);
                INSERT INTO pos_order (name, amount) VALUES ('alpha', 1.5), ('beta', 9.25), ('gamma', 3.0);
                INSERT INTO store (store_name) VALUES ('一号店');
                CREATE VIEW v_order AS SELECT id, name FROM pos_order;
                """
            )
            connection.commit()
        finally:
            connection.close()

    def test_list_files_returns_sqlite_file_with_table_count(self):
        """解压目录中的 .db 文件应被识别，并带上表/视图数量。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            files = TicketDbFileService.list_files(None, 1)

        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].file, "sample.db")
        self.assertEqual(files[0].table_count, 3)

    def test_list_files_skips_non_sqlite_suffix(self):
        """非数据库后缀与伪装成 .db 的文本文件不应出现在列表中。"""
        (self.extract_dir / "pos.log").write_text("hello", encoding="utf-8")
        (self.extract_dir / "fake.db").write_text("not sqlite", encoding="utf-8")

        with patch.object(LogService, "BASE_DIR", self.base_dir):
            files = TicketDbFileService.list_files(None, 1)

        self.assertEqual([item.file for item in files], ["sample.db"])

    def test_catalog_returns_columns_and_row_count(self):
        """目录应返回表、视图、字段与行数。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            catalog = TicketDbCatalogService.get_catalog(None, 1, None, "sample.db")

        by_name = {table.name: table for table in catalog.tables}
        self.assertIn("pos_order", by_name)
        self.assertIn("v_order", by_name)
        self.assertEqual(by_name["pos_order"].row_count, 3)
        column_names = [column.name for column in by_name["pos_order"].columns]
        self.assertEqual(column_names, ["id", "name", "amount"])
        self.assertTrue(by_name["pos_order"].columns[0].primary_key)

    def test_fetch_rows_paginates_and_sorts(self):
        """分页读取应按指定字段倒序并返回总行数。"""
        query = TicketDbRowsQueryModel(
            ticket_id=1,
            file="sample.db",
            table="pos_order",
            page=1,
            page_size=2,
            order_by="amount",
            order="desc",
        )
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            page = TicketDbQueryService.fetch_rows(None, query)

        self.assertEqual(page.total, 3)
        self.assertEqual([row["name"] for row in page.rows], ["beta", "gamma"])
        self.assertTrue(page.has_next)

    def test_fetch_rows_rejects_unknown_sort_column(self):
        """排序字段不在表中时应直接报错，避免拼接任意表达式。"""
        query = TicketDbRowsQueryModel(
            ticket_id=1,
            file="sample.db",
            table="pos_order",
            page=1,
            page_size=10,
            order_by="amount; DROP TABLE pos_order",
        )
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            with self.assertRaises(ValueError):
                TicketDbQueryService.fetch_rows(None, query)

    def test_execute_sql_returns_rows(self):
        """只读 SELECT 应正常返回列名与数据。"""
        model = TicketDbSqlQueryModel(
            ticket_id=1,
            file="sample.db",
            sql="SELECT name, amount FROM pos_order ORDER BY id",
            max_rows=10,
        )
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            result = TicketDbQueryService.execute_sql(None, model)

        self.assertEqual(result.columns, ["name", "amount"])
        self.assertEqual(result.row_count, 3)
        self.assertEqual(result.sql_type, "SELECT")
        self.assertFalse(result.truncated)

    def test_execute_sql_blocks_write_statements(self):
        """写语句与伪装成 CTE 的写语句都必须被拒绝。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            for sql in ("DELETE FROM pos_order", "WITH x AS (SELECT 1) DELETE FROM pos_order"):
                with self.assertRaises(ValueError):
                    TicketDbQueryService.execute_sql(
                        None,
                        TicketDbSqlQueryModel(ticket_id=1, file="sample.db", sql=sql),
                    )

    def test_execute_sql_blocks_dangerous_pragma(self):
        """写类 PRAGMA 不应被放行。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            with self.assertRaises(ValueError):
                TicketDbQueryService.execute_sql(
                    None,
                    TicketDbSqlQueryModel(
                        ticket_id=1, file="sample.db", sql="PRAGMA writable_schema = 1"
                    ),
                )

    def test_export_table_to_xlsx_and_csv(self):
        """按表导出应生成 xlsx 与 csv 字节流。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            xlsx, xlsx_name = TicketDbExportService.export(
                None, TicketDbExportModel(ticket_id=1, file="sample.db", table="pos_order")
            )
            csv_content, csv_name = TicketDbExportService.export(
                None,
                TicketDbExportModel(
                    ticket_id=1, file="sample.db", table="pos_order", file_format="csv"
                ),
            )

        self.assertTrue(xlsx.startswith(b"PK"))
        self.assertTrue(xlsx_name.endswith(".xlsx"))
        self.assertTrue(csv_name.endswith(".csv"))
        self.assertIn("beta", csv_content.decode("utf-8"))

    def test_resolve_path_rejects_traversal_and_symlink_suffix(self):
        """路径穿越与非数据库后缀必须被拒绝。"""
        with self.assertRaises(ValueError):
            resolve_db_path(self.extract_dir, "../ticket_2/extract/other.db")
        other = self.extract_dir / "notes.txt"
        other.write_text("hello", encoding="utf-8")
        with self.assertRaises(ValueError):
            resolve_db_path(self.extract_dir, "notes.txt")

    def test_rows_expose_row_id_and_fetch_cell_returns_full_text(self):
        """分页结果应带行标识；按行取单元格时返回未截断的长文本。"""
        long_json = '{"k": "' + ("x" * 5000) + '"}'
        connection = sqlite3.connect(self.db_path)
        try:
            connection.execute("CREATE TABLE payload (id INTEGER PRIMARY KEY, body TEXT)")
            connection.execute("INSERT INTO payload (body) VALUES (?)", (long_json,))
            connection.commit()
        finally:
            connection.close()

        query = TicketDbRowsQueryModel(
            ticket_id=1, file="sample.db", table="payload", page=1, page_size=10
        )
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            page = TicketDbQueryService.fetch_rows(None, query)
            self.assertEqual(page.row_id_key, "__rowid__")
            self.assertIn("已截断", page.rows[0]["body"])
            cell = TicketDbQueryService.fetch_cell(
                None,
                TicketDbCellQueryModel(
                    ticket_id=1,
                    file="sample.db",
                    table="payload",
                    column="body",
                    row_id=page.rows[0]["__rowid__"],
                ),
            )

        self.assertEqual(cell.length, len(long_json))
        self.assertFalse(cell.truncated)
        self.assertEqual(cell.value, long_json)

    def test_view_has_no_row_id(self):
        """视图没有 rowid：分页不下发行标识，取单元格完整内容应报错提示。"""
        query = TicketDbRowsQueryModel(
            ticket_id=1, file="sample.db", table="v_order", page=1, page_size=5
        )
        with patch.object(LogService, "BASE_DIR", self.base_dir):
            page = TicketDbQueryService.fetch_rows(None, query)
            self.assertEqual(page.row_id_key, "")
            with self.assertRaises(ValueError):
                TicketDbQueryService.fetch_cell(
                    None,
                    TicketDbCellQueryModel(
                        ticket_id=1, file="sample.db", table="v_order", column="name", row_id=1
                    ),
                )

    def test_record_ownership_is_validated(self):
        """拉取记录属于其他工单时，应拒绝读取该记录目录。"""
        with patch.object(LogService, "BASE_DIR", self.base_dir), patch(
            "modules.ticket.service.db_browse.ticket_db_file_service.TicketLogPullDao.get_record_meta_by_id",
            return_value=SimpleNamespace(ticket_id=2),
        ):
            with self.assertRaises(ValueError):
                TicketDbFileService.list_files(None, 1, record_id=9)


class TicketDbApiContractTests(unittest.TestCase):
    """验证 HTTP 契约：camelCase 查询参数、统一响应体、导出文件流与写操作拒绝。"""

    def setUp(self):
        """构造临时解压目录、样例数据库与覆盖了登录/权限/数据库依赖的测试客户端。"""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.extract_dir = self.base_dir / "ticket_1" / "extract"
        self.extract_dir.mkdir(parents=True)
        connection = sqlite3.connect(self.extract_dir / "sample.db")
        try:
            connection.executescript(
                """
                CREATE TABLE pos_order (id INTEGER PRIMARY KEY, name TEXT, amount REAL);
                INSERT INTO pos_order (name, amount) VALUES ('alpha', 1.5), ('beta', 9.25);
                """
            )
            connection.commit()
        finally:
            connection.close()

        app = FastAPI()
        app.include_router(ticketDbController)
        # 登录/权限/数据库会话全部用测试替身，避免依赖真实 token、权限表与 MySQL
        app.dependency_overrides[get_db] = lambda: None
        # fastapi>=0.137 起 include_router 不再把子路由拍平进 app.routes（改为 _IncludedRouter 包装），
        # 依赖仍在控制器路由的 APIRoute 上，因此遍历 ticketDbController.routes 注册替身
        for route in ticketDbController.routes:
            for dependency in getattr(route, "dependencies", []) or []:
                target = dependency.dependency
                if isinstance(target, CheckUserInterfaceAuth):
                    app.dependency_overrides[target] = lambda: True
                elif getattr(target, "__self__", None) is LoginService:
                    app.dependency_overrides[target] = lambda: None
        self.client = TestClient(app)
        self.base_patch = patch.object(LogService, "BASE_DIR", self.base_dir)
        self.base_patch.start()

    def tearDown(self):
        """恢复补丁并清理临时目录。"""
        self.base_patch.stop()
        self.temp_dir.cleanup()

    def test_files_catalog_rows_query_and_export_over_http(self):
        """完整 HTTP 链路：文件列表 -> 目录 -> 分页 -> 只读 SQL -> CSV 导出。"""
        files = self.client.get("/ticket/db/files", params={"ticketId": 1}).json()
        self.assertEqual(files["code"], 200)
        self.assertEqual(files["data"][0]["file"], "sample.db")

        catalog = self.client.get(
            "/ticket/db/catalog", params={"ticketId": 1, "file": "sample.db"}
        ).json()
        self.assertEqual(catalog["code"], 200)
        self.assertEqual(catalog["data"]["tables"][0]["rowCount"], 2)

        rows = self.client.get(
            "/ticket/db/rows",
            params={
                "ticketId": 1,
                "file": "sample.db",
                "table": "pos_order",
                "page": 1,
                "pageSize": 1,
                "orderBy": "amount",
                "order": "desc",
            },
        ).json()
        self.assertEqual(rows["code"], 200)
        self.assertEqual(rows["data"]["total"], 2)
        self.assertEqual(rows["data"]["rows"][0]["name"], "beta")
        self.assertTrue(rows["data"]["hasNext"])

        row_id = rows["data"]["rows"][0]["__rowid__"]
        cell = self.client.post(
            "/ticket/db/cell",
            json={
                "ticketId": 1,
                "file": "sample.db",
                "table": "pos_order",
                "column": "name",
                "rowId": row_id,
            },
        ).json()
        self.assertEqual(cell["code"], 200)
        self.assertEqual(cell["data"]["value"], "beta")

        query = self.client.post(
            "/ticket/db/query",
            json={
                "ticketId": 1,
                "file": "sample.db",
                "sql": "SELECT count(*) AS total FROM pos_order",
                "maxRows": 10,
            },
        ).json()
        self.assertEqual(query["code"], 200)
        self.assertEqual(query["data"]["rows"][0]["total"], 2)
        self.assertEqual(query["data"]["sqlType"], "SELECT")

        export = self.client.post(
            "/ticket/db/export",
            json={"ticketId": 1, "file": "sample.db", "table": "pos_order", "fileFormat": "csv"},
        )
        self.assertEqual(export.status_code, 200)
        self.assertIn("text/csv", export.headers["content-type"])
        self.assertIn("beta", export.content.decode("utf-8"))

    def test_write_sql_returns_business_failure(self):
        """写语句必须返回业务失败（code 601），且不影响原有数据。"""
        response = self.client.post(
            "/ticket/db/query",
            json={"ticketId": 1, "file": "sample.db", "sql": "DELETE FROM pos_order"},
        ).json()
        self.assertEqual(response["code"], 601)
        self.assertIn("只读", response["msg"])

    def test_path_traversal_is_rejected_over_http(self):
        """越权路径通过 HTTP 访问时必须返回业务失败。"""
        response = self.client.get(
            "/ticket/db/catalog",
            params={"ticketId": 1, "file": "../../etc/passwd.db"},
        ).json()
        self.assertEqual(response["code"], 601)


if __name__ == "__main__":
    unittest.main()