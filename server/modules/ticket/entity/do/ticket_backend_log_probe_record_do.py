"""后端日志探查拉取记录 DO 实体。

页面手动拉取（registerContent=true）成功/部分成功后由服务端落一条记录，
保存拉取参数与产物资源引用（Agent evidlog_ 受控资源），供历史回看与重拉。
只存引用不存内容——产物本体在 Agent 受控目录，过期后查看置灰可重拉。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker


class TicketBackendLogProbeRecord(Base):
    """后端日志探查拉取记录（ticket_backend_log_probe_record）。"""

    __tablename__ = "ticket_backend_log_probe_record"
    __table_args__ = (
        Index("idx_backend_log_probe_record_created", "create_time"),
        Index("idx_backend_log_probe_record_ticket", "ticket_id"),
        Index("idx_backend_log_probe_record_agent", "agent_code"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, nullable=False, unique=True,
                                    default=snowIdWorker.get_id, comment="记录ID（雪花）")
    ticket_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="工单ID（工单tab发起时记录）")
    agent_code: Mapped[str] = mapped_column(String(64), nullable=False,
                                            comment="执行Agent编码（查看须Agent在线且资源未过期）")
    environment: Mapped[str | None] = mapped_column(String(50), nullable=True, comment="拉取时环境标识")
    query_text: Mapped[str | None] = mapped_column(String(512), nullable=True, comment="查询内容（tid或关键字，原样）")
    query_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="tid",
                                            comment="查询模式（tid/keyword）")
    apps: Mapped[str | None] = mapped_column(String(1024), nullable=True,
                                             comment="应用编码列表（逗号分隔；空=默认候选）")
    use_all_apps: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否探测全部注册应用")
    files: Mapped[str | None] = mapped_column(String(2048), nullable=True,
                                              comment="圈定文件名列表（逗号分隔；空=默认集合）")
    context_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="命中行前后上下文行数")
    include_large: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                                comment="是否追加扫描大文件分片（已废止，保留兼容历史记录）")
    deep_scan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                            comment="是否深度探查（文件不限大小/目录不限活性）")
    pod_ips: Mapped[str | None] = mapped_column(String(1024), nullable=True,
                                                comment="实例 IP 白名单（逗号分隔；空=不过滤）")
    date_filter: Mapped[str | None] = mapped_column(String(20), nullable=True,
                                                    comment="日期过滤（YYYY-MM-DD；空=全部文件）")
    max_lines: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="每应用拉取行数上限")
    caps_override: Mapped[dict | None] = mapped_column(JSON, nullable=True, comment="执行参数覆盖（请求级caps快照）")
    pods_result: Mapped[dict | None] = mapped_column(JSON, nullable=True,
                                                     comment="fetch结果pods行摘要（含resourceId/sha256/expires）")
    total_lines: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="总拉取行数")
    total_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, comment="总字节数")
    truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="产物是否因字节上限截断")
    resource_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True,
                                                                 comment="产物最早过期时间（登记时间+TTL）")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="success",
                                        comment="记录状态（success/partial/failed）")
    message: Mapped[str | None] = mapped_column(String(512), nullable=True,
                                                comment="结果说明（失败原因或部分成功提示）")
    create_by: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="操作人")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
