"""飞书事件派发服务专属数据库引擎回归测试。

背景（2026-10-13 生产实锤）：
- 派发服务在独立线程的独立事件循环中消费队列，旧实现复用主服务全局
  AsyncSessionLocal（绑定全局 async_engine）。aiomysql 连接与创建它的
  事件循环绑定，派发循环从全局池取到曾绑主循环的连接时，pre-ping 阶段
  抛 "Task got Future attached to a different loop"，所有消息事件入库失败。

本测试验证：
1. start_consumer 必须创建专属 engine，且不与全局 async_engine 共享实例；
2. 主循环占用全局池连接的故障现场下，派发循环能通过专属引擎完成真实 DB 查询；
3. _handle_reaction_event 仅记录日志不抛异常（消除 SDK processor not found 噪音）。
"""

import asyncio
import threading
import unittest

import sqlalchemy

from config.database import Base, SessionLocal, engine
from config.database import async_engine as global_async_engine
from module_admin.entity.do.config_do import SysConfig
from modules.ticket.service.collaboration.ticket_feishu_event_dispatch_service import (
    TicketFeishuEventDispatchService,
)
from modules.ticket.service.collaboration.ticket_feishu_event_listener_service import (
    TicketFeishuEventListenerService,
)


class _FakeReactionEvent:
    """模拟 lark_oapi P2ImMessageReactionCreatedV1 的最小结构。"""

    class _Data:
        message_id = "om_test_1"

        class _Emoji:
            emoji_type = "THUMBSUP"

        class _User:
            open_id = "ou_test_user"

        reaction_type = _Emoji()
        user_id = _User()
        operator_type = "user"

    event = _Data()


class TicketFeishuEventDispatchEngineTests(unittest.TestCase):
    """验证派发服务使用专属引擎，杜绝跨事件循环复用全局连接池。"""

    def test_start_consumer_creates_dedicated_engine(self):
        """启动派发服务后，_engine 必须存在且不是全局 async_engine。"""
        TicketFeishuEventDispatchService.start_consumer()
        try:
            self.assertTrue(TicketFeishuEventDispatchService.is_alive())
            dedicated = TicketFeishuEventDispatchService._engine
            self.assertIsNotNone(dedicated)
            self.assertIsNot(dedicated, global_async_engine)
        finally:
            loop = TicketFeishuEventDispatchService._loop
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(loop.stop)

    def test_process_payload_uses_dedicated_engine_under_main_loop_pressure(self):
        """
        故障现场回归：主循环先占用全局池连接，再让派发循环处理事件。

        旧实现此时会抛 "Future attached to a different loop"；专属引擎下应
        正常完成查询并返回 skipped 结果（内存库配置为空 → message_sync_disabled）。
        """
        # sys_config 表须先存在（SQLite 内存库无迁移）
        Base.metadata.create_all(engine, tables=[SysConfig.__table__])
        # config_type 列为 String(1)（Y/N，系统内置标记），SQLite 不校验长度而 MySQL
        # 严格校验——字面值必须是单字符，否则 MySQL 环境下种子数据插入即 1406 失败。
        # 种子 value 用合法 JSON 以外的"测试专属标记"值：派发服务读到任何已存在配置都会
        # 尝试解析，真实库中同名 config_key 可能有业务行，种子必须可区分且清理后无影响。
        with SessionLocal() as db:
            seed = SysConfig(
                config_key="ticket.sync.automation.__engine_test__",
                config_value="{}",
                config_type="N",
            )
            db.add(seed)
            db.commit()
            seed_id = seed.config_id
        try:
            # 主循环占用全局池连接，复现生产故障现场
            main_loop = asyncio.new_event_loop()

            async def _hold_global_conn():
                from config.database import AsyncSessionLocal

                async with AsyncSessionLocal() as session:
                    await session.execute(sqlalchemy.text("SELECT 1"))

            holder = threading.Thread(target=lambda: main_loop.run_until_complete(_hold_global_conn()))
            holder.start()
            holder.join()

            TicketFeishuEventDispatchService.start_consumer()
            dedicated = TicketFeishuEventDispatchService._engine
            # :memory: SQLite 每个引擎是独立数据库，需在专属引擎上补建表；
            # MySQL/文件型 SQLite 下两个引擎指向同一库，无需处理
            if dedicated is not None and ":memory:" in str(dedicated.url):

                async def _create_table():
                    async with dedicated.begin() as conn:
                        await conn.run_sync(
                            lambda sync_conn: Base.metadata.create_all(
                                sync_conn, tables=[SysConfig.__table__]
                            )
                        )

                asyncio.run_coroutine_threadsafe(
                    _create_table(), TicketFeishuEventDispatchService._loop
                ).result(timeout=30)

            payload = {"header": {}, "event": {"message": {"chat_id": "oc_x", "message_id": "om_1"}}}
            fut = asyncio.run_coroutine_threadsafe(
                TicketFeishuEventDispatchService._process_payload(payload),
                TicketFeishuEventDispatchService._loop,
            )
            result = fut.result(timeout=30)
            self.assertTrue(result.get("skipped"))
        finally:
            loop = TicketFeishuEventDispatchService._loop
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
            # 清理测试种子行：MySQL/文件型 SQLite 下本测试连真实库，不得残留
            # （config_key 无唯一约束，按 id 精确删本次插入行，避免误删既有同名配置）
            if seed_id is not None:
                with SessionLocal() as db:
                    db.query(SysConfig).filter(SysConfig.config_id == seed_id).delete()
                    db.commit()

    def test_handle_reaction_event_logs_without_raising(self):
        """表情回复事件处理器必须吞掉一切异常，仅记日志。"""
        # 正常结构
        TicketFeishuEventListenerService._handle_reaction_event(_FakeReactionEvent())
        # 异常结构（None/缺字段）也不得抛出
        TicketFeishuEventListenerService._handle_reaction_event(None)
        TicketFeishuEventListenerService._handle_reaction_event(object())


if __name__ == "__main__":
    unittest.main()
