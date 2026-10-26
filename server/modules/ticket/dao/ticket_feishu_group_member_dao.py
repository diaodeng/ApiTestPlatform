from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_feishu_group_member_do import TicketFeishuGroupMember


class TicketFeishuGroupMemberDao:
    """
    工单飞书群成员本地缓存数据访问层，只做群成员缓存的查询与持久化。
    写入由群成员同步服务全量覆盖驱动；查询供 @ 人下拉（姓名/拼音/邮箱模糊）等链路使用。
    """

    @classmethod
    def list_chat_ids(cls, db: Session) -> list[str]:
        """
        查询已同步过的群 chat_id 去重列表（同步版）。
        :param db: 数据库会话。
        :return: chat_id 列表。
        """
        rows = db.query(TicketFeishuGroupMember.chat_id).distinct().all()
        return [str(row[0]) for row in rows if str(row[0] or "").strip()]

    @classmethod
    async def list_chat_ids_async(cls, db: AsyncSession) -> list[str]:
        """查询已同步过的群 chat_id 去重列表（异步主方法，语义与同步版一致）。"""
        stmt = select(TicketFeishuGroupMember.chat_id).distinct()
        rows = (await db.execute(stmt)).all()
        return [str(row[0]) for row in rows if str(row[0] or "").strip()]

    @classmethod
    def delete_by_chat_id(cls, db: Session, chat_id: str) -> int:
        """
        删除指定群的全部成员缓存（同步版），供全量覆盖刷新前清空。
        :param db: 数据库会话。
        :param chat_id: 飞书群chat_id。
        :return: 删除条数。
        """
        result = db.execute(delete(TicketFeishuGroupMember).where(TicketFeishuGroupMember.chat_id == chat_id))
        return int(result.rowcount or 0)

    @classmethod
    async def delete_by_chat_id_async(cls, db: AsyncSession, chat_id: str) -> int:
        """删除指定群的全部成员缓存（异步主方法，语义与同步版一致）。"""
        result = await db.execute(delete(TicketFeishuGroupMember).where(TicketFeishuGroupMember.chat_id == chat_id))
        return int(result.rowcount or 0)

    @classmethod
    def batch_insert(cls, db: Session, rows: list[dict]) -> int:
        """
        批量写入群成员缓存（同步版），由调用方事务边界统一提交。
        :param db: 数据库会话。
        :param rows: 成员字段字典列表（键与实体列名一致）。
        :return: 写入条数。
        """
        if not rows:
            return 0
        now = datetime.now()
        for item in rows:
            db.add(
                TicketFeishuGroupMember(
                    chat_id=str(item.get("chat_id") or ""),
                    open_id=str(item.get("open_id") or ""),
                    name=str(item.get("name") or ""),
                    email=str(item.get("email") or ""),
                    name_pinyin_full=str(item.get("name_pinyin_full") or ""),
                    name_pinyin_initial=str(item.get("name_pinyin_initial") or ""),
                    member_id_type=str(item.get("member_id_type") or "open_id"),
                    sys_user_id=item.get("sys_user_id"),
                    sync_time=item.get("sync_time") or now,
                    create_time=now,
                )
            )
        return len(rows)

    @classmethod
    async def batch_insert_async(cls, db: AsyncSession, rows: list[dict]) -> int:
        """批量写入群成员缓存（异步主方法，语义与同步版一致），由调用方统一提交。"""
        if not rows:
            return 0
        now = datetime.now()
        for item in rows:
            db.add(
                TicketFeishuGroupMember(
                    chat_id=str(item.get("chat_id") or ""),
                    open_id=str(item.get("open_id") or ""),
                    name=str(item.get("name") or ""),
                    email=str(item.get("email") or ""),
                    name_pinyin_full=str(item.get("name_pinyin_full") or ""),
                    name_pinyin_initial=str(item.get("name_pinyin_initial") or ""),
                    member_id_type=str(item.get("member_id_type") or "open_id"),
                    sys_user_id=item.get("sys_user_id"),
                    sync_time=item.get("sync_time") or now,
                    create_time=now,
                )
            )
        return len(rows)

    @classmethod
    def search_members(
        cls,
        db: Session,
        chat_ids: list[str] | None = None,
        keyword: str = "",
        limit: int = 20,
    ) -> list[TicketFeishuGroupMember]:
        """
        按关键字模糊查询群成员（同步版）。

        匹配口径（命中任一即可）：姓名 LIKE、邮箱 LIKE、拼音全拼前缀 LIKE、拼音首字母前缀 LIKE。
        拼音用前缀匹配（如 xj→xiongjie 首字母、xiong→全拼），姓名/邮箱用包含匹配。

        :param db: 数据库会话。
        :param chat_ids: 限定群列表，为空表示全部已同步群。
        :param keyword: 搜索关键字（姓名/邮箱/拼音/首字母）。
        :param limit: 返回条数上限。
        :return: 成员实体列表。
        """
        normalized = str(keyword or "").strip().lower()
        stmt = select(TicketFeishuGroupMember)
        if chat_ids:
            stmt = stmt.where(TicketFeishuGroupMember.chat_id.in_(chat_ids))
        if normalized:
            like_pattern = f"%{normalized}%"
            prefix_pattern = f"{normalized}%"
            stmt = stmt.where(
                or_(
                    TicketFeishuGroupMember.name.like(like_pattern),
                    TicketFeishuGroupMember.email.like(like_pattern),
                    TicketFeishuGroupMember.name_pinyin_full.like(prefix_pattern),
                    TicketFeishuGroupMember.name_pinyin_initial.like(prefix_pattern),
                )
            )
        stmt = stmt.order_by(TicketFeishuGroupMember.name.asc()).limit(max(1, min(int(limit or 20), 100)))
        return list(db.execute(stmt).scalars().all())

    @classmethod
    async def search_members_async(
        cls,
        db: AsyncSession,
        chat_ids: list[str] | None = None,
        keyword: str = "",
        limit: int = 20,
    ) -> list[TicketFeishuGroupMember]:
        """按关键字模糊查询群成员（异步主方法，语义与同步版一致）。"""
        normalized = str(keyword or "").strip().lower()
        stmt = select(TicketFeishuGroupMember)
        if chat_ids:
            stmt = stmt.where(TicketFeishuGroupMember.chat_id.in_(chat_ids))
        if normalized:
            like_pattern = f"%{normalized}%"
            prefix_pattern = f"{normalized}%"
            stmt = stmt.where(
                or_(
                    TicketFeishuGroupMember.name.like(like_pattern),
                    TicketFeishuGroupMember.email.like(like_pattern),
                    TicketFeishuGroupMember.name_pinyin_full.like(prefix_pattern),
                    TicketFeishuGroupMember.name_pinyin_initial.like(prefix_pattern),
                )
            )
        stmt = stmt.order_by(TicketFeishuGroupMember.name.asc()).limit(max(1, min(int(limit or 20), 100)))
        rows = (await db.execute(stmt)).scalars().all()
        return list(rows)

    @classmethod
    def get_member_by_open_id(cls, db: Session, chat_id: str, open_id: str) -> TicketFeishuGroupMember | None:
        """
        按群+open_id 查询成员缓存（同步版）。
        :param db: 数据库会话。
        :param chat_id: 飞书群chat_id。
        :param open_id: 飞书成员open_id。
        :return: 成员实体或 None。
        """
        stmt = select(TicketFeishuGroupMember).where(
            TicketFeishuGroupMember.chat_id == chat_id,
            TicketFeishuGroupMember.open_id == open_id,
        )
        return db.execute(stmt).scalars().first()

    @classmethod
    async def get_member_by_open_id_async(
        cls, db: AsyncSession, chat_id: str, open_id: str
    ) -> TicketFeishuGroupMember | None:
        """按群+open_id 查询成员缓存（异步主方法，语义与同步版一致）。"""
        stmt = select(TicketFeishuGroupMember).where(
            TicketFeishuGroupMember.chat_id == chat_id,
            TicketFeishuGroupMember.open_id == open_id,
        )
        return (await db.execute(stmt)).scalars().first()
