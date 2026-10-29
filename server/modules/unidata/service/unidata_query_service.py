"""大数据查询业务编排服务：数据源解析 -> 按类型分流（Unidata 网关 / 执行节点 / DBAPI 直连）-> 结果归一。

unidata 类型沿用 Unidata OpenAPI 网关链路（服务端直连，引擎 kyuubi/starrocks）；
unidata_grid 类型走执行节点池（网关请求经在线 client_new 在用户电脑代执行，
请求契约与响应映射与网关链路完全一致，仅 HTTP 发起方不同）；
mysql / doris / oceanbase / oracle 类型走 DBAPI 直连适配器。
元数据与结果统一归一为既有 VO 模型，前端查询页/导出/常用 SQL 能力对各类数据源保持一致。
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
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.util.unidata_dialect_util import (
    allow_show_create_of,
    is_gateway_request_type,
    sqlglot_dialect_of,
    uses_agent_proxy,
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
    async def list_databases(
        cls, db: AsyncSession, source_code: str, requester: str = "", agent_code: str = ""
    ) -> list[UnidataDatabaseModel]:
        """库清单：网关/执行节点走权限驱动库清单；直连类型枚举 information_schema / all_tables。"""
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if not is_gateway_request_type(ds.source_type):
            # 直连类型：DBAPI 同步枚举放工作线程，避免阻塞事件循环
            databases = await run_in_threadpool(UnidataDbAdapter.list_databases_sync, ds)
            logger.info(f"已获取直连数据源库清单: source={source_code} databases={len(databases)}")
            return databases
        permission_rows = await cls._fetch_permission_rows(db, ds, requester, agent_code)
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
        cls,
        db: AsyncSession,
        source_code: str,
        db_name: str,
        keyword: str,
        page_no: int,
        page_size: int,
        requester: str = "",
        agent_code: str = "",
    ):
        """枚举指定库下的表：网关/执行节点为内存过滤分页；直连类型为 SQL 端 LIKE 过滤 + LIMIT 分页。"""
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if not is_gateway_request_type(ds.source_type):
            result = await run_in_threadpool(
                UnidataDbAdapter.list_tables_sync, ds, db_name, keyword, page_no, page_size
            )
            return {"total": result["total"], "rows": result["rows"]}
        normalized_db_name = strip_highlight(db_name)
        if not normalized_db_name:
            raise ValueError("库名不能为空")
        raw_rows = await cls._fetch_table_rows(db, ds, requester, normalized_db_name, agent_code)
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
    async def list_columns(
        cls, db: AsyncSession, source_code: str, table_full_name: str, requester: str = "", agent_code: str = ""
    ) -> list[UnidataColumnModel]:
        """表字段清单：网关/执行节点走表详情；直连类型走 information_schema / all_tab_columns。"""
        # 表全名格式校验对两类数据源统一（直连分支 adapter 内另有缺库兜底）
        normalized_table = strip_highlight(table_full_name)
        if "." not in normalized_table:
            raise ValueError(f"表全名格式错误：'{normalized_table}'，应为 db.table 格式")
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        if not is_gateway_request_type(ds.source_type):
            columns = await run_in_threadpool(UnidataDbAdapter.list_columns_sync, ds, normalized_table)
            logger.info(f"已获取直连数据源表字段: source={source_code} table={table_full_name} columns={len(columns)}")
            return columns
        detail = await cls._fetch_table_detail(db, ds, requester, normalized_table, agent_code)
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
        cls,
        db: AsyncSession,
        source_code: str,
        model: UnidataQueryRequestModel,
        requester: str = "",
        agent_code: str = "",
    ) -> UnidataQueryResultModel:
        """执行只读 SQL 并归一结果：按数据源类型分流到网关 / 执行节点 / DBAPI 直连。

        网关与执行节点两类先做本地预校验（单条只读白名单 + Spark 方言语法解析），
        不合法直接报错，不发起上游请求；直连类型按各自方言语法解析后进工作线程执行。
        """
        ds = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        started_at = time.monotonic()
        if is_gateway_request_type(ds.source_type):
            ensure_single_readonly_statement(model.sql)
            ensure_parseable_sql(model.sql)
            if uses_agent_proxy(ds):
                # 走执行节点代理：网关请求经在线 client_new 代执行（服务端不直连该网关）
                data, dispatch_meta = await UnidataGridAgentService.execute_query(
                    db,
                    ds,
                    requester,
                    model.sql,
                    model.max_rows,
                    model.timeout_seconds,
                    model.engine or None,
                    # 手动选择的执行节点优先于请求体里的 agentCode（控制层用查询参数统一传递）
                    agent_code or model.agent_code or "",
                )
                executor_agent = UnidataGridAgentService.describe_executor(dispatch_meta.get("agent_code") or "")
            else:
                client, source = await UnidataGatewayService.build_client_for_source(db, ds)
                try:
                    data = await UnidataGatewayService.execute_query(
                        client,
                        source.workbench_code,
                        model.sql,
                        model.max_rows,
                        model.timeout_seconds,
                        model.engine or source.default_engine or None,
                    )
                finally:
                    await client.aclose()
                executor_agent = ""
            result = cls._build_query_result(data, started_at, executor_agent)
            logger.info(
                f"大数据查询执行完成: source={source_code} type={ds.source_type} engine={model.engine or ''} "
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

    # ------------------------------------------------- 网关类数据源取数（unidata 直连 / unidata_grid 代执行）

    @classmethod
    async def _fetch_permission_rows(cls, db: AsyncSession, ds, requester: str, agent_code: str = "") -> list[dict]:
        """权限清单原始行：不开代理走服务端网关客户端，开代理经执行节点代执行。"""
        if uses_agent_proxy(ds):
            return await UnidataGridAgentService.list_database_permissions(db, ds, requester, agent_code)
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            return await UnidataGatewayService.list_database_permissions(client, source.workbench_code)
        finally:
            await client.aclose()

    @classmethod
    async def _fetch_table_rows(
        cls, db: AsyncSession, ds, requester: str, db_name: str, agent_code: str = ""
    ) -> list[dict]:
        """库下表原始行（网关链路含剥高亮精确过滤语义）。"""
        if uses_agent_proxy(ds):
            return await UnidataGridAgentService.list_tables_by_database(
                db, ds, requester, db_name, prefer_agent=agent_code
            )
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            return await UnidataGatewayService.list_tables_by_database(client, source.workbench_code, db_name)
        finally:
            await client.aclose()

    @classmethod
    async def _fetch_table_detail(
        cls, db: AsyncSession, ds, requester: str, table_full_name: str, agent_code: str = ""
    ) -> dict:
        """表详情（含字段清单）。"""
        if uses_agent_proxy(ds):
            return await UnidataGridAgentService.get_table_detail(
                db, ds, requester, table_full_name, prefer_agent=agent_code
            )
        client, source = await UnidataGatewayService.build_client_for_source(db, ds)
        try:
            return await UnidataGatewayService.get_table_detail(client, source.workbench_code, table_full_name)
        finally:
            await client.aclose()

    @classmethod
    def _build_query_result(cls, data: dict, started_at: float, executor_agent: str = "") -> UnidataQueryResultModel:
        """网关 data 结构 -> 查询结果 VO（网关/执行节点两分支共用；executor_agent 仅执行节点链路有值）。"""
        columns = [
            UnidataQueryColumnModel(name=str(item.get("name") or ""), type=str(item.get("type") or ""))
            for item in (data.get("columns") or [])
            if isinstance(item, dict) and item.get("name")
        ]
        rows = [row for row in (data.get("rows") or []) if isinstance(row, dict)]
        return UnidataQueryResultModel(
            sql_type=str(data.get("sqlType") or ""),
            columns=columns,
            rows=rows,
            row_count=int(data.get("rowCount") or len(rows)),
            truncated=bool(data.get("truncated")),
            elapsed_ms=int(data.get("elapsedMs") or (time.monotonic() - started_at) * 1000),
            executor_agent=executor_agent,
        )
