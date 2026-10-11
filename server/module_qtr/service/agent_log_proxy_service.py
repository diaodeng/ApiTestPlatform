"""client_new 运行日志查看代理服务。

职责：把 Web 端的日志查看请求经现有 Agent WebSocket 通道转发到目标 client_new，
只做转发编排与结果校验；本机日志读取逻辑在 client_new/services/agent_log_service.py
（requestType=9，只读：log_files/log_read/log_search）。
"""

from module_hrm.enums.enums import AgentResponseEnum
from module_qtr.service.agent_service import CLIENT_LOG_REQUEST_TYPE, send_message
from utils.log_util import logger

# 日志查看是轻量控制面请求，超时给短一些；搜索大文件可能到几十秒
AGENT_LOG_TIMEOUT_SECONDS = 15
AGENT_LOG_SEARCH_TIMEOUT_SECONDS = 90


def _extract_business_payload(response: object) -> dict:
    """
    从 Agent 响应中提取业务 dict，兼容新旧两种客户端返回：
    - 新版（2026-10-10 后）：业务数据在 data 字段（AgentResponseWebUI.data）；
    - 旧版瞬时（调试期）：业务字段直接在响应顶层（extra=ignore 会丢 files 等未声明
      字段，仅 success/message 幸存，此时 data 为空——由调用方按缺字段报明确错误）。
    :param response: send_message 返回的 response 对象（AgentResponseWebUI 或 dict）
    :return: 业务 dict（取不到时为空 dict）
    """
    if hasattr(response, "data"):
        data = response.data
        return data if isinstance(data, dict) else {}
    return response if isinstance(response, dict) else {}


def _snake_to_camel(key: str) -> str:
    """snake_case 键转 camelCase（仅文件清单与命中行的固定键转换用）。"""
    first, *rest = key.split("_")
    return first + "".join(part.capitalize() for part in rest)


def _camel_keys(items: list[dict]) -> list[dict]:
    """把列表内 dict 的 snake 键统一转为 camel 键（返回给浏览器的 HTTP 契约用驼峰）。"""
    return [{_snake_to_camel(str(k)): v for k, v in dict(item or {}).items()} for item in items]


class AgentLogProxyService:
    """Agent 运行日志转发器。"""

    @classmethod
    async def _request_agent(cls, agent_code: str, payload: dict, timeout_seconds: float) -> dict:
        """
        统一发送 requestType=9 命令并校验基础契约。
        :param agent_code: Agent 编码
        :param payload: 命令载荷（含 action）
        :param timeout_seconds: 超时秒数
        :return: Agent 返回的业务 dict（success 字段由调用方校验）
        :raises RuntimeError: Agent 未连接/超时/返回结构非法
        """
        result = await send_message(
            agent_code,
            {"requestType": CLIENT_LOG_REQUEST_TYPE, **payload},
            timeout_seconds=timeout_seconds,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            raise RuntimeError(f"Agent[{agent_code}] 日志命令失败：{result.message}")
        payload_result = _extract_business_payload(result.response)
        if not isinstance(payload_result, dict):
            raise RuntimeError(f"Agent[{agent_code}] 日志命令返回结构非法")
        return payload_result

    @classmethod
    async def list_files(cls, agent_code: str) -> dict:
        """
        获取 Agent 日志文件清单。
        :param agent_code: Agent 编码
        :return: {files:[{name,size,mtimeMs}]}
        :raises RuntimeError: Agent 不可达或返回失败
        """
        payload = await cls._request_agent(agent_code, {"action": "log_files"}, AGENT_LOG_TIMEOUT_SECONDS)
        if not payload.get("success", False):
            raise RuntimeError(f"Agent[{agent_code}] 获取日志清单失败：{payload.get('message', '未知错误')}")
        return {"files": _camel_keys(payload.get("files") or [])}

    @classmethod
    async def read_increment(cls, agent_code: str, name: str, offset: int) -> dict:
        """
        从指定偏移增量读取 Agent 日志文本。
        :param agent_code: Agent 编码
        :param name: 日志文件名
        :param offset: 上次读取结束的字节偏移
        :return: {text, offset, fileSize, rotated}
        :raises RuntimeError: Agent 不可达或返回失败
        """
        payload = await cls._request_agent(
            agent_code,
            {"action": "log_read", "name": name, "offset": offset},
            AGENT_LOG_TIMEOUT_SECONDS,
        )
        if not payload.get("success", False):
            raise RuntimeError(f"Agent[{agent_code}] 读取日志失败：{payload.get('message', '未知错误')}")
        return {
            "text": str(payload.get("text") or ""),
            "offset": int(payload.get("offset") or 0),
            "fileSize": int(payload.get("file_size") or payload.get("fileSize") or 0),
            "rotated": bool(payload.get("rotated", False)),
        }

    @classmethod
    async def read_page(
        cls,
        agent_code: str,
        name: str,
        page: int = 1,
        page_size: int = 500,
        order: str = "asc",
    ) -> dict:
        """
        按页码读取 Agent 日志行区间（浏览模式翻页，行号为文件内真实行号）。
        :param agent_code: Agent 编码
        :param name: 日志文件名
        :param page: 页码（1-based；-1 表示最后一页，即最近的日志）
        :param page_size: 每页行数（客户端侧上限 2000）
        :param order: asc=行号正序 / desc=行号倒序（最新在前）
        :return: {lines:[{lineNo,content,truncated}], page, pageSize, totalLines, fileSize, hasMore, truncated}
        :raises RuntimeError: Agent 不可达或返回失败
        """
        payload = await cls._request_agent(
            agent_code,
            {"action": "log_page", "name": name, "page": page, "page_size": page_size, "order": order},
            AGENT_LOG_TIMEOUT_SECONDS,
        )
        if not payload.get("success", False):
            raise RuntimeError(f"Agent[{agent_code}] 分页读取日志失败：{payload.get('message', '未知错误')}")
        return {
            "lines": _camel_keys(payload.get("lines") or []),
            "page": int(payload.get("page") or 1),
            "pageSize": int(payload.get("page_size") or page_size),
            "totalLines": int(payload.get("total_lines") or 0),
            "fileSize": int(payload.get("file_size") or 0),
            "hasMore": bool(payload.get("has_more", False)),
            "truncated": bool(payload.get("truncated", False)),
        }

    @classmethod
    async def search(
        cls,
        agent_code: str,
        name: str,
        keywords: list[str],
        *,
        ignore_case: bool = True,
        limit: int = 200,
    ) -> dict:
        """
        在 Agent 日志文件中搜索关键字。
        :param agent_code: Agent 编码
        :param name: 日志文件名
        :param keywords: 关键字列表（任意匹配）
        :param ignore_case: 是否忽略大小写
        :param limit: 命中上限
        :return: {hits:[{name,lineNo,content,truncated}], total, truncated, scannedLines}
        :raises RuntimeError: Agent 不可达或返回失败
        """
        payload = await cls._request_agent(
            agent_code,
            {
                "action": "log_search",
                "name": name,
                "keywords": keywords,
                "ignore_case": ignore_case,
                "limit": limit,
            },
            AGENT_LOG_SEARCH_TIMEOUT_SECONDS,
        )
        if not payload.get("success", False):
            raise RuntimeError(f"Agent[{agent_code}] 日志搜索失败：{payload.get('message', '未知错误')}")
        return {
            "hits": _camel_keys(payload.get("hits") or []),
            "total": int(payload.get("total") or 0),
            "truncated": bool(payload.get("truncated", False)),
            "scannedLines": int(payload.get("scanned_lines") or payload.get("scannedLines") or 0),
        }

    @classmethod
    def log_view_audit(cls, agent_code: str, action: str, detail: str) -> None:
        """
        记录远程日志查看审计（关键字与动作），便于回溯敏感访问。
        :param agent_code: Agent 编码
        :param action: 动作（files/read/search）
        :param detail: 详情
        """
        logger.info(f"Agent 日志远程查看: agent_code={agent_code}, action={action}, {detail}")
