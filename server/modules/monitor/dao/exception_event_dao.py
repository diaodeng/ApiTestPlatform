from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.monitor.entity.do.exception_event_do import ExceptionEvent
from modules.monitor.util.fingerprint_util import build_fingerprint


class ExceptionEventDao:
    """异常事件聚合表数据访问层（只做数据访问，不做告警规则判定）。"""

    @classmethod
    async def upsert_event(
        cls,
        db: AsyncSession,
        *,
        error_type: str,
        message: str,
        module: str,
        trace_id: str = "",
        stack: str = "",
        now=None,
    ) -> ExceptionEvent:
        """按指纹 upsert 异常事件：已有指纹则累加计数并刷新样例，否则新建一行。

        实现过程：
        1. 计算 error_type+module+归一化消息 的指纹；
        2. 按指纹查询既有记录：命中则 occur_count+1、刷新 last_* 与最近样例；
          未命中则插入新行（并发撞唯一索引时由调用方捕获后忽略，下轮聚合）；
        3. 消息与堆栈样例截断，避免超长堆栈占用存储（完整明细在日志文件）。

        :param db: 异步数据库会话。
        :param error_type: 异常类型名。
        :param message: 原始异常消息。
        :param module: 来源模块标识。
        :param trace_id: 链路追踪 ID（可空）。
        :param stack: 堆栈文本（可空）。
        :param now: 当前时间（缺省取 datetime.now，便于测试注入）。
        :return: upsert 后的异常事件实体。
        """
        from datetime import datetime

        from modules.monitor.util.fingerprint_util import normalize_error_message

        current_time = now or datetime.now()
        fingerprint = build_fingerprint(error_type, message, module)
        normalized = normalize_error_message(message)
        stmt_result = await db.execute(select(ExceptionEvent).where(ExceptionEvent.fingerprint == fingerprint))
        event = stmt_result.scalars().first()
        if event:
            event.occur_count = int(event.occur_count or 0) + 1
            event.last_seen_at = current_time
            event.last_trace_id = str(trace_id or "")
            event.normalized_message = normalized[:500]
            event.sample_message = str(message or "")[:2000]
            event.sample_stack = str(stack or "")[:4000]
            event.resolved_at = None
            event.update_time = current_time
            await db.flush()
            return event

        event = ExceptionEvent(
            fingerprint=fingerprint,
            error_type=str(error_type or "UnknownError")[:200],
            module=str(module or "")[:200],
            normalized_message=normalized[:500],
            sample_message=str(message or "")[:2000],
            sample_stack=str(stack or "")[:4000],
            first_trace_id=str(trace_id or ""),
            last_trace_id=str(trace_id or ""),
            occur_count=1,
            alert_count=0,
            first_seen_at=current_time,
            last_seen_at=current_time,
            resolved_at=None,
            create_time=current_time,
            update_time=current_time,
        )
        db.add(event)
        await db.flush()
        return event

    @classmethod
    async def get_by_fingerprint(cls, db: AsyncSession, fingerprint: str) -> ExceptionEvent | None:
        """按指纹查询异常事件。

        :param db: 异步数据库会话。
        :param fingerprint: 异常指纹。
        :return: 异常事件实体；不存在时返回 None。
        """
        stmt_result = await db.execute(select(ExceptionEvent).where(ExceptionEvent.fingerprint == fingerprint))
        return stmt_result.scalars().first()
