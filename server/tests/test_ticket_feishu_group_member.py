"""工单飞书群成员本地缓存与手动发消息的单元测试：DAO 全量覆盖、模糊搜索四口径、at 占位替换、VO 校验。"""
import asyncio
import unittest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from config.database import Base
from modules.ticket.dao.ticket_feishu_group_member_dao import TicketFeishuGroupMemberDao
from modules.ticket.entity.do.ticket_feishu_group_member_do import TicketFeishuGroupMember
from modules.ticket.entity.vo.ticket_vo import (
    TicketGroupMemberRefreshModel,
    TicketGroupMemberSearchModel,
    TicketGroupMessageSendModel,
)
from modules.ticket.service.sync.ticket_feishu_group_member_service import (
    TicketFeishuGroupMemberService,
)
from utils.name_pinyin_util import build_name_pinyin_fields


def _make_session():
    """构建内存 SQLite 异步会话（每个测试独立建表）。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=None,
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, factory


async def _create_tables(conn):
    """只建本功能表；Base 全量建表含 MySQL 专有 COLLATE 列，SQLite 不兼容。"""
    await conn.run_sync(Base.metadata.create_all, tables=[TicketFeishuGroupMember.__table__])


def _seed_rows(chat_id: str, sync_time=None) -> list[dict]:
    """构造三人的群成员缓存行（覆盖中文名/英文名/有邮箱无邮箱）。"""
    rows = [
        {
            "chat_id": chat_id,
            "open_id": "ou_xiong",
            "name": "熊杰",
            "email": "jie.xiong@dmall.com",
            "name_pinyin_full": "xiongjie",
            "name_pinyin_initial": "xj",
            "member_id_type": "open_id",
            "sys_user_id": 2,
            "sync_time": sync_time,
        },
        {
            "chat_id": chat_id,
            "open_id": "ou_tang",
            "name": "Chung Tang",
            "email": "chung.tang@rtasia.com.hk",
            "name_pinyin_full": "chungtang",
            "name_pinyin_initial": "ct",
            "member_id_type": "open_id",
            "sys_user_id": None,
            "sync_time": sync_time,
        },
        {
            "chat_id": chat_id,
            "open_id": "ou_nobody",
            "name": "路人甲",
            "email": "",
            "name_pinyin_full": "lurenjia",
            "name_pinyin_initial": "lrj",
            "member_id_type": "open_id",
            "sys_user_id": None,
            "sync_time": sync_time,
        },
    ]
    return rows


class NamePinyinUtilTests(unittest.TestCase):
    """拼音 util：中文名/英文名/混合形态。"""

    def test_chinese_name_full_and_initial(self):
        """中文名应产出全拼与首字母。"""
        self.assertEqual(build_name_pinyin_fields("熊杰"), ("xiongjie", "xj"))
        self.assertEqual(build_name_pinyin_fields("李雪"), ("lixue", "lx"))

    def test_english_name_strips_space(self):
        """英文名应剔除空白并逐词取首字母。"""
        self.assertEqual(build_name_pinyin_fields("Chung Tang"), ("chungtang", "ct"))
        self.assertEqual(build_name_pinyin_fields("Michael Lo"), ("michaello", "ml"))

    def test_empty_name(self):
        """空名应返回空二元组。"""
        self.assertEqual(build_name_pinyin_fields(""), ("", ""))
        self.assertEqual(build_name_pinyin_fields(None), ("", ""))


class GroupMemberDaoTests(unittest.TestCase):
    """群成员 DAO：批量写入、按群删除、四口径模糊搜索。"""

    def test_batch_insert_and_full_refresh(self):
        """全量覆盖：删旧插新后行数等于新行，旧 open_id 消失。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                await TicketFeishuGroupMemberDao.batch_insert_async(db, _seed_rows("oc_a"))
                await db.commit()
                # 验证 DAO 删旧插新语义：删除全部旧行后只插入一行
                deleted = await TicketFeishuGroupMemberDao.delete_by_chat_id_async(db, "oc_a")
                rows = _seed_rows("oc_a")[:1]
                inserted = await TicketFeishuGroupMemberDao.batch_insert_async(db, rows)
                await db.commit()
                stmt = select(TicketFeishuGroupMember)
                remaining = (await db.execute(stmt)).scalars().all()
                self.assertEqual(deleted, 3)
                self.assertEqual(inserted, 1)
                self.assertEqual(len(remaining), 1)
                self.assertEqual(remaining[0].open_id, "ou_xiong")
            await engine.dispose()

        asyncio.run(run())

    def test_search_by_name_contains(self):
        """姓名包含匹配（中文名）。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                await TicketFeishuGroupMemberDao.batch_insert_async(db, _seed_rows("oc_a"))
                await db.commit()
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="熊")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0].open_id, "ou_xiong")
            await engine.dispose()

        asyncio.run(run())

    def test_search_by_pinyin_full_prefix(self):
        """拼音全拼前缀匹配：xiong 命中 熊杰。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                await TicketFeishuGroupMemberDao.batch_insert_async(db, _seed_rows("oc_a"))
                await db.commit()
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="xiong")
                self.assertEqual([r.open_id for r in rows], ["ou_xiong"])
            await engine.dispose()

        asyncio.run(run())

    def test_search_by_pinyin_initial(self):
        """拼音首字母匹配：ct 命中 Chung Tang、xj 命中 熊杰。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                await TicketFeishuGroupMemberDao.batch_insert_async(db, _seed_rows("oc_a"))
                await db.commit()
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="ct")
                self.assertEqual([r.open_id for r in rows], ["ou_tang"])
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="xj")
                self.assertEqual([r.open_id for r in rows], ["ou_xiong"])
            await engine.dispose()

        asyncio.run(run())

    def test_search_by_email_contains(self):
        """邮箱包含匹配：大小写不敏感（SQLite lower 与 MySQL lower 行为一致口径）。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                await TicketFeishuGroupMemberDao.batch_insert_async(db, _seed_rows("oc_a"))
                await db.commit()
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="jie.xiong")
                self.assertEqual([r.open_id for r in rows], ["ou_xiong"])
            await engine.dispose()

        asyncio.run(run())

    def test_search_filter_by_chat_id(self):
        """限定群过滤：不在此群的成员不返回。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                rows = _seed_rows("oc_a")
                other = _seed_rows("oc_b")[:1]
                other[0]["open_id"] = "ou_other"
                await TicketFeishuGroupMemberDao.batch_insert_async(db, rows + other)
                await db.commit()
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="xiong", chat_ids=["oc_b"])
                self.assertEqual([r.open_id for r in rows], ["ou_other"])
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="chungtang", chat_ids=["oc_b"])
                self.assertEqual(rows, [])
                rows = await TicketFeishuGroupMemberDao.search_members_async(db, keyword="chungtang", chat_ids=["oc_a"])
                self.assertEqual([r.open_id for r in rows], ["ou_tang"])
            await engine.dispose()

        asyncio.run(run())


class MentionReplaceTests(unittest.TestCase):
    """手动发消息 at 标签替换逻辑（纯字符串部分）。"""

    def test_vo_normalizes_and_dedupes(self):
        """VO 校验：chat_id 去重、mention 归一化、空 chat_id 拒绝。"""
        model = TicketGroupMessageSendModel(
            chatIds=["oc_a", "oc_a", "oc_b"],
            content="请 @熊杰 关注",
            mentions=[{"openId": "ou_1", "name": "熊杰"}],
        )
        self.assertEqual(model.chat_ids, ["oc_a", "oc_b"])
        self.assertEqual(len(model.mentions), 1)
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            TicketGroupMessageSendModel(chatIds=[], content="x")
        with self.assertRaises(ValidationError):
            TicketGroupMessageSendModel(chatIds=["oc_a"], content="   ")

    def test_search_vo_normalization(self):
        """搜索 VO：关键字去空格、limit 夹取、chat_ids 去重。"""
        model = TicketGroupMemberSearchModel(keyword="  XJ  ", limit=999, chatIds=["oc_a", "oc_a"])
        self.assertEqual(model.keyword, "XJ")
        self.assertEqual(model.limit, 100)
        self.assertEqual(model.chat_ids, ["oc_a"])
        refresh = TicketGroupMemberRefreshModel(chatIds=["oc_a", " "])
        self.assertEqual(refresh.chat_ids, ["oc_a"])

    def test_replace_placeholder_to_at_tags(self):
        """@显示名 占位按 mentions 替换为 at 标签；未出现 mention 追加到末尾。"""

        async def run():
            engine, factory = _make_session()
            async with engine.begin() as conn:
                await _create_tables(conn)
            async with factory() as db:
                captured = {}

                async def fake_send(**kwargs):
                    captured.update(kwargs)
                    return [{"receiveId": "oc_a", "messageId": "om_1"}]

                async def fake_config(_db):
                    return {}

                from unittest.mock import patch

                service = TicketFeishuGroupMemberService
                with patch(
                    "modules.ticket.service.sync.ticket_feishu_group_member_service.TicketSyncConfigService.load_sync_config",
                    new=fake_config,
                ):
                    with patch(
                        "modules.ticket.service.sync.ticket_feishu_group_member_service.TicketSyncNotifyService._send_feishu_text_messages_with_details_async",
                        new=fake_send,
                    ):
                        result = await service.send_group_message_async(
                            db,
                            chat_ids=["oc_a"],
                            content="请 @熊杰 关注 @李雪",
                            mentions=[
                                {"openId": "ou_1", "name": "熊杰"},
                                {"openId": "ou_2", "name": "李雪"},
                                {"openId": "ou_3", "name": "王五"},
                            ],
                            operator="tester",
                        )
                text = captured.get("content", "")
                self.assertIn('<at user_id="ou_1">熊杰</at>', text)
                self.assertIn('<at user_id="ou_2">李雪</at>', text)
                self.assertNotIn("@熊杰", text)
                # 王五未出现在正文，应追加到末尾
                self.assertIn('<at user_id="ou_3">王五</at>', text)
                self.assertEqual(result["successCount"], 1)
                self.assertEqual(result["mentionOpenIds"], ["ou_1", "ou_2", "ou_3"])
            await engine.dispose()

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()


class ResolveAuthAndChatIdsTests(unittest.TestCase):
    """凭证三级回退与群列表回退路由并集。"""

    def test_resolve_auth_prefers_independent_then_unified_then_group_push(self):
        """独立凭证优先；缺任一项回退统一凭证；再缺回退 groupPush 段凭证。"""
        service = TicketFeishuGroupMemberService
        full = {
            "groupMemberSync": {"appId": "cli_a", "appSecret": "s_a"},
            "feishuAuth": {"appId": "cli_b", "appSecret": "s_b"},
            "groupPush": {"appId": "cli_c", "appSecret": "s_c"},
        }
        self.assertEqual(service.resolve_feishu_auth(full), ("cli_a", "s_a"))
        # 独立凭证只填一半 → 补统一凭证
        partial = {
            "groupMemberSync": {"appId": "cli_a", "appSecret": ""},
            "feishuAuth": {"appId": "cli_b", "appSecret": "s_b"},
            "groupPush": {"appId": "cli_c", "appSecret": "s_c"},
        }
        self.assertEqual(service.resolve_feishu_auth(partial), ("cli_a", "s_b"))
        # 独立凭证为空 → 统一凭证
        unified = {
            "groupMemberSync": {},
            "feishuAuth": {"appId": "cli_b", "appSecret": "s_b"},
            "groupPush": {"appId": "cli_c", "appSecret": "s_c"},
        }
        self.assertEqual(service.resolve_feishu_auth(unified), ("cli_b", "s_b"))
        # 统一凭证也为空 → groupPush 段兜底
        fallback = {
            "groupMemberSync": {},
            "feishuAuth": {},
            "groupPush": {"appId": "cli_c", "appSecret": "s_c"},
        }
        self.assertEqual(service.resolve_feishu_auth(fallback), ("cli_c", "s_c"))
        # 全空返回空串不抛异常
        self.assertEqual(service.resolve_feishu_auth({}), ("", ""))

    def test_resolve_chat_ids_falls_back_to_priority_routes(self):
        """配置 chatIds 优先；留空回退群推送优先级路由群并集（去重保序）。"""
        service = TicketFeishuGroupMemberService
        config = {
            "groupMemberSync": {"chatIds": ["oc_a"]},
            "groupPush": {"priorityRoutes": [{"chatIds": ["oc_b"]}, {"chatIds": ["oc_a", "oc_c"]}]},
        }
        self.assertEqual(service.resolve_sync_chat_ids(config), ["oc_a"])
        fallback = {
            "groupMemberSync": {"chatIds": []},
            "groupPush": {"priorityRoutes": [{"chatIds": ["oc_b"]}, {"chatIds": ["oc_a", "oc_c", "oc_b"]}]},
        }
        self.assertEqual(service.resolve_sync_chat_ids(fallback), ["oc_b", "oc_a", "oc_c"])
        # 显式传入优先于一切
        self.assertEqual(service.resolve_sync_chat_ids(config, chat_ids=["oc_x"]), ["oc_x"])
        # 全空返回空列表
        self.assertEqual(service.resolve_sync_chat_ids({}), [])


class MentionTextParseTests(unittest.TestCase):
    """评论 @人 解析：提取候选、含空格人名、at 替换长名优先。"""

    def test_extract_mention_names_keeps_space_in_name(self):
        """英文名内部空格保留为整名候选；中文标点/空白截断候选。"""
        service = TicketFeishuGroupMemberService
        names = service.extract_mention_names("请 @Michael Lo 和 @熊杰 关注 @Chung Tang，谢谢")
        self.assertIn("Michael Lo", names)
        self.assertIn("熊杰", names)
        self.assertIn("Chung Tang", names)
        # 名字后面的"，谢谢"不应被并入候选
        for name in names:
            # 英文名内部空格合法保留，仅断言不含中文标点边界
            self.assertFalse(any(ch in name for ch in "，。；：！？"), msg=name)

    def test_extract_mention_names_long_first(self):
        """候选按长度降序，长名优先匹配。"""
        service = TicketFeishuGroupMemberService
        names = service.extract_mention_names("@Michael Lo @Michael")
        self.assertEqual(names[0], "Michael Lo")

    def test_replace_at_tags_long_name_not_shadowed(self):
        """at 替换长名优先：@Michael Lo 不被 @Michael 抢先替换。"""
        service = TicketFeishuGroupMemberService
        members = [
            {"openId": "ou_1", "name": "Michael"},
            {"openId": "ou_2", "name": "Michael Lo"},
        ]
        text, replaced = service.replace_text_mentions_with_at_tags(
            "请 @Michael Lo 和 @Michael 确认", members
        )
        self.assertIn('<at user_id="ou_2">Michael Lo</at>', text)
        self.assertIn('<at user_id="ou_1">Michael</at>', text)
        # 两人都被替换，@ 占位不再残留
        self.assertNotIn("@Michael", text)
        self.assertEqual(set(replaced), {"ou_1", "ou_2"})

    def test_replace_at_tags_unmatched_placeholder_kept(self):
        """解析不到的占位保持原样。"""
        service = TicketFeishuGroupMemberService
        text, replaced = service.replace_text_mentions_with_at_tags(
            "请 @路人甲 确认", [{"openId": "ou_1", "name": "熊杰"}]
        )
        self.assertEqual(text, "请 @路人甲 确认")
        self.assertEqual(replaced, [])

    def test_match_members_for_names_exact_over_prefix(self):
        """精确同名优先于前缀容错。"""
        service = TicketFeishuGroupMemberService
        from types import SimpleNamespace

        rows = [
            SimpleNamespace(open_id="ou_p", name="熊"),
            SimpleNamespace(open_id="ou_e", name="熊杰"),
        ]
        self.assertEqual(service.match_members_for_names(rows, "熊杰")["openId"], "ou_e")
        self.assertEqual(service.match_members_for_names(rows, "熊")["openId"], "ou_p")
        self.assertIsNone(service.match_members_for_names(rows, "李四"))


class OperatorPrefixTests(unittest.TestCase):
    """评论回帖操作人前缀：邮箱反查群成员缓存 → at 形式/飞书名/站内名兜底。"""

    def _run_outbound_with_mock(self, operator_email, dao_rows):
        """构造最小出站调用：mock 配置/锚点/DAO 查询/发送，校验 reply 前缀。"""
        from types import SimpleNamespace
        from unittest.mock import patch

        from modules.ticket.service.collaboration.ticket_message_sync_service import (
            TicketMessageSyncService,
        )

        ticket = SimpleNamespace(ticket_id=1, ticket_no="INC001")
        captured = {}

        def fake_search_members(db, chat_ids=None, keyword="", limit=20):
            # 关键字为邮箱时按邮箱命中，姓名关键字按姓名命中
            kw = str(keyword or "").lower()
            return [
                SimpleNamespace(open_id=r["open_id"], name=r["name"], email=r["email"])
                for r in dao_rows
                if kw in str(r["email"]).lower() or kw in str(r["name"]).lower()
            ]

        def fake_send(**kwargs):
            captured.update(kwargs)
            return {"messageId": "om_1"}

        def fake_anchor(db, ticket):
            return "om_root_1", "oc_a"

        with patch(
            "modules.ticket.service.collaboration.ticket_message_sync_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={"messageSync": {"enabled": True, "syncTicketCommentToFeishuThread": True},
                          "groupPush": {"appId": "cli", "appSecret": "s"}},
        ), patch(
            "modules.ticket.dao.ticket_feishu_group_member_dao.TicketFeishuGroupMemberDao.search_members",
            side_effect=fake_search_members,
        ), patch(
            "modules.ticket.service.collaboration.ticket_message_sync_service.TicketMessageSyncService._resolve_feishu_reply_anchor_with_chat",
            side_effect=fake_anchor,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.send_feishu_thread_reply",
            side_effect=fake_send,
        ):
            result = TicketMessageSyncService.sync_local_comment_outbound(
                None, ticket=ticket, content="请关注 @熊杰", user_name="panda",
                operator_email=operator_email,
            )
        return captured.get("content", ""), result

    def test_operator_prefix_uses_at_with_feishu_name(self):
        """操作人邮箱命中缓存：前缀为 at 形式飞书名，正文中 @熊杰 也被替换。"""
        content, result = self._run_outbound_with_mock(
            "jie.xiong@dmall.com",
            [{"open_id": "ou_op", "name": "熊杰", "email": "jie.xiong@dmall.com"}],
        )
        self.assertIn('<at user_id="ou_op">熊杰</at>：请关注 <at user_id="ou_op">熊杰</at>', content)
        self.assertFalse(result["feishuThreadSync"]["skipped"])

    def test_operator_prefix_fallback_to_username_without_email(self):
        """操作人无邮箱或未命中缓存：回退站内用户名前缀，正文 @ 仍生效。"""
        content, result = self._run_outbound_with_mock(
            "",
            [{"open_id": "ou_op", "name": "熊杰", "email": "jie.xiong@dmall.com"}],
        )
        self.assertTrue(content.startswith("panda：请关注 <at"))
        self.assertFalse(result["feishuThreadSync"]["skipped"])
