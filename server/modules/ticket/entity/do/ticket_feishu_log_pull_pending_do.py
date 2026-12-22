"""飞书拉日志申请，原消息唯一，确认前不创建日志任务。"""

from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker


class TicketFeishuLogPullPending(Base):
    """保存卡片展示的参数快照及回调归属，支持跨进程幂等。"""

    __tablename__ = "ticket_feishu_log_pull_pending"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, default=snowIdWorker.get_id)
    ticket_id: Mapped[int | None] = mapped_column(BigInteger)
    chat_id: Mapped[str] = mapped_column(String(128))
    thread_id: Mapped[str] = mapped_column(String(128))
    message_id: Mapped[str] = mapped_column(String(128), unique=True)
    card_id: Mapped[str | None] = mapped_column(String(128))
    operator_open_id: Mapped[str] = mapped_column(String(128))
    instruction: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    expire_time: Mapped[datetime] = mapped_column(DateTime)
    record_ids: Mapped[list] = mapped_column(JSON, default=list)
    create_time: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    update_time: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)
