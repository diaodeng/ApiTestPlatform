from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import _resolve_module_ids_by_codes, _resolve_module_ids_by_codes_async
from modules.ticket.entity.do.ticket_do import Ticket


class TicketProcessingStatsDao:
    """
    工单处理统计数据访问层。

    仅封装统计所需的工单范围查询，不在 DAO 中计算处理率、耗时等业务指标。
    """

    @classmethod
    def build_scope_filters(
        cls,
        db: Session,
        *,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> list[Any]:
        """
        构造统计共用的项目、模块和细分问题过滤条件。
        :param db: 数据库会话。
        :param project_ids: 项目ID列表。
        :param module_ids: 模块ID列表。
        :param module_codes: 模块业务码列表。
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param issue_type_ids: 工单类型编码列表。
        :param problem_pattern_codes: 细分问题编码列表。
        :param include_statistics_excluded: 是否包含统计排除工单；默认剔除（统计口径），
            全量视角（include_excluded=true）时传 True。
        :return: SQLAlchemy 过滤条件列表。
        """
        filters: list[Any] = [Ticket.del_flag == "0"]
        # 统计口径默认剔除被标记「统计排除」的工单；与 del_flag 软删除语义不同，
        # 排除工单仍在列表正常流转，仅不参与统计。
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            matched_module_ids = _resolve_module_ids_by_codes(db, module_codes, project_ids or None)
            filters.append(Ticket.module_id.in_(matched_module_ids) if matched_module_ids else Ticket.ticket_id == -1)
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            scope_conditions = []
            if automation_scope_module_ids:
                scope_conditions.append(Ticket.module_id.in_(automation_scope_module_ids))
            for keyword in automation_scope_module_name_includes or []:
                text = str(keyword or "").strip()
                if text:
                    scope_conditions.append(func.lower(Ticket.module_name).like(f"%{text.casefold()}%"))
            filters.append(or_(*scope_conditions) if scope_conditions else Ticket.ticket_id == -1)
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        return filters

    @classmethod
    def list_metric_tickets(
        cls,
        db: Session,
        *,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> Iterable[Any]:
        """
        查询处理统计需要扫描的工单集合。
        :param db: 数据库会话。
        :param begin_time: 统计开始时间。
        :param end_time: 统计结束时间。
        :param project_ids: 项目ID列表。
        :param module_ids: 模块ID列表。
        :param module_codes: 模块业务码列表。
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param issue_type_ids: 工单类型编码列表。
        :param problem_pattern_codes: 细分问题编码列表。
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 轻量字段行迭代器。
        """
        submit_time_expr = Ticket.submit_time
        filters = cls.build_scope_filters(
            db,
            project_ids=project_ids,
            module_ids=module_ids,
            module_codes=module_codes,
            automation_scope_module_ids=automation_scope_module_ids,
            automation_scope_module_name_includes=automation_scope_module_name_includes,
            issue_type_ids=issue_type_ids,
            problem_pattern_codes=problem_pattern_codes,
            include_statistics_excluded=include_statistics_excluded,
        )
        if begin_time or end_time:
            time_filters = []
            for column in (
                submit_time_expr,
                Ticket.first_response_at,
                Ticket.processed_at,
                Ticket.resolved_at,
                Ticket.closed_at,
            ):
                column_filters = []
                if begin_time:
                    column_filters.append(column >= begin_time)
                if end_time:
                    column_filters.append(column <= end_time)
                time_filters.append(and_(*column_filters))
            filters.append(or_(*time_filters))
        query = (
            db.query(
                Ticket.ticket_id.label("ticket_id"),
                submit_time_expr.label("submit_time"),
                Ticket.create_time.label("create_time"),
                Ticket.first_response_at.label("first_response_at"),
                Ticket.processed_at.label("processed_at"),
                Ticket.resolved_at.label("resolved_at"),
                Ticket.closed_at.label("closed_at"),
                Ticket.project_id.label("project_id"),
                Ticket.module_id.label("module_id"),
                Ticket.module_name.label("module_name"),
                Ticket.issue_type_id.label("issue_type_id"),
                Ticket.issue_type_name.label("issue_type_name"),
                Ticket.is_problem.label("is_problem"),
                Ticket.status.label("status"),
                Ticket.source.label("source"),
                Ticket.root_cause_type.label("root_cause_type"),
                Ticket.solution_type.label("solution_type"),
                Ticket.resolution_code.label("resolution_code"),
                Ticket.internal_priority.label("internal_priority"),
            )
            .filter(and_(*filters))
            .order_by(submit_time_expr.asc(), Ticket.ticket_id.asc())
        )
        return query.yield_per(1000)

    @classmethod
    def list_trend_tickets(
        cls,
        db: Session,
        *,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> list[Any]:
        """
        查询趋势统计所需的工单集合，保留周期前已提交的工单用于存量计算。
        :param db: 数据库会话。
        :param end_time: 趋势结束时间。
        :param project_ids: 项目ID列表。
        :param module_ids: 模块ID列表。
        :param module_codes: 模块业务码列表。
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param issue_type_ids: 工单类型编码列表。
        :param problem_pattern_codes: 细分问题编码列表。
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 轻量字段行列表。
        """
        submit_time_expr = Ticket.submit_time
        filters = cls.build_scope_filters(
            db,
            project_ids=project_ids,
            module_ids=module_ids,
            module_codes=module_codes,
            automation_scope_module_ids=automation_scope_module_ids,
            automation_scope_module_name_includes=automation_scope_module_name_includes,
            issue_type_ids=issue_type_ids,
            problem_pattern_codes=problem_pattern_codes,
            include_statistics_excluded=include_statistics_excluded,
        )
        if end_time:
            filters.append(submit_time_expr <= end_time)
        query = (
            db.query(
                Ticket.ticket_id.label("ticket_id"),
                submit_time_expr.label("submit_time"),
                Ticket.create_time.label("create_time"),
                Ticket.first_response_at.label("first_response_at"),
                Ticket.processed_at.label("processed_at"),
                Ticket.resolved_at.label("resolved_at"),
                Ticket.closed_at.label("closed_at"),
                Ticket.project_id.label("project_id"),
                Ticket.module_id.label("module_id"),
                Ticket.module_name.label("module_name"),
                Ticket.issue_type_id.label("issue_type_id"),
                Ticket.issue_type_name.label("issue_type_name"),
                Ticket.is_problem.label("is_problem"),
                Ticket.status.label("status"),
                Ticket.source.label("source"),
                Ticket.root_cause_type.label("root_cause_type"),
                Ticket.solution_type.label("solution_type"),
                Ticket.resolution_code.label("resolution_code"),
                Ticket.internal_priority.label("internal_priority"),
            )
            .filter(and_(*filters))
            .order_by(submit_time_expr.asc(), Ticket.ticket_id.asc())
        )
        return list(query.yield_per(1000))

    @classmethod
    def resolve_submit_time(cls, ticket: Ticket) -> datetime | None:
        """
        解析单条工单业务提交时间。
        :param ticket: 工单实体。
        :return: 提交时间。
        """
        return ticket.submit_time

    @classmethod
    async def _build_scope_filters_async(
        cls,
        db: AsyncSession,
        *,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> list[Any]:
        """构造统计共用的过滤条件（异步版：业务码解析走 async helper）；默认剔除统计排除工单。"""
        filters: list[Any] = [Ticket.del_flag == "0"]
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            matched_module_ids = await _resolve_module_ids_by_codes_async(db, module_codes, project_ids or None)
            filters.append(Ticket.module_id.in_(matched_module_ids) if matched_module_ids else Ticket.ticket_id == -1)
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            scope_conditions = []
            if automation_scope_module_ids:
                scope_conditions.append(Ticket.module_id.in_(automation_scope_module_ids))
            for keyword in automation_scope_module_name_includes or []:
                text = str(keyword or "").strip()
                if text:
                    scope_conditions.append(func.lower(Ticket.module_name).like(f"%{text.casefold()}%"))
            filters.append(or_(*scope_conditions) if scope_conditions else Ticket.ticket_id == -1)
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        return filters

    @classmethod
    def _metric_columns(cls, submit_time_expr) -> list[Any]:
        """统计轻量字段列集合（同步与异步查询共用，保证行结构一致）。"""
        return [
            Ticket.ticket_id.label("ticket_id"),
            submit_time_expr.label("submit_time"),
            Ticket.create_time.label("create_time"),
            Ticket.first_response_at.label("first_response_at"),
            Ticket.processed_at.label("processed_at"),
            Ticket.resolved_at.label("resolved_at"),
            Ticket.closed_at.label("closed_at"),
            Ticket.project_id.label("project_id"),
            Ticket.module_id.label("module_id"),
            Ticket.module_name.label("module_name"),
            Ticket.issue_type_id.label("issue_type_id"),
            Ticket.issue_type_name.label("issue_type_name"),
            Ticket.is_problem.label("is_problem"),
            Ticket.status.label("status"),
            Ticket.source.label("source"),
            Ticket.root_cause_type.label("root_cause_type"),
            Ticket.solution_type.label("solution_type"),
            Ticket.resolution_code.label("resolution_code"),
            Ticket.internal_priority.label("internal_priority"),
        ]

    @classmethod
    async def list_metric_tickets_async(
        cls,
        db: AsyncSession,
        *,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ):
        """
        查询处理统计需要扫描的工单集合（异步主方法，yield_per 流式）。
        :param db: 异步数据库会话。
        :param begin_time: 统计开始时间。
        :param end_time: 统计结束时间。
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 轻量字段行异步迭代器。
        """
        submit_time_expr = Ticket.submit_time
        filters = await cls._build_scope_filters_async(
            db,
            project_ids=project_ids,
            module_ids=module_ids,
            module_codes=module_codes,
            automation_scope_module_ids=automation_scope_module_ids,
            automation_scope_module_name_includes=automation_scope_module_name_includes,
            issue_type_ids=issue_type_ids,
            problem_pattern_codes=problem_pattern_codes,
            include_statistics_excluded=include_statistics_excluded,
        )
        if begin_time or end_time:
            time_filters = []
            for column in (
                submit_time_expr,
                Ticket.first_response_at,
                Ticket.processed_at,
                Ticket.resolved_at,
                Ticket.closed_at,
            ):
                column_filters = []
                if begin_time:
                    column_filters.append(column >= begin_time)
                if end_time:
                    column_filters.append(column <= end_time)
                time_filters.append(and_(*column_filters))
            filters.append(or_(*time_filters))
        stmt = (
            select(*cls._metric_columns(submit_time_expr))
            .where(and_(*filters))
            .order_by(submit_time_expr.asc(), Ticket.ticket_id.asc())
        )
        result = await db.execute(stmt)
        return result.yield_per(1000)

    @classmethod
    async def list_trend_tickets_async(
        cls,
        db: AsyncSession,
        *,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        problem_pattern_codes: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> list[Any]:
        """
        查询趋势统计所需的工单集合（异步主方法），保留周期前已提交的工单用于存量计算。
        :param db: 异步数据库会话。
        :param end_time: 趋势结束时间。
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 轻量字段行列表。
        """
        submit_time_expr = Ticket.submit_time
        filters = await cls._build_scope_filters_async(
            db,
            project_ids=project_ids,
            module_ids=module_ids,
            module_codes=module_codes,
            automation_scope_module_ids=automation_scope_module_ids,
            automation_scope_module_name_includes=automation_scope_module_name_includes,
            issue_type_ids=issue_type_ids,
            problem_pattern_codes=problem_pattern_codes,
            include_statistics_excluded=include_statistics_excluded,
        )
        if end_time:
            filters.append(submit_time_expr <= end_time)
        stmt = (
            select(*cls._metric_columns(submit_time_expr))
            .where(and_(*filters))
            .order_by(submit_time_expr.asc(), Ticket.ticket_id.asc())
        )
        result = await db.execute(stmt)
        return list(result.yield_per(1000))
