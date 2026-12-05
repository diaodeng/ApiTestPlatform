"""工单附件识别子服务（AI图片信息识别一期）。

编排链路：收集图片键 → 查缓存（唯一键 content_type+content_key+prompt_hash）
→ 未命中下载附件字节 → 视觉识别调用（协议层多模态）→ 结果落缓存 + 轻量AI审计。
识别与分析解耦：识别用视觉模型（每张附件一次性），分析链路读缓存文本注入，
多次分析/重试不重复消耗视觉 token。下载或识别失败不阻塞主链路，只记状态。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService
from module_admin.service.ai_provider_protocol_service import (
    AiProviderProtocolService,
    ImagePayload,
    ProviderVisionUnsupportedError,
)
from module_admin.service.ai_task_execution_service import AiTaskExecutionService
from modules.ticket.dao.ticket_image_recognition_dao import TicketImageRecognitionDao
from modules.ticket.entity.do.ticket_image_recognition_do import TicketImageRecognitionRecord
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.attachment.ticket_attachment_url_service import TicketAttachmentUrlService
from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.sync.ticket_sync_ai_config_service import TicketSyncAiConfigService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_image_key_collect_util import TicketImageKeyCollectUtil, TicketImageRef
from utils.log_util import logger


class TicketImageRecognitionService:
    """工单附件识别编排服务。"""

    TASK_TYPE = "ticket_image_recognize"
    TASK_NAME = "工单附件识别"
    # 注入文本单工单字符上限：防止大图表格撑爆下游 prompt（超出截断并注明）
    INJECT_TEXT_MAX_CHARS = 6000
    # 识别输出 max_tokens 下限：现网视觉模型均为推理模型，实测过小时 content 为空
    RECOGNIZE_MAX_TOKENS = 2000
    # JSON 解析容错：提取模型回复中的首个 JSON 对象
    _JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
    # 入站旁路识别并发上限：评论入库后的 fire-and-forget 识别在同一事件循环
    # 内最多同时跑 N 个视觉调用，避免高峰期把派发循环的专属引擎连接占满
    INGEST_BYPASS_CONCURRENCY = 2

    # ---------------- 入站旁路识别（recognizeOnIngest 二期） ----------------

    @classmethod
    async def recognize_comment_image_on_ingest_async(
        cls, *, ticket_id: int, attachments: dict[str, Any] | str | None
    ) -> dict[str, Any] | None:
        """
        评论图片入站旁路识别：评论入库成功后由派发循环 fire-and-forget 调用。

        实现过程：
        1. recognizeOnIngest 开关或主开关关闭 → 返回 None（零开销短路）；
        2. 从单条评论 attachments 提取图片引用（复用收集 util 的评论链路），
           无图片引用 → 返回 None；
        3. 全部图片已有成功缓存 → 返回摘要不重复识别（缓存防重是唯一去重口径）；
        4. 未命中的图片走识别编排（下载→视觉调用→落缓存），单张失败照常落
           failed 记录不重试——缺口由分析时懒识别（C1 修复后）兜底；
        5. 任何异常只记日志返回 None，绝不向调用方抛出（旁路不得影响入库链路）。

        :param ticket_id: 工单ID
        :param attachments: 该条评论的 attachments（dict 或 JSON 字符串）
        :return: 识别摘要 {"recognized": n, "cacheHit": n, "failed": n}；无可识别内容返回 None
        """
        try:
            from config.database import BridgeAsyncSessionLocal

            async with BridgeAsyncSessionLocal() as session:
                config = await cls.load_config_async(session)
                if not cls.is_enabled(config) or not bool(config.get("recognizeOnIngest")):
                    return None
                # 单条评论 attachments 可能是 JSON 字符串（upsert 后读回形态）
                if isinstance(attachments, str):
                    try:
                        attachments = json.loads(attachments)
                    except ValueError:
                        attachments = {}
                allowed_mimes = list(config.get("allowedMimeTypes") or [])
                refs = [
                    ref
                    for ref in TicketImageKeyCollectUtil.collect_comment_image_refs([attachments])
                    if TicketImageKeyCollectUtil.is_image_mime(ref.mime_type, "", allowed_mimes)
                ]
                if not refs:
                    return None
                # 并发闸门：识别的视觉调用在同一派发循环上排队，防止占满专属引擎
                semaphore = asyncio.Semaphore(cls.INGEST_BYPASS_CONCURRENCY)
                summary = {"recognized": 0, "cacheHit": 0, "failed": 0, "skipped": 0}
                for ref in refs:
                    try:
                        async with semaphore:
                            outcome, _record = await cls._recognize_single_async(
                                session, ticket_id=ticket_id, ref=ref, config=config
                            )
                    except Exception as exc:
                        logger.error(
                            f"评论图片入站旁路识别单张异常: ticket_id={ticket_id}, "
                            f"key={ref.content_key[:16]}***, reason={exc}"
                        )
                        summary["failed"] += 1
                        continue
                    # 缓存命中与首次识别同记 recognized（缓存防重已在 _recognize_single_async 内保证）
                    if outcome == "success":
                        summary["recognized"] += 1
                    elif outcome == "failed":
                        summary["failed"] += 1
                    else:
                        summary["skipped"] += 1
                logger.info(
                    f"评论图片入站旁路识别完成: ticket_id={ticket_id}, "
                    f"成功={summary['recognized']}, 失败={summary['failed']}, 跳过={summary['skipped']}"
                )
                return summary
        except Exception as exc:
            logger.warning(f"评论图片入站旁路识别失败(不影响入库链路): ticket_id={ticket_id}, reason={exc}")
            return None

    # ---------------- 配置解析 ----------------

    @classmethod
    def load_config(cls, db: Session) -> dict[str, Any]:
        """
        读取附件识别配置段（归一化后）。
        :param db: 同步数据库会话
        :return: imageRecognizeConfig 配置字典
        """
        return TicketSyncAiConfigService.load_section(db, "imageRecognizeConfig")

    @classmethod
    async def load_config_async(cls, db: AsyncSession) -> dict[str, Any]:
        """
        读取附件识别配置段（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: imageRecognizeConfig 配置字典
        """
        return await TicketSyncAiConfigService.load_section_async(db, "imageRecognizeConfig")

    @classmethod
    def is_enabled(cls, config: dict[str, Any]) -> bool:
        """判断主开关是否启用。"""
        return bool(config.get("enabled"))

    # ---------------- 同步链路桥接 ----------------

    @classmethod
    def resolve_ticket_image_info_sync(
        cls, *, ticket_id: int, ticket_extra_data: Any, inject_key: str = ""
    ) -> str:
        """
        同步链路专用桥接：返回工单附件识别文本（统一提取/分类等同步会话链路调用）。

        实现过程：
        1. 主开关未启用直接返回空串（零开销，不建异步会话）；
        2. 注入开关 inject_key 非空时二次检查对应配置键（如 injectIntoSyncExtract/
           injectIntoClassification），开关关闭返回空串——补齐该键的后端真实消费，
           此前三键只在前端表单出现、后端零消费（空挂开关）；
        3. 独立异步会话自洽完成：读工单评论 → 识别编排 → 注入文本汇总；
           与调用方的同步数据库会话完全隔离（铁律：请求会话禁跨长外部IO）；
           会话绑定桥接专用 NullPool 引擎而非全局引擎：本方法会以 asyncio.run
           反复新建临时事件循环，全局引擎的 aiomysql 连接与创建它的事件循环
           绑定，跨循环复用（任务主循环 ↔ 桥接临时循环交替取还连接）会抛
           "Task got Future attached to a different loop"；NullPool 不保留
           连接（取用新建、归还即关闭），从根本上杜绝该冲突；
        4. 任何异常返回空串不阻塞主链路，识别状态已在缓存表与审计留痕。

        :param ticket_id: 工单ID
        :param ticket_extra_data: 工单 extra_data（调用方持有的 dict 快照）
        :param inject_key: 注入开关配置键（空=不检查；如 injectIntoSyncExtract）
        :return: 注入用识别文本；无识别结果返回空串
        """
        from config.database import BridgeAsyncSessionLocal

        # 第一步：独立异步会话完成评论读取与识别编排（主开关在编排内判断）
        try:
            import asyncio

            async def _run() -> str:
                async with BridgeAsyncSessionLocal() as session:
                    config = await cls.load_config_async(session)
                    if not cls.is_enabled(config):
                        return ""
                    # 注入开关二次检查：按调用方传入的键短路（补齐后端消费）
                    if inject_key and not bool(config.get(inject_key)):
                        logger.info(f"附件识别注入跳过: 注入开关关闭, inject_key={inject_key}, ticket_id={ticket_id}")
                        return ""
                    # 查评论 attachments 原样 JSON（含 message_id/media_content），供收集util解析
                    from modules.ticket.entity.do.ticket_do import TicketComment

                    rows = (
                        await session.execute(
                            select(TicketComment.attachments)
                            .where(TicketComment.ticket_id == ticket_id)
                            .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
                            .limit(30)
                        )
                    ).scalars().all()
                    result = await cls.recognize_ticket_images_async(
                        session,
                        ticket_id=ticket_id,
                        ticket_extra_data=ticket_extra_data,
                        comment_attachments_list=list(rows),
                        config=config,
                    )
                    return cls.build_injection_text(result)

            return asyncio.run(_run())
        except Exception as exc:
            logger.warning(f"附件识别同步桥接失败(不影响主链路): ticket_id={ticket_id}, reason={exc}")
            return ""

    @classmethod
    def resolve_comment_timeline_sync(
        cls, *, ticket_id: int, ticket_extra_data: Any, include_image_text: bool = True
    ) -> str:
        """
        同步链路专用桥接：返回评论时间线文本（深度分析同步创建链路调用）。

        实现过程：
        1. 独立异步会话自洽完成（与 resolve_ticket_image_info_sync 同模式，
           NullPool 引擎规避跨事件循环冲突）；
        2. 主开关关闭时时间线仍输出（评论时间线不依赖识别开关），但
           include_image_text=False 时图片只占位不产识别文本；
        3. 识别编排照常执行（识别结果落缓存供后续复用），评论图片识别文本
           按评论归属内联进时间线；
        4. 任何异常返回空串不阻塞主链路。

        :param ticket_id: 工单ID
        :param ticket_extra_data: 工单 extra_data（调用方持有的 dict 快照）
        :param include_image_text: 是否内联图片识别文本（注入开关关闭时传 False）
        :return: 评论时间线文本；无评论返回空串
        """
        from config.database import BridgeAsyncSessionLocal

        try:
            import asyncio

            async def _run() -> str:
                async with BridgeAsyncSessionLocal() as session:
                    config = await cls.load_config_async(session)
                    enabled = cls.is_enabled(config)
                    # 评论时间线条目（与识别编排共用同一会话）
                    from modules.ticket.service.ai.ticket_comment_timeline_service import (
                        TicketCommentTimelineService,
                    )

                    comment_items = await TicketCommentTimelineService.fetch_comment_rows_async(
                        session, ticket_id=ticket_id
                    )
                    if not comment_items:
                        return ""
                    # 主开关关闭或注入不需要识别文本时：跳过识别编排，时间线只占位
                    if not enabled or not include_image_text:
                        return TicketCommentTimelineService.build_comment_timeline_text(
                            comment_items, None, include_image_text=False
                        )
                    # 识别编排照常执行（结果落缓存），评论图按归属内联
                    from modules.ticket.entity.do.ticket_do import TicketComment

                    rows = (
                        await session.execute(
                            select(TicketComment.attachments)
                            .where(TicketComment.ticket_id == ticket_id)
                            .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
                            .limit(30)
                        )
                    ).scalars().all()
                    result = await cls.recognize_ticket_images_async(
                        session,
                        ticket_id=ticket_id,
                        ticket_extra_data=ticket_extra_data,
                        comment_attachments_list=list(rows),
                        config=config,
                    )
                    return TicketCommentTimelineService.build_comment_timeline_text(
                        comment_items, result, include_image_text=True
                    )

            return asyncio.run(_run())
        except Exception as exc:
            logger.warning(f"评论时间线同步桥接失败(不影响主链路): ticket_id={ticket_id}, reason={exc}")
            return ""

    # ---------------- 识别编排（按工单） ----------------

    @classmethod
    async def recognize_ticket_images_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int,
        ticket_extra_data: Any,
        comment_attachments_list: list[Any],
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        识别指定工单的全部可识别附件（异步主方法，供注入点调用）。

        实现过程：
        1. 主开关未启用 → 直接返回空结果（注入方据此跳过注入）；
        2. 收集图片键（多维表格附件 + 评论媒体），按 maxImagesPerTicket 截断；
        3. 逐张处理：查缓存命中即复用；未命中走下载→识别→落缓存；
        4. 单张失败（下载失败/不支持/超限）记状态后继续下一张，不阻塞；
        5. 汇总成功识别文本（供注入）与计数。

        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param ticket_extra_data: 工单 extra_data
        :param comment_attachments_list: 工单评论 attachments 元信息列表
        :param config: 预读配置（None 时自动读取）
        :return: {"enabled", "recognized": [{contentType, contentKey, fileName, text}],
                  "skippedCount", "failedCount", "unsupportedCount", "cacheHitCount"}
        """
        if config is None:
            config = await cls.load_config_async(db)
        result: dict[str, Any] = {
            "enabled": cls.is_enabled(config),
            "recognized": [],
            "skippedCount": 0,
            "failedCount": 0,
            "unsupportedCount": 0,
            "cacheHitCount": 0,
        }
        if not result["enabled"]:
            logger.info(f"附件识别跳过: 主开关未启用, ticket_id={ticket_id}")
            return result

        refs = cls._collect_refs(ticket_extra_data, comment_attachments_list, config)
        if not refs:
            logger.info(f"附件识别跳过: 工单无白名单内附件, ticket_id={ticket_id}")
            return result

        for ref in refs:
            try:
                outcome, record = await cls._recognize_single_async(db, ticket_id=ticket_id, ref=ref, config=config)
            except Exception as exc:
                # 单张异常不拖垮整单识别（缓存已保证同图不会重复真实调用）
                logger.error(f"附件识别单张异常: ticket_id={ticket_id}, key={ref.content_key[:16]}***, reason={exc}")
                result["failedCount"] += 1
                continue
            if outcome == "success":
                result["cacheHitCount"] += 1 if record else 0
                if record and record.extracted_text:
                    result["recognized"].append(
                        {
                            "contentType": ref.content_type,
                            "contentKey": ref.content_key,
                            # 来源透传：评论时间线按 source 区分评论图/工单附件图
                            "source": ref.source,
                            "fileName": record.file_name,
                            "text": record.extracted_text,
                        }
                    )
            elif outcome == "skipped":
                result["skippedCount"] += 1
            elif outcome == "unsupported":
                result["unsupportedCount"] += 1
            else:
                result["failedCount"] += 1

        logger.info(
            f"附件识别完成: ticket_id={ticket_id}, 成功={len(result['recognized'])}"
            f"(缓存命中={result['cacheHitCount']}), 跳过={result['skippedCount']}"
            f", 失败={result['failedCount']}, 不支持={result['unsupportedCount']}"
        )
        return result

    # ---------------- 单张识别 ----------------

    @classmethod
    async def _recognize_single_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int,
        ref: TicketImageRef,
        config: dict[str, Any],
    ) -> tuple[str, TicketImageRecognitionRecord | None]:
        """
        识别单个附件：查缓存 → 未命中下载识别 → 落缓存。

        :param db: 异步数据库会话
        :param ticket_id: 工单ID（首次识别归属）
        :param ref: 附件引用
        :param config: 识别配置段
        :return: (结果状态, 识别记录)；状态 success/skipped/failed/unsupported
        """
        settings = await TicketSyncAiConfigService.resolve_task_settings_async(db, "imageRecognizeConfig")
        provider_code, model_name, prompt_code, timeout_sec = settings
        if not provider_code:
            logger.warning("附件识别跳过: 未配置 providerCode（imageRecognizeConfig）")
            return "skipped", None

        prompt_hash = await cls._build_prompt_hash_async(db, provider_code, model_name, prompt_code)

        # 1. 缓存查询：同键同提示词且成功 → 直接复用（多次分析不重复消耗视觉token）
        records = await TicketImageRecognitionDao.get_by_content_key_async(db, ref.content_type, ref.content_key)
        for record in records:
            if record.prompt_hash == prompt_hash and record.recognition_status == "success":
                return "success", record
            # 确定性跳过/不支持的历史记录直接沿用，不重复尝试
            if record.prompt_hash == prompt_hash and record.recognition_status in ("skipped", "unsupported"):
                return record.recognition_status, record

        # 2. 大小/格式过滤（确定性，落缓存避免重复下载判断）
        if ref.file_size and ref.file_size > int(config.get("maxImageBytes") or 0):
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="skipped", error_code="IMAGE_TOO_LARGE",
                error_message=f"附件大小{ref.file_size}超过上限{config.get('maxImageBytes')}",
            )
            return "skipped", record

        # 3. 下载附件字节（按内容键类型分流；失败不阻塞主链路）
        image = await cls._download_image_async(db, ref, config)
        if isinstance(image, str):
            # 返回字符串=确定性跳过原因
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="skipped" if image == "mime_not_allowed" else "failed",
                error_code="MIME_NOT_ALLOWED" if image == "mime_not_allowed" else "DOWNLOAD_FAILED",
                error_message=image,
            )
            return ("skipped" if image == "mime_not_allowed" else "failed"), record
        if image is None:
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="failed", error_code="DOWNLOAD_FAILED", error_message="附件下载失败",
            )
            return "failed", record

        image_bytes, mime_type = image

        # 4. 视觉识别调用（协议层多模态；unsupported 不重试）
        provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
        if not provider:
            logger.warning(f"附件识别失败: Provider不存在, provider_code={provider_code}")
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="failed", error_code="PROVIDER_NOT_FOUND", error_message=f"Provider {provider_code} 不存在",
            )
            return "failed", record

        # Provider 资格预检：图片识别用途必须已声明（supported_usages 含
        # ticket_image_recognize），未声明直接跳过——替代逐图走协议层报
        # unsupported 落脏记录，先在资格层拦截降噪（协议仍不支持时协议层兜底）。
        if "ticket_image_recognize" not in AiProviderCapabilityService.normalize_values(
            getattr(provider, "supported_usages", None)
        ):
            logger.warning(
                f"附件识别跳过: Provider未声明图片识别用途, provider_code={provider_code}"
            )
            return "skipped", None

        # 模型级协议/能力覆盖解析：capability_overrides.wire_protocol 覆盖 Provider
        # 协议（openai_responses 网关下单独声明某模型走 chat 协议识别）、
        # capabilities.vision 显式 False 直接跳过（双层能力标签的细粒度层）。
        protocol_override, model_capabilities = await cls._resolve_model_capability_async(
            db, provider, model_name
        )
        if model_capabilities.get("vision") is False:
            logger.warning(
                f"附件识别跳过: 模型能力声明不支持视觉, provider_code={provider_code}, model={model_name or '默认'}"
            )
            return "skipped", None

        system_prompt, user_prompt = await cls._build_prompts_async(db, prompt_code)
        started = time.monotonic()
        try:
            generation = await AiProviderProtocolService.generate_text_with_images_with_usage_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                images=[ImagePayload(mime_type=mime_type, data_base64=base64.b64encode(image_bytes).decode())],
                timeout_sec=timeout_sec,
                model_name=model_name or None,
                max_tokens=cls.RECOGNIZE_MAX_TOKENS,
                protocol_override=protocol_override,
            )
        except ProviderVisionUnsupportedError as exc:
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="unsupported", error_code="VISION_UNSUPPORTED", error_message=str(exc),
            )
            return "unsupported", record
        except Exception as exc:
            duration_ms = int((time.monotonic() - started) * 1000)
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="failed", error_code="RECOGNIZE_FAILED",
                error_message=str(exc)[:500], duration_ms=duration_ms, token_usage=None,
                image_bytes=image_bytes, mime_type=mime_type,
            )
            return "failed", record
        duration_ms = int((time.monotonic() - started) * 1000)

        # 5. 解析识别输出（约定JSON：fields+text；解析失败回退模型原文）
        extracted_json, extracted_text = cls._parse_recognize_output(generation.text)
        if not extracted_text:
            record = await cls._upsert_record_async(
                db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
                provider_code=provider_code, model_name=model_name,
                status="failed", error_code="EMPTY_RECOGNIZE_RESULT",
                error_message="识别结果为空", duration_ms=duration_ms, token_usage=generation.token_usage,
                image_bytes=image_bytes, mime_type=mime_type,
            )
            return "failed", record

        record = await cls._upsert_record_async(
            db, ticket_id=ticket_id, ref=ref, prompt_hash=prompt_hash,
            provider_code=provider_code, model_name=model_name,
            status="success", extracted_text=extracted_text, extracted_json=extracted_json,
            duration_ms=duration_ms, token_usage=generation.token_usage,
            image_bytes=image_bytes, mime_type=mime_type,
        )
        return "success", record

    @classmethod
    async def _resolve_model_capability_async(
        cls, db: AsyncSession, provider: Any, model_name: str
    ) -> tuple[str, dict[str, Any]]:
        """
        解析识别调用的模型级协议与能力覆盖（双层能力标签的细粒度层）。

        实现过程：
        1. 按 provider_id + model_id 查 sys_ai_provider_model 行（模型未登记返回空覆盖）；
        2. capability_overrides.wire_protocol 非空 → 作为协议覆盖返回（识别调用按
           该协议分派，openai_responses 网关下可单独声明某模型走 chat 协议识别）；
        3. capability_overrides.capabilities 原样返回（vision 显式 False 由调用方跳过）；
        4. 查询/解析异常不阻塞识别：返回空覆盖走 Provider 级协议兜底。

        :param db: 异步数据库会话
        :param provider: Provider 数据库对象
        :param model_name: 识别配置的模型名（空=Provider 默认模型）
        :return: (协议覆盖串（空=不覆盖）, 能力声明 dict)
        """
        resolved_model = str(model_name or "").strip() or str(
            getattr(provider, "default_model", "") or ""
        ).strip()
        if not resolved_model:
            return "", {}
        try:
            from module_admin.dao.ai_provider_model_dao import AiProviderModelDao

            model_row = await AiProviderModelDao.get_provider_model_by_id_async(
                db, provider.provider_id, resolved_model
            )
            if not model_row:
                return "", {}
            overrides = model_row.capability_overrides if isinstance(model_row.capability_overrides, dict) else {}
            protocol_override = str(overrides.get("wire_protocol") or "").strip()
            capabilities = overrides.get("capabilities")
            return protocol_override, capabilities if isinstance(capabilities, dict) else {}
        except Exception as exc:
            logger.warning(f"模型能力覆盖解析失败(按Provider级协议兜底): reason={exc}")
            return "", {}

    # ---------------- 下载分流 ----------------

    @classmethod
    async def _download_image_async(
        cls, db: AsyncSession, ref: TicketImageRef, config: dict[str, Any]
    ) -> tuple[bytes, str] | str | None:
        """
        按内容键类型下载附件字节。
        :param db: 异步数据库会话
        :param ref: 附件引用
        :param config: 识别配置段
        :return: (字节, MIME)；MIME 不在白名单返回 "mime_not_allowed"；下载失败返回 None
        """
        allowed = list(config.get("allowedMimeTypes") or [])
        if ref.content_type == "file_token":
            # MIME/扩展名白名单过滤（fileToken 附件 type 已知；缺失按文件名兜底）
            if not TicketImageKeyCollectUtil.is_image_mime(ref.mime_type, ref.file_name, allowed):
                return "mime_not_allowed"
            return await cls._download_bitable_image_async(db, ref)
        # 评论图片：群消息图走 resources 接口，应用自传图直连下载
        if ref.source == "comment_uploaded":
            return await cls._download_uploaded_image_async(db, ref)
        return await cls._download_message_image_async(db, ref)

    @classmethod
    async def _download_bitable_image_async(cls, db: AsyncSession, ref: TicketImageRef) -> tuple[bytes, str] | None:
        """多维表格附件：按 fileToken 换临时链接后下载。"""
        import httpx

        runtime = await TicketAttachmentUrlService.resolve_bitable_runtime_async(db)
        tmp_url = await TicketAttachmentUrlService.get_tmp_download_url_async(
            config=runtime, file_token=ref.content_key
        )
        if not tmp_url:
            logger.warning(f"附件临时链接换取失败: fileToken={ref.content_key[:12]}***")
            return None
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            response = await client.get(tmp_url)
            response.raise_for_status()
        header_type = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
        mime_type = header_type or ref.mime_type or "image/png"
        return response.content, mime_type

    @classmethod
    async def _download_message_image_async(cls, db: AsyncSession, ref: TicketImageRef) -> tuple[bytes, str] | None:
        """群消息图片：需承载消息的 message_id，走飞书 resources 接口。"""
        if not ref.message_id:
            logger.warning(f"群消息图片下载跳过: 缺少message_id, image_key={ref.content_key[:16]}***")
            return None
        app_id, app_secret = await TicketCommentMediaUrlService.resolve_message_auth_async(db)
        if not app_id or not app_secret:
            logger.warning("群消息图片下载跳过: 缺少飞书应用凭证")
            return None
        content, content_type = await TicketCommentMediaUrlService.get_media_content_async(
            app_id=app_id,
            app_secret=app_secret,
            message_id=ref.message_id,
            content_key=ref.content_key,
            resource_type="image",
        )
        if not content:
            return None
        mime_type = (content_type or "").split(";")[0].strip().lower() or "image/png"
        return content, mime_type

    @classmethod
    async def _download_uploaded_image_async(cls, db: AsyncSession, ref: TicketImageRef) -> tuple[bytes, str] | None:
        """应用自传评论图片：直连 im/v1/images 下载（无需 message_id）。"""
        app_id, app_secret = await TicketCommentMediaUrlService.resolve_message_auth_async(db)
        if not app_id or not app_secret:
            logger.warning("应用自传图片下载跳过: 缺少飞书应用凭证")
            return None
        content, content_type = await TicketCommentMediaUrlService.get_uploaded_image_async(
            app_id=app_id, app_secret=app_secret, image_key=ref.content_key
        )
        if not content:
            return None
        mime_type = (content_type or "").split(";")[0].strip().lower() or "image/png"
        return content, mime_type

    # ---------------- 收集与辅助 ----------------

    @classmethod
    def _collect_refs(
        cls, ticket_extra_data: Any, comment_attachments_list: list[Any], config: dict[str, Any]
    ) -> list[TicketImageRef]:
        """
        收集并过滤待识别附件引用：MIME 白名单过滤 + 数量上限截断。
        :param ticket_extra_data: 工单 extra_data
        :param comment_attachments_list: 评论 attachments 列表
        :param config: 识别配置段
        :return: 截断后的引用列表
        """
        allowed = list(config.get("allowedMimeTypes") or [])
        bitable_refs = [
            ref
            for ref in TicketImageKeyCollectUtil.collect_ticket_image_refs(ticket_extra_data)
            if TicketImageKeyCollectUtil.is_image_mime(ref.mime_type, ref.file_name, allowed)
        ]
        comment_refs = [
            ref
            for ref in TicketImageKeyCollectUtil.collect_comment_image_refs(comment_attachments_list)
            if TicketImageKeyCollectUtil.is_image_mime(ref.mime_type, "", allowed)
        ]
        merged = TicketImageKeyCollectUtil.merge_refs(bitable_refs, comment_refs)
        max_images = int(config.get("maxImagesPerTicket") or 5)
        if len(merged) > max_images:
            logger.info(f"附件识别数量截断: {len(merged)}张只识别前{max_images}张（超出记skipped不识别）")
            return merged[:max_images]
        return merged

    @classmethod
    async def _build_prompts_async(cls, db: AsyncSession, prompt_code: str) -> tuple[str, str]:
        """
        构造识别系统提示词与用户提示词（异步读取提示词模板，回退内置默认）。

        实现过程：默认编码走内置提示词（无需模板表记录）；自定义编码读模板表
        promptContent 替换用户提示词，系统角色固定。

        :param db: 异步数据库会话
        :param prompt_code: 提示词编码
        :return: (system_prompt, user_prompt)
        """
        system_prompt = (
            "你是工单附件图片信息提取助手。从图片中提取对工单排查有用的信息：门店编号/名称、"
            "机台号/POS号/Sco号、日期时间、订单号、报错文字、表格内容、界面关键状态。"
            "逐项列出，图中没有的字段留空；只输出图中真实存在的内容，不臆造。用中文。"
        )
        user_prompt = (
            "识别这张工单附件图片，用中文JSON输出，格式："
            '{"fields": {"storeNo": "", "storeName": "", "machineNo": "", "timeText": "", '
            '"orderNo": "", "errorText": "", "tableText": "", "other": []}, "text": "图内信息完整Markdown行式描述"}。'
            "fields 中图中没有的字段留空字符串或空数组；text 为完整可读描述。只输出JSON。"
        )
        if prompt_code:
            # 读取模板表（默认编码也可能有模板记录，存在则覆盖内置默认）
            from module_admin.service.ai_prompt_template_service import AiPromptTemplateService

            try:
                templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(db, [prompt_code])
                custom = str((templates[0].get("promptContent") if templates else "") or "").strip()
            except Exception as exc:
                logger.warning(f"识别提示词模板读取失败回退内置默认: prompt_code={prompt_code}, reason={exc}")
                custom = ""
            if custom:
                user_prompt = custom
        return system_prompt, user_prompt

    @classmethod
    async def _build_prompt_hash_async(
        cls, db: AsyncSession, provider_code: str, model_name: str, prompt_code: str
    ) -> str:
        """
        计算提示词指纹（与轻量AI缓存同口径：编码+内容+Provider+模型）。

        指纹纳入识别输出约定 schemaVersion：输出格式升级后自动重识别一次。

        :param db: 异步数据库会话
        :param provider_code: Provider编码
        :param model_name: 模型名（空=走Provider默认）
        :param prompt_code: 提示词编码
        :return: SHA256 指纹
        """
        from module_admin.service.ai_prompt_template_service import AiPromptTemplateService

        prompt_content = ""
        try:
            templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(db, [prompt_code])
            prompt_content = str((templates[0].get("promptContent") if templates else "") or "")
        except Exception:
            prompt_content = ""
        payload = {
            "promptCode": str(prompt_code or "").strip(),
            "promptContent": prompt_content,
            "providerCode": str(provider_code or "").strip(),
            "modelName": str(model_name or "").strip(),
            # v2：视觉协议放行 openai_responses（2026-12-03 网关升级实测可用），
            # bump 版本使存量 unsupported/failed 历史记录的 prompt_hash 全部失效，
            # 下次分析自动重识别（v1 存量 948 条 unsupported 得以复活）。
            "schemaVersion": "v2",
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return SyncUtil.text_sha256(canonical)

    @classmethod
    def _parse_recognize_output(cls, text: str) -> tuple[dict[str, Any] | None, str]:
        """
        解析识别输出：优先提取 JSON（fields+text），失败回退模型原文。
        :param text: 模型回复文本
        :return: (结构化字段, 注入文本)；无有效内容时两者为 (None, "")
        """
        raw = str(text or "").strip()
        if not raw:
            return None, ""
        extracted_json: dict[str, Any] | None = None
        match = cls._JSON_BLOCK_RE.search(raw)
        if match:
            try:
                parsed = json.loads(match.group(0))
                if isinstance(parsed, dict):
                    extracted_json = parsed if isinstance(parsed.get("fields"), dict) else {"fields": parsed}
            except Exception:
                extracted_json = None
        if extracted_json:
            text_part = str(extracted_json.get("text") or "").strip()
            fields = extracted_json.get("fields") or {}
            if text_part:
                return extracted_json, text_part
            # text 缺失时用 fields 拼行式描述
            lines = [f"{key}: {value}" for key, value in fields.items() if str(value or "").strip()]
            if lines:
                return extracted_json, "\n".join(lines)
        # 回退：剥掉 markdown 代码围栏取正文
        fallback = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", raw).strip()
        return None, fallback

    @classmethod
    async def _upsert_record_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int,
        ref: TicketImageRef,
        prompt_hash: str,
        provider_code: str,
        model_name: str,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        extracted_text: str | None = None,
        extracted_json: dict[str, Any] | None = None,
        duration_ms: int = 0,
        token_usage: dict[str, Any] | None = None,
        image_bytes: bytes | None = None,
        mime_type: str | None = None,
    ) -> TicketImageRecognitionRecord:
        """
        写入或更新识别记录（并发撞唯一键时捕获后重查已成功记录）。

        实现过程：
        1. 已有同键同提示词记录（如 failed 重试）→ 复用该行更新结果；
        2. 无记录 → 新增落库；
        3. IntegrityError（并发同图识别）→ 回滚后重查成功记录返回。

        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param ref: 附件引用
        :param prompt_hash: 提示词指纹
        :param provider_code: Provider编码
        :param model_name: 模型名
        :param status: 识别状态
        :param error_code: 失败错误码
        :param error_message: 失败信息
        :param extracted_text: 识别文本
        :param extracted_json: 结构化字段
        :param duration_ms: 耗时毫秒
        :param token_usage: token用量
        :param image_bytes: 图片字节（成功时算 content_hash）
        :param mime_type: MIME类型
        :return: 识别记录实体
        """
        content_hash = hashlib.sha256(image_bytes).hexdigest() if image_bytes else ""
        records = await TicketImageRecognitionDao.get_by_content_key_async(db, ref.content_type, ref.content_key)
        target = next((r for r in records if r.prompt_hash == prompt_hash), None)
        if target is None:
            target = TicketImageRecognitionRecord(
                ticket_id=ticket_id,
                content_type=ref.content_type,
                content_key=ref.content_key,
                content_hash=content_hash,
                source=ref.source,
                file_name=(ref.file_name or "")[:255],
                file_size=ref.file_size or (len(image_bytes) if image_bytes else None),
                mime_type=mime_type or ref.mime_type or "",
                recognition_status=status,
                provider_code=provider_code,
                model_name=model_name,
                prompt_hash=prompt_hash,
            )
            try:
                target = await TicketImageRecognitionDao.create_async(db, target)
            except Exception as exc:
                # 并发撞唯一键：回滚后重查（吸取多维表格拉取锁竞态教训）
                await db.rollback()
                logger.warning(f"附件识别记录并发冲突回查: key={ref.content_key[:16]}***, reason={type(exc).__name__}")
                records = await TicketImageRecognitionDao.get_by_content_key_async(
                    db, ref.content_type, ref.content_key
                )
                target = next((r for r in records if r.prompt_hash == prompt_hash), None)
                if target is None:
                    raise
                if target.recognition_status == "success" and status != "success":
                    return target
        return await TicketImageRecognitionDao.update_result_async(
            db,
            target,
            recognition_status=status,
            extracted_text=extracted_text,
            extracted_json=extracted_json,
            token_usage=token_usage,
            duration_ms=duration_ms,
            error_code=error_code,
            error_message=error_message,
        )

    @classmethod
    def build_injection_text(
        cls,
        recognize_result: dict[str, Any],
        *,
        max_chars: int | None = None,
        sources: tuple[str, ...] | None = None,
    ) -> str:
        """
        把识别结果汇总为注入 AI prompt 的文本段（纯文本，供各注入点拼接）。

        :param recognize_result: recognize_ticket_images_async 的返回结果
        :param max_chars: 字符上限（默认 INJECT_TEXT_MAX_CHARS，超出截断并注明）
        :param sources: 来源过滤（None=全部保持历史口径；传 ("bitable_attachment",)
            表示只汇总工单附件——评论图片改由评论时间线按归属内联，避免同一张图
            在平铺段与时间线段重复出现）
        :return: 注入文本；无成功识别时返回空串
        """
        recognized = recognize_result.get("recognized") if isinstance(recognize_result, dict) else None
        if not recognized:
            return ""
        lines: list[str] = []
        for index, item in enumerate(recognized, start=1):
            # 来源过滤：None 不过滤（同步提取/分类链路历史口径不变）
            if sources is not None and str(item.get("source") or "") not in sources:
                continue
            file_name = str(item.get("fileName") or "").strip() or f"附件{index}"
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            lines.append(f"- 附件[{index}] {file_name}: {text}")
        if not lines:
            return ""
        body = "\n".join(lines)
        limit = max_chars or cls.INJECT_TEXT_MAX_CHARS
        if len(body) > limit:
            body = body[:limit] + "\n...（已截断：附件信息过长）"
        return body

    @classmethod
    async def audit_recognition_async(
        cls,
        *,
        ticket_id: int,
        config: dict[str, Any],
        recognize_result: dict[str, Any],
        duration_ms: int,
        token_usage: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        """
        写入轻量AI审计记录（task_type=ticket_image_recognize，纳入用量统计）。

        实现过程：复用 TicketLightAiService 审计载荷构造，独立异步会话写审计库，
        失败仅记日志不影响识别结果。

        :param ticket_id: 工单ID
        :param config: 识别配置段
        :param recognize_result: 识别结果
        :param duration_ms: 整单识别耗时毫秒
        :param token_usage: 汇总token用量
        :param error_message: 整单失败信息
        """
        try:
            execution_data = TicketLightAiService._build_execution_payload(
                task_type=cls.TASK_TYPE,
                task_name=cls.TASK_NAME,
                source_type="ticket",
                source_id=ticket_id,
                source_ref=str(ticket_id),
                provider_code=str(config.get("providerCode") or ""),
                prompt_code=str(config.get("promptCode") or ""),
                model_name=str(config.get("modelName") or ""),
                request_payload={
                    "ticketId": ticket_id,
                    "maxImagesPerTicket": config.get("maxImagesPerTicket"),
                    "allowedMimeTypes": config.get("allowedMimeTypes"),
                },
                response_payload={
                    "recognizedCount": len(recognize_result.get("recognized") or []),
                    "cacheHitCount": recognize_result.get("cacheHitCount"),
                    "skippedCount": recognize_result.get("skippedCount"),
                    "failedCount": recognize_result.get("failedCount"),
                    "unsupportedCount": recognize_result.get("unsupportedCount"),
                },
                token_usage=token_usage,
                status="success" if recognize_result.get("recognized") else ("failed" if error_message else "skipped"),
                error_message=error_message,
            )
            # 独立审计会话：识别业务会话与审计库解耦，审计失败不影响识别结果；
            # 审计同样发生在桥接临时事件循环内，必须走桥接专用 NullPool 引擎，
            # 若用全局引擎会向全局池写入绑定本临时循环的连接，任务主循环再取
            # 即抛 "Task got Future attached to a different loop"
            from config.database import BridgeAsyncSessionLocal

            async with BridgeAsyncSessionLocal() as audit_db:
                await AiTaskExecutionService.add_ai_task_execution_services_async(audit_db, execution_data)
        except Exception as exc:
            logger.warning(f"附件识别审计写入失败(不影响识别): ticket_id={ticket_id}, reason={exc}")
