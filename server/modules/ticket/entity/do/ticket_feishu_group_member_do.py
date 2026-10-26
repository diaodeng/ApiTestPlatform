from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from utils.snowflake import snowIdWorker


class TicketFeishuGroupMember(Base):
    """
    工单飞书群成员本地缓存表。

    定时从飞书 im/v1/chats/{chat_id}/members 拉取配置群的成员（姓名+open_id），
    并逐个调 contact/v3/users/{open_id} 补齐邮箱，全量覆盖落库。
    用途：工单手动发消息输入框 @ 人的本地联系人下拉（按姓名/拼音/邮箱模糊查询）、
    圈人等需要 open_id 的链路直接查本地表，避免每次实时调飞书换算。

    姓名拼音列（name_pinyin_full / name_pinyin_initial）在同步写入时由 util 计算好，
    查询时用 LIKE 直接匹配，避免查询侧实时计算拼音。
    sys_user_id 为软关联（按邮箱匹配 sys_user 得到），匹配不上的成员留空，不自动建账号。
    """

    __tablename__ = "ticket_feishu_group_member"
    __table_args__ = (
        UniqueConstraint("chat_id", "open_id", name="uk_ticket_feishu_group_member_chat_open_id"),
        Index("idx_ticket_feishu_group_member_chat", "chat_id"),
        Index("idx_ticket_feishu_group_member_name", "name"),
        Index("idx_ticket_feishu_group_member_email", "email"),
        Index("idx_ticket_feishu_group_member_pinyin_full", "name_pinyin_full"),
        Index("idx_ticket_feishu_group_member_pinyin_initial", "name_pinyin_initial"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, nullable=False, unique=True, default=snowIdWorker.get_id, comment="成员ID"
    )
    chat_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="飞书群chat_id")
    open_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="飞书成员open_id")
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="", comment="飞书成员姓名")
    email: Mapped[str] = mapped_column(String(128), nullable=False, default="", comment="飞书成员邮箱（详情接口补齐）")
    name_pinyin_full: Mapped[str] = mapped_column(
        String(256), nullable=False, default="", comment="姓名拼音全拼（小写无分隔，如 xiongjie）"
    )
    name_pinyin_initial: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="姓名拼音首字母（小写，如 xj）"
    )
    member_id_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open_id", comment="成员ID类型（open_id/user_id/union_id）"
    )
    sys_user_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, default=None, comment="软关联的本系统用户ID（按邮箱匹配 sys_user，匹配不上为空）"
    )
    sync_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="最近同步时间")
    create_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="写入时间")
