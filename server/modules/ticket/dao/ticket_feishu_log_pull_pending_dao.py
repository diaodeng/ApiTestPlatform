"""飞书拉日志申请的数据访问。"""

from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from module_admin.entity.do.menu_do import SysMenu
from module_admin.entity.do.role_do import SysRole, SysRoleMenu
from module_admin.entity.do.user_auth_do import SysUserAuth
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_admin.entity.vo.user_auth_vo import OAUTH_PROVIDER_FEISHU
from modules.ticket.entity.do.ticket_feishu_log_pull_pending_do import TicketFeishuLogPullPending as Pending
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord, TicketLogPullStoreConfig
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel


class TicketFeishuLogPullPendingDao:
    """按消息去重，按原卡片、原群、本人和有效期原子领取申请。"""

    @staticmethod
    def authorized_user(db: Session, open_id: str) -> SysUser | None:
        """沿用平台飞书绑定、有效用户、角色和菜单授权，管理员角色拥有全部权限。"""
        return db.scalar(
            select(SysUser)
            .join(SysUserAuth, SysUserAuth.user_id == SysUser.user_id)
            .join(SysUserRole, SysUserRole.user_id == SysUser.user_id)
            .join(SysRole, SysRole.role_id == SysUserRole.role_id)
            .outerjoin(SysRoleMenu, SysRoleMenu.role_id == SysRole.role_id)
            .outerjoin(SysMenu, SysMenu.menu_id == SysRoleMenu.menu_id)
            .where(
                SysUserAuth.auth_type == OAUTH_PROVIDER_FEISHU,
                SysUserAuth.open_id == open_id,
                SysUser.status == 0,
                SysUser.del_flag == 0,
                SysRole.status == 0,
                SysRole.del_flag == 0,
                or_(SysRole.role_id == 1, (SysMenu.status == 0) & SysMenu.perms.in_(["ticket:logpull:add", "*:*:*"])),
            )
            .limit(1)
        )

    @staticmethod
    def stores(db: Session, group: str, vendor: str, code: str, by_org: bool) -> list[TicketLogPullStoreConfig]:
        """严格按单列查询，禁止 SAP 未命中后回退或透传原值。"""
        store = TicketLogPullStoreConfig
        column = store.org_no if by_org else store.sap_org_no
        return list(
            db.scalars(select(store).where(store.environment == group, store.vender_no == vendor, column == code))
        )

    @staticmethod
    def has_active(db: Session, payload: TicketLogPullCreateModel, statuses: set[str]) -> bool:
        """按真实目标及日期、截取区间检查运行中任务，包含独立拉取。"""
        record = TicketLogPullRecord
        rows = db.scalars(
            select(record.command_content).where(
                record.ticket_id == payload.ticket_id,
                record.status.in_(statuses),
                record.environment == payload.environment,
                record.vendor_id == payload.vendor_id,
                record.store_id == payload.store_id,
                record.pos_no == payload.pos_no,
                record.command_data_type == 1,
                record.log_begin_time == payload.log_begin_time,
                record.log_end_time == payload.log_end_time,
            )
        )
        return any(
            isinstance(row, dict) and row.get("modifyTime") == str(payload.modify_time) and not row.get("path")
            for row in rows
        )

    @staticmethod
    def by_message(db: Session, message_id: str) -> Pending | None:
        """重放消息直接复用去重结果。"""
        return db.scalar(select(Pending).where(Pending.message_id == message_id))

    @staticmethod
    def insert(db: Session, pending: Pending) -> None:
        """写入申请并取回雪花主键。"""
        db.add(pending)
        db.flush()

    @staticmethod
    def bind_card(db: Session, pending_id: int, card_id: str) -> None:
        """仅发卡成功的申请可进入回调，发送失败则关闭申请。"""
        db.execute(
            update(Pending)
            .where(Pending.id == pending_id, Pending.status == "pending")
            .values(card_id=card_id or None, status="pending" if card_id else "failed")
        )

    @staticmethod
    def claim(db: Session, pending_id: int, chat: str, operator: str, card: str, status: str) -> Pending | None:
        """并发点击只允许一个请求从待确认状态迁出，过期或转发卡片无法领取。"""
        result = db.execute(
            update(Pending)
            .where(
                Pending.id == pending_id,
                Pending.chat_id == chat,
                Pending.operator_open_id == operator,
                Pending.card_id == card,
                Pending.status == "pending",
                Pending.expire_time > datetime.now(),
            )
            .values(status=status)
        )
        return db.get(Pending, pending_id) if result.rowcount == 1 else None
