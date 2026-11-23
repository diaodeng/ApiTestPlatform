"""Agent 派发服务（薄封装）行为验证。

2026-11-23 起派发层不再做排队准入（原 Redis 队列 + 派发槽位已删除，并发由
服务端总并发 + Agent 本机并发两层闸门控制），本文件验证剩余职责：
- 请求立即下发，request_id/timeoutSeconds 正确注入与透传；
- 结果缓存幂等（同 request_id 二次提交直接返回缓存，不再调用 Agent）；
- 提交时/下发时 Agent 离线立即失败；
- CancelledError 映射 AGENT_CONNECTION_LOST(5009)、异常映射 UNKNOWN_EXCEPTION；
- 成功响应写入结果缓存（服务重启恢复链路依赖）。
"""

import asyncio

from config.cache_backend import MemoryRedis
from module_qtr.service import agent_dispatch_service as dispatch_module
from module_qtr.service.agent_dispatch_service import AgentDispatchService
from module_qtr.service.agent_service import (
    AgentResponseEnum,
    AgentResponseWebUI,
    HandleResponse,
    handle_response,
)


def _ok_response(root_cause: str = "测试通过") -> HandleResponse:
    """构造一个成功的 Agent 响应。"""
    return HandleResponse(
        status_code=200,
        response=AgentResponseWebUI(
            request_type=6,
            success=True,
            message="ok",
            result={"analysis_result": {"root_cause": root_cause}},
        ),
        message="操作成功",
    )


def test_ai_analysis_dispatch_forwards_immediately_without_queue():
    """
    派发层无并发闸门：两个并发请求都应立即转发给 Agent（排队由上层闸门负责）。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}
        started_requests: list[str | None] = []
        release_first = asyncio.Event()

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code, message, timeout_seconds
            started_requests.append(request_id)
            if len(started_requests) == 1:
                await release_first.wait()
            return _ok_response("立即下发测试")

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            first_task = asyncio.create_task(
                AgentDispatchService.send_ai_analysis_message(
                    redis,
                    "agent-1",
                    {"requestType": 6, "command": "run_ticket_ai_analysis"},
                    request_id="dispatch-immediate-1",
                    timeout_seconds=30,
                )
            )
            await asyncio.sleep(0.1)
            # 第二个请求不再排队，立即转发
            second_task = asyncio.create_task(
                AgentDispatchService.send_ai_analysis_message(
                    redis,
                    "agent-1",
                    {"requestType": 6, "command": "run_ticket_ai_analysis"},
                    request_id="dispatch-immediate-2",
                    timeout_seconds=30,
                )
            )
            await asyncio.sleep(0.1)
            assert started_requests == ["dispatch-immediate-1", "dispatch-immediate-2"]

            release_first.set()
            first_response = await first_task
            second_response = await second_task

            assert first_response.status_code == 200
            assert second_response.status_code == 200
            # 成功响应写入结果缓存（重启恢复链路依赖）
            assert await redis.get(AgentDispatchService._result_key("dispatch-immediate-1"))
            assert await redis.get(AgentDispatchService._result_key("dispatch-immediate-2"))
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_passes_request_id_and_timeout_through():
    """
    下发消息应注入 request_id 并透传 timeout_seconds，供 Agent 端排队预算与服务端超时口径一致。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}
        received: list[dict] = []

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code
            received.append({"message": message, "request_id": request_id, "timeout_seconds": timeout_seconds})
            return _ok_response("透传测试")

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            response = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-passthrough-1",
                timeout_seconds=45,
            )
            assert response.status_code == 200
            assert received[0]["request_id"] == "dispatch-passthrough-1"
            assert received[0]["timeout_seconds"] == 45
            assert received[0]["message"]["request_id"] == "dispatch-passthrough-1"
            assert received[0]["message"]["timeoutSeconds"] == 45
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_caches_result_for_idempotent_retry():
    """
    同 request_id 重复提交：第二次应直接命中结果缓存返回，不再调用 Agent。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}
        call_count = 0

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code, message, request_id, timeout_seconds
            nonlocal call_count
            call_count += 1
            return _ok_response("幂等测试")

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            first = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-idempotent-1",
                timeout_seconds=30,
            )
            second = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-idempotent-1",
                timeout_seconds=30,
            )
            assert first.status_code == 200
            assert second.status_code == 200
            assert call_count == 1
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_fails_fast_when_agent_offline_at_submit():
    """
    提交时 Agent 已离线：应立即返回失败并带明确原因，不调用 Agent、不写结果缓存。
    回归场景（INC00001967826）：Agent 静默断连后任务排队空转约一小时才超时。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {}
        try:
            response = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-offline",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-offline-1",
                timeout_seconds=30,
            )
            assert response.status_code == AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value
            assert "当前离线" in str(response.message)
            # 失败响应不写结果缓存（与历史口径一致：仅成功响应落缓存）
            assert await redis.get(AgentDispatchService._result_key("dispatch-offline-1")) is None
        finally:
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_fails_fast_when_sender_reports_not_connected():
    """
    下发时 Agent 连接不可用（僵尸连接等）：应立即返回失败，不重试不缓存。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}
        call_count = 0

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code, message, request_id, timeout_seconds
            nonlocal call_count
            call_count += 1
            # 注意：HandleResponse 未开 populate_by_name，直接用 status_code= 关键字构造
            # 会被静默忽略回默认 200，必须走 handle_response 工厂（statusCode 别名）。
            return handle_response(
                (AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value, None, "Agent 连接已断开")
            )

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            response = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-zombie-1",
                timeout_seconds=30,
            )
            assert response.status_code == AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value
            assert "连接不可用" in str(response.message)
            assert call_count == 1
            assert await redis.get(AgentDispatchService._result_key("dispatch-zombie-1")) is None
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_maps_cancellation_to_connection_lost():
    """
    Agent 连接中途断开导致等待协程被取消：应映射为 AGENT_CONNECTION_LOST(5009)，
    工单侧据此进入 pending_recovery 等待补交。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code, message, request_id, timeout_seconds
            raise asyncio.CancelledError()

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            response = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-cancelled-1",
                timeout_seconds=30,
            )
            assert response.status_code == AgentResponseEnum.AGENT_CONNECTION_LOST.value
            assert "连接中断" in str(response.message)
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())


def test_ai_analysis_dispatch_maps_exception_to_unknown_exception():
    """
    下发过程抛出未知异常：应映射为 UNKNOWN_EXCEPTION 且不写结果缓存。
    """

    async def scenario():
        redis = MemoryRedis()
        dispatch_module.connected_agents = {"agent-1": object()}

        async def fake_agent_send_message(agent_code, message, request_id=None, timeout_seconds=None):
            del agent_code, message, request_id, timeout_seconds
            raise RuntimeError("模拟下发异常")

        original_sender = dispatch_module.agent_send_message
        dispatch_module.agent_send_message = fake_agent_send_message
        try:
            response = await AgentDispatchService.send_ai_analysis_message(
                redis,
                "agent-1",
                {"requestType": 6, "command": "run_ticket_ai_analysis"},
                request_id="dispatch-error-1",
                timeout_seconds=30,
            )
            assert response.status_code == AgentResponseEnum.UNKNOWN_EXCEPTION.value
            assert "模拟下发异常" in str(response.message)
            assert await redis.get(AgentDispatchService._result_key("dispatch-error-1")) is None
        finally:
            dispatch_module.agent_send_message = original_sender
            dispatch_module.connected_agents = {}

    asyncio.run(scenario())
