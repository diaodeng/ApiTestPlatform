"""服务端异常采集工具（监控域统一入口）。

职责与边界：
- 提供 record_exception：任意链路捕获到异常后调用，按指纹 upsert 异常事件表；
- 采集自身绝不影响业务：内部吞掉所有异常，只落日志；
- 采集点只落库不发送告警：发送由异常告警扫描任务按配置统一判定（去重窗口/静默时段/黑白名单）。

线程/事件循环模型：
- record_exception_sync：同步入口（Celery worker 线程、同步链路），自建短会话立即关闭；
- record_exception_async：异步入口（FastAPI 异常 handler 等），复用传入会话或自建短会话；
- 两个入口都不抛出异常，调用方无需 try 包裹。
"""

from __future__ import annotations

from typing import Any

from loguru import logger

# 样例字段长度上限（与 DAO 截断口径一致）
_SAMPLE_MESSAGE_MAX = 2000
_SAMPLE_STACK_MAX = 4000


def _extract_error_info(exc: BaseException) -> tuple[str, str, str]:
    """从异常对象提取类型名/消息/堆栈文本。

    实现过程：
    1. 类型名取异常类名（不带模块路径，告警展示友好且指纹稳定）；
    2. 消息取 str(exc)；QTRBaseError 等带 error_code 的异常已在其 __str__ 中体现；
    3. 堆栈用 traceback.format_exception 组装，截断到上限。

    :param exc: 异常对象。
    :return: (error_type, message, stack) 三元组。
    """
    import traceback

    error_type = type(exc).__name__ or "UnknownError"
    message = str(exc or "")[:_SAMPLE_MESSAGE_MAX]
    try:
        stack = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[:_SAMPLE_STACK_MAX]
    except Exception:
        stack = ""
    return error_type, message, stack


def record_exception_sync(
    exc: BaseException,
    *,
    module: str,
    trace_id: str = "",
) -> None:
    """同步入口：采集异常到聚合表（Celery 任务失败分支等同步链路使用）。

    实现过程：
    1. 提取异常信息并落一条 error 日志（日志是兜底，即使采集失败也有痕）；
    2. 自建同步短会话 upsert 异常事件，commit 后关闭；
    3. 任何环节失败只 warning，不影响调用方业务链路。

    :param exc: 捕获到的异常对象。
    :param module: 来源模块标识（建议 celery 任务键或 capture 点名）。
    :param trace_id: 链路追踪 ID（可空）。
    """
    try:
        error_type, message, stack = _extract_error_info(exc)
        logger.error(f"异常采集[同步] | module={module} | error_type={error_type} | trace_id={trace_id} | {message}")
        from config.database import SessionLocal
        from modules.monitor.dao.exception_event_dao import ExceptionEventDao

        with SessionLocal() as db:
            try:
                import asyncio

                # 同步链路复用异步 DAO：临时事件循环驱动（采集低频，建销开销可接受）
                asyncio.run(ExceptionEventDao.upsert_event(
                    db,  # type: ignore[arg-type]
                    error_type=error_type,
                    message=message,
                    module=module,
                    trace_id=trace_id,
                    stack=stack,
                ))
                db.commit()
            except Exception:
                db.rollback()
                raise
    except Exception as collect_exc:
        logger.warning(f"异常采集失败（不影响业务）| module={module} | error={collect_exc}")


async def record_exception_async(
    exc: BaseException,
    *,
    module: str,
    trace_id: str = "",
    db: Any = None,
) -> None:
    """异步入口：采集异常到聚合表（FastAPI 全局异常 handler 等异步链路使用）。

    实现过程：
    1. 提取异常信息并落一条 error 日志；
    2. 复用传入会话（请求链路已有会话时）或自建异步短会话 upsert 异常事件；
      自建会话场景 commit 后立即关闭；复用会话场景只 flush 不 commit（事务语义归请求链路）；
    3. 任何环节失败只 warning，不影响调用方业务链路。

    :param exc: 捕获到的异常对象。
    :param module: 来源模块标识（建议 "api" 或 capture 点名）。
    :param trace_id: 链路追踪 ID（可空）。
    :param db: 可选复用的异步会话；None 时自建短会话。
    """
    try:
        error_type, message, stack = _extract_error_info(exc)
        logger.error(f"异常采集[异步] | module={module} | error_type={error_type} | trace_id={trace_id} | {message}")
        from config.database import loop_bound_session_factory
        from modules.monitor.dao.exception_event_dao import ExceptionEventDao

        if db is not None:
            await ExceptionEventDao.upsert_event(
                db,
                error_type=error_type,
                message=message,
                module=module,
                trace_id=trace_id,
                stack=stack,
            )
            return

        # 自建短会话走循环感知工厂：异常采集可能在任意循环（派发/celery）触发
        async with loop_bound_session_factory()() as own_db:
            try:
                await ExceptionEventDao.upsert_event(
                    own_db,
                    error_type=error_type,
                    message=message,
                    module=module,
                    trace_id=trace_id,
                    stack=stack,
                )
                await own_db.commit()
            except Exception:
                await own_db.rollback()
                raise
    except Exception as collect_exc:
        logger.warning(f"异常采集失败（不影响业务）| module={module} | error={collect_exc}")
