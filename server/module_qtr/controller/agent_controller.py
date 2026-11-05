import asyncio
import json
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request, WebSocket
from fastapi.encoders import jsonable_encoder
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.websockets import WebSocketDisconnect

from config.database import AsyncSessionLocal, SessionLocal
from config.get_db import async_get_db
from module_hrm.entity.vo.agent_vo import AgentModel
from module_hrm.enums.enums import TstepTypeEnum
from module_hrm.service.agent_service import AgentService
from module_hrm.service.desktop_case_service import DesktopCaseService
from module_hrm.service.web_case_service import WebCaseService
from module_hrm.utils.util import decompress_str_to_dict
from module_qtr.entity.vo.agent_dispatch_vo import AgentAiDispatchRequestModel
from module_qtr.service.agent_bootstrap_service import AgentBootstrapService
from module_qtr.service.agent_dispatch_service import AgentDispatchService
from module_qtr.service.agent_service import (
    BACKEND_LOG_QUERY_REQUEST_TYPE,
    CLIENT_LOG_REQUEST_TYPE,
    FILE_RESOURCE_REQUEST_TYPE,
    UNIDATA_GRID_REQUEST_TYPE,
    AgentResponseEnum,
    AgentResponseWebUI,
    agent_loops,
    agent_sessions,
    agents,
    grid_capable_agents,
    handle_response,
    register_grid_capability,
    response_futures,
    unregister_grid_capability,
)
from module_qtr.service.agent_service import (
    send_message as agent_service_send_message,
)
from module_qtr.util.agent_dispatch_config import AGENT_AI_ANALYSIS_RESULT_TTL_SECONDS
from modules.configuration_task.dao.task_dao import ConfigurationTaskRunDao
from modules.configuration_task.entity.vo.task_vo import AgentStepScreenshotModel
from modules.configuration_task.service.artifact_service import ConfigurationTaskArtifactService
from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService
from utils.log_util import logger
from utils.response_util import ResponseUtil
from utils.snowflake import snowIdWorker

agentController = APIRouter(prefix="/qtr/agent")

# 心跳间隔（秒）
HEARTBEAT_INTERVAL = 30
# 心跳离线判定阈值（秒）：超过该时长未收到 Agent 任何消息（含 pong）即判定离线。
# 客户端每 30 秒响应一次 ping，且 AI Worker 在后台线程执行不阻塞事件循环，
# 正常链路上该时间始终新鲜；静默死链（机器睡眠、网络中断）超过阈值必然被发现。
HEARTBEAT_OFFLINE_SECONDS = 120
# 单个 Agent 心跳 ping 发送超时（秒）：客户端事件循环被阻塞、TCP 缓冲打满时，
# 无超时的 send_text 会永久挂住，整个心跳循环停摆会拖累所有 Agent 的离线判定
# 与分片注册表清理；超时后按"发送失败"立即判定该 Agent 离线。
HEARTBEAT_SEND_TIMEOUT_SECONDS = 5
# 分片注册表过期时间（秒）：超过该时间的未完成分片条目视为丢失（Agent 掉线、断流或分组异常），
# 由心跳任务定期清理，避免分片内容长期驻留内存造成缓慢泄漏。
CHUNK_REGISTRY_EXPIRE_SECONDS = 10 * 60
# 单个事件分片组允许的最大分片数：正常事件消息远小于该值，超限说明分片序列已异常，
# 直接丢弃整组，防止 Agent 异常高频上报导致单个 chunk_id 无限占用内存。
EVENT_CHUNK_MAX_PIECES = 2048
# 分片注册表单次清理的日志间隔（秒），避免心跳日志被清理动作刷屏。
CHUNK_REGISTRY_SWEEP_LOG_INTERVAL_SECONDS = 300

# agent状态
agent_status = defaultdict(dict)
# event_chunk 分片注册表：value 额外维护 first_seen_at 时间戳，供过期清理使用
event_chunks = defaultdict(lambda: {"chunks": {}, "total": 0, "first_seen_at": 0.0})
_event_chunks_last_sweep_log_at = {"ts": 0.0}

# Agent连接会话注册表：值保存当前连接对象和会话ID，旧连接不能清理新连接。
agent_connection_sessions: dict[str, dict[str, Any]] = {}
# response_chunk 单请求保护上限，避免异常 Agent 无限占用内存。
RESPONSE_CHUNK_MAX_PIECES = 4096
RESPONSE_CHUNK_MAX_CHARS = 20 * 1024 * 1024
# 孤儿响应分片注册表：等待方不存在时暂存，完整后写入 Redis 结果缓存。
orphan_response_chunks: dict[str, dict[str, Any]] = {}

# ---------- Agent 事件异步处理队列 ----------
# 背景：ws 端点循环此前在 receive 循环内直接 await 事件处理（如截图产物登记会触发
# 最长 30 秒的 file_stat 探测），await 期间端点循环停在处理分支上不再执行 receive_text，
# 服务端 TCP 接收缓冲被 Agent 的后续消息堆满，Agent 发送被背压挂起并连带堵死其心跳，
# 服务端心跳 ping 也因对端不读而超时——两侧互相等待形成死锁（INC：配置任务调试运行
# 三连失败 AGENT_SEND_FAILED）。
# 修复：端点循环只做 receive + 入队，事件由每个 Agent 独立的后台消费协程按序处理。
# 单 Agent 单队列保证同一 Agent 的事件处理顺序与上报顺序一致；文件锁避免
# uvicorn 多 worker 下重复消费（与 agent_connection_sessions 的会话接管语义一致，
# 同一 Agent 同一时刻只有一个活跃会话在投递事件）。
AGENT_EVENT_QUEUE_MAX_SIZE = 500
# 可分发事件类型白名单：入队判定与分发处理共用同一份集合，避免两处漂移。
AGENT_EVENT_KNOWN_TYPES = frozenset(
    {
        "record_event",
        "record_status",
        "record_finished",
        "record_error",
        "web_run_step",
        "web_run_status",
        "web_run_finished",
        "web_run_error",
        "web_run_artifact",
        "ai_analysis_step",
        "ai_analysis_status",
        "ai_analysis_finished",
        "ai_analysis_error",
        "desktop_record_event",
        "desktop_record_status",
        "desktop_record_finished",
        "desktop_record_error",
    }
)
_agent_event_queues: dict[str, asyncio.Queue] = {}
_agent_event_workers: dict[str, asyncio.Task] = {}
_agent_event_worker_lock = asyncio.Lock()


def _sweep_stale_event_chunks(now_ts: float) -> int:
    """
    清理过期的 event_chunk 分片组。

    触发条件：距首次收到分片超过 CHUNK_REGISTRY_EXPIRE_SECONDS 仍未凑齐，说明剩余分片
    已经丢失（断连、重传失败等），继续保留只会占用内存且永远无法组装成功。

    :param now_ts: 当前单调时间戳（time.monotonic）
    :return: 本次清理的分片组数量
    """
    expired_keys = [
        key
        for key, value in event_chunks.items()
        if now_ts - value.get("first_seen_at", 0.0) > CHUNK_REGISTRY_EXPIRE_SECONDS
    ]
    for key in expired_keys:
        event_chunks.pop(key, None)
    if expired_keys and now_ts - _event_chunks_last_sweep_log_at["ts"] > CHUNK_REGISTRY_SWEEP_LOG_INTERVAL_SECONDS:
        logger.warning(f"已清理过期的事件分片组 {len(expired_keys)} 个（未在限时内凑齐，判定为丢包）")
        _event_chunks_last_sweep_log_at["ts"] = now_ts
    return len(expired_keys)


def _prune_response_future_chunks(now_ts: float) -> int:
    """
    清理长时间只攒了分片却未等到完整响应帧的请求状态。

    场景：Agent 开始回送 response_chunk 后连接中断，发送方 Future 超时只取消等待，
    已接收的分片内容仍挂在 response_futures 条目里；连接正常关闭时才会在 finally 中移除。
    这里按首见时间兜底清理：
    - Future 已结束（超时/取消/完成）：弹出整个条目；
    - Future 仍在等待（异常长请求）：只回收分片内容，保留 Future 本身。

    :param now_ts: 当前单调时间戳（time.monotonic）
    :return: 清理的条目数量
    """
    removed = 0
    for request_id, request_state in list(response_futures.items()):
        if not request_state.get("chunks"):
            continue
        if now_ts - request_state.get("chunks_first_seen_at", 0.0) <= CHUNK_REGISTRY_EXPIRE_SECONDS:
            continue
        future_obj = request_state.get("future")
        future_pending = bool(future_obj is not None and not future_obj.done())
        request_state.pop("chunks", None)
        request_state.pop("chunks_first_seen_at", None)
        removed += 1
        if not future_pending:
            # 等待方已不存在，完整移除该请求条目。
            response_futures.pop(request_id, None)
    return removed


def _discard_response_future(request_id: str, reason: str) -> None:
    """取消并移除异常响应请求，避免调用方继续等待已失效的 Future。"""
    request_state = response_futures.pop(request_id, None)
    if request_state:
        _cancel_future_threadsafe(request_state)
        logger.warning(f"响应请求已丢弃: request_id={request_id}, reason={reason}")


def _prune_orphan_response_chunks(now_ts: float) -> int:
    """清理超时未完成的孤儿响应分片，避免迟到响应缓存无限增长。"""
    expired_ids = [
        request_id
        for request_id, entry in orphan_response_chunks.items()
        if now_ts - entry.get("first_seen_at", 0.0) > CHUNK_REGISTRY_EXPIRE_SECONDS
    ]
    for request_id in expired_ids:
        orphan_response_chunks.pop(request_id, None)
    if expired_ids:
        logger.warning(f"已清理过期的孤儿响应分片 {len(expired_ids)} 个")
    return len(expired_ids)


async def _stash_orphan_response_chunk(
    agent_code: str,
    request_id: str,
    message_data: dict[str, Any],
    websocket: WebSocket,
) -> None:
    """
    处理没有等待者的迟到响应分片：在内存攒齐完整响应后写入 Redis 结果缓存。

    场景：服务端重启或等待方超时后，Agent 补交的响应找不到对应的 Future。
    此前这些响应被直接丢弃，导致 Agent 实际执行成功的任务永远无法恢复。
    现在攒齐后写入 Redis（key 与调度侧结果缓存一致），任务恢复/重试时读取补写回。

    :param agent_code: Agent 编码
    :param request_id: 请求ID
    :param message_data: 响应分片消息体
    :param websocket: 当前 WebSocket 连接（仅用于 app 引用获取 Redis）
    :return: 无
    """
    _prune_orphan_response_chunks(time.monotonic())
    # 服务重启后尚无 Redis 可用时无法缓存，只能丢弃并告警。
    app_state = getattr(websocket, "app", None)
    redis = getattr(getattr(app_state, "state", None), "redis", None)
    if redis is None:
        logger.warning(f"收到孤儿响应分片且 Redis 不可用，已丢弃: agent={agent_code}, request_id={request_id}")
        return

    entry = orphan_response_chunks.get(request_id)
    try:
        index = int(message_data.get("index"))
        total = int(message_data.get("total"))
    except (TypeError, ValueError):
        logger.warning(f"孤儿响应分片位置不合法: agent={agent_code}, request_id={request_id}")
        return
    if total <= 0 or total > RESPONSE_CHUNK_MAX_PIECES or index < 0 or index >= total:
        logger.warning(
            f"孤儿响应分片范围不合法: agent={agent_code}, request_id={request_id}, index={index}, total={total}"
        )
        return
    if entry is None:
        entry = {
            "chunks": {},
            "total": total,
            "chunks_chars": 0,
            "first_seen_at": time.monotonic(),
        }
        orphan_response_chunks[request_id] = entry
    if entry.get("total") != total:
        orphan_response_chunks.pop(request_id, None)
        logger.warning(f"孤儿响应分片总数变更，已丢弃: agent={agent_code}, request_id={request_id}")
        return
    data_chunk = message_data.get("data") or ""
    old_chunk = entry["chunks"].get(index)
    if old_chunk is not None:
        if old_chunk != data_chunk:
            orphan_response_chunks.pop(request_id, None)
            logger.warning(f"孤儿响应重复分片内容不一致，已丢弃: agent={agent_code}, request_id={request_id}")
        return
    next_chars = entry.get("chunks_chars", 0) + len(data_chunk)
    if next_chars > RESPONSE_CHUNK_MAX_CHARS:
        orphan_response_chunks.pop(request_id, None)
        logger.warning(f"孤儿响应分片累计大小超限，已丢弃: agent={agent_code}, request_id={request_id}")
        return
    entry["chunks"][index] = data_chunk
    entry["chunks_chars"] = next_chars

    if not message_data.get("finished") or len(entry["chunks"]) < total:
        return

    # 已凑齐：解压后按调度侧信封口径写入 Redis 结果缓存，随后清理内存条目。
    # Agent 补交的是业务裸响应（request_type/result/token_usage 等顶层键），
    # 调度侧 _store_result 缓存的则是 handle_response 包装的信封
    # （statusCode/response/message，response 内才是业务载荷）。恢复读取方
    # _load_recovered_agent_response 按 validate_transport_payload 还原信封，
    # 这里必须包装成同构信封再落缓存，否则 Pydantic 会把业务字段当 extra
    # 静默丢弃，缓存变成 response:null 的空壳，任务恢复必然解析失败
    # （2026-11-03 生产"恢复的迟到结果无法解析（响应键: []）"根因）。
    orphan_response_chunks.pop(request_id, None)
    try:
        complete_payload = "".join(entry["chunks"].get(i, "") for i in range(total))
        response_data = decompress_str_to_dict(complete_payload)
        # 与调度侧 agent_service 正常等待路径相同：按 request_type 装配内层响应模型，
        # 保证 cache_hit/token_usage 等字段经 alias 校验后仍在缓存载荷内。
        request_type = response_data.get("request_type")
        if request_type in (
            TstepTypeEnum.webui.value,
            TstepTypeEnum.desktopui.value,
            TstepTypeEnum.ai_analysis.value,
            FILE_RESOURCE_REQUEST_TYPE,
            CLIENT_LOG_REQUEST_TYPE,
            UNIDATA_GRID_REQUEST_TYPE,
            BACKEND_LOG_QUERY_REQUEST_TYPE,
        ):
            inner_response: Any = AgentResponseWebUI(**response_data)
        else:
            # 非结构化业务响应（如 http/websocket 形态）：保底塞入 dict，
            # 恢复读取方对 dict 形态已兼容处理。
            inner_response = response_data
        envelope = handle_response((AgentResponseEnum.SUCCESS.value, inner_response, "迟到响应补交"))
        # 与调度侧 _store_result 保持相同序列化方式，确保缓存格式一致。
        serialized = json.dumps(jsonable_encoder(envelope), ensure_ascii=False)
        await redis.set(
            AgentDispatchService._result_key(request_id),
            serialized,
            # 与调度侧正常结果缓存使用同一 TTL，保证恢复窗口内均可读取。
            ex=AGENT_AI_ANALYSIS_RESULT_TTL_SECONDS,
        )
        logger.info(f"迟到响应已按信封口径写入结果缓存，等待任务恢复读取: agent={agent_code}, request_id={request_id}")
    except Exception as exc:
        logger.warning(f"迟到响应写入结果缓存失败，已丢弃: agent={agent_code}, request_id={request_id}, error={exc}")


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


def _summarize_message(message: Any) -> str:
    if isinstance(message, str):
        if len(message) > 240:
            return f"<raw len={len(message)}>"
        return message
    return json.dumps(_sanitize_log_value(message or {}), ensure_ascii=False)


async def _dispatch_configuration_task_event(
    agent_code: str, message_type: str, message_data: dict[str, Any]
) -> None:
    """配置任务域事件处理（web_run_* / web_run_artifact），独立异步会话。

    - web_run_artifact：截图 Base64 转存为 Agent 本地资源 + 产物引用；
    - web_run_step/status/finished/error：先按 ID+Agent 归属尝试配置任务运行表，
      未命中（或运行表无此 ID）时不再回退 Web 用例链路——运行 ID 在两表间本就
      可能冲突，归属判断由 handle_agent_run_event 的返回值决定是否继续。
    """
    async with AsyncSessionLocal() as event_db:
        try:
            if message_type == "web_run_artifact":
                payload = message_data.get("payload") or {}
                raw_run_id = (
                    message_data.get("webCaseRunId")
                    or message_data.get("web_case_run_id")
                    or payload.get("webCaseRunId")
                    or payload.get("web_case_run_id")
                )
                if not raw_run_id:
                    return
                run = await ConfigurationTaskRunDao.get_run(event_db, int(raw_run_id))
                if not run or run.agent_code != agent_code:
                    # 不属于配置任务运行的产物事件，忽略即可（Web 用例无此事件类型）。
                    return
                model = AgentStepScreenshotModel(
                    taskRunId=str(raw_run_id),
                    stageKey=str(payload.get("stageKey") or payload.get("stage_key") or ""),
                    stepId=str(payload.get("stepId") or payload.get("step_id") or ""),
                    stepIndex=int(payload.get("stepIndex") or payload.get("step_index") or 0),
                    stepName=str(payload.get("stepName") or payload.get("step_name") or ""),
                    artifactType=payload.get("artifactType") or "step_screenshot",
                    evidenceType=payload.get("evidenceType") or payload.get("evidence_type"),
                    evidenceKey=str(payload.get("evidenceKey") or payload.get("evidence_key") or ""),
                    sequenceNo=int(payload.get("sequenceNo") or payload.get("sequence_no") or 1),
                    fileName=payload.get("fileName") or payload.get("file_name") or "screenshot.png",
                    mimeType=payload.get("mimeType") or payload.get("mime_type") or "image/png",
                    objectKey=payload.get("objectKey") or payload.get("object_key") or "",
                    providerType=payload.get("providerType") or payload.get("provider_type") or "agent_local",
                    agentCode=payload.get("agentCode") or payload.get("agent_code") or agent_code,
                    fileSize=payload.get("fileSize") or payload.get("file_size"),
                    sha256=str(payload.get("sha256") or ""),
                    capturedAt=payload.get("capturedAt") or payload.get("captured_at"),
                    maskApplied=bool(payload.get("maskApplied") or payload.get("mask_applied")),
                    data=(str(payload.get("data")) if payload.get("data") else None),
                )
                result = await ConfigurationTaskArtifactService.register_agent_screenshot(event_db, model, None)
                if not result.is_success:
                    logger.warning(f"产物事件登记失败: task_run_id={raw_run_id}, message={result.message}")
                return
            # 配置任务运行与 Web 用例运行共用 web_run_* 事件；按 ID+Agent 归属
            # 尝试配置任务运行表，未命中抛出标记异常后回退 Web 用例链路。
            handled = await ConfigurationTaskRunService.handle_agent_run_event(
                event_db, agent_code, message_data
            )
            if not handled:
                # 不属于配置任务运行：回退 Web 用例链路（同步域，独立同步会话）。
                sync_db = SessionLocal()
                try:
                    WebCaseService.handle_agent_run_event(sync_db, agent_code, message_data)
                finally:
                    sync_db.close()
        except Exception as exc:
            await event_db.rollback()
            logger.warning(f"配置任务事件处理异常（已忽略）: agent={agent_code}, type={message_type}, error={exc}")


async def _enqueue_agent_event(agent_code: str, message_data: dict[str, Any]) -> bool:
    """
    把 Agent 事件投递到该 Agent 的事件队列，由独立消费协程按序处理。

    ws 端点循环只调用本函数：入队是纯内存操作（队列满时立即丢弃并告警），
    永不等待业务处理完成，保证端点循环持续执行 receive_text、持续读 socket。
    这是修复"事件处理 await 挂起端点循环 → 双侧 TCP 缓冲互堵 → 心跳互死"死锁的关键。

    :param agent_code: Agent 编码。
    :param message_data: 完整事件消息体（已组装的分片）。
    :return: 是否已识别为可处理事件并入队（未知类型返回 False，与原逻辑一致）。
    """
    message_type = message_data.get("type")
    if message_type not in AGENT_EVENT_KNOWN_TYPES:
        return False
    queue = _agent_event_queues.get(agent_code)
    if queue is not None and getattr(queue, "_closed_for_session", False):
        # 旧会话已关闭：换新队列投递（旧队列存量由旧消费协程继续消化）。
        queue = None
    if queue is None:
        queue = asyncio.Queue(maxsize=AGENT_EVENT_QUEUE_MAX_SIZE)
        _agent_event_queues[agent_code] = queue
    try:
        queue.put_nowait(message_data)
    except asyncio.QueueFull:
        logger.warning(
            f"Agent 事件队列已满，丢弃事件: agent={agent_code}, type={message_type}, "
            f"maxsize={AGENT_EVENT_QUEUE_MAX_SIZE}"
        )
        return True
    await _ensure_agent_event_worker(agent_code)
    return True


async def _ensure_agent_event_worker(agent_code: str) -> None:
    """
    确保该 Agent 的事件消费协程存在且存活；不存在则启动。

    消费协程异常退出后由下一次事件投递自动拉起，无需额外的守护任务。
    :param agent_code: Agent 编码。
    """
    async with _agent_event_worker_lock:
        worker = _agent_event_workers.get(agent_code)
        if worker is not None and not worker.done():
            return
        _agent_event_workers[agent_code] = asyncio.create_task(
            _consume_agent_events(agent_code)
        )


async def _consume_agent_events(agent_code: str) -> None:
    """
    单 Agent 的事件消费协程：按序取出事件并调用原分发逻辑。

    处理慢（如 file_stat 30 秒探测）只影响该 Agent 后续事件的处理延迟，
    不再阻塞 ws 端点循环读 socket。退出条件：会话已关闭（teardown 打标）
    且队列已空——断连前排队的事件会全部处理完再退出，不丢数据；
    空转轮询间隔 1 秒，协程被取消（应用关闭）时直接退出。
    :param agent_code: Agent 编码。
    """
    queue = _agent_event_queues.get(agent_code)
    if queue is None:
        return
    while True:
        try:
            message_data = await asyncio.wait_for(queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            # 空转检查：会话已关闭且队列已空时自然退出；仍有存量则继续处理完。
            if getattr(queue, "_closed_for_session", False) and queue.empty():
                return
            continue
        except asyncio.CancelledError:
            raise
        try:
            await _dispatch_agent_event(agent_code, message_data)
        except Exception as exc:
            logger.warning(
                f"Agent 事件队列处理异常（已忽略）: agent={agent_code}, "
                f"type={message_data.get('type')}, error={exc}"
            )
        finally:
            queue.task_done()


def _teardown_agent_event_queue(agent_code: str) -> None:
    """
    会话清理时关闭该 Agent 的事件队列。

    给队列对象打关闭标记（不移除注册表引用，避免消费协程启动竞态下存量事件丢失）：
    旧消费协程把存量事件处理完后按标记自然退出；旧队列不再接收新投递——
    断连后重连的入队会新建队列并拉起新消费协程。
    :param agent_code: Agent 编码。
    """
    queue = _agent_event_queues.get(agent_code)
    if queue is not None:
        queue._closed_for_session = True


async def _dispatch_agent_event(agent_code: str, message_data: dict[str, Any]) -> bool:
    """
    分发 Agent 事件到对应业务处理器（使用短生命周期数据库会话）。

    说明：
    WebSocket 链路是长连接，若复用同一个数据库会话，可能在某些数据库隔离级别下
    读不到连接建立后新写入的记录（例如新建录制会话），导致“录制会话不存在”误判。
    因此这里为每条事件创建独立会话，确保读取到最新已提交数据。

    调用方式：本函数只允许在事件队列消费协程（_consume_agent_events）中调用，
    不允许在 ws 端点循环内直接 await——事件处理可能包含长时间等待
    （file_stat 探测最长 30 秒），会拖住端点循环读 socket 造成双侧缓冲死锁。

    :param agent_code: Agent 编码。
    :param message_data: Agent 上报的事件消息体。
    :return: 是否已识别并处理该事件类型。
    """
    message_type = message_data.get("type")
    if message_type not in AGENT_EVENT_KNOWN_TYPES:
        return False

    # 配置任务域（web_run_* / web_run_artifact）已异步化：使用独立异步会话在事件循环内完成；
    # 其余事件（录制/桌面录制）仍走同步域，保留同步会话，避免未迁移链路拿协程。
    if message_type == "web_run_artifact" or message_type in (
        "web_run_step", "web_run_status", "web_run_finished", "web_run_error"
    ):
        await _dispatch_configuration_task_event(agent_code, message_type, message_data)
        return True

    event_db = SessionLocal()
    try:
        if message_type in ("record_event", "record_status", "record_finished", "record_error"):
            WebCaseService.handle_agent_recording_event(event_db, agent_code, message_data)
            return True
        if message_type in ("ai_analysis_step", "ai_analysis_status", "ai_analysis_finished", "ai_analysis_error"):
            logger.info(
                f"AI分析Agent事件，agent={agent_code}, type={message_type}, data={_summarize_message(message_data)}"
            )
            return True
        if message_type in (
            "desktop_record_event",
            "desktop_record_status",
            "desktop_record_finished",
            "desktop_record_error",
        ):
            DesktopCaseService.handle_agent_recording_event(event_db, agent_code, message_data)
            return True
    except Exception as exc:
        event_db.rollback()
        logger.exception(f"处理Agent事件失败，agent={agent_code}, type={message_type}, error={exc}")
    finally:
        event_db.close()
    return True


async def change_agent_status(current_db, agent):
    try:
        agent_info = await AgentService.get_agent_detail_services_controller(current_db, agent)
        if agent_info:
            agent_info.status = 1
            agent_info.offline_time = datetime.now()
            await AgentService.edit_agent_services_controller(current_db, agent_info)
    except Exception as e:
        logger.error(f"改变agent状态失败:{e}")


def _resolve_future_loop(request_state: dict[str, Any] | None):
    """
    获取 Future 所属事件循环。
    :param request_state: 请求状态缓存
    :return: Future 对应的事件循环
    """
    if not request_state:
        return None
    return request_state.get("loop")


def _complete_future_threadsafe(request_state: dict[str, Any], response_data: dict[str, Any]) -> None:
    """
    线程安全地回写 Future 结果。
    :param request_state: 请求状态缓存
    :param response_data: 完整响应数据
    :return: 无
    """
    response_future = request_state.get("future")
    if not response_future or response_future.done():
        return
    future_loop = _resolve_future_loop(request_state)
    if future_loop and not future_loop.is_closed():
        future_loop.call_soon_threadsafe(response_future.set_result, response_data)
        return
    response_future.set_result(response_data)


def _cancel_future_threadsafe(request_state: dict[str, Any]) -> None:
    """
    线程安全地取消 Future。
    :param request_state: 请求状态缓存
    :return: 无
    """
    response_future = request_state.get("future")
    if not response_future or response_future.done():
        return
    future_loop = _resolve_future_loop(request_state)
    if future_loop and not future_loop.is_closed():
        future_loop.call_soon_threadsafe(response_future.cancel)
        return
    response_future.cancel()


def _response_future_matches_connection(
    request_state: dict[str, Any],
    agent_code: str,
    session_id: str,
) -> bool:
    """判断响应 Future 是否属于当前 Agent 和 WebSocket 会话。"""
    expected_agent = request_state.get("agent_code")
    expected_session = request_state.get("session_id")
    return expected_agent == agent_code and (
        not expected_session or expected_session == session_id
    )


class ConnectionManager:
    def __init__(self):
        self.agents = agents

    async def connect(self, agent_code: str, websocket: WebSocket) -> str:
        """注册 Agent 当前连接并返回连接会话 ID。"""
        await websocket.accept()
        session_id = uuid.uuid4().hex
        previous = agent_connection_sessions.get(agent_code)
        agent_connection_sessions[agent_code] = {
            "websocket": websocket,
            "session_id": session_id,
        }
        self.agents[agent_code] = websocket
        agents[agent_code] = websocket
        agent_loops[agent_code] = asyncio.get_running_loop()
        agent_sessions[agent_code] = session_id
        agent_status.setdefault(agent_code, {})
        agent_status[agent_code]["heart_time"] = datetime.now()
        if previous and previous.get("websocket") is not websocket:
            try:
                await previous["websocket"].close(code=4001, reason="Agent新连接已接管")
            except Exception:
                pass
        logger.info(f"Client connected: agent_code={agent_code}, session_id={session_id}")
        return session_id

    async def disconnect(
        self,
        agent_code: str,
        close_code: int,
        session_id: str | None = None,
        websocket: WebSocket | None = None,
    ):
        """仅断开当前会话，避免旧连接清理新连接。"""
        current = agent_connection_sessions.get(agent_code)
        if session_id and (not current or current.get("session_id") != session_id):
            return
        if current and websocket is not None and current.get("websocket") is not websocket:
            return
        if current:
            websocket = current.get("websocket")
            agent_connection_sessions.pop(agent_code, None)
        else:
            websocket = self.agents.get(agent_code)
        self.agents.pop(agent_code, None)
        agents.pop(agent_code, None)
        agent_loops.pop(agent_code, None)
        agent_sessions.pop(agent_code, None)
        # 事件队列随会话清理：移除注册表引用，消费协程处理完队列存量后自然退出
        # （断连前最后上报的运行结果/产物事件仍会被处理落库，不丢数据）。
        _teardown_agent_event_queue(agent_code)
        if websocket is None:
            return
        try:
            logger.info(f"Client disconnected: agent_code={agent_code}, close_code={close_code}")
            await websocket.close(code=close_code)
        except Exception:
            pass

    async def _remove_agent_connection(self, db, agent_code: str) -> None:
        """
        从内存注册表移除 Agent 并回写数据库离线状态。

        主动关闭 WebSocket 是为了让仍阻塞在 receive_text 的端点循环尽快退出，
        由端点 finally 统一取消该 Agent 的等待 Future 并再次回写离线状态（幂等）。
        :param db: 数据库会话
        :param agent_code: Agent 编码
        :return: 无
        """
        agent_status.pop(agent_code, None)
        current = agent_connection_sessions.get(agent_code)
        websocket = current.get("websocket") if current else self.agents.get(agent_code)
        session_id = current.get("session_id") if current else None
        await self.disconnect(agent_code, close_code=1011, session_id=session_id, websocket=websocket)
        await change_agent_status(db, agent_code)
        if websocket is None:
            return
        try:
            # 限时关闭，避免异常连接拖住心跳循环
            await asyncio.wait_for(websocket.close(code=1011), timeout=5)
        except Exception:
            pass

    async def send_heartbeat(self):
        while True:
            try:
                await asyncio.sleep(HEARTBEAT_INTERVAL)  # 每30秒发送一次心跳
                invalid_agent_key = []
                # 顺带清理分片注册表：未凑齐且超时的 event_chunk 组、长时间无完整响应帧的响应分片。
                now_mono = time.monotonic()
                _sweep_stale_event_chunks(now_mono)
                _prune_response_future_chunks(now_mono)
                _prune_orphan_response_chunks(now_mono)
                # 离线判定只依赖"最后一次收到该 Agent 消息的时间"（含 pong，由端点
                # receive 循环刷新），心跳发送侧不再无条件刷新该时间，保证判定真实。
                # 此前"存在未完成请求则跳过判定"的逻辑已移除：AI Worker 在客户端
                # 后台线程执行，pong 不会因任务执行而中断；连接真死时结果也无法
                # 回传，跳过判定只会留下僵尸在线状态（INC00001967826 根因之一）。
                now = datetime.now()
                for k, v in agent_status.items():
                    if not v:
                        continue
                    heart_time = v.get("heart_time")
                    if not heart_time:
                        continue
                    if now - heart_time > timedelta(seconds=HEARTBEAT_OFFLINE_SECONDS):
                        invalid_agent_key.append(k)
                current_db = AsyncSessionLocal()
                try:
                    for agent in invalid_agent_key:
                        last_heart_time = (agent_status.get(agent) or {}).get("heart_time")
                        logger.info(
                            f"agent【{agent}】超过 {HEARTBEAT_OFFLINE_SECONDS} 秒未收到心跳，判定离线 | "
                            f"last_heart_time={last_heart_time}"
                        )
                        await self._remove_agent_connection(current_db, agent)

                    for agent_code, _ in list(self.agents.items()):
                        if self.agents[agent_code].client_state.value == 1:
                            agent_status[agent_code]["heart_status"] = False
                            try:
                                # 限时发送：客户端冻结导致 TCP 缓冲打满时 send_text 可能
                                # 长时间不返回，无超时会挂住整个心跳循环，拖累其余 Agent
                                # 的 ping 发送、离线判定与分片注册表清理。
                                await asyncio.wait_for(
                                    self.agents[agent_code].send_text(
                                        json.dumps({"type": "ping", "status": "ok", "message": "service is alive"})
                                    ),
                                    timeout=HEARTBEAT_SEND_TIMEOUT_SECONDS,
                                )
                            except Exception:
                                # ping 发送失败（含超时）说明连接已不可用，立即移除，不再等待心跳超时
                                logger.warning(f"agent【{agent_code}】心跳发送失败，立即判定离线")
                                await self._remove_agent_connection(current_db, agent_code)
                        else:
                            logger.info(f"客户端{agent_code}已断开连接，从内存中移除")
                            await self._remove_agent_connection(current_db, agent_code)
                finally:
                    await current_db.close()
            except Exception:
                pass


manager = ConnectionManager()


# 这是您的检查函数，它应该是异步的
async def check_dictionary():
    # print("Checking dictionary...")
    # 这里执行您的检查逻辑
    # print(agents)
    # print(response_futures)
    pass
    # ...
    # print("Dictionary check completed.")


# 这是一个后台任务，它会定期调用检查函数
async def background_task():
    while True:
        await check_dictionary()
        await asyncio.sleep(10)  # 等待5秒钟后再次调用检查函数


# 应用启动事件处理器
async def startup_handler(app):
    # 在启动时创建一个后台任务
    # asyncio.create_task(background_task())
    await cleanup_orphan_agent_leases(app)
    asyncio.create_task(manager.send_heartbeat())
    logger.info("Agent manager background task started.")


async def cleanup_orphan_agent_leases(app):
    """服务启动时清理上次进程遗留的 Agent 运行租约（孤儿租约）。

    背景：进程被 OOM Kill 后 active 租约（最长 3900 秒）滞留 Redis 占满
    并发槽位，重启后的重试请求被迫排队等待旧租约自然过期（实测 24 分钟）。
    启动阶段不存在真正运行中的请求，直接清空是安全的；清理异常只记日志，
    不阻塞启动流程。
    """
    try:
        from module_qtr.service.agent_dispatch_service import AgentDispatchService

        redis = app.state.redis
        removed = await AgentDispatchService.cleanup_orphan_active_leases(redis)
        logger.info(f"Agent 孤儿租约启动清理完成: removed={removed}")
    except Exception as exc:
        logger.warning(f"Agent 孤儿租约启动清理失败（不影响启动）: error={exc}")


@agentController.get("/bootstrap/pos-config")
async def get_agent_pos_config(query_db: AsyncSession = Depends(async_get_db)):
    try:
        payload = await AgentBootstrapService.get_pos_config_services(query_db)
        return ResponseUtil.success(data=payload)
    except ValueError as exc:
        logger.warning(exc)
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@agentController.get("/bootstrap/config/{config_key}")
async def get_agent_config_by_key(config_key: str, query_db: AsyncSession = Depends(async_get_db)):
    try:
        payload = await AgentBootstrapService.get_config_services(query_db, config_key)
        return ResponseUtil.success(data=payload)
    except ValueError as exc:
        logger.warning(exc)
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@agentController.websocket("/ws/{agent_code}")
async def websocket_endpoint(agent_code: str, websocket: WebSocket, db: AsyncSession = Depends(async_get_db)):
    """
    处理 Agent WebSocket 长连接。
    :param agent_code: Agent 编码，用于路由请求和回传结果
    :param websocket: 当前 WebSocket 连接
    :param db: 数据库会话
    :return: 无
    """
    # await websocket.accept()
    session_id = await manager.connect(agent_code, websocket)
    # agents[agent_code] = websocket
    agent_obj = AgentModel()
    agent_obj.agent_code = snowIdWorker.get_id()
    agent_obj.agent_code = agent_code
    agent_obj.agent_name = agent_code
    add_agent_result = await AgentService.add_agent_services(db, agent_obj)
    if add_agent_result.is_success:
        logger.info(add_agent_result.message)
    else:
        # logger.warning(add_agent_result.message)
        # logger.info(f'{add_agent_result.message},agent_code:{agent_code}')
        agent_info = await AgentService.get_agent_detail_services(db, agent_code)
        # logger.info(f'agent_info:{agent_info},agent_code:{agent_code}')
        if agent_info:
            agent_info.status = 2
            agent_info.online_time = datetime.now()
            await AgentService.edit_agent_services(db, agent_info)
            logger.info(f"agent:{agent_code} 状态为：{agent_info.status}")

    try:
        while True:
            current_connection = agent_connection_sessions.get(agent_code)
            if (
                not current_connection
                or current_connection.get("session_id") != session_id
                or current_connection.get("websocket") is not websocket
            ):
                logger.info(f"agent {agent_code} 会话已被新连接接管，结束旧 WebSocket 循环")
                break
            current_websocket = websocket
            data = await current_websocket.receive_text()
            agent_status[agent_code]["heart_status"] = True
            agent_status[agent_code]["heart_time"] = datetime.now()
            # 解析接收到的消息
            message_data = json.loads(data)
            logger.debug(f"收到消息：{_summarize_message(message_data)}")
            if message_data.get("type") in ("ping", "pong"):
                agent_status[agent_code]["heart_status"] = True
            elif message_data.get("type") == "grid_register":
                # 生产查询执行节点能力注册：新版 client_new 连接后上报（支持 requestType=10）。
                # 只在「在线 ∩ 已注册」集合内派发，旧版本客户端不上报、永不被选中；断开时移除。
                # 主机名随注册上报，供查询结果展示「本次由哪台节点执行」。
                register_grid_capability(agent_code, message_data.get("hostname") or "")
                logger.info(
                    f"Agent 已注册生产查询执行节点能力: agent={agent_code} "
                    f"version={message_data.get('version', '')} hostname={grid_capable_agents.get(agent_code) or '-'}"
                )
            elif await _enqueue_agent_event(agent_code, message_data):
                # 事件只入队：由该 Agent 的消费协程按序处理，端点循环立即回到
                # receive 继续读 socket——事件处理（含 file_stat 30s 探测）再慢
                # 也不会堵住接收方向，避免与 Agent 发送侧互堵形成心跳死锁。
                continue
            # 检查消息类型是否为分片
            elif message_data.get("type") == "response_chunk":
                # 获取分片信息
                request_id = message_data["request_id"]
                data_chunk = message_data.get("data") or ""
                request_state = response_futures.get(request_id)
                if not request_state:
                    # 等待方已不存在（服务重启/超时/取消/断连清理）：不再直接丢弃，
                    # 攒齐完整响应后写入 Redis 结果缓存，供任务恢复逻辑补写回，
                    # 否则 Agent 断连期间执行成功的任务结果会永久丢失。
                    await _stash_orphan_response_chunk(agent_code, request_id, message_data, current_websocket)
                    continue

                if not _response_future_matches_connection(
                    request_state,
                    agent_code,
                    session_id,
                ):
                    expected_agent = request_state.get("agent_code")
                    expected_session = request_state.get("session_id")
                    logger.warning(
                        f"丢弃错误 Agent 响应分片: request_id={request_id}, current_agent={agent_code}, "
                        f"expected_agent={expected_agent}, current_session={session_id}, "
                        f"expected_session={expected_session}"
                    )
                    continue
                try:
                    index = int(message_data.get("index"))
                    total = int(message_data.get("total"))
                except (TypeError, ValueError):
                    logger.warning(f"响应分片位置不合法: agent={agent_code}, request_id={request_id}")
                    continue
                if total <= 0 or total > RESPONSE_CHUNK_MAX_PIECES or index < 0 or index >= total:
                    logger.warning(
                        f"响应分片范围不合法: agent={agent_code}, request_id={request_id}, index={index}, total={total}"
                    )
                    continue
                # 将分片按 index 存储，允许乱序但拒绝同 index 不同内容。
                if "chunks" not in request_state:
                    request_state["chunks"] = {}
                    request_state["chunks_total"] = total
                    request_state["chunks_chars"] = 0
                    request_state["chunks_first_seen_at"] = time.monotonic()
                if request_state.get("chunks_total") != total:
                    _discard_response_future(request_id, "响应分片总数变更")
                    continue
                old_chunk = request_state["chunks"].get(index)
                if old_chunk is not None:
                    if old_chunk != data_chunk:
                        logger.warning(
                            f"响应重复分片内容不一致: agent={agent_code}, request_id={request_id}, index={index}"
                        )
                        _discard_response_future(request_id, "重复响应分片内容冲突")
                    continue
                next_chars = request_state.get("chunks_chars", 0) + len(data_chunk)
                if next_chars > RESPONSE_CHUNK_MAX_CHARS:
                    _discard_response_future(request_id, "响应分片累计大小超限")
                    continue
                request_state["chunks"][index] = data_chunk
                request_state["chunks_chars"] = next_chars

                # 只有收齐所有分片且末片标记 finished 才组装响应。
                if message_data.get("finished") and len(request_state["chunks"]) >= total:
                    current_finished_request = response_futures.pop(request_id, None)
                    if not current_finished_request:
                        continue
                    try:
                        chunks = current_finished_request.pop("chunks", {})
                        current_finished_request.pop("chunks_total", None)
                        current_finished_request.pop("chunks_chars", None)
                        current_finished_request.pop("chunks_first_seen_at", None)
                        complete_message = "".join(chunks.get(i, "") for i in range(total))
                        response_data = decompress_str_to_dict(complete_message)
                        response_keys = (
                            list(response_data.keys()) if isinstance(response_data, dict) else type(response_data)
                        )
                        response_future = current_finished_request["future"]
                        logger.info(
                            f"收到完整响应，准备回写 Future | agent={agent_code}, request_id={request_id}, "
                            f"future_done={response_future.done() if response_future else None}, "
                            f"response_keys={response_keys}"
                        )
                        if response_future and not response_future.done():
                            _complete_future_threadsafe(current_finished_request, response_data)
                    except Exception as exc:
                        _cancel_future_threadsafe(current_finished_request)
                        logger.warning(f"响应分片组装失败: agent={agent_code}, request_id={request_id}, error={exc}")
                    finally:
                        current_finished_request.pop("chunks", None)
                        current_finished_request.pop("chunks_total", None)
                        current_finished_request.pop("chunks_chars", None)
                        current_finished_request.pop("chunks_first_seen_at", None)
            elif message_data.get("type") == "event_chunk":
                chunk_id = f"{agent_code}:{message_data.get('chunk_id')}"
                now_mono = time.monotonic()
                if chunk_id not in event_chunks:
                    event_chunks[chunk_id] = {"chunks": {}, "total": 0, "first_seen_at": now_mono}
                current_event = event_chunks[chunk_id]
                total = int(message_data.get("total") or 0)
                index = int(message_data.get("index") or 0)
                # 分片数超限视为异常上报（正常事件消息不会超过 EVENT_CHUNK_MAX_PIECES 片），
                # 整组丢弃，防止单个 chunk_id 无限占用内存。
                if total > EVENT_CHUNK_MAX_PIECES or len(current_event["chunks"]) >= EVENT_CHUNK_MAX_PIECES:
                    logger.warning(
                        f"事件分片数超过保护上限，整组丢弃 | agent={agent_code}, chunk_id={chunk_id}, "
                        f"declared_total={total}, received={len(current_event['chunks'])}, "
                        f"max={EVENT_CHUNK_MAX_PIECES}"
                    )
                    event_chunks.pop(chunk_id, None)
                    continue
                current_event["chunks"][index] = message_data.get("data") or ""
                current_event["total"] = max(total, int(current_event.get("total") or 0))
                if (
                    message_data.get("finished")
                    and current_event["total"] > 0
                    and len(current_event["chunks"]) >= current_event["total"]
                ):
                    try:
                        complete_message = "".join(
                            current_event["chunks"].get(i, "") for i in range(current_event["total"])
                        )
                        event_data = decompress_str_to_dict(complete_message)
                        # 分片拼合后同样只入队：截图产物等大事件的处理（file_stat 30s 探测）
                        # 不能占用端点循环，否则 receive 停摆会重演双侧缓冲死锁。
                        if not await _enqueue_agent_event(agent_code, event_data):
                            logger.warning(f"收到未知事件分片类型: {event_data.get('type')}")
                    finally:
                        event_chunks.pop(chunk_id, None)
            else:
                # 如果不是分片消息，则直接处理（这里可以根据需要添加逻辑）
                pass

    except WebSocketDisconnect as e:
        logger.info(f"Agent {agent_code} WebSocket 已断开: {e}")
    except Exception as e:
        logger.exception(e)
        logger.error(f"Error with {agent_code}: connection closed, {e}")
    finally:
        current_session = agent_connection_sessions.get(agent_code)
        owns_connection = bool(
            current_session
            and current_session.get("session_id") == session_id
            and current_session.get("websocket") is websocket
        )
        try:
            for request_id, request_state in list(response_futures.items()):
                if request_state.get("agent_code") != agent_code:
                    continue
                if request_state.get("session_id") not in {"", session_id}:
                    continue
                _cancel_future_threadsafe(request_state)
                response_futures.pop(request_id, None)
            for chunk_key in [
                key for key in event_chunks.keys() if str(key).startswith(f"{agent_code}:") and owns_connection
            ]:
                event_chunks.pop(chunk_key, None)
        except Exception:
            pass
        if owns_connection:
            # 连接退出且仍是当前会话：移除执行节点能力登记（新连接接管时 owns_connection=False，不误删新会话的登记）。
            # 该函数幂等且异常安全，避免中断后续断连清理（否则 agents 残留死连接、在线状态不回写）
            unregister_grid_capability(agent_code)
            await manager.disconnect(
                agent_code,
                close_code=1000,
                session_id=session_id,
                websocket=websocket,
            )
            agent_info = await AgentService.get_agent_detail_services(db, agent_code)
            if agent_info:
                agent_info.status = 1
                agent_info.offline_time = datetime.now()
                await AgentService.edit_agent_services(db, agent_info)
            logger.info(f"Connection closed for agent: {agent_code}, session_id={session_id}")


@agentController.post("/send/{agent_code}")
async def send_message(agent_code: str, request: Request, request_id: str = None):
    """向 Agent 转发命令（跨进程派发的网关端点，Celery worker 回落使用）。

    请求体即命令消息本身（requestType/command 等平铺顶层），与 WS 直发的
    消息体完全一致；query 参数 request_id 可选透传，timeout_seconds 可选
    覆盖等待 Agent 响应的超时（send_message 默认 120s，凭证刷新页面兜底
    等长命令需 300s+）。
    """
    body = await request.json()
    if not isinstance(body, dict):
        return handle_response((AgentResponseEnum.UNKNOWN_EXCEPTION.value, None, "请求体必须是JSON对象"))
    raw_timeout = request.query_params.get("timeout_seconds")
    timeout_seconds: float | None = None
    if raw_timeout not in (None, ""):
        try:
            timeout_seconds = max(float(raw_timeout), 1.0)
        except (TypeError, ValueError):
            timeout_seconds = None
    return await agent_service_send_message(agent_code, body, request_id, timeout_seconds=timeout_seconds)


@agentController.post("/ai-analysis/send/{agent_code}")
async def send_ai_analysis_message(
    agent_code: str,
    payload: AgentAiDispatchRequestModel,
    request: Request,
):
    """
    将 AI 分析请求按 Agent 并发上限排队后发送到本地 Agent。
    :param agent_code: 目标 Agent 编码
    :param payload: AI 分析请求、请求ID和超时参数
    :param request: 当前请求对象，用于读取 Redis
    :return: Agent 响应结果
    """
    try:
        result = await AgentDispatchService.send_ai_analysis_message(
            request.app.state.redis,
            agent_code,
            payload.message,
            payload.request_id,
            payload.timeout_seconds,
        )
        return result
    except Exception as exc:
        logger.exception(exc)
        return handle_response((AgentResponseEnum.UNKNOWN_EXCEPTION.value, None, str(exc)))
