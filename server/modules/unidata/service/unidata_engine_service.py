"""大数据查询引擎可用性探测服务。

Unidata 未提供"查询可用引擎"的接口，引擎是否真正可用只能通过实际执行来发现。
本服务用最小查询（SELECT 1）对各候选引擎做真实探测，并对结果做进程内 TTL 缓存，
前端引擎下拉只展示探测可用的引擎（如 UAT 不可用的 starrocks 不会出现）。

候选引擎全集来自 Unidata OpenAPI 契约（AssetQueryExecuteRequest.engine:
Supported values: starrocks / kyuubi），属协议约定而非业务硬编码。
"""
import threading
import time

from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.vo.unidata_vo import UnidataEngineStatusModel
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.util.unidata_dialect_util import uses_agent_proxy
from utils.log_util import logger

# Unidata 契约定义的候选引擎全集（协议级约定）
CANDIDATE_ENGINES: tuple[str, ...] = ("kyuubi", "starrocks")
# 探测结果缓存时长（秒）：过期后下次访问重新探测，环境配置变更（如开通 StarRocks）后可自动恢复
_CACHE_TTL_SECONDS = 300


class UnidataEngineService:
    """查询引擎可用性探测与缓存。"""

    # 进程内缓存：key=(source_code, engine)，value=(过期时间, 探测结果)
    _cache: dict[tuple[str, str], tuple[float, UnidataEngineStatusModel]] = {}
    _lock = threading.Lock()

    @classmethod
    async def list_engine_statuses(
        cls, db: AsyncSession, source_code: str, refresh: bool = False, requester: str = "", agent_code: str = ""
    ) -> list[UnidataEngineStatusModel]:
        """探测数据源各候选引擎的可用性（带缓存）。

        :param db: 数据库会话
        :param source_code: 数据源编码
        :param refresh: True 时跳过缓存强制重新探测
        :param requester: 发起查询的登录账号（执行节点链路审计用）
        :param agent_code: 手动指定的执行节点编码（仅开代理的数据源有效，留空自动选择）
        :return: 各引擎可用性状态列表（顺序与候选引擎一致）
        """
        source = await UnidataDatasourceService.get_enabled_datasource(db, source_code)
        # 走执行节点代理：探测请求同样经在线 client_new 代执行（服务端不直连该网关）
        if uses_agent_proxy(source):
            return [
                await cls._get_grid_status(db, source, requester or "", engine, refresh, agent_code)
                for engine in CANDIDATE_ENGINES
            ]
        client, source = await UnidataGatewayService.build_source_client(db, source_code)
        try:
            statuses = [
                await cls._get_status(client, source.code, source.workbench_code, engine, refresh)
                for engine in CANDIDATE_ENGINES
            ]
        finally:
            await client.aclose()
        return statuses

    @classmethod
    async def _get_grid_status(
        cls, db: AsyncSession, source, requester: str, engine: str, refresh: bool, agent_code: str = ""
    ) -> UnidataEngineStatusModel:
        """执行节点链路的单引擎探测：优先取未过期缓存，否则经节点真实探测后写回。

        手动指定节点时不读缓存：不同节点的网络可达性可能不同，缓存会掩盖所选节点的真实结果。
        """
        key = (source.code, engine)
        now = time.monotonic()
        if not agent_code:
            with cls._lock:
                cached = cls._cache.get(key)
                if cached and not refresh and cached[0] > now:
                    return cached[1]
        available, message = await UnidataGridAgentService.probe_engine(
            db, source, requester, engine, agent_code
        )
        status = UnidataEngineStatusModel(engine=engine, available=available, message=message)
        # 手动指定节点的探测结果不写缓存，避免把单节点结果当成数据源整体结论
        if not agent_code:
            with cls._lock:
                cls._cache[key] = (now + _CACHE_TTL_SECONDS, status)
        logger.info(
            f"Unidata 引擎探测完成（执行节点链路）: source={source.code} engine={engine} "
            f"agent={agent_code or 'auto'} available={available} message={message}"
        )
        return status

    @classmethod
    async def _get_status(
        cls, client, source_code: str, workbench_code: str, engine: str, refresh: bool
    ) -> UnidataEngineStatusModel:
        """读取单个引擎的探测状态：优先取未过期缓存，否则真实探测后写回。"""
        key = (source_code, engine)
        now = time.monotonic()
        with cls._lock:
            cached = cls._cache.get(key)
            if cached and not refresh and cached[0] > now:
                return cached[1]
        available, message = await UnidataGatewayService.probe_engine(client, workbench_code, engine)
        status = UnidataEngineStatusModel(engine=engine, available=available, message=message)
        with cls._lock:
            cls._cache[key] = (now + _CACHE_TTL_SECONDS, status)
        logger.info(
            f"Unidata 引擎探测完成: source={source_code} engine={engine} "
            f"available={available} message={message}"
        )
        return status

    @classmethod
    def reset_cache(cls) -> None:
        """清空探测缓存（测试与运维用途）。"""
        with cls._lock:
            cls._cache.clear()
