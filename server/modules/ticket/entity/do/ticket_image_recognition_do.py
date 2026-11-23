"""工单附件识别结果缓存 DO 实体。

一次附件识别（图片或后续扩展的文档类型）结果按飞书内容键缓存一行：
唯一键 (content_type, content_key, prompt_hash) 保证同一附件同提示词只识别一次，
后续 AI 链路（统一提取/分类/深度分析）读 extracted_text 文本注入，不再消耗视觉 token。
识别与分析解耦：识别用视觉模型（一次性），分析仍用现有纯文本模型。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from config.sqlalchemy_types import long_text_type
from utils.snowflake import snowIdWorker


class TicketImageRecognitionRecord(Base):
    """工单附件识别结果缓存（ticket_image_recognition_record）。"""

    __tablename__ = "ticket_image_recognition_record"
    __table_args__ = (
        # 同附件同提示词只识别一次（并发撞键时由调用方捕获冲突后重查成功记录）
        UniqueConstraint("content_type", "content_key", "prompt_hash", name="uk_image_recog_key"),
        # 按工单聚合（首次识别归属）
        Index("idx_image_recog_ticket", "ticket_id"),
        # 按状态统计（失败重试扫描用）
        Index("idx_image_recog_status", "recognition_status"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, nullable=False, unique=True, default=snowIdWorker.get_id, comment="记录ID（雪花）"
    )
    ticket_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, comment="首次识别时所属工单ID（同键被其他工单引用时直接复用不更新）"
    )
    content_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="内容键类型: image_key/file_token"
    )
    content_key: Mapped[str] = mapped_column(
        String(256), nullable=False, comment="飞书内容键原文（image_key/fileToken）"
    )
    content_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="附件字节SHA256（同键异内容防御与审计）"
    )
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="", comment="来源: bitable_attachment/comment_message/comment_uploaded"
    )
    file_name: Mapped[str] = mapped_column(
        String(256), nullable=False, default="", comment="原始文件名（仅展示）"
    )
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="附件字节数")
    mime_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="MIME类型（image/png等）"
    )
    recognition_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="success", comment="识别状态: success/failed/skipped/unsupported"
    )
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="失败错误码")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败信息（截断）")
    extracted_text: Mapped[str | None] = mapped_column(
        long_text_type(), nullable=True, comment="识别文本（注入AI的最终形态，Markdown行式）"
    )
    extracted_json: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="结构化字段（storeNo/machineNo/timeText/orderNo/errorText/tableText/other）"
    )
    provider_code: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="识别所用Provider编码"
    )
    model_name: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", comment="识别所用模型名"
    )
    prompt_hash: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="提示词指纹（promptCode+promptContent+provider+model）"
    )
    token_usage: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="token用量（prompt_tokens/completion_tokens/total_tokens）"
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="识别耗时毫秒数")
    recognized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="识别完成时间")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="创建时间")
    update_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="更新时间")
