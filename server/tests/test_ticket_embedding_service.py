import asyncio
import json
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

import httpx

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.vo.ticket_vo import TicketEmbeddingRebuildRequestModel
from modules.ticket.service.ai.ticket_embedding_service import (
    ExternalEmbeddingErrorClassifier,
    ExternalEmbeddingItemError,
    ExternalEmbeddingUnavailableError,
    TicketEmbeddingService,
)
from modules.ticket.service.ai.ticket_hybrid_similarity_service import TicketHybridSimilarityService
from modules.ticket.service.ai.ticket_similarity_query_service import TicketSimilarityQueryService


class TicketEmbeddingServiceTests(unittest.TestCase):
    """验证工单向量服务与 Qdrant 的边界处理。"""

    def _response(self, status_code: int, body: dict | str) -> httpx.Response:
        """构造 httpx 响应用于模拟 Qdrant HTTP 返回。"""
        content = (
            json.dumps(body, ensure_ascii=False).encode("utf-8") if isinstance(body, dict) else body.encode("utf-8")
        )
        return httpx.Response(status_code, content=content, headers={"Content-Type": "application/json"})

    def test_existing_qdrant_collection_dimension_mismatch_fails_early(self):
        """已存在 collection 的维度与当前向量不一致时，应在写入前给出明确错误。"""
        config = {
            "embedding": {"dimension": 1536},
            "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity", "createCollection": True},
        }
        detail_response = self._response(
            200,
            {"result": {"config": {"params": {"vectors": {"size": 128, "distance": "Cosine"}}}}},
        )

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response):
            with self.assertRaisesRegex(ValueError, "collectionDimension=128, vectorDimension=1536"):
                TicketEmbeddingService._ensure_qdrant_collection(config, expected_dimension=1536)

    def test_qdrant_dimension_mismatch_recreates_collection_when_enabled_for_write(self):
        """写入链路开启维度不一致覆盖时，应先删除旧 collection 再按当前维度重建。"""
        config = {
            "embedding": {"dimension": 1536},
            "qdrant": {
                "url": "http://qdrant.local",
                "collection": "ticket_similarity",
                "createCollection": True,
                "recreateCollectionOnDimensionMismatch": True,
            },
        }
        detail_response = self._response(
            200,
            {"result": {"config": {"params": {"vectors": {"size": 128, "distance": "Cosine"}}}}},
        )
        delete_response = self._response(200, {"result": True})
        create_response = self._response(200, {"result": True})

        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.delete", return_value=delete_response
            ) as delete_mock,
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.put", return_value=create_response
            ) as put_mock,
        ):
            TicketEmbeddingService._ensure_qdrant_collection(
                config, expected_dimension=1536, allow_recreate=True
            )

        delete_mock.assert_called_once()
        self.assertEqual(put_mock.call_args.kwargs["json"]["vectors"]["size"], 1536)

    def test_qdrant_dimension_mismatch_does_not_recreate_for_search(self):
        """查询链路即使配置了覆盖，也不应因为维度不一致删除 collection。"""
        config = {
            "embedding": {"dimension": 1536},
            "qdrant": {
                "url": "http://qdrant.local",
                "collection": "ticket_similarity",
                "createCollection": True,
                "recreateCollectionOnDimensionMismatch": True,
            },
        }
        detail_response = self._response(
            200,
            {"result": {"config": {"params": {"vectors": {"size": 128, "distance": "Cosine"}}}}},
        )

        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.delete") as delete_mock,
        ):
            with self.assertRaisesRegex(ValueError, "collectionDimension=128, vectorDimension=1536"):
                TicketEmbeddingService._ensure_qdrant_collection(
                    config, expected_dimension=1536, allow_recreate=False
                )

        delete_mock.assert_not_called()

    def test_create_qdrant_collection_uses_actual_vector_dimension(self):
        """collection 不存在时，应优先使用本次实际向量维度创建 collection。"""
        config = {
            "embedding": {"dimension": 128},
            "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity", "createCollection": True},
        }
        detail_response = self._response(404, {"status": {"error": "Not found"}})
        create_response = self._response(200, {"result": True})

        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.put", return_value=create_response
            ) as put_mock,
        ):
            TicketEmbeddingService._ensure_qdrant_collection(config, expected_dimension=768)

        self.assertEqual(put_mock.call_args.kwargs["json"]["vectors"]["size"], 768)

    def test_openai_compatible_embedding_does_not_send_dimensions_by_default(self):
        """调用 OpenAI 兼容 Embedding 时，默认不传 dimensions，但仍校验返回维度。"""
        response = self._response(200, {"data": [{"embedding": [0.1, 0.2, 0.3]}]})
        config = {
            "endpoint": "http://embedding.local/v1/embeddings",
            "model": "mock-embedding",
            "dimension": 3,
            "timeoutSeconds": 15,
        }

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.post", return_value=response) as post:
            vector = TicketEmbeddingService._embed_text_openai_compatible("测试文本", config)

        self.assertEqual(vector, [0.1, 0.2, 0.3])
        self.assertNotIn("dimensions", post.call_args.kwargs["json"])

    def test_openai_compatible_embedding_sends_custom_request_params(self):
        """自定义请求参数为 JSON 对象时，应合并到 Embedding 请求体。"""
        response = self._response(200, {"data": [{"embedding": [0.1, 0.2, 0.3]}]})
        config = {
            "endpoint": "http://embedding.local/v1/embeddings",
            "model": "mock-embedding",
            "dimension": 3,
            "timeoutSeconds": 15,
            "requestParams": {"dimensions": 3, "encoding_format": "float"},
        }

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.post", return_value=response) as post:
            vector = TicketEmbeddingService._embed_text_openai_compatible("测试文本", config)

        self.assertEqual(vector, [0.1, 0.2, 0.3])
        self.assertEqual(post.call_args.kwargs["json"]["dimensions"], 3)
        self.assertEqual(post.call_args.kwargs["json"]["encoding_format"], "float")

    def test_bitable_pull_scene_trigger_is_independent_from_external_sync(self):
        """多维主动拉取入库应使用独立场景开关，不受 externalSync 开关影响。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {"sceneTriggers": {"externalSync": False, "bitablePull": True}}
        )

        self.assertFalse(TicketEmbeddingService.should_vectorize_for_scene(config, "externalSync"))
        self.assertTrue(TicketEmbeddingService.should_vectorize_for_scene(config, "bitablePull"))

    def test_bitable_pull_scene_trigger_inherits_external_sync_for_legacy_config(self):
        """旧配置缺少 bitablePull 时，应继承 externalSync，避免升级后重新打开主动拉取向量化。"""
        config = TicketEmbeddingService._normalize_config_for_save({"sceneTriggers": {"externalSync": False}})

        self.assertFalse(config["sceneTriggers"]["externalSync"])
        self.assertFalse(config["sceneTriggers"]["bitablePull"])

    def test_openai_compatible_embedding_dimension_mismatch_fails(self):
        """外部 Embedding 返回维度与配置不一致时，应直接失败而不是继续写入 Qdrant。"""
        response = self._response(200, {"data": [{"embedding": [0.1, 0.2]}]})
        config = {
            "endpoint": "http://embedding.local/v1/embeddings",
            "model": "mock-embedding",
            "dimension": 3,
            "timeoutSeconds": 15,
        }

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.post", return_value=response):
            with self.assertRaisesRegex(ValueError, "expected=3, actual=2"):
                TicketEmbeddingService._embed_text_openai_compatible("测试文本", config)

    def test_openai_compatible_embedding_fails_without_local_hash_fallback(self):
        """严格模式下外部 Embedding 失败应直接报错，不回退本地哈希。"""
        config = {
            "embedding": {
                "provider": "openai_compatible",
                "endpoint": "http://embedding.local/v1/embeddings",
                "model": "mock-embedding",
                "dimension": 1024,
                "timeoutSeconds": 15,
            }
        }

        with patch.object(TicketEmbeddingService, "_embed_text_openai_compatible", side_effect=RuntimeError("521")):
            with self.assertRaisesRegex(ExternalEmbeddingUnavailableError, "严格模式不回退本地哈希"):
                TicketEmbeddingService.embed_text("测试文本", config)

    def test_qdrant_recreate_ignores_concurrent_create_conflict_when_dimension_matches(self):
        """并发重建 collection 时，若 409 后确认维度已正确，应视为成功。"""
        delete_response = self._response(200, {"result": True})
        conflict_response = self._response(409, {"status": {"error": "already exists"}})
        detail_response = self._response(
            200,
            {"result": {"config": {"params": {"vectors": {"size": 1536, "distance": "Cosine"}}}}},
        )

        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.delete", return_value=delete_response),
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.put", return_value=conflict_response),
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
        ):
            TicketEmbeddingService._recreate_qdrant_collection(
                detail_url="http://qdrant.local/collections/ticket_similarity",
                headers={},
                timeout=15,
                collection="ticket_similarity",
                vector_size=1536,
                distance="Cosine",
            )

    def test_embedding_content_hash_changes_when_fields_change(self):
        """向量化字段配置变化时，内容哈希应变化并触发重新生成。"""
        text = "同一段工单文本"
        left_hash = TicketEmbeddingService._embedding_content_hash(text, {"fields": ["title", "description"]})
        right_hash = TicketEmbeddingService._embedding_content_hash(text, {"fields": ["title", "rca"]})

        self.assertNotEqual(left_hash, right_hash)

    def test_can_reuse_embedding_record_requires_hash_dimension_and_vector(self):
        """幂等复用必须同时满足内容哈希、配置维度和已存向量长度。"""
        record = type(
            "MockRecord",
            (),
            {"content_hash": "hash-a", "embedding_dimension": 3, "embedding": [0.1, 0.2, 0.3]},
        )()

        self.assertTrue(TicketEmbeddingService._can_reuse_embedding_record(record, "hash-a", 3, False))
        self.assertFalse(TicketEmbeddingService._can_reuse_embedding_record(record, "hash-b", 3, False))
        self.assertFalse(TicketEmbeddingService._can_reuse_embedding_record(record, "hash-a", 2, False))
        self.assertFalse(TicketEmbeddingService._can_reuse_embedding_record(record, "hash-a", 3, True))

    def test_rebuild_request_normalizes_force_rebuild(self):
        """重建请求默认不强制，显式传入时按布尔值归一。"""
        default_payload = TicketEmbeddingRebuildRequestModel()
        force_payload = TicketEmbeddingRebuildRequestModel(forceRebuild=True)

        self.assertFalse(default_payload.force_rebuild)
        self.assertTrue(force_payload.force_rebuild)

    def test_openai_compatible_embedding_truncates_text_by_max_text_chars(self):
        """文本超过 maxTextChars 时应在请求前截断，0 表示不限制。"""
        response = self._response(200, {"data": [{"embedding": [0.1] * 2}]})
        config = {
            "endpoint": "http://embedding.local/v1/embeddings",
            "model": "mock-embedding",
            "dimension": 2,
            "timeoutSeconds": 15,
            "maxTextChars": 100,
        }

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.post", return_value=response) as post_mock:
            TicketEmbeddingService._embed_text_openai_compatible("字" * 500, config)

        sent_text = post_mock.call_args.kwargs["json"]["input"]
        self.assertEqual(len(sent_text), 100)

        # maxTextChars=0 表示不限制
        config_unlimited = {**config, "maxTextChars": 0}
        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.post", return_value=response) as post_mock:
            TicketEmbeddingService._embed_text_openai_compatible("字" * 500, config_unlimited)

        self.assertEqual(len(post_mock.call_args.kwargs["json"]["input"]), 500)

    def test_normalize_config_keeps_max_text_chars(self):
        """保存配置时应保留 maxTextChars，非法值回退默认 12000。"""
        normalized = TicketEmbeddingService._normalize_config_for_save(
            {"embedding": {"maxTextChars": 8000}}
        )
        self.assertEqual(normalized["embedding"]["maxTextChars"], 8000)

        normalized_default = TicketEmbeddingService._normalize_config_for_save({"embedding": {}})
        self.assertEqual(normalized_default["embedding"]["maxTextChars"], 12000)

    def test_build_ticket_text_shrinks_long_description_within_budget(self):
        """描述超预算时应压缩长行保留头部，标题等短字段保持完整。"""
        from types import SimpleNamespace

        ticket = SimpleNamespace(
            title="Open ticket: Missing '預訂' button in cashier",
            description="正文头部关键信息。" + "填充内容" * 5000,
            ai_analysis={},
            tags=None,
        )
        config = {"fields": ["title", "description"], "embedding": {"maxTextChars": 1000}}

        text = TicketEmbeddingService.build_ticket_text(ticket, config=config)

        self.assertLessEqual(len(text), 1000)
        # 标题是短行，必须完整保留
        self.assertIn(ticket.title, text)
        # 描述被压缩但保留头部关键信息
        self.assertIn("正文头部关键信息。", text)

    def test_build_ticket_text_keeps_short_text_untouched(self):
        """未超预算的文本不应被改写。"""
        from types import SimpleNamespace

        ticket = SimpleNamespace(
            title="短标题",
            description="短描述",
            ai_analysis={},
            tags=None,
        )
        config = {"fields": ["title", "description"], "embedding": {"maxTextChars": 1000}}

        text = TicketEmbeddingService.build_ticket_text(ticket, config=config)

        self.assertEqual(text, "短标题\n短描述")

    def test_normalize_provider_supports_embedding(self):
        """检索 Provider 支持本地 hash、数据库 Embedding 和 Qdrant 三种严格模式。"""
        self.assertEqual(TicketEmbeddingService._normalize_provider("embedding"), "embedding")
        self.assertEqual(TicketEmbeddingService._normalize_provider("qdrant"), "qdrant")
        self.assertEqual(TicketEmbeddingService._normalize_provider("local-hash"), "local_hash")

    def test_list_qdrant_collections_returns_dimensions(self):
        """配置页查询 Qdrant collections 时应带出 collection 维度。"""
        list_response = self._response(200, {"result": {"collections": [{"name": "ticket_similarity"}]}})
        detail_response = self._response(
            200,
            {
                "result": {
                    "status": "green",
                    "config": {"params": {"vectors": {"size": 1024, "distance": "Cosine"}}},
                }
            },
        )
        config = {
            "embedding": {"dimension": 1024},
            "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
        }

        with patch(
            "modules.ticket.service.ai.ticket_embedding_service.httpx.get",
            side_effect=[list_response, detail_response],
        ):
            result = TicketEmbeddingService.list_qdrant_collections(config)

        self.assertEqual(result["collections"][0]["name"], "ticket_similarity")
        self.assertEqual(result["collections"][0]["dimension"], 1024)

    def test_qdrant_http_error_keeps_response_body(self):
        """Qdrant 返回 4xx/5xx 时，异常信息应包含服务端响应体用于定位根因。"""
        response = self._response(400, {"status": {"error": "Vector dimension error"}})

        with self.assertRaisesRegex(httpx.HTTPStatusError, "Vector dimension error"):
            TicketEmbeddingService._raise_for_qdrant_status(response, "写入工单向量")

    def test_validate_qdrant_config_rejects_existing_collection_dimension_mismatch(self):
        """保存 Qdrant 配置时，已存在 collection 维度不一致应直接拒绝。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "qdrant",
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "dimension": 1024,
                },
                "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
            }
        )
        detail_response = self._response(
            200,
            {"result": {"config": {"params": {"vectors": {"size": 2560, "distance": "Cosine"}}}}},
        )

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response):
            with self.assertRaisesRegex(ValueError, "collectionDimension=2560, configuredDimension=1024"):
                TicketEmbeddingService._validate_similarity_config(config)

    def test_validate_qdrant_config_allows_missing_collection(self):
        """保存 Qdrant 配置时，collection 不存在可保存，后续写入链路再按配置自动创建。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "qdrant",
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "dimension": 1024,
                },
                "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
            }
        )
        detail_response = self._response(404, {"status": {"error": "Not found"}})

        with patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response):
            TicketEmbeddingService._validate_similarity_config(config)

    def test_cache_vector_similarity_search_does_not_call_external_embedding(self):
        """详情页使用当前工单缓存向量查询时，不应调用外部 Embedding。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "embedding",
                "threshold": 0,
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "version": "v1",
                    "dimension": 3,
                },
            }
        )
        records = [
            type("Record", (), {"object_id": 1, "embedding": [1.0, 0.0, 0.0]})(),
            type("Record", (), {"object_id": 2, "embedding": [0.9, 0.1, 0.0]})(),
        ]

        with (
            patch.object(TicketEmbeddingService, "_embed_text_openai_compatible") as embed_mock,
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketDao.iter_ticket_embedding_pages",
                return_value=iter([records]),
            ),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketEmbeddingService._build_ticket_search_result",
                return_value=[],
            ),
        ):
            TicketEmbeddingService.search_tickets_by_vector(
                query_db=object(),
                query_vector=[1.0, 0.0, 0.0],
                limit=5,
                config=config,
                exclude_ticket_id=1,
            )

        embed_mock.assert_not_called()

    def test_similarity_query_service_async_uses_cached_vector_context(self):
        """按工单查相似工单（异步链路）应复用缓存向量上下文，不应调用外部 Embedding。"""
        ticket = type("Ticket", (), {"ticket_id": 1})()
        config = {"provider": "embedding", "threshold": 0}

        async def scenario() -> dict:
            with (
                patch.object(TicketEmbeddingService, "_embed_text_openai_compatible_async") as embed_mock,
                patch(
                    "modules.ticket.service.ai.ticket_similarity_query_service.TicketDao.get_ticket_by_id",
                    new=AsyncMock(return_value=ticket),
                ),
                patch.object(
                    TicketEmbeddingService, "get_similarity_config_async", new=AsyncMock(return_value=config)
                ),
                patch.object(
                    TicketEmbeddingService,
                    "get_ticket_embedding_context_async",
                    new=AsyncMock(return_value={"status": "ready", "message": "", "vector": [1.0, 0.0, 0.0]}),
                ),
                patch(
                    "modules.ticket.service.ai.ticket_similarity_query_service.TicketDao.get_ticket_similarity_case",
                    new=AsyncMock(return_value=None),
                ),
                patch.object(
                    TicketHybridSimilarityService,
                    "search_by_vector_async",
                    new=AsyncMock(return_value=[{"ticketId": 2, "score": 0.9}]),
                ) as search_mock,
            ):
                result = await TicketSimilarityQueryService.search_similar_tickets_by_ticket_async(
                    object(), 1, limit=5
                )
                embed_mock.assert_not_called()
                search_mock.assert_called_once()
                return result

        result = asyncio.run(scenario())

        self.assertEqual(result["similarEmbeddingStatus"], "ready")
        self.assertEqual(result["similarTickets"], [{"ticketId": 2, "score": 0.9}])

    def test_similarity_query_service_async_refreshes_missing_vector(self):
        """当前工单向量缺失/过期时，异步相似查询应补偿刷新向量后再检索。"""
        ticket = type("Ticket", (), {"ticket_id": 1})()
        config = {"provider": "embedding", "threshold": 0}
        contexts = [
            {"status": "missing", "message": "当前工单向量未生成"},
            {"status": "ready", "message": "", "vector": [1.0, 0.0, 0.0]},
        ]

        async def scenario() -> dict:
            context_mock = AsyncMock(side_effect=contexts)
            refresh_mock = AsyncMock(return_value={"refreshed": True, "status": "ready", "message": ""})
            with (
                patch(
                    "modules.ticket.service.ai.ticket_similarity_query_service.TicketDao.get_ticket_by_id",
                    new=AsyncMock(return_value=ticket),
                ),
                patch.object(
                    TicketEmbeddingService, "get_similarity_config_async", new=AsyncMock(return_value=config)
                ),
                patch.object(
                    TicketEmbeddingService,
                    "get_ticket_embedding_context_async",
                    new=context_mock,
                ),
                patch(
                    "modules.ticket.service.ai.ticket_similarity_query_service.TicketVectorRefreshService.refresh_ticket_vector_async",
                    new=refresh_mock,
                ),
                patch(
                    "modules.ticket.service.ai.ticket_similarity_query_service.TicketDao.get_ticket_similarity_case",
                    new=AsyncMock(return_value=None),
                ),
                patch.object(
                    TicketHybridSimilarityService,
                    "search_by_vector_async",
                    new=AsyncMock(return_value=[{"ticketId": 2, "score": 0.9}]),
                ) as search_mock,
            ):
                result = await TicketSimilarityQueryService.search_similar_tickets_by_ticket_async(
                    object(), 1, limit=5
                )
                context_mock.assert_awaited()
                assert context_mock.await_count == 2
                search_mock.assert_called_once()
                return result

        result = asyncio.run(scenario())

        self.assertEqual(result["similarEmbeddingStatus"], "ready")
        self.assertEqual(result["similarEmbeddingMessage"], "当前工单向量已刷新后完成相似工单查询。")
        self.assertEqual(result["similarTickets"], [{"ticketId": 2, "score": 0.9}])

    def test_vectorize_ticket_builds_record_with_quality_status(self):
        """刷新已有向量记录时构造的新对象必须带非空 quality_status，否则 upsert UPDATE 分支写入 NULL 报 1048。"""
        ticket = type(
            "Ticket",
            (),
            {
                "ticket_id": 2044153936673792,
                "ticket_no": "T20260831001",
                "title": "登录失败",
                "description": "用户反馈登录失败",
                "ai_analysis": None,
                "tags": [],
            },
        )()
        query_db = type("QueryDb", (), {})()
        config = {"provider": "local_hash", "threshold": 0}
        captured: dict = {}

        def fake_upsert(_db, record):
            captured["record"] = record
            return record

        with (
            patch.object(TicketEmbeddingService, "get_similarity_config", return_value=config),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketDao.get_embedding_record",
                return_value=None,
            ),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketSimilarityProfileService.upsert_profile",
            ),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketSimilarityProfileService.get_metadata",
                return_value={"profileRevision": 1},
            ),
            patch.object(
                TicketEmbeddingService, "embed_text", return_value=[0.1, 0.2, 0.3]
            ),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketDao.upsert_embedding_record",
                side_effect=fake_upsert,
            ),
        ):
            saved = TicketEmbeddingService.vectorize_ticket(query_db, ticket)

        self.assertIs(saved, captured["record"])
        # 回归断言：非空列缺失会让已有记录的 UPDATE 语句带上 NULL 直接失败。
        self.assertEqual(captured["record"].quality_status, "ready")

    def test_qdrant_cache_vector_search_uses_given_vector(self):
        """Qdrant 详情查询应直接使用缓存向量，不先生成查询向量。"""
        response = self._response(200, {"result": []})
        config = TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "qdrant",
                "threshold": 0,
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "version": "v1",
                    "dimension": 3,
                },
                "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
            }
        )

        with (
            patch.object(TicketEmbeddingService, "_embed_text_openai_compatible") as embed_mock,
            patch.object(TicketEmbeddingService, "_ensure_qdrant_collection"),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.post",
                return_value=response,
            ) as post_mock,
        ):
            TicketEmbeddingService.search_qdrant_by_vector([1.0, 0.0, 0.0], 5, config)

        embed_mock.assert_not_called()
        self.assertEqual(post_mock.call_args.kwargs["json"]["vector"], [1.0, 0.0, 0.0])


class TicketHybridSimilarityServiceTests(unittest.TestCase):
    """验证混合相似召回的候选过滤和字段装配。"""

    def test_search_by_vector_excludes_source_ticket(self):
        """向量候选包含当前工单自身时，最终结果必须排除自身。"""
        from types import SimpleNamespace

        from modules.ticket.service.ai.ticket_hybrid_similarity_service import TicketHybridSimilarityService

        source_ticket = SimpleNamespace(ticket_id=1, title="当前工单", description="描述", project_id=10, module_id=20)
        candidate = SimpleNamespace(ticket_id=2, title="其他工单", description="描述", project_id=10, module_id=20)
        config = {"provider": "embedding", "threshold": 0}
        with (
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.TicketEmbeddingService.search_embedding_records_by_vector",
                return_value={1: 1.0, 2: 0.9},
            ),
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.TicketSimilarityProfileService.get_metadata",
                return_value={"signals": {}, "environment": ""},
            ),
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.TicketDao.list_ticket_ids_by_similarity_signals",
                return_value={},
            ),
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.TicketDao.get_tickets_by_ids",
                return_value=[source_ticket, candidate],
            ),
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.TicketDao.get_ticket_similarity_case_sync",
                return_value=None,
            ),
            patch(
                "modules.ticket.service.ai.ticket_hybrid_similarity_service.CamelCaseUtil.transform_result",
                side_effect=lambda row: {"ticketId": row.ticket_id, "title": row.title},
            ),
        ):
            result = TicketHybridSimilarityService.search_by_vector(
                object(), source_ticket, [1.0, 0.0, 0.0], 5, config
            )

        result_ids = [item["ticketId"] for item in result]
        self.assertNotIn(1, result_ids)
        self.assertIn(2, result_ids)


class TicketEmbeddingPagedScanTests(unittest.TestCase):
    """相似工单检索分页扫描与信号预筛的回归测试。"""

    def _make_records(self, count: int, start_id: int = 1):
        """构造指定数量的向量记录桩对象，object_id 从 start_id 起避免跨页重复。"""
        return [
            type("Record", (), {"object_id": start_id + i, "embedding": [1.0, 0.0, 0.0]})()
            for i in range(count)
        ]

    def test_paged_scan_processes_all_pages_and_releases_session(self):
        """分页扫描应消费所有页并对每页调用会话失效。"""
        config = {"provider": "embedding", "threshold": 0}
        pages = [self._make_records(2), self._make_records(1, start_id=10)]
        expire_calls = []

        class FakeDb:
            def expire_all(self):
                expire_calls.append(1)

        with (
            patch.object(TicketEmbeddingService, "_embed_text_openai_compatible"),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketDao.iter_ticket_embedding_pages",
                return_value=iter(pages),
            ) as pages_mock,
        ):
            scored = TicketEmbeddingService._score_embedding_pages(
                FakeDb(),
                [1.0, 0.0, 0.0],
                5,
                "BAAI/bge-m3",
                "v1",
                config,
            )

        self.assertEqual(len(scored), 3)
        self.assertEqual(len(expire_calls), 2)
        pages_mock.assert_called_once()
        # 分页参数校验：页大小来自类常量，未启用预筛时不传 object_ids。
        self.assertIsNone(pages_mock.call_args.kwargs.get("object_ids"))

    def test_paged_scan_without_keyword_skips_prescreen(self):
        """无关键词时不做信号预筛，直接全量分页扫描。"""
        config = {"provider": "embedding", "threshold": 0}
        with (
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketDao.iter_ticket_embedding_pages",
                return_value=iter([self._make_records(1)]),
            ),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.TicketSimilarityProfileService.extract_signal_values",
            ) as extract_mock,
        ):
            TicketEmbeddingService._resolve_signal_prescreen_ids(object(), "", config)
        extract_mock.assert_called_once_with("")

    def test_signal_prescreen_resolves_ticket_ids(self):
        """关键词命中信号时应按信号索引预筛出候选工单ID。"""
        config = {"provider": "embedding", "threshold": 0}
        keyword = "错误码: SG7E-3242 支付失败"
        with patch(
            "modules.ticket.service.ai.ticket_embedding_service.TicketDao.list_ticket_ids_by_similarity_signals",
            return_value={101: {"sg7e-3242"}},
        ) as signals_mock:
            result = TicketEmbeddingService._resolve_signal_prescreen_ids(object(), keyword, config)
        self.assertEqual(result, [101])
        signals_mock.assert_called_once()
        self.assertEqual(signals_mock.call_args.args[1], "error_code")

    def test_signal_prescreen_disabled_by_config(self):
        """配置关闭 signalPrescreenEnabled 时不做预筛。"""
        config = {"provider": "embedding", "threshold": 0, "signalPrescreenEnabled": False}
        with patch(
            "modules.ticket.service.ai.ticket_embedding_service.TicketSimilarityProfileService.extract_signal_values",
        ) as extract_mock:
            result = TicketEmbeddingService._resolve_signal_prescreen_ids(object(), "错误码: X100", config)
        extract_mock.assert_not_called()
        self.assertIsNone(result)

    def test_extract_signal_values_from_plain_text(self):
        """信号提取服务应从纯文本提取错误码和 Trace ID。"""
        from modules.ticket.service.ai.ticket_similarity_profile_service import TicketSimilarityProfileService

        values = TicketSimilarityProfileService.extract_signal_values("支付失败 error: SG7E-3242, trace_id: abc12345de")
        self.assertEqual(values.get("error_code"), ["sg7e-3242"])
        self.assertEqual(values.get("trace_id"), ["abc12345de"])
        self.assertEqual(TicketSimilarityProfileService.extract_signal_values("普通业务描述"), {})


class TicketQdrantFallbackTests(unittest.TestCase):
    """Qdrant 读侧异常回退本地向量扫描与熔断的回归测试。"""

    def setUp(self):
        """每个用例前重置熔断状态，避免用例间串扰。"""
        TicketEmbeddingService._qdrant_breaker_state = {"consecutive_failures": 0, "open_until": 0.0}

    def tearDown(self):
        """用例结束后重置熔断状态。"""
        TicketEmbeddingService._qdrant_breaker_state = {"consecutive_failures": 0, "open_until": 0.0}

    def _response(self, status_code: int, body: dict) -> httpx.Response:
        """构造 httpx 响应用于模拟 Qdrant HTTP 返回。"""
        content = json.dumps(body, ensure_ascii=False).encode("utf-8")
        return httpx.Response(status_code, content=content, headers={"Content-Type": "application/json"})

    @staticmethod
    def _qdrant_config(fallback: bool = True) -> dict:
        """构造 provider=qdrant 的规范化配置，可切换回退开关。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "qdrant",
                "threshold": 0,
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "version": "v1",
                    "dimension": 3,
                },
                "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
            }
        )
        config["qdrant"]["fallbackToLocal"] = fallback
        return config

    def test_config_normalizes_fallback_to_local_default_true(self):
        """存量配置无 fallbackToLocal 键时规范化后默认开启。"""
        config = TicketEmbeddingService._normalize_config_for_save(
            {"provider": "qdrant", "qdrant": {"url": "http://qdrant.local"}}
        )
        self.assertTrue(config["qdrant"]["fallbackToLocal"])

    def test_search_falls_back_to_local_when_qdrant_raises(self):
        """Qdrant 查询异常时应回退本地向量扫描并标注 dataSource=local_db。"""
        config = self._qdrant_config()
        with (
            patch.object(
                TicketEmbeddingService,
                "get_similarity_config",
                return_value=config,
            ),
            patch.object(
                TicketEmbeddingService,
                "embed_text",
                return_value=[1.0, 0.0, 0.0],
            ) as embed_mock,
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                side_effect=httpx.ConnectError("connection refused"),
            ) as qdrant_mock,
            patch.object(
                TicketEmbeddingService,
                "search_embedding_records_by_vector",
                return_value={2: 0.92},
            ) as local_mock,
            patch.object(
                TicketEmbeddingService,
                "_build_ticket_search_result",
                return_value=[{"ticketId": 2, "score": 0.92}],
            ) as build_mock,
        ):
            result = TicketEmbeddingService.search_tickets(object(), "支付失败", 5)

        embed_mock.assert_called_once()
        qdrant_mock.assert_called_once()
        local_mock.assert_called_once()
        self.assertEqual(local_mock.call_args.args[4], "embedding")
        self.assertEqual(result, [{"ticketId": 2, "score": 0.92}])
        self.assertEqual(build_mock.call_args.kwargs.get("data_source"), "local_db")

    def test_search_returns_qdrant_source_when_qdrant_ok(self):
        """Qdrant 正常时应标注 dataSource=qdrant 且不调用本地扫描。"""
        config = self._qdrant_config()
        with (
            patch.object(TicketEmbeddingService, "get_similarity_config", return_value=config),
            patch.object(TicketEmbeddingService, "embed_text", return_value=[1.0, 0.0, 0.0]),
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                return_value={2: 0.92},
            ) as qdrant_mock,
            patch.object(
                TicketEmbeddingService,
                "search_embedding_records_by_vector",
            ) as local_mock,
            patch.object(
                TicketEmbeddingService,
                "_build_ticket_search_result",
                return_value=[],
            ) as build_mock,
        ):
            TicketEmbeddingService.search_tickets(object(), "支付失败", 5)

        qdrant_mock.assert_called_once()
        local_mock.assert_not_called()
        self.assertEqual(build_mock.call_args.kwargs.get("data_source"), "qdrant")

    def test_search_raises_when_fallback_disabled(self):
        """fallbackToLocal 关闭时 Qdrant 异常应原样抛出，不回退。"""
        config = self._qdrant_config()
        config["qdrant"]["fallbackToLocal"] = False
        with (
            patch.object(TicketEmbeddingService, "get_similarity_config", return_value=config),
            patch.object(TicketEmbeddingService, "embed_text", return_value=[1.0, 0.0, 0.0]),
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                side_effect=httpx.ConnectError("connection refused"),
            ),
            patch.object(
                TicketEmbeddingService,
                "search_embedding_records_by_vector",
            ) as local_mock,
        ):
            with self.assertRaises(httpx.ConnectError):
                TicketEmbeddingService.search_tickets(object(), "支付失败", 5)

        local_mock.assert_not_called()

    def test_breaker_opens_after_consecutive_failures(self):
        """连续失败达到阈值后熔断打开，直接走本地库不再请求 Qdrant。"""
        config = self._qdrant_config()
        with (
            patch.object(TicketEmbeddingService, "embed_text", return_value=[1.0, 0.0, 0.0]),
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                side_effect=httpx.ConnectError("connection refused"),
            ) as qdrant_mock,
            patch.object(
                TicketEmbeddingService,
                "search_embedding_records_by_vector",
                return_value={},
            ),
            # 熔断分支走 _search_embedding -> _score_embedding_pages，隔离 DAO 真查询
            patch.object(
                TicketEmbeddingService,
                "_score_embedding_pages",
                return_value={},
            ),
        ):
            for _ in range(TicketEmbeddingService.QDRANT_FALLBACK_BREAKER_THRESHOLD):
                TicketEmbeddingService._search_qdrant_with_fallback(object(), "支付失败", 5, config)
            self.assertEqual(qdrant_mock.call_count, TicketEmbeddingService.QDRANT_FALLBACK_BREAKER_THRESHOLD)
            # 熔断已打开：下一次检索不再请求 Qdrant
            scored, data_source = TicketEmbeddingService._search_qdrant_with_fallback(
                object(), "支付失败", 5, config
            )
        self.assertEqual(qdrant_mock.call_count, TicketEmbeddingService.QDRANT_FALLBACK_BREAKER_THRESHOLD)
        self.assertEqual(data_source, "local_db")

    def test_breaker_resets_on_success(self):
        """Qdrant 恢复成功后熔断计数应重置。"""
        config = self._qdrant_config()
        TicketEmbeddingService._record_qdrant_failure(httpx.ConnectError("down"))
        TicketEmbeddingService._record_qdrant_failure(httpx.ConnectError("down"))
        with (
            patch.object(TicketEmbeddingService, "get_similarity_config", return_value=config),
            patch.object(TicketEmbeddingService, "embed_text", return_value=[1.0, 0.0, 0.0]),
            patch.object(TicketEmbeddingService, "search_qdrant_by_vector", return_value={}),
            patch.object(TicketEmbeddingService, "_build_ticket_search_result", return_value=[]),
        ):
            TicketEmbeddingService.search_tickets(object(), "支付失败", 5)
        self.assertEqual(TicketEmbeddingService._qdrant_breaker_state["consecutive_failures"], 0)

    def test_cache_vector_search_falls_back_and_annotates_source(self):
        """缓存向量链路（search_tickets_by_vector）Qdrant 异常时同样回退并标注来源。"""
        config = self._qdrant_config()
        with (
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                side_effect=httpx.ConnectError("connection refused"),
            ) as qdrant_mock,
            patch.object(
                TicketEmbeddingService,
                "search_embedding_records_by_vector",
                return_value={2: 0.92},
            ) as local_mock,
            patch.object(TicketEmbeddingService, "_build_ticket_search_result", return_value=[]) as build_mock,
        ):
            TicketEmbeddingService.search_tickets_by_vector(object(), [1.0, 0.0, 0.0], 5, config)

        qdrant_mock.assert_called_once()
        local_mock.assert_called_once()
        self.assertEqual(build_mock.call_args.kwargs.get("data_source"), "local_db")

    def test_cache_vector_search_oversamples_qdrant_results(self):
        """缓存向量链路 Qdrant 检索应超额取（limit×倍数），对抗集合残留死点挤占前排窗口。"""
        config = self._qdrant_config()
        with (
            patch.object(
                TicketEmbeddingService,
                "search_qdrant_by_vector",
                return_value={},
            ) as qdrant_mock,
            patch.object(TicketEmbeddingService, "_build_ticket_search_result", return_value=[]),
        ):
            TicketEmbeddingService.search_tickets_by_vector(object(), [1.0, 0.0, 0.0], 5, config)

        # limit=5 → 超额取 5×5=25，而非旧的 limit+1=6
        self.assertEqual(qdrant_mock.call_args.args[1], 5 * TicketEmbeddingService.QDRANT_SEARCH_OVERSAMPLE_FACTOR)

    def test_async_cache_vector_search_oversamples_qdrant_results(self):
        """异步缓存向量链路 Qdrant 检索应超额取，语义与同步版一致。"""
        config = self._qdrant_config()

        async def scenario():
            with (
                patch.object(TicketEmbeddingService, "search_qdrant_by_vector_async", return_value={}) as qdrant_mock,
                patch.object(TicketEmbeddingService, "_build_ticket_search_result_async", return_value=[]),
            ):
                await TicketEmbeddingService.search_tickets_by_vector_async(object(), [1.0, 0.0, 0.0], 5, config)
            return qdrant_mock

        qdrant_mock = asyncio.run(scenario())
        self.assertEqual(qdrant_mock.call_args.args[1], 5 * TicketEmbeddingService.QDRANT_SEARCH_OVERSAMPLE_FACTOR)

    def test_delete_ticket_from_qdrant_posts_point_ids(self):
        """单工单 Qdrant 删点应按点ID请求 points/delete 接口。"""
        config = self._qdrant_config()
        detail_response = self._response(200, {"result": {"status": "green"}})
        delete_response = self._response(200, {"result": []})
        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.post",
                return_value=delete_response,
            ) as post_mock,
        ):
            executed = TicketEmbeddingService.delete_ticket_from_qdrant(config, 12345)

        self.assertTrue(executed)
        self.assertEqual(
            post_mock.call_args.kwargs["json"],
            {"points": [12345]},
        )
        self.assertIn("/points/delete", post_mock.call_args.args[0])

    def test_delete_ticket_from_qdrant_skips_missing_collection(self):
        """collection 不存在时删点应跳过并返回 False，不抛错。"""
        config = self._qdrant_config()
        detail_response = self._response(404, {"result": {"status": "red"}})
        with patch(
            "modules.ticket.service.ai.ticket_embedding_service.httpx.get",
            return_value=detail_response,
        ):
            executed = TicketEmbeddingService.delete_ticket_from_qdrant(config, 12345)

        self.assertFalse(executed)

    def test_delete_qdrant_points_by_ids_chunks_requests(self):
        """批量删点应按 500 一批分块请求 points/delete。"""
        config = self._qdrant_config()
        detail_response = self._response(200, {"result": {"status": "green"}})
        delete_response = self._response(200, {"result": []})
        ticket_ids = list(range(1, 1201))
        with (
            patch("modules.ticket.service.ai.ticket_embedding_service.httpx.get", return_value=detail_response),
            patch(
                "modules.ticket.service.ai.ticket_embedding_service.httpx.post",
                return_value=delete_response,
            ) as post_mock,
        ):
            deleted = TicketEmbeddingService.delete_qdrant_points_by_ids(config, ticket_ids)

        self.assertEqual(deleted, 1200)
        self.assertEqual(post_mock.call_count, 3)
        self.assertEqual(post_mock.call_args_list[0].kwargs["json"], {"points": list(range(1, 501))})
        self.assertEqual(post_mock.call_args_list[2].kwargs["json"], {"points": list(range(1001, 1201))})

    def test_async_search_falls_back_to_local(self):
        """异步链路 Qdrant 异常时应回退本地扫描并写入 _dataSource 标注。"""
        config = self._qdrant_config()

        async def scenario():
            with (
                patch.object(TicketEmbeddingService, "embed_text_async", return_value=[1.0, 0.0, 0.0]),
                patch.object(
                    TicketEmbeddingService,
                    "search_qdrant_by_vector_async",
                    side_effect=httpx.ConnectError("connection refused"),
                ) as qdrant_mock,
                patch.object(
                    TicketEmbeddingService,
                    "search_embedding_records_by_vector_async",
                    return_value={2: 0.92},
                ) as local_mock,
            ):
                scored, data_source = await TicketEmbeddingService._search_qdrant_with_fallback_async(
                    object(), "支付失败", 5, config
                )
                return scored, data_source, qdrant_mock, local_mock

        scored, data_source, qdrant_mock, local_mock = asyncio.run(scenario())
        qdrant_mock.assert_called_once()
        local_mock.assert_called_once()
        self.assertEqual(scored, {2: 0.92})
        self.assertEqual(data_source, "local_db")

    def test_embed_text_error_classifier_unavailable(self):
        """连接失败/鉴权404等接口级异常应分类为熔断异常，消息带底层异常类型名。"""
        cases = [
            httpx.ConnectError("connection refused"),
            httpx.ConnectTimeout("connect timeout"),
            httpx.HTTPStatusError(
                "Embedding请求失败: status=404",
                request=httpx.Request("POST", "http://embedding.local/v1/embeddings"),
                response=httpx.Response(404, content=b'{"error":{"message":"Invalid URL"}}'),
            ),
            RuntimeError("未知异常按接口级熔断"),
        ]
        for exc in cases:
            with self.assertRaises(ExternalEmbeddingUnavailableError) as ctx:
                ExternalEmbeddingErrorClassifier.wrap("openai_compatible", exc)
            # 消息必须带底层异常类型名，规避超时等 str(exc) 空串问题
            self.assertIn(type(exc).__name__, str(ctx.exception))
            self.assertEqual(ctx.exception.__cause__, exc)

    def test_embed_text_error_classifier_item_level(self):
        """单条超时/400参数错/429限流/5xx应分类为单条级异常，批量重建据此跳过。"""
        request = httpx.Request("POST", "http://embedding.local/v1/embeddings")
        cases = [
            httpx.ReadTimeout("read timeout"),
            httpx.WriteTimeout("write timeout"),
            httpx.HTTPStatusError(
                "Embedding请求失败: status=400",
                request=request,
                response=httpx.Response(400, content=b'{"error":{"message":"Range of input length"}}'),
            ),
            httpx.HTTPStatusError(
                "Embedding请求失败: status=429",
                request=request,
                response=httpx.Response(429, content=b"rate limited"),
            ),
            httpx.HTTPStatusError(
                "Embedding请求失败: status=503",
                request=request,
                response=httpx.Response(503, content=b"upstream error"),
            ),
        ]
        for exc in cases:
            with self.assertRaises(ExternalEmbeddingItemError) as ctx:
                ExternalEmbeddingErrorClassifier.wrap("openai_compatible", exc)
            self.assertIn(type(exc).__name__, str(ctx.exception))

    def test_embed_text_async_wraps_timeout_as_item_error(self):
        """异步 embed 单条读超时应抛单条级异常（阿里云批量重建超时场景），不再终止整个任务。"""
        config = {
            "embedding": {
                "provider": "openai_compatible",
                "endpoint": "http://embedding.local/v1/embeddings",
                "model": "mock-embedding",
                "dimension": 1024,
                "timeoutSeconds": 15,
            }
        }

        async def scenario():
            with patch.object(
                TicketEmbeddingService, "_embed_text_openai_compatible_async", side_effect=httpx.ReadTimeout("")
            ):
                await TicketEmbeddingService.embed_text_async("测试文本", config)

        with self.assertRaises(ExternalEmbeddingItemError) as ctx:
            asyncio.run(scenario())
        # 超时异常 str 为空串，消息必须仍带类型名 ReadTimeout
        self.assertIn("ReadTimeout", str(ctx.exception))

    def _rebuild_mocks(self, tickets: list, config: dict, fake_vectorize):
        """构造同步重建测试的公共 patch 上下文：DAO 分页/计数与向量化方法。"""

        def list_page(db, *, offset=0, limit=100, ticket_ids=None):
            return tickets[offset : offset + limit]

        return (
            patch.object(TicketEmbeddingService, "ensure_default_config", return_value=config),
            patch.object(TicketDao, "count_tickets_for_embedding", return_value=len(tickets)),
            patch.object(TicketDao, "list_tickets_for_embedding", side_effect=list_page),
            patch.object(TicketDao, "list_rca_by_ticket_ids_sync", return_value={}),
            patch.object(TicketEmbeddingService, "vectorize_ticket", side_effect=fake_vectorize),
            patch.object(TicketEmbeddingService, "_write_embedding_execution_record", return_value=None),
            patch("modules.ticket.service.ai.ticket_embedding_service.SessionLocal"),
            # 重建尾部新增的孤儿清扫步骤：隔离 DAO 真查询（MockDb 无 query 能力）
            patch.object(TicketDao, "count_orphan_embedding_objects", return_value=0),
        )

    @staticmethod
    def _mock_db():
        """构造带 commit 的最小数据库桩对象。"""
        return type("MockDb", (), {"commit": lambda self: None})()

    def test_rebuild_continues_on_item_error_and_respects_idempotent_skip(self):
        """同步重建：单条级异常应跳过该条继续处理，不终止整个任务。"""
        tickets = [
            type("MockTicket", (), {"ticket_id": index, "ticket_no": f"INC{index:08d}"})() for index in range(1, 6)
        ]
        config = {
            "provider": "embedding",
            "embedding": {
                "provider": "openai_compatible",
                "endpoint": "http://embedding.local/v1/embeddings",
                "model": "mock-embedding",
                "version": "v1",
                "dimension": 2,
                "timeoutSeconds": 15,
            },
        }

        def fake_vectorize(query_db, ticket, **kwargs):
            """第 2、4 条工单模拟单条超时失败，其余成功返回带复用标记的记录。"""
            if ticket.ticket_id in (2, 4):
                raise ExternalEmbeddingItemError("外部Embedding单条生成失败: error=ReadTimeout: ")
            return type("MockRecord", (), {"_embedding_reused": False, "_qdrant_synced_from_cache": False})()

        with ExitStack() as stack:
            for patcher in self._rebuild_mocks(tickets, config, fake_vectorize):
                stack.enter_context(patcher)
            result = TicketEmbeddingService.rebuild_ticket_embeddings(self._mock_db())

        # 3 成功 + 2 单条失败，全部处理完，没有提前熔断
        self.assertEqual(result["processed"], 3)
        self.assertEqual(result["failed"], 2)
        self.assertEqual(result["itemFailed"], 2)
        self.assertEqual(result["skipped"], 0)
        self.assertIsNone(result["abortReason"])

    def test_rebuild_aborts_immediately_on_unavailable_error(self):
        """同步重建：接口级异常（如 endpoint 404）应立即熔断，剩余工单计入 skipped。"""
        tickets = [
            type("MockTicket", (), {"ticket_id": index, "ticket_no": f"INC{index:08d}"})() for index in range(1, 6)
        ]
        config = {
            "provider": "embedding",
            "embedding": {
                "provider": "openai_compatible",
                "endpoint": "http://embedding.local/v1/embeddings",
                "model": "mock-embedding",
                "version": "v1",
                "dimension": 2,
                "timeoutSeconds": 15,
            },
        }

        def fake_vectorize(query_db, ticket, **kwargs):
            """首条工单即接口级失败（endpoint 配错场景）。"""
            raise ExternalEmbeddingUnavailableError(
                "外部Embedding接口不可用，严格模式不回退本地哈希: error=HTTPStatusError: 404"
            )

        with ExitStack() as stack:
            for patcher in self._rebuild_mocks(tickets, config, fake_vectorize):
                stack.enter_context(patcher)
            result = TicketEmbeddingService.rebuild_ticket_embeddings(self._mock_db())

        # 首条熔断：1 失败，其余 4 条 skipped，abortReason 带接口级消息
        self.assertEqual(result["processed"], 0)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["skipped"], 4)
        self.assertIsNotNone(result["abortReason"])
        self.assertIn("接口不可用", result["abortReason"])

    def test_rebuild_aborts_after_consecutive_item_failures(self):
        """同步重建：单条级异常连续达到阈值应熔断，防止接口大面积故障下盲跑全量。"""
        tickets = [
            type("MockTicket", (), {"ticket_id": index, "ticket_no": f"INC{index:08d}"})() for index in range(1, 21)
        ]
        config = {
            "provider": "embedding",
            "embedding": {
                "provider": "openai_compatible",
                "endpoint": "http://embedding.local/v1/embeddings",
                "model": "mock-embedding",
                "version": "v1",
                "dimension": 2,
                "timeoutSeconds": 15,
            },
        }

        def fake_vectorize(query_db, ticket, **kwargs):
            """所有工单都单条失败，模拟鉴权失效以外的持续性单条报错。"""
            raise ExternalEmbeddingItemError("外部Embedding单条生成失败: error=HTTPStatusError: 429")

        with ExitStack() as stack:
            for patcher in self._rebuild_mocks(tickets, config, fake_vectorize):
                stack.enter_context(patcher)
            result = TicketEmbeddingService.rebuild_ticket_embeddings(self._mock_db())

        # 连续失败达到阈值 10 即熔断：10 失败 + 10 skipped，不跑完全部 20 条
        self.assertEqual(result["failed"], TicketEmbeddingService.REBUILD_ITEM_FAILURE_ABORT_LIMIT)
        self.assertEqual(result["itemFailed"], TicketEmbeddingService.REBUILD_ITEM_FAILURE_ABORT_LIMIT)
        self.assertEqual(result["skipped"], len(tickets) - TicketEmbeddingService.REBUILD_ITEM_FAILURE_ABORT_LIMIT)
        self.assertIsNotNone(result["abortReason"])
        self.assertIn("连续", result["abortReason"])


class TicketOrphanEmbeddingCleanupTests(unittest.TestCase):
    """孤儿向量清扫（工单已不存在的残留向量）回归测试。"""

    def _qdrant_config(self) -> dict:
        """构造 provider=qdrant 的规范化配置。"""
        return TicketEmbeddingService._normalize_config_for_save(
            {
                "provider": "qdrant",
                "threshold": 0,
                "embedding": {
                    "provider": "openai_compatible",
                    "endpoint": "http://embedding.local/v1/embeddings",
                    "model": "mock-embedding",
                    "version": "v1",
                    "dimension": 3,
                },
                "qdrant": {"url": "http://qdrant.local", "collection": "ticket_similarity"},
            }
        )

    def test_cleanup_orphans_deletes_qdrant_points_then_local_rows(self):
        """清扫应先删 Qdrant 点再删本地行，两步都执行且提交。"""
        config = self._qdrant_config()
        db = type("MockDb", (), {"commit": lambda self: None, "rollback": lambda self: None})()
        orphan_pool = [101, 102]

        def fake_list_orphans(_db, limit=500, offset=0):
            """模拟每批删完后孤儿收敛：消费式返回，删一批少一批。"""
            page = orphan_pool[:limit]
            del orphan_pool[:limit]
            return page

        with (
            patch.object(TicketDao, "count_orphan_embedding_objects", return_value=2),
            patch.object(TicketDao, "list_orphan_embedding_object_ids", side_effect=fake_list_orphans),
            patch.object(
                TicketEmbeddingService,
                "delete_qdrant_points_by_ids",
                return_value=2,
            ) as qdrant_delete_mock,
            patch.object(TicketDao, "delete_embedding_records_by_object_ids", return_value=3) as row_delete_mock,
        ):
            result = TicketEmbeddingService.cleanup_orphan_ticket_embeddings(db, config=config)

        # 顺序断言：Qdrant 点先删（按 DB 孤儿行定位），本地行后删
        self.assertEqual(qdrant_delete_mock.call_args.args[1], [101, 102])
        self.assertEqual(row_delete_mock.call_args.args[1], [101, 102])
        self.assertEqual(result["deletedQdrantPoints"], 2)
        self.assertEqual(result["deletedEmbeddingRows"], 3)
        self.assertEqual(result["batches"], 1)
        self.assertIsNone(result["abortedReason"])

    def test_cleanup_orphans_aborts_when_qdrant_delete_fails(self):
        """Qdrant 删点失败应终止本轮且不删本地行：行先删会让死点失去定位依据。"""
        config = self._qdrant_config()
        db = type("MockDb", (), {"commit": lambda self: None, "rollback": lambda self: None})()
        with (
            patch.object(TicketDao, "count_orphan_embedding_objects", return_value=2),
            patch.object(TicketDao, "list_orphan_embedding_object_ids", return_value=[101, 102]),
            patch.object(
                TicketEmbeddingService,
                "delete_qdrant_points_by_ids",
                side_effect=RuntimeError("qdrant down"),
            ),
            patch.object(TicketDao, "delete_embedding_records_by_object_ids") as row_delete_mock,
        ):
            result = TicketEmbeddingService.cleanup_orphan_ticket_embeddings(db, config=config)

        row_delete_mock.assert_not_called()
        self.assertIsNotNone(result["abortedReason"])
        self.assertIn("qdrant down", result["abortedReason"])
        self.assertEqual(result["deletedEmbeddingRows"], 0)

    def test_cleanup_orphans_skips_when_no_orphans(self):
        """无孤儿时清扫应零操作返回。"""
        db = type("MockDb", (), {"commit": lambda self: None, "rollback": lambda self: None})()
        with (
            patch.object(TicketDao, "count_orphan_embedding_objects", return_value=0),
            patch.object(TicketDao, "list_orphan_embedding_object_ids") as list_orphan_mock,
        ):
            result = TicketEmbeddingService.cleanup_orphan_ticket_embeddings(db, config=self._qdrant_config())

        list_orphan_mock.assert_not_called()
        self.assertEqual(result["orphanTotal"], 0)
        self.assertEqual(result["batches"], 0)

    def test_cleanup_orphans_respects_max_batches(self):
        """清扫批次数达到上限应停止，防止单轮任务耗时失控。"""
        db = type("MockDb", (), {"commit": lambda self: None, "rollback": lambda self: None})()
        with (
            patch.object(TicketDao, "count_orphan_embedding_objects", return_value=100000),
            patch.object(
                TicketDao, "list_orphan_embedding_object_ids", return_value=[1, 2]
            ) as list_orphan_mock,
            patch.object(TicketEmbeddingService, "delete_qdrant_points_by_ids", return_value=2),
            patch.object(TicketDao, "delete_embedding_records_by_object_ids", return_value=2),
        ):
            result = TicketEmbeddingService.cleanup_orphan_ticket_embeddings(
                db, config=self._qdrant_config(), max_batches=3
            )

        self.assertEqual(result["batches"], 3)
        self.assertEqual(list_orphan_mock.call_count, 3)

    def test_cleanup_orphans_async_semantics_match_sync(self):
        """异步清扫语义与同步版一致：先删 Qdrant 点再删本地行。"""
        config = self._qdrant_config()
        db = type(
            "MockAsyncDb",
            (),
            {
                "commit": AsyncMock(),
                "rollback": AsyncMock(),
            },
        )()

        async def scenario():
            orphan_pool = [201]

            async def fake_list_orphans(_db, limit=500, offset=0):
                """模拟每批删完后孤儿收敛：消费式返回，删一批少一批。"""
                page = orphan_pool[:limit]
                del orphan_pool[:limit]
                return page

            with (
                patch.object(TicketDao, "count_orphan_embedding_objects_async", new=AsyncMock(return_value=1)),
                patch.object(TicketDao, "list_orphan_embedding_object_ids_async", side_effect=fake_list_orphans),
                patch.object(
                    TicketEmbeddingService, "delete_qdrant_points_by_ids_async", new=AsyncMock(return_value=1)
                ) as qdrant_delete_mock,
                patch.object(
                    TicketDao, "delete_embedding_records_by_object_ids_async", new=AsyncMock(return_value=1)
                ) as row_delete_mock,
            ):
                return (
                    await TicketEmbeddingService.cleanup_orphan_ticket_embeddings_async(db, config=config),
                    qdrant_delete_mock,
                    row_delete_mock,
                )

        result, qdrant_delete_mock, row_delete_mock = asyncio.run(scenario())
        self.assertEqual(qdrant_delete_mock.call_args.args[1], [201])
        self.assertEqual(row_delete_mock.call_args.args[1], [201])
        self.assertEqual(result["deletedQdrantPoints"], 1)
        self.assertEqual(result["deletedEmbeddingRows"], 1)


if __name__ == "__main__":
    unittest.main()
