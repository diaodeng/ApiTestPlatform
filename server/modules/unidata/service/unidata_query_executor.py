"""大数据取数执行器：网关直连与执行节点代理两条链路的统一封装。

批量导出（unidata_batch_export_runner）与导数作业（unidata_batch_job_runner）
共用：调用方只关心 execute(sql) -> {"columns","rows"}，不关心数据源背后是
服务端直连 Unidata 网关还是经在线 client_new 代执行。
paramiko/网关 HTTP 等阻塞调用仍由各自 service 内部处理，本层不引入新 IO。
"""
from config.database import loop_bound_session_factory
from modules.unidata.service.unidata_gateway_service import UnidataGatewayService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService


class GatewayQueryExecutor:
    """网关直连执行器：复用任务级 httpx 客户端，避免每批重复建连与凭证解析。"""

    def __init__(self, client, workbench_code: str):
        self._client = client
        self._workbench_code = workbench_code

    async def execute(self, sql: str, max_rows: int, timeout_seconds: int, engine: str | None) -> dict:
        """执行一批查询，返回网关原始结果（columns/rows）。"""
        return await UnidataGatewayService.execute_query(
            self._client, self._workbench_code, sql, max_rows, timeout_seconds, engine
        )


class AgentQueryExecutor:
    """执行节点执行器：每批派发给在线 client_new 代执行，结果经 WebSocket 压缩分片回传。

    每次请求使用独立短会话：凭证投影与审计落表都在 request_gateway 内完成，
    避免长任务长期持有数据库会话。数据只在客户端内存中透传、不落盘，
    服务端负责写 CSV 产物。
    """

    def __init__(self, source, requester: str, agent_code: str = "", job_kind: str = "batch_export"):
        self._source = source
        self._requester = requester
        self._agent_code = agent_code
        self._job_kind = job_kind

    async def execute(self, sql: str, max_rows: int, timeout_seconds: int, engine: str | None) -> dict:
        """执行一批查询，返回与网关一致的结果结构。"""
        async with loop_bound_session_factory()() as db:
            data, _ = await UnidataGridAgentService.execute_query(
                db,
                self._source,
                self._requester,
                sql,
                max_rows,
                timeout_seconds,
                engine,
                self._agent_code,
                job_kind=self._job_kind,
            )
            return data
