"""大数据查询业务编排服务：数据源解析 -> 按类型分流（Unidata 网关 / DBAPI 直连）-> 结果归一。

unidata 类型沿用 Unidata OpenAPI 网关链路（引擎 kyuubi/starrocks）；
mysql / doris / oceanbase / oracle 类型走 DBAPI 直连适配器，元数据与结果统一归一为
既有 VO 模型，前端查询页/导出/常用 SQL 能力对两类数据源保持一致。
"""
import time

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.vo.unidata_vo import (
    UnidataColumnModel,
    UnidataDatabaseModel,
    UnidataQueryColumnModel,
    UnidataQueryRequestModel,
    UnidataQueryResultModel,
    UnidataTableModel,
)
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_db_adapter import UnidataDbAdapter
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.util.unidata_dialect_util import (
    DATASOURCE_TYPE_UNIDATA,
    allow_show_create_of,
    sqlglot_dialect_of,
)
from modules.unidata.util.unidata_format_util import resolve_db_layer, strip_highlight
from modules.unidata.util.unidata_sql_guard import ensure_parseable_sql, ensure_single_readonly_statement
from utils.log_util import logger


class UnidataQueryService:
    """大数据查询页面的后端编排入口（按数据源类型分流）。"""

    @classmethod
    async def list_source_options(cls, db: AsyncSession) -> list[dict]:
        """数据源下拉选项（仅启用，含 sourceType 供前端收敛 Unidata 专属 UI）。"""
        return [item.model_dump(by_alias=True) for item in await UnidataDatasourceService.list_enabled_options(db)]

    @classmethod
    async def list_databases(cls, db: AsyncSession, source_code: str) -> list[UnidataDatabaseModel]:
        """库清单：unidata 走权限驱动库清单；直连类型枚举 information_schema / all_tables。"""
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if ds.source_type != DATASOURCE_TYPE_UNIDATA:
            # 直连类型：DBAPI 同步枚举放工作线程，避免阻塞事件循环
            databases = await run_in_threadpool(UnidataDbAdapter.list_databases_sync, ds)
            logger.info(f"已获取直连数据源库清单: source={source_code} databases={len(databases)}")
            return databases
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            permission_rows = await UnidataGatewayService.list_database_permissions(client, source.workbench_code)
        finally:
            await client.aclose()
        databases: dict[str, UnidataDatabaseModel] = {}
        for row in permission_rows:
            name = strip_highlight(row.get("dbName") or row.get("databaseName"))
            if not name:
                continue
            auth_type = str(row.get("authType") or "").strip()
            wildcard = str(row.get("tableName") or "") == "*"
            model = databases.get(name)
            if model is None:
                model = UnidataDatabaseModel(name=name, layer=resolve_db_layer(name), auth_types=[], wildcard=False)
                databases[name] = model
            if auth_type and auth_type not in model.auth_types:
                model.auth_types.append(auth_type)
            model.wildcard = model.wildcard or wildcard
        result = sorted(databases.values(), key=lambda item: (item.layer != "stable", item.name))
        logger.info(f"已获取大数据查询权限库清单: source={source_code} databases={len(result)}")
        return result

    @classmethod
    async def list_tables(
        cls, db: AsyncSession, source_code: str, db_name: str, keyword: str, page_no: int, page_size: int
    ):
        """枚举指定库下的表：unidata 为网关内存过滤分页；直连类型为 SQL 端 LIKE 过滤 + LIMIT 分页。"""
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if ds.source_type != DATASOURCE_TYPE_UNIDATA:
            result = await run_in_threadpool(
                UnidataDbAdapter.list_tables_sync, ds, db_name, keyword, page_no, page_size
            )
            return {"total": result["total"], "rows": result["rows"]}
        normalized_db_name = strip_highlight(db_name)
        if not normalized_db_name:
            raise ValueError("库名不能为空")
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            raw_rows = await UnidataGatewayService.list_tables_by_database(
                client, source.workbench_code, normalized_db_name
            )
        finally:
            await client.aclose()
        filtered_keyword = strip_highlight(keyword).lower()
        tables: list[UnidataTableModel] = []
        for row in raw_rows:
            table_name = strip_highlight(row.get("tableName") or "")
            full_name = strip_highlight(row.get("fullName") or f"{normalized_db_name}.{table_name}")
            chinese_name = strip_highlight(row.get("chineseName") or "")
            comment = strip_highlight(row.get("comment") or "")
            keyword_hit = filtered_keyword in table_name.lower() or filtered_keyword in chinese_name.lower()
            if filtered_keyword and not keyword_hit:
                continue
            tables.append(
                UnidataTableModel(
                    name=full_name,
                    table_name=table_name,
                    chinese_name=chinese_name,
                    comment=comment,
                    owner=strip_highlight(row.get("owner") or ""),
                )
            )
        total = len(tables)
        start = (page_no - 1) * page_size
        page_rows = tables[start:start + page_size]
        logger.info(f"已获取大数据查询库下表清单: source={source_code} db={normalized_db_name} total={total}")
        return {"total": total, "rows": page_rows}

    @classmethod
    async def list_columns(cls, db: AsyncSession, source_code: str, table_full_name: str) -> list[UnidataColumnModel]:
        """表字段清单：unidata 走网关表详情；直连类型走 information_schema / all_tab_columns。"""
        # 表全名格式校验对两类数据源统一（直连分支 adapter 内另有缺库兜底）
        normalized_table = strip_highlight(table_full_name)
        if "." not in normalized_table:
            raise ValueError(f"表全名格式错误：'{normalized_table}'，应为 db.table 格式")
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if ds.source_type != DATASOURCE_TYPE_UNIDATA:
            columns = await run_in_threadpool(UnidataDbAdapter.list_columns_sync, ds, normalized_table)
            logger.info(f"已获取直连数据源表字段: source={source_code} table={table_full_name} columns={len(columns)}")
            return columns
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            detail = await UnidataGatewayService.get_table_detail(client, source.workbench_code, normalized_table)
        finally:
            await client.aclose()
        fields = detail.get("fields") if isinstance(detail, dict) else None
        columns = [
            UnidataColumnModel(
                name=strip_highlight(field.get("name") or ""),
                type=strip_highlight(field.get("type") or ""),
                comment=strip_highlight(field.get("comment") or ""),
            )
            for field in (fields or [])
            if isinstance(field, dict) and field.get("name")
        ]
        logger.info(f"已获取大数据查询表字段: source={source_code} table={normalized_table} columns={len(columns)}")
        return columns

    @classmethod
    async def execute_query(
        cls, db: AsyncSession, source_code: str, model: UnidataQueryRequestModel
    ) -> UnidataQueryResultModel:
        """执行只读 SQL 并归一结果：按数据源类型分流到网关或 DBAPI 直连。

        两侧都先做本地预校验（单条只读白名单 + 对应方言语法解析），不合法直接报错，
        不发起上游请求、不建立数据库连接。
        """
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        started_at = time.monotonic()
        if ds.source_type == DATASOURCE_TYPE_UNIDATA:
            ensure_single_readonly_statement(model.sql)
            ensure_parseable_sql(model.sql)
            client, source = await UnidataGatewayService.build_client_for_source(db, ds)
            engine = model.engine or source.default_engine or None
            try:
                data = await UnidataGatewayService.execute_query(
                    client,
                    source.workbench_code,
                    model.sql,
                    model.max_rows,
                    model.timeout_seconds,
                    engine,
                )
            finally:
                await client.aclose()
            columns = [
                UnidataQueryColumnModel(name=str(item.get("name") or ""), type=str(item.get("type") or ""))
                for item in (data.get("columns") or [])
                if isinstance(item, dict) and item.get("name")
            ]
            rows = [row for row in (data.get("rows") or []) if isinstance(row, dict)]
            result = UnidataQueryResultModel(
                sql_type=str(data.get("sqlType") or ""),
                columns=columns,
                rows=rows,
                row_count=int(data.get("rowCount") or len(rows)),
                truncated=bool(data.get("truncated")),
                elapsed_ms=int(data.get("elapsedMs") or (time.monotonic() - started_at) * 1000),
            )
            logger.info(
                f"大数据查询执行完成: source={source_code} engine={engine} "
                f"rowCount={result.row_count} elapsedMs={result.elapsed_ms} truncated={result.truncated}"
            )
            return result
        # 直连类型：方言画像校验（Oracle 无 SHOW 语句）后进工作线程执行
        ensure_single_readonly_statement(model.sql, allow_show_create=allow_show_create_of(ds.source_type))
        ensure_parseable_sql(model.sql, sqlglot_dialect_of(ds.source_type))
        # 查询请求未指定引擎（前端对直连类型不展示引擎选择），忽略 model.engine
        result = await run_in_threadpool(
            UnidataDbAdapter.execute_query_sync, ds, model.sql, model.max_rows, model.timeout_seconds
        )
        logger.info(
            f"直连数据源查询执行完成: source={source_code} type={ds.source_type} "
            f"rowCount={result.row_count} elapsedMs={result.elapsed_ms} truncated={result.truncated}"
        )
        return result
