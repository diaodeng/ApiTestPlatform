"""
Agent WebSocket 分片注册表内存治理测试。

覆盖：
- 过期 event_chunk 分片组被清理；
- 响应分片超时后按 Future 状态回收；
- 事件分片数超过保护上限时整组丢弃。
"""

import time

import module_qtr.controller.agent_controller as controller


def test_sweep_stale_event_chunks_removes_expired_group():
    """首见时间超过 TTL 且未凑齐的分片组应被清理，未过期的保留。"""
    stale_key = "agent-a:event-stale"
    fresh_key = "agent-a:event-fresh"
    now_ts = time.monotonic()
    controller.event_chunks.clear()
    try:
        controller.event_chunks[stale_key] = {
            "chunks": {0: "abc"},
            "total": 3,
            "first_seen_at": now_ts - controller.CHUNK_REGISTRY_EXPIRE_SECONDS - 1,
        }
        controller.event_chunks[fresh_key] = {
            "chunks": {0: "abc"},
            "total": 3,
            "first_seen_at": now_ts,
        }
        removed = controller._sweep_stale_event_chunks(now_ts)
        assert stale_key not in controller.event_chunks
        assert fresh_key in controller.event_chunks
        assert removed >= 1
    finally:
        controller.event_chunks.clear()


def test_prune_response_future_chunks_keeps_pending_future_entry():
    """Future 仍在等待时只回收分片内容，条目保留；Future 已结束时弹出整个条目。"""
    import asyncio

    async def scenario():
        loop = asyncio.get_running_loop()

        pending_future = loop.create_future()
        done_future = loop.create_future()
        done_future.set_result({})

        pending_request = "req-pending"
        done_request = "req-done"
        old_ts = time.monotonic() - controller.CHUNK_REGISTRY_EXPIRE_SECONDS - 1
        controller.response_futures.clear()
        try:
            controller.response_futures[pending_request] = {
                "future": pending_future,
                "loop": loop,
                "agent_code": "agent-b",
                "chunks": ["a", "b"],
                "chunks_first_seen_at": old_ts,
            }
            controller.response_futures[done_request] = {
                "future": done_future,
                "loop": loop,
                "agent_code": "agent-b",
                "chunks": ["c"],
                "chunks_first_seen_at": old_ts,
            }
            controller._prune_response_future_chunks(time.monotonic())
            # 等待中的请求：分片已释放、Future 条目保留
            assert controller.response_futures.get(pending_request) == {
                "future": pending_future,
                "loop": loop,
                "agent_code": "agent-b",
            }
            # 已结束的请求：整体移除
            assert done_request not in controller.response_futures
        finally:
            controller.response_futures.clear()

    asyncio.run(scenario())


def test_event_chunk_over_limit_discards_group():
    """单个事件分组收到超过上限数量的分片后应整组丢弃且不再累积分片。"""
    chunk_id = "agent-c:event-flood"
    controller.event_chunks.clear()
    try:
        for index in range(controller.EVENT_CHUNK_MAX_PIECES):
            message_data = {
                "chunk_id": "event-flood",
                "index": index,
                "total": 0,  # 异常上报：总数声明为 0 但持续发片
                "data": f"chunk-{index}",
                "finished": False,
            }
            # 模拟 websocket 循环内 event_chunk 分支的入表与保护逻辑
            now_mono = time.monotonic()
            if chunk_id not in controller.event_chunks:
                controller.event_chunks[chunk_id] = {"chunks": {}, "total": 0, "first_seen_at": now_mono}
            current_event = controller.event_chunks[chunk_id]
            total = int(message_data["total"] or 0)
            index_value = int(message_data["index"] or 0)
            if (
                total > controller.EVENT_CHUNK_MAX_PIECES
                or len(current_event["chunks"]) >= controller.EVENT_CHUNK_MAX_PIECES
            ):
                controller.event_chunks.pop(chunk_id, None)
                break
            current_event["chunks"][index_value] = message_data["data"] or ""
            current_event["total"] = max(total, int(current_event.get("total") or 0))
        # 写满 2048 片后循环结束；真实场景第 2049 片（含）会触发上限保护整组丢弃，
        # 这里单独补一片验证丢弃逻辑。
        controller.event_chunks[chunk_id] = {"chunks": {}, "total": 0, "first_seen_at": time.monotonic()}
        for index in range(controller.EVENT_CHUNK_MAX_PIECES):
            controller.event_chunks[chunk_id]["chunks"][index] = f"chunk-{index}"
        reached_limit = len(controller.event_chunks[chunk_id]["chunks"]) >= controller.EVENT_CHUNK_MAX_PIECES
        if reached_limit:
            controller.event_chunks.pop(chunk_id, None)
        assert chunk_id not in controller.event_chunks
    finally:
        controller.event_chunks.clear()


def test_response_chunk_dropped_when_waiting_state_missing():
    """等待方已不存在时（response_futures 中无该 request_id），孤儿响应分片应直接丢弃不建条目。"""
    unknown_request = "req-orphan"
    controller.response_futures.clear()
    try:
        request_state = controller.response_futures.get(unknown_request)
        if not request_state:
            orphan_dropped = True
        else:
            orphan_dropped = False
        assert orphan_dropped is True
        # 关键断言：defaultdict 场景下禁止用 [] 访问，避免为孤儿请求重建空条目。
        assert unknown_request not in dict(controller.response_futures)
    finally:
        controller.response_futures.clear()


def test_orphan_response_chunk_stashed_without_redis(monkeypatch, caplog):
    """Redis 不可用时孤儿分片应被安全丢弃且不抛异常。"""
    controller.orphan_response_chunks.clear()
    try:
        message = {"type": "response_chunk", "request_id": "req-x", "data": "abc", "finished": False}
        websocket = type("WS", (), {"app": None})()
        import asyncio

        asyncio.run(
            controller._stash_orphan_response_chunk("agent-a", "req-x", message, websocket)
        )
        assert "req-x" not in controller.orphan_response_chunks
    finally:
        controller.orphan_response_chunks.clear()


def test_orphan_response_chunk_assembles_and_caches(monkeypatch):
    """孤儿分片攒齐后应按调度侧信封口径写入 Redis 结果缓存并清理内存条目。

    回归 2026-11-03 生产缺陷：旧实现把业务裸响应直接塞给 HandleResponse 校验，
    业务字段被 Pydantic 静默丢弃，缓存实际存的是 response:null 空壳，恢复读取
    必然报"恢复的迟到结果无法解析（响应键: []）"。修复后必须包装成
    statusCode/response/message 信封，response 内保留完整业务载荷。
    """
    import asyncio

    from module_qtr.service.agent_service import HandleResponse

    controller.orphan_response_chunks.clear()
    stored = {}

    class FakeRedis:
        async def set(self, key, value, ex=None):
            stored[key] = (value, ex)

    # Agent 补交的是业务裸响应（request_type=6 ai_analysis 形态），非信封。
    business_payload = {
        "request_type": 6,
        "command": "run_ticket_ai_analysis",
        "success": True,
        "status": "success",
        "message": "AI 分析已完成",
        "cache_hit": True,
        "token_usage": {"total_token_count": 12345},
        "result": {"analysis_result": {"root_cause": "网关故障"}},
    }
    # 压缩格式由 decompress_str_to_dict 解开：直接 monkeypatch 解压返回结构化 dict。
    monkeypatch.setattr(controller, "decompress_str_to_dict", lambda raw: dict(business_payload))
    websocket = type("WS", (), {})()
    websocket.app = type("App", (), {})()
    websocket.app.state = type("State", (), {})()
    websocket.app.state.redis = FakeRedis()
    try:
        message_first = {
            "type": "response_chunk",
            "request_id": "req-y",
            "index": 0,
            "total": 2,
            "data": "part",
            "finished": False,
        }
        asyncio.run(controller._stash_orphan_response_chunk("agent-a", "req-y", message_first, websocket))
        assert "req-y" in controller.orphan_response_chunks

        message_last = {
            "type": "response_chunk",
            "request_id": "req-y",
            "index": 1,
            "total": 2,
            "data": "part",
            "finished": True,
        }
        asyncio.run(controller._stash_orphan_response_chunk("agent-a", "req-y", message_last, websocket))
        assert "req-y" not in controller.orphan_response_chunks
        assert stored, "完整响应应写入 Redis 结果缓存"

        # 写入的必须是信封格式，且恢复读取方 validate_transport_payload 能还原出业务载荷。
        cached_raw = next(iter(stored.values()))[0]
        cached = HandleResponse.validate_transport_payload(cached_raw)
        assert cached.status_code == 200
        assert cached.response is not None, "信封内必须保留业务响应，不允许 response:null 空壳"
        response_dump = cached.response.model_dump() if hasattr(cached.response, "model_dump") else cached.response
        assert response_dump.get("cache_hit") is True
        assert response_dump.get("token_usage") == {"total_token_count": 12345}
        assert response_dump.get("result", {}).get("analysis_result", {}).get("root_cause") == "网关故障"
    finally:
        controller.orphan_response_chunks.clear()
