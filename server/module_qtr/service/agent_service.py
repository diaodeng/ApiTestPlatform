import asyncio
import datetime
import json
import re
import time
import uuid
from collections import defaultdict
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel
from websockets import WebSocketClientProtocol

from module_hrm.enums.enums import AgentResponseEnum, TstepTypeEnum
from module_hrm.utils.util import compress_dict_to_str
from utils.log_util import logger

# 存储agent的WebSocket连接和Future对象（用于HTTP请求等待WebSocket响应）
agents: dict = {}
agent_loops: dict[str, asyncio.AbstractEventLoop] = {}
agent_sessions: dict[str, str] = {}
response_futures = defaultdict(dict)
# 已注册生产查询执行节点能力的在线 Agent：code -> 主机名（新版 client_new 连接后上报 grid_register 维护，
# 断开/被新连接接管时移除；随机派发只会在「在线 ∩ 已注册」内选择，旧版本客户端不上报、永不被选中；
# 主机名供查询结果展示「本次由哪台节点执行」）
grid_capable_agents: dict[str, str] = {}
CHUNK_SIZE = 5 * 1024
FILE_RESOURCE_REQUEST_TYPE = 7
# client_new 运行日志只读查看（log_files/log_read/log_search），与 client_new RequestTypeEnum.client_log 对齐
CLIENT_LOG_REQUEST_TYPE = 9
# 生产查询执行节点（unidata_grid）：大数据网关请求经 client_new 在用户电脑上代执行，
# 与 client_new RequestTypeEnum.unidata_grid 对齐（见 modules/unidata/service/unidata_grid_agent_service.py）
UNIDATA_GRID_REQUEST_TYPE = 10
# 后端日志探查（工单 AI 取证扩展）：服务端下发 locate/fetch 指令，client_new 经 CMDB 枚举
# + Symphony 终端 WS 到集群 Pod 上执行 grep，与 client_new RequestTypeEnum.backend_log_query 对齐
BACKEND_LOG_QUERY_REQUEST_TYPE = 11
# POS 日志拉取下载分流（方案B）：服务端拉取链路拿到一次性下载地址后旁路派发 Agent 下载，
# 产物落 AI 任务工作区 evidence 目录，与 client_new RequestTypeEnum.pos_pull_download 对齐
POS_PULL_DOWNLOAD_REQUEST_TYPE = 12


def register_grid_capability(agent_code: str, hostname: str = "") -> None:
    """登记 Agent 的生产查询执行节点能力（收到 grid_register 时调用）。

    :param agent_code: Agent 编码
    :param hostname: 客户端上报的主机名（用于查询结果展示「本次由哪台节点执行」）
    """
    if not agent_code:
        return
    grid_capable_agents[agent_code] = str(hostname or "")


def unregister_grid_capability(agent_code: str) -> None:
    """移除 Agent 的执行节点能力登记（连接退出时调用）。

    必须幂等且不抛异常：本函数在 WebSocket 端点的 finally 清理链上游执行，
    一旦抛出会中断后续的 manager.disconnect 与在线状态回写，导致 agents 残留死连接、
    DB 状态停在在线（线上曾因 set 的 discard 被误用于 dict 而报 AttributeError）。
    """
    if not agent_code:
        return
    try:
        grid_capable_agents.pop(agent_code, None)
    except Exception as exc:
        # 兜底：理论上 pop 不会失败，这里只做防御，绝不能影响断连清理
        logger.warning(f"移除执行节点能力登记失败（不阻断断连清理）: agent={agent_code} error={exc}")


def _sanitize_log_value(value, *, key: str | None = None):
    normalized_key = str(key or "").lower()
    if normalized_key in {"imagebase64", "image_base64"}:
        return f"<base64 len={len(str(value or ''))}>"
    if normalized_key == "data" and isinstance(value, str):
        return f"<chunk len={len(value)}>"
    if isinstance(value, dict):
        return {k: _sanitize_log_value(v, key=k) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_log_value(item) for item in value]
    if isinstance(value, str) and len(value) > 240:
        return f"<str len={len(value)}>"
    return value


def _summarize_message(message: dict | None) -> str:
    return json.dumps(_sanitize_log_value(message or {}), ensure_ascii=False)


async def send_message(
    agent_code: str,
    message: dict,
    request_id: str = None,
    timeout_seconds: int | float | None = None,
):
    request_message = dict(message or {})
    logger.info(f"agent_code: {agent_code}")
    request_type = request_message.get("requestType")
    logger.info(f"转发类型: {request_type}")
    # 如果没有提供request_id，则生成一个唯一的标识符
    if not request_id:
        request_id = str(uuid.uuid4())
    request_message["request_id"] = request_id

    if agent_code not in agents:
        response = handle_response(
            (
                AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value,
                None,
                f"【{agent_code}】Agent not connected，request_id：{request_id}",
            )
        )
        return response

    agent_loop = agent_loops.get(agent_code)
    if not agent_loop or agent_loop.is_closed():
        response = handle_response(
            (
                AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value,
                None,
                f"【{agent_code}】Agent loop not available，request_id：{request_id}",
            )
        )
        return response

    current_loop = asyncio.get_running_loop()
    if agent_loop is current_loop:
        return await _send_message_on_agent_loop(agent_code, request_message, request_id, timeout_seconds)
    concurrent_future = asyncio.run_coroutine_threadsafe(
        _send_message_on_agent_loop(agent_code, request_message, request_id, timeout_seconds),
        agent_loop,
    )
    return await asyncio.wrap_future(concurrent_future)


async def _send_message_on_agent_loop(
    agent_code: str,
    message: dict,
    request_id: str,
    timeout_seconds: int | float | None = None,
):
    request_type = message.get("requestType")
    if agent_code in agents:
        # 创建一个Future对象来代表异步操作的结果
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        request_started_at = time.monotonic()

        # 将Future对象存储在字典中，以便稍后设置其结果
        response_futures[request_id]["future"] = future
        response_futures[request_id]["loop"] = loop
        response_futures[request_id]["agent_code"] = agent_code
        response_futures[request_id]["session_id"] = agent_sessions.get(agent_code, "")

        # 发送消息到WebSocket，并包含request_id以便客户端能够识别是哪个请求的响应
        compress_data = compress_dict_to_str(message)
        request_chunks = [compress_data[i : i + CHUNK_SIZE] for i in range(0, len(compress_data), CHUNK_SIZE)]
        total = len(request_chunks) or 1
        logger.info(
            f"发送 AI 分析请求到 Agent | agent_code={agent_code}, request_id={request_id}, "
            f"request_type={request_type}, payload_size={len(compress_data)}, chunk_count={total}, "
            f"timeout_seconds={timeout_seconds}"
        )
        try:
            for idx, chunk in enumerate(request_chunks):
                message_data = {
                    "type": "request_chunk",
                    "index": idx,
                    "total": total,
                    "request_id": request_id,
                    "data": chunk,
                    "finished": (idx == total - 1),
                    "binary": False,
                    "meta": {},
                }
                await agents[agent_code].send_text(json.dumps(message_data))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                f"Agent 请求发送失败，request_id={request_id}, agent_code={agent_code}, "
                f"request_type={request_type}, error={exc}"
            )
            if future and not future.done():
                future.cancel()
            if response_futures.get(request_id, {}).get("future") is future:
                response_futures.pop(request_id, None)
            return handle_response((AgentResponseEnum.UNKNOWN_EXCEPTION.value, None, "Agent 请求发送失败"))

        # 等待Future对象的结果（即WebSocket客户端的响应）
        try:
            request_timeout = 120.0
            if timeout_seconds not in (None, ""):
                try:
                    request_timeout = max(float(timeout_seconds), 1.0)
                except Exception:
                    request_timeout = 120.0
            response_data = await asyncio.wait_for(future, timeout=request_timeout)
            elapsed_sec = round(time.monotonic() - request_started_at, 3)
            logger.info(f"response={_summarize_message(response_data)}")
            logger.info(
                f"Agent 请求完成 | agent_code={agent_code}, request_id={request_id}, "
                f"request_type={request_type}, elapsed_sec={elapsed_sec}, timeout_sec={request_timeout}"
            )
            response = {}
            if response_data.get("Error", None):
                return handle_response(
                    (
                        AgentResponseEnum.UNKNOWN_EXCEPTION.value,
                        response_data,
                        f"客户端中发生异常：{response_data.get('Error')}",
                    )
                )

            if response_data.get("request_type") == TstepTypeEnum.http.value:
                response = AgentResponse(response_data)
            elif response_data.get("request_type") == TstepTypeEnum.websocket.value:
                response = AgentResponseWebSocket(response_data)
                # logger.info(f"ws响应数据：{response}")
            elif response_data.get("request_type") == BACKEND_LOG_QUERY_REQUEST_TYPE:
                # 探查专属契约：probedApps/skippedApps/apps 等业务字段不在
                # AgentResponseWebUI 中，用 WebUI 装配会静默丢成空壳
                #（2026-11-05 线上实锤"Agent 响应为空或结构异常"根因之一）
                response = AgentResponseBackendLog(**response_data)
            elif response_data.get("request_type") in (
                TstepTypeEnum.webui.value,
                TstepTypeEnum.desktopui.value,
                TstepTypeEnum.ai_analysis.value,
                FILE_RESOURCE_REQUEST_TYPE,
                CLIENT_LOG_REQUEST_TYPE,
                UNIDATA_GRID_REQUEST_TYPE,
                POS_PULL_DOWNLOAD_REQUEST_TYPE,
            ):
                response = AgentResponseWebUI(**response_data)
            else:
                return handle_response(
                    (
                        AgentResponseEnum.UNKNOWN_EXCEPTION.value,
                        response_data,
                        f"响应数据类型【{response_data.get('request_type')}】不支持",
                    )
                )

            # 200 仅表示 Agent 网关已完成传输；业务执行失败时透传内层错误，
            # 避免统一的“操作成功”覆盖 Worker 的真实失败原因。
            response_message = "操作成功"
            if isinstance(response, AgentResponseWebUI) and not response.success:
                response_message = response.error_message or response.message or "Agent 执行失败"
            elif isinstance(response, AgentResponseBackendLog) and not response.success:
                # 探查契约没有 error_message 字段（失败原因在 skippedApps/message 里）
                response_message = response.message or response.error or "Agent 执行失败"
            response = handle_response((AgentResponseEnum.SUCCESS.value, response, response_message))
            return response
        except asyncio.CancelledError:
            # 连接级清理（断连/心跳杀连接/会话接管）取消等待 Future 时才会走到这里：
            # 用户取消任务走 cancel_task 消息通道，不取消该 Future。
            # 返回 5009 让工单侧进入 pending_recovery 等待 Agent 补交结果，
            # 而不是像 418 那样被当成终态失败丢弃迟到结果（INC00009930 根因）。
            elapsed_sec = round(time.monotonic() - request_started_at, 3)
            logger.error(
                f"Agent 请求等待被取消（连接中断），request_id={request_id}, agent_code={agent_code}, "
                f"request_type={request_type}, elapsed_sec={elapsed_sec}, timeout_sec={request_timeout}"
            )
            response = handle_response(
                (
                    AgentResponseEnum.AGENT_CONNECTION_LOST.value,
                    None,
                    f"Agent[{agent_code}] 连接中断，请求等待被取消，等待 Agent 补交结果恢复，request_id={request_id}",
                )
            )
            return response
        except (TimeoutError, asyncio.TimeoutError) as e:
            # Python 3.10 下 asyncio.wait_for 抛出的是 asyncio.TimeoutError，
            # 与内置 TimeoutError 直到 3.11 才合并，必须显式一并捕获，
            # 否则真超时会掉进 except Exception 产生空元组错误消息。
            elapsed_sec = round(time.monotonic() - request_started_at, 3)
            logger.error(
                f"websocket请求超时{e}，request_id：{request_id}, agent_code={agent_code}, "
                f"request_type={request_type}, elapsed_sec={elapsed_sec}, timeout_sec={request_timeout}, "
                f"payload_size={len(compress_data)}, chunk_count={total}"
            )
            if request_type == TstepTypeEnum.http.value:
                response = handle_response(
                    (AgentResponseEnum.OPERATION_TIMEOUT.value, None, f"wobsocket请求超时{e}，request_id：{request_id}")
                )
                return response
            elif request_type == TstepTypeEnum.websocket.value:
                response = handle_response(
                    (AgentResponseEnum.OPERATION_TIMEOUT.value, None, f"wobsocket请求超时{e}，request_id：{request_id}")
                )
                return response
            elif request_type in (
                TstepTypeEnum.webui.value,
                TstepTypeEnum.desktopui.value,
                TstepTypeEnum.ai_analysis.value,
                FILE_RESOURCE_REQUEST_TYPE,
                CLIENT_LOG_REQUEST_TYPE,
                UNIDATA_GRID_REQUEST_TYPE,
                POS_PULL_DOWNLOAD_REQUEST_TYPE,
            ):
                response = handle_response(
                    (AgentResponseEnum.OPERATION_TIMEOUT.value, None, f"wobsocket请求超时{e}，request_id：{request_id}")
                )
                return response
            else:
                # 未知请求类型兜底：保证超时路径始终返回结构化响应而非落到 except Exception。
                response = handle_response(
                    (AgentResponseEnum.OPERATION_TIMEOUT.value, None, f"wobsocket请求超时{e}，request_id：{request_id}")
                )
                return response
        except Exception as e:
            elapsed_sec = round(time.monotonic() - request_started_at, 3)
            # str(e.args) 对空参数异常会渲染成 "()"，排查时无法定位；无参数时回退类型名。
            error_detail = str(e.args) if e.args else type(e).__name__
            logger.error(
                f"Agent 请求异常，request_id={request_id}, agent_code={agent_code}, request_type={request_type}, "
                f"elapsed_sec={elapsed_sec}, payload_size={len(compress_data)}, chunk_count={total}, "
                f"error={error_detail}"
            )
            response = handle_response((AgentResponseEnum.UNKNOWN_EXCEPTION.value, None, error_detail))
            return response
        finally:
            if future and not future.done():
                future.cancel()
            if response_futures.get(request_id, {}).get("future") is future:
                response_futures.pop(request_id, None)
    response = handle_response(
        (
            AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value,
            None,
            f"【{agent_code}】Agent not connected，request_id：{request_id}",
        )
    )
    return response


class Request:
    def __init__(self, message: dict, request_id: str = None):
        self.message = message
        self.request_id = request_id

    @property
    def url(self):
        return self.message.get("url").get("url")


class URL:
    def __init__(self, message: dict, request_id: str = None):
        self.message = message
        self.request_id = request_id


class AgentResponse(httpx.Response):
    def __init__(self, message: dict, request_id: str = None):
        self.message = message
        self.request_id = request_id

    @property
    def status_code(self):
        return self.message.get("status_code")

    @property
    def elapsed(self) -> datetime.timedelta | None:
        # 正则表达式匹配字符串，提取天数、小时、分钟、秒和微秒（可选）
        s = self.message.get("elapsed", None)
        if s is None:
            return None
        pattern = re.compile(r"(?:(\d+) days, )?(\d+):(\d+):(\d+)(?:\.(\d+))?")
        match = pattern.match(s)
        if not match:
            raise ValueError("Invalid timedelta string format")

        # 提取匹配到的组（如果存在的话）
        days, hours, minutes, seconds, microseconds = match.groups()

        # 将提取到的字符串转换为整数（如果存在的话），否则为0
        days = int(days) if days else 0
        hours = int(hours) if hours else 0
        minutes = int(minutes) if minutes else 0
        seconds = int(seconds) if seconds else 0
        microseconds = int(microseconds) if microseconds else 0

        # 根据提取到的信息创建timedelta对象
        return datetime.timedelta(
            days=days, hours=hours, minutes=minutes, seconds=seconds, microseconds=microseconds * 1000
        )  # 注意：将毫秒转换回微秒

    @property
    def request(self) -> Request:
        return Request(self.message, self.request_id)

    @property
    def headers(self) -> dict:
        return self.message.get("headers")

    @property
    def http_version(self) -> str:
        return self.message.get("http_version")

    @property
    def reason_phrase(self) -> str:
        return self.message.get("reason_phrase")

    @property
    def url(self):
        return self.message.get("url")

    @property
    def content(self) -> bytes:
        return self.message.get("content").encode("utf-8")

    @property
    def text(self) -> str:
        return self.message.get("text")

    @property
    def encoding(self) -> str | None:
        return self.message.get("encoding")

    @property
    def charset_encoding(self) -> str | None:
        return self.message.get("charset_encoding")

    @property
    def is_informational(self) -> bool:
        return self.message.get("is_informational")

    @property
    def is_success(self) -> bool:
        return self.message.get("is_success")

    @property
    def is_redirect(self) -> bool:
        return self.message.get("is_redirect")

    @property
    def is_client_error(self) -> bool:
        return self.message.get("is_client_error")

    @property
    def is_server_error(self) -> bool:
        return self.message.get("is_server_error")

    @property
    def is_error(self) -> bool:
        return self.message.get("is_error")

    @property
    def has_redirect_location(self) -> bool:
        return self.message.get("has_redirect_location")

    @property
    def cookies(self):
        return self.message.get("cookies")

    @property
    def links(self) -> dict[str | None, dict[str, str]]:
        return self.message.get("links")

    @property
    def num_bytes_downloaded(self) -> int:
        return self.message.get("num_bytes_downloaded")

    def json(self):
        return json.loads(self.text)


class AgentResponseWebSocket(WebSocketClientProtocol):
    def __init__(self, message: dict, request_id: str = None, **kwargs: Any):
        super().__init__(**kwargs)
        self.message = message
        self.request_id = request_id

    @property
    def websocket_data(self):
        return self.message.get("ws_res_data")

    @property
    def response_headers(self):
        return json.loads(self.message.get("response_headers"))


class AgentResponseWebUI(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
        arbitrary_types_allowed=True,
    )

    request_type: int | None = None
    command: str | None = None
    status: str | None = None
    success: bool = True
    message: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    worker_exit_code: int | None = None
    diagnostics: list[dict[str, Any]] | None = None
    recording_id: int | str | None = None
    result: dict[str, Any] | None = None
    data: dict[str, Any] | None = None
    # Worker 执行过程消耗的 Token 用量（含多回合累加结果），
    # 由 AI 分析 Agent 客户端回传，服务端据此入库统计。
    token_usage: dict[str, Any] | None = None
    # Worker 逐轮 LLM 请求明细（二期审计）：Codex turn.completed 逐轮
    # input/output tokens 列表，服务端落 ticket_ai_call_record（llm_turn 行）。
    # Claude 无逐轮事件为空/缺省；列表为空时客户端不下发该键。
    llm_turns: list[dict[str, Any]] | None = None
    # 候选代码仓库刷新摘要（AI 分析）：Agent 每仓回传 appCode/分支/提交/状态/
    # fetchStatus（fresh=本次已从远端刷新/stale=使用本地引用）等，服务端落
    # 执行审计响应侧；无候选记录时缺省不下发。⚠️ 不声明该字段 Pydantic 会
    # 静默丢弃（AgentResponseBackendLog 同款教训）。
    candidate_repo_summary: list[dict[str, Any]] | None = None
    # 结果来源标记：Agent 命中本地工作区历史 result.json 直接回传时为 True。
    # 服务端据此把本次记为"复用缓存结果"，不把恢复出的历史 token 计入本次统计。
    cache_hit: bool = False
    # POS 主仓 ref 解析摘要（AI 分析）：Agent 回传本次实际使用的分支/tag 与来源
    # （resolvedBranchName/resolvedRefType/resolvedRefSource/resolvedRefNote），
    # 服务端落任务表 resolved_* 三列供任务历史展示。解析未执行到回写点时缺省不下发。
    # ⚠️ 不声明该字段 Pydantic 会静默丢弃（candidate_repo_summary 同款教训）。
    repo_resolution: dict[str, Any] | None = None


class AgentResponseBackendLog(BaseModel):
    """后端日志探查（requestType=11）响应契约。

    ⚠️ 不能复用 AgentResponseWebUI：探查的业务字段（probedApps/skippedApps/apps/
    totalLines 等）不在其中，pydantic 默认忽略额外键会**静默丢弃**，探查服务端
    拿到空壳后报"Agent 响应为空或结构异常"（2026-11-05 线上实锤：Cookie 过期时
    Agent 返回的结构化 skippedApps 原因被吞）。本模型按 Agent 端 ProbeResult/
    list_files 的实际返回形态定义（to_camel 别名），HandleResponse.response 联合
    类型中必须排在 AgentResponseWebUI 之前——否则探查载荷会先被 AgentResponseWebUI
    （全字段可选）吃掉、业务键被丢。
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )

    request_type: int | None = None
    request_id: str | None = None
    # 顶层成败：handle_request 异常兜底只有 success/message；正常执行 success=ok 语义
    success: bool = True
    ok: bool | None = None
    action: str | None = None
    message: str | None = None
    error: str | None = None
    error_code: str | None = None
    # locate 参与图谱（probedApps: app/name/pods/hitFiles/hitPolicy/earlyStop/dirs/endReason）
    probed_apps: list[dict[str, Any]] | None = None
    # locate/fetch/list-files 通用的跳过原因（app/reason——凭证过期等会写在这里，
    # 必须透传到页面，不能因模型转换丢失）
    skipped_apps: list[dict[str, Any]] | None = None
    # fetch 结果
    pods: list[dict[str, Any]] | None = None
    total_lines: int | None = None
    total_bytes: int | None = None
    truncated: bool | None = None
    cache_hit: bool | None = None
    elapsed_ms: int | None = None
    # 命令执行轨迹（2026-11-17 命令可见性）：[{pod, command, endReason}]，
    # Agent 端 exec_in_pod 实际下发的终端命令全文，随结果回传落库/页面展示
    commands: list[dict[str, Any]] | None = None
    # list-apps 应用清单 / list-files 文件清单（files: [{name,sizeBytes,large}]）
    apps: list[dict[str, Any]] | None = None


class HandleResponse(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, arbitrary_types_allowed=True)
    status_code: int = 200
    response: AgentResponse | AgentResponseWebSocket | AgentResponseBackendLog | AgentResponseWebUI | dict | None = None
    message: str = None

    @field_validator("response", mode="before")
    @classmethod
    def _dispatch_response_model(cls, v: Any) -> Any:
        """按 request_type 精确分派响应模型（联合类型顺序分派不可靠）。

        联合类型按声明顺序尝试：AgentResponseBackendLog 与 AgentResponseWebUI 均
        全字段可选，探查载荷会被 WebUI 吃掉丢业务字段、客户端日志载荷（requestType=9）
        又会被探查模型抢先——两者都曾线上实锤。改为显式按 request_type 分派：
        - 11 → AgentResponseBackendLog（探查专属契约）；
        - 其余 dict → AgentResponseWebUI 路径（webui/desktopui/ai/7/9/10 等共享）；
        - 非 dict（AgentResponse/WebSocket 模型、None）原样放行。
        ⚠️ validator 必须直接返回目标模型实例：仅放行 dict 的话，pydantic 仍会按
        联合类型声明顺序重试，BackendLog（声明在前）会抢走所有 dict 载荷。
        ⚠️ 键名双兼容：同进程直发载荷是 snake_case（request_type），跨进程 HTTP/
        Redis 序列化信封是 camelCase（requestType，jsonable_encoder by_alias）。
        """
        if isinstance(v, dict):
            request_type = v.get("request_type", v.get("requestType"))
            if request_type == 11:
                return AgentResponseBackendLog(**v)
            return AgentResponseWebUI(**v)
        return v

    @classmethod
    def validate_transport_payload(cls, payload: str | bytes | bytearray | dict[str, Any]) -> "HandleResponse":
        """
        校验通过 HTTP/Redis 传输后的 Agent 响应负载。
        :param payload: 原始 JSON 字符串、字节数组或已解析字典
        :return: 反序列化后的响应模型
        """
        normalized_payload: dict[str, Any] | Any = payload
        if isinstance(normalized_payload, (bytes, bytearray)):
            normalized_payload = normalized_payload.decode("utf-8")
        if isinstance(normalized_payload, str):
            normalized_payload = json.loads(normalized_payload)
        return cls.model_validate(normalized_payload)


def handle_response(args: tuple) -> HandleResponse:
    res_data = {
        "statusCode": args[0],
        "response": args[1],
        "message": args[2],
    }
    res_data = HandleResponse(**res_data)
    return res_data
