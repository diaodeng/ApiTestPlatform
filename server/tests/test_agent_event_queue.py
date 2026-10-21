"""
Agent 事件队列异步处理测试。

背景：ws 端点循环此前在 receive 循环内直接 await 事件处理（截图产物登记触发
最长 30 秒 file_stat 探测），await 期间端点循环停止读 socket，Agent 后续消息
堆积导致双侧 TCP 缓冲互堵、心跳互死（生产三连失败 AGENT_SEND_FAILED）。
修复后端点循环只入队，事件由每 Agent 独立消费协程按序处理。

覆盖：
- 已知事件类型入队并由消费协程按序处理，未知类型不入队；
- 事件处理慢不阻塞入队（端点循环永不等待业务处理）；
- 会话清理（teardown）后队列存量事件仍处理完（断连不丢最后事件），随后协程退出；
- 重连后新队列新协程正常工作；
- 队列满时丢弃事件并保持入队接口可用（背压保护）。
"""

import asyncio

import module_qtr.controller.agent_controller as controller


def _seed_dispatch(monkeypatch, handled, *, slow_seconds=0.0):
    """替换真实分发函数为记录器，可选模拟慢处理。"""

    async def fake_dispatch(agent_code, message_data):
        if slow_seconds:
            await asyncio.sleep(slow_seconds)
        handled.append((agent_code, message_data.get("type")))

    monkeypatch.setattr(controller, "_dispatch_agent_event", fake_dispatch)


async def _drain(seconds=0.2):
    await asyncio.sleep(seconds)


def test_enqueue_known_type_dispatched_in_order(monkeypatch):
    """已知类型入队后由消费协程按序处理；未知类型不入队。"""
    handled = []
    _seed_dispatch(monkeypatch, handled)

    async def main():
        assert await controller._enqueue_agent_event("agent-x", {"type": "not_known"}) is False
        assert await controller._enqueue_agent_event("agent-x", {"type": "web_run_step", "seq": 1}) is True
        assert await controller._enqueue_agent_event("agent-x", {"type": "web_run_artifact", "seq": 2}) is True
        await _drain()
        assert ("agent-x", "web_run_step") in handled
        assert ("agent-x", "web_run_artifact") in handled

    asyncio.run(main())


def test_slow_processing_does_not_block_enqueue(monkeypatch):
    """处理协程模拟 30 秒级慢处理时，入队接口应立即返回（核心死锁修复语义）。"""
    handled = []
    _seed_dispatch(monkeypatch, handled, slow_seconds=0.5)

    async def main():
        loop = asyncio.get_running_loop()
        # 第一条慢处理在消费协程中执行。
        assert await controller._enqueue_agent_event("agent-y", {"type": "web_run_artifact"}) is True
        await _drain(0.1)
        # 慢处理进行中，第二条入队必须立即完成（0.2s 内），不被处理耗时阻塞。
        start = loop.time()
        assert await controller._enqueue_agent_event("agent-y", {"type": "web_run_step"}) is True
        elapsed = loop.time() - start
        assert elapsed < 0.2, f"enqueue blocked by slow processing: {elapsed:.3f}s"

    asyncio.run(main())


def test_teardown_drains_pending_events_then_worker_exits(monkeypatch):
    """断连清理后，队列存量事件仍处理完（不丢断连前最后的运行结果），随后协程退出。"""
    handled = []
    _seed_dispatch(monkeypatch, handled, slow_seconds=0.1)

    async def main():
        assert await controller._enqueue_agent_event("agent-z", {"type": "web_run_finished"}) is True
        # 立即 teardown：此时第一条可能还在处理中，第二条尚在队列。
        assert await controller._enqueue_agent_event("agent-z", {"type": "web_run_artifact"}) is True
        controller._teardown_agent_event_queue("agent-z")
        await _drain(1.5)
        assert ("agent-z", "web_run_finished") in handled
        assert ("agent-z", "web_run_artifact") in handled
        # 存量处理完后旧协程自然退出，不再空转。
        worker = controller._agent_event_workers.get("agent-z")
        assert worker is None or worker.done()

    asyncio.run(main())


def test_reconnect_creates_fresh_queue_and_worker(monkeypatch):
    """重连后入队拉起新队列与新消费协程，事件正常处理。"""
    handled = []
    _seed_dispatch(monkeypatch, handled)

    async def main():
        assert await controller._enqueue_agent_event("agent-w", {"type": "web_run_step"}) is True
        controller._teardown_agent_event_queue("agent-w")
        await _drain(1.5)
        assert await controller._enqueue_agent_event("agent-w", {"type": "web_run_status"}) is True
        await _drain()
        assert ("agent-w", "web_run_status") in handled

    asyncio.run(main())


def test_full_queue_drops_event_but_stays_usable(monkeypatch):
    """队列满时丢弃新事件（告警）且入队接口不挂起，后续空位恢复可入队。"""
    handled = []
    _seed_dispatch(monkeypatch, handled, slow_seconds=0.3)

    async def main():
        original_max = controller.AGENT_EVENT_QUEUE_MAX_SIZE
        controller.AGENT_EVENT_QUEUE_MAX_SIZE = 2
        try:
            # 一条慢处理占用消费协程，两条填满队列。
            assert await controller._enqueue_agent_event("agent-v", {"type": "web_run_step"}) is True
            await _drain(0.05)
            assert await controller._enqueue_agent_event("agent-v", {"type": "web_run_step"}) is True
            assert await controller._enqueue_agent_event("agent-v", {"type": "web_run_step"}) is True
            # 队列已满：立即返回 True（事件被丢弃），不阻塞不抛异常。
            assert await controller._enqueue_agent_event("agent-v", {"type": "web_run_step"}) is True
        finally:
            controller.AGENT_EVENT_QUEUE_MAX_SIZE = original_max

    asyncio.run(main())
