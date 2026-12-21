"""
工单人员池负载均衡选人服务（ticketAssignments 槽位池形态）。

职责：池形态人员槽位（{"mode":"pool",...}）命中规则时的动态选人——按池内成员
当前待处理（非终态）工单数分层随机分配，支持单人在手上限（cap）与兜底人。

选人算法（用户拍板 2026-12-09）：
1. 实时统计池内每人符合客户工单状态清单的在手量；
2. 配了 cap（>0）时先剔除已达上限者；
3. 分层随机：优先 count<lowThreshold → 次选 count<highThreshold → 兜底全剩余者随机；
4. 剩余为空（cap 剔除光）走 fallback 兜底人（静态槽位解析）；未配兜底则本槽位无结果。

边界口径：
- 无锁：两单并发同步可能统计到相同负载分给同一人（工单量级下无实际影响，用户拍板接受）；
- 只在派单瞬间算一次负载，已分配单不重新洗牌（用户拍板）；
- 池成员必须为系统人员库用户（外部邮箱人无法按 id 计数）。
- 本服务只做纯算法与计数查询编排，不做人员解析（沿用
  TicketSyncFieldMappingService.resolve_ticket_assignment_person 的静态解析）。
"""
import random
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.service.sync.ticket_assignment_identity_service import TicketAssignmentIdentityService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


class TicketAssignmentPoolService:
    """人员池负载均衡选人：统计在手负载 → cap 剔除 → 分层随机 → 兜底人。"""

    # 客户状态按原文匹配，旧池的内部状态码不能用于客户状态筛选。
    DEFAULT_CUSTOMER_STATUSES = ("New", "Open", "Assigned", "In Progress", "Work in Progress", "On Hold")

    @classmethod
    def pick_from_pool(
        cls,
        db: Session,
        *,
        pool: dict[str, Any],
    ) -> dict[str, Any] | None:
        """
        从池形态槽位选出一个人（负载均衡主入口）。

        实现过程：
        1. 池成员为空时尝试兜底人；
        2. 按客户工单状态统计每人在手量，清单为空时使用默认客户状态；
        3. cap>0 时剔除 count>=cap 者；剩余为空走 fallback 兜底人（解析沿用静态槽位）；
        4. 分层随机选人：low 层 → high 层 → 全剩余；每层内随机打散避免固定顺序偏向。

        :param db: 同步数据库会话。
        :param pool: 归一化后的池配置（members/strategy/lowThreshold/highThreshold/cap/customerStatuses/fallback）。
        :return: {"userId","name","email","source"}；池空且无兜底返回 None。
        """
        members = [SyncUtil.safe_int(item) or 0 for item in (pool.get("members") or [])]
        members = [item for item in members if item > 0]
        if not members:
            return cls._resolve_fallback(db, pool)

        statuses = pool.get("customerStatuses") or list(cls.DEFAULT_CUSTOMER_STATUSES)
        counts = TicketDao.count_pending_by_assignees(
            db,
            assignee_ids=members,
            customer_statuses=statuses,
        )
        # 未出现在统计结果中的成员计 0（无在手单）
        loads = {member: counts.get(member, 0) for member in members}

        logger.info(f"人员池按客户工单状态统计: customerStatuses={statuses}, loads={loads}")
        # cap 剔除：达上限者退出本轮选人
        cap = SyncUtil.safe_int(pool.get("cap")) or 0
        candidates = members
        if cap > 0:
            candidates = [member for member in members if loads.get(member, 0) < cap]
            if not candidates:
                fallback = cls._resolve_fallback(db, pool)
                logger.info(
                    f"人员池全员达待处理上限(cap={cap})走兜底人: "
                    f"loads={loads}, fallback={fallback.get('name') if fallback else '-'}"
                )
                return fallback

        picked = cls._pick_by_tiers(db, candidates, loads, pool)
        if picked is None:
            return cls._resolve_fallback(db, pool)
        return picked

    @classmethod
    def _pick_by_tiers(
        cls,
        db: Session,
        candidates: list[int],
        loads: dict[int, int],
        pool: dict[str, Any],
    ) -> dict[str, Any] | None:
        """
        分层随机选人：low 层 → high 层 → 全剩余，命中层内随机取一。

        :param db: 同步数据库会话。
        :param candidates: cap 剔除后的候选成员 ID 列表。
        :param loads: {成员ID: 待处理数}。
        :param pool: 池配置。
        :return: 选中成员的人员信息（查系统人员库）；无可选成员返回 None。
        """
        low = SyncUtil.safe_int(pool.get("lowThreshold")) or 0
        high = SyncUtil.safe_int(pool.get("highThreshold")) or 0
        tiers: list[list[int]] = []
        # 第一层：在手数低于低阈值（空闲层，优先）
        if low > 0:
            tiers.append([m for m in candidates if loads.get(m, 0) < low])
        # 第二层：在手数低于高阈值（次优先）
        if high > 0:
            tiers.append([m for m in candidates if loads.get(m, 0) < high])
        # 最后一层：全部剩余候选（随机分摊）
        tiers.append(list(candidates))
        for tier in tiers:
            if tier:
                chosen = random.choice(tier)
                logger.info(
                    f"人员池负载均衡选人: chosen={chosen}, load={loads.get(chosen, 0)}, "
                    f"tier={tier}, allLoads={loads}, low={low}, high={high}, cap={pool.get('cap') or 0}"
                )
                return cls._load_user(db, chosen)
        return None

    @classmethod
    def _resolve_fallback(cls, db: Session, pool: dict[str, Any]) -> dict[str, Any] | None:
        """
        解析兜底人（静态槽位结构，沿用既有解析：userId 优先、邮箱反查人员库）。

        :param db: 同步数据库会话。
        :param pool: 池配置。
        :return: 兜底人信息；未配置或解析失败返回 None。
        """
        fallback = pool.get("fallback") if isinstance(pool.get("fallback"), dict) else {}
        if not fallback.get("userId") and not fallback.get("email"):
            return None
        return TicketAssignmentIdentityService.resolve_person(db, fallback)

    @classmethod
    def _load_user(cls, db: Session, user_id: int) -> dict[str, Any] | None:
        """
        按用户 ID 查系统人员库返回人员信息（池成员必须为系统用户）。

        :param db: 同步数据库会话。
        :param user_id: 用户 ID。
        :return: {"userId","name","email","source"}；用户不存在/停用返回 None。
        """
        from module_admin.entity.do.user_do import SysUser

        user = (
            db.query(SysUser)
            .filter(
                SysUser.user_id == user_id,
                SysUser.status == "0",
                SysUser.del_flag == "0",
            )
            .first()
        )
        if not user:
            logger.warning(f"人员池选人引用的用户不存在或已停用: userId={user_id}")
            return None
        return {
            "userId": user.user_id,
            "name": user.nick_name or user.user_name,
            "email": str(user.email or "").strip(),
            "source": "pool_least_pending",
        }
