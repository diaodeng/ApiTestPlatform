import asyncio
import threading
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from config.database import build_async_engine, register_persistent_loop, unregister_persistent_loop
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from utils.log_util import logger


class TicketFeishuEventDispatchService:
    """
    飞书长连接事件派发服务：SDK 线程只负责入队，由独立常驻事件循环异步消费。

    设计要点：
    - 解耦：lark_oapi 的 ws.Client 在自有事件循环线程里回调 handler，旧实现直接在
      回调里同步执行 DB 写入和多次飞书 HTTP 外呼（查发送人姓名、写多维表格），会阻塞
      SDK 事件循环导致心跳（ping）延迟甚至断链。本服务把 handler 收敛为"构造事件体 +
      入队"两步纯内存操作，业务处理全部移到派发事件循环。
    - 队列有界：满时丢弃最旧事件并告警（有对账兜底任务可补录），避免无限积压打爆内存。
    - 消费失败不抛回 SDK：旧实现异常被吞导致飞书不重推；现在失败只记日志，同样依赖
      对账兜底任务补录（飞书长连接协议本身对已接收事件也不保证重推）。
    - 数据库引擎专属：派发循环必须使用独立创建的 async engine，禁止复用主服务的
      全局 async_engine —— aiomysql 连接与创建它的事件循环绑定，跨循环取池中连接
      会在 pre-ping 阶段抛 "Task got Future attached to a different loop"，导致所有
      消息事件入库失败（2026-10-13 生产实锤，本次修复）。
    - 健康可观测：暴露 alive/queue_size/last_event_at/last_processed_at，供看门狗与排查。
    """

    _queue: asyncio.Queue | None = None
    _loop: asyncio.AbstractEventLoop | None = None
    _consumer_task: asyncio.Task | None = None
    _consumer_thread: threading.Thread | None = None
    _thread_id: int | None = None
    _last_event_at: float | None = None
    _last_processed_at: float | None = None
    _dropped_count: int = 0
    _session_factory: async_sessionmaker | None = None
    _engine: AsyncEngine | None = None

    MAX_QUEUE_SIZE = 1000

    @classmethod
    def is_alive(cls) -> bool:
        """
        判断派发消费协程是否存活。
        :return: 消费协程存在、未结束且所属事件循环未关闭时返回 True
        """
        task = cls._consumer_task
        if task is None or task.done():
            return False
        # 循环被 stop 后协程停留在 pending、任务永不 done；不校验循环状态会让
        # is_alive 永真，看门狗/start_consumer 永远拉不起新循环（2026-12-22
        # 测试序列实锤：循环关闭后 start_consumer 早退拿到死循环）。
        loop = cls._loop
        return bool(loop is not None and not loop.is_closed())

    @classmethod
    def health_snapshot(cls) -> dict[str, Any]:
        """
        输出派发服务健康快照，供看门狗与排查日志使用。
        :return: 存活状态、队列水位、最近收发时间、累计丢弃数
        """
        queue = cls._queue
        return {
            "alive": cls.is_alive(),
            "queueSize": queue.qsize() if queue is not None else 0,
            "lastEventAt": cls._last_event_at,
            "lastProcessedAt": cls._last_processed_at,
            "droppedCount": cls._dropped_count,
        }

    @classmethod
    def start_consumer(cls) -> None:
        """
        在独立常驻事件循环线程中启动消费协程。

        实现过程：
        1. 创建有界队列与独立事件循环（不复用 SDK 线程的循环，也不占用主服务循环）；
        2. 为该循环创建专属 async engine 与会话工厂（禁止复用全局 async_engine，
           aiomysql 连接跨事件循环使用会抛 "Future attached to a different loop"）；
        3. 用后台线程运行 loop.run_forever，消费协程提交到该循环；
        4. 线程设为 daemon，进程退出时自动回收，无需显式 stop。
        """
        if cls.is_alive():
            return
        cls._queue = asyncio.Queue(maxsize=cls.MAX_QUEUE_SIZE)
        cls._loop = asyncio.new_event_loop()
        # 专属引擎：连接池中的连接只会在本派发循环上创建与使用
        cls._engine = build_async_engine()
        cls._session_factory = async_sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=cls._engine,
            expire_on_commit=False,
        )

        def _run_loop() -> None:
            loop = cls._loop
            if loop is None:
                return
            asyncio.set_event_loop(loop)
            # 派发循环登记为常驻循环（循环感知会话工厂）：本循环上执行的业务服务
            # 嵌套会话（如相似工单检索）经 loop_bound_session_factory 取到本专属工厂，
            # 不再误用主循环的全局池（2026-12-22 跨循环复用事故根因）
            register_persistent_loop(loop, cls._session_factory)
            cls._consumer_task = loop.create_task(cls._consume_loop())
            try:
                loop.run_forever()
            finally:
                # 循环即将关闭：先取消登记再收尾，防止 id 复用后其他循环误命中本工厂
                unregister_persistent_loop(loop)
                loop.close()

        thread = threading.Thread(target=_run_loop, name="ticket-feishu-event-dispatch", daemon=True)
        cls._consumer_thread = thread
        thread.start()
        logger.info(
            f"飞书事件派发服务已启动(专属DB引擎): queue_size={cls.MAX_QUEUE_SIZE}, "
            f"health={cls.health_snapshot()}"
        )

    @classmethod
    def enqueue_sdk_event(cls, sdk_event: Any) -> bool:
        """
        将 SDK 长连接消息事件入队（在 SDK 事件循环线程内调用，必须快速返回）。

        实现过程：
        1. 先转成纯 dict 事件体（纯内存操作），避免队列持有 SDK 对象跨线程使用；
        2. 队列满时丢弃最旧事件腾位并告警，失败由对账兜底任务补录。

        :param sdk_event: lark_oapi 推送的 P2ImMessageReceiveV1 事件对象
        :return: 是否成功入队
        """
        if cls._queue is None:
            logger.warning("飞书事件派发服务未启动，消息事件被丢弃（将对账补录）")
            return False
        try:
            payload = TicketMessageSyncService.build_sdk_event_payload(sdk_event)
        except Exception as exc:
            logger.exception(f"飞书事件体转换失败，消息被丢弃: error={exc}")
            return False
        cls._last_event_at = time.time()
        loop = cls._loop
        if loop is None or loop.is_closed():
            logger.warning("飞书事件派发循环不可用，消息事件被丢弃（将对账补录）")
            return False
        try:
            # 跨线程提交必须用 thread-safe 接口，禁止直接操作非本线程的队列
            asyncio.run_coroutine_threadsafe(cls._enqueue_item(payload), loop)
            return True
        except Exception as exc:
            logger.exception(f"飞书事件入队失败: error={exc}")
            return False

    @classmethod
    async def _enqueue_item(cls, payload: dict[str, Any]) -> None:
        """
        在派发循环内真正放入队列，满时丢弃最旧事件。
        :param payload: 标准 feishu 事件体
        """
        queue = cls._queue
        if queue is None:
            return
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
                queue.task_done()
            except asyncio.QueueEmpty:
                pass
            cls._dropped_count += 1
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                cls._dropped_count += 1
                logger.warning("飞书事件队列满且腾位失败，事件被丢弃（将对账补录）")
            logger.warning(
                f"飞书事件队列已满，丢弃最旧事件腾位: dropped_total={cls._dropped_count}"
            )

    @classmethod
    async def _consume_loop(cls) -> None:
        """
        常驻消费协程：逐条取出事件并异步处理。

        实现过程：
        1. 每条事件独立 AsyncSession 与异常隔离，单条失败不影响后续事件；
        2. 处理结果与耗时全量落日志，作为"消息是否到达/为何跳过"的排查依据。
        """
        logger.info("飞书事件派发消费协程启动")
        while True:
            queue = cls._queue
            if queue is None:
                await asyncio.sleep(1)
                continue
            try:
                payload = await queue.get()
            except asyncio.CancelledError:
                logger.warning("飞书事件派发消费协程被取消，退出")
                raise
            except Exception as exc:
                logger.exception(f"飞书事件队列读取异常，1秒后重试: error={exc}")
                await asyncio.sleep(1)
                continue
            try:
                await cls._process_payload(payload)
            except Exception as exc:
                logger.exception(f"飞书消息事件处理失败（将由对账兜底任务补录）: error={exc}")
            finally:
                queue.task_done()
                cls._last_processed_at = time.time()

    @classmethod
    async def _process_payload(cls, payload: dict[str, Any]) -> dict[str, Any]:
        """
        处理单条标准事件体：用派发循环专属会话工厂开独立会话调用消息同步主链路。

        注意：此处必须使用 cls._session_factory（绑定专属 engine），不能用全局
        AsyncSessionLocal —— 全局引擎连接池中的 aiomysql 连接归属主服务事件循环。
        :param payload: 标准 feishu 事件体
        :return: 处理结果摘要
        """
        session_factory = cls._session_factory
        if session_factory is None:
            raise RuntimeError("飞书事件派发服务未初始化专属会话工厂，无法处理事件")
        async with session_factory() as db:
            result = await TicketMessageSyncService.handle_feishu_message_event_async(
                db, payload, inbound_channel="ws"
            )
            logger.info(f"飞书长连接消息事件处理完成: result={result}")
            return result
