"""工单附件识别结果缓存 DAO。

只封装 ticket_image_recognition_record 的查询与持久化，不处理识别编排、
下载、提示词或视觉调用（那些在 ticket_image_recognition_service）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_image_recognition_do import TicketImageRecognitionRecord


class TicketImageRecognitionDao:
    """工单附件识别结果缓存数据访问层。"""

    @classmethod
    def get_by_content_key_sync(
        cls, db: Session, content_type: str, content_key: str
    ) -> list[TicketImageRecognitionRecord]:
        """
        按内容键查询全部提示词版本的识别记录（同步会话）。
        :param db: 同步数据库会话
        :param content_type: 内容键类型（image_key/file_token）
        :param content_key: 飞书内容键原文
        :return: 识别记录列表（可能多版本，调用方按 prompt_hash 匹配）
        """
        stmt = (
            select(TicketImageRecognitionRecord)
            .where(
                TicketImageRecognitionRecord.content_type == content_type,
                TicketImageRecognitionRecord.content_key == content_key,
            )
            .order_by(TicketImageRecognitionRecord.id.desc())
        )
        return list(db.scalars(stmt).all())

    @classmethod
    async def get_by_content_key_async(
        cls, db: AsyncSession, content_type: str, content_key: str
    ) -> list[TicketImageRecognitionRecord]:
        """
        按内容键查询全部提示词版本的识别记录（异步会话）。
        :param db: 异步数据库会话
        :param content_type: 内容键类型（image_key/file_token）
        :param content_key: 飞书内容键原文
        :return: 识别记录列表（可能多版本，调用方按 prompt_hash 匹配）
        """
        stmt = (
            select(TicketImageRecognitionRecord)
            .where(
                TicketImageRecognitionRecord.content_type == content_type,
                TicketImageRecognitionRecord.content_key == content_key,
            )
            .order_by(TicketImageRecognitionRecord.id.desc())
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    @classmethod
    def create_sync(cls, db: Session, record: TicketImageRecognitionRecord) -> TicketImageRecognitionRecord:
        """
        新增识别记录（同步会话）。唯一键冲突时抛出 IntegrityError，由调用方捕获后重查。
        :param db: 同步数据库会话
        :param record: 待落库的识别记录实体
        :return: 已落库的识别记录实体
        """
        db.add(record)
        db.commit()
        db.refresh(record)
        return record

    @classmethod
    async def create_async(cls, db: AsyncSession, record: TicketImageRecognitionRecord) -> TicketImageRecognitionRecord:
        """
        新增识别记录（异步会话）。唯一键冲突时抛出 IntegrityError，由调用方捕获后重查。
        :param db: 异步数据库会话
        :param record: 待落库的识别记录实体
        :return: 已落库的识别记录实体
        """
        db.add(record)
        await db.commit()
        await db.refresh(record)
        return record

    @classmethod
    def update_result_sync(
        cls,
        db: Session,
        record: TicketImageRecognitionRecord,
        *,
        recognition_status: str,
        extracted_text: str | None,
        extracted_json: dict | None,
        token_usage: dict | None,
        duration_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> TicketImageRecognitionRecord:
        """
        回写识别结果（同步会话）。failed 状态重试成功时复用同一行更新，不新增行。
        :param db: 同步数据库会话
        :param record: 待更新的识别记录实体
        :param recognition_status: 识别状态（success/failed/skipped/unsupported）
        :param extracted_text: 识别文本
        :param extracted_json: 结构化字段
        :param token_usage: token用量
        :param duration_ms: 耗时毫秒
        :param error_code: 失败错误码
        :param error_message: 失败信息（截断）
        :return: 已更新的识别记录实体
        """
        record.recognition_status = recognition_status
        record.extracted_text = extracted_text
        record.extracted_json = extracted_json
        record.token_usage = token_usage
        record.duration_ms = duration_ms
        record.error_code = error_code
        record.error_message = (error_message or "")[:2000] or None
        record.recognized_at = datetime.now() if recognition_status == "success" else None
        record.update_time = datetime.now()
        db.commit()
        db.refresh(record)
        return record

    @classmethod
    async def update_result_async(
        cls,
        db: AsyncSession,
        record: TicketImageRecognitionRecord,
        *,
        recognition_status: str,
        extracted_text: str | None,
        extracted_json: dict | None,
        token_usage: dict | None,
        duration_ms: int,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> TicketImageRecognitionRecord:
        """
        回写识别结果（异步会话）。failed 状态重试成功时复用同一行更新，不新增行。
        :param db: 异步数据库会话
        :param record: 待更新的识别记录实体
        :param recognition_status: 识别状态（success/failed/skipped/unsupported）
        :param extracted_text: 识别文本
        :param extracted_json: 结构化字段
        :param token_usage: token用量
        :param duration_ms: 耗时毫秒
        :param error_code: 失败错误码
        :param error_message: 失败信息（截断）
        :return: 已更新的识别记录实体
        """
        record.recognition_status = recognition_status
        record.extracted_text = extracted_text
        record.extracted_json = extracted_json
        record.token_usage = token_usage
        record.duration_ms = duration_ms
        record.error_code = error_code
        record.error_message = (error_message or "")[:2000] or None
        record.recognized_at = datetime.now() if recognition_status == "success" else None
        record.update_time = datetime.now()
        await db.commit()
        await db.refresh(record)
        return record
