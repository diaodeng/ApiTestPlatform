"""Agent 命令派发的进程适配工具。

核心问题（2026-10-22 实锤）：Agent 的 WebSocket 连接注册表（module_qtr.
agent_controller 的 ``agents`` dict）是 web 进程内存数据；定时任务由
Celery worker 进程执行（module_task/celery_tasks.py），该进程内注册表
永远为空——进程内直发恒报 ``WEBSOCKET_NOT_CONNECTED(5008)``，与 Agent
是否在线无关（qtr_agent 表的 status=2 是 web 进程写的心跳，两进程互不
相干，"DB 在线但 not connected" 就是进程隔离的强特征）。

解法：进程内直发失败（仅 5008）时，回落本机 HTTP 网关
``http://127.0.0.1:{app_port}/qtr/agent/send/{agent_code}``（web 进程
既有端点），由握有 WS 连接的 web 进程代为转发。与工单 AI 分析
（ticket_ai_analysis_service._build_agent_gateway_url）同一模式；
凭证自刷新与配置任务定时执行两条链路共用本工具。

端点契约（已实测验证）：
- ``/qtr/agent/send/{agent_code}`` 直接返回 ``HandleResponse``，JSON 键
  为 camelCase 别名（statusCode/response/message），response 内层也是
  camelCase（requestType/success/result/...）；
- 反序列化用 ``HandleResponse.model_validate``（模型开 populate_by_name，
  camelCase 可直接进来），response 内层还原为 AgentResponseWebUI 等模型
  对象，与进程内直发返回的 ``SimpleNamespace(status_code, response,
  message)`` 调用方形态一致。
"""

from types import SimpleNamespace
from typing import Any

import httpx

from config.env import AppConfig
from module_hrm.enums.enums import AgentResponseEnum
from module_qtr.service.agent_service import HandleResponse, send_message
from utils.log_util import logger

# 回落 HTTP 网关时，本机请求在 Agent 等待超时之外额外留出的传输余量（秒）。
# 网关侧仍按 timeoutSeconds 等待 Agent，余量只覆盖回环 HTTP 与反序列化开销。
_GATEWAY_TRANSPORT_MARGIN_SECONDS = 30.0


async def send_message_cross_process(
    agent_code: str,
    message: dict[str, Any],
    timeout_seconds: int | float | None = None,
):
    """给 Agent 发命令，自动适配所在进程（进程内直发 → HTTP 网关回落）。

    实现过程：
    1. 进程内直发（web 进程场景：WS 注册表在本进程内存，零开销）；
    2. 直发返回 WEBSOCKET_NOT_CONNECTED(5008) 时（Celery worker 场景的
       必然结果），POST 本机 HTTP 网关由 web 进程代为转发；
    3. 网关请求失败（web 进程也未连 Agent/网络异常）时保留原始 5008
       响应返回——不吞错、不造新错误码，调用方按既有 not connected 语义
       处理即可。
    其他状态码（超时 5009/418、执行失败等）一律原样返回：它们说明消息
    已经到达 Agent 或网关等待过，不需要也不能二次转发（会重复执行命令）。

    :param agent_code: 目标 Agent 编码
    :param message: 命令消息体（含 requestType/command 等，与 send_message 一致）
    :param timeout_seconds: 等待 Agent 响应的超时秒数，透传给直发与网关两侧
    :return: 与 send_message 同构的响应对象（status_code/response/message）
    """
    response = await send_message(agent_code, message, timeout_seconds=timeout_seconds)
    if response.status_code != AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value:
        return response

    gateway_url = f"http://127.0.0.1:{AppConfig.app_port}/qtr/agent/send/{agent_code}"
    # 请求体即命令消息本身（requestType 平铺顶层，与 WS 直发消息体一致，Agent 端
    # 靠顶层 requestType 分支）；超时经 query 传递（端点签名是裸 dict 请求体）。
    # request_id 由网关侧 send_message 重新生成即可；本侧不预生成，避免两侧不一致。
    params = {}
    if timeout_seconds not in (None, ""):
        params["timeout_seconds"] = timeout_seconds
    transport_timeout = (float(timeout_seconds) if timeout_seconds else 0) + _GATEWAY_TRANSPORT_MARGIN_SECONDS
    logger.info(
        f"进程内直发不可达，回落本机 HTTP 网关转发 | agent_code={agent_code}, "
        f"request_type={message.get('requestType')}, url={gateway_url}"
    )
    try:
        async with httpx.AsyncClient(timeout=transport_timeout) as client:
            resp = await client.post(gateway_url, json=message, params=params)
            resp.raise_for_status()
    except Exception as exc:
        logger.error(f"本机 HTTP 网关转发失败（保留原始未连接响应）| agent_code={agent_code}, error={exc}")
        return response

    validated = HandleResponse.model_validate(resp.json())
    # 还原为调用方已适配的 SimpleNamespace 形态：response 保持模型对象
    # （AgentResponseWebUI 等），与进程内直发的响应结构字段级一致。
    return SimpleNamespace(
        status_code=validated.status_code,
        response=validated.response,
        message=validated.message,
    )
