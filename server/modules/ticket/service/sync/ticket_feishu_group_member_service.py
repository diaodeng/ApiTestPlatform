from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.dao.ticket_feishu_group_member_dao import TicketFeishuGroupMemberDao
from modules.ticket.entity.do.ticket_feishu_group_member_do import TicketFeishuGroupMember
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from utils.log_util import logger
from utils.name_pinyin_util import build_name_pinyin_fields


class TicketFeishuGroupMemberService:
    """
    工单飞书群成员本地缓存服务。

    职责：
    1. 同步：按配置的群列表（groupMemberSync.chatIds，支持手动指定多个群）从飞书拉取
       群成员（姓名+open_id），逐个调用户详情接口补齐邮箱，计算姓名拼音，按邮箱匹配
       sys_user 做软关联，最后按群全量覆盖本地缓存表；
    2. 查询：供 @ 人下拉的本地联系人模糊查询（姓名/拼音全拼/拼音首字母/邮箱）；
    3. 手动刷新：配置页手动触发一次同步。
    """

    # 单群成员详情补邮箱的逐个调用间隔（秒），规避飞书接口频控（58人实测 50ms 无压力）；
    # 可被配置 groupMemberSync.detailFetchIntervalSec 覆盖
    _DETAIL_FETCH_INTERVAL_SEC = 0.05
    # 单群成员数量上限，防御异常超大群拖垮同步任务
    _MAX_MEMBERS_PER_CHAT = 2000

    @classmethod
    def resolve_sync_chat_ids(cls, config: dict[str, Any], chat_ids: list[str] | None = None) -> list[str]:
        """
        解析本次同步的目标群列表。

        优先级：显式传入 chat_ids > 配置 groupMemberSync.chatIds > 群推送优先级路由群并集
        （groupPush.priorityRoutes 各路由 chatIds 去重合并，保持配置顺序）。
        均为空时返回空列表（调用方跳过同步并记录日志）。

        :param config: 工单同步配置（load_sync_config 返回）。
        :param chat_ids: 调用方手动指定的群列表（如手动刷新接口传入）。
        :return: 去重后的 chat_id 列表。
        """
        source = [str(item or "").strip() for item in (chat_ids if chat_ids else [])]
        if not source:
            section = config.get("groupMemberSync") if isinstance(config.get("groupMemberSync"), dict) else {}
            source = [str(item or "").strip() for item in (section.get("chatIds") or [])]
        if not source:
            # 回退：群推送优先级路由中配置的群并集（发消息的目标群通常就是需要 @ 人的群）
            group_push = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
            routes = group_push.get("priorityRoutes") if isinstance(group_push.get("priorityRoutes"), list) else []
            for route in routes:
                if not isinstance(route, dict):
                    continue
                for item in (route.get("chatIds") or []):
                    chat_id = str(item or "").strip()
                    if chat_id:
                        source.append(chat_id)
        normalized: list[str] = []
        for item in source:
            if item and item not in normalized:
                normalized.append(item)
        return normalized

    @classmethod
    def resolve_feishu_auth(cls, config: dict[str, Any]) -> tuple[str, str]:
        """
        解析群成员同步使用的飞书应用凭证。

        三级回退：groupMemberSync 独立凭证（可选）→ feishuAuth 统一凭证 → groupPush 段凭证。
        前两级取不到时最终回退群推送段，保证与群消息发送行为一致。

        :param config: 工单同步配置（load_sync_config 返回）。
        :return: (app_id, app_secret)；全部未配置返回 ("", "")。
        """
        section = config.get("groupMemberSync") if isinstance(config.get("groupMemberSync"), dict) else {}
        app_id = str(section.get("appId") or "").strip()
        app_secret = str(section.get("appSecret") or "").strip()
        if not app_id or not app_secret:
            feishu_auth = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
            app_id = app_id or str(feishu_auth.get("appId") or "").strip()
            app_secret = app_secret or str(feishu_auth.get("appSecret") or "").strip()
        if not app_id or not app_secret:
            group_push = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
            app_id = app_id or str(group_push.get("appId") or "").strip()
            app_secret = app_secret or str(group_push.get("appSecret") or "").strip()
        return app_id, app_secret

    @classmethod
    async def fetch_chat_members_async(
        cls, *, app_id: str, app_secret: str, chat_id: str
    ) -> list[dict[str, Any]]:
        """
        拉取单个群的全部成员（分页遍历），返回姓名+open_id 明细。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param chat_id: 飞书群chat_id。
        :return: 成员列表，元素形如 {"openId": "ou_xxx", "name": "张三", "memberIdType": "open_id"}。
        :raises RuntimeError: 群接口调用失败时抛出。
        """
        token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
        members: list[dict[str, Any]] = []
        page_token = ""
        while True:
            params: dict[str, Any] = {
                "member_id_type": "open_id",
                "page_size": 100,
            }
            if page_token:
                params["page_token"] = page_token
            data = await TicketSyncNotifyService._request_feishu_json_async(
                method="GET",
                url=f"{TicketSyncNotifyService.FEISHU_BASE_URL}/im/v1/chats/{chat_id}/members",
                tenant_access_token=token,
                params=params,
            )
            payload = data.get("data") if isinstance(data.get("data"), dict) else {}
            items = payload.get("items") or []
            for item in items:
                if not isinstance(item, dict):
                    continue
                open_id = str(item.get("member_id") or item.get("open_id") or "").strip()
                if not open_id:
                    continue
                members.append(
                    {
                        "openId": open_id,
                        "name": str(item.get("name") or "").strip(),
                        "memberIdType": str(item.get("member_id_type") or "open_id").strip(),
                    }
                )
                if len(members) >= cls._MAX_MEMBERS_PER_CHAT:
                    logger.warning(
                        f"群成员数量达到单群上限，截断: chat_id={chat_id}, limit={cls._MAX_MEMBERS_PER_CHAT}"
                    )
                    return members
            if not payload.get("has_more"):
                break
            page_token = str(payload.get("page_token") or "").strip()
            if not page_token:
                break
        return members

    @classmethod
    async def fetch_user_email_async(
        cls, *, app_id: str, app_secret: str, open_id: str
    ) -> str:
        """
        查询飞书用户详情补齐邮箱（contact/v3/users/{open_id}）。

        群成员列表接口不返回邮箱，邮箱字段需要单独逐个查详情获取；
        查询失败不抛异常（返回空串），邮箱缺失只影响邮箱搜索与 sys_user 软关联，不阻断同步。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param open_id: 飞书成员open_id。
        :return: 邮箱（可能为空串）。
        """
        try:
            token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            data = await TicketSyncNotifyService._request_feishu_json_async(
                method="GET",
                url=f"{TicketSyncNotifyService.FEISHU_BASE_URL}/contact/v3/users/{open_id}",
                tenant_access_token=token,
                params={"user_id_type": "open_id"},
            )
            user = data.get("data", {}).get("user") if isinstance(data.get("data"), dict) else {}
            return str(user.get("email") or "").strip() if isinstance(user, dict) else ""
        except Exception as exc:
            logger.warning(f"飞书用户详情查询失败，邮箱留空: open_id={open_id}, error={exc}")
            return ""

    @classmethod
    async def match_sys_user_ids_by_email_async(
        cls, db: AsyncSession, emails: list[str]
    ) -> dict[str, int]:
        """
        按邮箱批量匹配 sys_user（del_flag=0 且 status=0），构建软关联映射。

        :param db: 异步数据库会话。
        :param emails: 待匹配邮箱列表（会去重、转小写）。
        :return: 邮箱(小写) → user_id 映射；同一邮箱命中多个账号时取最小 user_id。
        """
        from sqlalchemy import select

        from module_admin.entity.do.user_do import SysUser

        normalized = sorted({str(item or "").strip().lower() for item in emails if str(item or "").strip()})
        if not normalized:
            return {}
        stmt = select(SysUser.user_id, SysUser.email).where(
            SysUser.del_flag == "0",
            SysUser.status == "0",
            SysUser.email.in_(normalized),
        )
        mapping: dict[str, int] = {}
        for user_id, email in (await db.execute(stmt)).all():
            key = str(email or "").strip().lower()
            if not key:
                continue
            # 同邮箱多账号取最小 user_id，保证幂等
            if key not in mapping or int(user_id) < mapping[key]:
                mapping[key] = int(user_id)
        return mapping

    @classmethod
    async def sync_group_members_async(
        cls,
        db: AsyncSession,
        *,
        chat_ids: list[str] | None = None,
        trigger_source: str = "scheduler",
    ) -> dict[str, Any]:
        """
        同步群成员本地缓存主入口：拉取配置群的成员→补邮箱→算拼音→匹配 sys_user→按群全量覆盖落库。

        每个群独立事务：单群失败不影响其他群；某群被移除出配置后，其本地缓存保留
        （不主动清理，避免误删仍在其他配置群中的成员数据）。

        :param db: 异步数据库会话。
        :param chat_ids: 手动指定的群列表，为空时读配置 groupMemberSync.chatIds。
        :param trigger_source: 触发来源（scheduler/manual），仅用于日志与结果回显。
        :return: 同步结果摘要（群数、成员数、新增/删除、失败群列表）。
        """
        start_time = datetime.now()
        config = await TicketSyncConfigService.load_sync_config(db)
        target_chat_ids = cls.resolve_sync_chat_ids(config, chat_ids)
        # enabled 总开关仅约束定时触发；手动刷新（trigger_source=manual 或显式传 chatIds）不受限
        section = config.get("groupMemberSync") if isinstance(config.get("groupMemberSync"), dict) else {}
        if trigger_source == "scheduler" and chat_ids is None and not section.get("enabled", True):
            logger.info(f"群成员同步跳过：groupMemberSync.enabled 已关闭（trigger={trigger_source}）")
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": "群成员同步开关已关闭",
                "chatCount": 0,
                "memberCount": 0,
                "insertedCount": 0,
                "deletedCount": 0,
                "failedChats": [],
                "costSeconds": round((datetime.now() - start_time).total_seconds(), 2),
            }
        if not target_chat_ids:
            logger.warning(
                f"群成员同步跳过：未配置目标群（trigger={trigger_source}），请在群成员同步配置中指定 chatIds"
            )
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": "未配置目标群",
                "chatCount": 0,
                "memberCount": 0,
                "insertedCount": 0,
                "deletedCount": 0,
                "failedChats": [],
                "costSeconds": round((datetime.now() - start_time).total_seconds(), 2),
            }

        try:
            app_id, app_secret = cls.resolve_feishu_auth(config)
        except Exception as exc:
            logger.error(f"群成员同步失败：飞书凭证解析失败（trigger={trigger_source}）: {exc}")
            raise

        inserted_total = 0
        deleted_total = 0
        failed_chats: list[dict[str, str]] = []
        member_total = 0
        for chat_id in target_chat_ids:
            try:
                inserted, deleted, member_count = await cls._sync_single_chat_async(
                    db,
                    app_id=app_id,
                    app_secret=app_secret,
                    chat_id=chat_id,
                    sync_config=section,
                )
                inserted_total += inserted
                deleted_total += deleted
                member_total += member_count
                logger.info(
                    f"群成员同步完成: chat_id={chat_id}, members={member_count}, "
                    f"inserted={inserted}, deleted={deleted}"
                )
            except Exception as exc:
                logger.exception(f"群成员同步单群失败，跳过继续: chat_id={chat_id}, error={exc}")
                failed_chats.append({"chatId": chat_id, "reason": str(exc)})
        await db.commit()

        cost = round((datetime.now() - start_time).total_seconds(), 2)
        result = {
            "triggerSource": trigger_source,
            "skipped": False,
            "chatCount": len(target_chat_ids),
            "memberCount": member_total,
            "insertedCount": inserted_total,
            "deletedCount": deleted_total,
            "failedChats": failed_chats,
            "costSeconds": cost,
        }
        logger.info(
            f"群成员同步任务结束（trigger={trigger_source}）: chats={len(target_chat_ids)}, "
            f"members={member_total}, inserted={inserted_total}, deleted={deleted_total}, "
            f"failed={len(failed_chats)}, cost={cost}s"
        )
        return result

    @classmethod
    async def _sync_single_chat_async(
        cls,
        db: AsyncSession,
        *,
        app_id: str,
        app_secret: str,
        chat_id: str,
        sync_config: dict[str, Any] | None = None,
    ) -> tuple[int, int, int]:
        """
        同步单个群：拉成员→逐个补邮箱→算拼音→匹配 sys_user→删旧插新（同事务全量覆盖）。

        :param db: 异步数据库会话。
        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param chat_id: 飞书群chat_id。
        :param sync_config: groupMemberSync 配置段（detailFetchIntervalSec 等参数来源）。
        :return: (插入条数, 删除条数, 成员总数)。
        """
        sync_config = sync_config if isinstance(sync_config, dict) else {}
        members = await cls.fetch_chat_members_async(app_id=app_id, app_secret=app_secret, chat_id=chat_id)
        # 逐个补邮箱（列表接口不返回邮箱）；间隔取配置 detailFetchIntervalSec，异常回退默认
        try:
            interval = float(sync_config.get("detailFetchIntervalSec") or cls._DETAIL_FETCH_INTERVAL_SEC)
        except Exception:
            interval = cls._DETAIL_FETCH_INTERVAL_SEC
        interval = max(0.0, min(interval, 2.0))
        emails: list[str] = []
        for index, member in enumerate(members):
            if member.get("memberIdType") != "open_id":
                # 非open_id形态成员无法查详情，邮箱留空
                member["email"] = ""
                continue
            email = await cls.fetch_user_email_async(app_id=app_id, app_secret=app_secret, open_id=member["openId"])
            member["email"] = email
            if email:
                emails.append(email)
            if index < len(members) - 1:
                await asyncio.sleep(interval)
        email_user_map = await cls.match_sys_user_ids_by_email_async(db, emails)

        now = datetime.now()
        rows: list[dict[str, Any]] = []
        seen_open_ids: set[str] = set()
        for member in members:
            open_id = str(member.get("openId") or "")
            if not open_id or open_id in seen_open_ids:
                continue
            seen_open_ids.add(open_id)
            email = str(member.get("email") or "")
            pinyin_full, pinyin_initial = build_name_pinyin_fields(str(member.get("name") or ""))
            rows.append(
                {
                    "chat_id": chat_id,
                    "open_id": open_id,
                    "name": str(member.get("name") or ""),
                    "email": email,
                    "name_pinyin_full": pinyin_full,
                    "name_pinyin_initial": pinyin_initial,
                    "member_id_type": str(member.get("memberIdType") or "open_id"),
                    "sys_user_id": email_user_map.get(email.lower()) if email else None,
                    "sync_time": now,
                }
            )
        deleted = await TicketFeishuGroupMemberDao.delete_by_chat_id_async(db, chat_id)
        inserted = await TicketFeishuGroupMemberDao.batch_insert_async(db, rows)
        return inserted, deleted, len(rows)

    @classmethod
    async def search_members_async(
        cls,
        db: AsyncSession,
        *,
        keyword: str = "",
        chat_ids: list[str] | None = None,
        limit: int = 20,
        ticket_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        本地群成员模糊查询（@ 人下拉数据源）。

        匹配口径：姓名包含、邮箱包含、拼音全拼前缀、拼音首字母前缀，命中任一即返回。

        聚合语义：缓存表唯一键是 (chat_id, open_id)，同一人在多个已同步群会有多行；
        此处按 open_id 聚合去重（同一飞书应用下 open_id 全群相同），每行汇总 chats
        列表（该人所在的已同步群）。去重后再截 limit，避免同名多行挤占名额。

        :param db: 异步数据库会话。
        :param keyword: 搜索关键字。
        :param chat_ids: 限定群列表，为空表示全部已同步群。
        :param limit: 返回条数上限（默认 20，最大 100，按去重后人数计）。
        :param ticket_id: 工单 ID；提供时解析该工单最新锚点群，为每个成员附加
            inAnchorChat 标识（是否在锚点群，null=工单无锚点），供前端展示
            "不在本群"提示。口径与出站话题回帖一致（回不到的群标出来才有意义）。
        :return: 成员列表（camelCase 键，含 chats 与可选 inAnchorChat）。
        """
        rows: list[TicketFeishuGroupMember] = await TicketFeishuGroupMemberDao.search_members_async(
            db, chat_ids=chat_ids, keyword=keyword, limit=limit * 10
        )
        # 按 open_id 聚合：同一人多群多行合并为一行，chats 汇总所在群
        merged: dict[str, dict[str, Any]] = {}
        for row in rows:
            open_id = str(row.open_id or "").strip()
            if not open_id:
                continue
            entry = merged.get(open_id)
            if entry is None:
                # DAO 已按姓名升序 + limit 截断，首个出现的行为代表行
                entry = {
                    "openId": open_id,
                    "name": row.name,
                    "email": row.email,
                    "memberIdType": row.member_id_type,
                    "sysUserId": row.sys_user_id,
                    "syncTime": row.sync_time.strftime("%Y-%m-%d %H:%M:%S") if row.sync_time else "",
                    "chats": [],
                }
                merged[open_id] = entry
            if row.chat_id and row.chat_id not in entry["chats"]:
                entry["chats"].append(row.chat_id)
        result = list(merged.values())[: max(1, min(int(limit or 20), 100))]
        # 工单锚点群标识：解析最新锚点的 chat_id，标记每个成员是否在该群
        if ticket_id:
            anchor_chat_id = await cls.get_ticket_anchor_chat_id_async(db, ticket_id)
            for item in result:
                # 无锚点 null（前端不显示标识）；有锚点时按成员所在群判断
                item["inAnchorChat"] = None if not anchor_chat_id else anchor_chat_id in item["chats"]
        return result

    @classmethod
    async def get_ticket_anchor_chat_id_async(cls, db: AsyncSession, ticket_id: int) -> str:
        """
        解析工单最新群消息锚点所在的群 chat_id（搜索接口"是否在本群"标识的口径来源）。

        与出站话题回帖取锚点同源：均为最新一条锚点（create_time 倒序），
        保证"标了在本群"就一定回帖得到。

        :param db: 异步数据库会话。
        :param ticket_id: 工单 ID。
        :return: 锚点群 chat_id；无锚点返回空字符串。
        """
        from modules.ticket.dao.ticket_group_push_anchor_dao import TicketGroupPushAnchorDao

        anchors = await TicketGroupPushAnchorDao.list_anchors_by_ticket_id_async(db, ticket_id, limit=1)
        # DAO 按 create_time 升序取最近 limit 条，最后一条即最新锚点
        if not anchors:
            return ""
        return str(anchors[-1].chat_id or "").strip()

    @classmethod
    def replace_text_mentions_with_at_tags(cls, content: str, members: list[dict[str, Any]]) -> tuple[str, list[str]]:
        """
        将文本中的 @显示名 占位替换为飞书 at 标签（纯字符串工具，同步/异步链路共用）。

        实现过程：
        1. members 为候选成员（{"openId", "name"}），按**姓名长度降序**逐个替换，
           保证"Michael Lo"这类含空格的人名先于其前缀（如"Michael"）被匹配，
           也避免某成员姓名是另一成员姓名的前缀时短名抢先替换；
        2. 每个占位只替换一次（replace 计数 1），同一人多次 @ 时后续占位同样逐次替换；
        3. 替换不到的占位保持原样（由调用方决定是否提示），at 标签内嵌显示名。

        :param content: 原始文本（含 @显示名 占位）。
        :param members: 候选成员列表，元素形如 {"openId": "ou_xxx", "name": "显示名"}。
        :return: (替换后的文本, 成功替换的 open_id 列表，按替换顺序去重)。
        """
        text = str(content or "")
        replaced: list[str] = []
        for member in sorted(members, key=lambda m: len(str(m.get("name") or "")), reverse=True):
            open_id = str(member.get("openId") or "").strip()
            display_name = str(member.get("name") or "").strip()
            if not open_id or not display_name:
                continue
            placeholder = f"@{display_name}"
            at_tag = f'<at user_id="{open_id}">{display_name}</at>'
            if placeholder in text:
                text = text.replace(placeholder, at_tag)
                if open_id not in replaced:
                    replaced.append(open_id)
        return text, replaced

    # 文本消息 at 标签的字符串形态（replace_text_mentions_with_at_tags 的产物格式）
    AT_TAG_STRING_PATTERN = re.compile(r'<at user_id="(?P<open_id>[^"]+)">(?P<name>.*?)</at>')

    @classmethod
    def build_post_text_elements(cls, content: str) -> list[dict[str, Any]]:
        """
        将含 <at> 标签的文本拆分为 post 富文本元素序列（纯函数，供图文混排回帖使用）。

        实现过程：post 消息不支持文本中的 <at user_id="..."> 标签写法，必须使用
        {"tag":"at"} 元素表达真实 @。本函数以 replace_text_mentions_with_at_tags
        的产物（或操作人前缀拼接的同格式 at 标签）为唯一匹配来源，按标签位置把
        文本切分为 text/at 元素序列，未匹配的占位与普通文本保持原样。

        :param content: 文本内容，可含零个或多个 <at user_id="ou_xxx">显示名</at> 标签。
        :return: 元素列表，text 元素 {"tag":"text","text":...}，at 元素 {"tag":"at","user_id":...}。
        """
        text = str(content or "")
        if not text:
            return []
        elements: list[dict[str, Any]] = []
        cursor = 0
        for match in cls.AT_TAG_STRING_PATTERN.finditer(text):
            if match.start() > cursor:
                elements.append({"tag": "text", "text": text[cursor : match.start()]})
            open_id = str(match.group("open_id") or "").strip()
            if open_id:
                elements.append({"tag": "at", "user_id": open_id})
            cursor = match.end()
        if cursor < len(text):
            elements.append({"tag": "text", "text": text[cursor:]})
        # 剔除空文本元素（at 标签相邻拼接时可能产生），保留全部 at 元素
        return [item for item in elements if item.get("tag") != "text" or str(item.get("text") or "")]

    @classmethod
    def extract_mention_names(cls, content: str) -> list[str]:
        """
        从文本中提取 @姓名 占位候选（纯函数）。

        候选规则：@ 后取"非边界字符段（内部空格允许，空格两侧必须有字符）"，
        边界为空白开头/结尾、常用中英文标点；因此 @Michael Lo 整名参与匹配，
        而 "@Michael Lo，谢谢" 在中文逗号处截断。
        :param content: 文本内容。
        :return: 去重后的候选姓名列表，按长度降序（长名优先，防短名前缀抢先）。
        """
        text = str(content or "")
        # 片段主体：连续非边界字符；内部空格仅在"空格两侧均为英文字母"时允许且最多一个
        # （匹配英文名 "Michael Lo" 两段形态；中文名后接普通文本的空格不并入候选，
        #  如 "@熊杰 关注" 只取 "熊杰"、"@唐雯雯A1 ok" 不会误吞 "ok"）
        body = r"[^\s@，,。；;：:！!？?、\[\]()（）【】\"'”’]+"
        gap = r"(?<=[A-Za-z]) (?=[A-Za-z])"
        spaced = body + rf"(?:{gap}{body})?"
        candidates = re.findall(rf"@({spaced})", text)
        return sorted({c.strip() for c in candidates if c.strip()}, key=len, reverse=True)

    @classmethod
    def match_members_for_names(cls, rows: list, candidate: str) -> dict[str, Any] | None:
        """
        在群成员查询结果中为候选姓名选出成员（纯函数）。

        精确同名优先；否则取姓名以候选开头的成员（容错截断名）。
        :param rows: TicketFeishuGroupMember 实体列表。
        :param candidate: 候选姓名。
        :return: {"openId", "name"}；无匹配返回 None。
        """
        exact = next((row for row in rows if row.name.strip() == candidate), None)
        prefix = next(
            (row for row in rows if row.name.strip().startswith(candidate) and row.name.strip() != candidate),
            None,
        )
        row = exact or prefix
        if not row:
            return None
        return {"openId": row.open_id, "name": row.name}

    @classmethod
    async def send_group_message_async(
        cls,
        db: AsyncSession,
        *,
        chat_ids: list[str],
        content: str,
        mentions: list[dict[str, Any]] | None = None,
        operator: str = "system",
    ) -> dict[str, Any]:
        """
        工单群手动发消息（自由文本 + @ 人）。

        实现过程：
        1. 将正文中的 @显示名 占位按 mentions 顺序替换为飞书 at 标签
           （<at user_id="ou_xxx"></at>，标签自带显示名，与群推送链路格式一致）；
        2. 未在正文中出现的 mention 追加到正文末尾（保证用户选择即生效）；
        3. 复用 TicketSyncNotifyService 的应用身份文本消息发送链路发到目标群。

        :param db: 异步数据库会话（用于读取飞书凭证配置）。
        :param chat_ids: 目标群chat_id列表。
        :param content: 消息正文（含 @显示名 占位）。
        :param mentions: 被@成员列表，元素形如 {"openId": "ou_xxx", "name": "张三"}。
        :param operator: 操作人（日志用）。
        :return: 发送结果摘要（成功群数与明细）。
        """
        config = await TicketSyncConfigService.load_sync_config(db)
        app_id, app_secret = cls.resolve_feishu_auth(config)

        message_text = str(content or "").strip()
        normalized_mentions = [
            {"openId": str(item.get("openId") or "").strip(), "name": str(item.get("name") or "").strip()}
            for item in (mentions or [])
            if str(item.get("openId") or "").strip()
        ]
        # 按正文占位顺序替换 @显示名 → at 标签（长名优先，含空格英文名不被短名前缀抢先）
        replaced_open_ids: list[str] = []
        message_text, replaced_open_ids = cls.replace_text_mentions_with_at_tags(message_text, normalized_mentions)
        # 未在正文中出现的 mention 追加到末尾，保证选择即生效
        appended_open_ids = [m["openId"] for m in normalized_mentions if m["openId"] not in replaced_open_ids]
        if appended_open_ids:
            appended_tags = " ".join(
                f'<at user_id="{m["openId"]}">{m["name"] or m["openId"]}</at>'
                for m in normalized_mentions
                if m["openId"] in appended_open_ids
            )
            message_text = f"{message_text}\n{appended_tags}" if message_text else appended_tags

        if "<at user_id=" not in message_text:
            logger.warning(f"工单群手动发消息未包含任何@标记: chats={chat_ids}, operator={operator}")

        details = await TicketSyncNotifyService._send_feishu_text_messages_with_details_async(
            app_id=app_id,
            app_secret=app_secret,
            receive_id_type="chat_id",
            receive_ids=chat_ids,
            content=message_text,
        )
        result = {
            "chatCount": len(chat_ids),
            "successCount": len(details),
            "details": details,
            "mentionOpenIds": replaced_open_ids + appended_open_ids,
            "operator": operator,
        }
        logger.info(
            f"工单群手动发消息完成: chats={chat_ids}, success={len(details)}/{len(chat_ids)}, "
            f"mentions={len(replaced_open_ids) + len(appended_open_ids)}, operator={operator}"
        )
        return result

    @classmethod
    async def get_sync_status_async(cls, db: AsyncSession) -> dict[str, Any]:
        """
        查询群成员缓存状态（配置页展示用）：各群成员数与最近同步时间。

        :param db: 异步数据库会话。
        :return: {"chats": [{"chatId", "memberCount", "lastSyncTime"}], "totalMembers"}
        """
        from sqlalchemy import func, select

        stmt = select(
            TicketFeishuGroupMember.chat_id,
            func.count(TicketFeishuGroupMember.id),
            func.max(TicketFeishuGroupMember.sync_time),
        ).group_by(TicketFeishuGroupMember.chat_id)
        chats = []
        total = 0
        for chat_id, count, last_sync in (await db.execute(stmt)).all():
            total += int(count or 0)
            chats.append(
                {
                    "chatId": str(chat_id or ""),
                    "memberCount": int(count or 0),
                    "lastSyncTime": last_sync.strftime("%Y-%m-%d %H:%M:%S") if last_sync else "",
                }
            )
        return {"chats": chats, "totalMembers": total}
