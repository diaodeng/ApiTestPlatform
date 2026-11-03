"""生产查询执行节点池服务（unidata_grid 数据源）。

背景（见 wiki/features/unidata-grid-worker.md）：测试服务器到生产网关被网络政策禁止，
但 client_new 所在的用户电脑可达生产网关（与用户直接访问大数据平台页面同一网络区）。
本服务把网关 HTTP 请求封装为 Agent 命令（requestType=UNIDATA_GRID_REQUEST_TYPE，由
module_qtr 的 Agent WebSocket 通道承载），随机派发给在线 client_new 执行并等待结果。

分层：本服务只负责「选节点 + 派发 + 响应校验 + 审计」；网关请求的组装与结果映射仍由
unidata_query_service / unidata_engine_service 编排（与 unidata 网关分支共享映射代码）。
失败语义与 UnidataGatewayService._request_json 对齐，保证上层分支无需区分两类数据源。
"""
import json
import random
import time
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from module_qtr.service.agent_service import (
    UNIDATA_GRID_REQUEST_TYPE,
    AgentResponseEnum,
    AgentResponseWebUI,
    agents,
    grid_capable_agents,
    register_grid_capability,
    send_message,
)
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.unidata.dao.unidata_grid_dao import UnidataGridJobDao
from modules.unidata.util.unidata_format_util import extract_payload_rows, strip_highlight
from utils.log_util import logger

# 审计记录保留时长（DONE/FAILED 行，惰性清理）
JOB_RETENTION_HOURS = 24
# 派单等待结果的额外缓冲（秒）：查询超时上限 600 + 传输/建连余量
DISPATCH_BUFFER_SECONDS = 60.0
# 引擎探测用最小查询的超时（与网关链路 _PROBE_TIMEOUT_SECONDS 对齐）
PROBE_TIMEOUT_SECONDS = 30
# 单次请求分页上限与翻页保护（与网关链路常量对齐）
_PAGE_SIZE_LIMIT = 100
_MAX_PAGES = 20
# 能力探测超时：只发一条最轻量的 ping，正常 1 秒内回；留 3 秒容忍弱网
CAPABILITY_PROBE_TIMEOUT_SECONDS = 3.0
# 探测结果缓存（秒）：避免每次查询都对同一条不支持的连接重复探测
_CAPABILITY_CACHE_SECONDS = 300
# 客户端不支持该命令时返回的固定前缀（agent_server 的 requestType 兜底分支）
_UNSUPPORTED_REQUEST_TYPE_PREFIX = "请求类型错误"
# 无可派发节点时的明确指引（覆盖两类情况：无在线客户端 / 在线均为不支持执行节点的旧版本）
NO_WORKER_MESSAGE = (
    "当前没有支持生产查询的在线执行节点：请确认 client_new 已启动，并升级到支持执行节点的版本（连接后自动注册）"
)


class UnidataGridAgentService:
    """执行节点池编排：可派发节点选择、网关请求代执行、结果校验与审计落表。"""

    # 能力探测缓存：agent_code -> (过期时间单调值, 是否支持执行节点)
    _capability_cache: dict[str, tuple[float, bool]] = {}

    # ---------------------------------------------------------------- 在线节点

    @classmethod
    def list_online_agent_codes(cls) -> list[str]:
        """当前可派发的执行节点编码（在线 Agent ∩ 已具备执行节点能力的客户端）。"""
        return [code for code in agents.keys() if code and code in grid_capable_agents]

    @classmethod
    async def sync_capabilities(cls) -> int:
        """探测「在线但未登记能力」的客户端，支持则自动登记，返回本次新增登记数。

        为什么需要探测：客户端能力登记依赖客户端主动上报 `grid_register`，但**支持代执行的
        客户端从第一版就有 `requestType=10` 分支**，只是某些构建没带主动上报。这里用一条
        最轻量的 ping 命令主动确认，避免「机器已升级、功能却用不了」。
        探测是惰性的（只在存在未登记节点时发生），失败结果缓存 5 分钟。
        """
        pending = [code for code in agents.keys() if code and code not in grid_capable_agents]
        if not pending:
            return 0
        now = time.monotonic()
        registered = 0
        for code in pending:
            cached = cls._capability_cache.get(code)
            if cached and cached[0] > now:
                supported = cached[1]
            else:
                supported = await cls._probe_capability(code)
                cls._capability_cache[code] = (now + _CAPABILITY_CACHE_SECONDS, supported)
                logger.info(f"执行节点能力探测完成: agent={code} supported={supported}")
            if supported:
                register_grid_capability(code, grid_capable_agents.get(code) or "")
                registered += 1
        return registered

    @classmethod
    async def _probe_capability(cls, agent_code: str) -> bool:
        """用最轻量 ping 判断客户端是否支持执行节点命令（requestType=10）。

        判定口径（兼容三代客户端）：
        - 新版：实现了 ping，返回 success=True → 支持；
        - 中间版本（有 requestType=10 但没有 ping 分支）：返回 success=False + "未知 action" → 支持；
        - 老版本（无 requestType=10 分支）：返回 message 以「请求类型错误」开头 → 不支持。
        """
        try:
            result = await send_message(
                agent_code,
                {"requestType": UNIDATA_GRID_REQUEST_TYPE, "action": "ping"},
                timeout_seconds=CAPABILITY_PROBE_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning(f"执行节点能力探测异常: agent={agent_code} error={exc}")
            return False
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            # 连接不可用/超时：不下结论（不写缓存由调用方控制），本轮视为不支持
            logger.info(f"执行节点能力探测未得到响应: agent={agent_code} message={result.message}")
            return False
        response = result.response if isinstance(result.response, AgentResponseWebUI) else None
        if response is None:
            return False
        message = str(response.message or "")
        if message.startswith(_UNSUPPORTED_REQUEST_TYPE_PREFIX):
            return False
        return True

    @classmethod
    def list_online_nodes(cls) -> dict:
        """执行节点清单与诊断信息，供查询页「执行节点」下拉与无节点提示使用。

        :return: {"nodes": [{agentCode, hostname, label}], "onlineCount": 在线客户端总数,
                  "registeredCount": 其中已具备执行节点能力的数量, "unregisteredCount": 未支持数量}
                onlineCount > registeredCount 说明有客户端在线但版本不支持执行节点（需升级）。
        """
        registered_codes = cls.list_online_agent_codes()
        nodes = [
            {
                "agentCode": code,
                "hostname": str(grid_capable_agents.get(code) or ""),
                "label": cls.describe_executor(code),
            }
            for code in registered_codes
        ]
        online_codes = [code for code in agents.keys() if code]
        return {
            "nodes": nodes,
            "onlineCount": len(online_codes),
            "registeredCount": len(registered_codes),
            "unregisteredCount": max(len(online_codes) - len(registered_codes), 0),
        }

    @classmethod
    def _resolve_agent(cls, excluded: set[str], prefer_agent: str = "") -> str:
        """确定本次承接任务的节点：指定节点优先（必须在线且已注册），否则从可派发节点随机挑。"""
        candidates = cls.list_online_agent_codes()
        if prefer_agent:
            if prefer_agent in candidates and prefer_agent not in excluded:
                return prefer_agent
            # 指定节点不可用（已离线/未注册能力）时明确报错，而不是静默改派到其他电脑
            raise ValueError(
                f"所选执行节点「{cls.describe_executor(prefer_agent)}」当前离线或不可用，请重新选择（可切换为「自动选择」）"
            )
        return cls._pick_agent(excluded)

    @classmethod
    def _pick_agent(cls, exclude: set[str]) -> str:
        """从可派发节点里随机挑一台（排除已尝试失败的编码）；无可选节点抛中文错误。"""
        candidates = [code for code in cls.list_online_agent_codes() if code not in exclude]
        if not candidates:
            # 排障辅助：区分「完全没有在线客户端」与「在线了但都是不支持执行节点的旧版本」
            online_all = [code for code in agents.keys() if code]
            if online_all:
                logger.warning(f"在线客户端均未注册执行节点能力（需升级 client_new）: {online_all}")
            raise ValueError(NO_WORKER_MESSAGE)
        return random.choice(candidates)

    # ---------------------------------------------------------------- 底层派发

    @classmethod
    async def request_gateway(
        cls,
        db: AsyncSession,
        source,
        requester: str,
        *,
        job_kind: str,
        method: str,
        path: str,
        params: dict | None = None,
        json_body: dict | None = None,
        read_timeout_seconds: float = 600.0,
        sql_text: str = "",
        prefer_agent: str = "",
    ) -> tuple[dict, dict]:
        """把一次网关请求派发给执行节点执行，返回网关 JSON 载荷与派发元信息。

        :param db: 数据库会话（凭证投影解析 + 审计落表）
        :param source: 走执行节点代理的数据源 ORM 实体
        :param requester: 发起查询的登录账号（审计）
        :param job_kind: 审计类别（databases/tables/columns/query/batch_export/engine_probe）
        :param read_timeout_seconds: 网关读超时（执行节点侧与派单等待共用）
        :param prefer_agent: 用户在查询页手动指定的执行节点编码；为空表示自动随机选择
        :return: (网关统一响应 dict, 派发元信息 {agent_code, attempts})
        :raises ValueError: 无可用节点、指定节点不可用、派发失败、HTTP 非 200 或网关业务失败
        """
        if not source.credential_binding_id:
            raise ValueError(
                f"数据查询数据源 '{source.code}' 未绑定统一凭证，请在「大数据 → 数据查询配置」中维护凭证绑定"
            )
        # 先对「在线但未登记能力」的客户端做一次惰性探测，兼容未主动上报的客户端构建
        await cls.sync_capabilities()
        # 凭证投影：由统一凭证绑定解析鉴权头（如 Authorization: Bearer <API Key>），仅经 TLS 下发到节点内存
        auth_headers = await CredentialResolveService.resolve_http_headers(
            db, source.credential_binding_id, source.base_url
        )
        started_at = time.monotonic()
        job_row = await UnidataGridJobDao.add_job(
            db,
            {
                "request_user": requester or "",
                "source_code": source.code,
                "job_kind": job_kind,
                "sql_text": sql_text or "",
                "status": "RUNNING",
                "attempt": 1,
            },
        )
        await db.commit()
        try:
            payload, meta = await cls._dispatch_with_retry(
                source,
                auth_headers,
                job_row.job_id,
                method,
                path,
                params,
                json_body,
                read_timeout_seconds,
                prefer_agent,
            )
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            await UnidataGridJobDao.finish_job(
                db,
                job_row.job_id,
                {
                    "status": "DONE",
                    "elapsed_ms": elapsed_ms,
                    "attempt": meta["attempts"],
                    "agent_code": meta["agent_code"],
                },
            )
            await db.commit()
            # 惰性清理过期审计（每次派发顺带执行，DELETE 代价远低于查询本身）
            await UnidataGridJobDao.delete_expired_jobs(db, datetime.now() - timedelta(hours=JOB_RETENTION_HOURS))
            await db.commit()
            return payload, meta
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            await UnidataGridJobDao.finish_job(
                db,
                job_row.job_id,
                {"status": "FAILED", "elapsed_ms": elapsed_ms, "error_text": str(exc)[:1000]},
            )
            await db.commit()
            raise

    @classmethod
    async def _dispatch_with_retry(
        cls,
        source,
        auth_headers: dict[str, str],
        job_id: int,
        method: str,
        path: str,
        params: dict | None,
        json_body: dict | None,
        read_timeout_seconds: float,
        prefer_agent: str = "",
    ) -> tuple[dict, dict]:
        """派发并等待结果：节点未连接（5008）时换一台重试一次，其余失败直接抛出。

        指定了 prefer_agent 时只派发给该节点（不随机、不转派到其他电脑，避免用户在
        自己的机器上选了节点却被悄悄换到别人机器执行）。

        :return: (网关统一响应 payload, 派发元信息 {agent_code, attempts})
        """
        tried: set[str] = set()
        last_error: ValueError | None = None
        # 手动指定节点时只尝试一次；自动选择时允许一次掉线转派
        attempts_range = (1,) if prefer_agent else (1, 2)
        for attempt in attempts_range:
            try:
                agent_code = cls._resolve_agent(tried, prefer_agent)
            except ValueError:
                if last_error is not None:
                    # 转派后仍无节点：抛出第一次的更具体原因（节点掉线），屏蔽当前"无节点"选择异常的上下文
                    raise last_error from None
                raise
            tried.add(agent_code)
            result = await send_message(
                agent_code,
                {
                    "requestType": UNIDATA_GRID_REQUEST_TYPE,
                    "action": "gateway_request",
                    "gateway_request": {
                        "base_url": source.base_url,
                        "headers": auth_headers,
                        "method": method,
                        "path": path,
                        "params": params or {},
                        "json": json_body,
                        "timeout_seconds": read_timeout_seconds,
                    },
                },
                timeout_seconds=read_timeout_seconds + DISPATCH_BUFFER_SECONDS,
            )
            if result.status_code == AgentResponseEnum.SUCCESS.value:
                response = result.response if isinstance(result.response, AgentResponseWebUI) else None
                if response is None:
                    raise ValueError("执行节点返回了无法解析的结果")
                if not response.success:
                    raise ValueError(f"执行节点代执行失败：{response.error_message or response.message or '未知错误'}")
                data = response.data if isinstance(response.data, dict) else {}
                logger.info(
                    f"执行节点网关请求完成: source={source.code} job={job_id} agent={agent_code} "
                    f"method={method} path={path} attempts={attempt} elapsedMs={data.get('elapsed_ms')}"
                )
                return cls._validate_gateway_payload(data), {"agent_code": agent_code, "attempts": attempt}
            if result.status_code == AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value and attempt == 1:
                # 节点恰好掉线：换一台再试一次（审计行记录最终实际尝试次数）
                last_error = ValueError(f"执行节点 {agent_code} 已掉线")
                logger.warning(f"执行节点派发时已掉线，尝试其他节点: job={job_id} agent={agent_code}")
                continue
            raise ValueError(f"执行节点派发失败：{result.message}")
        raise ValueError("执行节点派发失败：无可用节点")

    @classmethod
    def _validate_gateway_payload(cls, data: dict) -> dict:
        """校验执行节点回传的网关响应（语义与 UnidataGatewayService._request_json 一致）。"""
        status_code = data.get("status_code")
        body = data.get("body")
        if status_code != 200:
            message = cls._extract_error_message(body)
            logger.warning(f"执行节点回传网关错误响应: status={status_code} message={message}")
            raise ValueError(f"Unidata 接口调用失败（HTTP {status_code}）：{message}")
        payload = body if isinstance(body, dict) else None
        if payload is None:
            try:
                payload = json.loads(body) if isinstance(body, str) else None
            except (TypeError, ValueError):
                payload = None
        if not isinstance(payload, dict):
            raise ValueError("Unidata 查询响应缺少统一结构，无法解析结果")
        if payload.get("success") is False:
            message = str(payload.get("message") or "未知业务错误")
            logger.warning(f"执行节点回传网关业务失败: code={payload.get('code')} message={message}")
            raise ValueError(f"Unidata 业务失败：{message}")
        return payload

    @classmethod
    def _extract_error_message(cls, body) -> str:
        """从错误响应体提取可读信息（优先统一结构的 message 字段）。"""
        if isinstance(body, dict) and body.get("message"):
            return str(body["message"])
        if isinstance(body, str):
            return body[:300]
        return str(body)[:300]

    # ---------------------------------------------------------------- 语义化网关请求（供编排层使用，与网关分支同构）

    @classmethod
    async def list_database_permissions(
        cls, db: AsyncSession, source, requester: str, prefer_agent: str = ""
    ) -> list[dict]:
        """分页拉取当前账号的表权限清单（原始行，含 dbName/tableName/authType）。"""
        rows: list[dict] = []
        for page in range(1, _MAX_PAGES + 1):
            payload, _ = await cls.request_gateway(
                db,
                source,
                requester,
                job_kind="databases",
                method="GET",
                path="/api/v1/assets/table-privileges/my",
                params={"workbenchCode": source.workbench_code, "pageNo": page, "pageSize": _PAGE_SIZE_LIMIT},
                prefer_agent=prefer_agent,
            )
            page_rows = extract_payload_rows(payload)
            rows.extend(row for row in page_rows if isinstance(row, dict))
            if len(page_rows) < _PAGE_SIZE_LIMIT:
                break
        return rows

    @classmethod
    async def list_tables_by_database(
        cls, db: AsyncSession, source, requester: str, db_name: str, max_rows: int = 1000, prefer_agent: str = ""
    ) -> list[dict]:
        """按精确库名枚举表清单（keyword 子串搜索 + 剥高亮精确过滤，语义同网关链路）。"""
        collected: list[dict] = []
        for page in range(1, _MAX_PAGES + 1):
            payload, _ = await cls.request_gateway(
                db,
                source,
                requester,
                job_kind="tables",
                method="GET",
                path="/api/v1/assets/tables",
                params={
                    "workbenchCode": source.workbench_code,
                    "keyword": db_name,
                    "searchScope": "库名",
                    "pageNo": page,
                    "pageSize": _PAGE_SIZE_LIMIT,
                },
                prefer_agent=prefer_agent,
            )
            page_rows = extract_payload_rows(payload)
            if not page_rows:
                break
            for row in page_rows:
                if not isinstance(row, dict):
                    continue
                if strip_highlight(row.get("dbName") or row.get("databaseName")) == db_name:
                    collected.append(row)
                    if len(collected) >= max_rows:
                        return collected
            if len(page_rows) < _PAGE_SIZE_LIMIT:
                break
        return collected

    @classmethod
    async def get_table_detail(
        cls, db: AsyncSession, source, requester: str, table_full_name: str, prefer_agent: str = ""
    ) -> dict:
        """获取表详情（含字段清单 fields，字段含 name/type/comment）。"""
        payload, _ = await cls.request_gateway(
            db,
            source,
            requester,
            job_kind="columns",
            method="GET",
            path="/api/v1/assets/table-detail",
            params={"workbenchCode": source.workbench_code, "tableFullName": table_full_name},
            prefer_agent=prefer_agent,
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ValueError("Unidata 表详情响应缺少 data 结构，无法解析")
        return data

    @classmethod
    async def execute_query(
        cls,
        db: AsyncSession,
        source,
        requester: str,
        sql: str,
        max_rows: int,
        timeout_seconds: int,
        engine: str | None,
        prefer_agent: str = "",
        job_kind: str = "query",
    ) -> tuple[dict, dict]:
        """执行只读 SQL（仅支持单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE）。

        :param job_kind: 审计类别，在线查询为 query，批量导出分批查询为 batch_export
        :return: (网关 data 结构, 派发元信息)，meta 供查询结果展示「本次由哪台节点执行」
        """
        body: dict = {"sql": sql, "maxRows": max_rows, "timeoutSeconds": timeout_seconds}
        if engine:
            body["engine"] = engine
        payload, meta = await cls.request_gateway(
            db,
            source,
            requester,
            job_kind=job_kind,
            method="POST",
            path="/api/v1/assets/query/execute",
            params={"workbenchCode": source.workbench_code},
            json_body=body,
            read_timeout_seconds=float(timeout_seconds),
            sql_text=sql,
            prefer_agent=prefer_agent,
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise ValueError("Unidata 查询响应缺少 data 结构，无法解析结果")
        return data, meta

    @classmethod
    async def probe_engine(
        cls, db: AsyncSession, source, requester: str, engine: str, prefer_agent: str = ""
    ) -> tuple[bool, str]:
        """用最小查询（SELECT 1）探测指定引擎是否真正可用（语义同网关链路）。"""
        try:
            await cls.execute_query(
                db, source, requester, "SELECT 1", 1, PROBE_TIMEOUT_SECONDS, engine, prefer_agent
            )
            return True, ""
        except ValueError as exc:
            return False, str(exc)

    @classmethod
    def describe_executor(cls, agent_code: str) -> str:
        """执行节点展示文案：优先「主机名（编码）」，无主机名回退编码本身。"""
        if not agent_code:
            return ""
        hostname = str(grid_capable_agents.get(agent_code) or "")
        if hostname and hostname != agent_code:
            return f"{hostname}（{agent_code}）"
        return agent_code
