import asyncio
import copy
import json
import socket
import time
import traceback
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import Enum
from typing import Any

import httpx
import websockets
from httpx import HTTPError
from loguru import logger
from services.agent_file_service import (
    FILE_RESOURCE_REQUEST_TYPE,
    AgentFileService,
)
from services.agent_log_service import AgentLogService
from services.backend_log_query_service import BackendLogQueryService
from services.desktop_test_service import DesktopTestService
from services.git_ref_probe_service import GitRefProbeService
from services.host_manage_service import HostManageService
from services.pos_pull_download_service import PosPullDownloadService
from services.ticket_ai_analysis_service import TicketAiAnalysisService
from services.unidata_grid_service import UnidataGridService
from services.web_test_service import WebTestService
from utils.common import compress_dict_to_str, decompress_str_to_dict, get_client_root_dir
from websockets.exceptions import InvalidStatus
from websockets.protocol import State

from version import __version__

# websocket发送数据分片大小
DEFAULT_MESSAGE_SIZE = 5 * 1024
MAX_MESSAGE_SIZE = DEFAULT_MESSAGE_SIZE
EVENT_CHUNK_TYPE = "event_chunk"
# 心跳间隔（秒）
HEARTBEAT_INTERVAL = 30
# 心跳看门狗静默阈值（秒）：服务端每 HEARTBEAT_INTERVAL 秒发一次 ping，正常链路下
# 至少每 30 秒能收到一条消息。超过阈值仍未收到任何消息，说明连接已静默死亡
# （机器睡眠、网络中断等半开场景）：此时 recv 不会抛异常、界面仍显示运行中，
# 必须主动断开并走既有重连链路自愈，而不是等 TCP 重传超时（可达十几分钟以上）。
HEARTBEAT_WATCHDOG_SILENCE_SECONDS = 90
# 看门狗检查间隔（秒）
HEARTBEAT_WATCHDOG_CHECK_INTERVAL_SECONDS = 15

# Agent 文件资源服务独立于普通 request/response/event，控制面仍返回小 JSON。
AGENT_FILE_SERVICE = AgentFileService()

request_all_chunk = defaultdict(str)

# AI 分析任务取消标记表：服务端发送 cancel_task 消息后按 taskId 注册，
# Worker 执行前后检查点感知到标记即放弃继续执行。任务结束后移除标记。
AI_TASK_CANCEL_FLAGS: set[int] = set()
# 取消标记表的线程锁（handle_message_chunk 与 cancel 消息处理在不同协程）。
_ai_task_cancel_flags_lock = asyncio.Lock()

# 断连待补交清单文件：与 agent_config.json 同目录（应用根 storage/data），进程重启后仍可补交。
# 结构：{"<request_id>": {"payload": "<压缩后完整响应>", "queuedAt": "<ISO时间>", "retryCount": 0}}
PENDING_RESPONSE_FILE = get_client_root_dir() / "storage" / "data" / "pending_response_deliveries.json"
# 单次补交最多处理的条数，避免一次占用连接过久。
PENDING_DELIVERY_BATCH_SIZE = 10
# 清单文件最大条数，超出时丢弃最旧的记录（理论上极少达到）。
PENDING_DELIVERY_MAX_ENTRIES = 200
# 待补交记录滞留上限（小时）：补交/补发失败后记录保留并随重连继续重试，
# 超过该时长才按过期清除（防永久滞留；结果本体仍由 Agent 工作区 result.json 承载）。
PENDING_DELIVERY_STALE_HOURS = 24


def _record_stale_hours(record: dict[str, Any]) -> float:
    """
    计算待补交记录的滞留时长（小时），以入队时间为起点。

    入队时间缺失或非法时返回 0（视为不滞留，交由后续轮次继续补交）。
    :param record: 待补交记录字典
    :return: 滞留小时数
    """
    queued_at_text = str(record.get("queuedAt") or "")
    if not queued_at_text:
        return 0.0
    try:
        queued_at = datetime.fromisoformat(queued_at_text)
    except Exception:
        return 0.0
    return max((datetime.now() - queued_at).total_seconds() / 3600, 0.0)


def _is_websocket_open(websocket) -> bool:
    if websocket is None:
        return False

    closed = getattr(websocket, "closed", None)
    if closed is not None:
        return not closed

    state = getattr(websocket, "state", None)
    if state is None:
        return True

    return state == State.OPEN or getattr(state, "name", None) == "OPEN"


def _get_websocket_response_headers(websocket) -> dict:
    response_headers = getattr(websocket, "response_headers", None)
    if response_headers is not None:
        return dict(response_headers)

    response = getattr(websocket, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        return dict(headers)

    return {}


def _get_websocket_close_info(websocket) -> tuple[Any, Any]:
    """
    提取 WebSocket 关闭状态与原因。
    :param websocket: WebSocket 对象
    :return: (close_code, close_reason)
    """
    if websocket is None:
        return None, None
    return getattr(websocket, "close_code", None), getattr(websocket, "close_reason", None)


def clamp_message_size(value: Any) -> int:
    try:
        size = int(value)
    except Exception:
        size = DEFAULT_MESSAGE_SIZE
    return max(1024, size)


def _split_payload(payload: str, chunk_size: int) -> list[str]:
    safe_chunk_size = clamp_message_size(chunk_size)
    if not payload:
        return [""]
    return [payload[i : i + safe_chunk_size] for i in range(0, len(payload), safe_chunk_size)]


def _safe_request_log_payload(message_data_dict: dict[str, Any]) -> str:
    """生成脱敏请求日志，避免资源分片 Base64 内容与探查凭证 Cookie 进入日志。

    ⚠️ 必须在深拷贝上脱敏：浅拷贝下直接改 payload 内嵌 dict 会污染原请求
    （实测事故：runtime.credential 被改成占位串后下发执行器，探查全量
    'str' object has no attribute 'get' 崩溃）。
    """
    if not isinstance(message_data_dict, dict):
        return json.dumps(message_data_dict, ensure_ascii=True)
    payload = copy.deepcopy(message_data_dict)
    command = str(payload.get("command") or "").strip()
    if command == "file_chunk" or payload.get("requestType") == FILE_RESOURCE_REQUEST_TYPE:
        if "data" in payload:
            encoded = payload["data"]
            payload["data"] = f"<redacted:{len(encoded) if isinstance(encoded, str) else 0}>"
        for key in ("content", "fileContent", "file_content"):
            if key in payload:
                payload[key] = "<redacted>"
    # 后端日志探查（requestType=11）：runtime.credential 是随任务临时下发的登录态，绝不进日志
    runtime = payload.get("runtime")
    if isinstance(runtime, dict) and runtime.get("credential"):
        runtime["credential"] = "<redacted:credential>"
    return json.dumps(payload, ensure_ascii=True)


class RequestByInput:
    def __init__(self):
        pass

    @classmethod
    async def forward_by_rules(
        cls,
        message_data_dict: dict,
        http_client: httpx.AsyncClient,
        event_sender: Callable[[dict], Awaitable[None]] | None = None,
    ) -> (dict, bool):
        """根据入参转发请求"""
        logger.info(f"请求数据：{_safe_request_log_payload(message_data_dict)}")
        client_status = True

        request_type = message_data_dict.pop("requestType", None)
        request_id = message_data_dict.pop("request_id", None)
        res_data = {}
        if request_type == FILE_RESOURCE_REQUEST_TYPE or message_data_dict.get("command") in {
            "file_publish_begin",
            "file_chunk",
            "file_publish_commit",
            "file_stat",
            "file_cleanup",
        }:
            resource_request = dict(message_data_dict)
            resource_request["requestType"] = FILE_RESOURCE_REQUEST_TYPE
            res_data = await AGENT_FILE_SERVICE.handle_command_async(resource_request)
            res_data["request_id"] = request_id
            res_data["request_type"] = FILE_RESOURCE_REQUEST_TYPE
            return res_data, client_status
        if request_type == RequestTypeEnum.http.value:
            try:
                res_response = await http_client.request(**message_data_dict)
                res_data = cls.serialize_response(res_response)
            except HTTPError as e:
                logger.error(e)
                res_data["Error"] = f"HTTPError：【{type(e).__name__}】{e}"
                # client_status = False
            except Exception as e:
                logger.error(e)
                res_data["Error"] = "".join(traceback.format_exception(e))
                # client_status = False
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.websocket.value:
            try:
                ws_res_data, response_headers = await cls.websocket_agent(
                    message_data_dict
                )
                res_data = {
                    "ws_res_data": ws_res_data,
                    "response_headers": response_headers,
                }
                logger.info(f"ws响应数据：{res_data},ws响应headers:{response_headers}")
            except InvalidStatus as e:
                logger.error(e.args)
                res_data["Error"] = "".join(traceback.format_exception(e))
                # client_status = False
            except Exception as e:
                logger.error(e.args)
                res_data["Error"] = "".join(traceback.format_exception(e))
                # client_status = False
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.webui.value:
            try:
                res_data = await WebTestService.handle_request(message_data_dict, event_sender)
            except Exception as e:
                logger.exception(e)
                res_data = {"Error": "".join(traceback.format_exception(e))}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.desktopui.value:
            try:
                res_data = await DesktopTestService.handle_request(message_data_dict, event_sender)
            except Exception as e:
                logger.exception(e)
                res_data = {"Error": "".join(traceback.format_exception(e))}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.ai_analysis.value:
            try:
                res_data = await TicketAiAnalysisService.handle_request(message_data_dict, event_sender)
            except Exception as e:
                logger.exception(e)
                # AI 分析异常也必须遵循结构化失败契约，避免服务端只能看到顶层 Error
                # 或返回码，进而无法记录真实异常和稳定错误码。
                failure_message = str(e) or type(e).__name__
                res_data = {
                    "success": False,
                    "status": "failed",
                    "message": failure_message,
                    "error_code": "AI_AGENT_EXECUTION_ERROR",
                    "error_message": failure_message,
                }
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.hosts_manage.value:
            # Host 管理：list=返回本机 hosts 原始文本；apply=本机增量合并写入（见 host_manage_service）
            try:
                res_data = await HostManageService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"Host 管理执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.client_log.value:
            # 运行日志只读查看：log_files=清单 / log_read=增量 / log_search=关键字扫描（见 agent_log_service）
            try:
                res_data = await AgentLogService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"日志查看执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.unidata_grid.value:
            # 生产查询执行节点：代执行大数据网关请求（鉴权头服务端下发、仅内存使用，见 unidata_grid_service）
            try:
                res_data = await UnidataGridService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"执行节点执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.backend_log_query.value:
            # 后端应用日志探查：按 tid 到后端应用容器内 grep 日志（locate/fetch/list-apps）；
            # 运行时配置（含凭证 Cookie）随请求临时下发仅内存使用，见 backend_log_query_service
            try:
                res_data = await BackendLogQueryService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"后端日志探查执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.pos_pull_download.value:
            # POS 日志拉取下载分流（方案B）：下载服务端 POS 拉取压缩包（一次性 URL）
            # 落 AI 任务工作区 evidence 目录，供 AI 本地检索；不阻塞主链路，见
            # services/pos_pull_download_service
            try:
                res_data = await PosPullDownloadService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"POS拉取下载执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        elif request_type == RequestTypeEnum.git_ref_probe.value:
            # Git ref 探测（二期方案B）：只读 ls-remote 指定仓库的远端分支/tag，
            # 服务端用于映射分支自动回填与版本中心沉淀；匹配规则收敛在服务端，见
            # services/git_ref_probe_service
            try:
                res_data = await GitRefProbeService.handle_request(message_data_dict)
            except Exception as e:
                logger.exception(e)
                res_data = {"success": False, "message": f"Git ref 探测执行异常：{e}"}
            res_data["request_id"] = request_id
            res_data["request_type"] = request_type
            return res_data, client_status
        else:
            res_data = {
                "request_id": request_id,
                "request_type": request_type,
                "message": f"请求类型错误:{get_enum_name(RequestTypeEnum, request_type)}",
            }
            return res_data, client_status

    @classmethod
    async def websocket_agent(cls, req_data: dict):
        uri = req_data["url"]
        logger.info(f"ws请求地址:{uri}")
        ws_req_data = req_data.get("data")
        logger.info(f"ws请求入参:{ws_req_data}")
        recv_num = req_data.get("recv_num")
        logger.info(f"ws接收数据条数:{recv_num}")
        try:
            async with websockets.connect(uri) as websocket:
                await websocket.send(ws_req_data)
                res_data = []
                for i in range(recv_num):
                    response = await websocket.recv()
                    res_data.append(response)
                logger.info(f"响应数据{res_data}")
                response_headers = json.dumps(_get_websocket_response_headers(websocket))
                return res_data, response_headers
        except ConnectionError as e:
            logger.error(e)
            return json.dumps({"message": f"ConnectionError:{e}"}), None

    @classmethod
    def serialize_response(cls, response: httpx.Response):
        """httpx.Response对象转字典"""
        response_property = {
            "elapsed": cls.timedelta_to_str(response.elapsed),
            "status_code": response.status_code,
            "headers": dict(response.headers),
            "cookies": dict(response.cookies),
            "text": response.text,
            # "json": json_data,
            "content": response.content.decode("utf-8"),
            "url": cls.serialize_url(response.url),
            "request": cls.serialize_request(response.request),
            "http_version": response.http_version,
            "reason_phrase": response.reason_phrase,
            "encoding": response.encoding,
            "charset_encoding": response.charset_encoding,
            "is_informational": response.is_informational,
            "is_success": response.is_success,
            "is_redirect": response.is_redirect,
            "is_client_error": response.is_client_error,
            "is_server_error": response.is_server_error,
            "is_error": response.is_error,
            "has_redirect_location": response.has_redirect_location,
            "links": dict(response.links),
            "num_bytes_downloaded": response.num_bytes_downloaded,
        }
        return response_property

    @classmethod
    def serialize_url(cls, url: httpx.URL):
        """httpx.URL对象转字典"""
        url_property = {
            "host": url.host,
            "path": url.path,
            "scheme": url.scheme,
            "query": url.query.decode("utf-8"),
            "fragment": url.fragment,
        }
        return url_property

    @classmethod
    def serialize_request(cls, request: httpx.Request):
        """httpx.Request对象转字典"""
        request_property = {
            "url": cls.serialize_url(request.url),
            "method": request.method,
            # "headers": request.headers
        }
        return request_property

    @classmethod
    def timedelta_to_str(cls, delta):
        """timedelta转字符串"""
        days = delta.days
        hours, remainder = divmod(delta.seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        microseconds = delta.microseconds // 1000  # 将微秒转换为毫秒（可选）
        return f"{days} days, {hours}:{minutes}:{seconds}.{microseconds}"


class WebSocketClient:
    def __init__(
        self,
        uri,
        before_request_call=None,
        after_request_call=None,
        status_callback: Callable[[str, str], None] | None = None,
    ):
        self.uri = uri or ""
        self.agent_code = self.uri.split("/")[-1]
        self.retry_num = 0
        self.max_retry_num = 0
        self.retry = False
        self.interval_time = 5
        # 永续重连开关：窗口内重试次数用尽后，是否降级为低频重连直到手动停止。
        self.retry_forever = False
        self.retry_forever_interval = 300
        self.running = False
        self.websocket = None
        self.status = False
        self.loop = None
        self.websocket_client_thread = None
        self.manual_stop = False
        # 心跳看门狗状态：最后一次收到服务端消息的单调时间戳与看门狗任务句柄
        self._last_received_at = 0.0
        self._watchdog_task: asyncio.Task | None = None
        # 独立周期心跳任务句柄：不依赖服务端 ping，防 server→client 单向断时
        # 客户端沉默导致服务端误判离线（pong 是被动响应，单向断时永远不会触发）
        self._proactive_heartbeat_task: asyncio.Task | None = None

        self.before_request_call = before_request_call
        self.after_request_call = after_request_call
        self.status_callback = status_callback

    async def connect(
        self,
        uri=None,
        retry_num=None,
        retry=None,
        interval_time=None,
        retry_forever=None,
        retry_forever_interval=None,
        is_retry=False,
    ):
        if not is_retry:
            self.retry_num = 0
            self.manual_stop = False
        self.uri = uri or self.uri
        self.agent_code = self.uri.split("/")[-1] if self.uri else ""
        self.max_retry_num = retry_num if retry_num is not None else self.max_retry_num
        self.retry = retry if retry is not None else self.retry
        self.interval_time = (
            interval_time if interval_time is not None else self.interval_time
        )
        self.retry_forever = bool(retry_forever) if retry_forever is not None else self.retry_forever
        self.retry_forever_interval = (
            retry_forever_interval
            if retry_forever_interval is not None
            else self.retry_forever_interval
        )
        self.running = True
        self.status = True
        try:
            self.websocket = await websockets.connect(self.uri, max_size=None)
            logger.info(f"服务链接成功：{self.uri}")
            self._notify_status("connected", f"服务连接成功：{self.uri}")
            # 连接建立即重置收信时间并启动看门狗，静默死链可在阈值内被发现
            self._last_received_at = time.monotonic()
            self._start_watchdog()
            # 启动独立周期心跳：无论是否收到服务端 ping 都主动上报存活，
            # 保证 server→client 单向断（pong 永远不会被动触发）时服务端仍能收到消息
            self._start_proactive_heartbeat()
            # 上报执行节点能力：服务端只把生产查询派发给注册过能力的客户端，
            # 旧版本客户端不上报、永不被选中（服务端重启后随重连自动重发）
            asyncio.create_task(self._register_grid_capability())
            # 连接建立后先补交断连期间未送达的响应，再进入正常消息循环。
            await self._flush_pending_responses()
            # Host 增量恢复：上线即从服务端拉取本 Agent 的启用条目并本机应用（后台任务，
            # 失败只记日志，不影响连接与消息循环）
            asyncio.create_task(HostManageService.pull_and_recover_from_server(self.uri))
            self.retry_num = 0
            async with httpx.AsyncClient(verify=False) as http_client:
                while self.running:
                    message = await self.websocket.recv()
                    # 任何消息（含 ping）都视为链路存活的证据，刷新看门狗计时
                    self._last_received_at = time.monotonic()
                    msg = json.loads(message)
                    if msg["type"] == "ping":
                        self.status = True
                        asyncio.create_task(self.send_heart())
                    elif msg.get("type") == "request_chunk":
                        asyncio.create_task(self.handle_message_chunk(msg, http_client))
                    else:
                        logger.warning(f"收到未知消息类型: {msg.get('type')}")
        except ConnectionRefusedError as e:
            logger.error(e)
            self._notify_status("error", f"连接被拒绝：{e}")
            close_code, close_reason = _get_websocket_close_info(self.websocket)
            logger.warning(
                f"Agent 连接被拒绝后关闭信息：code={close_code}, reason={close_reason}, uri={self.uri}"
            )
            logger.info(
                f"连接异常断开，需要重试：{self.retry and self.max_retry_num > self.retry_num}，"
                f"{self.interval_time}秒后重新尝试连接, {self.uri}"
            )
            await self.reconnect()
        except websockets.exceptions.ConnectionClosedError as e:
            logger.error(e)
            close_code, close_reason = _get_websocket_close_info(self.websocket)
            self._notify_status("error", f"服务端异常断开：{e}")
            logger.warning(
                f"Agent WebSocket 异常断开：exception_code={getattr(e, 'code', None)}, "
                f"exception_reason={getattr(e, 'reason', None)}, close_code={close_code}, "
                f"close_reason={close_reason}, uri={self.uri}"
            )
            logger.info(
                f"服务端异常断开，需要重试：{self.retry and self.max_retry_num > self.retry_num},"
                f"{self.interval_time}秒后重新尝试连接, {self.uri}"
            )
            await self.reconnect()
        except websockets.exceptions.ConnectionClosedOK as e:
            close_code, close_reason = _get_websocket_close_info(self.websocket)
            logger.info(
                f"连接关闭：{e}，close_code={getattr(e, 'code', None)}, close_reason={getattr(e, 'reason', None)}, "
                f"active_close_code={close_code}, active_close_reason={close_reason}, uri={self.uri}"
            )
            await self.reconnect()
        except asyncio.CancelledError:
            logger.info("Agent 客户端协程已取消")
            raise
        except Exception as e:
            self.status = False
            logger.error(f"未知异常，连接中断：{e}")
            logger.exception(e)
            self._notify_status("error", f"未知异常，连接中断：{e}")
            close_code, close_reason = _get_websocket_close_info(self.websocket)
            logger.warning(
                f"Agent WebSocket 未知异常后关闭信息：close_code={close_code}, close_reason={close_reason}, uri={self.uri}"
            )
            await self.reconnect()
        finally:
            # 连接退出（断连/重连/人工停止）时停止看门狗，重连成功后会重新启动
            if self._watchdog_task is not None and not self._watchdog_task.done():
                self._watchdog_task.cancel()
            self._watchdog_task = None
            # 同步停止独立周期心跳，避免旧连接的心跳任务残留继续发消息
            await self._stop_proactive_heartbeat()
            close_code, close_reason = _get_websocket_close_info(self.websocket)
            logger.info(
                f"Agent WebSocket 退出：uri={self.uri}, close_code={close_code}, close_reason={close_reason}, "
                f"manual_stop={self.manual_stop}, running={self.running}, status={self.status}"
            )
            self.status = False
            self.websocket = None
            if self.manual_stop or not self.running:
                self._notify_status("stopped", "连接已停止")
            else:
                self._notify_status("disconnected", f"服务连接已断开：{self.uri}")

    async def handle_message_chunk(self, message_dict, http_client: httpx.AsyncClient):
        # 处理接收到的数据，并获取响应
        request_id = message_dict["request_id"]
        request_all_chunk[request_id] += message_dict["data"]
        if not message_dict["finished"]:
            return
        request_data = decompress_str_to_dict(request_all_chunk.pop(request_id))
        # 资源协议使用 requestType=7 或 command 分支，但仍通过普通 response_chunk 返回小 JSON。
        # 文件正文只存在 file_chunk 的 Base64 输入中，不进入普通业务响应聚合。
        if AgentFileService.is_resource_command(request_data):
            response = await AGENT_FILE_SERVICE.handle_command_async(request_data)
            response["request_id"] = request_id
            response = compress_dict_to_str(response)
            if response is not None:
                await self._send_response_with_recovery(response, request_id=request_id)
            return
        # 取消通知不是业务请求：注册取消标记后直接确认，不进入转发链路。
        if request_data.get("requestType") == "cancel_task":
            await self._handle_cancel_task(request_data)
            return
        if self.before_request_call:
            self._safe_invoke(self.before_request_call, request_data)
        response, _ = await RequestByInput.forward_by_rules(request_data, http_client, self.send_event_message)
        if self.after_request_call:
            self._safe_invoke(self.after_request_call, response)
        response = compress_dict_to_str(response)
        # 如果响应不是None，则发送它回去
        if response is not None:
            await self._send_response_with_recovery(
                response,
                request_id=request_id,
            )

    @staticmethod
    async def _handle_cancel_task(request_data: dict) -> None:
        """
        处理服务端的任务取消通知：按 taskId 注册取消标记，等待中的 Worker
        在执行前/后检查点感知后停止；无需回传响应（服务端不等待）。
        :param request_data: 取消消息体（含 taskId）
        :return: 无
        """
        try:
            task_id = int(request_data.get("taskId") or 0)
        except (TypeError, ValueError):
            task_id = 0
        if not task_id:
            logger.warning(f"收到无效的任务取消通知，已忽略: {request_data.get('taskId')}")
            return
        async with _ai_task_cancel_flags_lock:
            AI_TASK_CANCEL_FLAGS.add(task_id)
        logger.info(f"已注册 AI 分析任务取消标记: task_id={task_id}")

    @staticmethod
    async def is_task_canceled(task_id: int) -> bool:
        """
        查询指定任务是否已被取消（Worker 执行前后检查点调用）。
        :param task_id: 任务ID
        :return: 是否已取消
        """
        async with _ai_task_cancel_flags_lock:
            return task_id in AI_TASK_CANCEL_FLAGS

    @staticmethod
    async def clear_task_cancel_flag(task_id: int) -> None:
        """
        清除任务取消标记（任务终态后调用，避免标记表无限增长）。
        :param task_id: 任务ID
        :return: 无
        """
        async with _ai_task_cancel_flags_lock:
            AI_TASK_CANCEL_FLAGS.discard(task_id)

    async def _send_response_with_recovery(self, payload: str, *, request_id: str) -> bool:
        """
        发送响应分片，采用"先落盘、后发送、成功也保留一个补交窗口"的可靠投递模式。

        实现过程：
        - 发送前先把完整响应写入本地待补交清单（持久化文件），保证任何时刻断连
          都不丢已生成的执行结果；
        - 发送成功后给记录打 sentAt 标记但**不立即清除**：send 调用成功不代表
          服务端实际处理（半关闭竞态，2026-12-02 任务 2078235244874752 的结果
          丢失即此场景），保留记录到下次重连，由 _flush_pending_responses 补发
          一次后清除；
        - 幂等保障：补发的是完整响应，服务端对重复 response_chunk 同 index 同
          内容的分片直接忽略；服务端无等待者时走孤儿暂存写 Redis 结果缓存，
          供任务恢复读取，重复补发无副作用。
        :param payload: 压缩后的完整响应字符串
        :param request_id: 请求ID
        :return: 是否发送成功
        """
        # 先落盘：发送尝试前记录必须已存在，任何时刻断连都不丢结果。
        self._enqueue_pending_response(request_id, payload)
        try:
            await self._send_chunked_message(
                payload,
                chunk_type="response_chunk",
                extra={"request_id": request_id},
            )
        except Exception as exc:
            # 连接断开或发送异常：记录已在清单中，等重连后补交。
            logger.warning(f"响应回传失败，保留待补交记录待重连补发: request_id={request_id}, error={exc}")
            return False
        # 发送成功：打已发送标记（不清除），下次重连补发一次后移除。
        self._mark_pending_response_sent(request_id)
        return True

    def _mark_pending_response_sent(self, request_id: str) -> None:
        """
        给待补交记录打已发送标记（sentAt），保留至下次重连补发后清除。
        已发送的记录补发优先级最低（按 sentAt 排序最后补发）。
        :param request_id: 请求ID
        :return: 无
        """
        entries = self._load_pending_responses()
        record = entries.get(request_id)
        if record is None:
            return
        record["sentAt"] = datetime.now().isoformat()
        self._save_pending_responses(entries)

    @staticmethod
    def _load_pending_responses() -> dict[str, dict[str, Any]]:
        """
        读取待补交清单文件。
        :return: 待补交记录字典，读取失败返回空字典
        """
        try:
            if not PENDING_RESPONSE_FILE.exists():
                return {}
            data = json.loads(PENDING_RESPONSE_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            logger.warning(f"读取待补交清单失败: {exc}")
            return {}

    @staticmethod
    def _save_pending_responses(entries: dict[str, dict[str, Any]]) -> None:
        """
        写入待补交清单文件；超出上限时按入队时间丢弃最旧记录。
        :param entries: 待补交记录字典
        :return: 无
        """
        try:
            if len(entries) > PENDING_DELIVERY_MAX_ENTRIES:
                ordered = sorted(entries.items(), key=lambda item: str(item[1].get("queuedAt") or ""))
                entries = dict(ordered[-PENDING_DELIVERY_MAX_ENTRIES:])
                logger.warning(f"待补交清单超出上限，已丢弃最旧记录 {len(ordered) - PENDING_DELIVERY_MAX_ENTRIES} 条")
            PENDING_RESPONSE_FILE.parent.mkdir(parents=True, exist_ok=True)
            PENDING_RESPONSE_FILE.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.warning(f"写入待补交清单失败: {exc}")

    def _enqueue_pending_response(self, request_id: str, payload: str) -> None:
        """
        把回传失败的响应加入待补交清单（已存在同 request_id 记录时不覆盖，保留最早一次）。
        :param request_id: 请求ID
        :param payload: 压缩后的完整响应
        :return: 无
        """
        entries = self._load_pending_responses()
        if request_id in entries:
            return
        entries[request_id] = {
            "payload": payload,
            "queuedAt": datetime.now().isoformat(),
            "retryCount": 0,
        }
        self._save_pending_responses(entries)

    async def _flush_pending_responses(self) -> None:
        """
        补交待补交清单中的响应：连接建立成功后调用。

        处理规则：
        - 未发送记录（无 sentAt）：补交成功后清除，失败保留计数重试；
        - 已发送记录（有 sentAt）：补发是针对"send 成功但服务端半关闭未处理"
          竞态的最后兜底，服务端对重复分片幂等，补发无副作用。补发失败**不再
          立即清除记录**（2026-12-07 改）：连接刚建立不等于链路稳定，网络抖动
          一次就把兜底记录丢掉太激进（此时结果只剩 Agent 本地文件，平台上
          永远看不到）；改为保留并计 retryCount，随后续重连继续补发，
          超过滞留上限（PENDING_DELIVERY_STALE_HOURS）才按防滞留清除。
        :return: 无
        """
        entries = self._load_pending_responses()
        if not entries:
            return
        # 排序：未发送的在前（按入队时间），已发送的在后（按发送时间），
        # 保证批次上限内优先补交真正没送达过的响应。
        def _sort_key(item: tuple[str, dict[str, Any]]):
            record = item[1]
            sent_at = str(record.get("sentAt") or "")
            return (1 if sent_at else 0, sent_at or str(record.get("queuedAt") or ""))

        ordered_items = sorted(entries.items(), key=_sort_key)
        delivered_ids: list[str] = []
        failed_ids: list[str] = []
        for request_id, record in ordered_items[:PENDING_DELIVERY_BATCH_SIZE]:
            payload = str(record.get("payload") or "")
            is_resend = bool(record.get("sentAt"))
            if not payload:
                delivered_ids.append(request_id)
                continue
            try:
                await self._send_chunked_message(
                    payload,
                    chunk_type="response_chunk",
                    extra={"request_id": request_id},
                )
                delivered_ids.append(request_id)
                if is_resend:
                    logger.info(f"已发送响应补发完成（覆盖半关闭竞态）: request_id={request_id}")
                else:
                    logger.info(f"补交断连期间的响应成功: request_id={request_id}")
            except Exception as exc:
                failed_ids.append(request_id)
                record["retryCount"] = int(record.get("retryCount") or 0) + 1
                if is_resend:
                    logger.warning(
                        f"已发送响应补发失败，保留记录随下次重连继续补发: "
                        f"request_id={request_id}, retryCount={record['retryCount']}, error={exc}"
                    )
                else:
                    logger.warning(f"补交断连期间的响应失败: request_id={request_id}, error={exc}")
        # 防滞留清理：无论成败路径，入队时间超过滞留上限的记录按过期丢弃
        # （结果已由 Agent 工作区 result.json 承载，清单只保留有限窗口内的兜底）。
        stale_ids = [
            request_id
            for request_id, record in entries.items()
            if _record_stale_hours(record) >= PENDING_DELIVERY_STALE_HOURS
        ]
        if delivered_ids or failed_ids or stale_ids:
            for request_id in delivered_ids + stale_ids:
                entries.pop(request_id, None)
            self._save_pending_responses(entries)
            if stale_ids:
                logger.warning(
                    f"待补交记录滞留超过 {PENDING_DELIVERY_STALE_HOURS} 小时，按过期清除: {stale_ids}"
                )
        remaining = len(entries)
        if remaining:
            logger.info(f"待补交清单剩余 {remaining} 条，将在下次连接或重连后继续补交")

    async def _send_chunked_message(
        self,
        payload: str,
        *,
        chunk_type: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        chunks = _split_payload(payload, MAX_MESSAGE_SIZE)
        total_size = len(chunks) or 1
        for idx, chunk in enumerate(chunks):
            chunk_message = {
                "type": chunk_type,
                "index": idx,
                "total": total_size,
                "data": chunk,
                "finished": idx == total_size - 1,
                **(extra or {}),
            }
            await self.send_message(chunk_message)

    async def send_event_message(self, message: dict[str, Any]) -> None:
        payload = compress_dict_to_str(message)
        await self._send_chunked_message(
            payload,
            chunk_type=EVENT_CHUNK_TYPE,
            extra={
                "chunk_id": uuid.uuid4().hex,
                "message_type": message.get("type"),
                "recording_id": message.get("recording_id") or message.get("recordingId"),
            },
        )

    async def reconnect(self):
        """
        重新建立连接。

        重连策略分两段：
        1. 窗口内高频重连：retry 开启时按 interval_time 间隔重试 max_retry_num 次（原行为不变）；
        2. 窗口用尽后低频永续重连：retry_forever 开启时按 retry_forever_interval 秒间隔
           继续重试直到手动停止，保证服务端发布重启超过高频窗口时仍能自愈。
        :param interval_time: 时间间隔,默认5秒
        """
        can_window_retry = (
            self.retry
            and self.max_retry_num > self.retry_num
            and self.running
            and not self.manual_stop
        )
        if can_window_retry:
            self.retry_num += 1
            self.update_status(False)
            self._notify_status(
                "retry",
                f"连接已断开，{self.interval_time} 秒后重试 ({self.retry_num}/{self.max_retry_num})",
            )
            if not await self._wait_retry_delay(self.interval_time):
                return
            await self.connect(is_retry=True)
            return
        # 窗口高频重试已用尽（或未开启），进入低频永续重连阶段。
        can_forever_retry = (
            self.retry_forever
            and self.running
            and not self.manual_stop
        )
        if can_forever_retry:
            self.update_status(False)
            self._notify_status(
                "retry",
                f"高频重试已用尽，进入低频重连模式，{self.retry_forever_interval} 秒后重试",
            )
            if not await self._wait_retry_delay(max(self.retry_forever_interval, 1.0)):
                return
            await self.connect(is_retry=True)

    async def _wait_retry_delay(self, delay_seconds: float) -> bool:
        """重连等待期的可中断睡眠。

        整段 sleep 等待手动停止时（send_close 只置标记不打断任务），
        客户端会一直卡在 stopping 状态直到 sleep 结束后才收敛；这里切成
        0.5 秒小步循环，每步检查 manual_stop/running，手动停止后立即
        退出等待并让 connect 链路收敛到 stopped。
        :return: True 继续重连；False 已被手动停止，放弃本次重连。
        """
        remaining = float(delay_seconds)
        while remaining > 0:
            if self.manual_stop or not self.running:
                logger.info("重连等待期间收到手动停止，取消本次重连")
                return False
            step = min(remaining, 0.5)
            await asyncio.sleep(step)
            remaining -= step
        return not (self.manual_stop or not self.running)

    async def send_message(self, message):
        """
        发送的消息体必须为字典类型
        :param message: 消息体
        """
        if not _is_websocket_open(self.websocket):
            raise RuntimeError("WebSocket 未连接，无法发送消息")
        await self.websocket.send(json.dumps(message, ensure_ascii=False, separators=(",", ":")))

    async def send_close(self):
        """主动断开连接"""
        self.manual_stop = True
        self.running = False
        try:
            await WebTestService.shutdown_all_sessions()
        except Exception as e:
            logger.exception(f"关闭 Web 录制会话失败: {e}")
        try:
            await DesktopTestService.shutdown_all_sessions()
        except Exception as e:
            logger.exception(f"关闭 Desktop 录制会话失败: {e}")
        try:
            if _is_websocket_open(self.websocket):
                await self.websocket.close(code=1000, reason="关闭连接")
        except websockets.exceptions.ConnectionClosedOK:
            logger.info("连接已断开")
        except Exception as e:
            # socket 已不在可关闭状态（如正处于重连等待期）不算失败：
            # manual_stop/running 已置位，重连等待循环会立即退出并收敛到 stopped。
            logger.info(f"停止时无需关闭 socket（可能处于重连等待期）: {e}")

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self.connect())

    # 更新状态标签的函数
    def update_status(self, status):
        self.status = status

    def _start_watchdog(self):
        """启动（或重启）心跳看门狗任务；旧任务仍存活时先取消，避免重复看门狗叠加。"""
        if self._watchdog_task is not None and not self._watchdog_task.done():
            self._watchdog_task.cancel()
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())

    def _start_proactive_heartbeat(self):
        """启动（或重启）独立周期心跳任务；旧任务仍存活时先取消，避免重复心跳叠加。"""
        if self._proactive_heartbeat_task is not None and not self._proactive_heartbeat_task.done():
            self._proactive_heartbeat_task.cancel()
        self._proactive_heartbeat_task = asyncio.create_task(self._proactive_heartbeat_loop())

    async def _stop_proactive_heartbeat(self):
        """停止独立周期心跳任务（连接退出时调用，重连成功后会重新启动）。"""
        if self._proactive_heartbeat_task is not None and not self._proactive_heartbeat_task.done():
            self._proactive_heartbeat_task.cancel()
            try:
                await self._proactive_heartbeat_task
            except asyncio.CancelledError:
                pass
        self._proactive_heartbeat_task = None

    async def _proactive_heartbeat_loop(self):
        """
        独立周期心跳循环：每 HEARTBEAT_INTERVAL 秒主动向服务端上报一次存活。

        与 send_heart（收到 ping 才被动回 pong）互补：server→client 单向断时
        pong 永远不会被触发，服务端会因收不到任何消息误判离线并杀连接；
        本循环主动发送，让服务端 heart_time 在数据回传方向（client→server）
        仍然健康时保持新鲜，避免误杀在途 AI 分析请求的等待 Future。
        """
        try:
            while self.running and not self.manual_stop:
                await asyncio.sleep(HEARTBEAT_INTERVAL)
                if self.websocket is None:
                    continue
                await self.send_heart()
        except asyncio.CancelledError:
            pass

    async def _watchdog_loop(self):
        """
        心跳看门狗循环：超过阈值未收到服务端任何消息（含 ping）即判定链路死亡。

        半开连接上 recv 永远阻塞、send 只进缓冲区不报错，只有主动断开才能
        触发既有异常分支自动重连。执行中的 AI Worker 在后台线程不受影响，
        其结果经待补交机制（_send_response_with_recovery）在重连后回传。
        """
        try:
            while self.running and not self.manual_stop:
                await asyncio.sleep(HEARTBEAT_WATCHDOG_CHECK_INTERVAL_SECONDS)
                if self.websocket is None:
                    continue
                silent_seconds = time.monotonic() - self._last_received_at
                if silent_seconds > HEARTBEAT_WATCHDOG_SILENCE_SECONDS:
                    logger.warning(
                        f"心跳看门狗触发：{silent_seconds:.0f} 秒未收到服务端消息，"
                        f"判定连接已死亡，主动断开并重连: {self.uri}"
                    )
                    self._notify_status(
                        "error",
                        f"超过 {HEARTBEAT_WATCHDOG_SILENCE_SECONDS} 秒未收到服务端心跳，正在自动重连",
                    )
                    await self._abort_connection()
                    return
        except asyncio.CancelledError:
            pass

    async def _abort_connection(self):
        """
        非人工停止的强制断开：仅关闭当前 socket 让 recv 抛出异常，
        走既有异常分支自动重连；区别于 send_close（会置 manual_stop=True 导致不再重试）。
        """
        try:
            if _is_websocket_open(self.websocket):
                await self.websocket.close(code=1011, reason="heartbeat watchdog")
        except Exception as exc:
            logger.warning(f"心跳看门狗关闭连接异常: {exc}")

    async def send_heart(self):
        """向服务端发送心跳"""
        try:
            # 发送心跳
            await self.websocket.send(
                json.dumps(
                    {
                        "type": "pong",
                        "status": "ok",
                        "message": f"client {self.agent_code} is alive",
                    }
                )
            )
            # await asyncio.sleep(HEARTBEAT_INTERVAL)
            self.status = True
        except Exception as e:
            logger.error(f"客户端向服务端发送心跳发送异常：{e}")

    async def _register_grid_capability(self):
        """连接建立后上报本客户端支持生产查询执行节点命令（requestType=10）。

        服务端据此维护 grid_capable_agents 集合，随机派发只会在「在线 ∩ 已注册」内选择；
        旧版本客户端没有本逻辑，永不会被派发。服务端重启后随重连自动重发。
        hostname 随注册上报，供查询结果展示「本次由哪台节点执行」。
        """
        try:
            await self.websocket.send(
                json.dumps({"type": "grid_register", "version": __version__, "hostname": socket.gethostname()})
            )
            logger.info(f"已上报执行节点能力: agent_code={self.agent_code}, version={__version__}")
        except Exception as e:
            # 注册失败只影响生产查询派发，不影响连接、心跳与其余命令通道
            logger.warning(f"执行节点能力上报失败（不影响连接与心跳）: {e}")

    def _notify_status(self, event_type: str, message: str):
        if not self.status_callback:
            return
        self._safe_invoke(self.status_callback, event_type, message)

    def _safe_invoke(self, callback, *args):
        try:
            callback(*args)
        except Exception as e:
            logger.exception(f"Agent 客户端回调执行失败: {e}")


class RequestTypeEnum(Enum):
    http = 1
    websocket = 2
    webui = 3
    folder = 4
    desktopui = 5
    ai_analysis = 6
    file_resource = FILE_RESOURCE_REQUEST_TYPE
    # hosts 文件管理：服务端系统设置-Host管理下发（list=读快照 / apply=增量应用）
    hosts_manage = 8
    # 运行日志只读查看：服务端 Web 远程查看 client_new 日志（log_files/log_read/log_search）
    client_log = 9
    # 生产查询执行节点：代执行大数据网关请求（unidata_grid 数据源链路，见 unidata_grid_service）
    unidata_grid = 10
    # 后端应用日志探查：按 tid 到后端应用容器内 grep 日志（locate/fetch/list-apps，
    # 见 services/backend_log_probe/ 执行器核心与 backend_log_query_service）
    backend_log_query = 11
    # POS 日志拉取下载分流（方案B）：服务端拉取链路拿到一次性下载地址后旁路派发本节点
    # 下载落 AI 任务工作区 evidence 目录（见 services/pos_pull_download_service）
    pos_pull_download = 12
    # Git ref 探测（二期方案B）：服务端定时任务下发只读 ls-remote 探测指定仓库的
    # 远端分支/tag 列表，用于映射分支自动回填与版本中心 default_branch 沉淀
    # （见 services/git_ref_probe_service）
    git_ref_probe = 13


# 根据枚举值获取枚举名称
def get_enum_name(enum_class, enum_value):
    try:
        # 通过枚举的值获取枚举成员
        enum_member = enum_class(enum_value)
        # 返回枚举成员的名称
        return enum_member.name
    except ValueError:
        # 如果值不在枚举中，捕获异常并处理
        return None


class AgentResponseEnum(Enum):
    SUCCESS = 200  # 转发操作成功完成
    FAILURE = 400  # 转发操作失败
    OPERATION_TIMEOUT = 407  # 异步操作未在预定时间内完成，导致超时
    CONNECTION_TIMEOUT = 408  # 在尝试建立连接时超过了预定的时间限制，连接未能成功建立
    TRANSFER_TIMEOUT = (
        409  # 在数据传输过程中超过了预定的时间限制，数据未能完全传输到目标地址
    )
    CONNECTION_EXCEPTION = (
        410  # 在建立连接或维持连接过程中出现了异常，如网络错误、协议不匹配等
    )
    TASK_CANCELLED = 418  # 任务被取消
    UNKNOWN_EXCEPTION = 500  # 发生了未预期的异常
    WEBSOCKET_NOT_CONNECTED = 5008  # WebSocket 连接尚未建立或已断开，无法进行通信
