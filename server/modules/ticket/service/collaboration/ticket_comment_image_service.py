"""
工单评论图片上传服务：把评论输入区提交的图片即时上传飞书换取 image_key。

设计要点（与评论媒体临时链接服务同构，平台不落地任何图片文件）：
- web 评论输入区选择/粘贴/拖拽图片后，前端立即调用评论图片上传接口，本服务
  校验类型与大小后转传飞书 im/v1/images（image_type=message），返回 image_key
  交由前端随评论 attachments 一并提交（comment_images）；
- image_key 随评论持久化（comment_images / media_content.post_media，JSON 字符串），
  本地查看走 GET /im/v1/images/{image_key} 直连下载（应用自传图可用，无需 message_id），
  出站同步构建 post 富文本 img 元素回帖到工单群话题；
- 鉴权复用消息同步/媒体链接同一套飞书应用配置（feishuAuth/groupPush），无需额外配置；
- 内部评论（is_internal=true）不外发，无法安全承载图片，发布链路已直接拦截。
"""
import json
from typing import Any

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketCommentImageService:
    """工单评论图片校验与飞书上传（上传即换 image_key，不落地文件）。"""

    # 允许的图片 MIME 类型与默认扩展名（与飞书 im/v1/images 支持的类型对齐）
    ALLOWED_CONTENT_TYPES: dict[str, str] = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/bmp": "bmp",
        "image/gif": "gif",
    }
    # 单图大小上限（字节）；飞书 im/v1/images 接口硬限制 10MB，此处同值前置拦截
    MAX_IMAGE_BYTES = 10 * 1024 * 1024
    # 单条评论最大图片数（post 富文本以每图一行元素承载，上限为产品约定值）
    MAX_IMAGES_PER_COMMENT = 9

    @classmethod
    def validate_comment_image(cls, *, image_bytes: bytes, filename: str, content_type: str) -> str:
        """
        校验评论图片的类型与大小（纯校验，无副作用）。

        :param image_bytes: 图片二进制内容。
        :param filename: 原始文件名（截图粘贴场景可能为空或 image.png）。
        :param content_type: 前端提供的 MIME 类型。
        :return: 归一化的图片扩展名（如 png）。
        :raises ValueError: 类型不支持或超出大小限制时抛出，消息可直接展示给用户。
        """
        if not image_bytes:
            raise ValueError("图片内容为空")
        if len(image_bytes) > cls.MAX_IMAGE_BYTES:
            raise ValueError("图片不能超过 10MB")
        normalized_type = str(content_type or "").strip().lower().split(";")[0]
        extension = cls.ALLOWED_CONTENT_TYPES.get(normalized_type)
        if not extension:
            # MIME 缺失或不可信时按扩展名兜底识别（截图粘贴通常无可靠 MIME）
            lower_name = str(filename or "").lower()
            for known_ext in ("jpg", "jpeg", "png", "webp", "bmp", "gif"):
                if lower_name.endswith(f".{known_ext}"):
                    extension = "jpg" if known_ext == "jpeg" else known_ext
                    break
        if not extension:
            raise ValueError("仅支持 jpg/png/webp/bmp/gif 格式图片")
        return extension

    @classmethod
    async def upload_image_for_comment_async(
        cls,
        db,
        *,
        image_bytes: bytes,
        filename: str,
        content_type: str,
    ) -> dict[str, Any]:
        """
        上传评论图片到飞书并返回 image_key（异步主方法，事件循环内可直接 await）。

        实现过程：类型/大小校验 → 复用媒体链接服务的凭证解析（feishuAuth/groupPush
        同一套配置）→ 调 TicketSyncNotifyService.upload_feishu_image_async 转传飞书
        → 返回 image_key；平台全程不落地图片文件。

        :param db: 异步数据库会话（用于读取同步配置中的飞书应用凭证）。
        :param image_bytes: 图片二进制内容。
        :param filename: 原始文件名。
        :param content_type: 前端提供的 MIME 类型。
        :return: {"imageKey": "img_v3_..."}。
        :raises ValueError: 类型/大小校验不通过（消息可直接展示）。
        :raises RuntimeError: 飞书配置缺失或上传失败。
        """
        extension = cls.validate_comment_image(image_bytes=image_bytes, filename=filename, content_type=content_type)
        app_id, app_secret = await TicketCommentMediaUrlService.resolve_message_auth_async(db)
        if not app_id or not app_secret:
            logger.warning("评论图片上传跳过: 缺少飞书应用配置")
            raise RuntimeError("飞书应用未配置，无法上传评论图片")
        image_key = await TicketSyncNotifyService.upload_feishu_image_async(
            app_id=app_id,
            app_secret=app_secret,
            image_bytes=image_bytes,
            filename=f"ticket_comment_image.{extension}",
            content_type=str(content_type or "").strip().lower().split(";")[0] or f"image/{extension}",
        )
        logger.info(
            f"评论图片上传成功: size={len(image_bytes)}B, ext={extension}, "
            f"image_key={image_key[:16]}***"
        )
        return {"imageKey": image_key}

    @classmethod
    def normalize_comment_attachments(
        cls,
        *,
        attachments: dict[str, Any] | list[dict[str, Any]] | None,
        is_internal: bool,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        """
        归一化评论 attachments 中的本地上传图片并派生展示兼容结构（发布链路入口校验）。

        实现过程：
        1. 内部评论携带图片直接拒绝（内部评论不外发，图片无合法承载与展示途径）；
        2. 提取 comment_images 的 image_key，去空、去重、保序，校验数量上限；
        3. 由 image_key 派生 media_content（JSON 字符串形态的 post_media 列表），
           与入站 post 富文本评论同构，评论列表渲染与媒体直连接口零改动兼容；
        4. 无图评论原样返回，不影响既有纯文本与外部同步 attachments。

        :param attachments: 前端提交的评论 attachments。
        :param is_internal: 是否内部评论。
        :return: 归一化后的 attachments（有图时补充 media_content）；无图原样返回。
        :raises ValueError: 内部评论带图 / image_key 为空 / 数量超上限，消息可直接展示。
        """
        if not isinstance(attachments, dict):
            return attachments
        images = attachments.get("comment_images")
        if not isinstance(images, list) or not images:
            return attachments
        if is_internal:
            raise ValueError("内部评论暂不支持图片，请取消勾选内部可见后再发布图片")
        keys: list[str] = []
        for item in images:
            key = str(item.get("image_key") or item.get("imageKey") or "").strip() if isinstance(item, dict) else ""
            if not key:
                raise ValueError("评论图片缺少 image_key，请重新上传")
            if key not in keys:
                keys.append(key)
        if len(keys) > cls.MAX_IMAGES_PER_COMMENT:
            raise ValueError(f"单条评论最多 {cls.MAX_IMAGES_PER_COMMENT} 张图片")
        normalized = dict(attachments)
        normalized["comment_images"] = [{"image_key": key} for key in keys]
        # media_content 保存 JSON 字符串（与入站 post 富文本评论同构），前端列表渲染
        # 与 /comments/{id}/media/url 的 build_post_media_queries 均按该形态解析
        normalized["media_content"] = json.dumps(
            {"post_media": [{"image_key": key} for key in keys]}, ensure_ascii=False
        )
        return normalized
