"""SG 附件回写转换：读取本轮目标列现值，按文件名增量上传并保留全部原附件。"""
from dataclasses import dataclass
from typing import Any

from fastapi.concurrency import run_in_threadpool

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.attachment.ticket_sg_attachment_read_service import (
    SgStoredAttachment,
    TicketSgAttachmentReadService,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from utils.log_util import logger


@dataclass
class BitableAttachmentPlan:
    """附件转换计划；演练只消费计划，不读取字节或上传。"""

    existing_tokens: list[str]
    pending: list[SgStoredAttachment]


class TicketBitableAttachmentWritebackService:
    """附件列单一职责服务，不查库、不定位记录、不更新记录。"""

    @classmethod
    def build_plan(
        cls, ticket: Ticket, bitable_field: str, field_meta: dict[str, dict[str, Any]], current_value: Any
    ) -> BitableAttachmentPlan:
        """依据来源附件及本轮现值生成计划；元数据或现值异常时禁止覆盖写入。"""
        meta = field_meta.get(bitable_field) or {}
        types = {str(meta.get("type")), str(meta.get("type_name") or ""), str(meta.get("ui_type") or "")}
        if not types & {"17", "Attachment", "ATTACHMENT"}:
            raise ValueError(f"{bitable_field}: 缺少附件列元数据或目标不是附件列")
        if current_value is not None and not isinstance(current_value, list):
            raise ValueError(f"{bitable_field}: 现值不是附件列表，停止该列回写")
        existing = FeishuBitableUtil.extract_attachment_tokens(current_value)
        if current_value and len(existing) != len(current_value):
            raise ValueError(f"{bitable_field}: 无法完整解析原附件，停止该列回写")
        tokens = list(dict.fromkeys(str(item["fileToken"]) for item in existing))
        names = {str(item.get("name") or "") for item in existing}
        extra = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        raw = extra.get("sg_otrs_attachments") or {}
        items = (raw.get("attachments") or []) if isinstance(raw, dict) else []
        pending: list[SgStoredAttachment] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            attachment = SgStoredAttachment.from_json(item)
            if attachment.name in names:
                continue
            names.add(attachment.name)
            pending.append(attachment)
        return BitableAttachmentPlan(tokens, pending)


    @classmethod
    async def convert(
        cls, *, ticket: Ticket, bitable_field: str, plan: BitableAttachmentPlan,
        sync_config: dict[str, Any], runtime_config: dict[str, Any],
    ) -> list[dict[str, str]] | None:
        """执行已批准写入的附件计划；单文件失败保留原 token 并记录原因，下次可重试。"""
        if not plan.pending:
            return None
        tokens = list(plan.existing_tokens)
        for attachment in plan.pending:
            try:
                content, content_type = await TicketSgAttachmentReadService.fetch_bytes(attachment, sync_config)
                token = await run_in_threadpool(
                    TicketSyncNotifyService.upload_bitable_attachment,
                    app_id=str(runtime_config.get("appId") or ""),
                    app_secret=str(runtime_config.get("appSecret") or ""),
                    app_token=str(runtime_config.get("appToken") or ""),
                    file_bytes=content, filename=attachment.name,
                    content_type=content_type or attachment.content_type or "application/octet-stream",
                )
                tokens.append(token)
                logger.info(
                    f"工单附件素材上传成功: ticket_no={ticket.ticket_no}, field={bitable_field}, "
                    f"name={attachment.name}"
                )
            except Exception as exc:
                logger.warning(
                    f"工单附件回写失败跳过: ticket_no={ticket.ticket_no}, field={bitable_field}, "
                    f"name={attachment.name}, error={exc}"
                )
        if tokens == plan.existing_tokens:
            return None
        return [{"file_token": token} for token in dict.fromkeys(tokens)]
