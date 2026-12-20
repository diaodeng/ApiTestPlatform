from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, case, delete, func, or_, select, true, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.user_do import SysUser
from module_hrm.entity.do.module_do import HrmModule
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.entity.do.ticket_do import (
    EmbeddingRecord,
    KnowledgeArticle,
    Ticket,
    TicketAiAnalysisTask,
    TicketAssignHistory,
    TicketComment,
    TicketEvent,
    TicketMessage,
    TicketRca,
    TicketSimilarityCase,
    TicketSimilarityProfile,
    TicketSimilaritySignal,
    TicketSnapshot,
    TicketStatusHistory,
    WorkflowStatus,
    WorkflowTransition,
)
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.entity.vo.ticket_vo import KnowledgeArticleQueryModel, TicketQueryModel
from modules.ticket.util.ticket_statistics_time_util import TicketStatisticsTimeUtil
from utils.common_util import CamelCaseUtil
from utils.page_util import AsyncPageUtil, PageResponseModel


def _build_automation_scope_filter(
    module_ids: list[int] | None,
    module_name_includes: list[str] | None,
):
    """构建自动化关注范围的模块 ID 或模块名称包含过滤条件。"""
    conditions = []
    if module_ids:
        conditions.append(Ticket.module_id.in_(module_ids))
    for keyword in module_name_includes or []:
        text = str(keyword or "").strip()
        if text:
            conditions.append(func.lower(Ticket.module_name).like(f"%{text.casefold()}%"))
    return or_(*conditions) if conditions else Ticket.ticket_id == -1


def _date_start(value: date | datetime | str | None) -> datetime | None:
    """
    将日期查询参数转换为开始时间。
    :param value: 日期、时间或字符串
    :return: 当天开始时间
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value).strip()
    if len(text) > 10:
        try:
            return datetime.fromisoformat(text.replace("T", " "))
        except ValueError:
            pass
    return datetime.combine(date.fromisoformat(text[:10]), time.min)


def _date_end(value: date | datetime | str | None) -> datetime | None:
    """
    将日期查询参数转换为结束时间。
    :param value: 日期、时间或字符串
    :return: 当天结束时间
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.max)
    text = str(value).strip()
    if len(text) > 10:
        try:
            return datetime.fromisoformat(text.replace("T", " "))
        except ValueError:
            pass
    return datetime.combine(date.fromisoformat(text[:10]), time.max)


def _parse_sync_time(value: Any) -> datetime | None:
    """
    解析同步元数据时间。
    :param value: ISO 时间字符串或 datetime 对象
    :return: 可比较的 datetime，解析失败返回 None
    """
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def _normalize_granularity(value: str | None) -> str:
    """
    归一化趋势统计粒度。
    :param value: 原始粒度
    :return: day/week/month
    """
    text = str(value or "").strip().lower()
    return text if text in {"day", "week", "month"} else "week"


def _bucket_start(value: datetime, granularity: str) -> date:
    """
    根据时间粒度计算时间桶开始日期。
    :param value: 原始时间
    :param granularity: day/week/month
    :return: 时间桶开始日期
    """
    current_date = value.date()
    if granularity == "month":
        return current_date.replace(day=1)
    if granularity == "week":
        return current_date - timedelta(days=current_date.weekday())
    return current_date


def _bucket_label(bucket_date: date, granularity: str) -> str:
    """
    格式化趋势统计时间桶标签。
    :param bucket_date: 时间桶开始日期
    :param granularity: day/week/month
    :return: 展示标签
    """
    if granularity == "month":
        return bucket_date.strftime("%Y-%m")
    if granularity == "week":
        iso_year, iso_week, _ = bucket_date.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    return bucket_date.strftime("%Y-%m-%d")


def _next_bucket_start(bucket_date: date, granularity: str) -> date:
    """
    计算下一个时间桶开始日期。
    :param bucket_date: 当前时间桶开始日期
    :param granularity: day/week/month
    :return: 下一个时间桶开始日期
    """
    if granularity == "month":
        year = bucket_date.year + (1 if bucket_date.month == 12 else 0)
        month = 1 if bucket_date.month == 12 else bucket_date.month + 1
        return date(year, month, 1)
    if granularity == "week":
        return bucket_date + timedelta(days=7)
    return bucket_date + timedelta(days=1)


def _json_safe_value(value: Any) -> Any:
    """
    将值递归转换为可 JSON 序列化内容。
    :param value: 原始值
    :return: 可被 JSON 序列化的值
    """
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json_safe_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe_value(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe_value(item) for item in value]
    if isinstance(value, set):
        return [_json_safe_value(item) for item in value]
    if hasattr(value, "__table__"):
        return {column.name: _json_safe_value(getattr(value, column.name)) for column in value.__table__.columns}
    if hasattr(value, "model_dump"):
        try:
            return _json_safe_value(value.model_dump(by_alias=False, exclude_none=False))
        except Exception:
            return str(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _normalize_int_list(value: Any) -> list[int]:
    """
    将列表查询参数归一化为整数列表。
    :param value: 逗号分隔字符串、数组或单个值
    :return: 去重后的整数列表
    """
    if value is None or value == "":
        return []
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    normalized: list[int] = []
    for item in raw_items:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            item_id = int(text)
        except ValueError:
            continue
        if item_id not in normalized:
            normalized.append(item_id)
    return normalized


# 人员筛选哨兵值：传 "none" 表示筛选"该人员字段为空（ID IS NULL）"的工单，
# 可与具体人员 ID 混用（如 "none,4" = 处理人为空或为 ID=4 的人）。
PERSON_EMPTY_SENTINEL = "none"


def _split_person_filter_values(value: Any) -> tuple[list[int], bool]:
    """
    将人员筛选参数拆分为 (整数ID列表, 是否包含哨兵值)。
    :param value: 逗号分隔字符串、数组或单个值
    :return: (去重后的整数列表, 哨兵值是否出现)
    """
    if value is None or value == "":
        return [], False
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    ids: list[int] = []
    has_sentinel = False
    for item in raw_items:
        text = str(item or "").strip()
        if not text:
            continue
        if text.lower() == PERSON_EMPTY_SENTINEL:
            has_sentinel = True
            continue
        try:
            item_id = int(text)
        except ValueError:
            continue
        if item_id not in ids:
            ids.append(item_id)
    return ids, has_sentinel


def _person_id_filter(column: Any, value: Any) -> Any:
    """
    构造人员 ID 筛选条件，支持哨兵值 "none"（该人员字段为空）。
    :param column: 人员 ID 列（如 Ticket.current_assignee_id）
    :param value: 原始筛选参数（可含哨兵值与整数 ID 混合）
    :return: SQLAlchemy 过滤条件；无筛选时返回 True（恒真）
    """
    ids, has_empty = _split_person_filter_values(value)
    if not ids and not has_empty:
        return True
    if has_empty and not ids:
        return column.is_(None)
    if has_empty and ids:
        return or_(column.is_(None), column.in_(ids))
    return column.in_(ids)


def _normalize_text_list(value: Any) -> list[str]:
    """
    将列表查询参数归一化为非空字符串列表。
    :param value: 逗号分隔字符串、数组或单个值
    :return: 去重后的字符串列表
    """
    if value is None or value == "":
        return []
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    normalized: list[str] = []
    for item in raw_items:
        text = str(item or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _normalize_bool_list(value: Any) -> list[bool]:
    """
    将列表查询参数归一化为布尔列表。
    :param value: true/false、1/0、yes/no 的逗号分隔字符串、数组或单个值
    :return: 去重后的布尔列表
    """
    if value is None or value == "":
        return []
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    normalized: list[bool] = []
    true_values = {"true", "1", "yes", "y", "on"}
    false_values = {"false", "0", "no", "n", "off"}
    for item in raw_items:
        if isinstance(item, bool):
            bool_value = item
        else:
            text = str(item or "").strip().lower()
            if text in true_values:
                bool_value = True
            elif text in false_values:
                bool_value = False
            else:
                continue
        if bool_value not in normalized:
            normalized.append(bool_value)
    return normalized


def _latest_log_pull_status_expr(ticket_id_column):
    """
    构造工单最新日志拉取状态的关联子查询表达式。
    :param ticket_id_column: 工单ID列
    :return: 状态子查询
    """
    return (
        select(TicketLogPullRecord.status)
        .where(TicketLogPullRecord.ticket_id == ticket_id_column)
        .order_by(TicketLogPullRecord.create_time.desc(), TicketLogPullRecord.id.desc())
        .limit(1)
        .scalar_subquery()
    )


def _latest_ai_status_expr(ticket_id_column):
    """
    构造工单最新 AI 分析状态的关联子查询表达式。
    :param ticket_id_column: 工单ID列
    :return: 状态子查询
    """
    return (
        select(TicketAiAnalysisTask.status)
        .where(TicketAiAnalysisTask.ticket_id == ticket_id_column)
        .order_by(TicketAiAnalysisTask.create_time.desc(), TicketAiAnalysisTask.task_id.desc())
        .limit(1)
        .scalar_subquery()
    )


def _build_ticket_process_status_filter(latest_log_status, latest_ai_status, process_status: str):
    """
    根据工单处理状态构造过滤条件。
    :param latest_log_status: 最新日志拉取状态表达式
    :param latest_ai_status: 最新 AI 分析状态表达式
    :param process_status: 处理状态编码
    :return: 过滤条件表达式
    """
    if process_status == "no_log_pull":
        return latest_log_status.is_(None)
    if process_status in {
        "log_pull_created",
        "log_pull_submitting",
        "log_pull_polling",
        "log_pull_downloading",
        "log_pull_processing",
    }:
        return latest_log_status == process_status.replace("log_pull_", "", 1)
    if process_status == "log_pull_running":
        return latest_log_status.in_(["created", "submitting", "polling", "downloading", "processing"])
    if process_status == "log_pull_success":
        return latest_log_status == "success"
    if process_status == "log_pull_failed":
        return latest_log_status.in_(["failed", "exception"])
    if process_status == "ai_not_analyzed":
        return and_(latest_log_status == "success", latest_ai_status.is_(None))
    if process_status == "ai_running":
        return and_(latest_log_status == "success", latest_ai_status.in_(["created", "running"]))
    if process_status == "ai_success":
        return latest_ai_status == "success"
    if process_status == "ai_failed":
        return latest_ai_status.in_(["failed", "canceled"])
    return True


def _build_ticket_process_statuses_filter(latest_log_status, latest_ai_status, process_statuses: list[str]):
    """
    根据多个工单处理状态构造 OR 过滤条件。
    :param latest_log_status: 最新日志拉取状态表达式
    :param latest_ai_status: 最新 AI 分析状态表达式
    :param process_statuses: 处理状态编码列表
    :return: 过滤条件表达式
    """
    filters = []
    for process_status in process_statuses:
        filter_expr = _build_ticket_process_status_filter(latest_log_status, latest_ai_status, process_status)
        if filter_expr is not True:
            filters.append(filter_expr)
    if not filters:
        return True
    return or_(*filters)


def _build_processing_conclusion_filter(value: str | None):
    """
    构造业务处理结论状态过滤条件。
    :param value: processed/unprocessed。
    :return: SQLAlchemy 过滤表达式。
    """
    status = str(value or "").strip().lower()
    if status == "processed":
        return Ticket.processed_at.is_not(None)
    if status == "unprocessed":
        return Ticket.processed_at.is_(None)
    return True


def _normalize_ticket_sort_order(value: str | None) -> str:
    """
    归一化工单列表排序方向。
    :param value: 前端传入的排序方向，兼容 Element Plus 的 ascending/descending
    :return: asc 或 desc，默认 desc
    """
    text = str(value or "").strip().lower()
    if text in {"asc", "ascending"}:
        return "asc"
    if text in {"desc", "descending"}:
        return "desc"
    return "desc"


def _ticket_process_status_sort_expr(latest_log_status, latest_ai_status):
    """
    构造工单处理状态排序表达式，与列表展示的 AI 优先、日志次之规则保持一致。
    :param latest_log_status: 最新日志拉取状态表达式
    :param latest_ai_status: 最新 AI 分析状态表达式
    :return: 可排序的处理状态表达式
    """
    return case(
        (latest_ai_status.in_(["created", "running"]), "ai_running"),
        (latest_ai_status == "success", "ai_success"),
        (latest_ai_status.in_(["failed", "canceled"]), "ai_failed"),
        (latest_log_status.is_(None), "no_log_pull"),
        (latest_log_status == "success", "ai_not_analyzed"),
        (latest_log_status.in_(["failed", "exception"]), "log_pull_failed"),
        else_=latest_log_status,
    )


def _ticket_sort_expression_map(submit_time_expr, latest_log_status, latest_ai_status):
    """
    构造工单列表允许排序字段白名单。
    :param submit_time_expr: 提交时间 SQL 表达式
    :param latest_log_status: 最新日志拉取状态表达式
    :param latest_ai_status: 最新 AI 分析状态表达式
    :return: 排序字段到 SQLAlchemy 表达式的映射
    """
    process_status_expr = _ticket_process_status_sort_expr(latest_log_status, latest_ai_status)
    processing_conclusion_expr = case((Ticket.processed_at.is_not(None), "processed"), else_="unprocessed")
    return {
        "ticketNo": Ticket.ticket_no,
        "ticket_no": Ticket.ticket_no,
        "title": Ticket.title,
        "status": Ticket.status,
        "processStatus": process_status_expr,
        "process_status": process_status_expr,
        "processingConclusionStatus": processing_conclusion_expr,
        "processing_conclusion_status": processing_conclusion_expr,
        "project": Ticket.merchant_name,
        "projectName": Ticket.merchant_name,
        "project_name": Ticket.merchant_name,
        "moduleName": Ticket.module_name,
        "module_name": Ticket.module_name,
        "categoryName": Ticket.category_name,
        "category_name": Ticket.category_name,
        "issueType": Ticket.issue_type_name,
        "issueTypeId": Ticket.issue_type_id,
        "issue_type_id": Ticket.issue_type_id,
        "issueTypeName": Ticket.issue_type_name,
        "issue_type_name": Ticket.issue_type_name,
        "isProblem": Ticket.is_problem,
        "is_problem": Ticket.is_problem,
        "rootCauseType": Ticket.root_cause_type,
        "root_cause_type": Ticket.root_cause_type,
        "solutionType": Ticket.solution_type,
        "solution_type": Ticket.solution_type,
        "resolution": Ticket.resolution_name,
        "resolutionCode": Ticket.resolution_code,
        "resolution_code": Ticket.resolution_code,
        "resolutionName": Ticket.resolution_name,
        "resolution_name": Ticket.resolution_name,
        "problemPattern": Ticket.problem_pattern_name,
        "problemPatternCode": Ticket.problem_pattern_code,
        "problem_pattern_code": Ticket.problem_pattern_code,
        "problemPatternName": Ticket.problem_pattern_name,
        "problem_pattern_name": Ticket.problem_pattern_name,
        "issueId": Ticket.issue_id,
        "issue_id": Ticket.issue_id,
        "issueRelationType": Ticket.issue_relation_type,
        "issue_relation_type": Ticket.issue_relation_type,
        "issueConfirmed": Ticket.issue_confirmed,
        "issue_confirmed": Ticket.issue_confirmed,
        "affectedVersionId": Ticket.affected_version_id,
        "affected_version_id": Ticket.affected_version_id,
        "plannedFixVersionId": Ticket.planned_fix_version_id,
        "planned_fix_version_id": Ticket.planned_fix_version_id,
        "fixedVersionId": Ticket.fixed_version_id,
        "fixed_version_id": Ticket.fixed_version_id,
        "releasedVersionId": Ticket.released_version_id,
        "released_version_id": Ticket.released_version_id,
        "customerPriority": Ticket.customer_priority,
        "customer_priority": Ticket.customer_priority,
        "internalPriority": Ticket.internal_priority,
        "internal_priority": Ticket.internal_priority,
        "source": Ticket.source,
        "reporterName": Ticket.reporter_name,
        "reporter_name": Ticket.reporter_name,
        "firstLineAssigneeName": Ticket.first_line_assignee_name,
        "first_line_assignee_name": Ticket.first_line_assignee_name,
        "internalOwnerName": Ticket.internal_owner_name,
        "internal_owner_name": Ticket.internal_owner_name,
        "currentAssigneeName": Ticket.current_assignee_name,
        "current_assignee_name": Ticket.current_assignee_name,
        "submitTime": submit_time_expr,
        "submit_time": submit_time_expr,
        "createTime": Ticket.create_time,
        "create_time": Ticket.create_time,
        "updateTime": Ticket.update_time,
        "update_time": Ticket.update_time,
        "closedAt": Ticket.closed_at,
        "closed_at": Ticket.closed_at,
        "resolvedAt": Ticket.resolved_at,
        "resolved_at": Ticket.resolved_at,
        "firstResponseAt": Ticket.first_response_at,
        "first_response_at": Ticket.first_response_at,
        "processedAt": Ticket.processed_at,
        "processed_at": Ticket.processed_at,
        "releasedAt": Ticket.released_at,
        "released_at": Ticket.released_at,
        "verifiedAt": Ticket.verified_at,
        "verified_at": Ticket.verified_at,
        "totalProcessSeconds": Ticket.total_process_seconds,
        "total_process_seconds": Ticket.total_process_seconds,
    }


def _build_ticket_order_by(query: TicketQueryModel, submit_time_expr, latest_log_status, latest_ai_status) -> list:
    """
    根据查询参数构造工单列表排序表达式。
    :param query: 工单查询参数
    :param submit_time_expr: 提交时间 SQL 表达式
    :param latest_log_status: 最新日志拉取状态表达式
    :param latest_ai_status: 最新 AI 分析状态表达式
    :return: SQLAlchemy order_by 表达式列表
    """
    sort_map = _ticket_sort_expression_map(submit_time_expr, latest_log_status, latest_ai_status)
    sort_field = str(query.sort_field or "submitTime").strip() or "submitTime"
    sort_expr = sort_map.get(sort_field)
    if sort_expr is None:
        sort_expr = sort_map["submitTime"]
    sort_order = _normalize_ticket_sort_order(query.sort_order)
    primary_order = sort_expr.asc() if sort_order == "asc" else sort_expr.desc()
    return [primary_order, Ticket.ticket_id.desc()]


def _resolve_module_ids_by_codes(
    db: Session,
    module_codes: list[str],
    project_ids: list[int] | None = None,
) -> list[int]:
    """
    根据模块业务码解析模块ID列表，支持按项目范围收敛。
    :param db: 数据库会话
    :param module_codes: 模块业务码列表
    :param project_ids: 可选项目ID列表
    :return: 命中的模块ID列表
    """
    normalized_codes = [str(item or "").strip() for item in module_codes if str(item or "").strip()]
    if not normalized_codes:
        return []
    query = db.query(HrmModule.module_id).filter(
        HrmModule.status == QtrDataStatusEnum.normal.value,
        HrmModule.module_code.in_(normalized_codes),
    )
    if project_ids:
        query = query.filter(HrmModule.project_id.in_(project_ids))
    return [row[0] for row in query.distinct().all() if row[0]]


async def _resolve_module_ids_by_codes_async(
    db: AsyncSession,
    module_codes: list[str],
    project_ids: list[int] | None = None,
) -> list[int]:
    """根据模块业务码解析模块ID列表（异步版，供统计链路 async 查询使用）。"""
    normalized_codes = [str(item or "").strip() for item in module_codes if str(item or "").strip()]
    if not normalized_codes:
        return []
    stmt = select(HrmModule.module_id).where(
        HrmModule.status == QtrDataStatusEnum.normal.value,
        HrmModule.module_code.in_(normalized_codes),
    )
    if project_ids:
        stmt = stmt.where(HrmModule.project_id.in_(project_ids))
    rows = (await db.execute(stmt.distinct())).all()
    return [row[0] for row in rows if row[0]]


def _handling_scope_filter(scope: str | None):
    """仅在已识别的直连来源中筛选，未判定和明确无需处理分别展示。"""
    if not scope:
        return True
    external = Ticket.extra_data["external_sync"]["sourceSystem"].as_string().in_(["snow_pull", "sg_pull"])
    required = Ticket.extra_data["external_field_mapping"]["handlingRequired"].as_boolean()
    if scope == "returned":
        return external & (Ticket.extra_data["internal_status_sync"]["reentryCount"].as_integer() > 0)
    if scope == "unknown":
        return external & required.is_(None)
    return external & required.is_(scope == "required")


class TicketDao:
    # 内置非终态状态清单（人员池负载统计默认口径）：六个工作态；
    # 调用方可用 non_terminal_statuses 参数覆盖（如阿里云扩展码 handle_one 等）
    DEFAULT_NON_TERMINAL_STATUSES = (
        "pending",
        "processing",
        "wait_user",
        "wait_dev",
        "wait_release",
        "wait_verify",
    )

    @classmethod
    def count_pending_by_assignees(
        cls,
        db: Session,
        *,
        assignee_ids: list[int],
        non_terminal_statuses: list[str] | None = None,
    ) -> dict[int, int]:
        """
        按当前处理人统计待处理（非终态）工单数（人员池负载均衡选人用）。

        只统计 current_assignee_id 有值的单（纯邮箱外部人 id 为空不参与计数，
        池成员要求为系统人员库用户，口径一致）；del_flag=0 过滤已删除单；
        非终态清单由调用方传入（空则用内置六个工作态默认）。

        :param db: 同步数据库会话。
        :param assignee_ids: 处理人用户 ID 列表（池成员）。
        :param non_terminal_statuses: 非终态状态码清单；空用内置默认。
        :return: {处理人ID: 待处理工单数}；未出现在结果中的成员计 0。
        """
        from sqlalchemy import func

        from modules.ticket.util.sync_util import SyncUtil

        ids = [int(item) for item in (assignee_ids or []) if SyncUtil.safe_int(item)]
        if not ids:
            return {}
        statuses = [str(item or "").strip() for item in (non_terminal_statuses or []) if str(item or "").strip()]
        effective_statuses = statuses or list(cls.DEFAULT_NON_TERMINAL_STATUSES)
        rows = (
            db.query(Ticket.current_assignee_id, func.count(Ticket.ticket_id))
            .filter(
                Ticket.del_flag == "0",
                Ticket.current_assignee_id.in_(ids),
                Ticket.status.in_(effective_statuses),
            )
            .group_by(Ticket.current_assignee_id)
            .all()
        )
        return {int(row[0]): int(row[1] or 0) for row in rows if row[0] is not None}

    @classmethod
    def get_module_code_by_id(cls, db: Session, module_id: int | None) -> str:
        """根据系统模块 ID 查询模块 Code，供已入库工单的关注范围判定使用。"""
        if not module_id:
            return ""
        value = (
            db.query(HrmModule.module_code)
            .filter(HrmModule.module_id == int(module_id), HrmModule.status == QtrDataStatusEnum.normal.value)
            .scalar()
        )
        return str(value or "").strip()

    @classmethod
    def resolve_module_ids_by_scope(
        cls,
        db: Session,
        *,
        module_ids: list[int] | None,
        module_codes: list[str] | None,
        module_name_includes: list[str] | None,
    ) -> list[int]:
        """
        按精确模块 ID、模块 Code 与模块名称关键字解析统计可用的模块 ID。

        :param db: 数据库会话。
        :param module_ids: 已配置的精确模块 ID。
        :param module_codes: 已配置的精确模块 Code。
        :param module_name_includes: 模块名称包含关键字。
        :return: 去重后的模块 ID 列表；没有匹配项时返回空列表。
        """
        resolved_ids: set[int] = set()
        for item in module_ids or []:
            try:
                module_id = int(item)
            except (TypeError, ValueError):
                continue
            if module_id > 0:
                resolved_ids.add(module_id)
        module_codes = {str(item or "").strip().casefold() for item in (module_codes or []) if str(item or "").strip()}
        keywords = [
            str(item or "").strip().casefold() for item in (module_name_includes or []) if str(item or "").strip()
        ]
        if not module_codes and not keywords:
            return sorted(resolved_ids)
        module_rows = (
            db.query(HrmModule.module_id, HrmModule.module_name, HrmModule.module_code)
            .filter(HrmModule.status == QtrDataStatusEnum.normal.value)
            .all()
        )
        for module_id, module_name, module_code in module_rows:
            normalized_name = str(module_name or "").strip().casefold()
            normalized_code = str(module_code or "").strip().casefold()
            if normalized_code in module_codes or (
                normalized_name and any(keyword in normalized_name for keyword in keywords)
            ):
                resolved_ids.add(int(module_id))
        return sorted(resolved_ids)

    @classmethod
    async def resolve_module_ids_by_scope_async(
        cls,
        db: AsyncSession,
        *,
        module_ids: list[int] | None,
        module_codes: list[str] | None,
        module_name_includes: list[str] | None,
    ) -> list[int]:
        """按精确模块 ID、Code 与名称关键字解析统计可用模块 ID（异步主方法，语义与同步版一致）。"""
        resolved_ids: set[int] = set()
        for item in module_ids or []:
            try:
                module_id = int(item)
            except (TypeError, ValueError):
                continue
            if module_id > 0:
                resolved_ids.add(module_id)
        module_codes = {str(item or "").strip().casefold() for item in (module_codes or []) if str(item or "").strip()}
        keywords = [
            str(item or "").strip().casefold() for item in (module_name_includes or []) if str(item or "").strip()
        ]
        if not module_codes and not keywords:
            return sorted(resolved_ids)
        stmt = select(HrmModule.module_id, HrmModule.module_name, HrmModule.module_code).where(
            HrmModule.status == QtrDataStatusEnum.normal.value
        )
        module_rows = (await db.execute(stmt)).all()
        for module_id, module_name, module_code in module_rows:
            normalized_name = str(module_name or "").strip().casefold()
            normalized_code = str(module_code or "").strip().casefold()
            if normalized_code in module_codes or (
                normalized_name and any(keyword in normalized_name for keyword in keywords)
            ):
                resolved_ids.add(int(module_id))
        return sorted(resolved_ids)

    """
    工单模块数据库访问层。
    """

    @classmethod
    async def get_ticket_by_id(cls, db: AsyncSession, ticket_id: int) -> Ticket | None:
        """
        根据工单ID获取未删除工单。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 工单对象
        """
        stmt = select(Ticket).where(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_ticket_by_id_sync(cls, db: Session, ticket_id: int) -> Ticket | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(Ticket).filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0").first()

    @classmethod
    def get_ticket_for_update_sync(cls, db: Session, ticket_id: int) -> Ticket | None:
        """按主键锁定并刷新工单行，供短事务域内合并 JSON 更新使用。"""
        return (
            db.query(Ticket)
            .filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
            .populate_existing()
            .with_for_update()
            .first()
        )

    @classmethod
    async def get_ticket_by_no(cls, db: AsyncSession, ticket_no: str) -> Ticket | None:
        """
        根据工单编号获取未删除工单。
        :param db: 数据库会话
        :param ticket_no: 工单编号
        :return: 工单对象
        """
        stmt = select(Ticket).where(Ticket.ticket_no == ticket_no, Ticket.del_flag == "0")
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_ticket_by_no_sync(cls, db: Session, ticket_no: str) -> Ticket | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(Ticket).filter(Ticket.ticket_no == ticket_no, Ticket.del_flag == "0").first()

    @classmethod
    def get_ticket_by_source_record_sync(cls, db: Session, source_system: str, record_id: str) -> Ticket | None:
        """
        按外部来源系统与来源记录 ID 查询工单（同步链路变体）。

        用于 ServiceNow 拉取的双层查找辅助层：ticketNo 查不到时按 sys_id 兜底，
        识别 SN 侧改号场景，避免同一条外部单在内部重复建单。
        JSON 路径走 MySQL JSON_EXTRACT，external_sync 元数据由同步管线写入。

        :param db: 同步链路数据库会话。
        :param source_system: 来源系统标识（如 snow_pull）。
        :param record_id: 外部记录 ID（如 ServiceNow sys_id）。
        :return: 命中的工单或 None。
        """
        if not source_system or not record_id:
            return None
        return (
            db.query(Ticket)
            .filter(
                Ticket.del_flag == "0",
                Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == source_system,
                Ticket.extra_data["external_sync"]["sourceRecordId"].as_string() == record_id,
            )
            .first()
        )

    @classmethod
    async def get_existing_ticket_nos(cls, db: AsyncSession, ticket_nos: list[str]) -> set[str]:
        """
        批量查询已存在的工单编号。
        :param db: 数据库会话
        :param ticket_nos: 工单编号列表
        :return: 已存在工单编号集合
        """
        if not ticket_nos:
            return set()
        rows = (await db.execute(select(Ticket.ticket_no).where(Ticket.ticket_no.in_(ticket_nos)))).all()
        return {row[0] for row in rows}


    @classmethod
    async def list_tickets_by_nos(cls, db: AsyncSession, ticket_nos: list[str]) -> list[Ticket]:
        """
        按工单编号批量查询未删除工单，用于手工重建等面向业务编号的入口。
        :param db: 数据库会话
        :param ticket_nos: 工单编号列表
        :return: 未删除工单列表
        """
        if not ticket_nos:
            return []
        stmt = select(Ticket).where(Ticket.del_flag == "0", Ticket.ticket_no.in_(ticket_nos))
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    def list_tickets_by_nos_sync(cls, db: Session, ticket_nos: list[str]) -> list[Ticket]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if not ticket_nos:
            return []
        return db.query(Ticket).filter(Ticket.del_flag == "0", Ticket.ticket_no.in_(ticket_nos)).all()

    @classmethod
    async def get_ticket_list(cls, db: AsyncSession, query: TicketQueryModel):
        """
        根据查询条件分页获取工单列表。
        :param db: 数据库会话
        :param query: 工单查询参数
        :return: 分页结果或列表
        """
        begin_time = _date_start(query.begin_time)
        end_time = _date_end(query.end_time)
        submit_begin_time = _date_start(query.submit_begin_time)
        submit_end_time = _date_end(query.submit_end_time)
        processed_begin_time = _date_start(query.processed_begin_time)
        processed_end_time = _date_end(query.processed_end_time)
        ticket_no = str(query.ticket_no or "").strip()
        status_values = _normalize_text_list(query.statuses) or _normalize_text_list(query.status)
        process_status_values = _normalize_text_list(query.process_statuses) or _normalize_text_list(
            query.process_status
        )
        project_ids = _normalize_int_list(query.project_ids) or _normalize_int_list(query.project_id)
        module_ids = _normalize_int_list(query.module_ids) or _normalize_int_list(query.module_id)
        module_codes = _normalize_text_list(query.module_codes) or _normalize_text_list(query.module_code)
        issue_type_ids = _normalize_text_list(query.issue_type_ids) or _normalize_text_list(query.issue_type_id)
        is_problem_values = _normalize_bool_list(query.is_problems)
        if not is_problem_values and query.is_problem is not None:
            is_problem_values = [query.is_problem]
        root_cause_types = _normalize_text_list(query.root_cause_types) or _normalize_text_list(query.root_cause_type)
        solution_types = _normalize_text_list(query.solution_types) or _normalize_text_list(query.solution_type)
        resolution_codes = _normalize_text_list(query.resolution_codes) or _normalize_text_list(query.resolution_code)
        problem_pattern_codes = _normalize_text_list(query.problem_pattern_codes) or _normalize_text_list(
            query.problem_pattern_code
        )
        internal_priorities = _normalize_text_list(query.internal_priorities) or _normalize_text_list(
            query.internal_priority
        )
        # 人员 ID 筛选改用 _person_id_filter（支持哨兵值 "none" 表示人员为空），不再预归一化。
        ticket_ids = _normalize_int_list(query.ticket_ids)
        latest_log_status = _latest_log_pull_status_expr(Ticket.ticket_id)
        latest_ai_status = _latest_ai_status_expr(Ticket.ticket_id)
        # 列表提交时间已完成主表回填，筛选和排序只使用可索引的 submit_time。
        submit_time_expr = Ticket.submit_time
        ticket_stmt = (
            select(Ticket)
            .where(
                Ticket.del_flag == "0",
                Ticket.ticket_no.like(f"{ticket_no}%") if ticket_no else True,
                Ticket.title.like(f"%{query.title}%") if query.title else True,
                _handling_scope_filter(getattr(query, "handling_scope", None)),
                Ticket.status.in_(status_values) if status_values else True,
                Ticket.project_id.in_(project_ids) if project_ids else True,
                Ticket.module_id.in_(module_ids) if module_ids else True,
                Ticket.module_code.in_(module_codes) if module_codes else True,
                Ticket.category_id == query.category_id if query.category_id else True,
                Ticket.issue_type_id.in_(issue_type_ids) if issue_type_ids else True,
                Ticket.issue_type_name.like(f"%{query.issue_type_name}%") if query.issue_type_name else True,
                Ticket.is_problem.in_(is_problem_values) if is_problem_values else True,
                Ticket.root_cause_type.in_(root_cause_types) if root_cause_types else True,
                Ticket.solution_type.in_(solution_types) if solution_types else True,
                Ticket.resolution_code.in_(resolution_codes) if resolution_codes else True,
                Ticket.resolution_name.like(f"%{query.resolution_name}%") if query.resolution_name else True,
                Ticket.problem_pattern_code.in_(problem_pattern_codes) if problem_pattern_codes else True,
                Ticket.problem_pattern_name.like(f"%{query.problem_pattern_name}%")
                if query.problem_pattern_name
                else True,
                Ticket.customer_priority == query.customer_priority if query.customer_priority else True,
                Ticket.internal_priority.in_(internal_priorities) if internal_priorities else True,
                Ticket.source == query.source if query.source else True,
                _person_id_filter(Ticket.current_assignee_id, query.current_assignee_ids)
                if (query.current_assignee_ids or query.current_assignee_id)
                else True,
                Ticket.current_assignee_name.like(f"%{query.current_assignee_name}%")
                if query.current_assignee_name
                else True,
                _person_id_filter(Ticket.first_line_assignee_id, query.first_line_assignee_ids)
                if (query.first_line_assignee_ids or query.first_line_assignee_id)
                else True,
                Ticket.first_line_assignee_name.like(f"%{query.first_line_assignee_name}%")
                if query.first_line_assignee_name
                else True,
                _person_id_filter(Ticket.internal_owner_id, query.internal_owner_ids)
                if (query.internal_owner_ids or query.internal_owner_id)
                else True,
                Ticket.internal_owner_name.like(f"%{query.internal_owner_name}%")
                if query.internal_owner_name
                else True,
                Ticket.reporter_id == query.reporter_id if query.reporter_id else True,
                Ticket.reporter_name.like(f"%{query.reporter_name}%") if query.reporter_name else True,
                Ticket.ticket_id.in_(ticket_ids) if ticket_ids else True,
                Ticket.create_time >= begin_time if begin_time else True,
                Ticket.create_time <= end_time if end_time else True,
                submit_time_expr >= submit_begin_time if submit_begin_time else True,
                submit_time_expr <= submit_end_time if submit_end_time else True,
                _build_processing_conclusion_filter(query.processing_conclusion_status),
                Ticket.processed_at >= processed_begin_time if processed_begin_time else True,
                Ticket.processed_at <= processed_end_time if processed_end_time else True,
                Ticket.affected_version_id == query.affected_version_id if query.affected_version_id else True,
                Ticket.planned_fix_version_id == query.planned_fix_version_id if query.planned_fix_version_id else True,
                Ticket.fixed_version_id == query.fixed_version_id if query.fixed_version_id else True,
                Ticket.released_version_id == query.released_version_id if query.released_version_id else True,
            )
            .where(_build_ticket_process_statuses_filter(latest_log_status, latest_ai_status, process_status_values))
            .where(
                or_(
                    # 关键字同时命中工单编号（含外部工单号，外部同步工单的 ticket_no 即外部编号）
                    Ticket.ticket_no.like(f"%{query.keyword}%"),
                    Ticket.title.like(f"%{query.keyword}%"),
                    Ticket.description.like(f"%{query.keyword}%"),
                    Ticket.root_cause.like(f"%{query.keyword}%"),
                    Ticket.solution.like(f"%{query.keyword}%"),
                )
                if query.keyword
                else True
            )
            .order_by(*_build_ticket_order_by(query, submit_time_expr, latest_log_status, latest_ai_status))
        )
        return await AsyncPageUtil.paginate(db, ticket_stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    def get_ticket_list_sync(cls, db: Session, query: TicketQueryModel):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        begin_time = _date_start(query.begin_time)
        end_time = _date_end(query.end_time)
        submit_begin_time = _date_start(query.submit_begin_time)
        submit_end_time = _date_end(query.submit_end_time)
        processed_begin_time = _date_start(query.processed_begin_time)
        processed_end_time = _date_end(query.processed_end_time)
        ticket_no = str(query.ticket_no or "").strip()
        status_values = _normalize_text_list(query.statuses) or _normalize_text_list(query.status)
        process_status_values = _normalize_text_list(query.process_statuses) or _normalize_text_list(
            query.process_status
        )
        project_ids = _normalize_int_list(query.project_ids) or _normalize_int_list(query.project_id)
        module_ids = _normalize_int_list(query.module_ids) or _normalize_int_list(query.module_id)
        module_codes = _normalize_text_list(query.module_codes) or _normalize_text_list(query.module_code)
        issue_type_ids = _normalize_text_list(query.issue_type_ids) or _normalize_text_list(query.issue_type_id)
        is_problem_values = _normalize_bool_list(query.is_problems)
        if not is_problem_values and query.is_problem is not None:
            is_problem_values = [query.is_problem]
        root_cause_types = _normalize_text_list(query.root_cause_types) or _normalize_text_list(query.root_cause_type)
        solution_types = _normalize_text_list(query.solution_types) or _normalize_text_list(query.solution_type)
        resolution_codes = _normalize_text_list(query.resolution_codes) or _normalize_text_list(query.resolution_code)
        problem_pattern_codes = _normalize_text_list(query.problem_pattern_codes) or _normalize_text_list(
            query.problem_pattern_code
        )
        internal_priorities = _normalize_text_list(query.internal_priorities) or _normalize_text_list(
            query.internal_priority
        )
        # 人员 ID 筛选改用 _person_id_filter（支持哨兵值 "none" 表示人员为空），不再预归一化。
        ticket_ids = _normalize_int_list(query.ticket_ids)
        latest_log_status = _latest_log_pull_status_expr(Ticket.ticket_id)
        latest_ai_status = _latest_ai_status_expr(Ticket.ticket_id)
        # 列表提交时间已完成主表回填，筛选和排序只使用可索引的 submit_time。
        submit_time_expr = Ticket.submit_time
        ticket_stmt = (
            select(Ticket)
            .where(
                Ticket.del_flag == "0",
                Ticket.ticket_no.like(f"{ticket_no}%") if ticket_no else True,
                Ticket.title.like(f"%{query.title}%") if query.title else True,
                _handling_scope_filter(getattr(query, "handling_scope", None)),
                Ticket.status.in_(status_values) if status_values else True,
                Ticket.project_id.in_(project_ids) if project_ids else True,
                Ticket.module_id.in_(module_ids) if module_ids else True,
                Ticket.module_code.in_(module_codes) if module_codes else True,
                Ticket.category_id == query.category_id if query.category_id else True,
                Ticket.issue_type_id.in_(issue_type_ids) if issue_type_ids else True,
                Ticket.issue_type_name.like(f"%{query.issue_type_name}%") if query.issue_type_name else True,
                Ticket.is_problem.in_(is_problem_values) if is_problem_values else True,
                Ticket.root_cause_type.in_(root_cause_types) if root_cause_types else True,
                Ticket.solution_type.in_(solution_types) if solution_types else True,
                Ticket.resolution_code.in_(resolution_codes) if resolution_codes else True,
                Ticket.resolution_name.like(f"%{query.resolution_name}%") if query.resolution_name else True,
                Ticket.problem_pattern_code.in_(problem_pattern_codes) if problem_pattern_codes else True,
                Ticket.problem_pattern_name.like(f"%{query.problem_pattern_name}%")
                if query.problem_pattern_name
                else True,
                Ticket.customer_priority == query.customer_priority if query.customer_priority else True,
                Ticket.internal_priority.in_(internal_priorities) if internal_priorities else True,
                Ticket.source == query.source if query.source else True,
                _person_id_filter(Ticket.current_assignee_id, query.current_assignee_ids)
                if (query.current_assignee_ids or query.current_assignee_id)
                else True,
                Ticket.current_assignee_name.like(f"%{query.current_assignee_name}%")
                if query.current_assignee_name
                else True,
                _person_id_filter(Ticket.first_line_assignee_id, query.first_line_assignee_ids)
                if (query.first_line_assignee_ids or query.first_line_assignee_id)
                else True,
                Ticket.first_line_assignee_name.like(f"%{query.first_line_assignee_name}%")
                if query.first_line_assignee_name
                else True,
                _person_id_filter(Ticket.internal_owner_id, query.internal_owner_ids)
                if (query.internal_owner_ids or query.internal_owner_id)
                else True,
                Ticket.internal_owner_name.like(f"%{query.internal_owner_name}%")
                if query.internal_owner_name
                else True,
                Ticket.reporter_id == query.reporter_id if query.reporter_id else True,
                Ticket.reporter_name.like(f"%{query.reporter_name}%") if query.reporter_name else True,
                Ticket.ticket_id.in_(ticket_ids) if ticket_ids else True,
                Ticket.create_time >= begin_time if begin_time else True,
                Ticket.create_time <= end_time if end_time else True,
                submit_time_expr >= submit_begin_time if submit_begin_time else True,
                submit_time_expr <= submit_end_time if submit_end_time else True,
                _build_processing_conclusion_filter(query.processing_conclusion_status),
                Ticket.processed_at >= processed_begin_time if processed_begin_time else True,
                Ticket.processed_at <= processed_end_time if processed_end_time else True,
                Ticket.affected_version_id == query.affected_version_id if query.affected_version_id else True,
                Ticket.planned_fix_version_id == query.planned_fix_version_id if query.planned_fix_version_id else True,
                Ticket.fixed_version_id == query.fixed_version_id if query.fixed_version_id else True,
                Ticket.released_version_id == query.released_version_id if query.released_version_id else True,
            )
            .where(_build_ticket_process_statuses_filter(latest_log_status, latest_ai_status, process_status_values))
            .where(
                or_(
                    # 关键字同时命中工单编号（含外部工单号，外部同步工单的 ticket_no 即外部编号）
                    Ticket.ticket_no.like(f"%{query.keyword}%"),
                    Ticket.title.like(f"%{query.keyword}%"),
                    Ticket.description.like(f"%{query.keyword}%"),
                    Ticket.root_cause.like(f"%{query.keyword}%"),
                    Ticket.solution.like(f"%{query.keyword}%"),
                )
                if query.keyword
                else True
            )
            .order_by(*_build_ticket_order_by(query, submit_time_expr, latest_log_status, latest_ai_status))
        )
        # 同步链路手动分页：语义与 PageUtil.paginate 保持一致（is_page=False 返回全部行）。
        if not query.is_page:
            rows = db.execute(ticket_stmt).scalars().all()
            return CamelCaseUtil.transform_result(rows)
        total = db.execute(select(func.count()).select_from(ticket_stmt.order_by(None).subquery())).scalar() or 0
        page_rows = (
            db.execute(
                ticket_stmt.limit(query.page_size).offset((query.page_num - 1) * query.page_size)
            )
            .scalars()
            .all()
        )
        # 注意：PageResponseModel 未声明 pages/page_current 字段，pydantic v2 下
        # 属性赋值会抛 ValueError；分页语义已由 page_num/page_size/has_next 完整表达。
        return PageResponseModel(
            rows=CamelCaseUtil.transform_result(page_rows),
            page_num=query.page_num,
            page_size=query.page_size,
            has_next=total > query.page_num * query.page_size,
            total=total,
        )


    @classmethod
    async def get_tickets_for_sync_async(
        cls,
        db: AsyncSession,
        *,
        consumer: str,
        limit: int = 50,
        include_closed: bool = True,
    ) -> list[Ticket]:
        """按消费者拉取未同步或存在新版本的工单（异步版：分页扫描逐页 await 查询）。"""
        safe_limit = min(max(int(limit or 50), 1), 200)
        base_query = select(Ticket).where(Ticket.del_flag == "0")
        if not include_closed:
            base_query = base_query.where(
                ~Ticket.status.in_(
                    [
                        "closed",
                        "rejected",
                        "non_problem",
                        "design_as_expected",
                        "user_misoperation",
                        "duplicated",
                    ]
                )
            )
        result: list[Ticket] = []
        consumer_key = str(consumer or "").strip()
        pulled_retry_seconds = 30 * 60
        now = datetime.now()
        scan_offset = 0
        scan_limit = max(safe_limit * 4, 200)
        ordered_query = base_query.order_by(Ticket.update_time.asc(), Ticket.create_time.asc())
        while len(result) < safe_limit:
            page = await db.scalars(ordered_query.offset(scan_offset).limit(scan_limit))
            rows = list(page.all())
            if not rows:
                break
            scan_offset += len(rows)
            for ticket in rows:
                extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
                sync_meta = extra_data.get("external_sync") if isinstance(extra_data.get("external_sync"), dict) else {}
                state = sync_meta.get("sync_state") if isinstance(sync_meta.get("sync_state"), dict) else {}
                publish_status = str(state.get("publish_status") or "").strip()
                if not bool(state.get("publish_ready", True)) and publish_status != "processing_ai":
                    continue
                consumers = state.get("consumers") if isinstance(state.get("consumers"), dict) else {}
                consumer_state = consumers.get(consumer_key) if isinstance(consumers.get(consumer_key), dict) else {}
                current_revision = int(sync_meta.get("revision") or 0)
                delivered_revision = int(consumer_state.get("delivered_revision") or 0)
                consumer_status = str(consumer_state.get("status") or "").strip().lower()
                last_revision = int(consumer_state.get("last_revision") or 0)
                last_pulled_at = _parse_sync_time(consumer_state.get("delivered_at") or state.get("last_pulled_at"))
                pulled_active = (
                    consumer_status == "pulled"
                    and last_revision == current_revision
                    and last_pulled_at is not None
                    and (now - last_pulled_at).total_seconds() < pulled_retry_seconds
                )
                pulled_expired = (
                    consumer_status == "pulled"
                    and last_revision == current_revision
                    and (last_pulled_at is None or (now - last_pulled_at).total_seconds() >= pulled_retry_seconds)
                )
                should_return_ticket = (delivered_revision < current_revision and not pulled_active) or pulled_expired
                if current_revision > 0 and should_return_ticket:
                    result.append(ticket)
                if len(result) >= safe_limit:
                    break
            if len(rows) < scan_limit:
                break
        return result

    @classmethod
    async def add_ticket(cls, db: AsyncSession, ticket: Ticket) -> Ticket:
        """
        新增工单。
        :param db: 数据库会话
        :param ticket: 工单对象
        :return: 新增后的工单对象
        """
        db.add(ticket)
        await db.flush()
        return ticket

    @classmethod
    def add_ticket_sync(cls, db: Session, ticket: Ticket) -> Ticket:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(ticket)
        db.flush()
        return ticket

    @classmethod
    def get_tickets_by_ids(cls, db: Session, ticket_ids: list[int]) -> list[Ticket]:
        """
        根据工单ID列表查询未删除工单。
        :param db: 数据库会话
        :param ticket_ids: 工单ID列表
        :return: 工单列表
        """
        if not ticket_ids:
            return []
        return db.query(Ticket).filter(Ticket.del_flag == "0", Ticket.ticket_id.in_(ticket_ids)).all()

    @classmethod
    async def update_ticket(cls, db: AsyncSession, ticket_id: int, data: dict) -> None:
        """
        更新工单字段。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param data: 待更新字段
        :return: 无
        """
        await db.execute(update(Ticket).where(Ticket.ticket_id == ticket_id).values(**data))

    @classmethod
    def update_ticket_sync(cls, db: Session, ticket_id: int, data: dict) -> None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.query(Ticket).filter(Ticket.ticket_id == ticket_id).update(data)

    @classmethod
    async def delete_ticket(cls, db: AsyncSession, ticket_id: int, data: dict) -> None:
        """
        软删除工单。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param data: 删除标记和审计字段
        :return: 无
        """
        await db.execute(update(Ticket).where(Ticket.ticket_id == ticket_id).values(**data))

    @classmethod
    async def delete_embedding_records_by_object_id(cls, db: AsyncSession, object_id: int) -> int:
        """
        删除指定对象的全部向量记录（所有用途/模型/版本一并清理）。

        工单软删除联动调用：保留向量行会在孤儿清扫与本地扫描中反复成为噪声。
        :param db: 数据库会话
        :param object_id: 对象ID（工单ID）
        :return: 删除行数
        """
        result = await db.execute(
            delete(EmbeddingRecord).where(
                EmbeddingRecord.object_type == "ticket", EmbeddingRecord.object_id == object_id
            )
        )
        return result.rowcount or 0

    @classmethod
    def list_orphan_embedding_object_ids(cls, db: Session, limit: int = 500, offset: int = 0) -> list[int]:
        """
        分页查询向量记录中工单已不存在的孤儿对象ID（左连接 ticket 表反查）。

        供兜底重建任务的孤儿清扫步骤使用：迁移整表替换、物理清理工单等场景
        产生的向量残留，重建任务只补缺失不删孤儿，需在此显式识别。
        :param db: 数据库会话
        :param limit: 每页数量
        :param offset: 偏移量
        :return: 孤儿工单ID列表（按ID排序，保证分页稳定）
        """
        rows = (
            db.query(EmbeddingRecord.object_id)
            .outerjoin(Ticket, Ticket.ticket_id == EmbeddingRecord.object_id)
            .filter(
                EmbeddingRecord.object_type == "ticket",
                Ticket.ticket_id.is_(None),
            )
            .order_by(EmbeddingRecord.object_id.asc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return [int(row[0]) for row in rows]

    @classmethod
    def count_orphan_embedding_objects(cls, db: Session) -> int:
        """
        统计向量记录中工单已不存在的孤儿对象数量（去重后）。
        :param db: 数据库会话
        :return: 孤儿工单数
        """
        return int(
            (
                db.query(func.count(func.distinct(EmbeddingRecord.object_id)))
                .outerjoin(Ticket, Ticket.ticket_id == EmbeddingRecord.object_id)
                .filter(
                    EmbeddingRecord.object_type == "ticket",
                    Ticket.ticket_id.is_(None),
                )
                .scalar()
            )
            or 0
        )

    @classmethod
    async def list_orphan_embedding_object_ids_async(
        cls, db: AsyncSession, limit: int = 500, offset: int = 0
    ) -> list[int]:
        """
        分页查询向量记录中工单已不存在的孤儿对象ID（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param limit: 每页数量
        :param offset: 偏移量
        :return: 孤儿工单ID列表（按ID排序，保证分页稳定）
        """
        stmt = (
            select(EmbeddingRecord.object_id)
            .outerjoin(Ticket, Ticket.ticket_id == EmbeddingRecord.object_id)
            .where(
                EmbeddingRecord.object_type == "ticket",
                Ticket.ticket_id.is_(None),
            )
            .order_by(EmbeddingRecord.object_id.asc())
            .offset(offset)
            .limit(limit)
        )
        rows = (await db.execute(stmt)).all()
        return [int(row[0]) for row in rows]

    @classmethod
    async def count_orphan_embedding_objects_async(cls, db: AsyncSession) -> int:
        """
        统计向量记录中工单已不存在的孤儿对象数量（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 孤儿工单数
        """
        stmt = (
            select(func.count(func.distinct(EmbeddingRecord.object_id)))
            .outerjoin(Ticket, Ticket.ticket_id == EmbeddingRecord.object_id)
            .where(
                EmbeddingRecord.object_type == "ticket",
                Ticket.ticket_id.is_(None),
            )
        )
        return int((await db.execute(stmt)).scalar() or 0)

    @classmethod
    async def delete_embedding_records_by_object_ids_async(cls, db: AsyncSession, object_ids: list[int]) -> int:
        """
        按对象ID列表批量删除向量记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param object_ids: 对象ID列表
        :return: 删除行数
        """
        if not object_ids:
            return 0
        result = await db.execute(
            delete(EmbeddingRecord).where(
                EmbeddingRecord.object_type == "ticket", EmbeddingRecord.object_id.in_(object_ids)
            )
        )
        return result.rowcount or 0

    @classmethod
    def delete_embedding_records_by_object_ids(cls, db: Session, object_ids: list[int]) -> int:
        """
        按对象ID列表批量删除向量记录（孤儿清扫用）。
        :param db: 数据库会话
        :param object_ids: 对象ID列表
        :return: 删除行数
        """
        if not object_ids:
            return 0
        result = db.query(EmbeddingRecord).filter(
            EmbeddingRecord.object_type == "ticket", EmbeddingRecord.object_id.in_(object_ids)
        ).delete(synchronize_session=False)
        return result or 0

    @classmethod
    async def update_tickets_by_ids(cls, db: AsyncSession, ticket_ids: list[int], data: dict) -> int:
        """
        按工单ID列表批量更新字段。
        :param db: 数据库会话
        :param ticket_ids: 工单ID列表
        :param data: 待更新字段
        :return: 更新行数
        """
        if not ticket_ids:
            return 0
        result = await db.execute(
            update(Ticket).where(Ticket.ticket_id.in_(ticket_ids)).values(**data)
        )
        return result.rowcount or 0

    @classmethod
    async def count_excluded_tickets_async(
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
    ) -> int:
        """
        统计范围内被统计排除的工单数量，用于统计接口返回 excludedCount 指标。

        时间口径与趋势统计一致：按 submit_time 归桶，且只统计 submit_time <= end_time 的工单。
        :param db: 数据库会话
        :param begin_time: 提交开始时间。
        :param end_time: 提交结束时间。
        :param project_ids: 项目ID多选过滤
        :param module_ids: 模块ID多选过滤
        :param module_codes: 模块业务码多选过滤
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param issue_type_ids: 工单类型编码多选过滤
        :param problem_pattern_codes: 细分问题编码多选过滤
        :return: 被排除且落在统计范围内的工单数量
        """
        filters = [
            Ticket.del_flag == "0",
            Ticket.statistics_excluded == true(),
        ]
        submit_time_expr = Ticket.submit_time
        if begin_time:
            filters.append(submit_time_expr >= begin_time)
        if end_time:
            filters.append(submit_time_expr <= end_time)
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        stmt = select(func.count(Ticket.ticket_id)).where(and_(*filters))
        return (await db.execute(stmt)).scalar() or 0

    @classmethod
    def count_excluded_tickets_sync(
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
    ) -> int:
        """统计范围内被统计排除的工单数量（同步链路变体，口径与异步版一致）。"""
        filters = [
            Ticket.del_flag == "0",
            Ticket.statistics_excluded == true(),
        ]
        submit_time_expr = Ticket.submit_time
        if begin_time:
            filters.append(submit_time_expr >= begin_time)
        if end_time:
            filters.append(submit_time_expr <= end_time)
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        return db.query(func.count(Ticket.ticket_id)).filter(and_(*filters)).scalar() or 0


    @classmethod
    async def add_status_history(cls, db: AsyncSession, history: TicketStatusHistory) -> TicketStatusHistory:
        """
        新增状态历史。
        :param db: 数据库会话
        :param history: 状态历史对象
        :return: 状态历史对象
        """
        db.add(history)
        await db.flush()
        return history

    @classmethod
    def add_status_history_sync(cls, db: Session, history: TicketStatusHistory) -> TicketStatusHistory:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(history)
        db.flush()
        return history

    @classmethod
    async def close_open_status_history(cls, db: AsyncSession, ticket_id: int, ended_at: datetime) -> None:
        """
        关闭当前未结束的状态历史并写入停留时长。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param ended_at: 结束时间
        :return: 无
        """
        stmt = (
            select(TicketStatusHistory)
            .where(TicketStatusHistory.ticket_id == ticket_id, TicketStatusHistory.ended_at.is_(None))
            .order_by(TicketStatusHistory.started_at.desc())
            .limit(1)
        )
        current = (await db.execute(stmt)).scalars().first()
        if current:
            current.ended_at = ended_at
            current.duration_seconds = max(int((ended_at - current.started_at).total_seconds()), 0)

    @classmethod
    def close_open_status_history_sync(cls, db: Session, ticket_id: int, ended_at: datetime) -> None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        current = (
            db.query(TicketStatusHistory)
            .filter(TicketStatusHistory.ticket_id == ticket_id, TicketStatusHistory.ended_at.is_(None))
            .order_by(TicketStatusHistory.started_at.desc())
            .first()
        )
        if current:
            current.ended_at = ended_at
            current.duration_seconds = max(int((ended_at - current.started_at).total_seconds()), 0)

    @classmethod
    async def add_assign_history(cls, db: AsyncSession, history: TicketAssignHistory) -> TicketAssignHistory:
        """
        新增指派历史。
        :param db: 数据库会话
        :param history: 指派历史对象
        :return: 指派历史对象
        """
        db.add(history)
        await db.flush()
        return history

    @classmethod
    def add_assign_history_sync(cls, db: Session, history: TicketAssignHistory) -> TicketAssignHistory:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(history)
        db.flush()
        return history

    @classmethod
    async def add_comment(cls, db: AsyncSession, comment: TicketComment) -> TicketComment:
        """
        新增评论。
        :param db: 数据库会话
        :param comment: 评论对象
        :return: 评论对象
        """
        if comment.attachments is not None:
            comment.attachments = _json_safe_value(comment.attachments)
        db.add(comment)
        await db.flush()
        return comment

    @classmethod
    def add_comment_sync(cls, db: Session, comment: TicketComment) -> TicketComment:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if comment.attachments is not None:
            comment.attachments = _json_safe_value(comment.attachments)
        db.add(comment)
        db.flush()
        return comment

    @classmethod
    async def list_comments(cls, db: AsyncSession, ticket_id: int) -> list[TicketComment]:
        """
        查询工单评论列表。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 按创建时间升序排列的评论列表
        """
        stmt = (
            select(TicketComment)
            .where(TicketComment.ticket_id == ticket_id)
            .order_by(TicketComment.create_time.asc(), TicketComment.id.asc())
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    def list_comments_sync(cls, db: Session, ticket_id: int) -> list[TicketComment]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(TicketComment)
            .filter(TicketComment.ticket_id == ticket_id)
            .order_by(TicketComment.create_time.asc(), TicketComment.id.asc())
            .all()
        )

    @classmethod
    async def get_comment_by_id_async(cls, db: AsyncSession, comment_id: int) -> TicketComment | None:
        """
        按主键查询单条评论（评论媒体临时链接换取等点查场景使用）。
        :param db: 数据库会话
        :param comment_id: 评论主键
        :return: 评论实体；不存在返回 None
        """
        if not comment_id:
            return None
        return (
            await db.execute(select(TicketComment).where(TicketComment.id == comment_id))
        ).scalars().first()

    @classmethod
    def get_comment_by_source_segment_key(
        cls,
        db: Session,
        *,
        ticket_id: int,
        source_segment_key: str,
    ) -> TicketComment | None:
        """
        根据外部评论分段幂等键查询评论。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param source_segment_key: 外部评论分段幂等键
        :return: 评论对象或 None
        """
        normalized_key = str(source_segment_key or "").strip()
        if not normalized_key:
            return None
        return (
            db.query(TicketComment)
            .filter(
                TicketComment.ticket_id == ticket_id,
                TicketComment.source_segment_key == normalized_key,
            )
            .first()
        )

    @classmethod
    def get_comment_by_source_content_hash(
        cls,
        db: Session,
        *,
        ticket_id: int,
        source_content_hash: str,
    ) -> TicketComment | None:
        """
        根据外部评论内容哈希查询评论，用于跨来源回流去重。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param source_content_hash: 外部评论内容哈希
        :return: 评论对象或 None
        """
        normalized_hash = str(source_content_hash or "").strip()
        if not normalized_hash:
            return None
        return (
            db.query(TicketComment)
            .filter(
                TicketComment.ticket_id == ticket_id,
                TicketComment.source_content_hash == normalized_hash,
            )
            .first()
        )

    @classmethod
    def update_comment(cls, db: Session, comment_id: int, data: dict[str, Any]) -> None:
        """
        更新评论字段。
        :param db: 数据库会话
        :param comment_id: 评论ID
        :param data: 待更新字段
        :return: 无
        """
        if "attachments" in data and data["attachments"] is not None:
            data["attachments"] = _json_safe_value(data["attachments"])
        db.query(TicketComment).filter(TicketComment.id == comment_id).update(data)

    @classmethod
    async def get_comment_by_source_segment_key_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int,
        source_segment_key: str,
    ) -> TicketComment | None:
        """根据外部评论分段幂等键查询评论（异步主方法，语义与同步版一致）。"""
        normalized_key = str(source_segment_key or "").strip()
        if not normalized_key:
            return None
        stmt = select(TicketComment).where(
            TicketComment.ticket_id == ticket_id,
            TicketComment.source_segment_key == normalized_key,
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_comment_by_source_content_hash_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int,
        source_content_hash: str,
    ) -> TicketComment | None:
        """根据外部评论内容哈希查询评论（异步主方法，语义与同步版一致）。"""
        normalized_hash = str(source_content_hash or "").strip()
        if not normalized_hash:
            return None
        stmt = select(TicketComment).where(
            TicketComment.ticket_id == ticket_id,
            TicketComment.source_content_hash == normalized_hash,
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def update_comment_async(cls, db: AsyncSession, comment_id: int, data: dict[str, Any]) -> None:
        """更新评论字段（异步主方法，语义与同步版一致）。"""
        if "attachments" in data and data["attachments"] is not None:
            data["attachments"] = _json_safe_value(data["attachments"])
        await db.execute(update(TicketComment).where(TicketComment.id == comment_id).values(**data))

    @classmethod
    async def update_message_by_reference_async(
        cls,
        db: AsyncSession,
        *,
        reference_type: str,
        reference_id: int,
        data: dict[str, Any],
    ) -> None:
        """按来源对象更新消息流内容（异步主方法，语义与同步版一致）。"""
        safe_data = dict(data)
        if "attachments" in safe_data and safe_data["attachments"] is not None:
            safe_data["attachments"] = _json_safe_value(safe_data["attachments"])
        await db.execute(
            update(TicketMessage)
            .where(
                TicketMessage.reference_type == reference_type,
                TicketMessage.reference_id == reference_id,
            )
            .values(**safe_data)
        )

    @classmethod
    def update_message_by_reference(
        cls,
        db: Session,
        *,
        reference_type: str,
        reference_id: int,
        data: dict[str, Any],
    ) -> None:
        """
        按来源对象更新消息流内容。
        :param db: 数据库会话
        :param reference_type: 来源对象类型
        :param reference_id: 来源对象ID
        :param data: 待更新字段
        :return: 无
        """
        if "attachments" in data and data["attachments"] is not None:
            data["attachments"] = _json_safe_value(data["attachments"])
        db.query(TicketMessage).filter(
            TicketMessage.reference_type == reference_type,
            TicketMessage.reference_id == reference_id,
        ).update(data)

    @classmethod
    async def add_message(cls, db: AsyncSession, message: TicketMessage) -> TicketMessage:
        """
        新增工单消息。
        :param db: 数据库会话
        :param message: 消息对象
        :return: 保存后的消息对象
        """
        if message.attachments is not None:
            message.attachments = _json_safe_value(message.attachments)
        db.add(message)
        await db.flush()
        return message

    @classmethod
    def add_message_sync(cls, db: Session, message: TicketMessage) -> TicketMessage:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if message.attachments is not None:
            message.attachments = _json_safe_value(message.attachments)
        db.add(message)
        db.flush()
        return message

    @classmethod
    async def list_messages(
        cls,
        db: AsyncSession,
        ticket_id: int,
        limit: int | None = None,
        message_types: list[str] | None = None,
        before_id: int | None = None,
    ) -> list[TicketMessage]:
        """
        查询工单消息流。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param limit: 返回最近消息数量；为空时返回全部
        :param message_types: 消息类型白名单（如 question/analysis/conclusion）；为空时返回全类型
        :param before_id: 向前翻页游标：只返回 ID 小于该值的消息；为空时从最新开始
        :return: 消息列表
        """
        if limit:
            recent_stmt = cls._build_messages_page_stmt(
                ticket_id, limit=limit + 1, message_types=message_types, before_id=before_id
            )
            recent = list((await db.execute(recent_stmt)).scalars().all())
            return list(reversed(recent))
        stmt = cls._build_messages_page_stmt(ticket_id, message_types=message_types, before_id=before_id)
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    def _build_messages_page_stmt(
        cls,
        ticket_id: int,
        *,
        limit: int | None = None,
        message_types: list[str] | None = None,
        before_id: int | None = None,
    ):
        """
        构造消息分页查询语句（异步/同步分页共用）。
        :param ticket_id: 工单ID
        :param limit: 返回条数；None 表示全量
        :param message_types: 消息类型白名单；None/空列表返回全类型
        :param before_id: 向前翻页游标（ID 小于该值）；None 表示从最新开始
        :return: SQLAlchemy Select 语句
        """
        stmt = select(TicketMessage).where(TicketMessage.ticket_id == ticket_id)
        if message_types:
            stmt = stmt.where(TicketMessage.message_type.in_(message_types))
        if before_id is not None:
            stmt = stmt.where(TicketMessage.id < before_id)
        if limit is not None:
            return stmt.order_by(TicketMessage.create_time.desc(), TicketMessage.id.desc()).limit(limit)
        return stmt.order_by(TicketMessage.create_time.asc(), TicketMessage.id.asc())

    @classmethod
    def list_messages_sync(
        cls,
        db: Session,
        ticket_id: int,
        limit: int | None = None,
        message_types: list[str] | None = None,
        before_id: int | None = None,
    ) -> list[TicketMessage]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        stmt = cls._build_messages_page_stmt(
            ticket_id, limit=limit, message_types=message_types, before_id=before_id
        )
        rows = list(db.execute(stmt).scalars().all())
        # limit 模式语句按时间倒序取最近 N 条，这里反转为时间正序，与异步版语义一致
        return list(reversed(rows)) if limit else rows

    @classmethod
    async def add_snapshot(cls, db: AsyncSession, snapshot: TicketSnapshot) -> TicketSnapshot:
        """
        新增工单 ACR 快照。
        :param db: 数据库会话
        :param snapshot: 快照对象
        :return: 保存后的快照对象
        """
        if snapshot.structured_data is not None:
            snapshot.structured_data = _json_safe_value(snapshot.structured_data)
        db.add(snapshot)
        await db.flush()
        return snapshot

    @classmethod
    def add_snapshot_sync(cls, db: Session, snapshot: TicketSnapshot) -> TicketSnapshot:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if snapshot.structured_data is not None:
            snapshot.structured_data = _json_safe_value(snapshot.structured_data)
        db.add(snapshot)
        db.flush()
        return snapshot

    @classmethod
    async def get_next_snapshot_version(cls, db: AsyncSession, ticket_id: int) -> int:
        """
        获取工单下一个快照版本号。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 下一个版本号
        """
        stmt = select(func.max(TicketSnapshot.version)).where(TicketSnapshot.ticket_id == ticket_id)
        latest_version = (await db.execute(stmt)).scalar() or 0
        return int(latest_version) + 1

    @classmethod
    def get_next_snapshot_version_sync(cls, db: Session, ticket_id: int) -> int:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        latest_version = (
            db.query(func.max(TicketSnapshot.version)).filter(TicketSnapshot.ticket_id == ticket_id).scalar() or 0
        )
        return int(latest_version) + 1

    @classmethod
    async def list_snapshots(cls, db: AsyncSession, ticket_id: int, limit: int | None = None) -> list[TicketSnapshot]:
        """
        查询工单快照列表。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param limit: 返回最近快照数量；为空时返回全部
        :return: 快照列表
        """
        stmt = (
            select(TicketSnapshot)
            .where(TicketSnapshot.ticket_id == ticket_id)
            .order_by(TicketSnapshot.version.desc(), TicketSnapshot.create_time.desc())
        )
        if limit:
            stmt = stmt.limit(limit)
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    def list_snapshots_sync(cls, db: Session, ticket_id: int, limit: int | None = None) -> list[TicketSnapshot]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        query = (
            db.query(TicketSnapshot)
            .filter(TicketSnapshot.ticket_id == ticket_id)
            .order_by(TicketSnapshot.version.desc(), TicketSnapshot.create_time.desc())
        )
        if limit:
            return query.limit(limit).all()
        return query.all()

    @classmethod
    def get_latest_snapshot(cls, db: Session, ticket_id: int) -> TicketSnapshot | None:
        """
        查询工单最新 ACR 快照。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 最新快照
        """
        return (
            db.query(TicketSnapshot)
            .filter(TicketSnapshot.ticket_id == ticket_id)
            .order_by(TicketSnapshot.version.desc(), TicketSnapshot.create_time.desc())
            .first()
        )

    @classmethod
    async def add_event(cls, db: AsyncSession, event: TicketEvent) -> TicketEvent:
        """
        新增工单事件。
        :param db: 数据库会话
        :param event: 事件对象
        :return: 事件对象
        """
        if event.event_data is not None:
            event.event_data = _json_safe_value(event.event_data)
        db.add(event)
        await db.flush()
        return event

    @classmethod
    def add_event_sync(cls, db: Session, event: TicketEvent) -> TicketEvent:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if event.event_data is not None:
            event.event_data = _json_safe_value(event.event_data)
        db.add(event)
        db.flush()
        return event

    @classmethod
    async def get_timeline(cls, db: AsyncSession, ticket_id: int, include_comments: bool = True) -> dict:
        """
        获取工单时间线相关数据。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param include_comments: 是否包含评论；前端历史页按需独立拉取评论时传 False
        :return: 状态历史、指派历史、评论、事件和 RCA
        """
        async def _all(model, *order_by):
            """按工单ID查询实体全量并按给定列排序。"""
            stmt = select(model).where(model.ticket_id == ticket_id).order_by(*order_by)
            return list((await db.execute(stmt)).scalars().all())

        rca_stmt = select(TicketRca).where(TicketRca.ticket_id == ticket_id)
        result = {
            "status_history": await _all(TicketStatusHistory, TicketStatusHistory.started_at.asc()),
            "assign_history": await _all(TicketAssignHistory, TicketAssignHistory.assigned_at.asc()),
            "events": await _all(TicketEvent, TicketEvent.create_time.asc()),
            "messages": await _all(TicketMessage, TicketMessage.create_time.asc(), TicketMessage.id.asc()),
            "snapshots": await _all(TicketSnapshot, TicketSnapshot.version.desc(), TicketSnapshot.create_time.desc()),
            "rca": (await db.execute(rca_stmt)).scalars().first(),
        }
        if include_comments:
            result["comments"] = await cls.list_comments(db, ticket_id)
        return result

    @classmethod
    def get_timeline_sync(cls, db: Session, ticket_id: int, include_comments: bool = True) -> dict:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        result = {
            "status_history": db.query(TicketStatusHistory)
            .filter(TicketStatusHistory.ticket_id == ticket_id)
            .order_by(TicketStatusHistory.started_at.asc())
            .all(),
            "assign_history": db.query(TicketAssignHistory)
            .filter(TicketAssignHistory.ticket_id == ticket_id)
            .order_by(TicketAssignHistory.assigned_at.asc())
            .all(),
            "events": db.query(TicketEvent)
            .filter(TicketEvent.ticket_id == ticket_id)
            .order_by(TicketEvent.create_time.asc())
            .all(),
            "messages": db.query(TicketMessage)
            .filter(TicketMessage.ticket_id == ticket_id)
            .order_by(TicketMessage.create_time.asc(), TicketMessage.id.asc())
            .all(),
            "snapshots": db.query(TicketSnapshot)
            .filter(TicketSnapshot.ticket_id == ticket_id)
            .order_by(TicketSnapshot.version.desc(), TicketSnapshot.create_time.desc())
            .all(),
            "rca": db.query(TicketRca).filter(TicketRca.ticket_id == ticket_id).first(),
        }
        if include_comments:
            result["comments"] = cls.list_comments_sync(db, ticket_id)
        return result

    @classmethod
    async def get_transition(cls, db: AsyncSession, from_status: str, to_status: str) -> WorkflowTransition | None:
        """
        查询状态流转配置。
        :param db: 数据库会话
        :param from_status: 原状态
        :param to_status: 目标状态
        :return: 流转配置
        """
        stmt = select(WorkflowTransition).where(
            WorkflowTransition.from_status == from_status, WorkflowTransition.to_status == to_status
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_transition_sync(cls, db: Session, from_status: str, to_status: str) -> WorkflowTransition | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(WorkflowTransition)
            .filter(WorkflowTransition.from_status == from_status, WorkflowTransition.to_status == to_status)
            .first()
        )

    @classmethod
    async def list_workflow_status(cls, db: AsyncSession) -> list[WorkflowStatus]:
        """
        查询工作流状态列表。
        :param db: 数据库会话
        :return: 状态列表
        """
        stmt = select(WorkflowStatus).order_by(WorkflowStatus.order_num.asc(), WorkflowStatus.create_time.asc())
        return list((await db.execute(stmt)).scalars().all())


    @classmethod
    async def get_workflow_status_by_id(cls, db: AsyncSession, status_id: int) -> WorkflowStatus | None:
        """
        根据ID查询工作流状态。
        :param db: 数据库会话
        :param status_id: 状态ID
        :return: 状态对象
        """
        stmt = select(WorkflowStatus).where(WorkflowStatus.id == status_id)
        return (await db.execute(stmt)).scalars().first()


    @classmethod
    async def get_workflow_status_by_code(cls, db: AsyncSession, code: str) -> WorkflowStatus | None:
        """
        根据编码查询工作流状态。
        :param db: 数据库会话
        :param code: 状态编码
        :return: 状态对象
        """
        stmt = select(WorkflowStatus).where(WorkflowStatus.code == code)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_workflow_status_by_code_sync(cls, db: Session, code: str) -> WorkflowStatus | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(WorkflowStatus).filter(WorkflowStatus.code == code).first()

    @classmethod
    async def add_workflow_status(cls, db: AsyncSession, status: WorkflowStatus) -> WorkflowStatus:
        """
        新增工作流状态。
        :param db: 数据库会话
        :param status: 状态对象
        :return: 状态对象
        """
        db.add(status)
        await db.flush()
        return status


    @classmethod
    async def update_workflow_status(cls, db: AsyncSession, status_id: int, data: dict) -> None:
        """
        更新工作流状态。
        :param db: 数据库会话
        :param status_id: 状态ID
        :param data: 更新字段
        :return: 无
        """
        await db.execute(update(WorkflowStatus).where(WorkflowStatus.id == status_id).values(**data))


    @classmethod
    async def delete_workflow_status(cls, db: AsyncSession, status_id: int) -> None:
        """
        删除工作流状态。
        :param db: 数据库会话
        :param status_id: 状态ID
        :return: 无
        """
        await db.execute(delete(WorkflowStatus).where(WorkflowStatus.id == status_id))


    @classmethod
    async def list_workflow_transition(cls, db: AsyncSession) -> list[WorkflowTransition]:
        """
        查询工作流流转列表。
        :param db: 数据库会话
        :return: 流转列表
        """
        stmt = select(WorkflowTransition).order_by(WorkflowTransition.create_time.asc())
        return list((await db.execute(stmt)).scalars().all())


    @classmethod
    async def get_workflow_transition_by_id(cls, db: AsyncSession, transition_id: int) -> WorkflowTransition | None:
        """
        根据ID查询工作流流转规则。
        :param db: 数据库会话
        :param transition_id: 流转ID
        :return: 流转规则对象
        """
        stmt = select(WorkflowTransition).where(WorkflowTransition.id == transition_id)
        return (await db.execute(stmt)).scalars().first()


    @classmethod
    async def add_workflow_transition(cls, db: AsyncSession, transition: WorkflowTransition) -> WorkflowTransition:
        """
        新增工作流流转规则。
        :param db: 数据库会话
        :param transition: 流转规则对象
        :return: 流转规则对象
        """
        db.add(transition)
        await db.flush()
        return transition


    @classmethod
    async def update_workflow_transition(cls, db: AsyncSession, transition_id: int, data: dict) -> None:
        """
        更新工作流流转规则。
        :param db: 数据库会话
        :param transition_id: 流转ID
        :param data: 更新字段
        :return: 无
        """
        await db.execute(update(WorkflowTransition).where(WorkflowTransition.id == transition_id).values(**data))


    @classmethod
    async def delete_workflow_transition(cls, db: AsyncSession, transition_id: int) -> None:
        """
        删除工作流流转规则。
        :param db: 数据库会话
        :param transition_id: 流转ID
        :return: 无
        """
        await db.execute(delete(WorkflowTransition).where(WorkflowTransition.id == transition_id))


    @classmethod
    async def count_status_usage(cls, db: AsyncSession, status_code: str) -> int:
        """
        统计状态编码在工单、状态历史和流转规则中的引用次数。
        :param db: 数据库会话
        :param status_code: 状态编码
        :return: 引用次数
        """
        ticket_count = (
            (await db.execute(select(func.count(Ticket.ticket_id)).where(Ticket.status == status_code))).scalar() or 0
        )
        history_count = (
            (
                await db.execute(
                    select(func.count(TicketStatusHistory.id)).where(
                        or_(
                            TicketStatusHistory.from_status == status_code,
                            TicketStatusHistory.to_status == status_code,
                        )
                    )
                )
            ).scalar()
            or 0
        )
        transition_count = (
            (
                await db.execute(
                    select(func.count(WorkflowTransition.id)).where(
                        or_(
                            WorkflowTransition.from_status == status_code,
                            WorkflowTransition.to_status == status_code,
                        )
                    )
                )
            ).scalar()
            or 0
        )
        return ticket_count + history_count + transition_count


    @classmethod
    async def upsert_rca(cls, db: AsyncSession, rca: TicketRca) -> TicketRca:
        """
        新增或更新工单 RCA。
        :param db: 数据库会话
        :param rca: RCA 对象
        :return: RCA 对象
        """
        stmt = select(TicketRca).where(TicketRca.ticket_id == rca.ticket_id)
        existing = (await db.execute(stmt)).scalars().first()
        if not existing:
            db.add(rca)
            await db.flush()
            return rca
        for column in TicketRca.__table__.columns:
            key = column.name
            if key in {"id", "ticket_id", "create_time"}:
                continue
            value = getattr(rca, key)
            if value is not None:
                setattr(existing, key, value)
        existing.update_time = datetime.now()
        await db.flush()
        return existing

    @classmethod
    def upsert_rca_sync(cls, db: Session, rca: TicketRca) -> TicketRca:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        existing = db.query(TicketRca).filter(TicketRca.ticket_id == rca.ticket_id).first()
        if not existing:
            db.add(rca)
            db.flush()
            return rca
        for column in TicketRca.__table__.columns:
            key = column.name
            if key in {"id", "ticket_id", "create_time"}:
                continue
            value = getattr(rca, key)
            if value is not None:
                setattr(existing, key, value)
        existing.update_time = datetime.now()
        db.flush()
        return existing

    @classmethod
    async def add_knowledge(cls, db: AsyncSession, article: KnowledgeArticle) -> KnowledgeArticle:
        """
        新增知识库文章。
        :param db: 数据库会话
        :param article: 知识库文章对象
        :return: 文章对象
        """
        db.add(article)
        await db.flush()
        return article

    @classmethod
    def add_knowledge_sync(cls, db: Session, article: KnowledgeArticle) -> KnowledgeArticle:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(article)
        db.flush()
        return article

    @classmethod
    async def get_knowledge(cls, db: AsyncSession, article_id: int) -> KnowledgeArticle | None:
        """
        根据文章ID获取知识库文章。
        :param db: 数据库会话
        :param article_id: 文章ID
        :return: 文章对象
        """
        stmt = select(KnowledgeArticle).where(
            KnowledgeArticle.article_id == article_id, KnowledgeArticle.del_flag == "0"
        )
        return (await db.execute(stmt)).scalars().first()


    @classmethod
    async def update_knowledge(cls, db: AsyncSession, article_id: int, data: dict) -> None:
        """
        更新知识库文章。
        :param db: 数据库会话
        :param article_id: 文章ID
        :param data: 更新字段
        :return: 无
        """
        await db.execute(update(KnowledgeArticle).where(KnowledgeArticle.article_id == article_id).values(**data))


    @classmethod
    async def get_knowledge_list(cls, db: AsyncSession, query: KnowledgeArticleQueryModel):
        """
        分页查询知识库文章。
        :param db: 数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        article_stmt = (
            select(KnowledgeArticle)
            .where(
                KnowledgeArticle.del_flag == "0",
                KnowledgeArticle.title.like(f"%{query.title}%") if query.title else True,
                KnowledgeArticle.category == query.category if query.category else True,
            )
            .where(
                or_(
                    KnowledgeArticle.title.like(f"%{query.keyword}%"),
                    KnowledgeArticle.content.like(f"%{query.keyword}%"),
                )
                if query.keyword
                else True
            )
            .order_by(KnowledgeArticle.update_time.desc(), KnowledgeArticle.create_time.desc())
        )
        return await AsyncPageUtil.paginate(db, article_stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    async def get_ticket_statistics(
        cls,
        db: AsyncSession,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> dict:
        """
        实时统计指定提交时间范围内的工单数量、分类和人员处理量。
        :param db: 数据库会话
        :param begin_time: 提交开始时间。
        :param end_time: 提交结束时间。
        :param project_ids: 项目ID多选过滤
        :param module_ids: 模块ID多选过滤
        :param module_codes: 模块业务码多选过滤
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param issue_type_ids: 工单类型编码多选过滤
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 统计结果
        """
        filters = [Ticket.del_flag == "0"]
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        submit_time_expr = Ticket.submit_time
        if begin_time:
            filters.append(submit_time_expr >= begin_time)
        if end_time:
            filters.append(submit_time_expr <= end_time)
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))

        base_filter = and_(*filters)

        async def _rows(*columns, group_by, join_ticket=None):
            """执行一列或多列 + 计数的分组聚合查询。"""
            stmt = select(*columns, func.count(Ticket.ticket_id))
            if join_ticket:
                stmt = stmt.join(Ticket, Ticket.ticket_id == join_ticket)
            stmt = stmt.where(base_filter).group_by(*group_by)
            return (await db.execute(stmt)).all()

        total = (
            (await db.execute(select(func.count(Ticket.ticket_id)).where(base_filter))).scalar() or 0
        )
        status_rows = await _rows(Ticket.status, group_by=(Ticket.status,))
        category_rows = await _rows(Ticket.category_name, group_by=(Ticket.category_name,))
        issue_type_rows = await _rows(
            Ticket.issue_type_id, Ticket.issue_type_name, group_by=(Ticket.issue_type_id, Ticket.issue_type_name)
        )
        root_cause_type_rows = await _rows(Ticket.root_cause_type, group_by=(Ticket.root_cause_type,))
        solution_type_rows = await _rows(Ticket.solution_type, group_by=(Ticket.solution_type,))
        resolution_rows = await _rows(
            Ticket.resolution_code, Ticket.resolution_name, group_by=(Ticket.resolution_code, Ticket.resolution_name)
        )
        problem_pattern_rows = await _rows(
            Ticket.problem_pattern_code,
            Ticket.problem_pattern_name,
            group_by=(Ticket.problem_pattern_code, Ticket.problem_pattern_name),
        )
        module_rows = await _rows(Ticket.module_name, group_by=(Ticket.module_name,))
        source_rows = await _rows(Ticket.source, group_by=(Ticket.source,))
        priority_rows = await _rows(Ticket.internal_priority, group_by=(Ticket.internal_priority,))
        assignee_rows = await _rows(
            Ticket.current_assignee_id,
            Ticket.current_assignee_name,
            group_by=(Ticket.current_assignee_id, Ticket.current_assignee_name),
        )
        root_cause_rows = await _rows(
            TicketRca.root_cause_category,
            group_by=(TicketRca.root_cause_category,),
            join_ticket=TicketRca.ticket_id,
        )
        transition_filters = []
        if begin_time:
            transition_filters.append(TicketStatusHistory.create_time >= begin_time)
        if end_time:
            transition_filters.append(TicketStatusHistory.create_time <= end_time)
        if project_ids:
            transition_filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            transition_filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            transition_filters.append(Ticket.module_code.in_(module_codes))
        if issue_type_ids:
            transition_filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        transition_rows = (
            (
                await db.execute(
                    select(
                        TicketStatusHistory.from_status,
                        TicketStatusHistory.to_status,
                        func.count(TicketStatusHistory.id),
                    )
                    .join(Ticket, Ticket.ticket_id == TicketStatusHistory.ticket_id)
                    .where(Ticket.del_flag == "0", *transition_filters)
                    .group_by(TicketStatusHistory.from_status, TicketStatusHistory.to_status)
                )
            ).all()
        )
        avg_process_seconds = (
            (
                await db.execute(
                    select(func.avg(Ticket.total_process_seconds)).where(
                        base_filter, Ticket.total_process_seconds > 0
                    )
                )
            ).scalar()
            or 0
        )

        return {
            "total": total,
            "avg_process_seconds": int(avg_process_seconds),
            "status_counts": [{"status": row[0], "count": row[1]} for row in status_rows],
            "category_counts": [{"category": row[0] or "未分类", "count": row[1]} for row in category_rows],
            "issue_type_counts": [
                {
                    "issue_type_id": row[0] or "",
                    "issue_type_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in issue_type_rows
            ],
            "module_counts": [{"module": row[0] or "未填写", "count": row[1]} for row in module_rows],
            "source_counts": [{"source": row[0] or "未填写", "count": row[1]} for row in source_rows],
            "priority_counts": [{"priority": row[0] or "未填写", "count": row[1]} for row in priority_rows],
            "root_cause_counts": [{"root_cause": row[0] or "未填写", "count": row[1]} for row in root_cause_rows],
            "root_cause_type_counts": [
                {"root_cause_type": row[0] or "未填写", "count": row[1]} for row in root_cause_type_rows
            ],
            "solution_type_counts": [
                {"solution_type": row[0] or "未填写", "count": row[1]} for row in solution_type_rows
            ],
            "resolution_counts": [
                {
                    "resolution_code": row[0] or "",
                    "resolution_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in resolution_rows
            ],
            "problem_pattern_counts": [
                {
                    "problem_pattern_code": row[0] or "",
                    "problem_pattern_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in problem_pattern_rows
            ],
            "transition_counts": [
                {"from_status": row[0] or "创建", "to_status": row[1], "count": row[2]} for row in transition_rows
            ],
            "assignee_counts": [
                {"user_id": row[0], "user_name": row[1] or "未指派", "count": row[2]} for row in assignee_rows
            ],
        }

    @classmethod
    def get_ticket_statistics_sync(
        cls,
        db: Session,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        include_statistics_excluded: bool = False,
    ) -> dict:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        filters = [Ticket.del_flag == "0"]
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        submit_time_expr = Ticket.submit_time
        if begin_time:
            filters.append(submit_time_expr >= begin_time)
        if end_time:
            filters.append(submit_time_expr <= end_time)
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))

        base_filter = and_(*filters)
        total = db.query(func.count(Ticket.ticket_id)).filter(base_filter).scalar() or 0
        status_rows = (
            db.query(Ticket.status, func.count(Ticket.ticket_id)).filter(base_filter).group_by(Ticket.status).all()
        )
        category_rows = (
            db.query(Ticket.category_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.category_name)
            .all()
        )
        issue_type_rows = (
            db.query(Ticket.issue_type_id, Ticket.issue_type_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.issue_type_id, Ticket.issue_type_name)
            .all()
        )
        root_cause_type_rows = (
            db.query(Ticket.root_cause_type, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.root_cause_type)
            .all()
        )
        solution_type_rows = (
            db.query(Ticket.solution_type, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.solution_type)
            .all()
        )
        resolution_rows = (
            db.query(Ticket.resolution_code, Ticket.resolution_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.resolution_code, Ticket.resolution_name)
            .all()
        )
        problem_pattern_rows = (
            db.query(Ticket.problem_pattern_code, Ticket.problem_pattern_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.problem_pattern_code, Ticket.problem_pattern_name)
            .all()
        )
        module_rows = (
            db.query(Ticket.module_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.module_name)
            .all()
        )
        source_rows = (
            db.query(Ticket.source, func.count(Ticket.ticket_id)).filter(base_filter).group_by(Ticket.source).all()
        )
        priority_rows = (
            db.query(Ticket.internal_priority, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.internal_priority)
            .all()
        )
        assignee_rows = (
            db.query(Ticket.current_assignee_id, Ticket.current_assignee_name, func.count(Ticket.ticket_id))
            .filter(base_filter)
            .group_by(Ticket.current_assignee_id, Ticket.current_assignee_name)
            .all()
        )
        root_cause_rows = (
            db.query(TicketRca.root_cause_category, func.count(TicketRca.id))
            .join(Ticket, Ticket.ticket_id == TicketRca.ticket_id)
            .filter(base_filter)
            .group_by(TicketRca.root_cause_category)
            .all()
        )
        transition_filters = []
        if begin_time:
            transition_filters.append(TicketStatusHistory.create_time >= begin_time)
        if end_time:
            transition_filters.append(TicketStatusHistory.create_time <= end_time)
        if project_ids:
            transition_filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            transition_filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            transition_filters.append(Ticket.module_code.in_(module_codes))
        if issue_type_ids:
            transition_filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        transition_rows = (
            db.query(
                TicketStatusHistory.from_status,
                TicketStatusHistory.to_status,
                func.count(TicketStatusHistory.id),
            )
            .join(Ticket, Ticket.ticket_id == TicketStatusHistory.ticket_id)
            .filter(Ticket.del_flag == "0", *transition_filters)
            .group_by(TicketStatusHistory.from_status, TicketStatusHistory.to_status)
            .all()
        )
        avg_process_seconds = (
            db.query(func.avg(Ticket.total_process_seconds))
            .filter(base_filter, Ticket.total_process_seconds > 0)
            .scalar()
            or 0
        )

        return {
            "total": total,
            "avg_process_seconds": int(avg_process_seconds),
            "status_counts": [{"status": row[0], "count": row[1]} for row in status_rows],
            "category_counts": [{"category": row[0] or "未分类", "count": row[1]} for row in category_rows],
            "issue_type_counts": [
                {
                    "issue_type_id": row[0] or "",
                    "issue_type_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in issue_type_rows
            ],
            "module_counts": [{"module": row[0] or "未填写", "count": row[1]} for row in module_rows],
            "source_counts": [{"source": row[0] or "未填写", "count": row[1]} for row in source_rows],
            "priority_counts": [{"priority": row[0] or "未填写", "count": row[1]} for row in priority_rows],
            "root_cause_counts": [{"root_cause": row[0] or "未填写", "count": row[1]} for row in root_cause_rows],
            "root_cause_type_counts": [
                {"root_cause_type": row[0] or "未填写", "count": row[1]} for row in root_cause_type_rows
            ],
            "solution_type_counts": [
                {"solution_type": row[0] or "未填写", "count": row[1]} for row in solution_type_rows
            ],
            "resolution_counts": [
                {
                    "resolution_code": row[0] or "",
                    "resolution_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in resolution_rows
            ],
            "problem_pattern_counts": [
                {
                    "problem_pattern_code": row[0] or "",
                    "problem_pattern_name": row[1] or row[0] or "未填写",
                    "count": row[2],
                }
                for row in problem_pattern_rows
            ],
            "transition_counts": [
                {"from_status": row[0] or "创建", "to_status": row[1], "count": row[2]} for row in transition_rows
            ],
            "assignee_counts": [
                {"user_id": row[0], "user_name": row[1] or "未指派", "count": row[2]} for row in assignee_rows
            ],
        }

    @classmethod
    async def get_statistics_trend(
        cls,
        db: AsyncSession,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        granularity: str | None = "week",
        problem_pattern_codes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        week_bucket_mode: str | None = "calendar_week",
        week_bucket_config: dict[str, Any] | None = None,
        include_statistics_excluded: bool = False,
    ) -> dict:
        """
        实时计算工单趋势，面向治理看板展示按提交时间归属的新增、关闭、存量和关键分类变化。
        :param db: 数据库会话
        :param begin_time: 提交开始时间。
        :param end_time: 提交结束时间。
        :param project_ids: 项目ID多选过滤
        :param module_ids: 模块ID多选过滤
        :param module_codes: 模块业务码多选过滤
        :param automation_scope_module_ids: 自动化关注范围已解析的模块 ID。
        :param automation_scope_module_name_includes: 自动化关注范围模块名称关键字。
        :param granularity: 趋势粒度，day/week/month
        :param problem_pattern_codes: 细分问题类型编码过滤
        :param issue_type_ids: 工单类型编码过滤
        :param week_bucket_mode: 周趋势分桶模式，支持自然周和业务周
        :param week_bucket_config: 业务周配置
        :param include_statistics_excluded: 是否包含统计排除工单，默认剔除。
        :return: 趋势统计结果
        """
        normalized_granularity = _normalize_granularity(granularity)
        normalized_week_bucket_mode = (
            str(week_bucket_mode or "calendar_week").strip().lower()
            if normalized_granularity == "week"
            else "calendar_week"
        )
        if normalized_week_bucket_mode not in {"calendar_week", "business_week"}:
            normalized_week_bucket_mode = "calendar_week"
        filters = [Ticket.del_flag == "0"]
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        submit_time_expr = Ticket.submit_time
        if end_time:
            filters.append(submit_time_expr <= end_time)

        rows = list(
            (
                await db.execute(
                    select(Ticket)
                    .where(and_(*filters))
                    .order_by(submit_time_expr.asc(), Ticket.ticket_id.asc())
                )
            ).scalars().all()
        )
        submit_time_map = {ticket.ticket_id: ticket.submit_time for ticket in rows}
        bucket_map: dict[date, dict[str, Any]] = {}
        event_times = [
            item
            for ticket in rows
            for item in (submit_time_map.get(ticket.ticket_id), ticket.closed_at, ticket.resolved_at)
            if isinstance(item, datetime)
        ]
        if not event_times:
            return {"granularity": normalized_granularity, "series": []}
        start_time = begin_time or min(event_times)
        finish_time = end_time or max(event_times)
        start_bucket = cls._trend_bucket_start(
            start_time, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
        )
        finish_bucket = cls._trend_bucket_start(
            finish_time, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
        )
        current_bucket = start_bucket
        while current_bucket <= finish_bucket:
            bucket_map[current_bucket] = {
                "bucket": cls._trend_bucket_label(current_bucket, normalized_granularity, normalized_week_bucket_mode),
                "bucket_start": current_bucket.isoformat(),
                "new_count": 0,
                "closed_count": 0,
                "resolved_count": 0,
                "module_counts": {},
                "issue_type_counts": {},
                "root_cause_type_counts": {},
                "resolution_counts": {},
                "problem_pattern_counts": {},
            }
            current_bucket = _next_bucket_start(current_bucket, normalized_granularity)

        def get_bucket_for_time(value: datetime | None) -> dict[str, Any] | None:
            """
            获取指定时间所属的趋势桶，超出查询窗口时返回 None。
            :param value: 事件时间
            :return: 趋势桶
            """
            if not isinstance(value, datetime):
                return None
            if begin_time and value < begin_time:
                return None
            if end_time and value > end_time:
                return None
            return bucket_map.get(
                cls._trend_bucket_start(value, normalized_granularity, normalized_week_bucket_mode, week_bucket_config)
            )

        for ticket in rows:
            create_bucket = get_bucket_for_time(submit_time_map.get(ticket.ticket_id))
            if create_bucket:
                create_bucket["new_count"] += 1
                cls._increase_counter(
                    create_bucket["module_counts"],
                    str(ticket.module_name or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["issue_type_counts"],
                    str(ticket.issue_type_name or ticket.issue_type_id or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["root_cause_type_counts"],
                    str(ticket.root_cause_type or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["resolution_counts"],
                    str(ticket.resolution_name or ticket.resolution_code or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["problem_pattern_counts"],
                    str(ticket.problem_pattern_name or ticket.problem_pattern_code or "未填写").strip() or "未填写",
                )
            closed_bucket = get_bucket_for_time(getattr(ticket, "closed_at", None))
            if closed_bucket:
                closed_bucket["closed_count"] += 1
            resolved_bucket = get_bucket_for_time(getattr(ticket, "resolved_at", None))
            if resolved_bucket:
                resolved_bucket["resolved_count"] += 1

        series = []
        for bucket_date in sorted(bucket_map):
            bucket = bucket_map[bucket_date]
            next_bucket = _next_bucket_start(bucket_date, normalized_granularity)
            next_bucket_time = cls._trend_next_bucket_boundary(
                next_bucket, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
            )
            backlog_count = sum(
                1
                for ticket in rows
                if isinstance(submit_time_map.get(ticket.ticket_id), datetime)
                and submit_time_map[ticket.ticket_id] < next_bucket_time
                and (not isinstance(ticket.closed_at, datetime) or ticket.closed_at >= next_bucket_time)
            )
            series.append(
                {
                    **bucket,
                    "net_increase": bucket["new_count"] - bucket["closed_count"],
                    "open_backlog": backlog_count,
                    "module_counts": cls._counter_to_rows(bucket["module_counts"], "name"),
                    "issue_type_counts": cls._counter_to_rows(bucket["issue_type_counts"], "name"),
                    "root_cause_type_counts": cls._counter_to_rows(bucket["root_cause_type_counts"], "name"),
                    "resolution_counts": cls._counter_to_rows(bucket["resolution_counts"], "name"),
                    "problem_pattern_counts": cls._counter_to_rows(bucket["problem_pattern_counts"], "name"),
                }
            )
        return {
            "granularity": normalized_granularity,
            "series": series,
        }

    @classmethod
    def get_statistics_trend_sync(
        cls,
        db: Session,
        begin_time: datetime | None,
        end_time: datetime | None,
        project_ids: list[int] | None = None,
        module_ids: list[int] | None = None,
        module_codes: list[str] | None = None,
        automation_scope_module_ids: list[int] | None = None,
        automation_scope_module_name_includes: list[str] | None = None,
        granularity: str | None = "week",
        problem_pattern_codes: list[str] | None = None,
        issue_type_ids: list[str] | None = None,
        week_bucket_mode: str | None = "calendar_week",
        week_bucket_config: dict[str, Any] | None = None,
        include_statistics_excluded: bool = False,
    ) -> dict:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        normalized_granularity = _normalize_granularity(granularity)
        normalized_week_bucket_mode = (
            str(week_bucket_mode or "calendar_week").strip().lower()
            if normalized_granularity == "week"
            else "calendar_week"
        )
        if normalized_week_bucket_mode not in {"calendar_week", "business_week"}:
            normalized_week_bucket_mode = "calendar_week"
        filters = [Ticket.del_flag == "0"]
        if not include_statistics_excluded:
            filters.append(Ticket.statistics_excluded.is_not(True))
        if project_ids:
            filters.append(Ticket.project_id.in_(project_ids))
        if module_ids:
            filters.append(Ticket.module_id.in_(module_ids))
        if module_codes:
            filters.append(Ticket.module_code.in_(module_codes))
        if automation_scope_module_ids is not None or automation_scope_module_name_includes is not None:
            filters.append(
                _build_automation_scope_filter(
                    automation_scope_module_ids,
                    automation_scope_module_name_includes,
                )
            )
        if issue_type_ids:
            filters.append(Ticket.issue_type_id.in_(issue_type_ids))
        if problem_pattern_codes:
            filters.append(Ticket.problem_pattern_code.in_(problem_pattern_codes))
        submit_time_expr = Ticket.submit_time
        if end_time:
            filters.append(submit_time_expr <= end_time)

        rows = db.query(Ticket).filter(and_(*filters)).order_by(submit_time_expr.asc(), Ticket.ticket_id.asc()).all()
        submit_time_map = {ticket.ticket_id: ticket.submit_time for ticket in rows}
        bucket_map = {}
        event_times = [
            item
            for ticket in rows
            for item in (submit_time_map.get(ticket.ticket_id), ticket.closed_at, ticket.resolved_at)
            if isinstance(item, datetime)
        ]
        if not event_times:
            return {"granularity": normalized_granularity, "series": []}
        start_time = begin_time or min(event_times)
        finish_time = end_time or max(event_times)
        start_bucket = cls._trend_bucket_start(
            start_time, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
        )
        finish_bucket = cls._trend_bucket_start(
            finish_time, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
        )
        current_bucket = start_bucket
        while current_bucket <= finish_bucket:
            bucket_map[current_bucket] = {
                "bucket": cls._trend_bucket_label(current_bucket, normalized_granularity, normalized_week_bucket_mode),
                "bucket_start": current_bucket.isoformat(),
                "new_count": 0,
                "closed_count": 0,
                "resolved_count": 0,
                "module_counts": {},
                "issue_type_counts": {},
                "root_cause_type_counts": {},
                "resolution_counts": {},
                "problem_pattern_counts": {},
            }
            current_bucket = _next_bucket_start(current_bucket, normalized_granularity)

        def get_bucket_for_time(value):
            if not isinstance(value, datetime):
                return None
            if begin_time and value < begin_time:
                return None
            if end_time and value > end_time:
                return None
            return bucket_map.get(
                cls._trend_bucket_start(value, normalized_granularity, normalized_week_bucket_mode, week_bucket_config)
            )

        for ticket in rows:
            create_bucket = get_bucket_for_time(submit_time_map.get(ticket.ticket_id))
            if create_bucket:
                create_bucket["new_count"] += 1
                cls._increase_counter(
                    create_bucket["module_counts"],
                    str(ticket.module_name or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["issue_type_counts"],
                    str(ticket.issue_type_name or ticket.issue_type_id or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["root_cause_type_counts"],
                    str(ticket.root_cause_type or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["resolution_counts"],
                    str(ticket.resolution_name or ticket.resolution_code or "未填写").strip() or "未填写",
                )
                cls._increase_counter(
                    create_bucket["problem_pattern_counts"],
                    str(ticket.problem_pattern_name or ticket.problem_pattern_code or "未填写").strip() or "未填写",
                )
            closed_bucket = get_bucket_for_time(getattr(ticket, "closed_at", None))
            if closed_bucket:
                closed_bucket["closed_count"] += 1
            resolved_bucket = get_bucket_for_time(getattr(ticket, "resolved_at", None))
            if resolved_bucket:
                resolved_bucket["resolved_count"] += 1

        series = []
        for bucket_date in sorted(bucket_map):
            bucket = bucket_map[bucket_date]
            next_bucket = _next_bucket_start(bucket_date, normalized_granularity)
            next_bucket_time = cls._trend_next_bucket_boundary(
                next_bucket, normalized_granularity, normalized_week_bucket_mode, week_bucket_config
            )
            backlog_count = sum(
                1
                for ticket in rows
                if isinstance(submit_time_map.get(ticket.ticket_id), datetime)
                and submit_time_map[ticket.ticket_id] < next_bucket_time
                and (not isinstance(ticket.closed_at, datetime) or ticket.closed_at >= next_bucket_time)
            )
            series.append(
                {
                    **bucket,
                    "net_increase": bucket["new_count"] - bucket["closed_count"],
                    "open_backlog": backlog_count,
                    "module_counts": cls._counter_to_rows(bucket["module_counts"], "name"),
                    "issue_type_counts": cls._counter_to_rows(bucket["issue_type_counts"], "name"),
                    "root_cause_type_counts": cls._counter_to_rows(bucket["root_cause_type_counts"], "name"),
                    "resolution_counts": cls._counter_to_rows(bucket["resolution_counts"], "name"),
                    "problem_pattern_counts": cls._counter_to_rows(bucket["problem_pattern_counts"], "name"),
                }
            )
        return {
            "granularity": normalized_granularity,
            "series": series,
        }

    @staticmethod
    def _trend_bucket_start(
        value: datetime,
        granularity: str,
        week_bucket_mode: str,
        week_bucket_config: dict[str, Any] | None = None,
    ) -> date:
        """
        计算趋势桶开始日期，周粒度可按业务周起点归属。
        :param value: 事件时间
        :param granularity: day/week/month
        :param week_bucket_mode: calendar_week/business_week
        :param week_bucket_config: 业务周配置
        :return: 桶开始日期
        """
        if granularity == "week" and week_bucket_mode == "business_week":
            return TicketStatisticsTimeUtil.business_week_bucket_key(value, week_bucket_config)
        return _bucket_start(value, granularity)

    @staticmethod
    def _trend_bucket_label(bucket_date: date, granularity: str, week_bucket_mode: str) -> str:
        """
        格式化趋势桶标签，业务周显示业务周开始日期。
        :param bucket_date: 桶开始日期
        :param granularity: day/week/month
        :param week_bucket_mode: calendar_week/business_week
        :return: 展示标签
        """
        if granularity == "week" and week_bucket_mode == "business_week":
            return f"{bucket_date.isoformat()}业务周"
        return _bucket_label(bucket_date, granularity)

    @staticmethod
    def _trend_next_bucket_boundary(
        next_bucket_date: date,
        granularity: str,
        week_bucket_mode: str,
        week_bucket_config: dict[str, Any] | None = None,
    ) -> datetime:
        """
        计算下一个趋势桶边界时间，用于存量统计。
        :param next_bucket_date: 下一个桶开始日期
        :param granularity: day/week/month
        :param week_bucket_mode: calendar_week/business_week
        :param week_bucket_config: 业务周配置
        :return: 边界时间
        """
        if granularity == "week" and week_bucket_mode == "business_week":
            config = TicketStatisticsTimeUtil.normalize_config(week_bucket_config)
            return datetime.combine(next_bucket_date, time.fromisoformat(config["businessWeekStartTime"]))
        return datetime.combine(next_bucket_date, time.min)

    @staticmethod
    def _increase_counter(counter: dict[str, int], key: str):
        """
        递增内存计数器。
        :param counter: 计数字典
        :param key: 计数键
        """
        counter[key] = int(counter.get(key) or 0) + 1

    @staticmethod
    def _counter_to_rows(counter: dict[str, int], key_name: str) -> list[dict[str, Any]]:
        """
        将内存计数字典转换为前端可展示数组。
        :param counter: 计数字典
        :param key_name: 名称字段
        :return: 按数量倒序的数组
        """
        return [
            {key_name: key, "count": count}
            for key, count in sorted(counter.items(), key=lambda item: item[1], reverse=True)
        ]

    @classmethod
    def upsert_embedding_record(cls, db: Session, record: EmbeddingRecord) -> EmbeddingRecord:
        """
        新增或更新对象向量记录。
        :param db: 数据库会话
        :param record: 向量记录对象
        :return: 保存后的向量记录
        """
        existing = (
            db.query(EmbeddingRecord)
            .filter(
                EmbeddingRecord.object_type == record.object_type,
                EmbeddingRecord.object_id == record.object_id,
                EmbeddingRecord.embedding_scope == record.embedding_scope,
                EmbeddingRecord.embedding_model == record.embedding_model,
                EmbeddingRecord.embedding_version == record.embedding_version,
            )
            .first()
        )
        if existing:
            existing.embedding_scope = record.embedding_scope
            existing.embedding_dimension = record.embedding_dimension
            existing.embedding = record.embedding
            existing.content_hash = record.content_hash
            existing.metadata_snapshot = record.metadata_snapshot
            existing.quality_status = record.quality_status
            existing.source_revision = record.source_revision
            existing.verified_at = record.verified_at
            existing.verified_by = record.verified_by
            existing.create_time = datetime.now()
            db.flush()
            return existing
        db.add(record)
        db.flush()
        return record

    @classmethod
    async def get_embedding_record_async(
        cls,
        db: AsyncSession,
        object_type: str,
        object_id: int,
        model: str,
        version: str,
        embedding_scope: str = "symptom",
    ) -> EmbeddingRecord | None:
        """
        按对象、用途、模型和版本查询单条向量记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param object_type: 对象类型
        :param object_id: 对象ID
        :param model: 向量模型
        :param version: 向量版本
        :param embedding_scope: 向量用途，默认症状索引
        :return: 命中的向量记录
        """
        stmt = (
            select(EmbeddingRecord)
            .where(
                EmbeddingRecord.object_type == object_type,
                EmbeddingRecord.object_id == object_id,
                EmbeddingRecord.embedding_scope == (str(embedding_scope or "symptom").strip() or "symptom"),
                EmbeddingRecord.embedding_model == model,
                EmbeddingRecord.embedding_version == version,
            )
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_tickets_by_ids_async(cls, db: AsyncSession, ticket_ids: list[int]) -> list[Ticket]:
        """
        根据工单ID列表查询未删除工单（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_ids: 工单ID列表
        :return: 工单列表
        """
        if not ticket_ids:
            return []
        stmt = select(Ticket).where(Ticket.del_flag == "0", Ticket.ticket_id.in_(ticket_ids))
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_ticket_ids_by_similarity_signals_async(
        cls, db: AsyncSession, signal_type: str, signal_values: list[str]
    ) -> dict[int, set[str]]:
        """
        按信号类型和值批量查询命中的工单ID（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param signal_type: 信号类型
        :param signal_values: 信号值列表
        :return: 工单ID到信号值集合的映射
        """
        values = [str(item or "").strip() for item in signal_values if str(item or "").strip()]
        if not values:
            return {}
        stmt = select(TicketSimilaritySignal).where(
            TicketSimilaritySignal.signal_type == signal_type,
            TicketSimilaritySignal.signal_value.in_(values),
        )
        rows = (await db.execute(stmt)).scalars().all()
        result: dict[int, set[str]] = {}
        for row in rows:
            result.setdefault(int(row.ticket_id), set()).add(str(row.signal_value))
        return result

    @classmethod
    async def iter_ticket_embedding_pages_async(
        cls,
        db: AsyncSession,
        model: str,
        version: str,
        embedding_scope: str = "symptom",
        page_size: int = 500,
        object_ids: list[int] | None = None,
    ):
        """
        按主键游标分页迭代工单向量记录（异步主方法，语义与同步版一致）。

        与同步版相同：每页是独立 LIMIT/OFFSET 查询，页内实体由调用方处理完毕后
        随局部作用域释放，session 身份映射不随总量增长。

        :param db: 异步数据库会话
        :param model: 向量模型标识
        :param version: 向量版本
        :param embedding_scope: 向量用途
        :param page_size: 每页记录数，最小 1
        :param object_ids: 可选工单ID白名单，用于信号预筛后的定向扫描
        :return: 逐页产出 EmbeddingRecord 列表的异步生成器
        """
        filters = [
            EmbeddingRecord.object_type == "ticket",
            EmbeddingRecord.embedding_scope == (str(embedding_scope or "symptom").strip() or "symptom"),
            EmbeddingRecord.embedding_model == model,
            EmbeddingRecord.embedding_version == version,
        ]
        if object_ids:
            filters.append(EmbeddingRecord.object_id.in_(object_ids))
        safe_page_size = max(int(page_size or 500), 1)
        offset = 0
        while True:
            stmt = (
                select(EmbeddingRecord)
                .where(*filters)
                .order_by(EmbeddingRecord.id.asc())
                .offset(offset)
                .limit(safe_page_size)
            )
            page = list((await db.execute(stmt)).scalars().all())
            if not page:
                return
            yield page
            if len(page) < safe_page_size:
                return
            offset += safe_page_size

    @classmethod
    def get_embedding_record(
        cls,
        db: Session,
        object_type: str,
        object_id: int,
        model: str,
        version: str,
        embedding_scope: str = "symptom",
    ) -> EmbeddingRecord | None:
        """
        按对象、用途、模型和版本查询单条向量记录，用于向量化幂等判断。
        :param db: 数据库会话
        :param object_type: 对象类型
        :param object_id: 对象ID
        :param model: 向量模型
        :param version: 向量版本
        :param embedding_scope: 向量用途，默认症状索引
        :return: 命中的向量记录
        """
        return (
            db.query(EmbeddingRecord)
            .filter(
                EmbeddingRecord.object_type == object_type,
                EmbeddingRecord.object_id == object_id,
                EmbeddingRecord.embedding_scope == (str(embedding_scope or "symptom").strip() or "symptom"),
                EmbeddingRecord.embedding_model == model,
                EmbeddingRecord.embedding_version == version,
            )
            .first()
        )

    @classmethod
    def list_ticket_embedding_records(
        cls,
        db: Session,
        model: str = "local-hash",
        version: str = "v1",
        embedding_scope: str = "symptom",
        batch_size: int | None = None,
    ) -> list[EmbeddingRecord]:
        """
        查询指定用途的工单向量记录；batch_size 用于 MySQL 应用层分批扫描。
        :param db: 数据库会话
        :param model: 向量模型标识
        :param version: 向量版本
        :param embedding_scope: 向量用途
        :param batch_size: 可选数据库批量读取大小
        :return: 工单向量记录列表或可迭代查询结果
        """
        query = (
            db.query(EmbeddingRecord)
            .filter(
                EmbeddingRecord.object_type == "ticket",
                EmbeddingRecord.embedding_scope == (str(embedding_scope or "symptom").strip() or "symptom"),
                EmbeddingRecord.embedding_model == model,
                EmbeddingRecord.embedding_version == version,
            )
            .order_by(EmbeddingRecord.id.asc())
        )
        if batch_size:
            return query.yield_per(max(int(batch_size), 1))
        return query.all()

    @classmethod
    def iter_ticket_embedding_pages(
        cls,
        db: Session,
        model: str,
        version: str,
        embedding_scope: str = "symptom",
        page_size: int = 500,
        object_ids: list[int] | None = None,
    ):
        """
        按主键游标分页迭代工单向量记录，每页独立查询并逐页返回。

        与 yield_per 的区别：yield_per 只控制 ORM 实体化节奏，已迭代实体仍
        累积在 session 身份映射中（2664 条 × 1024 维 JSON 向量约累积 85MB，
        glibc arena 不归还）；本方法每页是独立 LIMIT/OFFSET 查询，页内实体
        由调用方处理完毕后随局部作用域释放，session 身份映射不随总量增长。

        :param db: 数据库会话
        :param model: 向量模型标识
        :param version: 向量版本
        :param embedding_scope: 向量用途
        :param page_size: 每页记录数，最小 1
        :param object_ids: 可选工单ID白名单，用于信号预筛后的定向扫描
        :return: 逐页产出 EmbeddingRecord 列表的生成器
        """
        filters = [
            EmbeddingRecord.object_type == "ticket",
            EmbeddingRecord.embedding_scope == (str(embedding_scope or "symptom").strip() or "symptom"),
            EmbeddingRecord.embedding_model == model,
            EmbeddingRecord.embedding_version == version,
        ]
        if object_ids:
            filters.append(EmbeddingRecord.object_id.in_(object_ids))
        safe_page_size = max(int(page_size or 500), 1)
        offset = 0
        while True:
            page = (
                db.query(EmbeddingRecord)
                .filter(*filters)
                .order_by(EmbeddingRecord.id.asc())
                .offset(offset)
                .limit(safe_page_size)
                .all()
            )
            if not page:
                return
            yield page
            if len(page) < safe_page_size:
                return
            offset += safe_page_size

    @classmethod
    def get_ticket_similarity_profile(cls, db: Session, ticket_id: int) -> TicketSimilarityProfile | None:
        """按工单ID读取相似检索画像。"""
        return db.query(TicketSimilarityProfile).filter(TicketSimilarityProfile.ticket_id == ticket_id).first()

    @classmethod
    def upsert_ticket_similarity_profile(cls, db: Session, profile: TicketSimilarityProfile) -> TicketSimilarityProfile:
        """新增或更新工单相似检索画像。"""
        existing = cls.get_ticket_similarity_profile(db, profile.ticket_id)
        if not existing:
            db.add(profile)
            db.flush()
            return profile
        for key in (
            "environment",
            "normalized_version_key",
            "extraction_source",
            "extraction_confidence",
            "profile_revision",
            "content_hash",
        ):
            setattr(existing, key, getattr(profile, key))
        existing.updated_at = datetime.now()
        db.flush()
        return existing

    @classmethod
    def list_ticket_similarity_signals(cls, db: Session, ticket_id: int) -> list[TicketSimilaritySignal]:
        """读取工单全部精确信号。"""
        return db.query(TicketSimilaritySignal).filter(TicketSimilaritySignal.ticket_id == ticket_id).all()

    @classmethod
    def list_ticket_ids_by_similarity_signals(
        cls, db: Session, signal_type: str, signal_values: list[str]
    ) -> dict[int, set[str]]:
        """按信号类型和值批量查询命中的工单ID。"""
        values = [str(item or "").strip() for item in signal_values if str(item or "").strip()]
        if not values:
            return {}
        rows = (
            db.query(TicketSimilaritySignal)
            .filter(
                TicketSimilaritySignal.signal_type == signal_type,
                TicketSimilaritySignal.signal_value.in_(values),
            )
            .all()
        )
        result: dict[int, set[str]] = {}
        for row in rows:
            result.setdefault(int(row.ticket_id), set()).add(str(row.signal_value))
        return result

    @classmethod
    async def get_ticket_similarity_case(cls, db: AsyncSession, ticket_id: int) -> TicketSimilarityCase | None:
        """按工单ID读取相似处理案例。"""
        stmt = select(TicketSimilarityCase).where(TicketSimilarityCase.ticket_id == ticket_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_ticket_similarity_case_sync(cls, db: Session, ticket_id: int) -> TicketSimilarityCase | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(TicketSimilarityCase).filter(TicketSimilarityCase.ticket_id == ticket_id).first()

    @classmethod
    def upsert_ticket_similarity_case(cls, db: Session, case: TicketSimilarityCase) -> TicketSimilarityCase:
        """新增或更新相似处理案例，保留人工确认状态。"""
        existing = cls.get_ticket_similarity_case_sync(db, case.ticket_id)
        if not existing:
            db.add(case)
            db.flush()
            return case
        for key in (
            "case_status",
            "case_source",
            "case_revision",
            "content_hash",
            "root_cause_summary",
            "solution_summary",
            "evidence_summary",
            "investigation_summary",
            "verify_summary",
            "reusable",
            "last_index_status",
            "last_index_error",
            "last_indexed_at",
        ):
            setattr(existing, key, getattr(case, key))
        existing.updated_at = datetime.now()
        db.flush()
        return existing

    @classmethod
    async def upsert_ticket_similarity_case_async(
        cls, db: AsyncSession, case: TicketSimilarityCase
    ) -> TicketSimilarityCase:
        """新增或更新相似处理案例（异步主方法，流程与同步版逐行对齐）。"""
        existing = await cls.get_ticket_similarity_case(db, case.ticket_id)
        if not existing:
            db.add(case)
            await db.flush()
            return case
        for key in (
            "case_status",
            "case_source",
            "case_revision",
            "content_hash",
            "root_cause_summary",
            "solution_summary",
            "evidence_summary",
            "investigation_summary",
            "verify_summary",
            "reusable",
            "last_index_status",
            "last_index_error",
            "last_indexed_at",
        ):
            setattr(existing, key, getattr(case, key))
        existing.updated_at = datetime.now()
        await db.flush()
        return existing

    @classmethod
    def list_tickets_for_embedding(
        cls, db: Session, *, offset: int = 0, limit: int = 100, ticket_ids: list[int] | None = None
    ) -> list[Ticket]:
        """
        分页查询需要重建向量的有效工单。
        :param db: 数据库会话
        :param offset: 分页偏移量
        :param limit: 返回数量
        :param ticket_ids: 可选的指定工单ID列表
        :return: 工单列表
        """
        query = db.query(Ticket).filter(Ticket.del_flag == "0")
        if ticket_ids is not None:
            if not ticket_ids:
                return []
            query = query.filter(Ticket.ticket_id.in_(ticket_ids))
        return query.order_by(Ticket.update_time.desc(), Ticket.create_time.desc()).offset(offset).limit(limit).all()

    @classmethod
    def count_tickets_for_embedding(cls, db: Session, ticket_ids: list[int] | None = None) -> int:
        """
        统计需要重建向量的有效工单数量。
        :param db: 数据库会话
        :param ticket_ids: 可选的指定工单ID列表
        :return: 工单数量
        """
        query = db.query(func.count(Ticket.ticket_id)).filter(Ticket.del_flag == "0")
        if ticket_ids is not None:
            if not ticket_ids:
                return 0
            query = query.filter(Ticket.ticket_id.in_(ticket_ids))
        return int(query.scalar() or 0)

    @classmethod
    async def list_rca_by_ticket_ids(cls, db: AsyncSession, ticket_ids: list[int]) -> dict[int, TicketRca]:
        """
        批量查询工单 RCA 并按工单ID映射。
        :param db: 数据库会话
        :param ticket_ids: 工单ID列表
        :return: 工单ID到 RCA 的映射
        """
        if not ticket_ids:
            return {}
        rows = (await db.execute(select(TicketRca).where(TicketRca.ticket_id.in_(ticket_ids)))).scalars().all()
        return {row.ticket_id: row for row in rows}

    @classmethod
    def list_rca_by_ticket_ids_sync(cls, db: Session, ticket_ids: list[int]) -> dict[int, TicketRca]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if not ticket_ids:
            return {}
        rows = db.query(TicketRca).filter(TicketRca.ticket_id.in_(ticket_ids)).all()
        return {row.ticket_id: row for row in rows}

    @classmethod
    def search_tickets_by_keyword(cls, db: Session, keyword: str, limit: int = 20) -> list[Ticket]:
        """
        按自然语言关键字匹配工单文本字段。
        :param db: 数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :return: 工单列表
        """
        if not keyword:
            return []
        return (
            db.query(Ticket)
            .filter(Ticket.del_flag == "0")
            .filter(
                or_(
                    Ticket.ticket_no.like(f"%{keyword}%"),
                    Ticket.title.like(f"%{keyword}%"),
                    Ticket.description.like(f"%{keyword}%"),
                    Ticket.module_name.like(f"%{keyword}%"),
                    Ticket.category_name.like(f"%{keyword}%"),
                    Ticket.root_cause.like(f"%{keyword}%"),
                    Ticket.solution.like(f"%{keyword}%"),
                )
            )
            .order_by(Ticket.update_time.desc(), Ticket.create_time.desc())
            .limit(limit)
            .all()
        )

    @classmethod
    async def search_tickets_by_keyword_async(
        cls, db: AsyncSession, keyword: str, limit: int = 20
    ) -> list[Ticket]:
        """
        按自然语言关键字匹配工单文本字段（异步主方法，语义与同步版一致）。
        不带 defer：async 会话属性访问触发懒加载会抛 MissingGreenlet（批9 方法论㉜）。
        :param db: 异步数据库会话
        :param keyword: 搜索文本
        :param limit: 返回数量
        :return: 工单列表
        """
        if not keyword:
            return []
        stmt = (
            select(Ticket)
            .where(Ticket.del_flag == "0")
            .where(
                or_(
                    Ticket.ticket_no.like(f"%{keyword}%"),
                    Ticket.title.like(f"%{keyword}%"),
                    Ticket.description.like(f"%{keyword}%"),
                    Ticket.module_name.like(f"%{keyword}%"),
                    Ticket.category_name.like(f"%{keyword}%"),
                    Ticket.root_cause.like(f"%{keyword}%"),
                    Ticket.solution.like(f"%{keyword}%"),
                )
            )
            .order_by(Ticket.update_time.desc(), Ticket.create_time.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_user_options(
        cls, db: AsyncSession, keyword: str | None = None, limit: int = 20
    ) -> list[SysUser]:
        """
        查询可用于工单指派的用户选项。
        :param db: 数据库会话
        :param keyword: 用户名、昵称或手机号关键字
        :param limit: 返回数量限制
        :return: 用户列表
        """
        stmt = select(SysUser).where(SysUser.del_flag == "0", SysUser.status == "0")
        if keyword:
            stmt = stmt.where(
                or_(
                    SysUser.user_name.like(f"%{keyword}%"),
                    SysUser.nick_name.like(f"%{keyword}%"),
                    SysUser.phonenumber.like(f"%{keyword}%"),
                )
            )
        stmt = stmt.order_by(SysUser.user_id.asc()).limit(limit)
        return list((await db.execute(stmt)).scalars().all())


    @classmethod
    async def get_user_by_id(cls, db: AsyncSession, user_id: int | None) -> SysUser | None:
        """
        根据用户ID查询有效用户。
        :param db: 数据库会话
        :param user_id: 用户ID
        :return: 用户对象
        """
        if not user_id:
            return None
        stmt = select(SysUser).where(SysUser.user_id == user_id, SysUser.del_flag == "0", SysUser.status == "0")
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_user_by_id_sync(cls, db: Session, user_id: int | None) -> SysUser | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        if not user_id:
            return None
        return (
            db.query(SysUser).filter(SysUser.user_id == user_id, SysUser.del_flag == "0", SysUser.status == "0").first()
        )

    @classmethod
    async def get_ticket_similarity_profile_async(
        cls, db: AsyncSession, ticket_id: int
    ) -> TicketSimilarityProfile | None:
        """
        按工单ID读取相似检索画像（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :return: 相似检索画像
        """
        stmt = select(TicketSimilarityProfile).where(TicketSimilarityProfile.ticket_id == ticket_id).limit(1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_ticket_similarity_signals_async(
        cls, db: AsyncSession, ticket_id: int
    ) -> list[TicketSimilaritySignal]:
        """
        读取工单全部精确信号（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :return: 信号列表
        """
        stmt = select(TicketSimilaritySignal).where(TicketSimilaritySignal.ticket_id == ticket_id)
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def upsert_ticket_similarity_profile_async(
        cls, db: AsyncSession, profile: TicketSimilarityProfile
    ) -> TicketSimilarityProfile:
        """
        新增或更新工单相似检索画像（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param profile: 画像实体
        :return: 保存后的画像实体
        """
        existing = await cls.get_ticket_similarity_profile_async(db, profile.ticket_id)
        if not existing:
            db.add(profile)
            await db.flush()
            return profile
        for key in (
            "environment",
            "normalized_version_key",
            "extraction_source",
            "extraction_confidence",
            "profile_revision",
            "content_hash",
        ):
            setattr(existing, key, getattr(profile, key))
        existing.updated_at = datetime.now()
        await db.flush()
        return existing

    @classmethod
    async def upsert_embedding_record_async(cls, db: AsyncSession, record: EmbeddingRecord) -> EmbeddingRecord:
        """
        新增或更新对象向量记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param record: 向量记录对象
        :return: 保存后的向量记录
        """
        stmt = select(EmbeddingRecord).where(
            EmbeddingRecord.object_type == record.object_type,
            EmbeddingRecord.object_id == record.object_id,
            EmbeddingRecord.embedding_scope == record.embedding_scope,
            EmbeddingRecord.embedding_model == record.embedding_model,
            EmbeddingRecord.embedding_version == record.embedding_version,
        )
        existing = (await db.execute(stmt)).scalars().first()
        if existing:
            existing.embedding_scope = record.embedding_scope
            existing.embedding_dimension = record.embedding_dimension
            existing.embedding = record.embedding
            existing.content_hash = record.content_hash
            existing.metadata_snapshot = record.metadata_snapshot
            existing.quality_status = record.quality_status
            existing.source_revision = record.source_revision
            existing.verified_at = record.verified_at
            existing.verified_by = record.verified_by
            existing.create_time = datetime.now()
            await db.flush()
            return existing
        db.add(record)
        await db.flush()
        return record

    @classmethod
    async def list_tickets_for_embedding_async(
        cls, db: AsyncSession, *, offset: int = 0, limit: int = 100, ticket_ids: list[int] | None = None
    ) -> list[Ticket]:
        """
        分页查询需要重建向量的有效工单（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param offset: 分页偏移量
        :param limit: 返回数量
        :param ticket_ids: 可选的指定工单ID列表
        :return: 工单列表
        """
        stmt = select(Ticket).where(Ticket.del_flag == "0")
        if ticket_ids is not None:
            if not ticket_ids:
                return []
            stmt = stmt.where(Ticket.ticket_id.in_(ticket_ids))
        stmt = stmt.order_by(Ticket.update_time.desc(), Ticket.create_time.desc()).offset(offset).limit(limit)
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def count_tickets_for_embedding_async(cls, db: AsyncSession, ticket_ids: list[int] | None = None) -> int:
        """
        统计需要重建向量的有效工单数量（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_ids: 可选的指定工单ID列表
        :return: 工单数量
        """
        stmt = select(func.count(Ticket.ticket_id)).where(Ticket.del_flag == "0")
        if ticket_ids is not None:
            if not ticket_ids:
                return 0
            stmt = stmt.where(Ticket.ticket_id.in_(ticket_ids))
        return int((await db.execute(stmt)).scalar() or 0)
