"""
工单评论文件上传服务：把评论输入区提交的任意文件即时上传飞书换取 file_key。

设计要点（与评论图片上传服务同构，平台不落地任何文件）：
- web 评论输入区选择/粘贴/拖拽文件后，前端先本地做类型与大小预校验（避免
  不支持的文件白白传到飞书），通过后调用评论文件上传接口，本服务再次校验
  （防绕过）后转传飞书 im/v1/files，返回 file_key 与原始文件名交由前端随
  评论 attachments 一并提交（comment_files）；
- file_key 与原始文件名随评论持久化（comment_files / media_content.post_media，
  JSON 字符串），本地查看走 GET /im/v1/files/{file_key} 直连下载（应用自传
  文件可用，无需 message_id），文件名由持久化的 file_name 还原；
- 出站同步：飞书 post 富文本不支持 file 元素（发送契约仅 text/a/at/img/
  media/emotion），带文件评论回帖时正文（含@与图片）走 post 一条，文件各发
  一条 msg_type=file 的独立话题回复；
- 鉴权复用消息同步/媒体链接同一套飞书应用配置（feishuAuth/groupPush）；
- 内部评论（is_internal=true）不外发，无法安全承载文件，发布链路直接拦截；
- post 不支持 file 元素的发送契约已在 dev 群实测坐实（含 file 元素的 post
  回帖被飞书拒绝，错误码 230001 data.error) 。
"""
from typing import Any

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger


class TicketCommentFileService:
    """工单评论文件校验与飞书上传（上传即换 file_key，不落地文件）。"""

    # 单文件大小上限（字节）；飞书 im/v1/files 接口硬限制 30MB，此处同值前置拦截
    MAX_FILE_BYTES = 30 * 1024 * 1024
    # 单条评论最大文件数（与图片上限 MAX_IMAGES_PER_COMMENT 对齐的产品约定值）
    MAX_FILES_PER_COMMENT = 9

    @classmethod
    def validate_comment_file(cls, *, file_bytes: bytes, filename: str) -> str:
        """
        校验评论文件的名称与大小（纯校验，无副作用）。

        实现过程：文件类型不设白名单（飞书 file_type 白名单外的文件统一以
        stream 通用二进制上传，全部可发），仅要求文件名非空（飞书 file_name
        必填且作为聊天内展示名）并校验大小上限。

        :param file_bytes: 文件二进制内容。
        :param filename: 原始文件名。
        :return: 飞书 file_type（normalize_feishu_file_type 归一化结果）。
        :raises ValueError: 名称为空或超出大小限制时抛出，消息可直接展示给用户。
        """
        if not file_bytes:
            raise ValueError("文件内容为空")
        if len(file_bytes) > cls.MAX_FILE_BYTES:
            raise ValueError("文件不能超过 30MB")
        normalized_name = str(filename or "").strip()
        if not normalized_name or normalized_name.startswith("."):
            raise ValueError("文件名不能为空，请重命名后再上传")
        return TicketSyncNotifyService.normalize_feishu_file_type(
            filename=normalized_name, content_type=""
        )

    @classmethod
    async def upload_file_for_comment_async(
        cls,
        db,
        *,
        file_bytes: bytes,
        filename: str,
        content_type: str = "",
    ) -> dict[str, Any]:
        """
        上传评论文件到飞书并返回 file_key（异步主方法，事件循环内可直接 await）。

        实现过程：名称/大小校验 → 复用媒体链接服务的凭证解析（feishuAuth/
        groupPush 同一套配置）→ 调 TicketSyncNotifyService.upload_feishu_file_async
        转传飞书 → 返回 file_key 与归一化文件名；平台全程不落地文件。

        :param db: 异步数据库会话（用于读取同步配置中的飞书应用凭证）。
        :param file_bytes: 文件二进制内容。
        :param filename: 原始文件名。
        :param content_type: 前端提供的 MIME 类型（仅用于日志，飞书按扩展名定 file_type）。
        :return: {"fileKey": "file_v3_...", "fileName": "report.pdf", "fileType": "pdf"}。
        :raises ValueError: 名称/大小校验不通过（消息可直接展示）。
        :raises RuntimeError: 飞书配置缺失或上传失败。
        """
        del content_type
        file_type = cls.validate_comment_file(file_bytes=file_bytes, filename=filename)
        app_id, app_secret = await TicketCommentMediaUrlService.resolve_message_auth_async(db)
        if not app_id or not app_secret:
            logger.warning("评论文件上传跳过: 缺少飞书应用配置")
            raise RuntimeError("飞书应用未配置，无法上传评论文件")
        normalized_name = str(filename or "").strip()
        file_key = await TicketSyncNotifyService.upload_feishu_file_async(
            app_id=app_id,
            app_secret=app_secret,
            file_bytes=file_bytes,
            filename=normalized_name,
            file_type=file_type,
        )
        logger.info(
            f"评论文件上传成功: size={len(file_bytes)}B, file_type={file_type}, "
            f"name={normalized_name}, file_key={file_key[:16]}***"
        )
        return {"fileKey": file_key, "fileName": normalized_name, "fileType": file_type}

    @classmethod
    def extract_comment_files(
        cls,
        attachments: dict[str, Any] | list[dict[str, Any]] | None,
    ) -> list[dict[str, str]]:
        """
        从评论 attachments 中解析本地上传文件的 file_key/文件名列表（去重、保序）。

        attachments 结构由发布链路归一化：comment_files 为
        [{"file_key": ..., "file_name": ..., "file_type": ...}]；
        历史数据与外部同步评论无该键，返回空列表。

        :param attachments: 评论 attachments 字段。
        :return: [{"file_key", "file_name", "file_type"}] 列表，无文件返回空列表。
        """
        if not isinstance(attachments, dict):
            return []
        files = attachments.get("comment_files")
        if not isinstance(files, list):
            return []
        result: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in files:
            if not isinstance(item, dict):
                continue
            key = str(item.get("file_key") or item.get("fileKey") or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            result.append(
                {
                    "file_key": key,
                    "file_name": str(item.get("file_name") or item.get("fileName") or "").strip(),
                    "file_type": str(item.get("file_type") or item.get("fileType") or "stream").strip()
                    or "stream",
                }
            )
        return result

    @classmethod
    def normalize_comment_attachments(
        cls,
        *,
        attachments: dict[str, Any] | list[dict[str, Any]] | None,
        is_internal: bool,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        """
        归一化评论 attachments 中的本地上传文件并派生展示兼容结构（发布链路入口校验）。

        实现过程：
        1. 内部评论携带文件直接拒绝（内部评论不外发，文件无合法承载与展示途径）；
        2. 提取 comment_files 的 file_key 与文件名，去空、去重、保序，校验数量上限；
        3. 由 file_key 派生/合并 media_content（JSON 字符串形态的 post_media 列表，
           {"file_key":...} 形态与入站 post 富文本评论同构），评论列表渲染与媒体
           直连接口零改动兼容；图片归一化可能已写入 post_media（image_key 形态），
           文件项追加其后；
        4. 无文件评论原样返回，不影响既有纯文本/图片与外部同步 attachments。

        :param attachments: 图片归一化后的评论 attachments。
        :param is_internal: 是否内部评论。
        :return: 归一化后的 attachments（有文件时补充/合并 media_content）；无文件原样返回。
        :raises ValueError: 内部评论带文件 / file_key 为空 / 数量超上限，消息可直接展示。
        """
        if not isinstance(attachments, dict):
            return attachments
        files = attachments.get("comment_files")
        if not isinstance(files, list) or not files:
            return attachments
        if is_internal:
            raise ValueError("内部评论暂不支持文件附件，请取消勾选内部可见后再发布文件")
        normalized_files: list[dict[str, str]] = []
        keys: list[str] = []
        for item in files:
            if not isinstance(item, dict):
                continue
            key = str(item.get("file_key") or item.get("fileKey") or "").strip()
            if not key:
                raise ValueError("评论文件缺少 file_key，请重新上传")
            if key in keys:
                continue
            keys.append(key)
            normalized_files.append(
                {
                    "file_key": key,
                    "file_name": str(item.get("file_name") or item.get("fileName") or "").strip(),
                    "file_type": str(item.get("file_type") or item.get("fileType") or "stream").strip()
                    or "stream",
                }
            )
        if len(normalized_files) > cls.MAX_FILES_PER_COMMENT:
            raise ValueError(f"单条评论最多 {cls.MAX_FILES_PER_COMMENT} 个文件")
        normalized = dict(attachments)
        normalized["comment_files"] = normalized_files
        # media_content 保存 JSON 字符串（与入站 post 富文本评论同构）：图片归一化
        # 可能已生成 post_media（image_key 形态），文件项以 {"file_key":...} 追加其后，
        # 前端列表渲染与 /comments/{id}/media/url 的 build_post_media_queries 均按该形态解析
        import json

        existing_media: list[dict[str, Any]] = []
        try:
            existing = json.loads(str(attachments.get("media_content") or "") or "{}")
            if isinstance(existing, dict) and isinstance(existing.get("post_media"), list):
                existing_media = [item for item in existing["post_media"] if isinstance(item, dict)]
        except Exception:
            existing_media = []
        for item in normalized_files:
            existing_media.append({"file_key": item["file_key"]})
        normalized["media_content"] = json.dumps({"post_media": existing_media}, ensure_ascii=False)
        return normalized
