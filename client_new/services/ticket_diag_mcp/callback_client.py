"""工单 AI 诊断 MCP 回调 HTTP 客户端。

封装 MCP 工具对服务端 ``/ticket/ai-diagnosis/mcp/*`` 接口的回调请求：
自动携带任务 token 鉴权头、统一解析 ResponseUtil 响应结构（code/msg/data）。

任何网络/服务端错误都转成带 ``error`` 键的 dict 返回给 MCP 工具层，
由工具层整理成 AI 可读的文本，绝不让异常打断 MCP Server 进程。
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from loguru import logger

# 回调超时（秒）：拉取创建/状态轮询/知识查询都是轻接口；
# 内容读取可能返回大文本，给更长时间。
_CALLBACK_TIMEOUT_FAST = 15.0
_CALLBACK_TIMEOUT_CONTENT = 120.0

# MCP 回调接口的统一前缀（与 ticket_ai_mcp_controller 路由一致）
_MCP_API_PREFIX = "/ticket/ai-diagnosis/mcp"


class TicketDiagCallbackClient:
    """MCP 工具回调服务端 HTTP 客户端（每次进程生命周期一个实例）。"""

    def __init__(self, server_base_url: str, task_token: str):
        """
        :param server_base_url: 服务端 HTTP 基址（如 http://192.168.1.10:9099）
        :param task_token: 任务 token（绑定当前 AI 分析任务）
        """
        self.base_url = (server_base_url or "").strip().rstrip("/")
        self.task_token = (task_token or "").strip()

    @classmethod
    def from_env(cls) -> TicketDiagCallbackClient:
        """从环境变量构建客户端（DIAG_SERVER_BASE_URL / DIAG_TASK_TOKEN）。"""
        return cls(
            server_base_url=os.environ.get("DIAG_SERVER_BASE_URL", ""),
            task_token=os.environ.get("DIAG_TASK_TOKEN", ""),
        )

    @property
    def ready(self) -> bool:
        """基址与 token 均非空时视为可用。"""
        return bool(self.base_url and self.task_token)

    def _headers(self) -> dict[str, str]:
        """构建鉴权头（Bearer 任务token）。"""
        return {"Authorization": f"Bearer {self.task_token}"}

    def _parse_response(self, body: dict[str, Any] | None) -> dict[str, Any]:
        """解析 ResponseUtil 统一结构：code==200 时返回 data，否则返回带 error 的 dict。"""
        if not isinstance(body, dict):
            return {"error": "服务端响应不是合法 JSON"}
        code = body.get("code")
        if code == 200:
            data = body.get("data")
            return data if isinstance(data, dict) else {"data": data}
        return {"error": str(body.get("msg") or f"服务端返回异常 code={code}")}

    def get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float = _CALLBACK_TIMEOUT_FAST,
    ) -> dict[str, Any]:
        """
        同步 GET 回调。
        :param path: 接口路径（含 MCP 前缀）
        :param params: 查询参数
        :param timeout: 超时秒数
        :return: 服务端 data dict 或带 error 键的 dict
        """
        url = f"{self.base_url}{path}"
        try:
            with httpx.Client(verify=False, timeout=timeout) as client:
                resp = client.get(url, params=params, headers=self._headers())
                resp.raise_for_status()
                return self._parse_response(resp.json())
        except httpx.HTTPStatusError as exc:
            # 401 等业务错误码也带 JSON body，尝试解析出可读信息
            try:
                return self._parse_response(exc.response.json())
            except Exception:
                logger.warning(f"MCP回调HTTP状态异常 path={path} status={exc.response.status_code}")
                return {"error": f"服务端返回HTTP {exc.response.status_code}"}
        except Exception as exc:
            logger.warning(f"MCP回调请求失败 path={path} error={type(exc).__name__}: {exc}")
            return {"error": f"回调服务端失败: {type(exc).__name__}: {str(exc)[:200]}"}

    # ===== 具体业务回调封装（与 ticket_ai_mcp_controller 路由一一对应） =====

    def pull_pos_logs(self, payload: dict[str, Any]) -> dict[str, Any]:
        """发起 POS 日志自助拉取（POST /ticket/{ticket_id}/pos-log/pull）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        url = f"{self.base_url}{_MCP_API_PREFIX}/ticket/{ticket_id}/pos-log/pull"
        try:
            with httpx.Client(verify=False, timeout=_CALLBACK_TIMEOUT_FAST) as client:
                resp = client.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return self._parse_response(resp.json())
        except httpx.HTTPStatusError as exc:
            try:
                return self._parse_response(exc.response.json())
            except Exception:
                return {"error": f"服务端返回HTTP {exc.response.status_code}"}
        except Exception as exc:
            logger.warning(f"MCP POS拉取回调失败 error={type(exc).__name__}: {exc}")
            return {"error": f"回调服务端失败: {type(exc).__name__}: {str(exc)[:200]}"}

    def get_pos_log_status(self, record_id: str) -> dict[str, Any]:
        """轮询 POS 拉取记录状态（GET /ticket/{ticket_id}/pos-log/{record_id}/status）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        return self.get(f"{_MCP_API_PREFIX}/ticket/{ticket_id}/pos-log/{record_id}/status")

    def get_pos_log_content(self, record_id: str) -> dict[str, Any]:
        """读取 POS 拉取日志正文（GET /ticket/{ticket_id}/pos-log/{record_id}/content）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        return self.get(
            f"{_MCP_API_PREFIX}/ticket/{ticket_id}/pos-log/{record_id}/content",
            timeout=_CALLBACK_TIMEOUT_CONTENT,
        )

    def get_module_context(self) -> dict[str, Any]:
        """获取模块诊断上下文（资源映射/知识摘要/字段字典）（GET /ticket/{ticket_id}/module-context）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        return self.get(f"{_MCP_API_PREFIX}/ticket/{ticket_id}/module-context")

    def search_knowledge(self, keyword: str) -> dict[str, Any]:
        """按关键字检索诊断知识条目（GET /ticket/{ticket_id}/knowledge，服务端参数名 query）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        return self.get(f"{_MCP_API_PREFIX}/ticket/{ticket_id}/knowledge", params={"query": keyword})

    def get_database_schema(self, db_key: str | None, table_name: str | None = None) -> dict[str, Any]:
        """获取授权范围内数据库字段字典（GET /ticket/{ticket_id}/db-schema）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        params: dict[str, Any] = {"db_key": db_key or "", "table_name": table_name or ""}
        return self.get(f"{_MCP_API_PREFIX}/ticket/{ticket_id}/db-schema", params=params)

    def list_datastore_sources(self) -> dict[str, Any]:
        """获取授权范围内可 AI 查询的数据源清单（GET /ticket/{ticket_id}/datastore/sources）。"""
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        return self.get(f"{_MCP_API_PREFIX}/ticket/{ticket_id}/datastore/sources")

    def query_datastore(self, payload: dict[str, Any]) -> dict[str, Any]:
        """对授权数据源执行一次只读查询（POST /ticket/{ticket_id}/datastore/query）。

        服务端完成授权仲裁与 SQL 只读护栏后复用既有执行链路（执行节点代理/
        服务端网关/DBAPI 直连），凭证不下发；查询耗时秒级~分钟级，超时给
        150 秒兜底（服务端 AI 场景上限 120s）。
        """
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        url = f"{self.base_url}{_MCP_API_PREFIX}/ticket/{ticket_id}/datastore/query"
        try:
            with httpx.Client(verify=False, timeout=150.0) as client:
                resp = client.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return self._parse_response(resp.json())
        except httpx.HTTPStatusError as exc:
            try:
                return self._parse_response(exc.response.json())
            except Exception:
                return {"error": f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"}
        except Exception as exc:
            return {"error": f"数据库查询请求失败：{type(exc).__name__}: {exc}"}

    def probe_backend_logs(self, payload: dict[str, Any]) -> dict[str, Any]:
        """发起后端日志探查并等待结果（POST /ticket/{ticket_id}/backend-log/probe）。

        服务端受理后派发回 Agent 执行（探查只能在网络可达的 Agent 上跑），
        同步等待结果返回，无轮询环节；探查耗时分钟级（deepScan 更长），
        超时给 900 秒兜底。
        """
        ticket_id = os.environ.get("DIAG_TICKET_ID", "")
        url = f"{self.base_url}{_MCP_API_PREFIX}/ticket/{ticket_id}/backend-log/probe"
        try:
            with httpx.Client(verify=False, timeout=900.0) as client:
                resp = client.post(url, json=payload, headers=self._headers())
                resp.raise_for_status()
                return self._parse_response(resp.json())
        except httpx.HTTPStatusError as exc:
            try:
                return self._parse_response(exc.response.json())
            except Exception:
                return {"error": f"服务端返回HTTP {exc.response.status_code}"}
        except Exception as exc:
            logger.warning(f"MCP 后端日志探查回调失败 error={type(exc).__name__}: {exc}")
            return {"error": f"回调服务端失败: {type(exc).__name__}: {str(exc)[:200]}"}
