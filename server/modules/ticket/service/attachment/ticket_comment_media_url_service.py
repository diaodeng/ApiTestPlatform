"""
工单评论媒体临时链接服务：按群消息媒体内容键（image_key/file_key 等）实时换取飞书临时下载链接。

设计要点（与多维表格附件"方案A"同构）：
- 评论入库时只持久化 message_id + media_content（image_key/file_key 等 JSON，见
  TicketMessageSyncService._extract_media_content），不保存飞书临时 URL——
  飞书临时链接约 24 小时过期，不可长期保存；
- 用户查看评论时由本服务实时调用飞书 im/v1/messages/{message_id}/resources/{key}
  接口换取临时下载链接；图片直接渲染场景由 controller 返回 302 跳转；
- 鉴权复用消息同步同一套飞书应用配置（feishuAuth/groupPush），无需额外配置；
- 临时链接做进程内短 TTL 缓存（30 分钟），减少高频查看时的飞书 API 调用。
"""
import time
from typing import Any

from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketCommentMediaUrlService:
    """评论媒体 message_id + content_key 获取飞书媒体内容（服务端代理流式下发）。"""

    # 媒体内容缓存秒数；飞书无"临时链接"可缓存（resources 接口直接返回二进制），
    # 缓存文件字节本身，避免同一媒体反复外呼飞书
    CACHE_TTL_SECONDS = 30 * 60
    # 单个媒体内容缓存大小上限（字节），超过不缓存（防止大文件撑爆内存）
    CACHE_MAX_BYTES = 20 * 1024 * 1024
    _cache: dict[str, tuple[float, bytes, str]] = {}

    # 飞书 resources 接口的 type 参数与消息类型的映射
    RESOURCE_TYPE_MAP = {
        "image": "image",
        "file": "file",
        "media": "media",
        "audio": "file",
    }

    # media_content JSON 中各消息类型的内容键字段名
    CONTENT_KEY_FIELDS = {
        "image": "image_key",
        "file": "file_key",
        "media": "file_key",
        "audio": "file_key",
    }

    @classmethod
    def build_post_media_queries(
        cls, media_content: Any
    ) -> list[tuple[str, str]]:
        """
        解析 post 富文本消息的内嵌媒体列表为 resources 接口参数。

        post 消息的媒体与文案混排，_extract_media_content 以
        {"post_media": [{"image_key": ...}, {"file_key": ...}, ...]} 形态保存，
        一条评论可含多个媒体，逐个映射为 (content_key, resource_type)。

        :param media_content: 评论 attachments.media_content（JSON 字符串或 dict）
        :return: (content_key, resource_type) 列表；无内嵌媒体返回空列表
        """
        content = cls.parse_media_content(media_content)
        post_media = content.get("post_media")
        if not isinstance(post_media, list):
            return []
        queries: list[tuple[str, str]] = []
        for item in post_media:
            if not isinstance(item, dict):
                continue
            image_key = str(item.get("image_key") or "").strip()
            if image_key:
                queries.append((image_key, "image"))
                continue
            file_key = str(item.get("file_key") or "").strip()
            if file_key:
                queries.append((file_key, "file"))
        return queries

    @classmethod
    async def resolve_message_auth_async(cls, db) -> tuple[str, str]:
        """
        解析群消息资源换取所需的飞书应用凭证（与消息同步/对账同一套配置）。
        :param db: 异步数据库会话
        :return: (app_id, app_secret)；缺失返回空串
        """
        config = await TicketSyncConfigService.load_sync_config(db)
        feishu_auth = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
        group_config = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
        return TicketSyncNotifyService.resolve_feishu_auth({**feishu_auth, **group_config})

    @classmethod
    def parse_media_content(cls, media_content: Any) -> dict[str, Any]:
        """
        解析评论 attachments 中保存的 media_content JSON。
        :param media_content: JSON 字符串或 dict
        :return: dict；解析失败返回空 dict
        """
        if isinstance(media_content, dict):
            return media_content
        text = str(media_content or "").strip()
        if not text:
            return {}
        try:
            import json

            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    @classmethod
    def build_resource_query(
        cls, message_type: str, media_content: Any
    ) -> tuple[str, str] | None:
        """
        从消息类型与 media_content 解析 resources 接口参数。
        :param message_type: 评论 attachments.message_type（image/file/media/audio）
        :param media_content: 评论 attachments.media_content（JSON 字符串或 dict）
        :return: (content_key, resource_type)；无法解析返回 None
        """
        normalized_type = str(message_type or "").strip().lower()
        content_key_field = cls.CONTENT_KEY_FIELDS.get(normalized_type)
        resource_type = cls.RESOURCE_TYPE_MAP.get(normalized_type)
        if not content_key_field or not resource_type:
            return None
        content = cls.parse_media_content(media_content)
        content_key = str(content.get(content_key_field) or "").strip()
        if not content_key:
            return None
        return content_key, resource_type

    @classmethod
    async def get_media_content_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        message_id: str,
        content_key: str,
        resource_type: str,
    ) -> tuple[bytes | None, str]:
        """
        获取群消息媒体二进制内容（带进程内缓存，异步主方法）。

        实现过程：飞书 im/v1/messages/{id}/resources/{key} 接口成功时直接
        200 返回文件二进制（非 302 非 JSON），此处透传 bytes 与 content-type。

        :param app_id: 飞书应用 app_id
        :param app_secret: 飞书应用 app_secret
        :param message_id: 群消息 message_id
        :param content_key: image_key/file_key 等内容键
        :param resource_type: resources 接口 type 参数（image/file/media）
        :return: (文件二进制, content_type)；失败时 bytes 为 None、content_type 为错误说明
        """
        cache_key = f"{message_id}|{content_key}"
        cached = cls._cache.get(cache_key)
        if cached and cached[0] > time.time():
            return cached[1], cached[2]
        if not app_id or not app_secret:
            logger.warning(
                f"评论媒体内容获取跳过: 缺少飞书应用配置, message_id={message_id[:16]}***"
            )
            return None, "缺少飞书应用配置"
        try:
            token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            url = (
                f"{TicketSyncNotifyService.FEISHU_BASE_URL}"
                f"/im/v1/messages/{message_id}/resources/{content_key}"
            )
            content, content_type = await TicketSyncNotifyService.request_feishu_resource_stream_async(
                url=url,
                tenant_access_token=token,
                params={"type": resource_type},
            )
            if content is None:
                logger.warning(
                    f"评论媒体内容获取失败: message_id={message_id[:16]}***, "
                    f"resource_type={resource_type}, reason={content_type}"
                )
                return None, content_type
            if len(content) <= cls.CACHE_MAX_BYTES:
                cls._cache[cache_key] = (time.time() + cls.CACHE_TTL_SECONDS, content, content_type)
            return content, content_type
        except Exception as exc:
            logger.warning(
                f"评论媒体内容获取异常: message_id={message_id[:16]}***, error={exc}"
            )
            return None, str(exc)

    @classmethod
    async def get_uploaded_image_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        image_key: str,
    ) -> tuple[bytes | None, str]:
        """
        获取应用自传图片的二进制内容（直连下载，带进程内缓存）。

        与 get_media_content_async 的差异：本地评论图片由本应用经 im/v1/images
        上传，可直接用 GET /im/v1/images/{image_key} 下载，无需承载消息的
        message_id（该能力仅适用于应用自传图；入站群消息图片仍走 resources 接口）。

        :param app_id: 飞书应用 app_id
        :param app_secret: 飞书应用 app_secret
        :param image_key: 飞书图片内容键（img_v3_...）
        :return: (文件二进制, content_type)；失败时 bytes 为 None、content_type 为错误说明
        """
        cache_key = f"direct|{image_key}"
        cached = cls._cache.get(cache_key)
        if cached and cached[0] > time.time():
            return cached[1], cached[2]
        if not app_id or not app_secret:
            logger.warning(
                f"应用自传图片下载跳过: 缺少飞书应用配置, image_key={image_key[:16]}***"
            )
            return None, "缺少飞书应用配置"
        try:
            token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            url = f"{TicketSyncNotifyService.FEISHU_BASE_URL}/im/v1/images/{image_key}"
            content, content_type = await TicketSyncNotifyService.request_feishu_resource_stream_async(
                url=url,
                tenant_access_token=token,
            )
            if content is None:
                logger.warning(
                    f"应用自传图片下载失败: image_key={image_key[:16]}***, reason={content_type}"
                )
                return None, content_type
            if len(content) <= cls.CACHE_MAX_BYTES:
                cls._cache[cache_key] = (time.time() + cls.CACHE_TTL_SECONDS, content, content_type)
            return content, content_type
        except Exception as exc:
            logger.warning(
                f"应用自传图片下载异常: image_key={image_key[:16]}***, error={exc}"
            )
            return None, str(exc)

    @classmethod
    async def get_uploaded_file_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        file_key: str,
    ) -> tuple[bytes | None, str]:
        """
        获取应用自传文件的二进制内容（直连下载，带进程内缓存）。

        与 get_uploaded_image_async 的差异：本地评论文件由本应用经 im/v1/files
        上传，用 GET /im/v1/files/{file_key} 下载，无需承载消息的 message_id
        （该能力仅适用于应用自传文件；入站群消息文件仍走 resources 接口）。

        :param app_id: 飞书应用 app_id
        :param app_secret: 飞书应用 app_secret
        :param file_key: 飞书文件内容键（file_v3_...）
        :return: (文件二进制, content_type)；失败时 bytes 为 None、content_type 为错误说明
        """
        cache_key = f"direct_file|{file_key}"
        cached = cls._cache.get(cache_key)
        if cached and cached[0] > time.time():
            return cached[1], cached[2]
        if not app_id or not app_secret:
            logger.warning(
                f"应用自传文件下载跳过: 缺少飞书应用配置, file_key={file_key[:16]}***"
            )
            return None, "缺少飞书应用配置"
        try:
            token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            url = f"{TicketSyncNotifyService.FEISHU_BASE_URL}/im/v1/files/{file_key}"
            content, content_type = await TicketSyncNotifyService.request_feishu_resource_stream_async(
                url=url,
                tenant_access_token=token,
            )
            if content is None:
                logger.warning(
                    f"应用自传文件下载失败: file_key={file_key[:16]}***, reason={content_type}"
                )
                return None, content_type
            if len(content) <= cls.CACHE_MAX_BYTES:
                cls._cache[cache_key] = (time.time() + cls.CACHE_TTL_SECONDS, content, content_type)
            return content, content_type
        except Exception as exc:
            logger.warning(
                f"应用自传文件下载异常: file_key={file_key[:16]}***, error={exc}"
            )
            return None, str(exc)
