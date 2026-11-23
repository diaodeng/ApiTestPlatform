from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi.encoders import jsonable_encoder

from module_qtr.service.agent_service import AgentResponseEnum, HandleResponse, handle_response
from module_qtr.service.agent_service import agents as connected_agents
from module_qtr.service.agent_service import send_message as agent_send_message
from module_qtr.util.agent_dispatch_config import (
    AGENT_AI_ANALYSIS_RESULT_PREFIX,
    AGENT_AI_ANALYSIS_RESULT_TTL_SECONDS,
)
from utils.log_util import logger


class AgentDispatchService:
    """
    Agent 跨进程派发服务。

    负责 AI 分析请求的转发与响应结果缓存，保证 Celery/后台任务与 FastAPI WebSocket
    网关之间的交互不再依赖进程内内存状态。

    并发控制说明（2026-11-23 起两层闸门）：本服务不再做排队准入（原 Redis 队列 +
    派发槽位 `ticket.ai.agent.maxConcurrentTasks` 已删除），并发由两层控制——
    服务端总并发（`ticket.ai.server.maxConcurrentTasks`，TicketAiAnalysisService._run_task
    内信号量门控，超出线程级排队）+ Agent 本机并发（client_new handle_request 排队等待，
    超预算返回 AI_AGENT_BUSY）。本服务收到请求即直接下发；Agent 离线时立即失败。
    """

    @classmethod
    def _result_key(cls, request_id: str) -> str:
        """生成请求结果缓存键。"""
        return f"{AGENT_AI_ANALYSIS_RESULT_PREFIX}:{request_id}"

    @classmethod
    def _normalize_request_id(cls, request_id: str | None) -> str:
        """规范化请求ID。"""
        normalized = str(request_id or "").strip()
        return normalized or uuid.uuid4().hex

    @classmethod
    async def _load_cached_result(cls, redis, request_id: str) -> HandleResponse | None:
        """
        读取已完成请求的缓存结果。
        :param redis: Redis 连接
        :param request_id: 请求ID
        :return: 已缓存的响应对象，未命中则返回 None
        """
        cached_result = await redis.get(cls._result_key(request_id))
        if not cached_result:
            return None
        try:
            return HandleResponse.validate_transport_payload(cached_result)
        except Exception:
            logger.warning(f"解析缓存的 Agent 响应失败，request_id={request_id}")
            return None

    @classmethod
    async def _store_result(cls, redis, request_id: str, response: HandleResponse) -> None:
        """
        持久化 Agent 响应缓存，便于重复提交时快速返回与服务重启后恢复写回。
        :param redis: Redis 连接
        :param request_id: 请求ID
        :param response: 响应对象
        :return: 无
        """
        try:
            serialized = json.dumps(jsonable_encoder(response), ensure_ascii=False)
        except Exception as exc:
            logger.warning(f"序列化 Agent 响应失败，request_id={request_id}, error={exc}")
            serialized = json.dumps(
                {
                    "statusCode": response.status_code,
                    "message": response.message,
                    "response": None,
                },
                ensure_ascii=False,
            )
        await redis.set(cls._result_key(request_id), serialized, ex=AGENT_AI_ANALYSIS_RESULT_TTL_SECONDS)

    @classmethod
    async def send_ai_analysis_message(
        cls,
        redis,
        agent_code: str,
        message: dict[str, Any],
        request_id: str | None = None,
        timeout_seconds: int | float | None = None,
    ) -> HandleResponse:
        """
        直接转发 AI 分析请求到指定 Agent 并缓存响应（并发闸门不在本层）。
        :param redis: Redis 连接（用于结果缓存）
        :param agent_code: Agent 编码
        :param message: 要转发给 Agent 的请求消息
        :param request_id: 请求ID，默认自动生成
        :param timeout_seconds: 等待 Agent 响应的总超时时间（含 Agent 本机排队等待）
        :return: Agent 响应对象
        """
        request_id = cls._normalize_request_id(request_id)
        request_message = dict(message or {})
        request_message["request_id"] = request_id
        request_message["timeoutSeconds"] = timeout_seconds

        # 幂等/迟到结果：命中缓存直接返回（服务重启后的恢复链路同样依赖该缓存）。
        cached_response = await cls._load_cached_result(redis, request_id)
        if cached_response:
            return cached_response

        # 提交时 Agent 已离线：立即失败并返回明确原因，不再空转到总超时，
        # 避免"AI 分析中"假象（INC00001967826 类问题：排队等待一小时才超时）。
        if agent_code not in connected_agents:
            logger.warning(
                f"AI 分析请求提交失败：Agent 离线 | agent_code={agent_code}, request_id={request_id}"
            )
            return handle_response(
                (
                    AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value,
                    None,
                    f"Agent[{agent_code}] 当前离线，AI 分析任务未下发，请确认 Agent 已连接后重试",
                )
            )

        logger.info(
            f"AI 分析请求直接下发 | agent_code={agent_code}, request_id={request_id}, "
            f"timeout_seconds={timeout_seconds}, request_type={request_message.get('requestType')}"
        )
        try:
            response = await agent_send_message(
                agent_code,
                request_message,
                request_id=request_id,
                timeout_seconds=timeout_seconds,
            )
            if response.status_code == AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value:
                # 下发时连接不可用：直接失败（排队等待已前移到服务端总并发与 Agent
                # 本机闸门，此处无可恢复的排队态），请人工重试。
                logger.warning(
                    f"Agent[{agent_code}] 下发时连接不可用，AI 分析请求失败 | request_id={request_id}"
                )
                return handle_response(
                    (
                        AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value,
                        None,
                        f"Agent[{agent_code}] 连接不可用，AI 分析任务未执行，请稍后重试",
                    )
                )
            await cls._store_result(redis, request_id, response)
            logger.info(
                f"AI 分析请求完成 | agent_code={agent_code}, request_id={request_id}, "
                f"status_code={response.status_code}"
            )
            return response
        except asyncio.CancelledError as exc:
            logger.warning(
                f"AI 分析请求因 Agent 连接断开被取消 | agent_code={agent_code}, request_id={request_id}, error={exc}"
            )
            # 专用错误码标识"连接中途断开"：区别于用户主动取消，工单侧据此进入
            # pending_recovery 状态等待 Agent 重连补交结果，而不是直接判定失败。
            return handle_response(
                (
                    AgentResponseEnum.AGENT_CONNECTION_LOST.value,
                    None,
                    f"Agent[{agent_code}] 连接中断，任务执行被取消，等待 Agent 补交结果恢复",
                )
            )
        except Exception as exc:
            logger.exception(f"Agent[{agent_code}] AI 分析请求执行异常，request_id={request_id}, error={exc}")
            return handle_response((AgentResponseEnum.UNKNOWN_EXCEPTION.value, None, str(exc)))
