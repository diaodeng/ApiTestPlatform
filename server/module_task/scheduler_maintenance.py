import json
import time
from datetime import date, datetime, timedelta
from datetime import time as datetime_time
from typing import Any

from config.database import AsyncSessionLocal, SessionLocal
from module_hrm.entity.vo.report_vo import ReportDelModel
from module_hrm.service.report_service import ReportService
from module_task.celery_job_models import CeleryPeriodicTask
from module_task.runtime_control import TaskStopRequestedError, is_task_stop_requested
from modules.credential.service.credential_refresh_service import CredentialRefreshService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.stats.ticket_custom_statistics_service import TicketCustomStatisticsService
from modules.ticket.service.stats.ticket_statistics_snapshot_service import TicketStatisticsSnapshotService
from modules.ticket.service.stats.ticket_topic_stats_service import TicketTopicStatsService
from modules.ticket.service.sync.ticket_bitable_pull_service import TicketBitablePullService
from modules.ticket.service.sync.ticket_remote_sync_service import TicketRemoteSyncService
from modules.ticket.service.sync.ticket_sync_notification_job_service import TicketSyncNotificationJobService
from modules.ticket.util.ticket_statistics_time_util import TicketStatisticsTimeUtil
from utils.log_util import logger

from .task_register import register_job


def _build_remote_sync_override(
    *,
    consumer: str | None = None,
    limit: int | None = None,
    include_closed: bool | None = None,
    pull_url: str | None = None,
    ack_url: str | None = None,
    source_system: str | None = None,
    credential_binding_id: str | None = None,
    origin: str | None = None,
) -> dict[str, Any]:
    """
    组装远端工单同步覆盖配置。

    :param consumer: 同步消费者。
    :param limit: 拉取上限。
    :param include_closed: 是否包含关闭工单。
    :param pull_url: 拉取地址。
    :param ack_url: 回写地址。
    :param source_system: 远端系统标识。
    :param credential_binding_id: 远端同步凭证绑定 ID。
    :param origin: 可选的非敏感 Origin 请求头。
    :return: 覆盖配置字典。
    """
    override: dict[str, Any] = {}
    remote_sync: dict[str, Any] = {}
    if consumer is not None:
        remote_sync["consumer"] = consumer
    if limit is not None:
        remote_sync["limit"] = limit
    if include_closed is not None:
        remote_sync["includeClosed"] = include_closed
    if pull_url is not None:
        remote_sync["pullUrl"] = pull_url
    if ack_url is not None:
        remote_sync["ackUrl"] = ack_url
    if source_system is not None:
        remote_sync["sourceSystem"] = source_system
    if credential_binding_id is not None:
        remote_sync["credentialBindingId"] = credential_binding_id
    if origin is not None:
        remote_sync["origin"] = origin
    if remote_sync:
        override["remoteSync"] = remote_sync
    return override


def _build_person_reminder_config_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取人员催办覆盖配置。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置；为空的字段由全局同步参数配置兜底。
    """
    nested_config = kwargs.pop("personReminder", None)
    if nested_config is None:
        nested_config = kwargs.pop("person_reminder", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is not None and str(value).strip() != "":
            source_config[key] = value
    field_aliases = {
        "appToken": ("appToken", "app_token"),
        "tableId": ("tableId", "table_id"),
        "viewId": ("viewId", "view_id", "view"),
        "filterFormula": ("filterFormula", "filter_formula", "feishuFilter", "feishu_filter", "filter"),
        "personField": ("personField", "person_field", "personFieldName", "person_field_name"),
        "timeField": ("timeField", "time_field", "timeFieldName", "time_field_name"),
        "dataSource": ("dataSource", "data_source"),
        "pageSize": ("pageSize", "page_size"),
        # 固定收件人覆盖：非空时催办清单整单直发这些收件人（邮箱或姓名，支持列表或逗号分隔），
        # 优先级高于全局 circleMode/receiverRules；姓名需能命中系统用户表。
        "receivers": ("receivers", "receiver", "receiverEmails", "receiver_emails"),
        # 收件人圈定模式覆盖：person=按数据人员字段聚合；rule=按 receiverRules 条件圈收件人。
        "circleMode": ("circleMode", "circle_mode"),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                value = source_config.get(alias)
                if value is not None and str(value).strip() != "":
                    override[target_key] = value
                break
    # receivers 允许以列表形式写入任务 kwargs（JSON），列表直接透传。
    raw_receivers = kwargs.pop("receivers", None)
    if raw_receivers is None:
        raw_receivers = kwargs.pop("receiver", None)
    if raw_receivers is not None:
        override["receivers"] = raw_receivers
    # receiverRules 允许整组规则覆盖（列表结构原样透传，由 normalize 阶段校验）。
    raw_rules = kwargs.pop("receiverRules", None)
    if raw_rules is None:
        raw_rules = kwargs.pop("receiver_rules", None)
    if raw_rules is not None:
        override["receiverRules"] = raw_rules
    return override


def _build_bitable_pull_config_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取飞书多维表格主动拉取覆盖配置。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置。
    """
    nested_config = kwargs.pop("bitablePull", None)
    if nested_config is None:
        nested_config = kwargs.pop("bitable_pull", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, str) and str(value).strip() == "":
            continue
        source_config[key] = value
    field_aliases = {
        "enabled": ("enabled",),
        "appId": ("appId", "app_id"),
        "appSecret": ("appSecret", "app_secret"),
        "appToken": ("appToken", "app_token"),
        "tableId": ("tableId", "table_id"),
        "viewId": ("viewId", "view_id", "view"),
        "pageSize": ("pageSize", "page_size"),
        "filterFormula": ("filterFormula", "filter_formula", "filter"),
        "sourceSystem": ("sourceSystem", "source_system"),
        "ticketNoField": ("ticketNoField", "ticket_no_field"),
        "updatedAtField": ("updatedAtField", "updated_at_field"),
        "sortField": ("sortField", "sort_field"),
        "includeRecordUrl": ("includeRecordUrl", "include_record_url"),
        "createdAfter": ("createdAfter", "created_after", "startTime", "start_time", "beginTime", "begin_time"),
        "createdBefore": ("createdBefore", "created_before", "endTime", "end_time"),
        "forceSync": ("forceSync", "force_sync"),
        "autoAppendTimeFilter": ("autoAppendTimeFilter", "auto_append_time_filter"),
        "fieldMappings": ("fieldMappings", "field_mappings"),
        "automation": ("automation",),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                override[target_key] = source_config.get(alias)
                break
    return override


def _pop_keyword_override(kwargs: dict[str, Any], *aliases: str) -> list[str] | str | None:
    """
    从定时任务参数中提取可合并的关键词配置。

    :param kwargs: 定时任务关键字参数。
    :param aliases: 允许的参数别名。
    :return: 原始关键词配置；未传入时返回 None。
    """
    for alias in aliases:
        if alias in kwargs:
            return kwargs.pop(alias)
    return None


@register_job("module_task.scheduler_maintenance.cleanup_test_reports")
def cleanup_test_reports(
    *args,
    report_ids: list[int | str] | None = None,
    begin_time=None,
    end_time=None,
    user_id: int | None = None,
    **kwargs,
):
    """
    清理测试报告定时任务。

    :param report_ids: 报告ID列表，优先按ID清理。
    :param begin_time: 开始时间。
    :param end_time: 结束时间。
    :param user_id: 用户ID，选填后仅清理该用户对应报告。
    :return: 清理结果摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    cleanup_model = ReportDelModel.model_validate(
        {
            "reportIds": report_ids or kwargs.pop("reportIds", None) or kwargs.pop("report_ids", None) or [],
            "beginTime": begin_time if begin_time is not None else kwargs.pop("beginTime", None),
            "endTime": end_time if end_time is not None else kwargs.pop("endTime", None),
            "userId": user_id if user_id is not None else kwargs.pop("userId", None),
        }
    )
    with SessionLocal() as db:
        # 删除逻辑为纯同步 DB 操作，直接走同步变体；不再经 asyncio.run 包装，
        # 避免临时事件循环与异步连接池的循环亲和问题（同凭证刷新任务 10-01 修复）。
        result = ReportService.delete_reports_sync(db, cleanup_model)
    deleted_count = int((result.result or {}).get("deletedCount") or 0) if isinstance(result.result, dict) else 0
    logger.info(
        "测试报告清理任务执行完成 | deleted_count={}, report_ids={}, begin_time={}, end_time={}, user_id={}",
        deleted_count,
        cleanup_model.report_ids,
        cleanup_model.begin_time,
        cleanup_model.end_time,
        cleanup_model.user_id,
    )
    return {
        "deletedCount": deleted_count,
        "message": result.message,
    }


@register_job("module_task.scheduler_maintenance.pull_public_ticket_sync")
def pull_public_ticket_sync(
    *args,
    consumer: str | None = None,
    limit: int | None = None,
    include_closed: bool | None = None,
    pull_url: str | None = None,
    ack_url: str | None = None,
    source_system: str | None = None,
    credential_binding_id: str | None = None,
    origin: str | None = None,
    **kwargs,
):
    """
    远端工单拉取定时任务。

    :param consumer: 同步消费者，未传则使用系统配置。
    :param limit: 拉取上限，未传则使用系统配置。
    :param include_closed: 是否包含关闭工单。
    :param pull_url: 拉取地址覆盖值。
    :param ack_url: 回写地址覆盖值。
    :param source_system: 远端系统标识覆盖值。
    :param credential_binding_id: 凭证绑定覆盖值。
    :param origin: 非敏感 Origin 覆盖值。
    :return: 同步结果摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_remote_sync_override(
        consumer=consumer if consumer is not None else kwargs.pop("consumer", None),
        limit=limit if limit is not None else kwargs.pop("limit", None),
        include_closed=include_closed if include_closed is not None else kwargs.pop("includeClosed", None),
        pull_url=pull_url if pull_url is not None else kwargs.pop("pullUrl", None),
        ack_url=ack_url if ack_url is not None else kwargs.pop("ackUrl", None),
        source_system=source_system if source_system is not None else kwargs.pop("sourceSystem", None),
        credential_binding_id=credential_binding_id if credential_binding_id is not None else kwargs.pop("credentialBindingId", None),
        origin=origin if origin is not None else kwargs.pop("origin", None),
    )
    with SessionLocal() as db:
        result = TicketRemoteSyncService.sync_remote_pending_tickets(
            db,
            current_user=None,
            remote_sync_override=override,
        )
    logger.info(
        f"远端工单拉取任务执行完成 | consumer={result.get('consumer')}, "
        f"pulled={result.get('pulledCount')}, synced={result.get('syncedCount')}, "
        f"skipped={result.get('skippedCount')}, failed={result.get('failedCount')}, "
        f"acked={result.get('ackedCount')}"
    )
    return result


@register_job("module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync")
def pull_feishu_bitable_ticket_sync(
    *args,
    **kwargs,
):
    """
    飞书多维表格工单主动拉取定时任务。

    :param kwargs: 支持 bitablePull 嵌套对象或平铺字段覆盖 appToken/tableId/viewId/
        filterFormula/pageSize/fieldMappings/createdAfter。
    :return: 执行结果摘要。
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_bitable_pull_config_override(kwargs)
    with SessionLocal() as db:
        result = TicketBitablePullService.run_bitable_pull_services(
            db,
            trigger_source="scheduler",
            current_user=None,
            bitable_pull_override=override,
        )
    logger.info(
        f"飞书多维表格主动拉取任务执行完成 | record_count={result.get('recordCount')} "
        f"synced={result.get('syncedCount')} skipped={result.get('skippedCount')} "
        f"failed={result.get('failedCount')} override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.ticket_person_overdue_reminder")
def ticket_person_overdue_reminder(
    *args,
    user_id: int | None = None,
    email: str | None = None,
    **kwargs,
):
    """
    工单人维度催办定时任务。

    :param user_id: 可选用户ID，传入后仅提醒该用户。
    :param email: 可选邮箱，传入后仅提醒该邮箱对应用户。
    :param kwargs: 支持 appToken/tableId/viewId/filterFormula/personField/timeField 等任务级覆盖配置。
    :return: 执行结果摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")

    resolved_user_id = user_id if user_id is not None else kwargs.pop("userId", None)
    resolved_emails = email if email is not None else kwargs.pop("email", [])
    is_all_raw = kwargs.pop("isAll", False)
    is_all = (
        str(is_all_raw).strip().lower() in {"1", "true", "yes", "y", "on"}
        if isinstance(is_all_raw, str)
        else bool(is_all_raw)
    )
    person_config_override = _build_person_reminder_config_override(kwargs)
    if is_all:
        with SessionLocal() as db:
            result = TicketSyncNotificationJobService.run_person_reminder_services(
                db,
                trigger_source="scheduler",
                is_all=is_all,
                person_config_override=person_config_override,
            )
        logger.info(
            f"工单人维度全员催办任务执行完成 | sent_people={result.get('sentPeople')} "
            f"sent_push_count={result.get('sentPushCount')} skipped={result.get('skipped')} "
            f"override_keys={list(person_config_override.keys())}"
        )
        return result


    try:
        if resolved_emails and isinstance(resolved_emails, str):
            parsed_emails = json.loads(resolved_emails)
            resolved_emails = parsed_emails if isinstance(parsed_emails, list) else [parsed_emails]
    except Exception:
        resolved_emails = [resolved_emails]
    if not isinstance(resolved_emails, list):
        resolved_emails = [resolved_emails] if resolved_emails else []

    normalized_user_id = None
    try:
        if resolved_user_id not in (None, ""):
            normalized_user_id = int(resolved_user_id)
    except Exception:
        normalized_user_id = None
    if normalized_user_id and not resolved_emails:
        resolved_emails = [None]
    result = {"skipped": True, "skipReason": "未指定用户或邮箱"}
    for resolved_email in resolved_emails:
        with SessionLocal() as db:
            result = TicketSyncNotificationJobService.run_person_reminder_services(
                db,
                trigger_source="scheduler",
                user_id=normalized_user_id,
                email=str(resolved_email or "").strip() or None,
                person_config_override=person_config_override,
            )
        logger.info(
            f"工单人维度催办任务执行完成 | user_id={resolved_user_id or '-'} "
            f"email={resolved_email or '-'} sent_people={result.get('sentPeople')} "
            f"sent_push_count={result.get('sentPushCount')} skipped={result.get('skipped')} "
            f"override_keys={list(person_config_override.keys())}"
        )
    return result


@register_job("module_task.scheduler_maintenance.ticket_summary_report")
def ticket_summary_report(
    *args,
    start_time: str | None = None,
    end_time: str | None = None,
    **kwargs,
):
    """
    工单汇总统计通知定时任务。

    :param start_time: 可选统计开始时间，支持日期时间字符串。
    :param end_time: 可选统计结束时间，支持日期时间字符串。
    :return: 执行结果摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")

    resolved_start_time = start_time if start_time is not None else kwargs.pop("startTime", None)
    resolved_end_time = end_time if end_time is not None else kwargs.pop("endTime", None)

    with SessionLocal() as db:
        result = TicketSyncNotificationJobService.run_summary_report_services(
            db,
            trigger_source="scheduler",
            start_time=resolved_start_time,
            end_time=resolved_end_time,
        )
    logger.info(
        "工单汇总统计通知任务执行完成 | start_time={} end_time={} push_success={} chat_success={} skipped={}",
        resolved_start_time or "-",
        resolved_end_time or "-",
        result.get("pushSuccessCount"),
        result.get("chatSuccessCount"),
        result.get("skipped"),
    )
    return result


@register_job("module_task.scheduler_maintenance.refresh_credentials")
async def refresh_credentials(*args, **kwargs):
    """统一凭证定时刷新任务，仅刷新已开启自动刷新的 HTTP 凭证。"""
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    # 凭证刷新链路已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动；
    # 异步会话必须在同一事件循环内创建和使用，不允许同步 with 持有 AsyncSession。
    async with AsyncSessionLocal() as db:
        result = await CredentialRefreshService.refresh_due_credentials(db)
    logger.info(
        f"统一凭证刷新任务执行完成 | checked={result['checked']} refreshed={result['refreshed']} "
        f"skipped={result['skipped']} failed={result['failed']}"
    )
    return result


@register_job("module_task.scheduler_maintenance.ticket_custom_statistics_report")
def ticket_custom_statistics_report(
    *args,
    profile_codes: list[str] | str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    **kwargs,
):
    """
    执行当前系统工单自定义统计并按方案通知。

    :param profile_codes: 统计方案编码列表或逗号分隔字符串；留空执行全部启用方案。
    :param start_time: 可选统一开始时间，必须与 end_time 成对传入。
    :param end_time: 可选统一结束时间，必须与 start_time 成对传入。
    :return: 不包含分组明细的执行摘要，避免统计结果写入任务日志。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    raw_codes = profile_codes if profile_codes is not None else kwargs.pop("profileCodes", None)
    resolved_codes = (
        [item.strip() for item in raw_codes.split(",") if item.strip()]
        if isinstance(raw_codes, str)
        else [str(item).strip() for item in raw_codes or [] if str(item).strip()]
    )
    resolved_start_time = start_time if start_time is not None else kwargs.pop("startTime", None)
    resolved_end_time = end_time if end_time is not None else kwargs.pop("endTime", None)
    with SessionLocal() as db:
        results = TicketCustomStatisticsService.run_profiles(
            db,
            trigger_source="scheduler",
            profile_codes=resolved_codes or None,
            start_time=TicketCustomStatisticsService.parse_config_datetime(resolved_start_time),
            end_time=TicketCustomStatisticsService.parse_config_datetime(resolved_end_time),
            send=True,
        )
    summary = {
        "profileCount": len(results),
        "profiles": [
            {
                "profileCode": item.get("profileCode"),
                "totalCount": item.get("totalCount"),
                "notification": item.get("notification"),
            }
            for item in results
        ],
    }
    logger.info(
        f"自定义工单统计任务执行完成: profiles={len(results)}, "
        f"profile_codes={resolved_codes or 'all'}, start_time={resolved_start_time or '-'}, "
        f"end_time={resolved_end_time or '-'}"
    )
    return summary


@register_job("module_task.scheduler_maintenance.ticket_daily_statistics_snapshot")
def ticket_daily_statistics_snapshot(
    *args,
    statistics_date: str | None = None,
    begin_date: str | None = None,
    end_date: str | None = None,
    **kwargs,
):
    """
    工单每日统计快照任务，支持三种调用模式：
    1. 默认模式（不传参）：统计昨天的快照数据。
    2. 单日模式（传 statistics_date）：统计指定日期的快照数据。
    3. 范围模式（传 begin_date + end_date）：逐日统计指定日期范围内的快照数据。

    :param statistics_date: 单日日期，格式 YYYY-MM-DD；与 begin_date/end_date 互斥。
    :param begin_date: 范围开始日期（含），格式 YYYY-MM-DD。
    :param end_date: 范围结束日期（含），格式 YYYY-MM-DD。
    :return: 单日模式返回单日执行摘要；范围模式返回汇总（处理天数、总 leaf 数）。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")

    # 范围模式：逐日循环生成快照
    if begin_date and end_date:
        return _run_snapshot_range(task_id, begin_date, end_date)

    # 单日模式：统计指定日期
    if statistics_date:
        return _run_snapshot_single(statistics_date)

    # 默认模式：统计昨天
    return _run_snapshot_single((date.today() - timedelta(days=1)).isoformat())


@register_job("module_task.scheduler_maintenance.ticket_business_week_statistics_snapshot")
def ticket_business_week_statistics_snapshot(
    *args,
    period_start_time: str | None = None,
    business_week_start: str | None = None,
    begin_time: str | None = None,
    end_time: str | None = None,
    **kwargs,
):
    """
    工单业务周统计快照任务，支持默认上一完整业务周、单个业务周和范围补跑。

    :param period_start_time: 单个业务周开始时间，格式 YYYY-MM-DD HH:MM:SS 或 YYYY-MM-DD。
    :param business_week_start: period_start_time 的别名。
    :param begin_time: 范围补跑开始时间，按 7 天步进。
    :param end_time: 范围补跑结束时间，按 7 天步进。
    :return: 单个业务周或范围补跑摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    resolved_start = period_start_time or business_week_start or kwargs.pop("periodStartTime", None)
    resolved_begin = begin_time or kwargs.pop("beginTime", None)
    resolved_end = end_time or kwargs.pop("endTime", None)
    if resolved_begin and resolved_end:
        return _run_business_week_snapshot_range(task_id, resolved_begin, resolved_end)
    if resolved_start:
        return _run_business_week_snapshot_single(resolved_start)
    return _run_business_week_snapshot_single(None)


def _run_snapshot_single(date_str: str) -> dict[str, Any]:
    """
    执行单日快照生成。

    :param date_str: 目标日期字符串，格式 YYYY-MM-DD。
    :return: 快照执行结果摘要。
    """
    target_date = date.fromisoformat(date_str)
    logger.info(f"工单每日统计快照任务开始执行 | target_date={target_date}")
    with SessionLocal() as db:
        result = TicketStatisticsSnapshotService.build_daily_snapshot(db, target_date)
    logger.info(
        f"工单每日统计快照任务执行完成 | statistics_date={result.get('statisticsDate')}, "
        f"submitted_count={result.get('submitted_count')}, processed_count={result.get('processed_count')}"
    )
    return result


def _run_snapshot_range(task_id: int, begin_date: str, end_date: str) -> dict[str, Any]:
    """
    按日期范围逐日生成快照，每天独立 commit，某天失败不影响其他天。

    :param task_id: 任务 ID，用于检查终止标记。
    :param begin_date: 范围开始日期字符串，格式 YYYY-MM-DD。
    :param end_date: 范围结束日期字符串，格式 YYYY-MM-DD。
    :return: 范围执行汇总。
    """
    current = date.fromisoformat(begin_date)
    end = date.fromisoformat(end_date)
    total_days = 0
    total_leaf = 0
    failed_days: list[str] = []
    logger.info(f"工单每日统计快照任务开始范围执行 | begin_date={begin_date}, end_date={end_date}")
    while current <= end:
        # 检查任务终止标记
        if task_id and is_task_stop_requested(task_id):
            logger.info(f"工单每日统计快照范围任务已手动终止 | 已处理天数={total_days}, 当前日期={current}")
            raise TaskStopRequestedError("任务已手动终止")
        try:
            logger.info(f"工单每日统计快照范围执行中 | current_date={current}")
            with SessionLocal() as db:
                result = TicketStatisticsSnapshotService.build_daily_snapshot(db, current)
            total_days += 1
            total_leaf += result.get("leafCount", 0)
        except TaskStopRequestedError:
            raise
        except Exception as e:
            # 某天失败记录异常，继续下一天
            logger.error(f"工单每日统计快照范围执行失败 | current_date={current}, error={e}")
            failed_days.append(current.isoformat())
        current += timedelta(days=1)
    summary = {
        "mode": "range",
        "begin_date": begin_date,
        "end_date": end_date,
        "total_days": total_days,
        "total_leaf_count": total_leaf,
        "failed_days": failed_days,
    }
    logger.info(
        f"工单每日统计快照范围任务执行完成 | total_days={total_days}, "
        f"total_leaf_count={total_leaf}, failed_days={failed_days}"
    )
    return summary


def _parse_business_week_start(value: str | None, config: dict[str, Any] | None = None) -> datetime | None:
    """
    解析业务周开始时间，日期字符串会使用业务周配置中的开始时刻。

    :param value: 时间字符串。
    :param config: 业务周配置，日期字符串补齐时刻时使用。
    :return: datetime；空值返回 None。
    """
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        active_config = TicketStatisticsTimeUtil.normalize_config(config)
        return datetime.combine(
            date.fromisoformat(text),
            datetime_time.fromisoformat(active_config["businessWeekStartTime"]),
        )


def _run_business_week_snapshot_single(period_start_time: str | None) -> dict[str, Any]:
    """
    执行单个业务周快照生成。

    :param period_start_time: 业务周开始时间字符串；为空时由服务取上一完整业务周。
    :return: 快照执行结果摘要。
    """
    with SessionLocal() as db:
        config = TicketStatisticsTimeUtil.get_config_sync(db)
        start_time = _parse_business_week_start(period_start_time, config)
        logger.info(f"工单业务周统计快照任务开始执行 | period_start_time={start_time or 'previous_completed'}")
        result = TicketStatisticsSnapshotService.build_business_week_snapshot(db, start_time, config)
    logger.info(
        f"工单业务周统计快照任务执行完成 | period_start={result.get('periodStartTime')}, "
        f"submitted_count={result.get('submitted_count')}, processed_count={result.get('processed_count')}"
    )
    return result


def _run_business_week_snapshot_range(task_id: int, begin_time: str, end_time: str) -> dict[str, Any]:
    """
    按业务周开始时间范围逐周生成快照，每周独立 commit，某周失败不影响其他周。

    :param task_id: 任务 ID，用于检查终止标记。
    :param begin_time: 范围开始时间字符串。
    :param end_time: 范围结束时间字符串。
    :return: 范围执行汇总。
    """
    with SessionLocal() as db:
        config = TicketStatisticsTimeUtil.get_config_sync(db)
    current = _parse_business_week_start(begin_time, config)
    end = _parse_business_week_start(end_time, config)
    if current is None or end is None:
        raise ValueError("begin_time 和 end_time 不能为空")
    total_weeks = 0
    total_leaf = 0
    failed_weeks: list[str] = []
    logger.info(f"工单业务周统计快照任务开始范围执行 | begin_time={begin_time}, end_time={end_time}")
    while current <= end:
        if task_id and is_task_stop_requested(task_id):
            logger.info(f"工单业务周统计快照范围任务已手动终止 | 已处理周数={total_weeks}, 当前开始={current}")
            raise TaskStopRequestedError("任务已手动终止")
        try:
            logger.info(f"工单业务周统计快照范围执行中 | period_start_time={current}")
            with SessionLocal() as db:
                result = TicketStatisticsSnapshotService.build_business_week_snapshot(db, current)
            total_weeks += 1
            total_leaf += int(result.get("leafCount") or 0)
        except TaskStopRequestedError:
            raise
        except Exception as e:
            logger.error(f"工单业务周统计快照范围执行失败 | period_start_time={current}, error={e}")
            failed_weeks.append(current.strftime("%Y-%m-%d %H:%M:%S"))
        current += timedelta(days=7)
    summary = {
        "mode": "business_week_range",
        "begin_time": begin_time,
        "end_time": end_time,
        "total_weeks": total_weeks,
        "total_leaf_count": total_leaf,
        "failed_weeks": failed_weeks,
    }
    logger.info(
        f"工单业务周统计快照范围任务执行完成 | total_weeks={total_weeks}, "
        f"total_leaf_count={total_leaf}, failed_weeks={failed_weeks}"
    )
    return summary


@register_job("module_task.scheduler_maintenance.ticket_topic_stats_report")
def ticket_topic_stats_report(
    *args,
    start_date: str | None = None,
    end_date: str | None = None,
    sources: list[dict[str, Any]] | None = None,
    app_id: str | None = None,
    app_secret: str | None = None,
    receive_chat_ids: list[str] | str | None = None,
    send: bool | None = None,
    keyword: str = "TRunner",
    category_mode: str | None = None,
    ai_provider_code: str | None = None,
    ai_prompt_code: str | None = None,
    ai_prompt_content: str | None = None,
    coupon_keywords: list[str] | str | None = None,
    stamp_keywords: list[str] | str | None = None,
    member_keywords: list[str] | str | None = None,
    promo_keywords: list[str] | str | None = None,
    closed_keywords: list[str] | str | None = None,
    conclusion_keywords: list[str] | str | None = None,
    page_size: int | None = None,
    **kwargs,
):
    """
    专题工单会话状态统计定时任务。

    :param start_date: 统计开始日期，格式 YYYY-MM-DD；为空时取上海时区当天。
    :param end_date: 统计结束日期，格式 YYYY-MM-DD；为空时取上海时区当天。
    :param sources: 飞书群来源列表，每项包含 name、chatId/chat_id、priority。
    :param app_id: 飞书应用 app_id。
    :param app_secret: 飞书应用 app_secret。
    :param receive_chat_ids: 发送统计卡片的群 chat_id 列表；为空时默认发到 sources 中配置的群。
    :param send: 是否发送飞书卡片。
    :param keyword: 卡片副标题关键字。
    :param category_mode: 分类模式，keywords 保留关键词模式，ai 启用 AI 自动分类。
    :param ai_provider_code: AI 分类 Provider 编码。
    :param ai_prompt_code: AI 分类提示词编码。
    :param ai_prompt_content: AI 分类提示词正文，优先级高于提示词编码。
    :param coupon_keywords: “券”分类补充关键词。
    :param stamp_keywords: “印花”分类补充关键词。
    :param member_keywords: “会员”分类补充关键词。
    :param promo_keywords: “促销”分类补充关键词。
    :param closed_keywords: “有结论”中的关闭类补充关键词。
    :param conclusion_keywords: “有结论”中的结论类补充关键词。
    :param page_size: 单页拉取消息数量。
    :return: 统计结果摘要。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")

    resolved_sources = sources if sources is not None else kwargs.pop("sources", None)
    resolved_start_date = start_date if start_date is not None else kwargs.pop("startDate", None)
    resolved_end_date = end_date if end_date is not None else kwargs.pop("endDate", None)
    resolved_app_id = app_id if app_id is not None else kwargs.pop("appId", None)
    resolved_app_secret = app_secret if app_secret is not None else kwargs.pop("appSecret", None)
    resolved_receive_chat_ids = receive_chat_ids if receive_chat_ids is not None else (
        kwargs.pop("receiveChatIds", None) or kwargs.pop("appChatIds", None)
    )
    resolved_send = bool(send if send is not None else kwargs.pop("send", False))
    resolved_keyword = keyword if keyword is not None else kwargs.pop("keyword", "TRunner")
    resolved_category_mode = category_mode if category_mode is not None else kwargs.pop("categoryMode", None)
    resolved_ai_provider_code = ai_provider_code if ai_provider_code is not None else kwargs.pop("aiProviderCode", None)
    resolved_ai_prompt_code = ai_prompt_code if ai_prompt_code is not None else kwargs.pop("aiPromptCode", None)
    resolved_ai_prompt_content = (
        ai_prompt_content if ai_prompt_content is not None else kwargs.pop("aiPromptContent", None)
    )
    resolved_coupon_keywords = coupon_keywords if coupon_keywords is not None else _pop_keyword_override(
        kwargs, "couponKeywords", "coupon_keywords"
    )
    resolved_stamp_keywords = stamp_keywords if stamp_keywords is not None else _pop_keyword_override(
        kwargs, "stampKeywords", "stamp_keywords"
    )
    resolved_member_keywords = member_keywords if member_keywords is not None else _pop_keyword_override(
        kwargs, "memberKeywords", "member_keywords"
    )
    resolved_promo_keywords = promo_keywords if promo_keywords is not None else _pop_keyword_override(
        kwargs, "promoKeywords", "promo_keywords"
    )
    resolved_closed_keywords = closed_keywords if closed_keywords is not None else _pop_keyword_override(
        kwargs, "closedKeywords", "closed_keywords"
    )
    resolved_conclusion_keywords = conclusion_keywords if conclusion_keywords is not None else _pop_keyword_override(
        kwargs, "conclusionKeywords", "conclusion_keywords"
    )
    resolved_page_size = page_size if page_size is not None else kwargs.pop("pageSize", 50)

    logger.info(
        f"专题工单会话状态统计任务开始 | start_date={resolved_start_date or '-'} "
        f"end_date={resolved_end_date or '-'} source_count={len(resolved_sources or [])} "
        f"send={resolved_send} keyword={resolved_keyword or '-'} category_mode={resolved_category_mode or 'keywords'}"
    )
    owner_user_id = None
    try:
        with SessionLocal() as db:
            if task_id:
                task_row = db.query(CeleryPeriodicTask).filter(CeleryPeriodicTask.task_id == task_id).first()
                owner_user_id = int(getattr(task_row, "owner_user_id", 0) or 0) or None
            resolved_ai_provider_code, resolved_ai_prompt_code, resolved_ai_prompt_content = (
                TicketTopicStatsService.resolve_ai_classify_config(
                    db,
                    ai_provider_code=resolved_ai_provider_code,
                    ai_prompt_code=resolved_ai_prompt_code,
                    ai_prompt_content=resolved_ai_prompt_content,
                    user_id=owner_user_id,
                )
            )
            result = TicketTopicStatsService.run_topic_stats(
                db=db,
                start_date=resolved_start_date,
                end_date=resolved_end_date,
                sources=resolved_sources,
                app_id=resolved_app_id,
                app_secret=resolved_app_secret,
                receive_chat_ids=resolved_receive_chat_ids,
                send=resolved_send,
                keyword=str(resolved_keyword or "TRunner"),
                category_mode=str(resolved_category_mode or "keywords"),
                ai_provider_code=resolved_ai_provider_code,
                ai_prompt_code=resolved_ai_prompt_code,
                ai_prompt_content=resolved_ai_prompt_content,
                coupon_keywords=resolved_coupon_keywords,
                stamp_keywords=resolved_stamp_keywords,
                member_keywords=resolved_member_keywords,
                promo_keywords=resolved_promo_keywords,
                closed_keywords=resolved_closed_keywords,
                conclusion_keywords=resolved_conclusion_keywords,
                page_size=int(resolved_page_size or 50),
            )
    except Exception as exc:
        logger.exception(f"专题工单会话状态统计任务执行失败: error={exc}")
        raise
    logger.info(
        f"专题工单会话状态统计任务完成 | total={result['summary']['total']} "
        f"status={result['summary']['status']} category={result['summary']['category']}"
    )
    return {
        "range": result.get("range"),
        "summary": result.get("summary"),
        "sent": bool(result.get("response")),
        "response": result.get("response"),
    }


@register_job("module_task.scheduler_maintenance.scan_log_pull_records")
def scan_log_pull_records(*args, **kwargs):
    """
    日志拉取记录后台扫描任务。

    周期性执行：提交待提交的外部申请、单次探测外部平台结果（命中可下载则投递下载解析）、
    标记轮询超时失败。轮询不再占用后台线程，任务提交与轮询不受并发数限制。

    :return: 扫描摘要字典。
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    result: dict[str, Any] = {}
    try:
        with SessionLocal() as db:
            result = TicketLogPullService.scan_pending_records(db)
    except Exception as exc:
        logger.exception(f"日志拉取周期扫描任务执行失败: error={exc}")
        raise
    logger.info(
        f"日志拉取周期扫描完成 | scanned={result.get('scanned', 0)} "
        f"submitted={result.get('submitted', 0)} expired={result.get('expired', 0)} "
        f"failed={result.get('failed', 0)} downloading={result.get('downloading', 0)} "
        f"pending={result.get('pending', 0)}"
    )
    return result


@register_job("module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks")
def scan_pending_recovery_ai_tasks(*args, **kwargs):
    """
    工单 AI 分析连接中断恢复扫描任务。

    周期性执行：扫描 pending_recovery（连接中断等待补交）状态的 AI 分析任务，
    Agent 补交结果已写入 Redis 结果缓存时重新排队恢复写回；超过恢复期限仍无
    结果时置为失败并发送失败通知。任务本身只负责停止标记检查、会话创建和服务
    调用，业务逻辑见 TicketAiRecoveryService。

    :return: 扫描摘要字典。
    """
    from modules.ticket.service.ai.ticket_ai_recovery_service import TicketAiRecoveryService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    result: dict[str, Any] = {}
    try:
        with SessionLocal() as db:
            result = TicketAiRecoveryService.scan_pending_recovery_tasks(db)
    except Exception as exc:
        logger.exception(f"工单AI分析恢复扫描任务执行失败: error={exc}")
        raise
    if result.get("scanned", 0):
        logger.info(
            f"工单AI分析恢复扫描完成 | scanned={result.get('scanned', 0)} "
            f"recovered={result.get('recovered', 0)} expired={result.get('expired', 0)} "
            f"waiting={result.get('waiting', 0)} failed={result.get('failed', 0)}"
        )
    return result


@register_job("module_task.scheduler_maintenance.cleanup_configuration_task_resources")
async def cleanup_configuration_task_resources(*args, **kwargs):
    """配置任务资源与传输过期清理任务。

    周期执行：把超过保留期的资源收敛为 EXPIRED、超过 TTL 的活动传输收敛为
    EXPIRED 并联动资源状态。任务只负责停止标记检查和会话创建，业务逻辑见
    ConfigurationTaskMaintenanceService。

    :return: 清理摘要字典。
    """
    from modules.configuration_task.service.task_maintenance_service import ConfigurationTaskMaintenanceService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    limit = int(kwargs.get("limit") or 200)
    try:
        # 维护服务已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动。
        async with AsyncSessionLocal() as db:
            resource_result = await ConfigurationTaskMaintenanceService.cleanup_expired_resources(db, limit=limit)
            transfer_result = await ConfigurationTaskMaintenanceService.cleanup_expired_transfers(db, limit=limit)
    except Exception as exc:
        logger.exception(f"配置任务资源过期清理任务执行失败: error={exc}")
        raise
    total = resource_result.get("expired", 0) + transfer_result.get("expired", 0)
    if total:
        logger.info(
            f"配置任务资源过期清理任务完成 | resources={resource_result} transfers={transfer_result}"
        )
    return {"resources": resource_result, "transfers": transfer_result}


@register_job("module_task.scheduler_maintenance.recover_configuration_task_runs")
async def recover_configuration_task_runs(*args, **kwargs):
    """配置任务运行孤儿恢复任务。

    周期执行：把超过阈值仍无进展的 RUNNING 运行收敛为 FAILED（服务重启或
    Agent 断线导致的孤儿状态），供用户重试。业务逻辑见
    ConfigurationTaskRunService.recover_orphan_running。

    :return: 恢复摘要字典。
    """
    from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    timeout_minutes = int(kwargs.get("timeout_minutes") or 60)
    try:
        # 运行恢复已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动。
        async with AsyncSessionLocal() as db:
            result = await ConfigurationTaskRunService.recover_orphan_running(db, timeout_minutes=timeout_minutes)
    except Exception as exc:
        logger.exception(f"配置任务运行恢复任务执行失败: error={exc}")
        raise
    if result.get("recovered", 0):
        logger.info(
            f"配置任务运行恢复任务完成 | scanned={result.get('scanned', 0)} recovered={result.get('recovered', 0)}"
        )
    return result


@register_job("module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings")
def rebuild_ticket_similarity_embeddings(*args, **kwargs):
    """工单相似度向量兜底重建定时任务。

    建议每日低峰执行：全量扫描有效工单，按内容哈希幂等重建过期/缺失向量。
    内容未变化的工单直接复用已有向量，不产生外部 Embedding 调用；兜底收敛
    AI 分析、手动翻译、手动保存等链路漏刷的向量，以及相似度配置变更
    （字段范围/模型/维度/文本预算调整）导致的全量过期。

    :param kwargs: pageSize 每批处理数量（1-500，默认 200）；
        forceRebuild 是否强制重建全部向量（默认 False，仅重建哈希变化/缺失的工单）。
    :return: 重建结果摘要。
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings开始执行:{start_time}")
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    raw_page_size = kwargs.pop("pageSize", None) or kwargs.pop("page_size", None) or 200
    try:
        page_size = min(max(int(raw_page_size), 1), 500)
    except (TypeError, ValueError):
        page_size = 200
    raw_force_rebuild = kwargs.pop("forceRebuild", None)
    if raw_force_rebuild is None:
        raw_force_rebuild = kwargs.pop("force_rebuild", False)
    force_rebuild = bool(raw_force_rebuild)
    # 重建为纯同步 DB + 外部 Embedding 调用，直接使用同步会话执行；
    # 内部按页提交，单工单失败只记入 failedItems 不中断整体。
    with SessionLocal() as db:
        result = TicketEmbeddingService.rebuild_ticket_embeddings(
            db, page_size=page_size, force_rebuild=force_rebuild
        )
    logger.info(
        f"工单相似度向量兜底重建任务执行完成 | total={result.get('total')} processed={result.get('processed')} "
        f"failed={result.get('failed')} skipped={result.get('skipped')} "
        f"idempotentSkipped={result.get('idempotentSkipped')} forceRebuild={force_rebuild} "
        f"abortReason={result.get('abortReason') or '-'}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings"
        f"执行耗时：{time.time() - start_time}"
    )
    return result
