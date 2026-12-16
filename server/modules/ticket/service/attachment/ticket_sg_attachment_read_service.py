"""SG 已保存附件的共享读取能力，供详情查看和位表回写复用。"""
from dataclasses import dataclass
from typing import Any

import httpx

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


@dataclass(frozen=True)
class SgStoredAttachment:
    """已落库附件的稳定元信息；JSON 仅在读取边界归一化。"""

    name: str
    size: int = 0
    content_type: str = ""
    media_key: str = ""
    url: str = ""

    @classmethod
    def from_json(cls, item: dict[str, Any]) -> "SgStoredAttachment":
        """将持久化扩展字段转换为附件实体。"""
        return cls(
            name=str(item.get("name") or "attachment.bin"),
            size=int(item.get("size") or 0),
            content_type=str(item.get("contentType") or ""),
            media_key=str(item.get("mediaKey") or "").strip(),
            url=str(item.get("url") or "").strip(),
        )


class TicketSgAttachmentReadService:
    """只读取附件字节，不管理数据库会话及目标表写入。"""

    @classmethod
    async def fetch_bytes(
        cls, attachment: SgStoredAttachment, sync_config: dict[str, Any]
    ) -> tuple[bytes, str]:
        """使用来源应用凭证读取 IM 文件，或下载可直连附件；失败向调用方明确报错。"""
        if attachment.media_key:
            auth = {**dict(sync_config.get("feishuAuth") or {}), **sync_config}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(auth)
            if not app_id or not app_secret:
                raise RuntimeError("飞书来源凭证未配置，无法读取 SG 附件")
            content, content_type = await TicketCommentMediaUrlService.get_uploaded_file_async(
                app_id=app_id, app_secret=app_secret, file_key=attachment.media_key
            )
            if content is None:
                raise RuntimeError("SG 附件读取失败")
            return content, content_type or attachment.content_type
        if attachment.url:
            async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
                response = await client.get(attachment.url)
                response.raise_for_status()
            return response.content, response.headers.get("Content-Type", "").split(";", 1)[0].strip()
        raise RuntimeError("SG 附件缺少有效的 mediaKey 或 URL")
