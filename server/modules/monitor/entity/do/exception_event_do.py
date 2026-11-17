from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker


class ExceptionEvent(Base):
    """服务端异常事件聚合表。

    设计说明：
    - 采集点（全局异常 handler / Celery 任务失败分支 / 采集 util）只按指纹 upsert 本表，
      同一类错误聚合为一行，避免高频错误刷爆存储；
    - 告警发送不在采集点执行，由异常告警扫描任务（scheduler_maintenance.scan_exception_alerts）
      按配置（去重窗口 / 静默时段 / 黑白名单）统一判定后发送，采集链路只落库零阻塞；
    - sample_stack 只存最近一次样例截断文本，完整明细仍看 logs/{date}/error-*.log 与
      celery_task_execution_log.exception_info，本表是"发现问题+指路"，不替代日志。
    """

    __tablename__ = "exception_event"
    __table_args__ = (
        # 指纹唯一：upsert 的聚合键；错误修复后可标记解决，复发时清空解决标记重新告警
        Index("uk_exception_event_fingerprint", "fingerprint", unique=True),
        Index("idx_exception_event_last_seen", "last_seen_at"),
        Index("idx_exception_event_error_type", "error_type"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, nullable=False, unique=True, default=snowIdWorker.get_id, comment="事件ID（雪花）"
    )
    fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="异常指纹（error_type+module+归一化消息哈希）"
    )
    error_type: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="异常类型名")
    module: Mapped[str] = mapped_column(
        String(200), nullable=False, default="", comment="来源模块（api/celery任务键/capture点名）"
    )
    normalized_message: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", comment="归一化后的异常消息（指纹口径）"
    )
    sample_message: Mapped[str] = mapped_column(
        Text, nullable=False, default="", comment="最近一次原始异常消息样例（截断）"
    )
    sample_stack: Mapped[str] = mapped_column(Text, nullable=False, default="", comment="最近一次堆栈样例（截断）")
    first_trace_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="首次发生时的链路追踪ID"
    )
    last_trace_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="最近发生时的链路追踪ID"
    )
    occur_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, comment="累计发生次数")
    alert_count: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, comment="累计告警次数")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, comment="首次发生时间")
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, comment="最近发生时间")
    last_alert_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, default=None, comment="最近告警发送时间"
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, default=None, comment="标记解决时间（复发时清空）"
    )
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
    update_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="更新时间")
