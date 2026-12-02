"""飞书统计指令待确认记录 DAO。

读写两端并存：
- 异步方法：统计指令链路（事件派发消费协程）创建记录、查询过期清理；
- 同步方法：卡片按钮回调（ws 监听线程，同步上下文）占坑确认/取消/取记录。
只做数据访问，不做业务状态机与外部调用。
"""
from datetime import datetime, timedelta

from sqlalchemy import select, update

from config.database import BridgeAsyncSessionLocal, SessionLocal
from modules.ticket.entity.do.ticket_feishu_stats_pending_do import TicketFeishuStatsPending

# 待确认记录有效期（分钟）：超时未确认作废
PENDING_EXPIRE_MINUTES = 10


class TicketFeishuStatsPendingDao:
    """统计指令待确认记录数据访问。"""

    # ------------------------------------------------------------------
    # 异步（事件派发协程）
    # ------------------------------------------------------------------

    @classmethod
    async def create_pending_async(
        cls,
        db,
        *,
        ticket_id: int,
        chat_id: str,
        thread_id: str,
        message_id: str,
        source_code: str,
        sql_text: str,
        variables_json: str,
        snippet_id: str,
        snippet_name: str,
        operator_open_id: str,
        expire_minutes: int = PENDING_EXPIRE_MINUTES,
        export_task_id: int | None = None,
    ) -> TicketFeishuStatsPending:
        """创建待确认记录（flush 取自增主键，commit 由调用方统一提交）。"""
        now = datetime.now()
        record = TicketFeishuStatsPending(
            ticket_id=ticket_id,
            chat_id=chat_id,
            thread_id=thread_id,
            message_id=message_id,
            source_code=source_code,
            sql_text=sql_text,
            variables_json=variables_json,
            snippet_id=snippet_id,
            snippet_name=snippet_name,
            status="pending",
            operator_open_id=operator_open_id,
            export_task_id=export_task_id,
            expire_time=now + timedelta(minutes=expire_minutes),
            create_time=now,
            update_time=now,
        )
        db.add(record)
        await db.flush()
        return record

    @classmethod
    async def get_pending_async(cls, db, record_id: int) -> TicketFeishuStatsPending | None:
        """按 ID 取记录（异步）。"""
        result = await db.execute(
            select(TicketFeishuStatsPending).where(TicketFeishuStatsPending.id == record_id)
        )
        return result.scalar_one_or_none()

    @classmethod
    async def purge_expired_async(cls, db) -> int:
        """清理过期未确认记录（惰性清理，返回清理行数；commit 由调用方提交）。"""
        now = datetime.now()
        result = await db.execute(
            update(TicketFeishuStatsPending)
            .where(TicketFeishuStatsPending.status == "pending", TicketFeishuStatsPending.expire_time < now)
            .values(status="expired", update_time=now)
        )
        return result.rowcount or 0

    # ------------------------------------------------------------------
    # 同步（卡片回调 ws 线程 / 后台执行线程经桥接引擎）
    # ------------------------------------------------------------------

    @staticmethod
    def _mark_status_sync(
        session_factory, record_id: int, from_status: str, to_status: str
    ) -> TicketFeishuStatsPending | None:
        """同步占坑式状态迁移：仅当当前状态为 from_status 时更新为 to_status（防并发双执行）。

        :param session_factory: 同步会话工厂（卡片回调线程用 SessionLocal）
        :return: 迁移成功时返回最新记录；未命中（状态不对/已被并发处理）返回 None
        """
        now = datetime.now()
        with session_factory() as db:
            result = db.execute(
                update(TicketFeishuStatsPending)
                .where(TicketFeishuStatsPending.id == record_id, TicketFeishuStatsPending.status == from_status)
                .values(status=to_status, update_time=now)
            )
            db.commit()
            if not result.rowcount:
                return None
            refreshed = db.execute(select(TicketFeishuStatsPending).where(TicketFeishuStatsPending.id == record_id))
            return refreshed.scalar_one_or_none()

    @classmethod
    def confirm_pending_sync(cls, record_id: int) -> TicketFeishuStatsPending | None:
        """卡片确认：pending → confirmed（乐观占坑，失败说明已被并发处理或状态不对）。"""
        return cls._mark_status_sync(SessionLocal, record_id, "pending", "confirmed")

    @classmethod
    def cancel_pending_sync(cls, record_id: int) -> TicketFeishuStatsPending | None:
        """卡片取消：pending → cancelled。"""
        return cls._mark_status_sync(SessionLocal, record_id, "pending", "cancelled")

    @classmethod
    def set_export_task_id_sync(cls, record_id: int, export_task_id: int) -> None:
        """同步回填关联的批量导数任务 ID（卡片回调线程，主循环提交成功后调用）。"""
        now = datetime.now()
        with SessionLocal() as db:
            db.execute(
                update(TicketFeishuStatsPending)
                .where(TicketFeishuStatsPending.id == record_id)
                .values(export_task_id=export_task_id, update_time=now)
            )
            db.commit()

    @classmethod
    def get_pending_sync(cls, record_id: int) -> TicketFeishuStatsPending | None:
        """按 ID 取记录（同步）。"""
        with SessionLocal() as db:
            result = db.execute(select(TicketFeishuStatsPending).where(TicketFeishuStatsPending.id == record_id))
            return result.scalar_one_or_none()

    # ------------------------------------------------------------------
    # 后台执行线程（桥接专用 NullPool 引擎，见 BridgeAsyncSessionLocal 注释）
    # ------------------------------------------------------------------

    @classmethod
    async def finish_pending_main_loop_async(
        cls,
        db,
        record_id: int,
        *,
        final_status: str,
        summary: str = "",
        error: str = "",
        file_message_id: str = "",
    ) -> None:
        """主循环内回写待确认记录终态（confirmed → executed/failed；复用调用方会话）。"""
        now = datetime.now()
        await db.execute(
            update(TicketFeishuStatsPending)
            .where(TicketFeishuStatsPending.id == record_id, TicketFeishuStatsPending.status == "confirmed")
            .values(
                status=final_status,
                result_summary=str(summary or "")[:500],
                error_message=str(error or "")[:1000],
                file_message_id=str(file_message_id or ""),
                update_time=now,
            )
        )
        await db.commit()

    @classmethod
    async def finish_pending_bridge_async(
        cls,
        record_id: int,
        *,
        status: str,
        result_summary: str = "",
        error_message: str = "",
        file_message_id: str = "",
    ) -> None:
        """执行完成后回写终态（confirmed → executed/failed），走桥接专用 NullPool 引擎。"""
        from sqlalchemy import update as _update

        now = datetime.now()
        async with BridgeAsyncSessionLocal() as db:
            await db.execute(
                _update(TicketFeishuStatsPending)
                .where(TicketFeishuStatsPending.id == record_id, TicketFeishuStatsPending.status == "confirmed")
                .values(
                    status=status,
                    result_summary=str(result_summary or "")[:500],
                    error_message=str(error_message or "")[:1000],
                    file_message_id=str(file_message_id or ""),
                    update_time=now,
                )
            )
            await db.commit()

    @classmethod
    async def get_pending_bridge_async(cls, record_id: int) -> TicketFeishuStatsPending | None:
        """后台执行线程读取记录（桥接专用 NullPool 引擎，与全局引擎隔离）。"""
        async with BridgeAsyncSessionLocal() as db:
            result = await db.execute(
                select(TicketFeishuStatsPending).where(TicketFeishuStatsPending.id == record_id)
            )
            return result.scalar_one_or_none()

