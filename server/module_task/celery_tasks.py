import asyncio
import inspect
import json
import threading
import traceback
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import quote

from celery.signals import worker_ready
from redis import Redis
from sqlalchemy import update

from config.celery_app import celery_app
from config.database import SessionLocal
from config.env import RedisConfig
from context.request_context import generate_trace_id, request_id_var
from module_hrm.entity.do.report_do import HrmReport
from module_hrm.enums.enums import CaseRunStatus
from module_hrm.service.runner.runner_service import fix_orphan_running_reports
from module_task import scheduler_maintenance, scheduler_promo, scheduler_qtr, scheduler_test  # noqa: F401
from module_task.celery_contract import (
    CELERY_EXECUTE_JOB_TASK,
    CELERY_TICKET_STATUS_SUMMARY_BATCH_TASK,
    CELERY_TICKET_SYNC_DEFERRED_POST_PROCESS_TASK,
    parse_payload_args,
    parse_payload_kwargs,
)
from module_task.celery_job_models import CeleryPeriodicTask, CeleryTaskExecutionLog
from module_task.celery_job_service import CeleryJobService
from module_task.task_register import JOB_REGISTRY
from utils.log_util import logger
from utils.metrics.task_memory import get_task_memory_observer

TASK_LOCK_PREFIX = "celery:task:lock"
TASK_STATE_PREFIX = "celery:task:state"
TASK_STOP_PREFIX = "celery:task:stop"
TASK_HEARTBEAT_SECONDS = 30
TASK_STATE_TTL_SECONDS = 90
WORKER_BOOT_ID = uuid.uuid4().hex


def _build_redis_url(database: int) -> str:
    """
    生成 Redis URL，用于并发互斥锁。

    :param database: Redis 数据库编号。
    :return: Redis URL。
    """
    username = (RedisConfig.redis_username or "").strip()
    password = (RedisConfig.redis_password or "").strip()
    auth = ""
    if username and password:
        auth = f"{quote(username)}:{quote(password)}@"
    elif password:
        auth = f":{quote(password)}@"
    elif username:
        auth = f"{quote(username)}@"
    return f"redis://{auth}{RedisConfig.redis_host}:{RedisConfig.redis_port}/{database}"


def _build_lock_client() -> Redis:
    """
    创建互斥锁 Redis 客户端。

    :return: Redis 客户端实例。
    """
    return Redis.from_url(_build_redis_url(RedisConfig.redis_celery_database), decode_responses=True)


def _build_task_lock_key(task_id: int) -> str:
    """
    构建任务互斥锁键。

    :param task_id: 任务ID。
    :return: Redis 锁键。
    """
    return f"{TASK_LOCK_PREFIX}:{task_id}"


def _build_task_state_key(task_id: int) -> str:
    """
    构建任务运行态心跳键。

    :param task_id: 任务ID。
    :return: Redis 状态键。
    """
    return f"{TASK_STATE_PREFIX}:{task_id}"


def _build_task_stop_key(task_id: int) -> str:
    """
    构建任务停止请求键。

    :param task_id: 任务ID。
    :return: Redis 停止键。
    """
    return f"{TASK_STOP_PREFIX}:{task_id}"


def _parse_runtime_state_timestamp(raw_value: str | None) -> datetime | None:
    """
    解析运行态快照中的时间戳字段。

    :param raw_value: ISO 格式时间字符串。
    :return: 解析后的 datetime，失败时返回 None。
    """
    if not raw_value:
        return None
    try:
        return datetime.fromisoformat(str(raw_value))
    except Exception:
        return None


def _recover_stale_task_lock(lock_client: Redis, task_id: int) -> bool:
    """
    回收已经失联但仍残留的任务锁。

    说明：
    线程模式下任务重启后，业务线程会消失，但 Redis 锁可能仍然保留到 TTL 结束。
    当运行态心跳已经缺失或失效时，这里主动清理锁、状态和停止标记，避免后续调度一直被并发限制拦截。

    :param lock_client: Redis 客户端。
    :param task_id: 任务ID。
    :return: 是否成功识别并清理了失联锁。
    """
    state_key = _build_task_state_key(task_id)
    lock_key = _build_task_lock_key(task_id)
    stop_key = _build_task_stop_key(task_id)
    try:
        raw_state = lock_client.get(state_key)
        if not raw_state:
            lock_client.delete(lock_key, state_key, stop_key)
            return True

        state = json.loads(raw_state)
        if not isinstance(state, dict):
            lock_client.delete(lock_key, state_key, stop_key)
            return True

        if str(state.get("worker_boot_id") or "") != WORKER_BOOT_ID:
            lock_client.delete(lock_key, state_key, stop_key)
            return True

        if str(state.get("status") or "").lower() != "running":
            lock_client.delete(lock_key, state_key, stop_key)
            return True

        heartbeat_at = _parse_runtime_state_timestamp(state.get("heartbeat_at"))
        if heartbeat_at and (datetime.now() - heartbeat_at).total_seconds() > TASK_STATE_TTL_SECONDS:
            lock_client.delete(lock_key, state_key, stop_key)
            return True
    except Exception as exc:
        logger.warning(f"回收任务失联锁失败[{task_id}]：{exc}")
    return False


def _serialize_task_state(
    *,
    task_id: int,
    celery_task_id: str,
    status: str,
    payload: dict,
    started_at: datetime,
) -> str:
    """
    序列化任务运行态快照。

    :param task_id: 任务ID。
    :param celery_task_id: Celery 任务ID。
    :param status: 当前状态。
    :param payload: 原始执行载荷。
    :param started_at: 开始时间。
    :return: JSON 字符串。
    """
    return json.dumps(
        {
            "task_id": task_id,
            "celery_task_id": celery_task_id,
            "status": status,
            "task_name": payload.get("task_name") or "",
            "task_key": payload.get("task_key") or "",
            "queue_name": payload.get("queue_name") or "celery",
            "trigger_type": payload.get("trigger_type") or "scheduler",
            "trace_id": payload.get("trace_id") or "",
            "worker_boot_id": WORKER_BOOT_ID,
            "started_at": started_at.isoformat(),
            "heartbeat_at": datetime.now().isoformat(),
        },
        ensure_ascii=False,
    )


def _refresh_task_runtime_state(
    *,
    lock_client: Redis,
    task_id: int,
    celery_task_id: str,
    payload: dict,
    started_at: datetime,
    stop_event: threading.Event,
    trace_id: str | None = None,
    lock_token: str | None = None,
):
    """
    维护运行态心跳与并发互斥锁续租，用于状态可见性与失联恢复。

    每个心跳周期做两件事：
    1. 刷新 state_key 运行态快照（状态可见性与失联判定依据）；
    2. 若提供 lock_token，则按令牌校验续租 lock_key（仅锁持有者本人可续，
       锁被他人持有时停止续租，保证互斥语义不被本实例破坏）。

    :param lock_client: Redis 客户端。
    :param task_id: 任务ID。
    :param celery_task_id: Celery 任务ID。
    :param payload: 执行载荷。
    :param started_at: 任务开始时间。
    :param stop_event: 停止事件。
    :param trace_id: 日志追踪ID，用于心跳线程日志串联。
    :param lock_token: 并发互斥锁的持有令牌（与获取锁时写入的值一致才能续租）。
    :return: 无返回值。
    """
    token = request_id_var.set(str(trace_id or payload.get("trace_id") or "").strip() or generate_trace_id("job"))
    state_key = _build_task_state_key(task_id)
    lock_key = _build_task_lock_key(task_id)
    heartbeat_seconds = max(10, min(TASK_HEARTBEAT_SECONDS, max(int(payload.get("lock_ttl_seconds") or 30) // 3, 10)))
    state_ttl_seconds = max(TASK_STATE_TTL_SECONDS, heartbeat_seconds * 3)

    try:
        while not stop_event.wait(heartbeat_seconds):
            try:
                lock_client.set(
                    state_key,
                    _serialize_task_state(
                        task_id=task_id,
                        celery_task_id=celery_task_id,
                        status="running",
                        payload=payload,
                        started_at=started_at,
                    ),
                    ex=state_ttl_seconds,
                )
            except Exception as exc:
                logger.warning(f"刷新任务心跳失败[{task_id}]：{exc}")
            # 锁续租：值与令牌一致才续，避免长任务因固定 TTL 过期后被并发批次插入；
            # 校验失败说明锁已被他人持有或已过期，本实例放弃续租（不回写、不抢占）。
            if lock_token:
                try:
                    current_value = lock_client.get(lock_key)
                    if current_value == lock_token:
                        lock_client.expire(lock_key, max(int(payload.get("lock_ttl_seconds") or 30), 30))
                    elif current_value is not None:
                        logger.warning(
                            f"任务锁已被其他实例持有，停止续租[{task_id}]：celery_task_id={celery_task_id}"
                        )
                except Exception as exc:
                    logger.warning(f"续租任务锁失败[{task_id}]：{exc}")
    finally:
        request_id_var.reset(token)


def _execute_job_function(task_key: str, args: list, kwargs: dict):
    """
    执行注册任务函数并兼容异步函数。

    :param task_key: 注册任务键。
    :param args: 位置参数。
    :param kwargs: 位置参数关键字部分。
    :return: 任务执行返回值。
    """
    func = JOB_REGISTRY.get(task_key)
    if not func:
        raise KeyError(f"未注册的任务目标: {task_key}")

    result = func(*args, **kwargs)
    if inspect.isawaitable(result):
        # asyncio.run 每次调用都会新建一个临时事件循环并在结束后销毁。历史方案是
        # 任务前对全局 async_engine dispose 清池，但同一 worker 内多个任务循环交替
        # 共用同一个池：任务运行中途连接失效触发 reconnect 时，会 checkout 到其他
        # 任务循环归还的旧连接，pool_pre_ping 对已销毁旧循环上的 Future 发 ping 仍抛
        # "RuntimeError: Task got Future attached to a different loop"
        # （2026-10-01 首现、2026-12-17 refresh_credentials 每小时整点必现）。
        # 因此定时任务异步会话统一改用 NullPool 专用引擎 JobAsyncSessionLocal
        # （连接即用即建、用完即关，物理上消除跨循环复用）；此处 dispose 保留，
        # 清掉历史上可能残留在全局池中的旧循环连接，兜底 API 进程内非任务链路。
        async def _run_with_fresh_pool():
            from config.database import async_engine

            await async_engine.dispose()
            return await result

        return asyncio.run(_run_with_fresh_pool())
    return result


def _execute_job_inline(
    payload: dict,
    started_at: datetime,
    lock_token: str | None = None,
    lock_acquired: bool = False,
) -> dict:
    """
    在当前 Worker 线程内直接执行任务。

    :param payload: 任务执行载荷。
    :param started_at: 任务开始时间。
    :param lock_token: 外层已获取的并发互斥锁令牌，心跳线程据此续租。
    :param lock_acquired: 外层是否成功获取了并发互斥锁。
    :return: 统一结果字典。
    """
    task_id = int(payload.get("task_id") or 0)
    celery_task_id = str(payload.get("celery_task_id") or "")
    lock_client = _build_lock_client()
    stop_event = threading.Event()
    heartbeat_thread = None

    try:
        state_key = _build_task_state_key(task_id)
        lock_client.set(
            state_key,
            _serialize_task_state(
                task_id=task_id,
                celery_task_id=celery_task_id,
                status="running",
                payload=payload,
                started_at=started_at,
            ),
            ex=max(TASK_STATE_TTL_SECONDS, 90),
        )
        heartbeat_thread = threading.Thread(
            target=_refresh_task_runtime_state,
            kwargs={
                "lock_client": lock_client,
                "task_id": task_id,
                "celery_task_id": celery_task_id,
                "payload": payload,
                "started_at": started_at,
                "stop_event": stop_event,
                "trace_id": payload.get("trace_id"),
                "lock_token": lock_token if lock_acquired else None,
            },
            daemon=True,
        )
        heartbeat_thread.start()

        args = parse_payload_args(payload.get("args_json"))
        kwargs = parse_payload_kwargs(payload.get("kwargs_json"))
        kwargs["_task_id"] = task_id
        _execute_job_function(task_key=str(payload.get("task_key") or ""), args=args, kwargs=kwargs)
        finished_at = datetime.now()
        return {
            "status": "success",
            "message": "任务执行成功",
            "exception_info": "",
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
        }
    except BaseException as exc:
        finished_at = datetime.now()
        status = "revoked" if str(exc.__class__.__name__) in {"TaskRevokedError", "SoftTimeLimitExceeded"} else "failed"
        message = "任务已手动终止" if status == "revoked" else "任务执行失败"
        return {
            "status": status,
            "message": message,
            "exception_info": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
        }
    finally:
        stop_event.set()
        try:
            if heartbeat_thread:
                heartbeat_thread.join(timeout=1)
        except Exception:
            pass
        try:
            state_key = _build_task_state_key(task_id)
            lock_key = _build_task_lock_key(task_id)
            stop_key = _build_task_stop_key(task_id)
            lock_client.delete(state_key, lock_key, stop_key)
        except Exception as exc:
            logger.warning(f"清理任务运行态失败[{task_id}]：{exc}")


def _update_task_status(
    task_id: int,
    *,
    status: str,
    message: str,
    duration_ms: int | None = None,
    add_run_count: int = 0,
    set_last_run_at: bool = False,
):
    """
    更新任务最近执行状态。

    :param task_id: 任务ID。
    :param status: 状态字符串。
    :param message: 状态说明。
    :param duration_ms: 执行耗时毫秒。
    :param add_run_count: 增加执行计数。
    :param set_last_run_at: 是否更新最近开始执行时间。
    :return: 无返回值。
    """
    session = SessionLocal()
    try:
        payload = {
            "last_status": status,
            "last_message": message,
            "update_time": datetime.now(),
        }
        if duration_ms is not None:
            payload["last_duration_ms"] = duration_ms
        if set_last_run_at:
            payload["last_run_at"] = datetime.now()

        if add_run_count > 0:
            stmt = (
                update(CeleryPeriodicTask)
                .where(CeleryPeriodicTask.task_id == task_id)
                .values(
                    **payload,
                    run_count=CeleryPeriodicTask.run_count + add_run_count,
                )
            )
            session.execute(stmt)
        else:
            session.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task_id).update(payload)
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception(f"更新任务状态失败[{task_id}]：{exc}")
    finally:
        session.close()


def _build_execution_log_fields(
    payload: dict,
    *,
    celery_task_id: str,
    status: str,
    message: str,
    exception_info: str,
    started_at: datetime,
    finished_at: datetime | None = None,
) -> dict:
    """
    构建任务执行日志字段。

    :param payload: Celery 执行载荷。
    :param celery_task_id: Celery Task UUID。
    :param status: 执行状态。
    :param message: 执行消息。
    :param exception_info: 异常信息。
    :param started_at: 开始时间。
    :param finished_at: 结束时间，运行中任务可为空。
    :return: 日志字段字典。
    """
    fields = {
        "task_id": int(payload.get("task_id") or 0),
        "owner_type": str(payload.get("owner_type") or "sys"),
        "task_name": str(payload.get("task_name") or ""),
        "task_key": str(payload.get("task_key") or ""),
        "queue_name": str(payload.get("queue_name") or "celery"),
        "trigger_type": str(payload.get("trigger_type") or "scheduler"),
        "celery_task_id": celery_task_id,
        "trace_id": str(payload.get("trace_id") or "").strip() or None,
        "schedule_desc": str(payload.get("schedule_desc") or ""),
        "status": status,
        "message": message,
        "exception_info": exception_info or "",
        "args_json": str(payload.get("args_json") or "[]"),
        "kwargs_json": str(payload.get("kwargs_json") or "{}"),
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": int((finished_at - started_at).total_seconds() * 1000) if finished_at else None,
    }
    return fields


def _create_execution_log(
    payload: dict,
    *,
    celery_task_id: str,
    status: str,
    message: str,
    exception_info: str,
    started_at: datetime,
    finished_at: datetime | None = None,
) -> int | None:
    """
    新建任务执行日志。

    :param payload: Celery 执行载荷。
    :param celery_task_id: Celery Task UUID。
    :param status: 执行状态。
    :param message: 执行消息。
    :param exception_info: 异常信息。
    :param started_at: 开始时间。
    :param finished_at: 结束时间，运行中任务可为空。
    :return: 新建日志的主键 ID，创建失败返回 None（后续按主键更新时据此跳过）。
    """
    session = SessionLocal()
    try:
        row = CeleryTaskExecutionLog(
            **_build_execution_log_fields(
                payload,
                celery_task_id=celery_task_id,
                status=status,
                message=message,
                exception_info=exception_info,
                started_at=started_at,
                finished_at=finished_at,
            ),
            create_time=started_at,
        )
        session.add(row)
        session.commit()
        # 方案C：执行日志后续更新一律按本次插入行的主键定位，
        # 避免"按 (task_id, owner_type, celery_task_id) 三键批量更新"
        # 在消息重投递等场景下把同键的其他记录（如 skipped 行）整行覆盖。
        # ⚠️ 主键列名是 log_id（非 id），写错会在终态更新时 AttributeError 导致日志永久卡 running。
        return row.log_id
    except Exception as exc:
        session.rollback()
        logger.exception(f"写入任务日志失败[{payload.get('task_id')}]：{exc}")
        return None
    finally:
        session.close()


def _update_execution_log(
    payload: dict,
    *,
    execution_log_id: int | None,
    celery_task_id: str,
    status: str,
    message: str,
    exception_info: str,
    started_at: datetime,
    finished_at: datetime,
):
    """
    更新任务执行日志。

    :param payload: Celery 执行载荷。
    :param execution_log_id: 本次执行创建的日志主键 ID；为 None 时降级按业务键兜底更新。
    :param celery_task_id: Celery Task UUID。
    :param status: 执行状态。
    :param message: 执行消息。
    :param exception_info: 异常信息。
    :param started_at: 开始时间。
    :param finished_at: 结束时间。
    :return: 无返回值。
    """
    session = SessionLocal()
    try:
        update_fields = _build_execution_log_fields(
            payload,
            celery_task_id=celery_task_id,
            status=status,
            message=message,
            exception_info=exception_info,
            started_at=started_at,
            finished_at=finished_at,
        )
        # 主键定位优先（精确更新本次执行自己的日志行）；
        # 历史兼容：主键缺失（如旧记录降级场景）才按业务键过滤，且强制叠加
        # "尚未终态"（finished_at 为空）条件，防止把同键历史记录整行覆盖。
        if execution_log_id:
            # 主键定位（精确更新本次执行自己的日志行）
            target_id = execution_log_id
        else:
            # 历史兼容降级：主键缺失才按业务键过滤出"尚未终态"的最新一行
            # （⚠️ Query.update() 不支持带 limit，必须先查出主键再按主键更新），
            # 防止把同键历史记录整行覆盖。
            fallback_row = (
                session.query(CeleryTaskExecutionLog.log_id)
                .filter(
                    CeleryTaskExecutionLog.task_id == int(payload.get("task_id") or 0),
                    CeleryTaskExecutionLog.owner_type == str(payload.get("owner_type") or "sys"),
                    CeleryTaskExecutionLog.celery_task_id == celery_task_id,
                    CeleryTaskExecutionLog.finished_at.is_(None),
                )
                .order_by(CeleryTaskExecutionLog.log_id.desc())
                .first()
            )
            target_id = fallback_row[0] if fallback_row else None

        updated_count = 0
        if target_id:
            updated_count = (
                session.query(CeleryTaskExecutionLog)
                .filter(CeleryTaskExecutionLog.log_id == target_id)
                .update(update_fields)
            )
        if not updated_count:
            session.add(
                CeleryTaskExecutionLog(
                    **update_fields,
                    create_time=started_at,
                )
            )
        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception(f"更新任务日志失败[{payload.get('task_id')}]：{exc}")
    finally:
        session.close()


@celery_app.task(name=CELERY_EXECUTE_JOB_TASK, bind=True, ignore_result=True)
def execute_registered_job(self, payload: dict):
    """
    Celery Worker 统一任务执行入口。

    :param self: Celery task 实例（bind=True 自动注入）。
    :param payload: 任务执行载荷。
    :return: 执行结果摘要。
    """
    payload = dict(payload or {})
    trace_id = str(payload.get("trace_id") or "").strip() or generate_trace_id("job")
    token = request_id_var.set(trace_id)
    task_id = int(payload.get("task_id") or 0)
    allow_concurrent = bool(payload.get("allow_concurrent"))
    lock_ttl_seconds = int(payload.get("lock_ttl_seconds") or 3600)
    lock_token = uuid.uuid4().hex
    lock_key = _build_task_lock_key(task_id)
    state_key = _build_task_state_key(task_id)
    stop_key = _build_task_stop_key(task_id)
    lock_client = None
    lock_acquired = False
    started_at = datetime.now()
    runtime_client = None
    memory_observer = get_task_memory_observer()
    memory_observation = None
    memory_context = {
        "task_id": task_id,
        "celery_task_id": self.request.id,
        "trace_id": trace_id,
        "task_key": payload.get("task_key"),
        "task_family": str(payload.get("task_key") or "registered_job").split(".")[-1],
        "queue_name": payload.get("queue_name"),
        "owner_type": payload.get("owner_type"),
        "trigger_type": payload.get("trigger_type"),
    }

    try:
        payload = dict(payload)
        payload["trace_id"] = trace_id
        payload["celery_task_id"] = self.request.id
        # 本次执行创建的 running 日志主键；赋值前抛异常时保持 None，终态更新降级按业务键+未终态过滤兜底
        running_log_id = None
        memory_observation = memory_observer.start(memory_context)

        if not allow_concurrent:
            lock_client = _build_lock_client()
            lock_acquired = bool(lock_client.set(lock_key, lock_token, nx=True, ex=max(lock_ttl_seconds, 30)))
            if not lock_acquired:
                if _recover_stale_task_lock(lock_client, task_id):
                    lock_acquired = bool(lock_client.set(lock_key, lock_token, nx=True, ex=max(lock_ttl_seconds, 30)))
                if not lock_acquired:
                    finished_at = datetime.now()
                    duration_ms = int((finished_at - started_at).total_seconds() * 1000)
                    _update_task_status(
                        task_id,
                        status="skipped",
                        message="任务并发冲突，已跳过",
                        duration_ms=duration_ms,
                        add_run_count=1,
                    )
                    _create_execution_log(
                        payload=payload,
                        celery_task_id=self.request.id,
                        status="skipped",
                        message="任务并发冲突，已跳过",
                        exception_info="已有同任务实例在执行",
                        started_at=started_at,
                        finished_at=finished_at,
                    )
                    return {"status": "skipped"}

        if not allow_concurrent:
            lock_client = lock_client or _build_lock_client()
            lock_acquired = True
        else:
            lock_acquired = False

        _update_task_status(
            task_id,
            status="running",
            message="任务开始执行",
            set_last_run_at=True,
        )
        running_log_id = _create_execution_log(
            payload=payload,
            celery_task_id=self.request.id,
            status="running",
            message="任务开始执行",
            exception_info="",
            started_at=started_at,
        )
        runtime_client = lock_client or _build_lock_client()

        logger.info(f"任务在线程内直接执行[{task_id}]")
        result = _execute_job_inline(
            payload=payload,
            started_at=started_at,
            lock_token=lock_token,
            lock_acquired=lock_acquired,
        )

        if result is None:
            result = {
                "status": "failed",
                "message": "任务执行失败",
                "exception_info": "子进程未返回结果",
                "started_at": started_at.isoformat(),
                "finished_at": datetime.now().isoformat(),
            }

        finished_at = datetime.fromisoformat(result["finished_at"])
        duration_ms = int((finished_at - started_at).total_seconds() * 1000)
        final_status = str(result.get("status") or "failed")
        final_message = str(result.get("message") or "")
        final_exception = str(result.get("exception_info") or "")
        if memory_observation:
            memory_observer.finish(memory_context, memory_observation, final_status)
            memory_observation = None
        if final_status != "success":
            logger.error(
                f"任务执行结束[{task_id}]，状态={final_status}，消息={final_message}，异常={final_exception}"
            )

        _update_task_status(
            task_id,
            status=final_status,
            message=final_message,
            duration_ms=duration_ms,
            add_run_count=1,
        )
        _update_execution_log(
            payload=payload,
            execution_log_id=running_log_id,
            celery_task_id=self.request.id,
            status=final_status,
            message=final_message,
            exception_info=final_exception,
            started_at=started_at,
            finished_at=finished_at,
        )
        if final_status == "success":
            return {"status": "success"}
        if final_status == "revoked":
            return {"status": "revoked"}
        if final_status == "skipped":
            return {"status": "skipped"}
        return {"status": final_status}
    except Exception as exc:
        finished_at = datetime.now()
        duration_ms = int((finished_at - started_at).total_seconds() * 1000)
        logger.exception(f"任务执行失败[{task_id}]：{exc}")
        # 异常采集：定时任务失败统一进异常事件表（采集自身吞异常，不影响原失败处理链路）
        try:
            from modules.monitor.util.exception_capture_util import record_exception_sync

            record_exception_sync(
                exc,
                module=str(payload.get("task_key") or "celery"),
                trace_id=trace_id,
            )
        except Exception as collect_exc:
            logger.warning(f"任务异常采集调用失败[{task_id}]：{collect_exc}")
        if memory_observation:
            memory_observer.finish(memory_context, memory_observation, "failed")
            memory_observation = None
        _update_task_status(
            task_id,
            status="failed",
            message=f"任务执行失败: {exc}",
            duration_ms=duration_ms,
            add_run_count=1,
        )
        _update_execution_log(
            payload=payload,
            execution_log_id=running_log_id,
            celery_task_id=self.request.id,
            status="failed",
            message="任务执行失败",
            exception_info=str(exc),
            started_at=started_at,
            finished_at=finished_at,
        )
        raise
    finally:
        try:
            if lock_client and lock_acquired:
                lock_client.delete(lock_key)
            if runtime_client:
                runtime_client.delete(state_key, stop_key)
        except Exception as exc:
            logger.warning(f"释放任务锁失败[{task_id}]：{exc}")
        finally:
            if memory_observation:
                memory_observer.finish(memory_context, memory_observation, "failed")
            request_id_var.reset(token)


@celery_app.task(name=CELERY_TICKET_SYNC_DEFERRED_POST_PROCESS_TASK, bind=True, ignore_result=True)
def run_ticket_sync_deferred_post_process_task(
    self,
    sync_payload: dict[str, Any],
    current_user_payload: dict[str, Any],
    sync_scene: str = "external_sync",
    trace_id: str | None = None,
):
    """
    执行工单外部同步延后后处理任务（AI、自动化、群推送）。

    :param self: Celery task 实例（bind=True 自动注入）。
    :param sync_payload: 外部同步请求载荷字典。
    :param current_user_payload: 当前用户字典。
    :param sync_scene: 同步触发场景，支持 external_sync/remote_pull。
    :param trace_id: 日志追踪ID，用于串联入库请求与延后后处理。
    :return: 执行摘要。
    """
    resolved_trace_id = str(trace_id or "").strip() or generate_trace_id("ticket-sync")
    token = request_id_var.set(resolved_trace_id)
    ticket_no = str(sync_payload.get("ticketNo") or sync_payload.get("ticket_no") or "").strip()
    try:
        from modules.ticket.service.sync.ticket_sync_post_process_service import TicketSyncPostProcessService
        from modules.ticket.util.ticket_dispatch_dedup_util import (
            extract_sync_payload_snapshot_hash,
            try_claim_dispatch_execution,
        )

        # 任务入口执行标记：同键（工单+场景+快照）并发到达的多份任务只有第一份执行，
        # 其余直接跳过。标记 TTL 仅 60 秒，只拦并发窗口；正常任务执行完毕后标记自然过期，
        # 后续同步（新内容/新窗口）不受影响。Redis 异常按放行处理，业务层幂等兜底。
        snapshot_hash = extract_sync_payload_snapshot_hash(sync_payload)
        if not try_claim_dispatch_execution(ticket_no, sync_scene, snapshot_hash):
            logger.info(
                f"Celery延后后处理任务命中并发执行标记跳过: ticket_no={ticket_no or '-'}, "
                f"sync_scene={sync_scene}, snapshot_hash={snapshot_hash or '-'}, "
                f"task_id={self.request.id}, reason=同键任务已在执行（60秒窗口内）"
            )
            return {"status": "skipped", "ticketNo": ticket_no or None, "reason": "duplicate_dispatch"}

        logger.info(
            f"Celery接收外部工单延后后处理任务: ticket_no={ticket_no or '-'}, "
            f"sync_scene={sync_scene}, task_id={self.request.id}"
        )
        TicketSyncPostProcessService.run_deferred_sync_post_process(sync_payload, current_user_payload, sync_scene)
        return {"status": "success", "ticketNo": ticket_no or None}
    except Exception as exc:
        logger.exception(
            f"Celery执行外部工单延后后处理失败: "
            f"ticket_no={ticket_no or '-'}, sync_scene={sync_scene}, error={exc}"
        )
        return {"status": "failed", "ticketNo": ticket_no or None, "error": str(exc)}
    finally:
        request_id_var.reset(token)


@celery_app.task(name=CELERY_TICKET_STATUS_SUMMARY_BATCH_TASK, bind=True, ignore_result=True)
def run_ticket_status_summary_batch_task(
    self,
    task_payload: dict[str, Any],
    current_user_payload: dict[str, Any],
):
    """
    执行按筛选条件批量生成工单状态一句话总结任务。

    :param self: Celery task 实例（bind=True 自动注入）。
    :param task_payload: 任务载荷（ticketIds + 可选 Provider/模型/提示词覆盖）。
    :param current_user_payload: 受理时的当前用户载荷字典。
    :return: 执行摘要。
    """
    count = len(task_payload.get("ticketIds") or [])
    try:
        from modules.ticket.service.ai.ticket_status_summary_service import TicketStatusSummaryService

        logger.info(
            f"Celery接收状态总结批量任务: count={count}, task_id={self.request.id}"
        )
        TicketStatusSummaryService.run_summary_batch_task(task_payload, current_user_payload)
        return {"status": "success", "count": count}
    except Exception as exc:
        logger.exception(f"Celery执行状态总结批量任务失败: count={count}, error={exc}")
        return {"status": "failed", "count": count, "error": str(exc)}


@worker_ready.connect
def _recover_stale_job_locks_on_worker_ready(**kwargs):
    """
    在 Celery Worker 启动完成后回收失联任务锁，并顺带收敛存量孤儿报告。

    失联任务回收：查 DB 中 last_status=running 的任务，运行态心跳键已失效的
    （实例死亡后无人续租）清理锁并置 failed——保证服务重启后任务状态不永久卡 running。

    孤儿报告收敛：服务重启意味着所有在途手动执行/定时用例执行的实例已死，
    报告会卡在 running；此处扫一遍 running 报告，心跳已过期的直接修正为已终止
    （fix_orphan_running_reports 内部含 90s 心跳 TTL 保护窗，重启过快不会误判
    刚创建的报告）。日常兜底由报告列表查询惰性收敛承接，此处只管重启后存量。

    :param kwargs: Celery 信号上下文参数。
    :return: 无返回值。
    """
    try:
        with SessionLocal() as session:
            for owner_type in ("sys", "qtr"):
                CeleryJobService._recover_stale_running_tasks(
                    query_db=session,
                    owner_type=owner_type,
                    data_scope_sql=True,
                )
    except Exception as exc:
        logger.warning(f"Worker 启动时回收任务锁失败：{exc}")

    # 孤儿报告收敛：fix_orphan_running_reports 是 async 函数，钩子为同步上下文，
    # 用独立事件循环执行（worker 主循环尚未接管，无运行中循环冲突）
    try:
        with SessionLocal() as session:
            running_reports = (
                session.query(HrmReport)
                .filter(HrmReport.status == CaseRunStatus.running.value)
                .all()
            )
        if running_reports:
            fixed = asyncio.run(
                fix_orphan_running_reports(running_reports, operator="服务重启恢复")
            )
            if fixed:
                logger.info(f"Worker 启动孤儿报告收敛完成：修正 {fixed} 条")
    except Exception as exc:
        logger.warning(f"Worker 启动时孤儿报告收敛失败：{exc}")
