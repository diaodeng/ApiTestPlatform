"""
Host 管理 → Agent 转发服务。

职责：把 Host 管理动作（查看文件快照 / 应用增量合并）经现有 Agent WebSocket 通道
下发到指定 Agent，并等待其本机执行结果。只做转发编排，不含 hosts 解析与合并逻辑
（那些逻辑在 Agent 侧 client_new/services/host_manage_service.py 镜像实现）。

线格式约定：服务端 ↔ Agent 的载荷统一使用 snake 键（entry_id/force_entry_ids 等），
与合并算法的输入输出形状一致；驼峰别名仅用于面向浏览器的 HTTP 契约。
"""

from module_hrm.enums.enums import AgentResponseEnum
from module_qtr.service.agent_service import send_message
from utils.log_util import logger

# Agent 侧 hosts 管理请求类型（client_new RequestTypeEnum.hosts_manage = 8）
HOSTS_MANAGE_REQUEST_TYPE = 8

# 文件读取/合并/flushdns 的合理上限；超时视为 Agent 响应异常
AGENT_HOSTS_TIMEOUT_SECONDS = 20


class HostManageAgentService:
    """
    Agent 侧 hosts 文件操作转发器。
    """

    @classmethod
    async def request_agent_snapshot(cls, agent_code: str) -> dict:
        """
        让 Agent 返回其本机 hosts 文件原始文本与环境信息；解析在服务端完成（口径唯一）。

        :param agent_code: Agent 编码
        :return: {path, writable, raw}
        :raises RuntimeError: Agent 未连接、超时或返回失败
        """
        result = await send_message(
            agent_code,
            {'requestType': HOSTS_MANAGE_REQUEST_TYPE, 'action': 'list'},
            timeout_seconds=AGENT_HOSTS_TIMEOUT_SECONDS,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            raise RuntimeError(f'Agent[{agent_code}] 查询 hosts 失败：{result.message}')
        payload = result.response if isinstance(result.response, dict) else {}
        if not payload.get('success', False):
            raise RuntimeError(f"Agent[{agent_code}] 查询 hosts 失败：{payload.get('message', '未知错误')}")
        return payload

    @classmethod
    async def request_agent_apply(cls, agent_code: str, entries: list[dict], force_entry_ids: list[int]) -> dict:
        """
        让 Agent 按增量合并语义把条目应用到其本机 hosts 文件。

        :param agent_code: Agent 编码
        :param entries: 期望条目 [{entry_id, ip, hostname, enabled, remark}]
        :param force_entry_ids: 冲突放行的条目ID列表
        :return: Agent 合并执行结果
                 {success, added, enabled, disabled, unchanged, conflicts, writable, flushed, message}
        :raises RuntimeError: Agent 未连接、超时或返回失败
        """
        result = await send_message(
            agent_code,
            {
                'requestType': HOSTS_MANAGE_REQUEST_TYPE,
                'action': 'apply',
                'entries': entries,
                'force_entry_ids': force_entry_ids,
            },
            timeout_seconds=AGENT_HOSTS_TIMEOUT_SECONDS,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            raise RuntimeError(f'Agent[{agent_code}] 应用 hosts 配置失败：{result.message}')
        payload = result.response if isinstance(result.response, dict) else {}
        if not payload.get('success', False):
            raise RuntimeError(f"Agent[{agent_code}] 应用 hosts 配置失败：{payload.get('message', '未知错误')}")
        logger.info(
            f"Agent hosts 应用返回 | agent_code={agent_code}, "
            f"added={len(payload.get('added', []))}, enabled={len(payload.get('enabled', []))}, "
            f"disabled={len(payload.get('disabled', []))}, conflicts={len(payload.get('conflicts', []))}"
        )
        return payload
