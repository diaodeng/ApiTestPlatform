from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.entity.vo.common_vo import CrudResponseModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_issue_dao import TicketIssueDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent, TicketIssue, TicketRelation
from modules.ticket.entity.vo.ticket_issue_vo import (
    TicketIssueBatchBindModel,
    TicketIssueBindByTicketNoModel,
    TicketIssueBindModel,
    TicketIssueCreateAndBindModel,
    TicketIssueCreateModel,
    TicketIssueQueryModel,
    TicketIssueSimilarBindModel,
    TicketIssueTicketOptionQueryModel,
    TicketIssueUpdateModel,
    dump_model,
)
from modules.ticket.enums.ticket_enums import TicketEventType
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.core.ticket_version_service import TicketVersionService
from modules.ticket.util.ticket_common_util import user_id, user_name
from utils.common_util import CamelCaseUtil
from utils.snowflake import snowIdWorker


class TicketIssueService:
    """
    问题实例归因服务，负责 Issue 创建、工单绑定、解绑、相似工单确认和影响工单数刷新。
    """

    @classmethod
    async def get_issue_list_services(cls, query_db: AsyncSession, query: TicketIssueQueryModel):
        """
        查询问题实例列表。
        :param query_db: 数据库会话
        :param query: 查询条件
        :return: 分页结果或列表
        """
        return await TicketIssueDao.get_issue_list(query_db, query)

    @classmethod
    async def search_tickets_for_issue(
        cls,
        query_db: AsyncSession,
        query: TicketIssueTicketOptionQueryModel,
    ) -> list[dict[str, Any]]:
        """
        查询问题实例绑定工单选择器候选。
        :param query_db: 数据库会话
        :param query: 工单号/标题搜索条件
        :return: 轻量工单候选列表
        """
        tickets = await TicketIssueDao.search_tickets_for_issue(
            query_db,
            query.keyword,
            project_id=query.project_id,
            module_id=query.module_id,
            limit=query.limit,
            exclude_issue_id=query.exclude_issue_id,
        )
        rows = CamelCaseUtil.transform_result(tickets)
        issue_ids = [row.get("issueId") for row in rows if isinstance(row, dict) and row.get("issueId")]
        issue_map = await TicketIssueDao.list_issue_summary_by_ids(query_db, issue_ids)
        result: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            issue = issue_map.get(row.get("issueId"))
            result.append(
                {
                    "ticketId": row.get("ticketId"),
                    "ticketNo": row.get("ticketNo") or "",
                    "title": row.get("title") or "",
                    "status": row.get("status") or "",
                    "projectId": row.get("projectId"),
                    "projectName": row.get("projectName") or row.get("merchantName") or "",
                    "moduleId": row.get("moduleId"),
                    "moduleName": row.get("moduleName") or "",
                    "currentAssigneeName": row.get("currentAssigneeName") or "",
                    "issueId": row.get("issueId"),
                    "issueNo": getattr(issue, "issue_no", "") if issue else "",
                    "issueTitle": getattr(issue, "title", "") if issue else "",
                }
            )
        return result

    @classmethod
    async def get_issue_detail_services(cls, query_db: AsyncSession, issue_id: int) -> dict[str, Any] | None:
        """
        查询问题实例详情，并附带已绑定工单列表。
        :param query_db: 数据库会话
        :param issue_id: 问题实例ID
        :return: Issue 详情
        """
        issue = await TicketIssueDao.get_issue_by_id(query_db, issue_id)
        if not issue:
            return None
        result = CamelCaseUtil.transform_result(issue)
        result["firstTicketId"] = str(issue.first_ticket_id) if issue.first_ticket_id else None
        first_ticket = await TicketIssueDao.get_ticket_by_id(query_db, issue.first_ticket_id)
        result["firstTicketNo"] = first_ticket.ticket_no if first_ticket else ""
        tickets = await TicketIssueDao.list_tickets_by_issue_id(query_db, issue_id)
        ticket_rows = CamelCaseUtil.transform_result(tickets)
        # 复用工单装饰逻辑：为绑定工单补充 ticketUrl 同步摘要兜底等字段，保证前端外部链接与详情页展示一致。
        for ticket_row in ticket_rows:
            if isinstance(ticket_row, dict):
                TicketService._decorate_ticket_item(ticket_row)
        await TicketVersionService.attach_ticket_version_labels(query_db, ticket_rows)
        result["tickets"] = ticket_rows

        # 补充关系只展示当前 Issue 下工单之间的关系，避免把无关工单混入详情页。
        ticket_map = {row["ticketId"]: row for row in ticket_rows if row.get("ticketId")}
        relations = []
        related_ticket_ids = [row["ticketId"] for row in ticket_rows if row.get("ticketId")]
        for relation in await TicketIssueDao.list_relations_by_ticket_ids(query_db, related_ticket_ids):
            relation_row = CamelCaseUtil.transform_result(relation)
            source_ticket = ticket_map.get(relation_row.get("sourceTicketId")) or {}
            target_ticket = ticket_map.get(relation_row.get("targetTicketId")) or {}
            relation_row["sourceTicketNo"] = source_ticket.get("ticketNo") or "-"
            relation_row["sourceTicketTitle"] = source_ticket.get("title") or "-"
            relation_row["targetTicketNo"] = target_ticket.get("ticketNo") or "-"
            relation_row["targetTicketTitle"] = target_ticket.get("title") or "-"
            relations.append(relation_row)
        result["relations"] = relations
        return result

    @classmethod
    async def create_issue(
        cls,
        query_db: AsyncSession,
        issue_object: TicketIssueCreateModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        手工创建问题实例。
        :param query_db: 数据库会话
        :param issue_object: 创建参数
        :param current_user: 当前用户
        :return: 操作结果
        """
        try:
            issue = await cls.create_issue_entity(query_db, issue_object, current_user)
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="问题实例创建成功",
                result=CamelCaseUtil.transform_result(issue),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def update_issue(
        cls,
        query_db: AsyncSession,
        issue_object: TicketIssueUpdateModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        编辑问题实例基础信息。
        :param query_db: 数据库会话
        :param issue_object: 编辑参数
        :param current_user: 当前用户
        :return: 操作结果
        """
        issue = await TicketIssueDao.get_issue_by_id(query_db, issue_object.issue_id)
        if not issue:
            return CrudResponseModel(is_success=False, message="问题实例不存在")
        try:
            data = dump_model(issue_object)
            data.pop("issue_id", None)
            data.pop("issue_no", None)
            data.pop("first_ticket_id", None)
            data.pop("first_ticket_no", None)
            data.pop("affected_ticket_count", None)
            data["update_by"] = user_name(current_user)
            data["update_time"] = datetime.now()
            await TicketIssueDao.update_issue(query_db, issue.issue_id, data)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="问题实例更新成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def delete_issue(
        cls,
        query_db: AsyncSession,
        issue_id: int,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        删除问题实例（软删除）：清空已绑定工单的主归因并记录事件，实例标记 del_flag。
        用于清理误建的实例；绑定的工单不会删除，只是解除归因。
        :param query_db: 数据库会话
        :param issue_id: 问题实例ID
        :param current_user: 当前用户
        :return: 操作结果
        """
        issue = await TicketIssueDao.get_issue_by_id(query_db, issue_id)
        if not issue:
            return CrudResponseModel(is_success=False, message="问题实例不存在或已删除")
        try:
            # 解除所有已绑定工单的主归因并写事件，避免工单残留指向已删除实例
            bound_tickets = await TicketIssueDao.list_tickets_by_issue_id(query_db, issue_id)
            for ticket in bound_tickets:
                await TicketIssueDao.update_ticket_issue(
                    query_db, ticket.ticket_id, None, "", False, user_name(current_user)
                )
                ticket.issue_id = None
                ticket.issue_relation_type = ""
                ticket.issue_confirmed = False
                await TicketDao.add_event(
                    query_db,
                    TicketEvent(
                        ticket_id=ticket.ticket_id,
                        event_type=TicketEventType.ISSUE_ATTRIBUTED.value,
                        operator_id=user_id(current_user),
                        operator_name=user_name(current_user),
                        content=f"问题实例 {issue.issue_no} 被删除，自动解除归因",
                        event_data={
                            "action": "unbind_by_issue_delete",
                            "issue_id": issue.issue_id,
                            "issue_no": issue.issue_no,
                        },
                        create_time=datetime.now(),
                    ),
                )
            # 软删除实例本身
            await TicketIssueDao.update_issue(
                query_db,
                issue_id,
                {
                    "del_flag": "2",
                    "update_by": user_name(current_user),
                    "update_time": datetime.now(),
                },
            )
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message=f"问题实例 {issue.issue_no} 已删除，解除 {len(bound_tickets)} 张工单的归因",
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def bind_ticket_to_issue(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        bind_object: TicketIssueBindModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        将工单绑定到已有问题实例，同一工单重复绑定同一 Issue 幂等成功。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param bind_object: 绑定参数
        :param current_user: 当前用户
        :return: 操作结果
        """
        ticket = await TicketIssueDao.get_ticket_by_id(query_db, ticket_id)
        issue = await TicketIssueDao.get_issue_by_id(query_db, bind_object.issue_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        if not issue:
            return CrudResponseModel(is_success=False, message="问题实例不存在")
        if issue.project_id and ticket.project_id and issue.project_id != ticket.project_id:
            return CrudResponseModel(is_success=False, message="工单与问题实例不属于同一项目")
        try:
            previous_issue_id = ticket.issue_id
            await cls.apply_ticket_issue_binding(
                query_db,
                ticket=ticket,
                issue=issue,
                relation_type=bind_object.relation_type or "manual",
                confirmed=bind_object.confirmed,
                current_user=current_user,
                remark=bind_object.remark,
            )
            await cls.refresh_affected_ticket_count(query_db, issue.issue_id, current_user)
            if previous_issue_id and previous_issue_id != issue.issue_id:
                await cls.refresh_affected_ticket_count(query_db, previous_issue_id, current_user)
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="工单归因绑定成功",
                result=await cls.build_ticket_issue_result(query_db, ticket_id),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def bind_ticket_by_no(
        cls,
        query_db: AsyncSession,
        issue_id: int,
        bind_object: TicketIssueBindByTicketNoModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        按业务工单号绑定工单到已有问题实例。
        :param query_db: 数据库会话
        :param issue_id: 目标问题实例ID
        :param bind_object: 工单号绑定参数
        :param current_user: 当前用户
        :return: 操作结果
        """
        issue = await TicketIssueDao.get_issue_by_id(query_db, issue_id)
        if not issue:
            return CrudResponseModel(is_success=False, message="问题实例不存在")
        ticket = await TicketDao.get_ticket_by_no(query_db, bind_object.ticket_no)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        if issue.project_id and ticket.project_id and issue.project_id != ticket.project_id:
            return CrudResponseModel(is_success=False, message="工单与问题实例不属于同一项目")
        return await cls.bind_ticket_to_issue(
            query_db,
            ticket.ticket_id,
            TicketIssueBindModel(
                issueId=issue.issue_id,
                relationType=bind_object.relation_type,
                confirmed=bind_object.confirmed,
                remark=bind_object.remark,
            ),
            current_user,
        )

    @classmethod
    async def batch_bind_tickets_to_issue(
        cls,
        query_db: AsyncSession,
        bind_object: TicketIssueBatchBindModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        将多张工单一次性绑定到已有问题实例。
        :param query_db: 数据库会话
        :param bind_object: 批量绑定参数
        :param current_user: 当前用户
        :return: 批量处理结果
        """
        issue = await TicketIssueDao.get_issue_by_id(query_db, bind_object.issue_id)
        total = len(bind_object.ticket_nos)
        if not issue:
            return CrudResponseModel(
                is_success=False,
                message="问题实例不存在",
                result={"total": total, "successCount": 0, "failedCount": total},
            )

        tickets = await TicketDao.list_tickets_by_nos(query_db, bind_object.ticket_nos)
        ticket_map = {str(ticket.ticket_no).strip(): ticket for ticket in tickets}
        missing_ticket_nos = [ticket_no for ticket_no in bind_object.ticket_nos if ticket_no not in ticket_map]
        conflicts: list[dict[str, Any]] = []
        project_conflicts: list[dict[str, Any]] = []
        for ticket_no in bind_object.ticket_nos:
            ticket = ticket_map.get(ticket_no)
            if not ticket:
                continue
            if issue.project_id and ticket.project_id and issue.project_id != ticket.project_id:
                project_conflicts.append(
                    {
                        "ticketNo": ticket.ticket_no,
                        "ticketId": ticket.ticket_id,
                        "reason": "工单与问题实例不属于同一项目",
                    }
                )
            if ticket.issue_id and ticket.issue_id != issue.issue_id and not bind_object.allow_reassign:
                old_issue = await TicketIssueDao.get_issue_by_id(query_db, ticket.issue_id)
                conflicts.append(
                    {
                        "ticketNo": ticket.ticket_no,
                        "ticketId": ticket.ticket_id,
                        "issueId": ticket.issue_id,
                        "issueNo": old_issue.issue_no if old_issue else "",
                        "reason": "工单已归属其他问题实例",
                    }
                )

        validation_errors: list[dict[str, Any]] = [
            {"ticketNo": ticket_no, "reason": "工单不存在"} for ticket_no in missing_ticket_nos
        ]
        validation_errors.extend(project_conflicts)
        validation_errors.extend(conflicts)
        result = {
            "total": total,
            "successCount": 0,
            "failedCount": total if validation_errors else 0,
            "updatedTicketNos": [],
            "missingTicketNos": missing_ticket_nos,
            "conflicts": conflicts,
            "projectConflicts": project_conflicts,
            "details": validation_errors,
            "issue": CamelCaseUtil.transform_result(issue),
        }
        if validation_errors:
            return CrudResponseModel(
                is_success=False,
                message="批量关联校验失败，未更新任何工单",
                result=result,
            )

        changed_issue_ids = {issue.issue_id}
        updated_ticket_nos: list[str] = []
        try:
            for ticket_no in bind_object.ticket_nos:
                ticket = ticket_map[ticket_no]
                if ticket.issue_id:
                    changed_issue_ids.add(ticket.issue_id)
                await cls.apply_ticket_issue_binding(
                    query_db,
                    ticket=ticket,
                    issue=issue,
                    relation_type=bind_object.relation_type or "manual",
                    confirmed=bind_object.confirmed,
                    current_user=current_user,
                    remark=bind_object.remark,
                )
                updated_ticket_nos.append(ticket.ticket_no)
            for changed_issue_id in changed_issue_ids:
                await cls.refresh_affected_ticket_count(query_db, changed_issue_id, current_user)
            await query_db.commit()
        except Exception:
            await query_db.rollback()
            raise

        result.update(
            {
                "successCount": len(updated_ticket_nos),
                "failedCount": 0,
                "updatedTicketNos": updated_ticket_nos,
                "issue": CamelCaseUtil.transform_result(
                    await TicketIssueDao.get_issue_by_id(query_db, issue.issue_id)
                ),
            }
        )
        return CrudResponseModel(
            is_success=True,
            message=f"批量关联成功，共 {len(updated_ticket_nos)} 张工单",
            result=result,
        )

    @classmethod
    async def create_issue_and_bind(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        issue_object: TicketIssueCreateAndBindModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        创建问题实例并绑定当前工单。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param issue_object: 创建并绑定参数
        :param current_user: 当前用户
        :return: 操作结果
        """
        ticket = await TicketIssueDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            issue = await cls.create_issue_entity(
                query_db,
                issue_object,
                current_user,
                source_ticket=ticket,
                first_ticket_id=ticket.ticket_id,
            )
            await cls.apply_ticket_issue_binding(
                query_db,
                ticket=ticket,
                issue=issue,
                relation_type=issue_object.relation_type or "manual",
                confirmed=issue_object.confirmed,
                current_user=current_user,
            )
            await cls.refresh_affected_ticket_count(query_db, issue.issue_id, current_user)
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="问题实例创建并绑定成功",
                result=await cls.build_ticket_issue_result(query_db, ticket_id),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def bind_from_similar(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        bind_object: TicketIssueSimilarBindModel,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        从相似工单人工确认归因（以当前工单为中心）：
        1. 当前工单已绑问题实例：把相似工单归入当前工单的实例（提示文案由前端确认后到达）。
        2. 当前工单未绑、相似工单已绑：当前工单归入相似工单的实例（复用，不新建）。
        3. 双方均未绑：不再自动创建实例，返回 need_create 标记，由前端弹窗确认后走创建并绑定。
        :param query_db: 数据库会话
        :param ticket_id: 当前工单ID
        :param bind_object: 相似工单绑定参数
        :param current_user: 当前用户
        :return: 操作结果；双方均未绑定时 is_success=False 且 result.needCreate=True
        """
        ticket = await TicketIssueDao.get_ticket_by_id(query_db, ticket_id)
        similar_ticket = await TicketIssueDao.get_ticket_by_id(query_db, bind_object.similar_ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="当前工单不存在")
        if not similar_ticket:
            return CrudResponseModel(is_success=False, message="相似工单不存在")
        if ticket.ticket_id == similar_ticket.ticket_id:
            return CrudResponseModel(is_success=False, message="不能将工单归入自身")
        if ticket.project_id and similar_ticket.project_id and ticket.project_id != similar_ticket.project_id:
            return CrudResponseModel(is_success=False, message="当前工单与相似工单不属于同一项目")

        # 双方均未绑定问题实例：不自动创建，交由前端弹窗决定是否先为当前工单创建实例
        if not ticket.issue_id and not similar_ticket.issue_id:
            return CrudResponseModel(
                is_success=False,
                message="当前工单与相似工单均未关联问题实例",
                result={"needCreate": True, "ticketId": ticket.ticket_id, "similarTicketId": similar_ticket.ticket_id},
            )

        try:
            issue_ids_to_refresh = {ticket.issue_id, similar_ticket.issue_id}
            # 当前工单优先：已绑实例时相似工单归入当前工单的实例
            if ticket.issue_id:
                issue = await TicketIssueDao.get_issue_by_id(query_db, ticket.issue_id)
                if not issue:
                    return CrudResponseModel(is_success=False, message="当前工单关联的问题实例不存在或已删除")
                await cls.apply_ticket_issue_binding(
                    query_db,
                    ticket=similar_ticket,
                    issue=issue,
                    relation_type=bind_object.relation_type or "similar",
                    confirmed=True,
                    current_user=current_user,
                    remark=bind_object.remark,
                )
            else:
                # 当前工单未绑、相似工单已绑：当前工单复用相似工单的实例
                issue = await TicketIssueDao.get_issue_by_id(query_db, similar_ticket.issue_id)
                if not issue:
                    return CrudResponseModel(is_success=False, message="相似工单关联的问题实例不存在或已删除")
                await cls.apply_ticket_issue_binding(
                    query_db,
                    ticket=ticket,
                    issue=issue,
                    relation_type=bind_object.relation_type or "similar",
                    confirmed=True,
                    current_user=current_user,
                    remark=bind_object.remark,
                )
            await cls.upsert_similarity_relation(query_db, ticket, similar_ticket, bind_object, current_user)
            for issue_id in issue_ids_to_refresh:
                if issue_id:
                    await cls.refresh_affected_ticket_count(query_db, issue_id, current_user)
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="相似工单归因确认成功",
                result=await cls.build_ticket_issue_result(query_db, ticket_id),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def unbind_ticket_issue(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        current_user: CurrentUserModel | None,
    ) -> CrudResponseModel:
        """
        解除工单主归因，不删除问题实例。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param current_user: 当前用户
        :return: 操作结果
        """
        ticket = await TicketIssueDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        previous_issue_id = ticket.issue_id
        if not previous_issue_id:
            return CrudResponseModel(is_success=True, message="工单未绑定问题实例")
        try:
            await TicketIssueDao.update_ticket_issue(
                query_db, ticket.ticket_id, None, "", False, user_name(current_user)
            )
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.ISSUE_ATTRIBUTED.value,
                    operator_id=user_id(current_user),
                    operator_name=user_name(current_user),
                    content="解除工单问题实例归因",
                    event_data={
                        "action": "unbind",
                        "previous_issue_id": previous_issue_id,
                    },
                    create_time=datetime.now(),
                ),
            )
            await cls.refresh_affected_ticket_count(query_db, previous_issue_id, current_user)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="工单归因解除成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def create_issue_entity(
        cls,
        query_db: AsyncSession,
        issue_object: TicketIssueCreateModel,
        current_user: CurrentUserModel | None,
        *,
        source_ticket: Ticket | None = None,
        first_ticket_id: int | None = None,
    ) -> TicketIssue:
        """
        创建 Issue 实体但不提交事务，供组合服务复用。
        :param query_db: 数据库会话
        :param issue_object: 创建参数
        :param current_user: 当前用户
        :param source_ticket: 可选来源工单，用于补齐归属字段
        :param first_ticket_id: 首张工单ID
        :return: 保存后的 Issue
        """
        data = dump_model(issue_object)
        data.pop("issue_id", None)
        data.pop("first_ticket_no", None)
        data.pop("affected_ticket_count", None)
        data.pop("relation_type", None)
        data.pop("confirmed", None)
        data["issue_no"] = data.get("issue_no") or cls.generate_issue_no()
        source_title = source_ticket.title if source_ticket else ""
        data["title"] = str(data.get("title") or source_title or "").strip()
        data["first_ticket_id"] = (
            data.get("first_ticket_id") or first_ticket_id or getattr(source_ticket, "ticket_id", None)
        )
        cls.fill_issue_data_from_ticket(data, source_ticket)
        data["create_by"] = user_name(current_user)
        data["update_by"] = user_name(current_user)
        return await TicketIssueDao.add_issue(query_db, TicketIssue(**data))

    @classmethod
    async def apply_ticket_issue_binding(
        cls,
        query_db: AsyncSession,
        *,
        ticket: Ticket,
        issue: TicketIssue,
        relation_type: str,
        confirmed: bool,
        current_user: CurrentUserModel | None,
        remark: str | None = None,
    ) -> None:
        """
        写入工单主归因字段；同一工单重复绑定同一 Issue 保持幂等。
        :param query_db: 数据库会话
        :param ticket: 工单实体
        :param issue: Issue 实体
        :param relation_type: 归属类型
        :param confirmed: 是否确认
        :param current_user: 当前用户
        :return: 无
        """
        if (
            ticket.issue_id == issue.issue_id
            and ticket.issue_relation_type == relation_type
            and bool(ticket.issue_confirmed) == bool(confirmed)
        ):
            return
        previous_issue_id = ticket.issue_id
        await TicketIssueDao.update_ticket_issue(
            query_db,
            ticket.ticket_id,
            issue.issue_id,
            relation_type,
            confirmed,
            user_name(current_user),
        )
        ticket.issue_id = issue.issue_id
        ticket.issue_relation_type = relation_type
        ticket.issue_confirmed = confirmed
        await TicketDao.add_event(
            query_db,
            TicketEvent(
                ticket_id=ticket.ticket_id,
                event_type=TicketEventType.ISSUE_ATTRIBUTED.value,
                operator_id=user_id(current_user),
                operator_name=user_name(current_user),
                content=f"工单归因到问题实例 {issue.issue_no}",
                event_data={
                    "action": "bind",
                    "issue_id": issue.issue_id,
                    "previous_issue_id": previous_issue_id,
                    "relation_type": relation_type,
                    "confirmed": bool(confirmed),
                    "remark": str(remark or "").strip() or None,
                },
                create_time=datetime.now(),
            ),
        )

    @classmethod
    async def refresh_affected_ticket_count(
        cls,
        query_db: AsyncSession,
        issue_id: int,
        current_user: CurrentUserModel | None,
    ) -> int:
        """
        刷新 Issue 影响工单数，软删除工单不计入。
        :param query_db: 数据库会话
        :param issue_id: Issue ID
        :param current_user: 当前用户
        :return: 最新数量
        """
        count = await TicketIssueDao.count_tickets_by_issue_id(query_db, issue_id)
        await TicketIssueDao.update_issue(
            query_db,
            issue_id,
            {
                "affected_ticket_count": count,
                "update_by": user_name(current_user),
                "update_time": datetime.now(),
            },
        )
        return count

    @classmethod
    async def build_ticket_issue_result(cls, query_db: AsyncSession, ticket_id: int) -> dict[str, Any]:
        """
        构造绑定操作返回结果。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 当前工单与 Issue 摘要
        """
        ticket = await TicketIssueDao.get_ticket_by_id(query_db, ticket_id)
        issue = await TicketIssueDao.get_issue_by_id(query_db, ticket.issue_id if ticket else None)
        return {
            "ticket": CamelCaseUtil.transform_result(ticket) if ticket else None,
            "issue": CamelCaseUtil.transform_result(issue) if issue else None,
        }

    @classmethod
    def fill_issue_data_from_ticket(cls, data: dict[str, Any], ticket: Ticket | None) -> None:
        """
        从来源工单补齐 Issue 归属字段，入参已填值不覆盖。
        :param data: Issue 字段字典
        :param ticket: 来源工单
        :return: 无
        """
        if not ticket:
            return
        data["summary"] = data.get("summary") or ticket.root_cause or ticket.description
        data["severity"] = data.get("severity") or ticket.severity or ticket.internal_priority or ""
        data["project_id"] = data.get("project_id") or ticket.project_id
        data["project_name"] = data.get("project_name") or ticket.merchant_name or ""
        data["module_id"] = data.get("module_id") or ticket.module_id
        data["module_name"] = data.get("module_name") or ticket.module_name or ""
        data["root_cause_type"] = data.get("root_cause_type") or ticket.root_cause_type or ""
        data["problem_pattern_code"] = data.get("problem_pattern_code") or ticket.problem_pattern_code or ""
        data["problem_pattern_name"] = data.get("problem_pattern_name") or ticket.problem_pattern_name or ""
        data["owner_id"] = data.get("owner_id") or ticket.internal_owner_id or ticket.current_assignee_id
        data["owner_name"] = data.get("owner_name") or ticket.internal_owner_name or ticket.current_assignee_name or ""

    @classmethod
    async def upsert_similarity_relation(
        cls,
        query_db: AsyncSession,
        ticket: Ticket,
        similar_ticket: Ticket,
        bind_object: TicketIssueSimilarBindModel,
        current_user: CurrentUserModel | None,
    ) -> None:
        """
        幂等保存相似工单补充关系，供后续复盘相似来源。
        :param query_db: 数据库会话
        :param ticket: 当前工单
        :param similar_ticket: 相似工单
        :param bind_object: 绑定参数
        :param current_user: 当前用户
        :return: 无
        """
        relation_type = bind_object.relation_type or "similar"
        existing = await TicketIssueDao.get_relation(
            query_db, ticket.ticket_id, similar_ticket.ticket_id, relation_type
        )
        data = {
            "confidence": bind_object.confidence,
            "source": "manual",
            "confirmed": True,
            "remark": bind_object.remark,
            "update_by": user_name(current_user),
            "update_time": datetime.now(),
        }
        if existing:
            await TicketIssueDao.update_relation(query_db, existing.relation_id, data)
            return
        data.update(
            {
                "source_ticket_id": ticket.ticket_id,
                "target_ticket_id": similar_ticket.ticket_id,
                "relation_type": relation_type,
                "create_by": user_name(current_user),
            }
        )
        await TicketIssueDao.add_relation(query_db, TicketRelation(**data))

    @staticmethod
    def generate_issue_no() -> str:
        """
        生成问题实例编号。
        :return: 问题实例编号
        """
        return f"ISS{datetime.now().strftime('%Y%m%d')}{snowIdWorker.get_id()}"
