from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent
from modules.ticket.enums.ticket_enums import TicketEventType
from utils.log_util import logger

# 批量操作单次上限：防止误操作一次性排除过大范围；事故类大范围场景建议结合
# 列表筛选条件分批操作，或由管理员通过「按筛选条件排除」能力分次执行。
MAX_BATCH_SIZE = 5000

# 排除/恢复事件的 event_data 中原因字段长度上限，避免事件表被超长文本撑爆。
REASON_MAX_LENGTH = 500


class TicketStatisticsExcludeService:
    """
    工单统计排除服务。

    负责把指定工单标记为「统计排除」或恢复为「统计计入」：
    - 排除后的工单仍在工单列表正常展示和流转，仅从所有统计链路（实时、快照、自定义指标）剔除；
    - 与软删除语义不同：软删除是数据删除（del_flag=2），统计排除只是口径调整；
    - 每次操作写 TICKET_UPDATED 事件，事件数据带 action=statistics_excluded/statistics_included，
      便于审计追溯。
    """

    @classmethod
    async def set_statistics_excluded(
        cls,
        query_db: AsyncSession,
        ticket_ids: list[int],
        excluded: bool,
        current_user: CurrentUserModel,
        reason: str | None = None,
    ) -> dict:
        """
        批量设置工单统计排除标记。

        实现过程：
        1. 校验 ID 列表规模与去重；
        2. 查询实际存在的未删除工单，忽略不存在的 ID；
        3. 跳过当前状态已与目标一致的工单，只更新发生变化的行；
        4. 写工单事件（操作前后状态、原因、操作人）；
        5. 提交事务并返回操作摘要。

        :param query_db: 异步数据库会话。
        :param ticket_ids: 工单ID列表（BIGINT，前端必须以字符串传递）。
        :param excluded: true=统计排除，false=恢复统计。
        :param current_user: 当前登录用户（接口层已做 ticket:statistics:exclude 权限校验）。
        :param reason: 操作原因，写入事件数据供审计。
        :return: 操作摘要（requested/updated/skipped/missing/changed 列表）。
        """
        # 1. 归一化 ID：去重、去空，校验批量上限
        normalized_ids = cls._normalize_ticket_ids(ticket_ids)
        if not normalized_ids:
            return {"isSuccess": False, "message": "未提供有效的工单ID"}
        if len(normalized_ids) > MAX_BATCH_SIZE:
            return {
                "isSuccess": False,
                "message": f"单次操作工单数量不能超过 {MAX_BATCH_SIZE}，请分批操作",
            }

        action_text = "统计排除" if excluded else "恢复统计"
        tickets = await TicketDao.get_tickets_by_ids_async(query_db, normalized_ids)
        if not tickets:
            return {"isSuccess": False, "message": "工单不存在或已删除"}

        operator_name = cls._user_name(current_user)
        operator_id = cls._user_id(current_user)
        now = datetime.now()
        changed_ids: list[int] = []
        skipped_ids: list[int] = []
        change_detail: list[dict] = []

        # 2/3. 找出需要真正变更的工单：排除时只处理未排除的，恢复时只处理已排除的
        for ticket in tickets:
            current_flag = bool(ticket.statistics_excluded)
            if current_flag == excluded:
                skipped_ids.append(int(ticket.ticket_id))
                continue
            changed_ids.append(int(ticket.ticket_id))
            change_detail.append(
                {
                    "ticketId": str(ticket.ticket_id),
                    "ticketNo": ticket.ticket_no,
                    "before": current_flag,
                    "after": excluded,
                }
            )

        result = {
            "isSuccess": True,
            "requestedCount": len(normalized_ids),
            "matchedCount": len(tickets),
            "updatedCount": len(changed_ids),
            "skippedCount": len(skipped_ids),
            "missingCount": len(normalized_ids) - len(tickets),
            "changedTickets": change_detail[:50],
            "action": "statistics_excluded" if excluded else "statistics_included",
        }
        if not changed_ids:
            result["message"] = f"所选工单均已是{action_text}状态，无需重复操作"
            return result

        # 4. 批量更新标记字段
        update_data = {
            "statistics_excluded": excluded,
            "statistics_excluded_at": now if excluded else None,
            "statistics_excluded_by": operator_name if excluded else "",
            "update_by": operator_name,
            "update_time": now,
        }
        await TicketDao.update_tickets_by_ids(query_db, changed_ids, update_data)

        # 5. 逐张写事件（事件表按 ticket_id 索引，逐张写入便于时间线展示）
        clean_reason = cls._clean_reason(reason)
        for ticket in tickets:
            if int(ticket.ticket_id) not in set(changed_ids):
                continue
            event_data = {
                "action": "statistics_excluded" if excluded else "statistics_included",
                "reason": clean_reason,
                "ticketIds": [str(ticket.ticket_id)],
            }
            if excluded:
                event_data["excludedAt"] = now.isoformat(timespec="seconds")
            query_db.add(
                TicketEvent(
                    ticket_id=int(ticket.ticket_id),
                    event_type=TicketEventType.TICKET_UPDATED.value,
                    operator_id=operator_id,
                    operator_name=operator_name,
                    content=f"管理员{action_text}（不再参与统计）" if excluded else "管理员恢复统计",
                    event_data=event_data,
                )
            )
        await query_db.commit()
        logger.info(
            f"工单统计排除操作完成 | action={result['action']}, updated={len(changed_ids)}, "
            f"skipped={len(skipped_ids)}, missing={result['missingCount']}, operator={operator_name}"
        )
        result["message"] = f"{action_text}成功：{len(changed_ids)} 张"
        return result

    @classmethod
    async def list_excluded_tickets(
        cls,
        query_db: AsyncSession,
        *,
        begin_time: datetime | None = None,
        end_time: datetime | None = None,
        page_num: int = 1,
        page_size: int = 50,
    ) -> dict:
        """
        分页查询被统计排除的工单列表，供统计页「已排除工单」弹窗展示。

        :param query_db: 异步数据库会话。
        :param begin_time: 提交开始时间。
        :param end_time: 提交结束时间。
        :param page_num: 页码，从 1 开始。
        :param page_size: 每页数量。
        :return: 分页结果（rows/total）。
        """
        # 排除状态以工单主表 statistics_excluded 字段为事实源，
        # 事件表仅作审计留痕，这里直接查主表避免事件聚合的复杂性。
        filters = [Ticket.statistics_excluded.is_(True), Ticket.del_flag == "0"]
        if begin_time:
            filters.append(Ticket.submit_time >= begin_time)
        if end_time:
            filters.append(Ticket.submit_time <= end_time)
        page_num = max(int(page_num or 1), 1)
        page_size = min(max(int(page_size or 50), 1), 200)
        total = (
            await query_db.execute(select(func.count(Ticket.ticket_id)).where(*filters))
        ).scalar() or 0
        rows = (
            (
                await query_db.execute(
                    select(Ticket)
                    .where(*filters)
                    .order_by(Ticket.statistics_excluded_at.desc(), Ticket.ticket_id.desc())
                    .offset((page_num - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return {
            "rows": [
                {
                    "ticket_id": str(ticket.ticket_id),
                    "ticket_no": ticket.ticket_no,
                    "title": ticket.title,
                    "module_name": ticket.module_name,
                    "status": ticket.status,
                    "submit_time": ticket.submit_time.isoformat() if ticket.submit_time else None,
                    "statistics_excluded_at": ticket.statistics_excluded_at.isoformat()
                    if ticket.statistics_excluded_at
                    else None,
                    "statistics_excluded_by": ticket.statistics_excluded_by or "",
                }
                for ticket in rows
            ],
            "total": total,
            "page_num": page_num,
            "page_size": page_size,
        }

    @staticmethod
    def _normalize_ticket_ids(ticket_ids: list) -> list[int]:
        """
        归一化工单ID列表：兼容字符串（前端 BIGINT 安全传输）、去重去空。

        :param ticket_ids: 原始ID列表。
        :return: 去重后的整数ID列表。
        """
        result: list[int] = []
        for item in ticket_ids or []:
            try:
                parsed = int(str(item).strip())
            except (TypeError, ValueError):
                continue
            if parsed and parsed not in result:
                result.append(parsed)
        return result

    @staticmethod
    def _clean_reason(reason: str | None) -> str:
        """
        清洗操作原因文本：去空白并限制长度。
        :param reason: 原始原因。
        :return: 清洗后的原因。
        """
        return str(reason or "").strip()[:REASON_MAX_LENGTH]

    @staticmethod
    def _user_id(current_user: CurrentUserModel) -> int | None:
        """
        从当前用户模型解析操作人ID。
        :param current_user: 当前登录用户。
        :return: 用户ID。
        """
        if current_user and current_user.user:
            return current_user.user.user_id
        return None

    @staticmethod
    def _user_name(current_user: CurrentUserModel) -> str:
        """
        从当前用户模型解析操作人名称。
        :param current_user: 当前登录用户。
        :return: 用户名。
        """
        if current_user and current_user.user:
            return str(current_user.user.user_name or "")
        return ""
