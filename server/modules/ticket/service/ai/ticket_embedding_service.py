import hashlib
import json
import math
import re
import time
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.database import SessionLocal, loop_bound_session_factory
from context.request_context import trace_context
from module_admin.dao.config_dao import ConfigDao
from module_admin.entity.do.config_do import SysConfig
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import EmbeddingRecord, Ticket, TicketRca
from modules.ticket.service.ai.ticket_similar_result_cache_service import TicketSimilarResultCacheService
from modules.ticket.service.ai.ticket_similarity_profile_service import TicketSimilarityProfileService
from utils.common_util import CamelCaseUtil
from utils.log_util import logger


class ExternalEmbeddingUnavailableError(RuntimeError):
    """
    外部 Embedding 接口级不可用异常，批量重建时熔断后续外部接口请求。

    仅用于"继续请求没有意义"的故障：网络不通、鉴权失败、endpoint 配错等，
    这类故障对任何输入都会复现，应立即终止批量任务。
    """


class ExternalEmbeddingItemError(RuntimeError):
    """
    外部 Embedding 单条级异常，批量重建时跳过当前条目继续处理。

    仅用于"换个输入就可能成功"的故障：单条文本超限、参数无效、单条请求超时、
    上游瞬时限流或 5xx 等；连续大量出现时由批量重建的熔断计数兜底终止。
    """


class ExternalEmbeddingErrorClassifier:
    """
    外部 Embedding 异常分类器。

    在 embed_text/embed_text_async 包装层把底层异常分为接口级（不可用）与
    单条级（单条数据问题或瞬时故障），供批量重建决定熔断还是跳过。
    判定依据：
    - 接口级：连接建立失败、请求体发送失败、HTTP 401/403（鉴权）、404（endpoint 配错）、
      405/501（方法不支持，通常是网关路径错误）；
    - 单条级：单条请求超时（读超时，上游还在处理或该条文本过大）、HTTP 400（参数/长度
      无效）、413（载荷过大）、422（校验失败）、429（限流）、5xx（上游瞬时故障）；
    - 其余未知异常按接口级处理（宁可提前熔断，避免盲跑全量）。
    """

    # 接口级 HTTP 状态码：这些错误与输入内容无关，逐条重试必然复现
    UNAVAILABLE_STATUS_CODES = {401, 403, 404, 405, 501}

    @classmethod
    def classify(cls, exc: BaseException) -> type[BaseException]:
        """
        判定底层异常属于接口级还是单条级。
        :param exc: embed 底层抛出的原始异常
        :return: 异常类；接口级返回 ExternalEmbeddingUnavailableError，单条级返回 ExternalEmbeddingItemError
        """
        # httpx 请求异常：区分连接失败（接口级）与读写超时（单条级）
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return ExternalEmbeddingUnavailableError
        if isinstance(exc, (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
            # 读/写超时多为单条大文本或上游处理慢，换一条可能就正常，按单条级跳过
            return ExternalEmbeddingItemError
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            if status in cls.UNAVAILABLE_STATUS_CODES:
                return ExternalEmbeddingUnavailableError
            # 400/413/422 参数或长度问题、429 限流、5xx 瞬时故障都按单条级跳过
            return ExternalEmbeddingItemError
        # httpx.TimeoutException 兜底（未细分的超时类型）按单条级；
        # 其余未知异常按接口级熔断，避免大面积故障下盲跑全量
        if isinstance(exc, httpx.TimeoutException):
            return ExternalEmbeddingItemError
        return ExternalEmbeddingUnavailableError

    @classmethod
    def wrap(cls, provider: str, exc: BaseException) -> RuntimeError:
        """
        按分类结果包装底层异常并直接抛出，消息统一带异常类型名，规避 str(exc) 为空串（超时）问题。
        :param provider: 归一化后的 embedding provider 编码
        :param exc: 底层原始异常
        :return: 无（方法内部始终抛出包装后的异常）
        """
        exc_type = cls.classify(exc)
        detail = f"{type(exc).__name__}: {exc}"
        if exc_type is ExternalEmbeddingUnavailableError:
            wrapped: RuntimeError = ExternalEmbeddingUnavailableError(
                f"外部Embedding接口不可用，严格模式不回退本地哈希: provider={provider}, error={detail}"
            )
        else:
            wrapped = ExternalEmbeddingItemError(
                f"外部Embedding单条生成失败: provider={provider}, error={detail}"
            )
        raise wrapped from exc


class TicketEmbeddingService:
    """
    工单相似度检索服务，按配置严格使用本地哈希、外部 Embedding 或 Qdrant。
    """

    CONFIG_KEY = "ticket.similarity.config"
    MODEL = "local-hash"
    VERSION = "v1"
    DIMENSION = 128
    # 外部 Embedding 单次请求的最大文本字符数（按字符截断，非 token）。
    # 以 BAAI/bge-m3 8192 token 上限为基准：中文约 1 字符/token，英文约 1.6 字符/token，
    # 12000 字符对中英混合文本留有安全余量；0 表示不限制。
    DEFAULT_MAX_TEXT_CHARS = 12000
    # 批量重建中单条级 Embedding 异常的连续失败熔断阈值：
    # 单条超时/超限/限流跳过继续，但连续达到阈值说明接口大面积故障，终止避免盲跑全量
    REBUILD_ITEM_FAILURE_ABORT_LIMIT = 10
    PROVIDER_LOCAL_HASH = "local_hash"
    PROVIDER_EMBEDDING = "embedding"
    PROVIDER_QDRANT = "qdrant"
    SCOPE_SYMPTOM = "symptom"
    SCOPE_CASE_DRAFT = "case_draft"
    SCOPE_CASE_VERIFIED = "case_verified"
    CASE_SCOPES = {SCOPE_CASE_DRAFT, SCOPE_CASE_VERIFIED}
    # 相似工单检索的向量扫描页大小：每页独立 LIMIT/OFFSET 查询并逐页释放，
    # 页内实体含 1024 维 JSON 向量约 32KB，500 条一页的瞬时内存约 16MB，
    # 远小于 yield_per 全量迭代在 session 身份映射中累积的 85MB+。
    EMBEDDING_SCAN_PAGE_SIZE = 500
    # Qdrant 读侧回退：结果来源标注与熔断参数。
    DATA_SOURCE_QDRANT = "qdrant"
    DATA_SOURCE_LOCAL_DB = "local_db"
    QDRANT_FALLBACK_BREAKER_THRESHOLD = 3
    QDRANT_FALLBACK_BREAKER_SECONDS = 300
    # Qdrant 检索超额取倍数：集合中可能存在已删除工单的残留点（迁移替换/软删
    # 不清向量），只取 limit+1 时死点会挤占前排窗口导致返回骤减；超额取回后
    # 由装配层按 ticket 表存活过滤再截断，用候选冗余对抗窗口污染。
    QDRANT_SEARCH_OVERSAMPLE_FACTOR = 5
    # 熔断状态：进程级共享，记录 (连续失败次数, 熔断截止时间戳)；0 次失败或熔断已过期时不生效。
    _qdrant_breaker_state: dict[str, Any] = {"consecutive_failures": 0, "open_until": 0.0}

    @classmethod
    def _write_embedding_execution_record(
        cls,
        *,
        ticket: Ticket,
        embedding_config: dict[str, Any],
        model: str,
        text_chars: int,
        token_usage: dict[str, Any],
    ) -> None:
        """
        将外部 Embedding 调用写入 AI 审计执行记录（复用轻量 AI 审计表）。
        写入失败只记录告警，不影响向量化主流程。
        :param ticket: 工单对象
        :param embedding_config: Embedding 配置（含 endpoint/model）
        :param model: 实际使用的模型标识
        :param text_chars: 送入向量化的文本长度
        :param token_usage: 上游返回的 Token 用量
        :return: 无
        """
        try:
            from module_admin.service.ai_task_execution_service import AiTaskExecutionService

            endpoint = str(embedding_config.get("endpoint") or "").strip()
            execution_data = {
                "task_type": "ticket_embedding",
                "task_name": "工单向量化Embedding",
                "source_type": "ticket",
                "source_id": ticket.ticket_id,
                "source_ref": getattr(ticket, "ticket_no", None),
                "provider_code": "openai_compatible",
                "model_name": model,
                "base_url": endpoint.split("?")[0] if endpoint else None,
                "status": "success",
                "request_payload": {
                    "model": model,
                    "textChars": text_chars,
                    "configuredDimension": embedding_config.get("dimension"),
                },
                "response_payload": {"vectorDimension": embedding_config.get("dimension") or None},
                "token_usage": token_usage,
            }
            with SessionLocal() as audit_db:
                result = AiTaskExecutionService.add_ai_task_execution_services(audit_db, execution_data)
                if result.is_success:
                    logger.info(
                        f"外部Embedding审计记录已写入: ticket_id={ticket.ticket_id}, "
                        f"model={model}, tokenUsage={token_usage}"
                    )
        except Exception as exc:
            logger.warning(
                f"外部Embedding审计记录写入失败: ticket_id={getattr(ticket, 'ticket_id', '-') or '-'}, error={exc}"
            )

    DEFAULT_CONFIG: dict[str, Any] = {
        "enabled": True,
        "provider": PROVIDER_LOCAL_HASH,
        # 历史字段，仅用于兼容旧配置 JSON；严格模式下不再读取降级 Provider。
        "fallbackProvider": PROVIDER_LOCAL_HASH,
        "topK": 20,
        "threshold": 0.05,
        "keywordWeight": 0.15,
        "vectorWeight": 0.85,
        "fields": ["title", "description", "aiSummary", "symptom", "importantKeywords"],
        "embedding": {
            "provider": PROVIDER_LOCAL_HASH,
            "model": MODEL,
            "version": VERSION,
            "dimension": DIMENSION,
            "endpoint": "",
            "apiKey": "",
            "timeoutSeconds": 15,
            "maxTextChars": DEFAULT_MAX_TEXT_CHARS,
            "requestParams": {},
        },
        "qdrant": {
            "url": "http://127.0.0.1:6333",
            "apiKey": "",
            "collection": "ticket_similarity",
            "distance": "Cosine",
            "timeoutSeconds": 15,
            "createCollection": True,
            "recreateCollectionOnDimensionMismatch": False,
            # 读侧故障回退：Qdrant 查询异常（连接/超时/HTTP错误/维度不一致）时
            # 回退本地 embedding_record 向量扫描；连续失败达到阈值后熔断，
            # 熔断期内直接走本地不再等待 Qdrant 超时。写侧不受影响仍严格报错。
            "fallbackToLocal": True,
        },
        "sceneTriggers": {
            "externalSync": True,
            "bitablePull": True,
            "remotePull": True,
            "manualCreate": True,
            "manualUpdate": True,
            "import": True,
            "closeKnowledge": True,
            # SN 拉取场景（2026-12-05 补齐）：默认 false 保持存量行为不变，
            # 需要在相似工单配置中显式开启后才对 SN 工单同步时刷新向量。
            "snowPull": False,
        },
    }

    @classmethod
    def get_similarity_config(cls, query_db: Session) -> dict[str, Any]:
        """
        读取工单相似度配置，缺失或格式错误时返回默认配置。
        :param query_db: 数据库会话
        :return: 相似度配置字典
        """
        config = json.loads(json.dumps(cls.DEFAULT_CONFIG, ensure_ascii=False))
        config_info = ConfigDao.get_config_detail_by_key_sync(query_db, cls.CONFIG_KEY)
        raw_value = getattr(config_info, "config_value", None)
        raw_scene_triggers: dict[str, Any] = {}
        if raw_value:
            try:
                parsed = json.loads(raw_value)
                if isinstance(parsed, dict):
                    raw_scene_triggers = (
                        parsed.get("sceneTriggers") if isinstance(parsed.get("sceneTriggers"), dict) else {}
                    )
                    config = cls._deep_merge(config, parsed)
            except Exception as exc:
                logger.warning(f"工单相似度配置解析失败，使用默认配置: key={cls.CONFIG_KEY}, error={exc}")
        config["provider"] = cls._normalize_provider(config.get("provider"))
        config["topK"] = cls._safe_int(config.get("topK"), 20, 1, 100)
        config["threshold"] = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        config["keywordWeight"] = cls._safe_float(config.get("keywordWeight"), 0.15, 0.0, 1.0)
        config["vectorWeight"] = cls._safe_float(config.get("vectorWeight"), 0.85, 0.0, 1.0)
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        embedding_config["provider"] = cls._normalize_embedding_provider(embedding_config.get("provider"))
        embedding_config["dimension"] = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        # 0 表示不限制，因此下限放宽到 0；其余值限制在 1000~100000，防止误配过小导致全部文本被截没
        embedding_config["maxTextChars"] = cls._safe_int(
            embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000
        )
        request_params = embedding_config.get("requestParams")
        embedding_config["requestParams"] = dict(request_params) if isinstance(request_params, dict) else {}
        config["embedding"] = embedding_config
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        qdrant_config["timeoutSeconds"] = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        qdrant_config["createCollection"] = bool(qdrant_config.get("createCollection", True))
        qdrant_config["recreateCollectionOnDimensionMismatch"] = bool(
            qdrant_config.get("recreateCollectionOnDimensionMismatch", False)
        )
        qdrant_config["fallbackToLocal"] = bool(qdrant_config.get("fallbackToLocal", True))
        config["qdrant"] = qdrant_config
        scene_triggers = config.get("sceneTriggers") if isinstance(config.get("sceneTriggers"), dict) else {}
        bitable_pull_default = cls.DEFAULT_CONFIG["sceneTriggers"]["bitablePull"]
        if "bitablePull" not in raw_scene_triggers and "externalSync" in raw_scene_triggers:
            bitable_pull_default = bool(raw_scene_triggers.get("externalSync"))
        config["sceneTriggers"] = {
            key: (
                bool(bitable_pull_default)
                if key == "bitablePull" and "bitablePull" not in raw_scene_triggers
                else bool(scene_triggers.get(key, default_value))
            )
            for key, default_value in cls.DEFAULT_CONFIG["sceneTriggers"].items()
        }
        return config

    @classmethod
    async def get_similarity_config_async(cls, query_db: AsyncSession) -> dict[str, Any]:
        """
        读取工单相似度配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 相似度配置字典
        """
        config = json.loads(json.dumps(cls.DEFAULT_CONFIG, ensure_ascii=False))
        config_info = await ConfigDao.get_config_detail_by_key(query_db, cls.CONFIG_KEY)
        raw_value = getattr(config_info, "config_value", None)
        raw_scene_triggers: dict[str, Any] = {}
        if raw_value:
            try:
                parsed = json.loads(raw_value)
                if isinstance(parsed, dict):
                    raw_scene_triggers = (
                        parsed.get("sceneTriggers") if isinstance(parsed.get("sceneTriggers"), dict) else {}
                    )
                    config = cls._deep_merge(config, parsed)
            except Exception as exc:
                logger.warning(f"工单相似度配置解析失败，使用默认配置: key={cls.CONFIG_KEY}, error={exc}")
        config["provider"] = cls._normalize_provider(config.get("provider"))
        config["topK"] = cls._safe_int(config.get("topK"), 20, 1, 100)
        config["threshold"] = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        config["keywordWeight"] = cls._safe_float(config.get("keywordWeight"), 0.15, 0.0, 1.0)
        config["vectorWeight"] = cls._safe_float(config.get("vectorWeight"), 0.85, 0.0, 1.0)
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        embedding_config["provider"] = cls._normalize_embedding_provider(embedding_config.get("provider"))
        embedding_config["dimension"] = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        # 0 表示不限制，因此下限放宽到 0；其余值限制在 1000~100000，防止误配过小导致全部文本被截没
        embedding_config["maxTextChars"] = cls._safe_int(
            embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000
        )
        request_params = embedding_config.get("requestParams")
        embedding_config["requestParams"] = dict(request_params) if isinstance(request_params, dict) else {}
        config["embedding"] = embedding_config
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        qdrant_config["timeoutSeconds"] = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        qdrant_config["createCollection"] = bool(qdrant_config.get("createCollection", True))
        qdrant_config["recreateCollectionOnDimensionMismatch"] = bool(
            qdrant_config.get("recreateCollectionOnDimensionMismatch", False)
        )
        qdrant_config["fallbackToLocal"] = bool(qdrant_config.get("fallbackToLocal", True))
        config["qdrant"] = qdrant_config
        scene_triggers = config.get("sceneTriggers") if isinstance(config.get("sceneTriggers"), dict) else {}
        bitable_pull_default = cls.DEFAULT_CONFIG["sceneTriggers"]["bitablePull"]
        if "bitablePull" not in raw_scene_triggers and "externalSync" in raw_scene_triggers:
            bitable_pull_default = bool(raw_scene_triggers.get("externalSync"))
        config["sceneTriggers"] = {
            key: (
                bool(bitable_pull_default)
                if key == "bitablePull" and "bitablePull" not in raw_scene_triggers
                else bool(scene_triggers.get(key, default_value))
            )
            for key, default_value in cls.DEFAULT_CONFIG["sceneTriggers"].items()
        }
        return config

    @classmethod
    async def ensure_default_config_async(cls, query_db: AsyncSession) -> dict[str, Any]:
        """
        确保系统中存在相似度默认配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 当前配置
        """
        config_info = await ConfigDao.get_config_detail_by_key(query_db, cls.CONFIG_KEY)
        if not config_info:
            query_db.add(
                SysConfig(
                    config_name="工单相似度检索配置",
                    config_key=cls.CONFIG_KEY,
                    config_value=json.dumps(cls.DEFAULT_CONFIG, ensure_ascii=False, indent=2),
                    config_type="Y",
                    create_by="system",
                    update_by="system",
                    remark="配置相似工单检索 Provider、Embedding 和 Qdrant 连接信息",
                )
            )
            await query_db.flush()
            await query_db.commit()
        return await cls.get_similarity_config_async(query_db)

    @classmethod
    def ensure_default_config(cls, query_db: Session) -> dict[str, Any]:
        """
        确保系统中存在相似度默认配置，便于后续通过参数管理页面修改。
        :param query_db: 数据库会话
        :return: 当前配置
        """
        config_info = ConfigDao.get_config_detail_by_key_sync(query_db, cls.CONFIG_KEY)
        if not config_info:
            query_db.add(
                SysConfig(
                    config_name="工单相似度检索配置",
                    config_key=cls.CONFIG_KEY,
                    config_value=json.dumps(cls.DEFAULT_CONFIG, ensure_ascii=False, indent=2),
                    config_type="Y",
                    create_by="system",
                    update_by="system",
                    remark="配置相似工单检索 Provider、Embedding 和 Qdrant 连接信息",
                )
            )
            query_db.flush()
            query_db.commit()
        return cls.get_similarity_config(query_db)

    @classmethod
    def save_similarity_config(
        cls,
        query_db: Session,
        config: dict[str, Any],
        current_user_name: str = "",
    ) -> dict[str, Any]:
        """
        保存工单相似度配置。
        :param query_db: 数据库会话
        :param config: 前端提交的相似度配置
        :param current_user_name: 当前用户名
        :return: 保存后的规范化配置
        """
        try:
            normalized = cls._normalize_config_for_save(config)
            cls._validate_similarity_config(normalized)
            config_text = json.dumps(normalized, ensure_ascii=False, indent=2)
            config_info = ConfigDao.get_config_detail_by_key_sync(query_db, cls.CONFIG_KEY)
            now = datetime.now()
            if config_info:
                config_info.config_name = "工单相似度检索配置"
                config_info.config_value = config_text
                config_info.config_type = "Y"
                config_info.update_by = current_user_name or "system"
                config_info.update_time = now
                config_info.remark = "配置相似工单检索 Provider、Embedding、Qdrant 和自动触发场景"
            else:
                query_db.add(
                    SysConfig(
                        config_name="工单相似度检索配置",
                        config_key=cls.CONFIG_KEY,
                        config_value=config_text,
                        config_type="Y",
                        create_by=current_user_name or "system",
                        create_time=now,
                        update_by=current_user_name or "system",
                        update_time=now,
                        remark="配置相似工单检索 Provider、Embedding、Qdrant 和自动触发场景",
                    )
                )
            query_db.commit()
            return cls.get_similarity_config(query_db)
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def save_similarity_config_async(
        cls,
        query_db: AsyncSession,
        config: dict[str, Any],
        current_user_name: str = "",
    ) -> dict[str, Any]:
        """
        保存工单相似度配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param config: 前端提交的相似度配置
        :param current_user_name: 当前用户名
        :return: 保存后的规范化配置
        """
        try:
            normalized = cls._normalize_config_for_save(config)
            cls._validate_similarity_config(normalized)
            config_text = json.dumps(normalized, ensure_ascii=False, indent=2)
            config_info = await ConfigDao.get_config_detail_by_key(query_db, cls.CONFIG_KEY)
            now = datetime.now()
            if config_info:
                config_info.config_name = "工单相似度检索配置"
                config_info.config_value = config_text
                config_info.config_type = "Y"
                config_info.update_by = current_user_name or "system"
                config_info.update_time = now
                config_info.remark = "配置相似工单检索 Provider、Embedding、Qdrant 和自动触发场景"
            else:
                query_db.add(
                    SysConfig(
                        config_name="工单相似度检索配置",
                        config_key=cls.CONFIG_KEY,
                        config_value=config_text,
                        config_type="Y",
                        create_by=current_user_name or "system",
                        create_time=now,
                        update_by=current_user_name or "system",
                        update_time=now,
                        remark="配置相似工单检索 Provider、Embedding、Qdrant 和自动触发场景",
                    )
                )
            await query_db.commit()
            return await cls.get_similarity_config_async(query_db)
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    def _validate_similarity_config(cls, config: dict[str, Any]) -> None:
        """
        校验相似工单配置的 Provider 组合和已存在 Qdrant collection 维度。
        :param config: 已规范化的相似工单配置
        :return: 无
        """
        provider = cls._normalize_provider(config.get("provider"))
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        embedding_provider = cls._normalize_embedding_provider(embedding_config.get("provider"))
        if provider == cls.PROVIDER_LOCAL_HASH:
            return
        if embedding_provider != "openai_compatible":
            raise ValueError(f"检索 Provider={provider} 时，Embedding Provider 必须配置为 openai_compatible")
        if provider == cls.PROVIDER_QDRANT:
            cls._validate_qdrant_collection_dimension(config)

    @classmethod
    def _validate_qdrant_collection_dimension(cls, config: dict[str, Any]) -> None:
        """
        保存 Qdrant 配置时，如果目标 collection 已存在则提前校验维度是否一致。
        :param config: 已规范化的相似工单配置
        :return: 无
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            raise ValueError("Qdrant collection 未配置")
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        response = httpx.get(detail_url, headers=cls._qdrant_headers(qdrant_config), timeout=timeout)
        if response.status_code == 404:
            logger.info(f"Qdrant配置保存校验跳过: collection={collection}, reason=collection不存在")
            return
        cls._raise_for_qdrant_status(response, f"保存配置校验 collection: collection={collection}")
        collection_dimension = cls._extract_qdrant_vector_size(response.json())
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        configured_dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        logger.info(
            f"Qdrant配置保存校验: collection={collection}, collectionDimension={collection_dimension}, "
            f"configuredDimension={configured_dimension}"
        )
        if collection_dimension and collection_dimension != configured_dimension:
            raise ValueError(
                f"Qdrant collection 向量维度不一致: collection={collection}, "
                f"collectionDimension={collection_dimension}, configuredDimension={configured_dimension}。"
                f"请调整 Embedding 维度或更换 Collection 后再保存。"
            )

    @classmethod
    def should_vectorize_for_scene(cls, config: dict[str, Any], scene: str) -> bool:
        """
        判断指定业务场景是否需要自动刷新工单向量。
        :param config: 相似度配置
        :param scene: 场景编码
        :return: 需要刷新返回 True
        """
        if not config.get("enabled", True):
            return False
        scene_key = str(scene or "").strip()
        scene_triggers = config.get("sceneTriggers") if isinstance(config.get("sceneTriggers"), dict) else {}
        return bool(scene_triggers.get(scene_key, False))

    @classmethod
    def vectorize_ticket_for_scene(
        cls,
        query_db: Session,
        ticket: Ticket,
        scene: str,
        *,
        rca: TicketRca | None = None,
        config: dict[str, Any] | None = None,
    ) -> bool:
        """
        按场景配置刷新单个工单向量。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param scene: 场景编码
        :param rca: 可选 RCA 对象
        :param config: 相似度配置
        :return: 实际执行返回 True，未命中场景开关返回 False
        """
        active_config = config or cls.get_similarity_config(query_db)
        if not cls.should_vectorize_for_scene(active_config, scene):
            logger.info(
                f"跳过工单场景向量刷新: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"scene={scene}, reason=相似工单配置未启用或场景开关关闭"
            )
            return False
        cls.vectorize_ticket(query_db, ticket, rca=rca, config=active_config)
        # 工单内容变化会改变相似结果，向量刷新成功后失效该工单的相似结果缓存
        TicketSimilarResultCacheService.invalidate_ticket(ticket.ticket_id)
        logger.info(f"工单场景向量刷新完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, scene={scene}")
        return True

    @classmethod
    def vectorize_tickets_for_scene(
        cls,
        query_db: Session,
        tickets: list[Ticket],
        scene: str,
        *,
        config: dict[str, Any] | None = None,
    ) -> int:
        """
        按场景配置批量刷新工单向量。
        :param query_db: 数据库会话
        :param tickets: 工单对象列表
        :param scene: 场景编码
        :param config: 相似度配置
        :return: 实际刷新数量
        """
        active_config = config or cls.get_similarity_config(query_db)
        if not cls.should_vectorize_for_scene(active_config, scene):
            logger.info(
                f"跳过工单批量场景向量刷新: scene={scene}, count={len(tickets)}, "
                f"reason=相似工单配置未启用或场景开关关闭"
            )
            return 0
        return cls.vectorize_tickets(query_db, tickets, config=active_config)

    @classmethod
    def build_ticket_text(
        cls,
        ticket: Ticket,
        rca: TicketRca | None = None,
        config: dict[str, Any] | None = None,
        scope: str = SCOPE_SYMPTOM,
    ) -> str:
        """
        按索引用途构建工单文本，症状和处理案例不混用。
        构建后按 embedding.maxTextChars 预算做字段级裁剪：优先保留标题、AI 摘要
        等高信息密度短字段，超预算时压缩描述类长文本。
        :param ticket: 工单对象
        :param rca: 可选 RCA 对象
        :param config: 相似度配置
        :param scope: symptom、case_draft 或 case_verified
        :return: 用于向量化的稳定文本
        """
        normalized_scope = str(scope or cls.SCOPE_SYMPTOM).strip() or cls.SCOPE_SYMPTOM
        ai_payload = ticket.ai_analysis if isinstance(ticket.ai_analysis, dict) else {}
        max_text_chars = cls._resolve_max_text_chars(config)
        if normalized_scope in cls.CASE_SCOPES:
            rca = rca or TicketRca()
            parts = [
                f"问题症状：{rca.symptom or ticket.description or ''}",
                f"关键证据：{rca.impact_scope or ''}",
                f"排查过程：{rca.investigation_process or ''}",
                f"确认根因：{rca.root_cause_detail or ticket.root_cause or ai_payload.get('root_cause') or ''}",
                f"解决方案：{rca.fix_solution or ticket.solution or ai_payload.get('fix_suggestion') or ''}",
                f"验证方式：{rca.verify_method or ''}",
                f"预防方案：{rca.prevention_solution or ''}",
            ]
            text = "\n".join(item for item in parts if item.split("：", 1)[1].strip())
            return cls._shrink_text_within_budget(text, max_text_chars)
        configured_fields = (config or {}).get("fields") or cls.DEFAULT_CONFIG["fields"]
        fields = []
        for field in configured_fields:
            field_name = str(field or "").strip()
            if field_name and field_name not in fields:
                fields.append(field_name)
        field_map = {
            "title": ticket.title,
            "description": ticket.description,
            "aiSummary": ai_payload.get("analysis_summary") or ai_payload.get("summary"),
            "symptom": rca.symptom if rca else None,
            "importantKeywords": " ".join(str(item).strip() for item in (ticket.tags or []) if str(item).strip())
            if isinstance(ticket.tags, list)
            else "",
        }
        # 口径约定（2026-10-03 起）：description 只存原始内容，译文独立存 extra_data.ai_translation。
        # 双语索引文本在此自建（原文+\n\n+【AI翻译】+\n\n+译文），与旧拼接格式字节级一致，
        # 使 description 被外部回写覆盖后哈希保持稳定，避免向量无谓过期重算。
        if "description" in field_map and field_map.get("description"):
            extra_data = getattr(ticket, "extra_data", None)
            extra_data = extra_data if isinstance(extra_data, dict) else {}
            translated = str(extra_data.get("ai_translation") or "").strip()
            if translated:
                field_map["description"] = (
                    str(field_map["description"]).strip() + "\n\n【AI翻译】\n\n" + translated
                )
        text = "\n".join(str(field_map[key]) for key in fields if key in field_map and field_map[key])
        return cls._shrink_text_within_budget(text, max_text_chars)

    @classmethod
    def _resolve_max_text_chars(cls, config: dict[str, Any] | None) -> int:
        """
        读取向量化文本预算（字符数），配置缺失或非法时使用默认值。
        :param config: 相似度配置
        :return: 最大文本字符数，0 表示不限制
        """
        embedding_config = (
            config.get("embedding") if isinstance(config, dict) and isinstance(config.get("embedding"), dict) else {}
        )
        return cls._safe_int(embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000)

    @classmethod
    def _shrink_text_within_budget(cls, text: str, max_text_chars: int) -> str:
        """
        按预算裁剪向量化文本，仅在超限时生效。
        裁剪策略：整体超预算时先按行权重压缩过长的单行（通常是描述正文），
        保留行首内容（邮件工单关键信息集中在头部），短行（标题、AI摘要等）不动；
        单行裁剪后仍超预算时再从尾部整体截断。标题通常只有几十字符且信息密度最高，
        该策略天然优先保留标题与短字段，不需要单独的删标题降级。
        :param text: 已拼接的向量化文本
        :param max_text_chars: 最大文本字符数，0 表示不限制
        :return: 裁剪后的文本
        """
        if max_text_chars <= 0 or len(text) <= max_text_chars:
            return text
        original_chars = len(text)
        # 找出过长的行：超过预算均摊长度的行视为长文本行（描述类），需要压缩
        lines = text.split("\n")
        budget_per_line = max(max_text_chars // max(len(lines), 1), 200)
        shrunk_lines = []
        for line in lines:
            if len(line) > budget_per_line:
                # 长行截到均摊预算，保留头部；追加省略标记提示内容被裁剪
                shrunk_lines.append(line[:budget_per_line] + "…")
            else:
                shrunk_lines.append(line)
        shrunk = "\n".join(shrunk_lines)
        if len(shrunk) > max_text_chars:
            # 行级压缩后仍超预算（长行过多），整体从尾部截断兜底
            shrunk = shrunk[:max_text_chars]
        logger.warning(
            f"向量化文本按预算裁剪: originalChars={original_chars}, budget={max_text_chars}, "
            f"finalChars={len(shrunk)}"
        )
        return shrunk

    @classmethod
    def embed_text(
        cls, text: str, config: dict[str, Any] | None = None, token_usage_out: dict[str, Any] | None = None
    ) -> list[float]:
        """
        将文本转换为向量；配置本地哈希就只用本地哈希，配置外部接口就只调用外部接口。
        :param text: 原始文本
        :param config: 相似度配置
        :param token_usage_out: 可选输出容器；外部接口调用成功后写入上游 Token 用量，
            本地哈希模式无外部请求，不写入任何数据。
        :return: 归一化向量
        """
        embedding_config = (config or {}).get("embedding") if isinstance((config or {}).get("embedding"), dict) else {}
        provider = cls._normalize_embedding_provider(embedding_config.get("provider"))
        if provider == "openai_compatible":
            try:
                return cls._embed_text_openai_compatible(text, embedding_config, token_usage_out)
            except Exception as exc:
                # 按异常类型分流：接口级（网络/鉴权/endpoint错）与单条级（单条超限/超时/限流），
                # 批量重建据此决定熔断还是跳过，避免单条问题终止整个任务
                raise ExternalEmbeddingErrorClassifier.wrap(provider, exc) from exc
        dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        return cls._embed_text_local_hash(text, dimension)

    @classmethod
    def vectorize_ticket(
        cls,
        query_db: Session,
        ticket: Ticket,
        *,
        rca: TicketRca | None = None,
        config: dict[str, Any] | None = None,
        sync_qdrant: bool | None = None,
        force_rebuild: bool = False,
        embedding_scope: str = SCOPE_SYMPTOM,
    ) -> EmbeddingRecord:
        """
        为单个工单生成或更新向量记录，并按配置同步外部向量库。
        :param query_db: 数据库会话
        :param ticket: 工单对象
        :param rca: 可选 RCA 对象
        :param config: 相似度配置
        :param sync_qdrant: 是否同步写入 Qdrant，None 表示由配置决定
        :param force_rebuild: 是否强制重新生成向量，默认按内容哈希幂等跳过
        :return: 向量记录
        """
        active_config = config or cls.get_similarity_config(query_db)
        vector_provider = cls._normalize_provider(active_config.get("provider"))
        vector_config = cls._config_for_vector_provider(active_config, vector_provider)
        normalized_scope = str(embedding_scope or cls.SCOPE_SYMPTOM).strip() or cls.SCOPE_SYMPTOM
        if normalized_scope not in {cls.SCOPE_SYMPTOM, *cls.CASE_SCOPES}:
            raise ValueError(f"不支持的工单向量用途: {normalized_scope}")
        text = cls.build_ticket_text(ticket, rca=rca, config=active_config, scope=normalized_scope)
        metadata_snapshot: dict[str, Any] = {}
        try:
            TicketSimilarityProfileService.upsert_profile(query_db, ticket, source="vectorize")
            metadata_snapshot = TicketSimilarityProfileService.get_metadata(query_db, ticket)
        except Exception as exc:
            logger.warning(f"工单相似画像更新失败，继续向量化: ticket_id={ticket.ticket_id}, error={exc}")
        embedding_config = vector_config.get("embedding") if isinstance(vector_config.get("embedding"), dict) else {}
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        configured_dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        content_hash = cls._embedding_content_hash(text, {**active_config, "embeddingScope": normalized_scope})
        should_sync_qdrant = vector_provider == cls.PROVIDER_QDRANT
        if sync_qdrant is not None and bool(sync_qdrant) != should_sync_qdrant:
            logger.info(
                f"忽略手动Qdrant同步覆盖: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"provider={vector_provider}, requestedSyncQdrant={sync_qdrant}, "
                f"effectiveSyncQdrant={should_sync_qdrant}"
            )
        logger.info(
            f"工单向量生成开始: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"provider={vector_provider}, embeddingProvider={embedding_config.get('provider')}, "
            f"model={embedding_config.get('model')}, "
            f"configuredDimension={embedding_config.get('dimension')}, shouldSyncQdrant={should_sync_qdrant}, "
            f"textChars={len(text)}"
        )
        existing_record = TicketDao.get_embedding_record(
            query_db, "ticket", ticket.ticket_id, model, version, embedding_scope=normalized_scope
        )
        if cls._can_reuse_embedding_record(existing_record, content_hash, configured_dimension, force_rebuild):
            logger.info(
                f"跳过外部Embedding请求: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=内容哈希、模型版本和维度未变化, contentHash={content_hash[:12]}, "
                f"vectorDimension={existing_record.embedding_dimension}"
            )
            existing_record._embedding_reused = True
            existing_record._qdrant_synced_from_cache = False
            if should_sync_qdrant:
                cls._upsert_qdrant_ticket(
                    active_config,
                    ticket,
                    existing_record.embedding,
                    text,
                    model,
                    version,
                    content_hash,
                    reused=True,
                )
                existing_record._qdrant_synced_from_cache = True
            return existing_record
        if existing_record and force_rebuild:
            logger.info(
                f"强制重建向量: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, reason=forceRebuild=true"
            )
        elif existing_record:
            logger.info(
                f"需要重新生成向量: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"oldHash={str(existing_record.content_hash or '')[:12]}, newHash={content_hash[:12]}, "
                f"oldDimension={existing_record.embedding_dimension}, configuredDimension={configured_dimension}"
            )
        embedding_token_usage: dict[str, Any] = {}
        vector = cls.embed_text(text, vector_config, token_usage_out=embedding_token_usage)
        logger.info(
            f"工单向量生成完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"vectorDimension={len(vector)}, contentHash={content_hash[:12]}, "
            f"tokenUsage={embedding_token_usage or '-'}"
        )
        # 外部 Embedding 调用写入审计执行记录；本地哈希无外部请求（用量为空）不落审计。
        if embedding_token_usage:
            cls._write_embedding_execution_record(
                ticket=ticket,
                embedding_config=vector_config.get("embedding")
                if isinstance(vector_config.get("embedding"), dict)
                else {},
                model=model,
                text_chars=len(text),
                token_usage=embedding_token_usage,
            )
        record = EmbeddingRecord(
            object_type="ticket",
            object_id=ticket.ticket_id,
            embedding_scope=normalized_scope,
            embedding_model=model,
            embedding_version=version,
            embedding_dimension=len(vector),
            embedding=vector,
            content_hash=content_hash,
            metadata_snapshot=metadata_snapshot,
            # quality_status 为非空列；upsert 更新分支直接用新对象属性覆盖旧行，
            # ORM 的 Python 侧 default 只对 INSERT 生效，必须显式赋值，否则 UPDATE 写入 NULL 触发 1048。
            quality_status="ready",
            source_revision=metadata_snapshot.get("profileRevision"),
            create_time=datetime.now(),
        )
        saved_record = TicketDao.upsert_embedding_record(query_db, record)
        if should_sync_qdrant:
            cls._upsert_qdrant_ticket(active_config, ticket, vector, text, model, version, content_hash)
        else:
            logger.info(
                f"跳过Qdrant写入: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=当前配置未要求同步Qdrant"
            )
        saved_record._embedding_reused = False
        saved_record._qdrant_synced_from_cache = False
        return saved_record

    @classmethod
    def vectorize_tickets(
        cls,
        query_db: Session,
        tickets: list[Ticket],
        *,
        config: dict[str, Any] | None = None,
        sync_qdrant: bool | None = None,
        force_rebuild: bool = False,
    ) -> int:
        """
        批量生成工单向量。
        :param query_db: 数据库会话
        :param tickets: 工单对象列表
        :param config: 相似度配置
        :param sync_qdrant: 是否同步写入 Qdrant
        :param force_rebuild: 是否强制重新生成向量
        :return: 成功写入向量数量
        """
        active_config = config or cls.get_similarity_config(query_db)
        rca_map = TicketDao.list_rca_by_ticket_ids_sync(query_db, [ticket.ticket_id for ticket in tickets])
        count = 0
        for ticket in tickets:
            cls.vectorize_ticket(
                query_db,
                ticket,
                rca=rca_map.get(ticket.ticket_id),
                config=active_config,
                sync_qdrant=sync_qdrant,
                force_rebuild=force_rebuild,
            )
            count += 1
        return count

    @classmethod
    def resolve_ticket_ids_for_rebuild(
        cls, query_db: Session, ticket_nos: list[str] | None, ticket_ids: list[int] | None = None
    ) -> tuple[list[int] | None, list[str]]:
        """
        解析手动重建范围，优先使用业务工单号 ticketNo 映射系统工单ID。
        :param query_db: 数据库会话
        :param ticket_nos: 指定重建的工单号列表
        :param ticket_ids: 兼容旧入口传入的系统工单ID列表
        :return: 解析后的系统工单ID列表和未命中的工单号列表
        """
        normalized_nos: list[str] = []
        for ticket_no in ticket_nos or []:
            normalized_no = str(ticket_no or "").strip()
            if normalized_no and normalized_no not in normalized_nos:
                normalized_nos.append(normalized_no)
        if normalized_nos:
            tickets = TicketDao.list_tickets_by_nos_sync(query_db, normalized_nos)
            ticket_id_list = [int(ticket.ticket_id) for ticket in tickets if ticket.ticket_id]
            found_nos = {str(ticket.ticket_no or "").strip() for ticket in tickets}
            missing_nos = [ticket_no for ticket_no in normalized_nos if ticket_no not in found_nos]
            return ticket_id_list or [], missing_nos
        return ticket_ids, []

    @classmethod
    def cleanup_orphan_ticket_embeddings(
        cls,
        query_db: Session,
        config: dict[str, Any] | None = None,
        batch_size: int = 500,
        max_batches: int = 20,
    ) -> dict[str, Any]:
        """
        清扫向量记录中的孤儿数据（工单已不存在的残留）。

        孤儿来源：迁移整表替换工单表、历史清理链路未联动删向量。孤儿点在
        Qdrant 检索中占据前排窗口挤掉真相似单。清理顺序：先删 Qdrant 点
        （按 DB 孤儿行定位），再删本地向量行；任一批失败即终止，避免行先删
        导致死点失去定位依据。
        :param query_db: 数据库会话
        :param config: 相似度配置，传空则读取当前配置
        :param batch_size: 每批处理孤儿数量
        :param max_batches: 单次清扫最大批次数（防单轮任务耗时失控）
        :return: 清扫结果摘要（孤儿总数、已删本地行数、已删 Qdrant 点数）
        """
        active_config = config or cls.get_similarity_config(query_db)
        orphan_total = TicketDao.count_orphan_embedding_objects(query_db)
        result: dict[str, Any] = {
            "orphanTotal": orphan_total,
            "deletedEmbeddingRows": 0,
            "deletedQdrantPoints": 0,
            "batches": 0,
            "abortedReason": None,
        }
        if not orphan_total:
            return result
        logger.info(
            f"工单向量孤儿清扫开始: orphanTotal={orphan_total}, batchSize={batch_size}, maxBatches={max_batches}"
        )
        for _ in range(max_batches):
            orphan_ids = TicketDao.list_orphan_embedding_object_ids(query_db, limit=batch_size, offset=0)
            if not orphan_ids:
                break
            try:
                # 先删 Qdrant 点（按 DB 孤儿行定位死点），失败抛出终止本轮。
                if active_config.get("enabled", True) and active_config.get("provider") == cls.PROVIDER_QDRANT:
                    result["deletedQdrantPoints"] += cls.delete_qdrant_points_by_ids(active_config, orphan_ids)
                # 再删本地向量行并提交；行删成功后死点已消失，下轮定位自动收敛。
                result["deletedEmbeddingRows"] += TicketDao.delete_embedding_records_by_object_ids(query_db, orphan_ids)
                query_db.commit()
            except Exception as exc:
                query_db.rollback()
                result["abortedReason"] = str(exc)
                logger.error(f"工单向量孤儿清扫批次失败终止: batchIds={orphan_ids[:20]}, error={exc}")
                break
            result["batches"] += 1
        logger.info(
            f"工单向量孤儿清扫结束: orphanTotal={orphan_total}, deletedEmbeddingRows={result['deletedEmbeddingRows']}, "
            f"deletedQdrantPoints={result['deletedQdrantPoints']}, batches={result['batches']}, "
            f"aborted={result['abortedReason'] or '-'}"
        )
        return result

    @classmethod
    async def cleanup_orphan_ticket_embeddings_async(
        cls,
        query_db: AsyncSession,
        config: dict[str, Any] | None = None,
        batch_size: int = 500,
        max_batches: int = 20,
    ) -> dict[str, Any]:
        """
        清扫向量记录中的孤儿数据（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param config: 相似度配置，传空则读取当前配置
        :param batch_size: 每批处理孤儿数量
        :param max_batches: 单次清扫最大批次数（防单轮任务耗时失控）
        :return: 清扫结果摘要
        """
        active_config = config or await cls.get_similarity_config_async(query_db)
        orphan_total = await TicketDao.count_orphan_embedding_objects_async(query_db)
        result: dict[str, Any] = {
            "orphanTotal": orphan_total,
            "deletedEmbeddingRows": 0,
            "deletedQdrantPoints": 0,
            "batches": 0,
            "abortedReason": None,
        }
        if not orphan_total:
            return result
        logger.info(
            f"工单向量孤儿清扫开始: orphanTotal={orphan_total}, batchSize={batch_size}, maxBatches={max_batches}"
        )
        for _ in range(max_batches):
            orphan_ids = await TicketDao.list_orphan_embedding_object_ids_async(query_db, limit=batch_size, offset=0)
            if not orphan_ids:
                break
            try:
                if active_config.get("enabled", True) and active_config.get("provider") == cls.PROVIDER_QDRANT:
                    result["deletedQdrantPoints"] += await cls.delete_qdrant_points_by_ids_async(
                        active_config, orphan_ids
                    )
                result["deletedEmbeddingRows"] += await TicketDao.delete_embedding_records_by_object_ids_async(
                    query_db, orphan_ids
                )
                await query_db.commit()
            except Exception as exc:
                await query_db.rollback()
                result["abortedReason"] = str(exc)
                logger.error(f"工单向量孤儿清扫批次失败终止: batchIds={orphan_ids[:20]}, error={exc}")
                break
            result["batches"] += 1
        logger.info(
            f"工单向量孤儿清扫结束: orphanTotal={orphan_total}, deletedEmbeddingRows={result['deletedEmbeddingRows']}, "
            f"deletedQdrantPoints={result['deletedQdrantPoints']}, batches={result['batches']}, "
            f"aborted={result['abortedReason'] or '-'}"
        )
        return result

    @classmethod
    def rebuild_ticket_embeddings(
        cls,
        query_db: Session,
        *,
        ticket_ids: list[int] | None = None,
        page_size: int = 100,
        provider: str | None = None,
        include_qdrant: bool | None = None,
        force_rebuild: bool = False,
    ) -> dict[str, Any]:
        """
        批量重建历史工单向量，文本范围包含标题、描述、AI 摘要和 RCA。
        :param query_db: 数据库会话
        :param ticket_ids: 可选指定工单ID列表
        :param page_size: 每批处理数量
        :param provider: 指定 Provider，传空则读取配置
        :param include_qdrant: 是否同步 Qdrant，传空则由配置决定
        :param force_rebuild: 是否强制重新生成向量
        :return: 重建结果摘要
        """
        active_config = cls.ensure_default_config(query_db)
        if provider:
            active_config["provider"] = cls._normalize_provider(provider)
        safe_page_size = min(max(int(page_size or 100), 1), 500)
        total = TicketDao.count_tickets_for_embedding(query_db, ticket_ids)
        embedding_config = active_config.get("embedding") if isinstance(active_config.get("embedding"), dict) else {}
        qdrant_config = active_config.get("qdrant") if isinstance(active_config.get("qdrant"), dict) else {}
        qdrant_synced = active_config.get("provider") == cls.PROVIDER_QDRANT
        if include_qdrant is not None and bool(include_qdrant) != qdrant_synced:
            logger.info(
                f"忽略手动Qdrant同步覆盖: provider={active_config.get('provider')}, "
                f"requestedIncludeQdrant={include_qdrant}, effectiveQdrantSynced={qdrant_synced}"
            )
        logger.info(
            f"工单向量重建开始: total={total}, specifiedTicketIds={bool(ticket_ids)}, "
            f"pageSize={safe_page_size}, provider={active_config.get('provider')}, "
            f"embeddingProvider={embedding_config.get('provider')}, model={embedding_config.get('model')}, "
            f"configuredDimension={embedding_config.get('dimension')}, includeQdrant={include_qdrant}, "
            f"qdrantSynced={qdrant_synced}, qdrantCollection={qdrant_config.get('collection')}, "
            f"recreateOnDimensionMismatch={qdrant_config.get('recreateCollectionOnDimensionMismatch')}, "
            f"forceRebuild={force_rebuild}"
        )
        processed = 0
        failed = 0
        failed_items: list[dict[str, Any]] = []
        skipped = 0
        idempotent_skipped = 0
        qdrant_synced_from_cache = 0
        abort_reason: str | None = None
        # 单条级异常连续计数：连续失败达到阈值视为接口大面积故障，熔断终止
        consecutive_item_failures = 0
        # 单条级异常累计计数：用于结果摘要与日志
        item_failed = 0
        offset = 0
        while processed + failed < total and not abort_reason:
            current_offset = offset if not ticket_ids else processed + failed
            batch = TicketDao.list_tickets_for_embedding(
                query_db,
                offset=current_offset,
                limit=safe_page_size,
                ticket_ids=ticket_ids,
            )
            if not batch:
                break
            logger.info(
                f"工单向量重建批次开始: offset={current_offset}, batchSize={len(batch)}, "
                f"processed={processed}, failed={failed}"
            )
            rca_map = TicketDao.list_rca_by_ticket_ids_sync(query_db, [ticket.ticket_id for ticket in batch])
            for ticket in batch:
                try:
                    record = cls.vectorize_ticket(
                        query_db,
                        ticket,
                        rca=rca_map.get(ticket.ticket_id),
                        config=active_config,
                        sync_qdrant=include_qdrant,
                        force_rebuild=force_rebuild,
                    )
                    if getattr(record, "_embedding_reused", False):
                        idempotent_skipped += 1
                        if getattr(record, "_qdrant_synced_from_cache", False):
                            qdrant_synced_from_cache += 1
                    processed += 1
                    # 成功一条就清零连续单条失败计数，只统计"连续"失败
                    consecutive_item_failures = 0
                except ExternalEmbeddingUnavailableError as exc:
                    # 接口级异常（网络不通/鉴权失败/endpoint错误）：后续请求必然复现，立即熔断
                    failed += 1
                    abort_reason = str(exc)
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.error(
                        f"外部Embedding接口级异常，停止本次重建后续外部请求: ticket_id={ticket.ticket_id}, "
                        f"ticket_no={ticket.ticket_no}, processed={processed}, failed={failed}, error={exc}"
                    )
                    break
                except ExternalEmbeddingItemError as exc:
                    # 单条级异常（单条超限/超时/限流/瞬时5xx）：跳过该条继续，由连续失败熔断兜底
                    failed += 1
                    item_failed += 1
                    consecutive_item_failures += 1
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.warning(
                        f"工单向量重建单条失败，跳过继续: ticket_id={ticket.ticket_id}, "
                        f"ticket_no={ticket.ticket_no}, processed={processed}, failed={failed}, "
                        f"consecutiveItemFailures={consecutive_item_failures}, error={exc}"
                    )
                    if consecutive_item_failures >= cls.REBUILD_ITEM_FAILURE_ABORT_LIMIT:
                        abort_reason = (
                            f"单条级Embedding异常连续{consecutive_item_failures}次，疑似接口大面积故障，熔断终止: "
                            f"lastError={exc}"
                        )
                        logger.error(
                            f"工单向量重建连续单条失败达到阈值，熔断终止: "
                            f"threshold={cls.REBUILD_ITEM_FAILURE_ABORT_LIMIT}, processed={processed}, failed={failed}"
                        )
                        break
                except Exception as exc:
                    failed += 1
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.warning(
                        f"工单向量重建失败: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, error={exc}"
                    )
            query_db.commit()
            logger.info(
                f"工单向量重建批次结束: offset={current_offset}, processed={processed}, failed={failed}, "
                f"abort={bool(abort_reason)}"
            )
            offset += safe_page_size
        if abort_reason:
            skipped = max(total - processed - failed, 0)
            logger.warning(
                f"工单向量重建提前停止: processed={processed}, failed={failed}, skipped={skipped}, "
                f"reason={abort_reason}"
            )
        logger.info(
            f"工单向量重建结束: total={total}, processed={processed}, failed={failed}, skipped={skipped}, "
            f"provider={active_config.get('provider')}, qdrantSynced={qdrant_synced}"
        )
        # 重建后顺带清扫孤儿向量：迁移整表替换等场景产生的死点重建不补也不删，
        # 会长期占据 Qdrant 检索前排窗口；清扫失败只记录不中断重建结果。
        cleanup_result = cls.cleanup_orphan_ticket_embeddings(query_db, config=active_config)
        return {
            "total": total,
            "processed": processed,
            "failed": failed,
            "itemFailed": item_failed,
            "skipped": skipped,
            "idempotentSkipped": idempotent_skipped,
            "qdrantSyncedFromCache": qdrant_synced_from_cache,
            "abortReason": abort_reason,
            "failedItems": failed_items[:20],
            "provider": active_config.get("provider"),
            "qdrantSynced": qdrant_synced,
            "orphanCleanup": cleanup_result,
        }

    @classmethod
    def _embedding_content_hash(cls, text: str, config: dict[str, Any]) -> str:
        """
        根据向量化字段配置和最终文本计算内容哈希，字段范围变化也会触发重新生成。
        :param text: 实际参与向量化的文本
        :param config: 相似度配置
        :return: 内容哈希
        """
        fields = config.get("fields") if isinstance(config.get("fields"), list) else cls.DEFAULT_CONFIG["fields"]
        payload = {"fields": [str(item) for item in fields], "text": text}
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    @classmethod
    def _config_for_vector_provider(cls, config: dict[str, Any], provider: str) -> dict[str, Any]:
        """
        根据顶层检索 Provider 生成向量化配置，避免外部 Embedding 与本地 hash 互相兜底。
        :param config: 当前相似度配置
        :param provider: 顶层检索 Provider
        :return: 用于生成向量的配置
        """
        resolved = json.loads(json.dumps(config, ensure_ascii=False))
        embedding_config = resolved.get("embedding") if isinstance(resolved.get("embedding"), dict) else {}
        if provider == cls.PROVIDER_LOCAL_HASH:
            embedding_config["provider"] = cls.PROVIDER_LOCAL_HASH
            embedding_config["model"] = cls.MODEL
            embedding_config["version"] = cls.VERSION
            embedding_config["dimension"] = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        elif cls._normalize_embedding_provider(embedding_config.get("provider")) != "openai_compatible":
            raise ValueError(f"检索 Provider={provider} 时，embedding.provider 必须配置为 openai_compatible")
        resolved["embedding"] = embedding_config
        return resolved

    @classmethod
    def _can_reuse_embedding_record(
        cls,
        record: EmbeddingRecord | None,
        content_hash: str,
        configured_dimension: int,
        force_rebuild: bool,
    ) -> bool:
        """
        判断已有向量是否可复用，避免重复调用外部 Embedding。
        :param record: 已有向量记录
        :param content_hash: 当前向量化内容哈希
        :param configured_dimension: 当前配置维度
        :param force_rebuild: 是否强制重建
        :return: 可以复用返回 True
        """
        if force_rebuild or not record:
            return False
        return (
            str(record.content_hash or "") == content_hash
            and int(record.embedding_dimension or 0) == configured_dimension
            and isinstance(record.embedding, list)
            and len(record.embedding) == configured_dimension
        )

    @classmethod
    def search_tickets(cls, query_db: Session, keyword: str, limit: int = 20) -> list[dict]:
        """
        使用自然语言进行相似工单检索，严格按配置 Provider 查询，不做降级或关键词混合。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :return: 带 score 的工单列表
        """
        safe_limit = min(max(limit or 20, 1), 100)
        config = cls.get_similarity_config(query_db)
        if not config.get("enabled", True):
            return []
        provider = cls._normalize_provider(config.get("provider"))
        logger.info(f"工单相似度检索开始: provider={provider}, keywordChars={len(keyword or '')}, limit={safe_limit}")
        data_source = cls.DATA_SOURCE_LOCAL_DB
        if provider == cls.PROVIDER_QDRANT:
            scored, data_source = cls._search_qdrant_with_fallback(query_db, keyword, safe_limit, config)
        elif provider == cls.PROVIDER_EMBEDDING:
            scored = cls._search_embedding(query_db, keyword, safe_limit, config)
        else:
            scored = cls._search_local_hash(query_db, keyword, safe_limit, config)
        return cls._build_ticket_search_result(query_db, scored, safe_limit, config, data_source=data_source)

    @classmethod
    def search_tickets_by_vector(
        cls,
        query_db: Session,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
        exclude_ticket_id: int | None = None,
        use_hybrid: bool = False,
    ) -> list[dict]:
        """
        使用已保存向量查询相似工单，不触发外部 Embedding。
        :param query_db: 数据库会话
        :param query_vector: 当前工单已保存向量
        :param limit: 返回数量
        :param config: 相似度配置
        :param exclude_ticket_id: 排除当前工单ID
        :return: 带 score 的工单列表
        """
        provider = cls._normalize_provider(config.get("provider"))
        safe_limit = min(max(limit or 5, 1), 100)
        data_source = cls.DATA_SOURCE_LOCAL_DB
        # Qdrant 超额取：集合残留死点会挤占前排窗口，按倍数扩大取回量，
        # 装配层按 ticket 表存活过滤后再截断到 safe_limit；本地扫描按需全量
        # 打分后自身截断，无需超额。
        oversample_limit = min(safe_limit * cls.QDRANT_SEARCH_OVERSAMPLE_FACTOR, 500)
        if provider == cls.PROVIDER_QDRANT:
            if cls._qdrant_fallback_enabled(config) and cls._qdrant_breaker_open():
                logger.warning("Qdrant熔断期内，缓存向量检索直接走本地库")
                scored = cls.search_embedding_records_by_vector(
                    query_db, query_vector, oversample_limit, config, cls.PROVIDER_EMBEDDING
                )
                data_source = cls.DATA_SOURCE_LOCAL_DB
            else:
                try:
                    scored = cls.search_qdrant_by_vector(query_vector, oversample_limit, config)
                    cls._record_qdrant_success()
                    data_source = cls.DATA_SOURCE_QDRANT
                except Exception as exc:
                    if not cls._qdrant_fallback_enabled(config):
                        raise
                    cls._record_qdrant_failure(exc)
                    logger.warning(f"Qdrant缓存向量查询异常，回退本地向量扫描: error={exc}")
                    scored = cls.search_embedding_records_by_vector(
                        query_db, query_vector, oversample_limit, config, cls.PROVIDER_EMBEDDING
                    )
                    data_source = cls.DATA_SOURCE_LOCAL_DB
        else:
            scored = cls.search_embedding_records_by_vector(query_db, query_vector, oversample_limit, config, provider)
        if exclude_ticket_id:
            scored.pop(int(exclude_ticket_id), None)
        return cls._build_ticket_search_result(query_db, scored, safe_limit, config, data_source=data_source)

    @classmethod
    def search_embedding_records_by_vector(
        cls,
        query_db: Session,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
        provider: str,
        embedding_scope: str = SCOPE_SYMPTOM,
    ) -> dict[int, float]:
        """
        使用数据库中保存的向量记录计算相似度。
        :param query_db: 数据库会话
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param config: 相似度配置
        :param provider: local_hash 或 embedding
        :return: 工单ID到分数的映射
        """
        vector_config = cls._config_for_vector_provider(config, provider)
        embedding_config = vector_config.get("embedding") if isinstance(vector_config.get("embedding"), dict) else {}
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        return cls._score_embedding_pages(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
        )

    @classmethod
    def search_qdrant_by_vector(
        cls,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用已保存向量查询 Qdrant，不调用外部 Embedding。
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        cls._ensure_qdrant_collection(config, expected_dimension=len(query_vector), allow_recreate=False)
        url = cls._qdrant_url(qdrant_config, f"/collections/{qdrant_config.get('collection')}/points/search")
        payload = {
            "vector": query_vector,
            "limit": limit,
            "with_payload": True,
            "score_threshold": config.get("threshold", 0.05),
        }
        response = httpx.post(
            url,
            headers=cls._qdrant_headers(qdrant_config),
            json=payload,
            timeout=cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120),
        )
        cls._raise_for_qdrant_status(response, "使用缓存向量查询相似工单")
        rows = response.json().get("result") or []
        scored: dict[int, float] = {}
        for row in rows:
            payload_data = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            ticket_id = cls._safe_int(payload_data.get("ticketId") or row.get("id"), 0, 0, 9223372036854775807)
            if ticket_id > 0:
                scored[ticket_id] = max(scored.get(ticket_id, 0.0), float(row.get("score") or 0.0))
        return scored

    @classmethod
    def _search_local_hash(
        cls,
        query_db: Session,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用本地 JSON 向量记录计算余弦相似度。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        local_config = cls._config_for_vector_provider(config, cls.PROVIDER_LOCAL_HASH)
        query_vector = cls.embed_text(keyword, local_config)
        model = cls.MODEL
        version = cls.VERSION
        return cls._score_embedding_pages(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
            keyword=keyword,
        )

    @classmethod
    def _search_embedding(
        cls,
        query_db: Session,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用本地数据库中保存的外部 Embedding 向量计算余弦相似度。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        if cls._normalize_embedding_provider(embedding_config.get("provider")) != "openai_compatible":
            raise ValueError("检索 Provider=embedding 时，embedding.provider 必须配置为 openai_compatible")
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        vector_config = cls._config_for_vector_provider(config, cls.PROVIDER_EMBEDDING)
        query_vector = cls.embed_text(keyword, vector_config)
        return cls._score_embedding_pages(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
            keyword=keyword,
        )

    @classmethod
    def _resolve_signal_prescreen_ids(
        cls,
        query_db: Session,
        keyword: str,
        config: dict[str, Any],
    ) -> list[int] | None:
        """
        从检索关键词提取精确信号（错误码/Trace ID/Request ID），按信号索引预筛候选工单。

        :param query_db: 数据库会话
        :param keyword: 原始检索文本
        :param config: 相似度配置
        :return: 命中信号的工单ID列表；提取不到信号时返回 None（表示不预筛、全量扫描）
        """
        if not config.get("signalPrescreenEnabled", True):
            return None
        signal_values = TicketSimilarityProfileService.extract_signal_values(keyword or "")
        if not signal_values:
            return None
        ticket_ids: set[int] = set()
        for signal_type in ("error_code", "trace_id", "request_id"):
            values = signal_values.get(signal_type) or []
            if not values:
                continue
            for tid in TicketDao.list_ticket_ids_by_similarity_signals(query_db, signal_type, values):
                ticket_ids.add(tid)
        return sorted(ticket_ids) if ticket_ids else None

    @classmethod
    def _score_embedding_pages(
        cls,
        query_db: Session,
        query_vector: list[float],
        limit: int,
        model: str,
        version: str,
        config: dict[str, Any],
        keyword: str = "",
    ) -> dict[int, float]:
        """
        分页扫描向量记录计算余弦相似度，替代 yield_per 全量迭代。

        内存背景：2664 条 × 1024 维向量 JSON 反序列化约 85MB Python 对象，
        yield_per 模式下已迭代实体累积在 session 身份映射中且 glibc arena
        不归还，单次检索实测 +45MB、GC 后仍 +31MB 不回落；分页查询每页
        实体在页处理完毕后即可释放，峰值稳定在页大小级别。

        :param query_db: 数据库会话
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param model: 向量模型标识
        :param version: 向量版本
        :param config: 相似度配置
        :param keyword: 可选原始检索文本，用于提取信号做候选预筛
        :return: 工单ID到分数的映射
        """
        threshold = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        prescreen_ids = cls._resolve_signal_prescreen_ids(query_db, keyword, config)
        scored: dict[int, float] = {}
        for page in TicketDao.iter_ticket_embedding_pages(
            query_db,
            model,
            version,
            embedding_scope=cls.SCOPE_SYMPTOM,
            page_size=cls.EMBEDDING_SCAN_PAGE_SIZE,
            object_ids=prescreen_ids,
        ):
            for record in page:
                if not isinstance(record.embedding, list):
                    continue
                score = cls._cosine(query_vector, record.embedding)
                if score > threshold:
                    scored[record.object_id] = max(scored.get(record.object_id, 0.0), score)
            # 页处理完毕立即失效页内实体，防止 session 身份映射跨页累积。
            cls._expire_session_objects(query_db)
        return dict(sorted(scored.items(), key=lambda item: item[1], reverse=True)[:limit])

    @staticmethod
    def _expire_session_objects(query_db: Session) -> None:
        """
        失效当前会话已加载的实体，异常时静默跳过（测试中可能是 mock 会话）。

        :param query_db: 数据库会话
        :return: 无
        """
        try:
            query_db.expire_all()
        except AttributeError:
            pass

    @classmethod
    def _build_ticket_search_result(
        cls,
        query_db: Session,
        scored: dict[int, float],
        limit: int,
        config: dict[str, Any],
        data_source: str = "",
    ) -> list[dict]:
        """
        根据分数映射装配工单搜索结果。
        :param query_db: 数据库会话
        :param scored: 工单ID到分数的映射
        :param limit: 返回数量
        :param config: 相似度配置
        :param data_source: 数据来源标注（qdrant 或 local_db），空表示本地 Provider 无需标注
        :return: 搜索结果列表
        """
        threshold = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        top_ids = [
            ticket_id
            for ticket_id, _score in sorted(scored.items(), key=lambda item: item[1], reverse=True)
            if _score >= threshold
        ][:limit]
        ticket_map = {ticket.ticket_id: ticket for ticket in TicketDao.get_tickets_by_ids(query_db, top_ids)}
        # 候选与存活对比日志：Qdrant 集合残留死点被过滤时在此可见，用于发现窗口污染。
        missing_ids = [ticket_id for ticket_id in top_ids if ticket_id not in ticket_map]
        if missing_ids:
            logger.warning(
                f"相似检索候选含已不存在工单，已过滤: dataSource={data_source or '-'}, "
                f"candidateCount={len(top_ids)}, missingCount={len(missing_ids)}, missingTicketIds={missing_ids[:20]}"
            )
        result = []
        for ticket_id in top_ids:
            ticket = ticket_map.get(ticket_id)
            if not ticket:
                continue
            item = CamelCaseUtil.transform_result(ticket)
            item["score"] = round(scored[ticket_id], 4)
            if data_source:
                item["dataSource"] = data_source
            result.append(item)
        return result

    @classmethod
    def _upsert_qdrant_ticket(
        cls,
        config: dict[str, Any],
        ticket: Ticket,
        vector: list[float],
        text: str,
        model: str,
        version: str,
        content_hash: str,
        reused: bool = False,
    ) -> None:
        """
        将单个工单向量写入 Qdrant。
        :param config: 相似度配置
        :param ticket: 工单对象
        :param vector: 向量
        :param text: 入库文本
        :param model: Embedding 模型
        :param version: Embedding 版本
        :param content_hash: 与本地向量记录一致的内容哈希
        :param reused: 是否复用已有向量写入 Qdrant
        :return: 无
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        logger.info(
            f"Qdrant写入开始: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"collection={qdrant_config.get('collection')}, vectorDimension={len(vector)}, "
            f"model={model}, version={version}, reused={reused}"
        )
        cls._ensure_qdrant_collection(config, expected_dimension=len(vector), allow_recreate=True)
        url = cls._qdrant_url(qdrant_config, f"/collections/{qdrant_config.get('collection')}/points")
        payload = {
            "points": [
                {
                    "id": int(ticket.ticket_id),
                    "vector": vector,
                    "payload": {
                        "objectType": "ticket",
                        "ticketId": int(ticket.ticket_id),
                        "ticketNo": ticket.ticket_no,
                        "title": ticket.title,
                        "moduleName": ticket.module_name,
                        "categoryName": ticket.category_name,
                        "model": model,
                        "version": version,
                        "contentHash": content_hash,
                        "updateTime": datetime.now().isoformat(),
                    },
                }
            ]
        }
        response = httpx.put(
            url,
            headers=cls._qdrant_headers(qdrant_config),
            json=payload,
            timeout=cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120),
        )
        cls._raise_for_qdrant_status(response, f"写入工单向量: ticket_id={ticket.ticket_id}")
        logger.info(
            f"Qdrant写入完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"collection={qdrant_config.get('collection')}, vectorDimension={len(vector)}, reused={reused}"
        )

    @classmethod
    def delete_ticket_from_qdrant(
        cls,
        config: dict[str, Any],
        ticket_id: int,
    ) -> bool:
        """
        从 Qdrant 集合删除指定工单的向量点。

        工单删除（软删）或清理链路调用：软删不清向量会让死点长期占据 Qdrant
        检索前排窗口（点 ID 即工单ID，可精确按 ID 删除）。
        collection 不存在视为已清理返回 False；删除失败不抛出，避免影响删除
        工单主流程，由日志告警与兜底重建任务的孤儿清扫二次收敛。
        :param config: 相似度配置
        :param ticket_id: 工单ID（即 Qdrant 点 ID）
        :return: 是否执行了删除请求（collection 不存在返回 False）
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            logger.warning(f"Qdrant删点跳过: ticket_id={ticket_id}, reason=collection未配置")
            return False
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        detail_response = httpx.get(detail_url, headers=headers, timeout=timeout)
        if detail_response.status_code == 404:
            logger.info(f"Qdrant删点跳过: ticket_id={ticket_id}, collection={collection}, reason=collection不存在")
            return False
        cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
        delete_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}/points/delete")
        delete_response = httpx.post(
            delete_url,
            headers=headers,
            json={"points": [int(ticket_id)]},
            timeout=timeout,
        )
        cls._raise_for_qdrant_status(delete_response, f"删除工单向量点: ticket_id={ticket_id}")
        logger.info(f"Qdrant删点完成: ticket_id={ticket_id}, collection={collection}")
        return True

    @classmethod
    async def delete_ticket_from_qdrant_async(
        cls,
        config: dict[str, Any],
        ticket_id: int,
    ) -> bool:
        """
        从 Qdrant 集合删除指定工单的向量点（异步主方法，语义与同步版一致）。
        :param config: 相似度配置
        :param ticket_id: 工单ID（即 Qdrant 点 ID）
        :return: 是否执行了删除请求（collection 不存在返回 False）
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            logger.warning(f"Qdrant删点跳过: ticket_id={ticket_id}, reason=collection未配置")
            return False
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        async with httpx.AsyncClient(timeout=timeout) as client:
            detail_response = await client.get(detail_url, headers=headers)
            if detail_response.status_code == 404:
                logger.info(f"Qdrant删点跳过: ticket_id={ticket_id}, collection={collection}, reason=collection不存在")
                return False
            cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
            delete_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}/points/delete")
            delete_response = await client.post(
                delete_url,
                headers=headers,
                json={"points": [int(ticket_id)]},
            )
            cls._raise_for_qdrant_status(delete_response, f"删除工单向量点: ticket_id={ticket_id}")
        logger.info(f"Qdrant删点完成: ticket_id={ticket_id}, collection={collection}")
        return True

    @classmethod
    def delete_qdrant_points_by_ids(
        cls,
        config: dict[str, Any],
        ticket_ids: list[int],
    ) -> int:
        """
        按 ID 批量删除 Qdrant 向量点（孤儿清扫用）。

        任意批次删除失败抛出异常由调用方终止本轮清扫：Qdrant 点先删、本地
        向量行后删的顺序保证失败时不产生「DB 行已删但 Qdrant 点永残留」的
        不可见孤儿（清扫按 DB 孤儿行定位死点，行先删会让死点失去定位依据）。
        :param config: 相似度配置
        :param ticket_ids: 工单ID列表（即 Qdrant 点 ID）
        :return: 已成功删除的点数
        """
        if not ticket_ids:
            return 0
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            logger.warning(f"Qdrant批量删点跳过: count={len(ticket_ids)}, reason=collection未配置")
            return 0
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        detail_response = httpx.get(detail_url, headers=headers, timeout=timeout)
        if detail_response.status_code == 404:
            logger.info(f"Qdrant批量删点跳过: collection={collection}, reason=collection不存在")
            return 0
        cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
        delete_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}/points/delete")
        # 单点删除接口按 500 一批请求，控制单次请求体规模。
        deleted = 0
        for chunk_start in range(0, len(ticket_ids), 500):
            chunk = [int(item) for item in ticket_ids[chunk_start : chunk_start + 500]]
            delete_response = httpx.post(delete_url, headers=headers, json={"points": chunk}, timeout=timeout)
            cls._raise_for_qdrant_status(delete_response, f"批量删除向量点: count={len(chunk)}")
            deleted += len(chunk)
        logger.info(f"Qdrant批量删点完成: collection={collection}, deleted={deleted}")
        return deleted

    @classmethod
    async def delete_qdrant_points_by_ids_async(
        cls,
        config: dict[str, Any],
        ticket_ids: list[int],
    ) -> int:
        """
        按 ID 批量删除 Qdrant 向量点（异步主方法，语义与同步版一致）。
        :param config: 相似度配置
        :param ticket_ids: 工单ID列表（即 Qdrant 点 ID）
        :return: 已成功删除的点数
        """
        if not ticket_ids:
            return 0
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            logger.warning(f"Qdrant批量删点跳过: count={len(ticket_ids)}, reason=collection未配置")
            return 0
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        async with httpx.AsyncClient(timeout=timeout) as client:
            detail_response = await client.get(detail_url, headers=headers)
            if detail_response.status_code == 404:
                logger.info(f"Qdrant批量删点跳过: collection={collection}, reason=collection不存在")
                return 0
            cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
            delete_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}/points/delete")
            deleted = 0
            for chunk_start in range(0, len(ticket_ids), 500):
                chunk = [int(item) for item in ticket_ids[chunk_start : chunk_start + 500]]
                delete_response = await client.post(delete_url, headers=headers, json={"points": chunk})
                cls._raise_for_qdrant_status(delete_response, f"批量删除向量点: count={len(chunk)}")
                deleted += len(chunk)
        logger.info(f"Qdrant批量删点完成: collection={collection}, deleted={deleted}")
        return deleted

    @classmethod
    def _ensure_qdrant_collection(
        cls, config: dict[str, Any], expected_dimension: int | None = None, allow_recreate: bool = False
    ) -> None:
        """
        确保 Qdrant collection 存在，配置关闭自动创建时只做存在性校验。
        :param config: 相似度配置
        :param expected_dimension: 本次要写入或查询的实际向量维度
        :param allow_recreate: 当前调用链是否允许维度不一致时重建 collection
        :return: 无
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            raise ValueError("Qdrant collection 未配置")
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        detail_response = httpx.get(detail_url, headers=headers, timeout=timeout)
        if detail_response.status_code == 200:
            collection_dimension = cls._extract_qdrant_vector_size(detail_response.json())
            logger.info(
                f"Qdrant collection检查: collection={collection}, status=exists, "
                f"collectionDimension={collection_dimension}, expectedDimension={expected_dimension}, "
                f"allowRecreate={allow_recreate}"
            )
            if expected_dimension and collection_dimension and collection_dimension != expected_dimension:
                if allow_recreate and qdrant_config.get("recreateCollectionOnDimensionMismatch", False):
                    logger.warning(
                        f"Qdrant collection 维度不一致，按配置删除并重建: collection={collection}, "
                        f"collectionDimension={collection_dimension}, vectorDimension={expected_dimension}"
                    )
                    cls._recreate_qdrant_collection(
                        detail_url=detail_url,
                        headers=headers,
                        timeout=timeout,
                        collection=collection,
                        vector_size=expected_dimension,
                        distance=qdrant_config.get("distance") or "Cosine",
                    )
                    return
                raise ValueError(
                    f"Qdrant collection 向量维度不一致: collection={collection}, "
                    f"collectionDimension={collection_dimension}, vectorDimension={expected_dimension}。"
                    f"请确认 Embedding 配置 dimension/model 与既有 collection 一致，"
                    f"或使用新 collection 后重新重建向量。"
                )
            return
        if detail_response.status_code != 404 or not qdrant_config.get("createCollection", True):
            logger.warning(
                f"Qdrant collection检查失败且不创建: collection={collection}, "
                f"status={detail_response.status_code}, createCollection={qdrant_config.get('createCollection', True)}"
            )
            cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        configured_dimension = embedding_config.get("dimension") if isinstance(embedding_config, dict) else None
        vector_size = cls._safe_int(expected_dimension or configured_dimension, cls.DIMENSION, 1, 16384)
        logger.info(
            f"Qdrant collection不存在，准备创建: collection={collection}, vectorSize={vector_size}, "
            f"distance={qdrant_config.get('distance') or 'Cosine'}"
        )
        create_payload = {"vectors": {"size": vector_size, "distance": qdrant_config.get("distance") or "Cosine"}}
        create_response = httpx.put(detail_url, headers=headers, json=create_payload, timeout=timeout)
        cls._raise_for_qdrant_status(create_response, f"创建 collection: collection={collection}")
        logger.info(f"Qdrant collection创建完成: collection={collection}, vectorSize={vector_size}")

    @classmethod
    def list_qdrant_collections(cls, config: dict[str, Any]) -> dict[str, Any]:
        """
        查询 Qdrant collection 列表并解析默认向量维度，供配置页面提示维度匹配情况。
        :param config: 相似度配置或仅包含 qdrant 的配置
        :return: collection 列表、当前配置维度和服务地址
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else config
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        url = cls._qdrant_url(qdrant_config, "/collections")
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        response = httpx.get(url, headers=headers, timeout=timeout)
        cls._raise_for_qdrant_status(response, "查询 collection 列表")
        rows = (response.json().get("result") or {}).get("collections") or []
        collections: list[dict[str, Any]] = []
        for row in rows:
            collection_name = str((row or {}).get("name") or "").strip()
            if not collection_name:
                continue
            collections.append(cls._get_qdrant_collection_summary(qdrant_config, collection_name, headers, timeout))
        configured_dimension = cls._safe_int(embedding_config.get("dimension"), 0, 0, 16384)
        return {
            "collections": collections,
            "configuredDimension": configured_dimension or None,
            "url": str(qdrant_config.get("url") or "").strip(),
        }

    @classmethod
    def _get_qdrant_collection_summary(
        cls,
        qdrant_config: dict[str, Any],
        collection_name: str,
        headers: dict[str, str],
        timeout: int,
    ) -> dict[str, Any]:
        """
        查询单个 Qdrant collection 摘要信息。
        :param qdrant_config: Qdrant 配置
        :param collection_name: collection 名称
        :param headers: 请求头
        :param timeout: 超时时间
        :return: collection 摘要
        """
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection_name}")
        detail_response = httpx.get(detail_url, headers=headers, timeout=timeout)
        cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection_name}")
        detail = detail_response.json()
        vector_info = cls._extract_qdrant_vector_info(detail)
        status = ((detail.get("result") or {}).get("status") if isinstance(detail, dict) else "") or ""
        return {
            "name": collection_name,
            "dimension": vector_info.get("size"),
            "distance": vector_info.get("distance"),
            "status": status,
            "namedVectors": vector_info.get("namedVectors", False),
        }

    @classmethod
    def _recreate_qdrant_collection(
        cls,
        *,
        detail_url: str,
        headers: dict[str, str],
        timeout: int,
        collection: str,
        vector_size: int,
        distance: str,
    ) -> None:
        """
        删除并按当前向量维度重建 Qdrant collection，仅用于手动允许的写入链路。
        :param detail_url: collection 详情地址
        :param headers: Qdrant 请求头
        :param timeout: 请求超时时间
        :param collection: collection 名称
        :param vector_size: 新 collection 向量维度
        :param distance: 向量距离算法
        :return: 无
        """
        delete_response = httpx.delete(detail_url, headers=headers, timeout=timeout)
        if delete_response.status_code != 404:
            cls._raise_for_qdrant_status(delete_response, f"删除 collection: collection={collection}")
        else:
            logger.info(f"Qdrant collection删除跳过: collection={collection}, reason=collection不存在")
        create_payload = {"vectors": {"size": vector_size, "distance": distance}}
        create_response = httpx.put(detail_url, headers=headers, json=create_payload, timeout=timeout)
        if create_response.status_code == 409:
            detail_response = httpx.get(detail_url, headers=headers, timeout=timeout)
            cls._raise_for_qdrant_status(detail_response, f"确认 collection: collection={collection}")
            collection_dimension = cls._extract_qdrant_vector_size(detail_response.json())
            if collection_dimension == vector_size:
                logger.info(
                    f"Qdrant collection并发重建已完成: collection={collection}, vectorSize={vector_size}, "
                    f"reason=创建返回409但维度已匹配"
                )
                return
        cls._raise_for_qdrant_status(create_response, f"重建 collection: collection={collection}")
        logger.info(f"Qdrant collection重建完成: collection={collection}, vectorSize={vector_size}")

    @classmethod
    def _extract_qdrant_vector_size(cls, collection_detail: dict[str, Any]) -> int | None:
        """
        从 Qdrant collection 详情中解析默认向量维度，无法识别命名向量时返回空。
        :param collection_detail: Qdrant collection 详情响应
        :return: 默认向量维度
        """
        return cls._extract_qdrant_vector_info(collection_detail).get("size")

    @classmethod
    def _extract_qdrant_vector_info(cls, collection_detail: dict[str, Any]) -> dict[str, Any]:
        """
        从 Qdrant collection 详情中解析向量维度、距离算法和是否命名向量。
        :param collection_detail: collection 详情响应
        :return: 向量信息
        """
        result = collection_detail.get("result") if isinstance(collection_detail, dict) else {}
        config = result.get("config") if isinstance(result, dict) else {}
        params = config.get("params") if isinstance(config, dict) else {}
        vectors = params.get("vectors") if isinstance(params, dict) else {}
        if isinstance(vectors, dict) and "size" in vectors:
            return {
                "size": cls._safe_int(vectors.get("size"), 0, 0, 16384) or None,
                "distance": vectors.get("distance"),
                "namedVectors": False,
            }
        if isinstance(vectors, dict) and vectors:
            first_name = next(iter(vectors.keys()))
            first_vector = vectors.get(first_name) if isinstance(vectors.get(first_name), dict) else {}
            return {
                "size": cls._safe_int(first_vector.get("size"), 0, 0, 16384) or None,
                "distance": first_vector.get("distance"),
                "namedVectors": True,
            }
        return {"size": None, "distance": None, "namedVectors": False}

    @classmethod
    def build_config_with_qdrant_override(
        cls,
        query_db: Session,
        qdrant_override: dict[str, Any] | None = None,
        embedding_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        基于已保存配置叠加页面未保存的 Qdrant/Embedding 配置，用于即时预览 collection。
        :param query_db: 数据库会话
        :param qdrant_override: 页面当前 Qdrant 表单
        :param embedding_override: 页面当前 Embedding 表单
        :return: 合并后的配置
        """
        config = cls.get_similarity_config(query_db)
        if isinstance(qdrant_override, dict):
            config["qdrant"] = cls._deep_merge(config.get("qdrant") or {}, qdrant_override)
        if isinstance(embedding_override, dict):
            config["embedding"] = cls._deep_merge(config.get("embedding") or {}, embedding_override)
        return cls._normalize_config_for_save(config)

    @classmethod
    async def build_config_with_qdrant_override_async(
        cls,
        query_db: AsyncSession,
        qdrant_override: dict[str, Any] | None = None,
        embedding_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        基于已保存配置叠加页面未保存的 Qdrant/Embedding 配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param qdrant_override: 页面当前 Qdrant 表单
        :param embedding_override: 页面当前 Embedding 表单
        :return: 合并后的配置
        """
        config = await cls.get_similarity_config_async(query_db)
        if isinstance(qdrant_override, dict):
            config["qdrant"] = cls._deep_merge(config.get("qdrant") or {}, qdrant_override)
        if isinstance(embedding_override, dict):
            config["embedding"] = cls._deep_merge(config.get("embedding") or {}, embedding_override)
        return cls._normalize_config_for_save(config)

    @classmethod
    def _raise_for_qdrant_status(cls, response: httpx.Response, action: str) -> None:
        """
        检查 Qdrant HTTP 响应，失败时带上响应体，便于从日志判断具体原因。
        :param response: requests 响应对象
        :param action: 当前 Qdrant 操作描述
        :return: 无
        """
        if response.status_code < 400:
            return
        detail = response.text[:1000] if response.text else ""
        try:
            request = response.request
        except RuntimeError:
            request = httpx.Request("GET", "http://qdrant.invalid")
        raise httpx.HTTPStatusError(
            f"Qdrant请求失败: action={action}, status={response.status_code}, detail={detail}",
            request=request,
            response=response,
        )

    @classmethod
    def _qdrant_fallback_enabled(cls, config: dict[str, Any]) -> bool:
        """
        判断读侧 Qdrant 异常时是否允许回退本地向量扫描。
        :param config: 相似度配置
        :return: 允许回退返回 True
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        return bool(qdrant_config.get("fallbackToLocal", True))

    @classmethod
    def _qdrant_breaker_open(cls) -> bool:
        """
        判断 Qdrant 读侧熔断是否处于打开状态；打开期间直接走本地库，不再等待 Qdrant 超时。
        :return: 熔断打开返回 True
        """
        state = cls._qdrant_breaker_state
        if state.get("consecutive_failures", 0) < cls.QDRANT_FALLBACK_BREAKER_THRESHOLD:
            return False
        return time.monotonic() < float(state.get("open_until") or 0.0)

    @classmethod
    def _record_qdrant_failure(cls, error: Exception) -> None:
        """
        记录 Qdrant 读侧失败，连续失败达到阈值后打开熔断。
        :param error: 本次失败异常
        :return: 无
        """
        state = cls._qdrant_breaker_state
        state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
        if state["consecutive_failures"] >= cls.QDRANT_FALLBACK_BREAKER_THRESHOLD:
            state["open_until"] = time.monotonic() + cls.QDRANT_FALLBACK_BREAKER_SECONDS
            logger.warning(
                f"Qdrant读侧熔断打开: consecutiveFailures={state['consecutive_failures']}, "
                f"openSeconds={cls.QDRANT_FALLBACK_BREAKER_SECONDS}, lastError={error}"
            )

    @classmethod
    def _record_qdrant_success(cls) -> None:
        """
        记录 Qdrant 读侧成功，重置熔断计数。
        :return: 无
        """
        cls._qdrant_breaker_state["consecutive_failures"] = 0
        cls._qdrant_breaker_state["open_until"] = 0.0

    @classmethod
    def _search_qdrant_with_fallback(
        cls,
        query_db: Session,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> tuple[dict[int, float], str]:
        """
        按 Qdrant 检索并在异常时回退本地向量扫描（同步读链路统一入口）。

        回退范围：Qdrant 连接失败、超时、HTTP 错误、collection 维度不一致等读侧异常；
        写侧仍严格报错不回退。查询向量只生成一次，Qdrant 与本地回退共用，
        回退时不重复调用外部 Embedding；Embedding 接口自身故障不属于 Qdrant
        回退范围（本地扫描同样依赖该向量），直接抛出。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: (工单ID到分数的映射, 数据来源标注 qdrant 或 local_db)
        """
        fallback_enabled = cls._qdrant_fallback_enabled(config)
        if cls._qdrant_breaker_open():
            logger.warning(f"Qdrant熔断期内直接走本地库检索: keywordChars={len(keyword or '')}")
            return cls._search_embedding(query_db, keyword, limit, config), cls.DATA_SOURCE_LOCAL_DB
        query_vector = cls.embed_text(keyword, config)
        try:
            scored = cls.search_qdrant_by_vector(query_vector, limit, config)
            cls._record_qdrant_success()
            return scored, cls.DATA_SOURCE_QDRANT
        except Exception as exc:
            if not fallback_enabled:
                raise
            cls._record_qdrant_failure(exc)
            logger.warning(
                f"Qdrant查询异常，回退本地向量扫描: keywordChars={len(keyword or '')}, error={exc}"
            )
            scored = cls.search_embedding_records_by_vector(
                query_db, query_vector, limit, config, cls.PROVIDER_EMBEDDING
            )
            return scored, cls.DATA_SOURCE_LOCAL_DB

    @classmethod
    async def _search_qdrant_with_fallback_async(
        cls,
        query_db: AsyncSession,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> tuple[dict[int, float], str]:
        """
        按 Qdrant 检索并在异常时回退本地向量扫描（异步读链路统一入口，语义与同步版一致）。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: (工单ID到分数的映射, 数据来源标注 qdrant 或 local_db)
        """
        fallback_enabled = cls._qdrant_fallback_enabled(config)
        if cls._qdrant_breaker_open():
            logger.warning(f"Qdrant熔断期内直接走本地库检索: keywordChars={len(keyword or '')}")
            return await cls._search_embedding_async(query_db, keyword, limit, config), cls.DATA_SOURCE_LOCAL_DB
        query_vector = await cls.embed_text_async(keyword, config)
        try:
            scored = await cls.search_qdrant_by_vector_async(query_vector, limit, config)
            cls._record_qdrant_success()
            return scored, cls.DATA_SOURCE_QDRANT
        except Exception as exc:
            if not fallback_enabled:
                raise
            cls._record_qdrant_failure(exc)
            logger.warning(
                f"Qdrant查询异常，回退本地向量扫描: keywordChars={len(keyword or '')}, error={exc}"
            )
            scored = await cls.search_embedding_records_by_vector_async(
                query_db, query_vector, limit, config, cls.PROVIDER_EMBEDDING
            )
            return scored, cls.DATA_SOURCE_LOCAL_DB

    @classmethod
    def _embed_text_openai_compatible(
        cls, text: str, embedding_config: dict[str, Any], token_usage_out: dict[str, Any] | None = None
    ) -> list[float]:
        """
        调用兼容 OpenAI /v1/embeddings 的接口生成向量。
        :param text: 原始文本
        :param embedding_config: Embedding 配置
        :param token_usage_out: 可选输出容器；调用成功后会把上游 usage
            （prompt_tokens/total_tokens）写入该 dict，供审计统计。
        :return: 向量
        """
        endpoint = str(embedding_config.get("endpoint") or "").strip()
        if not endpoint:
            raise ValueError("Embedding endpoint 未配置")
        # 兜底截断：文本超过配置的 maxTextChars 时按字符数截断，避免上游模型
        # 超过 token 上限返回参数无效（如 SiliconFlow bge-m3 的 20015）。
        # 截断只影响本次送入外部接口的内容；内容哈希基于完整文本计算，结果可复现。
        max_text_chars = cls._safe_int(embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000)
        request_text = text
        if max_text_chars > 0 and len(request_text) > max_text_chars:
            logger.warning(
                f"外部Embedding文本超限截断: provider=openai_compatible, model={embedding_config.get('model')}, "
                f"originalChars={len(request_text)}, maxTextChars={max_text_chars}"
            )
            request_text = request_text[:max_text_chars]
        headers = {"Content-Type": "application/json"}
        api_key = str(embedding_config.get("apiKey") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {"model": embedding_config.get("model"), "input": request_text}
        request_params = embedding_config.get("requestParams")
        if isinstance(request_params, dict):
            payload.update(request_params)
        dimension = cls._safe_int(embedding_config.get("dimension"), 0, 0, 16384)
        logger.info(
            f"外部Embedding请求开始: provider=openai_compatible, model={embedding_config.get('model')}, "
            f"configuredDimension={dimension}, requestParamKeys={list(payload.keys())}, "
            f"textChars={len(request_text)}, originalChars={len(text)}, endpoint={endpoint.split('?')[0]}"
        )
        response = httpx.post(
            endpoint,
            headers=headers,
            json=payload,
            timeout=cls._safe_int(embedding_config.get("timeoutSeconds"), 15, 1, 120),
        )
        if response.status_code != 200:
            logger.error(
                f"请求embeddings接口异常: endpoint={endpoint.split('?')[0]}, "
                f"headerKeys={list(headers.keys())}, response={response.text}"
            )
        if response.status_code >= 400:
            try:
                request = response.request
            except RuntimeError:
                request = httpx.Request("POST", endpoint)
            raise httpx.HTTPStatusError(
                f"Embedding请求失败: status={response.status_code}, detail={response.text[:1000]}",
                request=request,
                response=response,
            )
        data = response.json()
        vector = ((data.get("data") or [{}])[0] or {}).get("embedding")
        if not isinstance(vector, list):
            raise ValueError("Embedding 接口未返回 data[0].embedding")
        result = [float(item) for item in vector]
        # 透出上游 Token 用量；embeddings 接口的用量字段为 prompt_tokens/total_tokens
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(token_usage_out, dict) and isinstance(usage, dict):
            extracted = {key: usage[key] for key in ("prompt_tokens", "total_tokens") if usage.get(key) is not None}
            if extracted:
                token_usage_out.update(extracted)
        logger.info(
            f"外部Embedding请求完成: provider=openai_compatible, model={embedding_config.get('model')}, "
            f"configuredDimension={dimension}, returnedDimension={len(result)}, "
            f"promptTokens={(usage or {}).get('prompt_tokens') if isinstance(usage, dict) else None}"
        )
        if dimension > 0 and len(result) != dimension:
            logger.error(
                f"Embedding接口返回维度与配置不一致，流程中断: model={embedding_config.get('model')}, "
                f"expected={dimension}, actual={len(result)}, endpoint={endpoint.split('?')[0]}"
            )
            raise ValueError(f"Embedding接口返回维度与配置不一致: expected={dimension}, actual={len(result)}")
        return result

    @classmethod
    def _embed_text_local_hash(cls, text: str, dimension: int | None = None) -> list[float]:
        """
        将文本转换为固定维度的本地哈希向量。
        :param text: 原始文本
        :param dimension: 向量维度
        :return: 归一化向量
        """
        safe_dimension = dimension or cls.DIMENSION
        vector = [0.0] * safe_dimension
        for token in cls._tokens(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % safe_dimension
            sign = 1 if digest[4] % 2 == 0 else -1
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            return vector
        return [round(value / norm, 6) for value in vector]

    @classmethod
    def _tokens(cls, text: str) -> list[str]:
        """
        将中英文混合文本切分为哈希向量 token。
        :param text: 原始文本
        :return: token 列表
        """
        normalized = (text or "").lower()
        words = re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]", normalized)
        cjk = [word for word in words if re.fullmatch(r"[\u4e00-\u9fff]", word)]
        cjk_bigrams = [f"{cjk[index]}{cjk[index + 1]}" for index in range(len(cjk) - 1)]
        return words + cjk_bigrams

    @classmethod
    def _cosine(cls, left: list[float], right: list[float]) -> float:
        """
        计算两个向量的余弦相似度。
        :param left: 左侧向量
        :param right: 右侧向量
        :return: 相似度
        """
        if len(left) != len(right):
            return 0.0
        return sum(left[index] * float(right[index]) for index in range(len(left)))

    @classmethod
    def _qdrant_url(cls, qdrant_config: dict[str, Any], path: str) -> str:
        """
        拼接 Qdrant API 地址。
        :param qdrant_config: Qdrant 配置
        :param path: API 路径
        :return: 完整 URL
        """
        base_url = str(qdrant_config.get("url") or "").rstrip("/")
        if not base_url:
            raise ValueError("Qdrant url 未配置")
        return f"{base_url}{path}"

    @classmethod
    def _qdrant_headers(cls, qdrant_config: dict[str, Any]) -> dict[str, str]:
        """
        构造 Qdrant 请求头。
        :param qdrant_config: Qdrant 配置
        :return: 请求头
        """
        headers = {"Content-Type": "application/json"}
        api_key = str(qdrant_config.get("apiKey") or "").strip()
        if api_key:
            headers["api-key"] = api_key
        return headers

    @classmethod
    def _normalize_provider(cls, value: Any) -> str:
        """
        归一化相似度 Provider。
        :param value: 原始 Provider
        :return: Provider 编码
        """
        provider = str(value or cls.PROVIDER_LOCAL_HASH).strip().lower().replace("-", "_")
        supported = {cls.PROVIDER_LOCAL_HASH, cls.PROVIDER_EMBEDDING, cls.PROVIDER_QDRANT}
        return provider if provider in supported else cls.PROVIDER_LOCAL_HASH

    @classmethod
    def _normalize_embedding_provider(cls, value: Any) -> str:
        """
        归一化 Embedding Provider。
        :param value: 原始 Provider
        :return: Provider 编码
        """
        provider = str(value or cls.PROVIDER_LOCAL_HASH).strip().lower().replace("-", "_")
        return provider if provider in {cls.PROVIDER_LOCAL_HASH, "openai_compatible"} else cls.PROVIDER_LOCAL_HASH

    @classmethod
    def _deep_merge(cls, base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
        """
        深度合并配置字典。
        :param base: 默认配置
        :param override: 覆盖配置
        :return: 合并后的配置
        """
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                base[key] = cls._deep_merge(dict(base[key]), value)
            else:
                base[key] = value
        return base

    @classmethod
    def _normalize_config_for_save(cls, config: dict[str, Any]) -> dict[str, Any]:
        """
        规范化前端提交的相似度配置。
        :param config: 原始配置
        :return: 规范化配置
        """
        source = config if isinstance(config, dict) else {}
        normalized = json.loads(json.dumps(cls.DEFAULT_CONFIG, ensure_ascii=False))
        normalized = cls._deep_merge(normalized, source)
        normalized["enabled"] = bool(normalized.get("enabled", True))
        normalized["provider"] = cls._normalize_provider(normalized.get("provider"))
        normalized["fallbackProvider"] = cls.PROVIDER_LOCAL_HASH
        normalized["topK"] = cls._safe_int(normalized.get("topK"), 20, 1, 100)
        normalized["threshold"] = cls._safe_float(normalized.get("threshold"), 0.05, -1.0, 1.0)
        normalized["keywordWeight"] = cls._safe_float(normalized.get("keywordWeight"), 0.15, 0.0, 1.0)
        normalized["vectorWeight"] = cls._safe_float(normalized.get("vectorWeight"), 0.85, 0.0, 1.0)
        allowed_fields = {"title", "description", "aiSummary", "symptom", "importantKeywords"}
        normalized["fields"] = [
            str(item or "").strip()
            for item in normalized.get("fields", [])
            if str(item or "").strip() in allowed_fields
        ] or list(cls.DEFAULT_CONFIG["fields"])
        embedding_config = normalized.get("embedding") if isinstance(normalized.get("embedding"), dict) else {}
        embedding_config["provider"] = cls._normalize_embedding_provider(embedding_config.get("provider"))
        embedding_config["model"] = str(embedding_config.get("model") or cls.MODEL).strip()
        embedding_config["version"] = str(embedding_config.get("version") or cls.VERSION).strip()
        embedding_config["dimension"] = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        embedding_config["endpoint"] = str(embedding_config.get("endpoint") or "").strip()
        embedding_config["apiKey"] = str(embedding_config.get("apiKey") or "").strip()
        embedding_config["timeoutSeconds"] = cls._safe_int(embedding_config.get("timeoutSeconds"), 15, 1, 120)
        # 0 表示不限制；_safe_int 夹逼范围与读取侧保持一致
        embedding_config["maxTextChars"] = cls._safe_int(
            embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000
        )
        request_params = embedding_config.get("requestParams")
        embedding_config["requestParams"] = dict(request_params) if isinstance(request_params, dict) else {}
        normalized["embedding"] = embedding_config
        qdrant_config = normalized.get("qdrant") if isinstance(normalized.get("qdrant"), dict) else {}
        qdrant_config["url"] = str(qdrant_config.get("url") or "").strip() or cls.DEFAULT_CONFIG["qdrant"]["url"]
        qdrant_config["apiKey"] = str(qdrant_config.get("apiKey") or "").strip()
        qdrant_config["collection"] = (
            str(qdrant_config.get("collection") or "").strip() or cls.DEFAULT_CONFIG["qdrant"]["collection"]
        )
        qdrant_config["distance"] = str(qdrant_config.get("distance") or "Cosine").strip() or "Cosine"
        qdrant_config["timeoutSeconds"] = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        qdrant_config["createCollection"] = bool(qdrant_config.get("createCollection", True))
        qdrant_config["recreateCollectionOnDimensionMismatch"] = bool(
            qdrant_config.get("recreateCollectionOnDimensionMismatch", False)
        )
        qdrant_config["fallbackToLocal"] = bool(qdrant_config.get("fallbackToLocal", True))
        normalized["qdrant"] = qdrant_config
        source_scene_triggers = source.get("sceneTriggers") if isinstance(source.get("sceneTriggers"), dict) else {}
        scene_triggers = normalized.get("sceneTriggers") if isinstance(normalized.get("sceneTriggers"), dict) else {}
        bitable_pull_default = cls.DEFAULT_CONFIG["sceneTriggers"]["bitablePull"]
        if "bitablePull" not in source_scene_triggers and "externalSync" in source_scene_triggers:
            bitable_pull_default = bool(source_scene_triggers.get("externalSync"))
        normalized["sceneTriggers"] = {
            key: (
                bool(bitable_pull_default)
                if key == "bitablePull" and "bitablePull" not in source_scene_triggers
                else bool(scene_triggers.get(key, default_value))
            )
            for key, default_value in cls.DEFAULT_CONFIG["sceneTriggers"].items()
        }
        return normalized

    @classmethod
    def _safe_int(cls, value: Any, default: int, min_value: int, max_value: int) -> int:
        """
        安全解析整数并限制范围。
        :param value: 原始值
        :param default: 默认值
        :param min_value: 最小值
        :param max_value: 最大值
        :return: 整数值
        """
        try:
            parsed = int(value)
        except Exception:
            parsed = default
        return min(max(parsed, min_value), max_value)

    @classmethod
    def _safe_float(cls, value: Any, default: float, min_value: float, max_value: float) -> float:
        """
        安全解析浮点数并限制范围。
        :param value: 原始值
        :param default: 默认值
        :param min_value: 最小值
        :param max_value: 最大值
        :return: 浮点值
        """
        try:
            parsed = float(value)
        except Exception:
            parsed = default
        return min(max(parsed, min_value), max_value)

    @classmethod
    def rebuild_with_independent_session(
        cls,
        payload,
        trace_id: str | None = None,
    ) -> None:
        """
        在后台任务中使用独立数据库会话重建工单向量，避免复用请求会话。
        :param payload: 工单向量重建请求参数
        :param trace_id: 日志追踪ID，用于串联提交请求与后台重建过程
        :return: 无
        """
        if trace_id:
            with trace_context(trace_id):
                cls.rebuild_with_independent_session(payload)
            return

        with SessionLocal() as db:
            ticket_ids, missing_ticket_nos = cls.resolve_ticket_ids_for_rebuild(
                db, getattr(payload, "ticket_nos", None), getattr(payload, "ticket_ids", None)
            )
            result = cls.rebuild_ticket_embeddings(
                db,
                ticket_ids=ticket_ids,
                page_size=payload.page_size,
                provider=payload.provider,
                include_qdrant=payload.include_qdrant,
                force_rebuild=payload.force_rebuild,
            )
            result["missingTicketNos"] = missing_ticket_nos[:100]
            logger.info(f"工单向量后台重建完成: result={result}")

    @classmethod
    def rebuild_result_with_independent_session(cls, payload) -> dict:
        """
        在线程池中使用独立数据库会话重建工单向量并返回结果。
        :param payload: 工单向量重建请求参数
        :return: 重建结果摘要
        """
        with SessionLocal() as db:
            ticket_ids, missing_ticket_nos = cls.resolve_ticket_ids_for_rebuild(
                db, getattr(payload, "ticket_nos", None), getattr(payload, "ticket_ids", None)
            )
            result = cls.rebuild_ticket_embeddings(
                db,
                ticket_ids=ticket_ids,
                page_size=payload.page_size,
                provider=payload.provider,
                include_qdrant=payload.include_qdrant,
                force_rebuild=payload.force_rebuild,
            )
            result["missingTicketNos"] = missing_ticket_nos[:100]
            return result

    @classmethod
    async def search_tickets_async(cls, query_db: AsyncSession, keyword: str, limit: int = 20) -> list[dict]:
        """
        使用自然语言进行相似工单检索，严格按配置 Provider 查询，不做降级或关键词混合。

        会话占用说明：Embedding 外部接口与 Qdrant 检索是长耗时外部 IO（可达数分钟），
        不能夹在请求会话中间执行——请求会话自首次查询起就 checkout 连接直到关闭，
        夹着外部 IO 会让连接被攥住整个外部调用时长，大并发下耗尽连接池。
        因此检索分段执行：先用独立短会话完成"读配置 + 打向量 + 相似度评分"，
        释放短会话后再用调用方会话装配工单结果。
        :param query_db: 数据库会话（仅用于最终的结果装配，不跨越外部 IO）
        :param keyword: 搜索文本
        :param limit: 返回数量
        :return: 带 score 的工单列表
        """
        safe_limit = min(max(limit or 20, 1), 100)
        # 阶段一：独立短会话内完成配置读取与外部向量检索，结束后立即归还连接。
        # config 需要带出给装配阶段做阈值过滤，与评分使用同一份，保证一致性；
        # _dataSource 由评分阶段写入，用于结果标注实际数据来源（Qdrant 或回退后的本地库）。
        # 会话工厂走循环感知入口：本方法会被派发循环/celery 临时循环等链路调用，
        # 硬编码全局 AsyncSessionLocal 会 checkout 到主循环归还的连接抛跨循环
        # 错误（2026-12-22 @机器人分析失败实锤），按当前循环自动选池。
        session_factory = loop_bound_session_factory()
        async with session_factory() as search_db:
            scored, config = await cls._search_scored_ids_async(search_db, keyword, safe_limit)
        data_source = str(config.pop("_dataSource", "") or "")
        # 阶段二：外部 IO 已结束，用调用方会话装配结果（纯查库，不触碰外部服务）。
        return await cls._build_ticket_search_result_async(query_db, scored, safe_limit, config, data_source)

    @classmethod
    async def _search_scored_ids_async(
        cls, search_db: AsyncSession, keyword: str, safe_limit: int
    ) -> tuple[dict[int, float], dict[str, Any]]:
        """
        在给定会话内执行相似度评分（读配置 + 外部 Embedding/Qdrant + 页扫描）。

        仅由 search_tickets_async 在独立短会话内调用；调用方负责会话生命周期。
        :param search_db: 独立短会话
        :param keyword: 搜索文本
        :param safe_limit: 返回数量（已收敛）
        :return: (工单ID到分数的映射, 相似度配置)；未启用时分数为空映射、配置含 enabled=False
        """
        config = await cls.get_similarity_config_async(search_db)
        if not config.get("enabled", True):
            return {}, config
        provider = cls._normalize_provider(config.get("provider"))
        logger.info(f"工单相似度检索开始: provider={provider}, keywordChars={len(keyword or '')}, limit={safe_limit}")
        data_source = cls.DATA_SOURCE_LOCAL_DB
        if provider == cls.PROVIDER_QDRANT:
            scored, data_source = await cls._search_qdrant_with_fallback_async(search_db, keyword, safe_limit, config)
        elif provider == cls.PROVIDER_EMBEDDING:
            scored = await cls._search_embedding_async(search_db, keyword, safe_limit, config)
        else:
            scored = await cls._search_local_hash_async(search_db, keyword, safe_limit, config)
        config["_dataSource"] = data_source
        return scored, config


    @classmethod
    async def _search_embedding_async(
        cls,
        query_db: AsyncSession,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用本地数据库中保存的外部 Embedding 向量计算余弦相似度。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        if cls._normalize_embedding_provider(embedding_config.get("provider")) != "openai_compatible":
            raise ValueError("检索 Provider=embedding 时，embedding.provider 必须配置为 openai_compatible")
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        vector_config = cls._config_for_vector_provider(config, cls.PROVIDER_EMBEDDING)
        query_vector = await cls.embed_text_async(keyword, vector_config)
        return await cls._score_embedding_pages_async(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
            keyword=keyword,
        )


    @classmethod
    async def _search_local_hash_async(
        cls,
        query_db: AsyncSession,
        keyword: str,
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用本地 JSON 向量记录计算余弦相似度。
        :param query_db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        local_config = cls._config_for_vector_provider(config, cls.PROVIDER_LOCAL_HASH)
        dimension = cls._safe_int(local_config.get("dimension"), cls.DIMENSION, 1, 16384)
        query_vector = cls._embed_text_local_hash(keyword, dimension)
        model = cls.MODEL
        version = cls.VERSION
        return await cls._score_embedding_pages_async(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
            keyword=keyword,
        )


    @classmethod
    async def _resolve_signal_prescreen_ids_async(
        cls,
        query_db: AsyncSession,
        keyword: str,
        config: dict[str, Any],
    ) -> list[int] | None:
        """
        从检索关键词提取精确信号（错误码/Trace ID/Request ID），按信号索引预筛候选工单。

        :param query_db: 数据库会话
        :param keyword: 原始检索文本
        :param config: 相似度配置
        :return: 命中信号的工单ID列表；提取不到信号时返回 None（表示不预筛、全量扫描）
        """
        if not config.get("signalPrescreenEnabled", True):
            return None
        signal_values = TicketSimilarityProfileService.extract_signal_values(keyword or "")
        if not signal_values:
            return None
        ticket_ids: set[int] = set()
        for signal_type in ("error_code", "trace_id", "request_id"):
            values = signal_values.get(signal_type) or []
            if not values:
                continue
            for tid in await TicketDao.list_ticket_ids_by_similarity_signals_async(query_db, signal_type, values):
                ticket_ids.add(tid)
        return sorted(ticket_ids) if ticket_ids else None


    @classmethod
    async def _score_embedding_pages_async(
        cls,
        query_db: AsyncSession,
        query_vector: list[float],
        limit: int,
        model: str,
        version: str,
        config: dict[str, Any],
        keyword: str = "",
    ) -> dict[int, float]:
        """
        分页扫描向量记录计算余弦相似度，替代 yield_per 全量迭代。

        内存背景：2664 条 × 1024 维向量 JSON 反序列化约 85MB Python 对象，
        yield_per 模式下已迭代实体累积在 session 身份映射中且 glibc arena
        不归还，单次检索实测 +45MB、GC 后仍 +31MB 不回落；分页查询每页
        实体在页处理完毕后即可释放，峰值稳定在页大小级别。

        :param query_db: 数据库会话
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param model: 向量模型标识
        :param version: 向量版本
        :param config: 相似度配置
        :param keyword: 可选原始检索文本，用于提取信号做候选预筛
        :return: 工单ID到分数的映射
        """
        threshold = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        prescreen_ids = await cls._resolve_signal_prescreen_ids_async(query_db, keyword, config)
        scored: dict[int, float] = {}
        async for page in TicketDao.iter_ticket_embedding_pages_async(
            query_db,
            model,
            version,
            embedding_scope=cls.SCOPE_SYMPTOM,
            page_size=cls.EMBEDDING_SCAN_PAGE_SIZE,
            object_ids=prescreen_ids,
        ):
            for record in page:
                if not isinstance(record.embedding, list):
                    continue
                score = cls._cosine(query_vector, record.embedding)
                if score > threshold:
                    scored[record.object_id] = max(scored.get(record.object_id, 0.0), score)
            # 页处理完毕立即把页内向量实体移出会话身份映射，防止跨页累积。
            # 注意：异步链路不能 expire_all()——那会把调用方（如 AI 分析上下文
            # 构建）已载入的工单/映射/日志记录等实体一并置为过期，后续属性访问
            # 触发同步刷新直接抛 MissingGreenlet（2026-09-30 prod 第五次复现）；
            # expunge 只摘除本页向量记录，与逐页释放的内存目标一致。
            cls._expunge_page_records_async(query_db, page)
        return dict(sorted(scored.items(), key=lambda item: item[1], reverse=True)[:limit])

    @staticmethod
    def _expunge_page_records_async(query_db: AsyncSession, page: list) -> None:
        """
        将页内向量记录移出异步会话身份映射，异常时静默跳过（测试中可能是 mock 会话）。

        :param query_db: 异步数据库会话
        :param page: 页内向量的记录列表
        :return: 无
        """
        try:
            for record in page:
                query_db.expunge(record)
        except Exception:
            pass


    @classmethod
    async def _build_ticket_search_result_async(
        cls,
        query_db: AsyncSession,
        scored: dict[int, float],
        limit: int,
        config: dict[str, Any],
        data_source: str = "",
    ) -> list[dict]:
        """
        根据分数映射装配工单搜索结果（异步主方法，语义与同步版一致）。
        :param query_db: 数据库会话
        :param scored: 工单ID到分数的映射
        :param limit: 返回数量
        :param config: 相似度配置
        :param data_source: 数据来源标注（qdrant 或 local_db），空表示本地 Provider 无需标注
        :return: 搜索结果列表
        """
        threshold = cls._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        top_ids = [
            ticket_id
            for ticket_id, _score in sorted(scored.items(), key=lambda item: item[1], reverse=True)
            if _score >= threshold
        ][:limit]
        ticket_rows = await TicketDao.get_tickets_by_ids_async(query_db, top_ids)
        ticket_map = {ticket.ticket_id: ticket for ticket in ticket_rows}
        # 候选与存活对比日志：语义与同步版一致，死点被过滤时在此可见。
        missing_ids = [ticket_id for ticket_id in top_ids if ticket_id not in ticket_map]
        if missing_ids:
            logger.warning(
                f"相似检索候选含已不存在工单，已过滤: dataSource={data_source or '-'}, "
                f"candidateCount={len(top_ids)}, missingCount={len(missing_ids)}, missingTicketIds={missing_ids[:20]}"
            )
        result = []
        for ticket_id in top_ids:
            ticket = ticket_map.get(ticket_id)
            if not ticket:
                continue
            item = CamelCaseUtil.transform_result(ticket)
            item["score"] = round(scored[ticket_id], 4)
            if data_source:
                item["dataSource"] = data_source
            result.append(item)
        return result


    @classmethod
    async def get_ticket_embedding_context_async(
        cls,
        query_db: AsyncSession,
        ticket: Ticket,
        config: dict[str, Any] | None = None,
        embedding_scope: str = SCOPE_SYMPTOM,
    ) -> dict[str, Any]:
        """
        读取当前工单可复用的向量上下文，不触发外部 Embedding。
        :param query_db: 数据库会话
        :param ticket: 当前工单
        :param config: 相似度配置
        :return: 状态、消息、向量记录和向量身份信息
        """
        active_config = config if config is not None else await cls.get_similarity_config_async(query_db)
        if not active_config.get("enabled", True):
            return {"status": "disabled", "message": "相似工单检索未启用"}
        provider = cls._normalize_provider(active_config.get("provider"))
        vector_config = cls._config_for_vector_provider(active_config, provider)
        embedding_config = vector_config.get("embedding") if isinstance(vector_config.get("embedding"), dict) else {}
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        normalized_scope = str(embedding_scope or cls.SCOPE_SYMPTOM).strip() or cls.SCOPE_SYMPTOM
        rca_map = await TicketDao.list_rca_by_ticket_ids(query_db, [ticket.ticket_id])
        text = cls.build_ticket_text(
            ticket,
            rca=rca_map.get(ticket.ticket_id),
            config=active_config,
            scope=normalized_scope,
        )
        content_hash = cls._embedding_content_hash(text, {**active_config, "embeddingScope": normalized_scope})
        record = await TicketDao.get_embedding_record_async(
            query_db, "ticket", ticket.ticket_id, model, version, embedding_scope=normalized_scope
        )
        if not record or not isinstance(record.embedding, list):
            return {
                "status": "missing",
                "message": "当前工单向量未生成，等待自动刷新或手动重建后可查看相似工单。",
                "provider": provider,
                "model": model,
                "version": version,
                "dimension": dimension,
                "contentHash": content_hash,
            }
        if (
            str(record.content_hash or "") != content_hash
            or int(record.embedding_dimension or 0) != dimension
            or len(record.embedding) != dimension
        ):
            return {
                "status": "stale",
                "message": "当前工单向量已过期，等待自动刷新或手动重建后可查看相似工单。",
                "provider": provider,
                "model": model,
                "version": version,
                "dimension": dimension,
                "contentHash": content_hash,
                "record": record,
            }
        return {
            "status": "ready",
            "message": "",
            "provider": provider,
            "model": model,
            "version": version,
            "dimension": dimension,
            "contentHash": content_hash,
            "record": record,
            "vector": record.embedding,
            "config": active_config,
        }


    @classmethod
    async def search_tickets_by_vector_async(
        cls,
        query_db: AsyncSession,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
        exclude_ticket_id: int | None = None,
        use_hybrid: bool = False,
    ) -> list[dict]:
        """
        使用已保存向量查询相似工单，不触发外部 Embedding。
        :param query_db: 数据库会话
        :param query_vector: 当前工单已保存向量
        :param limit: 返回数量
        :param config: 相似度配置
        :param exclude_ticket_id: 排除当前工单ID
        :return: 带 score 的工单列表
        """
        provider = cls._normalize_provider(config.get("provider"))
        safe_limit = min(max(limit or 5, 1), 100)
        data_source = cls.DATA_SOURCE_LOCAL_DB
        # Qdrant 超额取：语义与同步版一致，集合残留死点由装配层存活过滤兜底。
        oversample_limit = min(safe_limit * cls.QDRANT_SEARCH_OVERSAMPLE_FACTOR, 500)
        if provider == cls.PROVIDER_QDRANT:
            if cls._qdrant_fallback_enabled(config) and cls._qdrant_breaker_open():
                logger.warning("Qdrant熔断期内，缓存向量检索直接走本地库")
                scored = await cls.search_embedding_records_by_vector_async(
                    query_db, query_vector, oversample_limit, config, cls.PROVIDER_EMBEDDING
                )
                data_source = cls.DATA_SOURCE_LOCAL_DB
            else:
                try:
                    scored = await cls.search_qdrant_by_vector_async(query_vector, oversample_limit, config)
                    cls._record_qdrant_success()
                    data_source = cls.DATA_SOURCE_QDRANT
                except Exception as exc:
                    if not cls._qdrant_fallback_enabled(config):
                        raise
                    cls._record_qdrant_failure(exc)
                    logger.warning(f"Qdrant缓存向量查询异常，回退本地向量扫描: error={exc}")
                    scored = await cls.search_embedding_records_by_vector_async(
                        query_db, query_vector, oversample_limit, config, cls.PROVIDER_EMBEDDING
                    )
                    data_source = cls.DATA_SOURCE_LOCAL_DB
        else:
            scored = await cls.search_embedding_records_by_vector_async(
                query_db, query_vector, oversample_limit, config, provider
            )
        if exclude_ticket_id:
            scored.pop(int(exclude_ticket_id), None)
        return await cls._build_ticket_search_result_async(query_db, scored, safe_limit, config, data_source)


    @classmethod
    async def search_embedding_records_by_vector_async(
        cls,
        query_db: AsyncSession,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
        provider: str,
        embedding_scope: str = SCOPE_SYMPTOM,
    ) -> dict[int, float]:
        """
        使用数据库中保存的向量记录计算相似度。
        :param query_db: 数据库会话
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param config: 相似度配置
        :param provider: local_hash 或 embedding
        :return: 工单ID到分数的映射
        """
        vector_config = cls._config_for_vector_provider(config, provider)
        embedding_config = vector_config.get("embedding") if isinstance(vector_config.get("embedding"), dict) else {}
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        return await cls._score_embedding_pages_async(
            query_db,
            query_vector,
            limit,
            model,
            version,
            config,
        )


    @classmethod
    async def search_qdrant_by_vector_async(
        cls,
        query_vector: list[float],
        limit: int,
        config: dict[str, Any],
    ) -> dict[int, float]:
        """
        使用已保存向量查询 Qdrant，不调用外部 Embedding。
        :param query_vector: 查询向量
        :param limit: 返回数量
        :param config: 相似度配置
        :return: 工单ID到分数的映射
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        await cls._ensure_qdrant_collection_async(config, expected_dimension=len(query_vector), allow_recreate=False)
        url = cls._qdrant_url(qdrant_config, f"/collections/{qdrant_config.get('collection')}/points/search")
        payload = {
            "vector": query_vector,
            "limit": limit,
            "with_payload": True,
            "score_threshold": config.get("threshold", 0.05),
        }
        async with httpx.AsyncClient(timeout=cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)) as client:
            response = await client.post(
                url,
                headers=cls._qdrant_headers(qdrant_config),
                json=payload,
            )
            cls._raise_for_qdrant_status(response, "使用缓存向量查询相似工单")
        rows = response.json().get("result") or []
        scored: dict[int, float] = {}
        for row in rows:
            payload_data = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            ticket_id = cls._safe_int(payload_data.get("ticketId") or row.get("id"), 0, 0, 9223372036854775807)
            if ticket_id > 0:
                scored[ticket_id] = max(scored.get(ticket_id, 0.0), float(row.get("score") or 0.0))
        return scored



    @classmethod
    async def _ensure_qdrant_collection_async(
        cls, config: dict[str, Any], expected_dimension: int | None = None, allow_recreate: bool = False
    ) -> None:
        """
        确保 Qdrant collection 存在（异步主方法，语义与同步版一致）。
        :param config: 相似度配置
        :param expected_dimension: 本次要写入或查询的实际向量维度
        :param allow_recreate: 当前调用链是否允许维度不一致时重建 collection
        :return: 无
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        collection = str(qdrant_config.get("collection") or "").strip()
        if not collection:
            raise ValueError("Qdrant collection 未配置")
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection}")
        async with httpx.AsyncClient(timeout=timeout) as client:
            detail_response = await client.get(detail_url, headers=headers)
            if detail_response.status_code == 200:
                collection_dimension = cls._extract_qdrant_vector_size(detail_response.json())
                logger.info(
                    f"Qdrant collection检查: collection={collection}, status=exists, "
                    f"collectionDimension={collection_dimension}, expectedDimension={expected_dimension}, "
                    f"allowRecreate={allow_recreate}"
                )
                if expected_dimension and collection_dimension and collection_dimension != expected_dimension:
                    if allow_recreate and qdrant_config.get("recreateCollectionOnDimensionMismatch", False):
                        logger.warning(
                            f"Qdrant collection 维度不一致，按配置删除并重建: collection={collection}, "
                            f"collectionDimension={collection_dimension}, vectorDimension={expected_dimension}"
                        )
                        await cls._recreate_qdrant_collection_async(
                            detail_url=detail_url,
                            headers=headers,
                            timeout=timeout,
                            collection=collection,
                            vector_size=expected_dimension,
                            distance=qdrant_config.get("distance") or "Cosine",
                        )
                        return
                    raise ValueError(
                        f"Qdrant collection 向量维度不一致: collection={collection}, "
                        f"collectionDimension={collection_dimension}, vectorDimension={expected_dimension}。"
                        f"请确认 Embedding 配置 dimension/model 与既有 collection 一致，"
                        f"或使用新 collection 后重新重建向量。"
                    )
                return
            if detail_response.status_code != 404 or not qdrant_config.get("createCollection", True):
                create_collection = qdrant_config.get("createCollection", True)
                logger.warning(
                    f"Qdrant collection检查失败且不创建: collection={collection}, "
                    f"status={detail_response.status_code}, createCollection={create_collection}"
                )
                cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection}")
            embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
            configured_dimension = embedding_config.get("dimension") if isinstance(embedding_config, dict) else None
            vector_size = cls._safe_int(expected_dimension or configured_dimension, cls.DIMENSION, 1, 16384)
            logger.info(
                f"Qdrant collection不存在，准备创建: collection={collection}, vectorSize={vector_size}, "
                f"distance={qdrant_config.get('distance') or 'Cosine'}"
            )
            create_payload = {"vectors": {"size": vector_size, "distance": qdrant_config.get("distance") or "Cosine"}}
            create_response = await client.put(detail_url, headers=headers, json=create_payload)
            cls._raise_for_qdrant_status(create_response, f"创建 collection: collection={collection}")
            logger.info(f"Qdrant collection创建完成: collection={collection}, vectorSize={vector_size}")

    @classmethod
    async def _recreate_qdrant_collection_async(
        cls,
        detail_url: str,
        headers: dict[str, str],
        timeout: int,
        collection: str,
        vector_size: int,
        distance: str = "Cosine",
    ) -> None:
        """
        删除并重建 Qdrant collection（异步主方法，语义与同步版一致）。
        :param detail_url: collection 详情地址
        :param headers: 请求头
        :param timeout: 超时秒数
        :param collection: collection 名称
        :param vector_size: 向量维度
        :param distance: 距离算法
        :return: 无
        """
        async with httpx.AsyncClient(timeout=timeout) as client:
            delete_response = await client.delete(detail_url, headers=headers)
            cls._raise_for_qdrant_status(delete_response, f"删除 collection: collection={collection}")
            create_payload = {"vectors": {"size": vector_size, "distance": distance}}
            create_response = await client.put(detail_url, headers=headers, json=create_payload)
            cls._raise_for_qdrant_status(create_response, f"重建 collection: collection={collection}")
            detail_response = await client.get(detail_url, headers=headers)
            cls._raise_for_qdrant_status(detail_response, f"确认重建 collection: collection={collection}")
            logger.info(f"Qdrant collection重建完成: collection={collection}, vectorSize={vector_size}")

    @classmethod
    async def embed_text_async(
        cls, text: str, config: dict[str, Any] | None = None, token_usage_out: dict[str, Any] | None = None
    ) -> list[float]:
        """
        将文本转换为向量（异步主方法，语义与同步版 embed_text 一致）。
        配置本地哈希就只用本地哈希，配置外部接口就只调用外部接口。
        :param text: 原始文本
        :param config: 相似度配置
        :param token_usage_out: 可选输出容器；外部接口调用成功后写入上游 Token 用量
        :return: 归一化向量
        """
        embedding_config = (config or {}).get("embedding") if isinstance((config or {}).get("embedding"), dict) else {}
        provider = cls._normalize_embedding_provider(embedding_config.get("provider"))
        if provider == "openai_compatible":
            try:
                return await cls._embed_text_openai_compatible_async(text, embedding_config, token_usage_out)
            except Exception as exc:
                # 按异常类型分流：接口级（网络/鉴权/endpoint错）与单条级（单条超限/超时/限流），
                # 批量重建据此决定熔断还是跳过，避免单条问题终止整个任务
                raise ExternalEmbeddingErrorClassifier.wrap(provider, exc) from exc
        dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        return cls._embed_text_local_hash(text, dimension)

    @classmethod
    async def _embed_text_openai_compatible_async(
        cls, text: str, embedding_config: dict[str, Any], token_usage_out: dict[str, Any] | None = None
    ) -> list[float]:
        """
        调用兼容 OpenAI /v1/embeddings 的接口生成向量（异步主方法，语义与同步版一致）。
        :param text: 原始文本
        :param embedding_config: Embedding 配置
        :param token_usage_out: 可选输出容器；调用成功后把上游 usage 写入该 dict
        :return: 向量
        """
        endpoint = str(embedding_config.get("endpoint") or "").strip()
        if not endpoint:
            raise ValueError("Embedding endpoint 未配置")
        max_text_chars = cls._safe_int(embedding_config.get("maxTextChars"), cls.DEFAULT_MAX_TEXT_CHARS, 0, 100000)
        request_text = text
        if max_text_chars > 0 and len(request_text) > max_text_chars:
            logger.warning(
                f"外部Embedding文本超限截断: provider=openai_compatible, model={embedding_config.get('model')}, "
                f"originalChars={len(request_text)}, maxTextChars={max_text_chars}"
            )
            request_text = request_text[:max_text_chars]
        headers = {"Content-Type": "application/json"}
        api_key = str(embedding_config.get("apiKey") or "").strip()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload: dict[str, Any] = {"model": embedding_config.get("model"), "input": request_text}
        request_params = embedding_config.get("requestParams")
        if isinstance(request_params, dict):
            payload.update(request_params)
        dimension = cls._safe_int(embedding_config.get("dimension"), 0, 0, 16384)
        logger.info(
            f"外部Embedding请求开始: provider=openai_compatible, model={embedding_config.get('model')}, "
            f"configuredDimension={dimension}, requestParamKeys={list(payload.keys())}, "
            f"textChars={len(request_text)}, originalChars={len(text)}, endpoint={endpoint.split('?')[0]}"
        )
        async with httpx.AsyncClient(
            timeout=cls._safe_int(embedding_config.get("timeoutSeconds"), 15, 1, 120)
        ) as client:
            response = await client.post(endpoint, headers=headers, json=payload)
        if response.status_code != 200:
            logger.error(
                f"请求embeddings接口异常: endpoint={endpoint.split('?')[0]}, "
                f"headerKeys={list(headers.keys())}, response={response.text}"
            )
        if response.status_code >= 400:
            try:
                request = response.request
            except RuntimeError:
                request = httpx.Request("POST", endpoint)
            raise httpx.HTTPStatusError(
                f"Embedding请求失败: status={response.status_code}, detail={response.text[:1000]}",
                request=request,
                response=response,
            )
        data = response.json()
        vector = ((data.get("data") or [{}])[0] or {}).get("embedding")
        if not isinstance(vector, list):
            raise ValueError("Embedding 接口未返回 data[0].embedding")
        result = [float(item) for item in vector]
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(token_usage_out, dict) and isinstance(usage, dict):
            extracted = {key: usage[key] for key in ("prompt_tokens", "total_tokens") if usage.get(key) is not None}
            if extracted:
                token_usage_out.update(extracted)
        logger.info(
            f"外部Embedding请求完成: provider=openai_compatible, model={embedding_config.get('model')}, "
            f"dimension={len(result)}, usageKeys={sorted(usage.keys()) if isinstance(usage, dict) else []}"
        )
        return result

    @classmethod
    async def list_qdrant_collections_async(cls, config: dict[str, Any]) -> dict[str, Any]:
        """
        查询 Qdrant collection 列表并解析默认向量维度（异步主方法，语义与同步版一致）。
        :param config: 相似度配置或仅包含 qdrant 的配置
        :return: collection 列表、当前配置维度和服务地址
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else config
        embedding_config = config.get("embedding") if isinstance(config.get("embedding"), dict) else {}
        url = cls._qdrant_url(qdrant_config, "/collections")
        headers = cls._qdrant_headers(qdrant_config)
        timeout = cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, headers=headers)
            cls._raise_for_qdrant_status(response, "查询 collection 列表")
            rows = (response.json().get("result") or {}).get("collections") or []
            collections: list[dict[str, Any]] = []
            for row in rows:
                collection_name = str((row or {}).get("name") or "").strip()
                if not collection_name:
                    continue
                summary = await cls._get_qdrant_collection_summary_async(
                    qdrant_config, collection_name, headers, timeout
                )
                collections.append(summary)
        configured_dimension = cls._safe_int(embedding_config.get("dimension"), 0, 0, 16384)
        return {
            "collections": collections,
            "configuredDimension": configured_dimension or None,
            "url": str(qdrant_config.get("url") or "").strip(),
        }

    @classmethod
    async def _get_qdrant_collection_summary_async(
        cls,
        qdrant_config: dict[str, Any],
        collection_name: str,
        headers: dict[str, str],
        timeout: int,
    ) -> dict[str, Any]:
        """
        查询单个 collection 的向量维度摘要（异步主方法，语义与同步版一致）。
        :param qdrant_config: Qdrant 连接配置
        :param collection_name: collection 名称
        :param headers: 请求头
        :param timeout: 超时秒数
        :return: collection 名称、维度、距离算法和状态
        """
        detail_url = cls._qdrant_url(qdrant_config, f"/collections/{collection_name}")
        async with httpx.AsyncClient(timeout=timeout) as client:
            detail_response = await client.get(detail_url, headers=headers)
        cls._raise_for_qdrant_status(detail_response, f"读取 collection: collection={collection_name}")
        detail = detail_response.json()
        vector_info = cls._extract_qdrant_vector_info(detail)
        status = ((detail.get("result") or {}).get("status") if isinstance(detail, dict) else "") or ""
        return {
            "name": collection_name,
            "dimension": vector_info.get("size"),
            "distance": vector_info.get("distance"),
            "status": status,
            "namedVectors": vector_info.get("namedVectors", False),
        }

    @classmethod
    async def _write_embedding_execution_record_async(
        cls,
        *,
        ticket: Ticket,
        embedding_config: dict[str, Any],
        model: str,
        text_chars: int,
        token_usage: dict[str, Any],
    ) -> None:
        """
        将外部 Embedding 调用写入 AI 审计执行记录（异步主方法，语义与同步版一致）。
        审计写入使用独立异步会话，写入失败只记录告警，不影响向量化主流程。
        :param ticket: 工单对象
        :param embedding_config: Embedding 配置（含 endpoint/model）
        :param model: 实际使用的模型标识
        :param text_chars: 送入向量化的文本长度
        :param token_usage: 上游返回的 Token 用量
        :return: 无
        """
        try:
            from module_admin.service.ai_task_execution_service import AiTaskExecutionService

            endpoint = str(embedding_config.get("endpoint") or "").strip()
            execution_data = {
                "task_type": "ticket_embedding",
                "task_name": "工单向量化Embedding",
                "source_type": "ticket",
                "source_id": ticket.ticket_id,
                "source_ref": getattr(ticket, "ticket_no", None),
                "provider_code": "openai_compatible",
                "model_name": model,
                "base_url": endpoint.split("?")[0] if endpoint else None,
                "status": "success",
                "request_payload": {
                    "model": model,
                    "textChars": text_chars,
                    "configuredDimension": embedding_config.get("dimension"),
                },
                "response_payload": {"vectorDimension": embedding_config.get("dimension") or None},
                "token_usage": token_usage,
            }
            # 审计写入走循环感知工厂：本方法可在派发/celery 循环上被检索链路间接触发
            async with loop_bound_session_factory()() as audit_db:
                result = await AiTaskExecutionService.add_ai_task_execution_services_async(audit_db, execution_data)
                if result.is_success:
                    logger.info(
                        f"外部Embedding审计记录已写入: ticket_id={ticket.ticket_id}, "
                        f"model={model}, tokenUsage={token_usage}"
                    )
        except Exception as exc:
            logger.warning(
                f"外部Embedding审计记录写入失败: ticket_id={getattr(ticket, 'ticket_id', '-') or '-'}, error={exc}"
            )

    @classmethod
    async def vectorize_ticket_for_scene_async(
        cls,
        query_db: AsyncSession,
        ticket: Ticket,
        scene: str,
        *,
        rca: TicketRca | None = None,
        config: dict[str, Any] | None = None,
    ) -> bool:
        """
        按场景配置刷新单个工单向量（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket: 工单对象
        :param scene: 场景编码
        :param rca: 可选 RCA 对象
        :param config: 相似度配置
        :return: 实际执行返回 True，未命中场景开关返回 False
        """
        active_config = config or await cls.get_similarity_config_async(query_db)
        if not cls.should_vectorize_for_scene(active_config, scene):
            logger.info(
                f"跳过工单场景向量刷新: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"scene={scene}, reason=相似工单配置未启用或场景开关关闭"
            )
            return False
        await cls.vectorize_ticket_async(query_db, ticket, rca=rca, config=active_config)
        # 工单内容变化会改变相似结果，向量刷新成功后失效该工单的相似结果缓存
        TicketSimilarResultCacheService.invalidate_ticket(ticket.ticket_id)
        logger.info(f"工单场景向量刷新完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, scene={scene}")
        return True

    @classmethod
    async def vectorize_tickets_for_scene_async(
        cls,
        query_db: AsyncSession,
        tickets: list[Ticket],
        scene: str,
        *,
        config: dict[str, Any] | None = None,
    ) -> int:
        """
        按场景配置批量刷新工单向量（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param tickets: 工单对象列表
        :param scene: 场景编码
        :param config: 相似度配置
        :return: 实际刷新数量
        """
        active_config = config or await cls.get_similarity_config_async(query_db)
        if not cls.should_vectorize_for_scene(active_config, scene):
            logger.info(
                f"跳过工单批量场景向量刷新: scene={scene}, count={len(tickets)}, "
                f"reason=相似工单配置未启用或场景开关关闭"
            )
            return 0
        return await cls.vectorize_tickets_async(query_db, tickets, config=active_config)

    @classmethod
    async def vectorize_ticket_async(
        cls,
        query_db: AsyncSession,
        ticket: Ticket,
        *,
        rca: TicketRca | None = None,
        config: dict[str, Any] | None = None,
        sync_qdrant: bool | None = None,
        force_rebuild: bool = False,
        embedding_scope: str = SCOPE_SYMPTOM,
    ) -> EmbeddingRecord:
        """
        为单个工单生成或更新向量记录，并按配置同步外部向量库（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket: 工单对象
        :param rca: 可选 RCA 对象
        :param config: 相似度配置
        :param sync_qdrant: 是否同步写入 Qdrant，None 表示由配置决定
        :param force_rebuild: 是否强制重新生成向量，默认按内容哈希幂等跳过
        :param embedding_scope: 向量用途，默认症状索引
        :return: 向量记录
        """
        active_config = config or await cls.get_similarity_config_async(query_db)
        vector_provider = cls._normalize_provider(active_config.get("provider"))
        vector_config = cls._config_for_vector_provider(active_config, vector_provider)
        normalized_scope = str(embedding_scope or cls.SCOPE_SYMPTOM).strip() or cls.SCOPE_SYMPTOM
        if normalized_scope not in {cls.SCOPE_SYMPTOM, *cls.CASE_SCOPES}:
            raise ValueError(f"不支持的工单向量用途: {normalized_scope}")
        text = cls.build_ticket_text(ticket, rca=rca, config=active_config, scope=normalized_scope)
        metadata_snapshot: dict[str, Any] = {}
        try:
            await TicketSimilarityProfileService.upsert_profile_async(query_db, ticket, source="vectorize")
            metadata_snapshot = await TicketSimilarityProfileService.get_metadata_async(query_db, ticket)
        except Exception as exc:
            logger.warning(f"工单相似画像更新失败，继续向量化: ticket_id={ticket.ticket_id}, error={exc}")
        embedding_config = vector_config.get("embedding") if isinstance(vector_config.get("embedding"), dict) else {}
        model = str(embedding_config.get("model") or cls.MODEL)
        version = str(embedding_config.get("version") or cls.VERSION)
        configured_dimension = cls._safe_int(embedding_config.get("dimension"), cls.DIMENSION, 1, 16384)
        content_hash = cls._embedding_content_hash(text, {**active_config, "embeddingScope": normalized_scope})
        should_sync_qdrant = vector_provider == cls.PROVIDER_QDRANT
        if sync_qdrant is not None and bool(sync_qdrant) != should_sync_qdrant:
            logger.info(
                f"忽略手动Qdrant同步覆盖: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"provider={vector_provider}, requestedSyncQdrant={sync_qdrant}, "
                f"effectiveSyncQdrant={should_sync_qdrant}"
            )
        logger.info(
            f"工单向量生成开始: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"provider={vector_provider}, embeddingProvider={embedding_config.get('provider')}, "
            f"model={embedding_config.get('model')}, "
            f"configuredDimension={embedding_config.get('dimension')}, shouldSyncQdrant={should_sync_qdrant}, "
            f"textChars={len(text)}"
        )
        existing_record = await TicketDao.get_embedding_record_async(
            query_db, "ticket", ticket.ticket_id, model, version, embedding_scope=normalized_scope
        )
        if cls._can_reuse_embedding_record(existing_record, content_hash, configured_dimension, force_rebuild):
            logger.info(
                f"跳过外部Embedding请求: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=内容哈希、模型版本和维度未变化, contentHash={content_hash[:12]}, "
                f"vectorDimension={existing_record.embedding_dimension}"
            )
            existing_record._embedding_reused = True
            existing_record._qdrant_synced_from_cache = False
            if should_sync_qdrant:
                await cls._upsert_qdrant_ticket_async(
                    active_config,
                    ticket,
                    existing_record.embedding,
                    text,
                    model,
                    version,
                    content_hash,
                    reused=True,
                )
                existing_record._qdrant_synced_from_cache = True
            return existing_record
        if existing_record and force_rebuild:
            logger.info(
                f"强制重建向量: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, reason=forceRebuild=true"
            )
        elif existing_record:
            logger.info(
                f"需要重新生成向量: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"oldHash={str(existing_record.content_hash or '')[:12]}, newHash={content_hash[:12]}, "
                f"oldDimension={existing_record.embedding_dimension}, configuredDimension={configured_dimension}"
            )
        embedding_token_usage: dict[str, Any] = {}
        vector = await cls.embed_text_async(text, vector_config, token_usage_out=embedding_token_usage)
        logger.info(
            f"工单向量生成完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"vectorDimension={len(vector)}, contentHash={content_hash[:12]}, "
            f"tokenUsage={embedding_token_usage or '-'}"
        )
        # 外部 Embedding 调用写入审计执行记录；本地哈希无外部请求（用量为空）不落审计。
        if embedding_token_usage:
            await cls._write_embedding_execution_record_async(
                ticket=ticket,
                embedding_config=vector_config.get("embedding")
                if isinstance(vector_config.get("embedding"), dict)
                else {},
                model=model,
                text_chars=len(text),
                token_usage=embedding_token_usage,
            )
        record = EmbeddingRecord(
            object_type="ticket",
            object_id=ticket.ticket_id,
            embedding_scope=normalized_scope,
            embedding_model=model,
            embedding_version=version,
            embedding_dimension=len(vector),
            embedding=vector,
            content_hash=content_hash,
            metadata_snapshot=metadata_snapshot,
            # quality_status 为非空列；upsert 更新分支直接用新对象属性覆盖旧行，
            # ORM 的 Python 侧 default 只对 INSERT 生效，必须显式赋值，否则 UPDATE 写入 NULL 触发 1048。
            quality_status="ready",
            source_revision=metadata_snapshot.get("profileRevision"),
            create_time=datetime.now(),
        )
        saved_record = await TicketDao.upsert_embedding_record_async(query_db, record)
        if should_sync_qdrant:
            await cls._upsert_qdrant_ticket_async(active_config, ticket, vector, text, model, version, content_hash)
        else:
            logger.info(
                f"跳过Qdrant写入: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
                f"reason=当前配置未要求同步Qdrant"
            )
        saved_record._embedding_reused = False
        saved_record._qdrant_synced_from_cache = False
        return saved_record

    @classmethod
    async def vectorize_tickets_async(
        cls,
        query_db: AsyncSession,
        tickets: list[Ticket],
        *,
        config: dict[str, Any] | None = None,
        sync_qdrant: bool | None = None,
        force_rebuild: bool = False,
    ) -> int:
        """
        批量生成工单向量（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param tickets: 工单对象列表
        :param config: 相似度配置
        :param sync_qdrant: 是否同步写入 Qdrant
        :param force_rebuild: 是否强制重新生成向量
        :return: 成功写入向量数量
        """
        active_config = config or await cls.get_similarity_config_async(query_db)
        rca_map = await TicketDao.list_rca_by_ticket_ids(query_db, [ticket.ticket_id for ticket in tickets])
        count = 0
        for ticket in tickets:
            await cls.vectorize_ticket_async(
                query_db,
                ticket,
                rca=rca_map.get(ticket.ticket_id),
                config=active_config,
                sync_qdrant=sync_qdrant,
                force_rebuild=force_rebuild,
            )
            count += 1
        return count

    @classmethod
    async def resolve_ticket_ids_for_rebuild_async(
        cls, query_db: AsyncSession, ticket_nos: list[str] | None, ticket_ids: list[int] | None = None
    ) -> tuple[list[int] | None, list[str]]:
        """
        解析手动重建范围，优先使用业务工单号 ticketNo 映射系统工单ID（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket_nos: 指定重建的工单号列表
        :param ticket_ids: 兼容旧入口传入的系统工单ID列表
        :return: 解析后的系统工单ID列表和未命中的工单号列表
        """
        normalized_nos: list[str] = []
        for ticket_no in ticket_nos or []:
            normalized_no = str(ticket_no or "").strip()
            if normalized_no and normalized_no not in normalized_nos:
                normalized_nos.append(normalized_no)
        if normalized_nos:
            tickets = await TicketDao.list_tickets_by_nos(query_db, normalized_nos)
            ticket_id_list = [int(ticket.ticket_id) for ticket in tickets if ticket.ticket_id]
            found_nos = {str(ticket.ticket_no or "").strip() for ticket in tickets}
            missing_nos = [ticket_no for ticket_no in normalized_nos if ticket_no not in found_nos]
            return ticket_id_list or [], missing_nos
        return ticket_ids, []

    @classmethod
    async def rebuild_ticket_embeddings_async(
        cls,
        query_db: AsyncSession,
        *,
        ticket_ids: list[int] | None = None,
        page_size: int = 100,
        provider: str | None = None,
        include_qdrant: bool | None = None,
        force_rebuild: bool = False,
    ) -> dict[str, Any]:
        """
        批量重建历史工单向量，文本范围包含标题、描述、AI 摘要和 RCA（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket_ids: 可选指定工单ID列表
        :param page_size: 每批处理数量
        :param provider: 指定 Provider，传空则读取配置
        :param include_qdrant: 是否同步 Qdrant，传空则由配置决定
        :param force_rebuild: 是否强制重新生成向量
        :return: 重建结果摘要
        """
        active_config = await cls.ensure_default_config_async(query_db)
        if provider:
            active_config["provider"] = cls._normalize_provider(provider)
        safe_page_size = min(max(int(page_size or 100), 1), 500)
        total = await TicketDao.count_tickets_for_embedding_async(query_db, ticket_ids)
        embedding_config = active_config.get("embedding") if isinstance(active_config.get("embedding"), dict) else {}
        qdrant_config = active_config.get("qdrant") if isinstance(active_config.get("qdrant"), dict) else {}
        qdrant_synced = active_config.get("provider") == cls.PROVIDER_QDRANT
        if include_qdrant is not None and bool(include_qdrant) != qdrant_synced:
            logger.info(
                f"忽略手动Qdrant同步覆盖: provider={active_config.get('provider')}, "
                f"requestedIncludeQdrant={include_qdrant}, effectiveQdrantSynced={qdrant_synced}"
            )
        logger.info(
            f"工单向量重建开始: total={total}, specifiedTicketIds={bool(ticket_ids)}, "
            f"pageSize={safe_page_size}, provider={active_config.get('provider')}, "
            f"embeddingProvider={embedding_config.get('provider')}, model={embedding_config.get('model')}, "
            f"configuredDimension={embedding_config.get('dimension')}, includeQdrant={include_qdrant}, "
            f"qdrantSynced={qdrant_synced}, qdrantCollection={qdrant_config.get('collection')}, "
            f"recreateOnDimensionMismatch={qdrant_config.get('recreateCollectionOnDimensionMismatch')}, "
            f"forceRebuild={force_rebuild}"
        )
        processed = 0
        failed = 0
        failed_items: list[dict[str, Any]] = []
        skipped = 0
        idempotent_skipped = 0
        qdrant_synced_from_cache = 0
        abort_reason: str | None = None
        # 单条级异常连续计数：连续失败达到阈值视为接口大面积故障，熔断终止
        consecutive_item_failures = 0
        # 单条级异常累计计数：用于结果摘要与日志
        item_failed = 0
        offset = 0
        while processed + failed < total and not abort_reason:
            current_offset = offset if not ticket_ids else processed + failed
            batch = await TicketDao.list_tickets_for_embedding_async(
                query_db,
                offset=current_offset,
                limit=safe_page_size,
                ticket_ids=ticket_ids,
            )
            if not batch:
                break
            logger.info(
                f"工单向量重建批次开始: offset={current_offset}, batchSize={len(batch)}, "
                f"processed={processed}, failed={failed}"
            )
            rca_map = await TicketDao.list_rca_by_ticket_ids(query_db, [ticket.ticket_id for ticket in batch])
            for ticket in batch:
                try:
                    record = await cls.vectorize_ticket_async(
                        query_db,
                        ticket,
                        rca=rca_map.get(ticket.ticket_id),
                        config=active_config,
                        sync_qdrant=include_qdrant,
                        force_rebuild=force_rebuild,
                    )
                    if getattr(record, "_embedding_reused", False):
                        idempotent_skipped += 1
                        if getattr(record, "_qdrant_synced_from_cache", False):
                            qdrant_synced_from_cache += 1
                    processed += 1
                    # 成功一条就清零连续单条失败计数，只统计"连续"失败
                    consecutive_item_failures = 0
                except ExternalEmbeddingUnavailableError as exc:
                    # 接口级异常（网络不通/鉴权失败/endpoint错误）：后续请求必然复现，立即熔断
                    failed += 1
                    abort_reason = str(exc)
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.error(
                        f"外部Embedding接口级异常，停止本次重建后续外部请求: ticket_id={ticket.ticket_id}, "
                        f"ticket_no={ticket.ticket_no}, processed={processed}, failed={failed}, error={exc}"
                    )
                    break
                except ExternalEmbeddingItemError as exc:
                    # 单条级异常（单条超限/超时/限流/瞬时5xx）：跳过该条继续，由连续失败熔断兜底
                    failed += 1
                    item_failed += 1
                    consecutive_item_failures += 1
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.warning(
                        f"工单向量重建单条失败，跳过继续: ticket_id={ticket.ticket_id}, "
                        f"ticket_no={ticket.ticket_no}, processed={processed}, failed={failed}, "
                        f"consecutiveItemFailures={consecutive_item_failures}, error={exc}"
                    )
                    if consecutive_item_failures >= cls.REBUILD_ITEM_FAILURE_ABORT_LIMIT:
                        abort_reason = (
                            f"单条级Embedding异常连续{consecutive_item_failures}次，疑似接口大面积故障，熔断终止: "
                            f"lastError={exc}"
                        )
                        logger.error(
                            f"工单向量重建连续单条失败达到阈值，熔断终止: "
                            f"threshold={cls.REBUILD_ITEM_FAILURE_ABORT_LIMIT}, processed={processed}, failed={failed}"
                        )
                        break
                except Exception as exc:
                    failed += 1
                    failed_items.append({"ticketId": ticket.ticket_id, "ticketNo": ticket.ticket_no, "error": str(exc)})
                    logger.warning(
                        f"工单向量重建失败: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, error={exc}"
                    )
            await query_db.commit()
            logger.info(
                f"工单向量重建批次结束: offset={current_offset}, processed={processed}, failed={failed}, "
                f"abort={bool(abort_reason)}"
            )
            offset += safe_page_size
        if abort_reason:
            skipped = max(total - processed - failed, 0)
            logger.warning(
                f"工单向量重建提前停止: processed={processed}, failed={failed}, skipped={skipped}, "
                f"reason={abort_reason}"
            )
        logger.info(
            f"工单向量重建结束: total={total}, processed={processed}, failed={failed}, skipped={skipped}, "
            f"provider={active_config.get('provider')}, qdrantSynced={qdrant_synced}"
        )
        # 重建后顺带清扫孤儿向量：语义与同步版一致，清扫失败只记录不中断重建结果。
        cleanup_result = await cls.cleanup_orphan_ticket_embeddings_async(query_db, config=active_config)
        return {
            "total": total,
            "processed": processed,
            "failed": failed,
            "itemFailed": item_failed,
            "skipped": skipped,
            "idempotentSkipped": idempotent_skipped,
            "qdrantSyncedFromCache": qdrant_synced_from_cache,
            "abortReason": abort_reason,
            "failedItems": failed_items[:20],
            "provider": active_config.get("provider"),
            "qdrantSynced": qdrant_synced,
            "orphanCleanup": cleanup_result,
        }

    @classmethod
    async def rebuild_with_independent_session_async(
        cls,
        payload,
        trace_id: str | None = None,
    ) -> None:
        """
        在后台任务中使用独立数据库会话重建工单向量（异步主方法，语义与同步版一致）。
        async def 形态供 FastAPI BackgroundTasks 在响应返回后于事件循环内 await 执行，
        不再阻塞事件循环。
        :param payload: 工单向量重建请求参数
        :param trace_id: 日志追踪ID，用于串联提交请求与后台重建过程
        :return: 无
        """
        if trace_id:
            with trace_context(trace_id):
                await cls.rebuild_with_independent_session_async(payload)
            return

        # 后台重建入口：调用循环不固定（主循环/celery），走循环感知工厂自动选池
        async with loop_bound_session_factory()() as db:
            ticket_ids, missing_ticket_nos = await cls.resolve_ticket_ids_for_rebuild_async(
                db, getattr(payload, "ticket_nos", None), getattr(payload, "ticket_ids", None)
            )
            result = await cls.rebuild_ticket_embeddings_async(
                db,
                ticket_ids=ticket_ids,
                page_size=payload.page_size,
                provider=payload.provider,
                include_qdrant=payload.include_qdrant,
                force_rebuild=payload.force_rebuild,
            )
            result["missingTicketNos"] = missing_ticket_nos[:100]
            logger.info(f"工单向量后台重建完成: result={result}")

    @classmethod
    async def rebuild_result_with_independent_session_async(cls, payload) -> dict:
        """
        在请求链路中直 await 重建工单向量并返回结果（异步主方法，语义与同步版一致）。
        使用独立数据库会话，替代原先 run_in_threadpool + 同步会话的桥接。
        :param payload: 工单向量重建请求参数
        :return: 重建摘要结果
        """
        # 请求链路入口：调用循环不固定，走循环感知工厂自动选池
        async with loop_bound_session_factory()() as db:
            ticket_ids, missing_ticket_nos = await cls.resolve_ticket_ids_for_rebuild_async(
                db, getattr(payload, "ticket_nos", None), getattr(payload, "ticket_ids", None)
            )
            result = await cls.rebuild_ticket_embeddings_async(
                db,
                ticket_ids=ticket_ids,
                page_size=payload.page_size,
                provider=payload.provider,
                include_qdrant=payload.include_qdrant,
                force_rebuild=payload.force_rebuild,
            )
            result["missingTicketNos"] = missing_ticket_nos[:100]
            return result

    @classmethod
    async def _upsert_qdrant_ticket_async(
        cls,
        config: dict[str, Any],
        ticket: Ticket,
        vector: list[float],
        text: str,
        model: str,
        version: str,
        content_hash: str,
        reused: bool = False,
    ) -> None:
        """
        将单个工单向量写入 Qdrant（异步主方法，语义与同步版一致）。
        :param config: 相似度配置
        :param ticket: 工单对象
        :param vector: 向量
        :param text: 入库文本
        :param model: Embedding 模型
        :param version: Embedding 版本
        :param content_hash: 与本地向量记录一致的内容哈希
        :param reused: 是否复用已有向量写入 Qdrant
        :return: 无
        """
        qdrant_config = config.get("qdrant") if isinstance(config.get("qdrant"), dict) else {}
        logger.info(
            f"Qdrant写入开始: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"collection={qdrant_config.get('collection')}, vectorDimension={len(vector)}, "
            f"model={model}, version={version}, reused={reused}"
        )
        await cls._ensure_qdrant_collection_async(config, expected_dimension=len(vector), allow_recreate=True)
        url = cls._qdrant_url(qdrant_config, f"/collections/{qdrant_config.get('collection')}/points")
        payload = {
            "points": [
                {
                    "id": int(ticket.ticket_id),
                    "vector": vector,
                    "payload": {
                        "objectType": "ticket",
                        "ticketId": int(ticket.ticket_id),
                        "ticketNo": ticket.ticket_no,
                        "title": ticket.title,
                        "moduleName": ticket.module_name,
                        "categoryName": ticket.category_name,
                        "model": model,
                        "version": version,
                        "contentHash": content_hash,
                        "updateTime": datetime.now().isoformat(),
                    },
                }
            ]
        }
        async with httpx.AsyncClient(
            timeout=cls._safe_int(qdrant_config.get("timeoutSeconds"), 15, 1, 120)
        ) as client:
            response = await client.put(url, headers=cls._qdrant_headers(qdrant_config), json=payload)
        cls._raise_for_qdrant_status(response, f"写入工单向量: ticket_id={ticket.ticket_id}")
        logger.info(
            f"Qdrant写入完成: ticket_id={ticket.ticket_id}, ticket_no={ticket.ticket_no}, "
            f"collection={qdrant_config.get('collection')}, vectorDimension={len(vector)}, reused={reused}"
        )
