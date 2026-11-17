"""工单 AI 诊断数据库查询服务（MCP query_datastore 服务端编排）。

背景（2026-11-17，阶段四数据库查询）：
- AI 诊断 Worker 经 MCP 工具 query_datastore 对业务数据库执行只读查询，
  服务端仲裁（授权+SQL 护栏+留痕），真实执行位置沿用数据源既有链路
  （执行节点代理 use_agent_proxy / 服务端网关 / DBAPI 直连），AI 不接触
  任何连接信息与凭证。
- 授权模型：诊断配置 database 资源的 dbKey = 数据源编码（source_code），
  且数据源显式开启 ai_query_enabled（独立于页面查询的授权开关）；
  双重校验防止 AI 越权查未授权库。

行为口径：
- 只读单语句（复用 unidata_sql_guard：单条 SELECT/WITH/EXPLAIN/SHOW CREATE
  TABLE 白名单 + sqlglot 方言解析），写操作在护栏层直接拒绝；
- 行数上限与超时上限独立收紧（AI 场景默认 100 行/120s，防止大结果集挤爆
  上下文）；结果截断时显式标记，AI 可加 WHERE 收窄重查；
- 每次查询落 UnidataGridJob 审计（job_kind=ai_query，requester=ai-mcp），
  与页面查询审计同表可区分。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.dao.unidata_datasource_dao import UnidataDatasourceDao
from modules.unidata.entity.vo.unidata_vo import UnidataQueryRequestModel, UnidataQueryResultModel
from modules.unidata.service.unidata_query_service import UnidataQueryService
from utils.log_util import logger

# AI 自助查询默认行数上限（收窄于页面查询默认 200，防大结果集挤爆 AI 上下文）
AI_QUERY_MAX_ROWS = 100
# AI 自助查询默认超时（秒）：执行节点代理链路下 Agent 等待网关返回，超时不宜过长
AI_QUERY_TIMEOUT_SECONDS = 120


class TicketAiDatastoreQueryService:
    """AI 诊断数据库查询仲裁与执行（MCP query_datastore 服务端侧）。"""

    @classmethod
    async def list_queryable_sources(cls, db: AsyncSession, allowed_db_keys: list[str]) -> list[dict[str, Any]]:
        """列出授权范围内可用于 AI 查询的数据源（按 db_key 白名单 ∩ ai_query_enabled 双过滤）。

        :param db: 异步数据库会话
        :param allowed_db_keys: 诊断配置授权的 db_key 集合（database 资源 content.dbKey）
        :return: 数据源描述列表（code/name/type/engine，不含任何连接信息）
        """
        rows = await UnidataDatasourceDao.list_enabled(db)
        allowed = {k.strip() for k in allowed_db_keys if str(k).strip()}
        sources: list[dict[str, Any]] = []
        for row in rows:
            if str(getattr(row, "ai_query_enabled", "0") or "0") != "1":
                continue
            if row.code not in allowed:
                continue
            sources.append(
                {
                    "dbKey": row.code,
                    "name": row.name,
                    "sourceType": row.source_type,
                    "defaultEngine": row.default_engine or "",
                }
            )
        return sources

    @classmethod
    async def execute_ai_query(
        cls,
        db: AsyncSession,
        db_key: str,
        sql: str,
        max_rows: int = AI_QUERY_MAX_ROWS,
        timeout_seconds: int = AI_QUERY_TIMEOUT_SECONDS,
        engine: str | None = None,
    ) -> UnidataQueryResultModel:
        """执行一次 AI 自助只读查询（授权+护栏+复用既有执行链路）。

        实现过程：
        1. 加载数据源：仅 enabled 且 ai_query_enabled=1 的数据源可查（页面查询
           不要求该开关，AI 查询必须显式授权）；
        2. 复用 UnidataQueryService.execute_query：内部完成只读护栏校验
           （单语句白名单+方言解析）与执行位置分流（执行节点代理/服务端网关/
           DBAPI 直连），凭证全程服务端解密组装不下发；
        3. 行数/超时按 AI 场景上限收紧（请求值超出时收敛到上限）。

        :param db: 异步数据库会话
        :param db_key: 数据库标识（=数据源编码 source_code）
        :param sql: 只读 SQL（单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE）
        :param max_rows: 最大返回行数（AI 场景上限 AI_QUERY_MAX_ROWS）
        :param timeout_seconds: 查询超时秒数（AI 场景上限 AI_QUERY_TIMEOUT_SECONDS）
        :param engine: 查询引擎（仅 unidata 类型可选，缺省用数据源默认引擎）
        :return: 归一化查询结果
        :raises ValueError: 数据源不存在/未启用/未授权 AI 查询/SQL 不合法
        """
        code = str(db_key or "").strip()
        if not code:
            raise ValueError("dbKey 不能为空")
        ds = await UnidataDatasourceDao.get_by_code(db, code)
        if ds is None or ds.del_flag != "0" or ds.enabled != "1":
            raise ValueError(f"数据源不存在或未启用: {code}")
        if str(getattr(ds, "ai_query_enabled", "0") or "0") != "1":
            raise ValueError(f"数据源未开放AI分析查询（需在数据源配置开启）: {code}")
        effective_rows = max(1, min(int(max_rows or AI_QUERY_MAX_ROWS), AI_QUERY_MAX_ROWS))
        effective_timeout = max(1, min(int(timeout_seconds or AI_QUERY_TIMEOUT_SECONDS), AI_QUERY_TIMEOUT_SECONDS))
        model = UnidataQueryRequestModel(
            sql=str(sql or "").strip(),
            max_rows=effective_rows,
            timeout_seconds=effective_timeout,
            engine=engine or None,
        )
        logger.info(
            f"AI自助数据库查询受理 | dbKey={code}, type={ds.source_type}, "
            f"maxRows={effective_rows}, timeout={effective_timeout}s, sqlLen={len(model.sql)}"
        )
        # requester=ai-mcp 与页面查询审计可区分（UnidataGridJob.requester）
        result = await UnidataQueryService.execute_query(db, code, model, requester="ai-mcp")
        logger.info(
            f"AI自助数据库查询完成 | dbKey={code}, rowCount={result.row_count}, "
            f"truncated={result.truncated}, elapsedMs={result.elapsed_ms}, executor={result.executor_agent or '-'}"
        )
        return result
