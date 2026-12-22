import json
import time
from datetime import date, datetime, timedelta
from datetime import time as datetime_time
from typing import Any

from config.database import JobAsyncSessionLocal, SessionLocal
from module_hrm.entity.vo.report_vo import ReportDelModel
from module_hrm.service.report_service import ReportService
from module_task.celery_job_models import CeleryPeriodicTask
from module_task.runtime_control import TaskStopRequestedError, is_task_stop_requested
from modules.credential.service.credential_alert_service import CredentialAlertService
from modules.credential.service.credential_refresh_service import CredentialRefreshService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.log_pull.ticket_store_sync_service import TicketStoreSyncService
from modules.ticket.service.stats.ticket_custom_statistics_service import TicketCustomStatisticsService
from modules.ticket.service.stats.ticket_statistics_snapshot_service import TicketStatisticsSnapshotService
from modules.ticket.service.stats.ticket_topic_stats_service import TicketTopicStatsService
from modules.ticket.service.sync.ticket_bitable_pull_service import TicketBitablePullService
from modules.ticket.service.sync.ticket_remote_sync_service import TicketRemoteSyncService
from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_service_now_sla_service import TicketServiceNowSlaService
from modules.ticket.service.sync.ticket_sg_pull_service import TicketSgPullService
from modules.ticket.service.sync.ticket_snow_bitable_module_backfill_service import (
    TicketSnowBitableModuleBackfillService,
)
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

    按报告 ID 列表或时间范围删除测试报告，支持限定只清理某个用户的报告；
    传了 reportIds 时按 ID 清理（忽略时间范围），否则按时间范围清理。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | reportIds | 数组（报告ID） | 与时间范围二选一 | [] | 按报告 ID 清理，优先于时间范围 |
    | beginTime | 字符串，日期/日期时间 | 与时间范围二选一 | 无 | 时间范围开始 |
    | endTime | 字符串，日期/日期时间 | 与时间范围二选一 | 无 | 时间范围结束 |
    | userId | 数字 | 否 | 无 | 只清理该用户的报告 |

    参数支持驼峰（reportIds/beginTime/endTime/userId）与下划线（report_ids/begin_time/end_time/user_id）两种写法。

    **参数示例：**

    ```json
    {"beginTime": "2026-01-01 00:00:00", "endTime": "2026-02-01 00:00:00", "userId": 4}
    ```

    **注意事项：**
    - 删除操作不可恢复，建议先在报告管理页面确认要清理的范围。
    - 系统会自动注入 _task_id，无需在参数中填写。

    详细文档：web/public/docs/job_tasks.md 的「清理测试报告」小节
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

    从远端系统拉取待同步工单并写入本系统，拉取后自动回写确认（ack）；
    所有参数均可选，不传时使用「系统配置 → 工单同步」中的全局配置。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | consumer | 字符串 | 否 | 系统配置 | 同步消费者标识 |
    | limit | 数字 | 否 | 系统配置 | 单次拉取上限 |
    | includeClosed | 布尔 | 否 | 系统配置 | 是否包含已关闭工单 |
    | pullUrl | 字符串 | 否 | 系统配置 | 拉取接口地址覆盖 |
    | ackUrl | 字符串 | 否 | 系统配置 | 回写确认地址覆盖 |
    | sourceSystem | 字符串 | 否 | 系统配置 | 远端系统标识覆盖 |
    | credentialBindingId | 字符串 | 否 | 系统配置 | 远端同步凭证绑定 ID 覆盖 |
    | origin | 字符串 | 否 | 无 | 非敏感 Origin 请求头覆盖 |

    参数支持驼峰与下划线两种写法（如 includeClosed / include_closed）。

    **参数示例：**

    ```json
    {"limit": 50, "includeClosed": false}
    ```

    **注意事项：**
    - 一般留空参数直接按 Cron 调度即可；仅临时调整时才覆盖参数。
    - 拉取结果（pulled/synced/failed 等计数）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「远端工单拉取」小节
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
        credential_binding_id=credential_binding_id if credential_binding_id is not None else kwargs.pop(
        "credentialBindingId", None
    ),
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

    从飞书多维表格拉取工单数据并同步进本系统；所有参数均可选，
    不传时使用「工单同步配置」中的飞书拉取（bitablePull）配置。
    参数支持 bitablePull 嵌套对象或平铺字段两种写法。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用本任务链路 |
    | appId / appSecret | 字符串 | 否 | 配置中心 | 飞书应用凭证覆盖 |
    | appToken | 字符串 | 否 | 配置中心 | 多维表格 app_token 覆盖 |
    | tableId / viewId | 字符串 | 否 | 配置中心 | 表/视图覆盖 |
    | pageSize | 数字 | 否 | 配置中心 | 分页大小 |
    | filterFormula | 字符串 | 否 | 配置中心 | 飞书筛选公式覆盖 |
    | sourceSystem | 字符串 | 否 | 配置中心 | 来源系统标识 |
    | ticketNoField | 字符串 | 否 | 配置中心 | 工单号字段名 |
    | updatedAtField | 字符串 | 否 | 配置中心 | 更新时间字段名 |
    | sortField | 字符串 | 否 | 配置中心 | 排序字段名 |
    | includeRecordUrl | 布尔 | 否 | 配置中心 | 是否记录表格行链接 |
    | createdAfter / createdBefore | 字符串，日期时间 | 否 | 无 | 拉取时间窗口覆盖（别名 startTime/endTime） |
    | forceSync | 布尔 | 否 | false | 跳过增量判断强制同步 |
    | autoAppendTimeFilter | 布尔 | 否 | 配置中心 | 自动追加时间过滤 |
    | fieldMappings | 对象 | 否 | 配置中心 | 字段映射覆盖 |
    | automation | 对象 | 否 | 配置中心 | 同步后自动化配置覆盖 |

    平铺写法支持驼峰与下划线（如 appToken / app_token）。

    **参数示例：**

    ```json
    {"appToken": "xxx", "tableId": "tblxxx", "pageSize": 100, "forceSync": false}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」维护时，任务参数建议留空。
    - 拉取结果（recordCount/syncedCount/failedCount）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「飞书多维表格工单拉取」小节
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


def _build_service_now_pull_config_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取 ServiceNow 工单拉取覆盖配置。

    支持snowPull 嵌套对象或平铺字段两种写法，平铺支持驼峰与下划线别名。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置。
    """
    nested_config = kwargs.pop("snowPull", None)
    if nested_config is None:
        nested_config = kwargs.pop("snow_pull", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, str) and str(value).strip() == "":
            continue
        source_config[key] = value
    field_aliases = {
        "enabled": ("enabled",),
        "instanceUrl": ("instanceUrl", "instance_url", "instance"),
        "credentialBindingId": ("credentialBindingId", "credential_binding_id", "credentialBinding"),
        "windowMinutes": ("windowMinutes", "window_minutes"),
        "windowOverlapMultiplier": ("windowOverlapMultiplier", "window_overlap_multiplier"),
        "pageSize": ("pageSize", "page_size"),
        "conflictPolicy": ("conflictPolicy", "conflict_policy"),
        "priorityMappings": ("priorityMappings", "priority_mappings"),
        "tables": ("tables", "tableConfigs", "table_configs"),
        "commentSync": ("commentSync", "comment_sync"),
        "forceSync": ("forceSync", "force_sync"),
        "forceStatusSync": ("forceStatusSync", "force_status_sync"),
        "overrideApplyWindow": ("overrideApplyWindow", "override_apply_window"),
        "automation": ("automation",),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                override[target_key] = source_config.get(alias)
                break
    return override


@register_job("module_task.scheduler_maintenance.pull_service_now_ticket_sync")
def pull_service_now_ticket_sync(
    *args,
    **kwargs,
):
    """
    ServiceNow 工单拉取定时任务。

    从 ServiceNow 实例（Table API）按 sys_updated_on 时间窗增量拉取工单并同步进本系统；
    所有参数均可选，不传时使用「工单同步配置」中的 ServiceNow 拉取（snowPull）配置。
    参数支持 snowPull 嵌套对象或平铺字段两种写法。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | snowPull / snow_pull | 对象 | 否 | 无 | 嵌套覆盖对象；同名平铺参数优先 |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用本任务链路 |
    | instanceUrl / instance_url / instance | 字符串 | 否 | 配置中心 | ServiceNow 实例地址覆盖 |
    | credentialBindingId / credential_binding_id | 字符串 | 否 | 配置中心 | Basic 认证绑定 ID 覆盖 |
    | windowMinutes / window_minutes | 数字 | 否 | 30 | 窗口基数（分钟），实际窗口=该值×重叠倍数 |
    | windowOverlapMultiplier / window_overlap_multiplier | 数字 | 否 | 3 | 窗口重叠倍数 |
    | pageSize / page_size | 数字 | 否 | 200 | 单页条数 |
    | conflictPolicy / conflict_policy | 字符串 | 否 | skip | 来源冲突策略：skip / overwrite |
    | priorityMappings / priority_mappings | 对象 | 否 | 配置中心 | 优先级映射覆盖 |
    | tables / tableConfigs / table_configs | 数组 | 否 | 配置中心 | 按表逐字段覆盖，保留未提供的原配置 |
    | commentSync / comment_sync | 对象 | 否 | 配置中心 | 评论覆盖（enabled、includeWorkNotes） |
    | forceSync / force_sync | 布尔 | 否 | false | 强制同步，不改变查询范围 |
    | forceStatusSync / force_status_sync | 布尔 | 否 | false | 强制状态同步订正开关，语义与影响面见注意事项 |
    | overrideApplyWindow / override_apply_window | 布尔 | 否 | true | 是否追加更新时间窗 |
    | credentialBinding | 字符串 | 否 | 配置中心 | credentialBindingId 的别名 |
    | automation | 对象 | 否 | 无 | 同步后自动化配置覆盖 |

    平铺写法支持驼峰与下划线（如 instanceUrl / instance_url、overrideApplyWindow / override_apply_window）。

    **参数示例：**

    ```json
    {"enabled": true, "windowMinutes": 30, "pageSize": 200, "forceSync": false}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」维护时，任务参数建议留空。
    - 日常按每表待处理条件叠加 UTC 更新时间窗；终态变化由独立对账任务按号反查闭环。
    - 单次历史拉取可传 tables[].queryOverride 和 overrideApplyWindow=false，不修改已保存配置。
    - false 时完全按覆盖条件执行；无覆盖查询仍使用默认窗口。查询有自带相对时间时注意避免重复叠加。
    - forceStatusSync=true 按有效映射强制订正，可能覆盖人工进度。日常关闭。
      飞书研发状态取最终内部状态，仍受列映射的仅填空开关限制。
    - 拉取结果（recordCount/syncedCount/skippedCount/failedCount）见任务日志；
      skipReasons 含 snapshot_not_changed（快照未变化跳过）与 snow_conflict_bitable_owner（多维表格来源冲突跳过）。
    - commentSync 启用时任务摘要额外输出 commentSync（queriedTickets/journalCount/created/updated/skipped）。

    详细文档：web/public/docs/job_tasks.md 的「ServiceNow 工单拉取」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.pull_service_now_ticket_sync开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_service_now_pull_config_override(kwargs)
    with SessionLocal() as db:
        result = TicketServiceNowPullService.run_service_now_pull_services(
            db,
            trigger_source="scheduler",
            current_user=None,
            service_now_pull_override=override,
        )
    logger.info(
        f"ServiceNow 工单拉取任务执行完成 | record_count={result.get('recordCount')} "
        f"synced={result.get('syncedCount')} skipped={result.get('skippedCount')} "
        f"failed={result.get('failedCount')} override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.pull_service_now_ticket_sync执行耗时：{time.time() - start_time}"
    )
    return result


def _build_sg_otrs_pull_config_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取 SG 工单拉取覆盖配置。

    支持 sgPull 嵌套对象或平铺字段两种写法，平铺支持驼峰与下划线别名。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置。
    """
    nested_config = kwargs.pop("sgPull", None)
    if nested_config is None:
        nested_config = kwargs.pop("sg_pull", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, str) and str(value).strip() == "":
            continue
        source_config[key] = value
    field_aliases = {
        "enabled": ("enabled",),
        "dryRun": ("dryRun", "dry_run"),
        "host": ("host",),
        "credentialBindingId": ("credentialBindingId", "credential_binding_id", "credentialBinding"),
        "timeoutSec": ("timeoutSec", "timeout_sec"),
        "maxTickets": ("maxTickets", "max_tickets"),
        "windowMinutes": ("windowMinutes", "window_minutes"),
        "windowOverlapMultiplier": ("windowOverlapMultiplier", "window_overlap_multiplier"),
        "disableTimeWindow": ("disableTimeWindow", "disable_time_window"),
        "searchStates": ("searchStates", "search_states"),
        "searchQueues": ("searchQueues", "search_queues"),
        "reconcileEnabled": ("reconcileEnabled", "reconcile_enabled"),
        "reconcileLimit": ("reconcileLimit", "reconcile_limit"),
        "maxRetries": ("maxRetries", "max_retries"),
        "retryDelaySec": ("retryDelaySec", "retry_delay_sec"),
        "conflictPolicy": ("conflictPolicy", "conflict_policy"),
        "attachmentMode": ("attachmentMode", "attachment_mode"),
        "fieldMappings": ("fieldMappings", "field_mappings"),
        "priorityMappings": ("priorityMappings", "priority_mappings"),
        "forceSync": ("forceSync", "force_sync"),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                override[target_key] = source_config.get(alias)
                break
    return override


@register_job("module_task.scheduler_maintenance.pull_sg_otrs_ticket_sync")
def pull_sg_otrs_ticket_sync(
    *args,
    **kwargs,
):
    """
    SG 工单拉取定时任务。

    从 OTRS/Znuny 前端按更新时间窗增量抓取工单清单（所有状态进窗，含关闭单），
    经 fieldMappings 映射到内部工单模型后走公共入库链路（模块归属/状态映射/人员
    映射/通知/AI 全走平台公共解析）；工单号幂等 + 快照哈希去重 + 来源冲突让位 +
    状态复写保护；所有参数均可选，不传时使用「工单同步配置」中的 SG 工单拉取
    （sgPull）配置。参数支持 sgPull 嵌套对象或平铺字段两种写法。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用本任务链路 |
    | dryRun | 布尔 | 否 | true | 演练模式：只抓取与判定不写库 |
    | host | 字符串 | 否 | helpdesk.css1983.com | OTRS 域名覆盖 |
    | credentialBindingId | 字符串 | 否 | 配置中心 | OTRS 账密凭证绑定 ID 覆盖 |
    | timeoutSec | 数字 | 否 | 30 | 单请求超时（秒） |
    | maxTickets | 数字 | 否 | 50 | 单轮最多处理工单数 |
    | windowMinutes | 数字 | 否 | 30 | 增量窗口基数（分钟），实际窗口=该值×重叠倍数 |
    | windowOverlapMultiplier | 数字 | 否 | 3 | 窗口重叠倍数，覆盖调度间隔与时钟偏差 |
    | disableTimeWindow | 布尔 | 否 | false | 关闭时间窗全量拉取（全量补数用，注意限量） |
    | searchStates | 字符串/数组 | 否 | 空（全部状态） | 状态过滤覆盖，如 "Closed" 或 ["Closed","Resolved"] |
    | searchQueues | 字符串/数组 | 否 | 空（全部队列） | 队列白名单，如 "QueueA,QueueB"；只拉/核验白名单队列单 |
    | reconcileEnabled / reconcile_enabled | 布尔 | 否 | false | 合并库内和表格非终态工单向 SG 核验，沿用 dryRun |
    | reconcileLimit / reconcile_limit | 整数 | 否 | 50 | 存量核验和本地倒计时刷新的各自上限，范围 1–500 |
    | maxRetries | 数字 | 否 | 3 | 瞬态错误最大尝试次数 |
    | retryDelaySec | 数字 | 否 | 2 | 瞬态错误基础退避秒数（等待=该值×尝试次数） |
    | conflictPolicy | 字符串 | 否 | skip | 来源冲突策略：skip 遇多维表格来源单跳过 / overwrite 覆盖 |
    | attachmentMode | 字符串 | 否 | auto | 附件策略：auto=内嵌图匿名可直连存链接否则传飞书 / always_upload=一律传飞书 |
    | fieldMappings | 数组 | 否 | 配置中心 | 字段映射覆盖（[{sourceField, targetField}]） |
    | priorityMappings | 对象 | 否 | 配置中心 | Service P 码 → 内部优先级映射覆盖 |
    | forceSync | 布尔 | 否 | false | 跳过快照增量判断强制入库（全量补数用） |

    平铺写法支持驼峰与下划线（如 dryRun / dry_run）。

    **参数示例：**

    ```json
    {"enabled": true, "dryRun": false, "maxTickets": 50, "forceSync": false}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」维护时，任务参数建议留空。
    - 首轮开启前建议 dryRun=true 跑一轮，核对 dryRunCandidates 判定结果后再关演练。
    - 工单号幂等（00007955 与 7955 视为同一单）+ 快照哈希去重，重跑不重复建单；
      存量单属多维表格拉取来源时默认让位跳过（skipReasons 计 sg_conflict_bitable_owner）。
    - 附件（图片/xlsx/log/word 等全类型）：详情阶段只采附件元信息并纳入快照哈希，
      确认入库后才下载字节按策略处理；OTRS 侧附件清单变化会触发重入库补附件。
    - 存量补附件：对存量开放单跑 {"maxTickets": 500, "disableTimeWindow": true}
      一轮即可（附件签名纳入哈希使全部单哈希变化自动重入库）；已关闭单不在拉取范围。

    详细文档：web/public/docs/job_tasks.md 的「SG 工单拉取」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.pull_sg_otrs_ticket_sync开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_sg_otrs_pull_config_override(kwargs)
    with SessionLocal() as db:
        result = TicketSgPullService.run_sg_pull_services(
            db,
            trigger_source="scheduler",
            current_user=None,
            sg_pull_override=override,
        )
    logger.info(
        f"SG 工单拉取任务执行完成 | record_count={result.get('recordCount')} "
        f"synced={result.get('syncedCount')} skipped={result.get('skippedCount')} "
        f"failed={result.get('failedCount')} override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.pull_sg_otrs_ticket_sync执行耗时："
        f"{time.time() - start_time}"
    )
    if int(result.get("failedCount") or 0):
        raise RuntimeError(f"SG 工单拉取或核验存在业务失败: failed={result.get('failedCount')}")
    return result


def _build_service_now_reconcile_config_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取 ServiceNow 工单对账覆盖配置。

    支持 reconcile 嵌套对象或平铺字段两种写法，平铺支持驼峰与下划线别名。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置（结构为 {"reconcile": {...}}）。
    """
    nested_config = kwargs.pop("reconcile", None)
    if nested_config is None:
        nested_config = kwargs.pop("snow_reconcile", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, str) and str(value).strip() == "":
            continue
        source_config[key] = value
    field_aliases = {
        "enabled": ("enabled",),
        "dryRun": ("dryRun", "dry_run"),
        "candidateStatuses": ("candidateStatuses", "candidate_statuses"),
        "missingStatus": ("missingStatus", "missing_status"),
        "batchSize": ("batchSize", "batch_size"),
        "minAgeMinutes": ("minAgeMinutes", "min_age_minutes"),
        "legacyEnabled": ("legacyEnabled", "legacy_enabled"),
        "legacyFinalStatuses": ("legacyFinalStatuses", "legacy_final_statuses"),
        "maxCandidates": ("maxCandidates", "max_candidates"),
        "terminalStatuses": ("terminalStatuses", "terminal_statuses"),
        "terminalRecheckHours": ("terminalRecheckHours", "terminal_recheck_hours"),
        "forceStatusSync": ("forceStatusSync", "force_status_sync"),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                override[target_key] = source_config.get(alias)
                break
    return {"reconcile": override} if override else {}


@register_job("module_task.scheduler_maintenance.refresh_service_now_resolution_sla")
def refresh_service_now_resolution_sla(*args, **kwargs):
    """
    ServiceNow Resolution SLA 剩余业务时间独立刷新任务。

    按每张 SN 表配置的基础业务条件分页查询当前待处理全集，过滤外部终态后关联已有平台工单，
    分批查询 task_sla，仅保存 Resolution SLA 显示字符串并定向回写既有表格记录；不叠加主拉取更新时间窗，
    不触发人员、内部状态、AI 或群通知。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心，默认 false | 本次刷新是否启用 |
    | dryRun | 布尔 | 否 | 配置中心，默认 true | 演练只读取与统计，不写库或表格 |
    | batchSize | 数字 | 否 | 50 | taskIN 查询批量，配置 1-200，实际单批最多 50 |
    | maxTickets | 数字 | 否 | 500 | 完整扫描、关联和公平排序后的刷新上限，范围 1-5000 |
    | slaNameKeywords | 数组 | 否 | ["Resolution"] | Resolution SLA 名称匹配词 |
    | bitableField | 字符串 | 否 | Resolution Business Time Left | 目标文本列，记录不存在不新建 |
    | resolutionSla / snowPull.resolutionSla | 对象 | 否 | 空 | 可用嵌套对象覆盖同名参数 |
    | _task_id | 数字 | 否 | 系统注入 | 停止控制标识，无需填写 |

    **参数示例：**

    ```json
    {"enabled": true, "dryRun": true, "batchSize": 50, "maxTickets": 500}
    ```

    **注意事项：**
    - 配置位于 snowPull.resolutionSla，候选范围使用 snowPull.tables[].queryOverride，范围由其业务条件决定。
    - 不叠加主拉取时间窗或修改 assigned_to 条件；缺少业务查询条件时拒绝扫全实例。
    - 完整扫描只读取外部标识、编号和状态，按本地身份和上次尝试时间轮转；maxTickets 限制本轮刷新数。
    - 每批锁定并批量保存本地 SLA，提交成功后才回写表格；失败留痕和定位缓存均按批保存。
    - 任一页读取不完整时拒绝使用部分结果；失败或终态不清空上次成功值。
    - 查询成功且确认没有适用 SLA 时才清空；目标表无既有记录时跳过，不新建空壳。

    详细文档：web/public/docs/job_tasks.md 的「ServiceNow Resolution SLA 刷新」小节
    """
    started_at = time.time()
    task_id = int(kwargs.pop("_task_id", 0) or 0)

    def check_stop() -> bool:
        """每批刷新前返回停止标记，服务退出后由任务层上报手动终止。"""
        return bool(task_id and is_task_stop_requested(task_id))

    if check_stop():
        raise TaskStopRequestedError("任务已手动终止")
    logger.info("ServiceNow Resolution SLA 独立刷新任务开始执行")
    with SessionLocal() as db:
        result = TicketServiceNowSlaService.run_refresh_services(db, overrides=kwargs, stop_checker=check_stop)
    if result.get("stopped"):
        raise TaskStopRequestedError("任务已手动终止")
    logger.info(f"ServiceNow Resolution SLA 刷新任务完成: result={result}, elapsed={time.time() - started_at:.2f}s")
    return result


@register_job("module_task.scheduler_maintenance.reconcile_service_now_ticket_sync")
def reconcile_service_now_ticket_sync(
    *args,
    **kwargs,
):
    """
    ServiceNow 工单对账定时任务。

    按工单号（numberIN 分批）反查 ServiceNow 真实状态，回刷"已离开拉取过滤范围"的
    失联工单。直连和历史单共用内部状态同步策略。直连在办单确认不可见时
    将客户状态记为 transfered，默认保留内部进度。
    与拉取任务独立调度，建议每 30 分钟执行，具体频次按候选规模与外部调用能力调整。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用对账 |
    | dryRun | 布尔 | 否 | true | 演练模式：只记录将对账出的动作不写库 |
    | candidateStatuses | 数组 | 否 | 配置中心 | 旧映射模式和强制订正的历史单内部状态名单 |
    | missingStatus | 字符串 | 否 | wait_user | 历史单无记录的兜底，留空跳过；直连在办单确认不可见时标记 transfered |
    | batchSize | 数字 | 否 | 50 | numberIN 单批工单号数（1-200） |
    | minAgeMinutes | 数字 | 否 | 30 | 同单两次对账最小间隔（分钟，0 不限），SLA/普通更新不影响 |
    | legacyEnabled | 布尔 | 否 | true | legacy 来源单（无 service_now_pull 标记）是否参与 |
    | legacyFinalStatuses | 数组 | 否 | ["closed"] | 跟随模式下历史单普通变化仅当状态映射结果落在名单内才回刷 |
    | maxCandidates / max_candidates | 数字 | 否 | 500 | 每表候选上限（1-5000），按核验时间轮转 |
    | terminalStatuses / terminal_statuses | 数组 | 否 | ["closed", "rejected"] | 历史模式降频复查的内部终态码 |
    | terminalRecheckHours / terminal_recheck_hours | 数字 | 否 | 24 | 历史模式终态重查间隔小时数（1-720） |
    | forceStatusSync / force_status_sync | 布尔 | 否 | false | 强制状态同步订正开关，语义与影响面见注意事项 |

    **参数示例：**

    ```json
    {"enabled": true, "dryRun": true, "candidateStatuses": ["processing", "wait_dev"], "missingStatus": "wait_user"}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」的 ServiceNow 拉取（snowPull）卡片维护时，任务参数建议留空。
    - 外部状态模式合并库内及表格非终态客户状态、SN 在办和待补偿单；同号逐行核验，原号未命中再去字母后缀复查。
    - 上线先保持 dryRun=true 观察差集，确认无误杀后再关闭演练。
    - 跟随模式下 legacyFinalStatuses 限制历史单普通变化的映射，missingStatus 用于历史单查无记录。
    - forceStatusSync=true 按有效映射强制订正，可能覆盖人工进度。日常关闭。
    - batchSize 是单批数量，maxCandidates 是每张表单轮上限；客户状态与附带字段独立批量回写，日志记录各阶段耗时。
    - 对账结果（probedCount/syncedCount/legacyClosedCount/missingSetCount）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「ServiceNow 工单对账」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.reconcile_service_now_ticket_sync开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_service_now_reconcile_config_override(kwargs)
    with SessionLocal() as db:
        result = TicketServiceNowReconcileService.run_service_now_reconcile_services(
            db,
            trigger_source="scheduler",
            current_user=None,
            service_now_reconcile_override=override,
        )
    logger.info(
        f"ServiceNow 工单对账任务执行完成 | probed={result.get('probedCount')} "
        f"synced={result.get('syncedCount')} legacyClosed={result.get('legacyClosedCount')} "
        f"missingSet={result.get('missingSetCount')} failed={result.get('failedCount')} "
        f"dryRun={result.get('dryRun')} override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.reconcile_service_now_ticket_sync执行耗时："
        f"{time.time() - start_time}"
    )
    if int(result.get("failedCount") or 0):
        raise RuntimeError(
            f"ServiceNow 工单对账存在业务失败: probed={result.get('probedCount')}, failed={result.get('failedCount')}"
        )
    return result


def _build_service_now_module_backfill_override(kwargs: dict[str, Any]) -> dict[str, Any]:
    """
    从定时任务参数中提取 ServiceNow 模块回填覆盖配置。

    支持嵌套对象（backfill/bitableModuleBackfill）或平铺字段两种写法，
    平铺支持驼峰与下划线别名。

    :param kwargs: 定时任务关键字参数。
    :return: 非空覆盖配置（键名与 snowPull.bitableModuleBackfill 段一致）。
    """
    nested_config = kwargs.pop("backfill", None)
    if nested_config is None:
        nested_config = kwargs.pop("bitableModuleBackfill", None)
    source_config = dict(nested_config) if isinstance(nested_config, dict) else {}
    for key, value in kwargs.items():
        if value is None:
            continue
        if isinstance(value, str) and str(value).strip() == "":
            continue
        source_config[key] = value
    field_aliases = {
        "enabled": ("enabled",),
        "dryRun": ("dryRun", "dry_run"),
        "appToken": ("appToken", "app_token"),
        "tableId": ("tableId", "table_id"),
        "ticketNoField": ("ticketNoField", "ticket_no_field"),
        "moduleField": ("moduleField", "module_field"),
        "lookbackMinutes": ("lookbackMinutes", "lookback_minutes"),
        "updatedAtField": ("updatedAtField", "updated_at_field"),
        "batchSize": ("batchSize", "batch_size"),
        "maxTicketsPerRun": ("maxTicketsPerRun", "max_tickets_per_run"),
        "replayAssignment": ("replayAssignment", "replay_assignment"),
        "overrideExisting": ("overrideExisting", "override_existing"),
        "pushAfterBackfill": ("pushAfterBackfill", "push_after_backfill"),
    }
    override: dict[str, Any] = {}
    for target_key, aliases in field_aliases.items():
        for alias in aliases:
            if alias in source_config:
                override[target_key] = source_config.get(alias)
                break
    return override


@register_job("module_task.scheduler_maintenance.backfill_service_now_module_from_bitable")
def backfill_service_now_module_from_bitable(
    *args,
    **kwargs,
):
    """
    ServiceNow 空模块工单回填定时任务（多维表格 → 系统）。

    从飞书多维表格按工单号反查"系统模块"列，把模块文本解析成内部模块后，
    回填到系统内 SN 直连单（INC/SCTASK 前缀）。默认只补空（module_id 为空的单）；
    overrideExisting 开启后表格模块覆盖系统已有模块（旧值留痕）。
    表格模块列留空的行天然不参与；解析不出内部模块的只记日志跳过，绝不写猜测值。
    pushAfterBackfill 开启时模块实际变化的单联动自动群推送（沿用发送一次去重门槛）。
    与 SN 拉取任务独立调度，建议每 10 分钟执行，默认回看最近 20 分钟修改的记录。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用本任务链路 |
    | dryRun | 布尔 | 否 | true | 演练模式：只统计匹配结果不写库 |
    | appToken | 字符串 | 否 | 配置中心 | 数据源表 appToken 覆盖（留空回退 bitableCommon） |
    | tableId | 字符串 | 否 | 配置中心 | 数据源表 tableId 覆盖（留空回退 bitableCommon） |
    | ticketNoField | 字符串 | 否 | (IT)SNow工单号_TICKET_NO | 工单号反查列名覆盖 |
    | moduleField | 字符串 | 否 | 系统模块 | 系统模块列名覆盖 |
    | lookbackMinutes / lookback_minutes | 整数 | 否 | 20 | 回看最近修改的分钟数，1~10080，建议为调度间隔的两倍 |
    | updatedAtField / updated_at_field | 字符串 | 否 | 自动识别 | 飞书最后更新时间列名，多列时必填 |
    | batchSize / batch_size | 整数 | 否 | 50 | 每页及每批最多处理的行数，1~100 |
    | maxTicketsPerRun | 数字 | 否 | 100 | 单次任务最多回填工单数（0=不限制，1-500） |
    | replayAssignment | 布尔 | 否 | true | 回填成功后是否重放工单→人员映射规则 |
    | overrideExisting | 布尔 | 否 | false | 覆盖模式：表格模块覆盖系统已有模块（旧值留痕） |
    | pushAfterBackfill | 布尔 | 否 | false | 模块实际变化后联动自动群推送（沿用推送条件与去重） |

    平铺写法支持驼峰与下划线（如 dryRun / dry_run）。

    **参数示例：**

    ```json
    {"enabled": true, "dryRun": true, "lookbackMinutes": 20, "batchSize": 50, "maxTicketsPerRun": 100}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」的 ServiceNow 拉取（snowPull）卡片"模块回填"段维护时，
      任务参数建议留空；任务参数仅做临时覆盖（如灰度期手动 dryRun）。
    - 增量窗口外的修改不会自动补扫，停机或触达上限后需扩大窗口补跑。
    - 上线先保持 dryRun=true 观察"将回填什么"日志，确认解析准确（unresolved=0 或可解释）
      后再关闭演练。
    - 需要飞书应用对该表有读权限（与 bitablePull 拉取同源凭证即可）。
    - 回填成功且 replayAssignment 开启时，会重放工单→人员映射规则（补空模式只补空处理人，
      覆盖模式按新模块完整重求值，可能复写已有处理人），可能触发分派飞书通知。
    - pushAfterBackfill 开启后，模块实际变化的单会尝试自动群推送；已发送过群推送的工单
      不会重复发送（沿用发送一次去重），未发送且满足推送条件的单据此建立群话题。
    - 回填结果（scannedRows/moduleRows/matchedTickets/backfilled/overwritten/unresolved/
      groupPushed）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「ServiceNow 空模块工单回填」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.backfill_service_now_module_from_bitable开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    override = _build_service_now_module_backfill_override(kwargs)
    with SessionLocal() as db:
        result = TicketSnowBitableModuleBackfillService.run_module_backfill(db, override=override)
    logger.info(
        f"ServiceNow 模块回填任务执行完成 | scanned={result.get('scannedRows')} "
        f"moduleRows={result.get('moduleRows')} matched={result.get('matchedTickets')} "
        f"backfilled={result.get('backfilled')} overwritten={result.get('overwritten')} "
        f"unresolved={result.get('unresolved')} groupPushed={result.get('groupPushed')} "
        f"dryRun={result.get('dryRun')} reason={result.get('reason')} "
        f"override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.backfill_service_now_module_from_bitable执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.backfill_sg_module_from_bitable")
def backfill_sg_module_from_bitable(
    *args,
    **kwargs,
):
    """
    SG 空模块工单回填定时任务（多维表格 → 系统）。

    从飞书多维表格按工单号反查"系统模块"列，把模块文本解析成内部模块后，
    回填到系统内 SG 提取单（source_system=sg_pull）。
    复用 SN 模块回填模式：默认只补空（已有模块的单不动）；overrideExisting 开启后
    表格模块覆盖系统已有模块（旧值留痕）。表格模块列留空的行天然不参与，
    解析不出内部模块的只记日志跳过，绝不写猜测值。
    pushAfterBackfill 开启时模块实际变化的单联动自动群推送（沿用发送一次去重门槛）。
    与 SN 模块回填任务独立调度，建议每 10 分钟执行，默认回看最近 20 分钟修改的记录。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | enabled | 布尔 | 否 | 配置中心 | 是否启用本任务链路 |
    | dryRun | 布尔 | 否 | true | 演练模式：只统计匹配结果不写库 |
    | appToken | 字符串 | 否 | 配置中心 | 数据源表 appToken 覆盖（留空回退 bitableCommon） |
    | tableId | 字符串 | 否 | 配置中心 | 数据源表 tableId 覆盖（留空回退 bitableCommon） |
    | ticketNoField | 字符串 | 否 | 配置中心 | 工单号反查列名覆盖（SG 表的工单号列名） |
    | moduleField | 字符串 | 否 | 系统模块 | 系统模块列名覆盖 |
    | lookbackMinutes / lookback_minutes | 整数 | 否 | 20 | 回看最近修改的分钟数，1~10080，建议为调度间隔的两倍 |
    | updatedAtField / updated_at_field | 字符串 | 否 | 自动识别 | 飞书最后更新时间列名，多列时必填 |
    | batchSize / batch_size | 整数 | 否 | 50 | 每页及每批最多处理的行数，1~100 |
    | maxTicketsPerRun | 数字 | 否 | 100 | 单次任务最多回填工单数（0=不限制，1-500） |
    | replayAssignment | 布尔 | 否 | true | 回填成功后是否重放工单→人员映射规则 |
    | overrideExisting | 布尔 | 否 | false | 覆盖模式：表格模块覆盖系统已有模块（旧值留痕） |
    | pushAfterBackfill | 布尔 | 否 | false | 模块实际变化后联动自动群推送（沿用推送条件与去重） |

    平铺写法支持驼峰与下划线（如 dryRun / dry_run）。

    **参数示例：**

    ```json
    {"enabled": true, "dryRun": true, "lookbackMinutes": 20, "batchSize": 50, "maxTicketsPerRun": 100}
    ```

    **注意事项：**
    - 全局配置已在「工单同步配置」的 SG 工单拉取（sgPull）卡片"模块回填"段维护时，
      任务参数建议留空；任务参数仅做临时覆盖（如灰度期手动 dryRun）。
    - 增量窗口外的修改不会自动补扫，停机或触达上限后需扩大窗口补跑。
    - 上线先保持 dryRun=true 观察"将回填什么"日志，确认解析准确（unresolved=0 或可解释）
      后再关闭演练。
    - 需要飞书应用对该表有读权限（与 SG 回写同源凭证即可）。
    - 回填成功且 replayAssignment 开启时，会重放工单→人员映射规则（补空模式只补空处理人，
      覆盖模式按新模块完整重求值，可能复写已有处理人），可能触发分派飞书通知。
    - pushAfterBackfill 开启后，模块实际变化的单会尝试自动群推送；已发送过群推送的工单
      不会重复发送（沿用发送一次去重），未发送且满足推送条件的单据此建立群话题。
    - 回填结果（scannedRows/moduleRows/matchedTickets/backfilled/overwritten/unresolved/
      groupPushed）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「SG 空模块工单回填」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.backfill_sg_module_from_bitable开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    # 参数提取复用 SN 模块回填的通用构建器（回填段键名两场景完全同构）
    override = _build_service_now_module_backfill_override(kwargs)
    with SessionLocal() as db:
        result = TicketSnowBitableModuleBackfillService.run_module_backfill(db, override=override, scene="sg_pull")
    logger.info(
        f"SG 模块回填任务执行完成 | scanned={result.get('scannedRows')} "
        f"moduleRows={result.get('moduleRows')} matched={result.get('matchedTickets')} "
        f"backfilled={result.get('backfilled')} overwritten={result.get('overwritten')} "
        f"unresolved={result.get('unresolved')} groupPushed={result.get('groupPushed')} "
        f"dryRun={result.get('dryRun')} reason={result.get('reason')} "
        f"override_keys={list(override.keys())}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.backfill_sg_module_from_bitable执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.pull_feishu_bitable_record_comments")
async def pull_feishu_bitable_record_comments(
    *args,
    **kwargs,
):
    """
    多维表格记录评论拉取定时任务。

    扫描本地带 bitableRecordId 的工单，把记录自带评论幂等同步为工单评论。
    需要 messageSync.syncBitableRecordComments 开启，未开启时任务直接跳过。

    **参数：**

    | 参数 | 别名 | 类型 | 默认值 | 说明 |
    | --- | --- | --- | --- | --- |
    | maxTickets | maxTickets | int | 200 | 单次最大处理工单数，控制飞书 API 用量 |

    **参数示例：**

    ```json
    {
      "maxTickets": 200
    }
    ```

    **注意事项：**

    - 需要「工单同步配置 → 消息同步」中开启 syncBitableRecordComments，否则任务直接跳过。
    - 详细文档：web/public/docs/job_tasks.md 的「多维表格记录评论拉取」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.pull_feishu_bitable_record_comments开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    max_tickets = kwargs.pop("maxTickets", None)
    from modules.ticket.service.sync.ticket_bitable_record_comment_service import (
        TicketBitableRecordCommentService,
    )

    async with JobAsyncSessionLocal() as db:
        result = await TicketBitableRecordCommentService.run_record_comment_pull_services_async(
            db,
            trigger_source="scheduler",
            max_tickets=int(max_tickets) if max_tickets else 200,
        )
    logger.info(
        f"多维表格记录评论拉取任务执行完成 | tickets={result.get('ticketCount')} "
        f"created={result.get('created')} updated={result.get('updated')} "
        f"skipped={result.get('skippedCount')} failures={len(result.get('failures') or [])}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.pull_feishu_bitable_record_comments执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.reconcile_feishu_chat_messages")
async def reconcile_feishu_chat_messages(
    *args,
    **kwargs,
):
    """
    飞书群消息对账兜底定时任务。

    按时间窗拉取配置群的飞书历史消息，与本地工单评论幂等键比对，
    自动补录长连接漏收的群话题消息，规避长连接静默断链导致的评论缺失。
    需要 messageSync.enabled 总开关开启，且配置了对账群（reconcileChatIds，
    留空时回退 allowedChatIds）；两者均未配置时任务直接跳过。

    **参数：**

    | 参数 | 别名 | 类型 | 默认值 | 说明 |
    | --- | --- | --- | --- | --- |
    | lookbackMinutes | lookbackMinutes | int | 配置中心(默认120) | 回看时间窗（分钟），范围 5-1440 |
    | chatIds | chatIds | array | 配置中心 | 对账群 chat_id 列表覆盖，留空用配置值 |

    **参数示例：**

    ```json
    {
      "lookbackMinutes": 120,
      "chatIds": ["oc_xxx"]
    }
    ```

    **注意事项：**

    - 对账入库复用 feishu_thread 幂等键，已入库消息零成本跳过，可放心高频执行；
    - 建议频率不低于长连接断链恢复的最坏时长（如每 30 分钟一次）；
    - 对账群必须在 allowedChatIds 白名单内，白名单外的群会被过滤跳过；
    - 单群单次最多拉取 2000 条消息，超出部分等下一轮时间窗覆盖。

    详细文档：web/public/docs/job_tasks.md 的「飞书群消息对账兜底」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.reconcile_feishu_chat_messages开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    lookback_minutes = kwargs.pop("lookbackMinutes", None)
    chat_ids = kwargs.pop("chatIds", None)
    from modules.ticket.service.collaboration.ticket_feishu_message_reconcile_service import (
        TicketFeishuMessageReconcileService,
    )

    async with JobAsyncSessionLocal() as db:
        result = await TicketFeishuMessageReconcileService.run_reconcile_async(
            db,
            trigger_source="scheduler",
            lookback_minutes=int(lookback_minutes) if lookback_minutes else None,
            chat_ids=[str(item).strip() for item in chat_ids] if chat_ids else None,
        )
    logger.info(
        f"飞书群消息对账任务执行完成 | chats={result.get('chatCount')} fetched={result.get('fetched')} "
        f"missing={result.get('missing')} created={result.get('created')} updated={result.get('updated')} "
        f"skipped={result.get('skippedCount')} failed={result.get('failed')}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.reconcile_feishu_chat_messages执行耗时："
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

    按数据行人员字段聚合 overdue（超期未处理）工单，并对相关人员发送催办；
    支持全员催办（isAll）或指定用户/邮箱催办。配置覆盖项不传时使用
    「工单同步配置 → 人员催办」中的全局配置。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | isAll | 布尔 | 否 | false | true 时全员催办，忽略 userId/email |
    | userId | 数字 | 否 | 无 | 只催办该用户（别名 userId/user_id） |
    | email | 字符串/数组 | 否 | 无 | 只催办该邮箱对应用户，支持 JSON 数组 |
    | appToken / tableId / viewId | 字符串 | 否 | 全局配置 | 飞书表格覆盖（别名见下） |
    | filterFormula | 字符串 | 否 | 全局配置 | 飞书筛选公式覆盖（别名 feishuFilter/filter） |
    | personField | 字符串 | 否 | 全局配置 | 人员字段名覆盖 |
    | timeField | 字符串 | 否 | 全局配置 | 时间字段名覆盖 |
    | dataSource | 字符串 | 否 | 全局配置 | 数据来源覆盖 |
    | pageSize | 数字 | 否 | 全局配置 | 分页大小覆盖 |
    | receivers | 数组/逗号分隔字符串 | 否 | 按圈人规则 | 固定收件人整单直发（邮箱或姓名），优先级高于圈人规则 |
    | circleMode | 字符串 | 否 | 全局配置 | 收件人圈定模式：person=按人员字段聚合；rule=按 receiverRules 圈人 |
    | personReminder | 对象 | 否 | 无 | 嵌套写法：上述配置项放进该对象整体传入 |

    嵌套/平铺均支持驼峰与下划线别名（如 appToken/app_token、personField/person_field_name）。

    **参数示例：**

    ```json
    {"isAll": true}
    ```

    **注意事项：**
    - 不传 isAll/userId/email 时任务跳过（skipReason=未指定用户或邮箱），不算失败。
    - 圈人规则（receiverRules）的详细语法见「工单通知圈人规则」文档。

    详细文档：web/public/docs/job_tasks.md 的「工单人维度催办」小节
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

    按统计时间范围汇总工单处理数据，并推送汇总卡片到配置的飞书群/机器人；
    不传时间时由服务按默认口径（上一统计周期）统计。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | startTime | 字符串，日期时间 | 否 | 服务默认口径 | 统计开始时间 |
    | endTime | 字符串，日期时间 | 否 | 服务默认口径 | 统计结束时间 |

    参数支持驼峰（startTime/endTime）与下划线（start_time/end_time）两种写法。

    **参数示例：**

    ```json
    {"startTime": "2026-10-01 00:00:00", "endTime": "2026-10-02 00:00:00"}
    ```

    **注意事项：**
    - 通知渠道（机器人/群）在「工单同步配置」中维护，未配置时任务自动跳过。
    - 定时调度建议留空参数，由服务按周期自动计算时间范围。

    详细文档：web/public/docs/job_tasks.md 的「工单汇总统计通知」小节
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
    """
    统一凭证定时刷新任务，仅刷新已开启自动刷新的 HTTP 凭证。

    扫描凭证管理中开启自动刷新的 HTTP 凭证，按各自刷新周期与刷新链路
    （登录链或刷新链）执行刷新并回写新凭证；本任务无业务参数。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无业务参数） | - | - | - | 刷新对象由凭证的自动刷新开关决定 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 凭证刷新失败不会中断其他凭证的刷新，失败明细见凭证管理页面状态与任务日志。
    - http_refresh 模式的凭证若未配置 refresh_response_mapping 必然失败，见凭证文档。

    详细文档：web/public/docs/job_tasks.md 的「统一凭证刷新」小节
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    # 凭证刷新链路已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动；
    # 异步会话必须在同一事件循环内创建和使用，不允许同步 with 持有 AsyncSession。
    async with JobAsyncSessionLocal() as db:
        result = await CredentialRefreshService.refresh_due_credentials(db)
    logger.info(
        f"统一凭证刷新任务执行完成 | checked={result['checked']} refreshed={result['refreshed']} "
        f"skipped={result['skipped']} failed={result['failed']}"
    )
    return result


@register_job("module_task.scheduler_maintenance.check_credential_alerts")
async def check_credential_alerts(*args, **kwargs):
    """
    凭证通用提醒任务：扫描凭证临期与刷新失败并按配置推送提醒。

    按凭证提醒配置（credential.notify）扫描全部凭证：expire_time 进入提前量窗口
    的凭证发送临期提醒；最近刷新状态为失败的凭证发送刷新失败提醒。提醒走推送
    配置管理中的渠道（pushIds 多选）或飞书应用直发，模板可自定义；同一凭证同一
    事件在节流窗口内只发一次。本任务无业务参数。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无业务参数） | - | - | - | 扫描范围与提醒配置全部来自 credential.notify 配置 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 需先在凭证管理页面的提醒配置卡开启总开关并选择推送渠道，否则任务空跑。
    - 建议执行周期 1~6 小时；节流窗口（默认 24 小时）保证不会重复轰炸。
    - 临期判定以凭证的 expire_time 字段为准（手动填写或刷新链路回写）。

    详细文档：web/public/docs/job_tasks.md 的「凭证提醒」小节
    """
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    async with JobAsyncSessionLocal() as db:
        result = await CredentialAlertService.check_and_notify(db)
    logger.info(
        f"凭证提醒任务执行完成 | checked={result['checked']} sent={result['sent']} "
        f"throttled={result['throttled']} sendFailed={result['sendFailed']}"
    )
    return result


@register_job("module_task.scheduler_maintenance.sync_store_from_unidata")
async def sync_store_from_unidata(*args, **kwargs):
    """
    门店配置大数据定时同步任务。

    从大数据平台（Unidata）按配置的同步链路拉取门店维表并增量合并进
    本地门店配置表（ticket_log_pull_store_config）；链路在系统参数
    ticket.logPull.storeSync 中维护（数据源编码、环境分组、只读 SQL、列映射），
    所有参数均可选。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | targetName | 字符串 | 否 | 全部启用链路 | 只执行指定名称的同步链路（别名 target_name） |

    **参数示例：**

    ```json
    {"targetName": "生产门店同步"}
    ```

    **注意事项：**
    - 未配置 ticket.logPull.storeSync 或无启用链路时任务直接跳过并记录日志。
    - 同步语义为按四元组（环境+商户+机构+SAP机构）upsert；大数据中消失的门店
      默认仅记录日志不删除，链路开启 removeMissing 后才会物理清理。
    - 查询结果被截断（超过 maxRows）时会在日志中告警，需调大上限或改为分批 SQL。
    - 单链路失败不影响其他链路，各链路结果见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「门店大数据同步」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.sync_store_from_unidata开始执行:{start_time}")

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    target_name = str(
        kwargs.pop("targetName", None) or kwargs.pop("target_name", None) or ""
    ).strip() or None
    # 同步链路已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动；
    # 异步会话必须在同一事件循环内创建和使用，不允许同步 with 持有 AsyncSession。
    async with JobAsyncSessionLocal() as db:
        result = await TicketStoreSyncService.run_store_sync_services(
            db, trigger_source="scheduler", target_name=target_name
        )
    logger.info(
        f"门店大数据同步任务执行完成 | targets={len(result['targets'])} "
        f"totalRows={result['totalCount']} trigger={result['triggerSource']}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.sync_store_from_unidata执行耗时：{time.time() - start_time}"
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

    执行「自定义统计方案」，计算分组统计并按方案配置的渠道发送通知；
    不传 profileCodes 时执行全部启用方案。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | profileCodes | 数组或逗号分隔字符串 | 否 | 全部启用方案 | 统计方案编码列表 |
    | startTime | 字符串，日期时间 | 否 | 方案自身时间口径 | 统一覆盖统计开始时间，必须与 endTime 成对传入 |
    | endTime | 字符串，日期时间 | 否 | 方案自身时间口径 | 统一覆盖统计结束时间，必须与 startTime 成对传入 |

    参数支持驼峰（profileCodes/startTime）与下划线（profile_codes/start_time）两种写法。

    **参数示例：**

    ```json
    {"profileCodes": ["P001", "P002"]}
    ```

    **注意事项：**
    - 统计方案（编码、分组、通知渠道）在「自定义统计方案」页面维护。
    - 时间覆盖只影响本次执行，不回写方案配置。

    详细文档：web/public/docs/job_tasks.md 的「自定义统计方案执行」小节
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
    3. 范围模式（传 begin_date + end_date）：逐日统计指定日期范围内的快照数据（可用于重算历史快照）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | statisticsDate | 字符串，YYYY-MM-DD | 否 | 无 | 单日模式目标日期；与范围模式互斥 |
    | beginDate | 字符串，YYYY-MM-DD | 否 | 无 | 范围模式开始日期（含），也是重算历史快照的起点 |
    | endDate | 字符串，YYYY-MM-DD | 否 | 无 | 范围模式结束日期（含） |

    参数支持驼峰与下划线两种写法（statisticsDate/statistics_date 等）。

    **参数示例：**

    ```json
    {"statisticsDate": "2026-10-08"}
    ```

    **注意事项：**
    - 定时调度建议留空参数（默认统计昨天）；补数时才传日期。
    - 范围模式逐日独立提交，某天失败不影响其他天，失败日期见返回的 failedDays。
    - 快照按当前统计排除口径生成：被标记「统计排除」的工单不参与快照；
      排除/恢复存量工单后，可通过范围模式重算受影响日期的历史快照（每日 upsert 覆盖）。

    详细文档：web/public/docs/job_tasks.md 的「每日统计快照」小节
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

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | periodStartTime | 字符串，日期或日期时间 | 否 | 上一完整业务周 | 单个业务周开始时间（别名 businessWeekStart） |
    | beginTime | 字符串，同上 | 否 | 无 | 范围补跑开始时间，按 7 天步进 |
    | endTime | 字符串，同上 | 否 | 无 | 范围补跑结束时间，按 7 天步进 |

    参数支持驼峰与下划线两种写法（periodStartTime/period_start_time 等）。

    **参数示例：**

    ```json
    {"periodStartTime": "2026-09-28"}
    ```

    **注意事项：**
    - 只传日期时，时刻自动取「统计时间配置」中的业务周开始时刻。
    - 范围补跑按周独立提交，某周失败不影响其他周，失败周见返回的 failedWeeks。

    详细文档：web/public/docs/job_tasks.md 的「业务周统计快照」小节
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

    拉取指定飞书群的消息，统计专题工单会话状态与分类（关键词模式或 AI 分类），
    并发送统计卡片到飞书群；appSecret 建议走配置中心，不落任务参数。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | startDate / endDate | 字符串，YYYY-MM-DD | 否 | 上海时区当天 | 统计日期范围（别名 startDate/endDate） |
    | sources | 数组 | 是（首次） | 无 | 飞书群来源列表，每项含 name、chatId、priority |
    | appId | 字符串 | 是（首次） | 无 | 飞书应用 app_id |
    | appSecret | 字符串 | 是（首次） | 无 | 飞书应用 app_secret |
    | receiveChatIds | 数组/逗号分隔字符串 | 否 | 发到 sources 群 | 统计卡片接收群 chat_id（别名 appChatIds） |
    | send | 布尔 | 否 | false | 是否发送飞书卡片 |
    | keyword | 字符串 | 否 | TRunner | 卡片副标题关键字 |
    | categoryMode | 字符串 | 否 | keywords | 分类模式：keywords=关键词；ai=AI 自动分类 |
    | aiProviderCode | 字符串 | 否 | 配置中心 | AI 分类 Provider 编码 |
    | aiPromptCode | 字符串 | 否 | 配置中心 | AI 分类提示词编码 |
    | aiPromptContent | 字符串 | 否 | 无 | AI 分类提示词正文，优先级高于 aiPromptCode |
    | couponKeywords / stampKeywords / memberKeywords / promoKeywords | 数组 | 否 | 内置词表 | 各分类补充关键词 |
    | closedKeywords / conclusionKeywords | 数组 | 否 | 内置词表 | 「有结论」中关闭类/结论类补充关键词 |
    | pageSize | 数字 | 否 | 50 | 单页拉取消息数量 |

    **参数示例：**

    ```json
    {"sources": [{"name": "券登记群", "chatId": "oc_xxx", "priority": 1}], "appId": "cli_xxx", "send": true}
    ```

    **注意事项：**
    - sources/appId/appSecret 一般固定，建议保存为任务的固定参数；日期留空则统计当天。
    - AI 分类模式的 Provider/提示词在 AI 配置中心维护，此处编码可省略。

    详细文档：web/public/docs/job_tasks.md 的「专题工单会话统计」小节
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
    本任务无业务参数，建议高频调度（如每 1-5 分钟）。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无业务参数） | - | - | - | 处理对象由日志拉取记录的待处理状态决定 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 扫描计数（scanned/submitted/expired/downloading 等）见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「日志拉取后台扫描」小节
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
    结果时置为失败并发送失败通知；每轮同时补偿最多 100 个具备收尾条件的拆分父任务。
    本任务无业务参数，建议高频调度。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无业务参数） | - | - | - | 处理对象由 AI 分析任务的 pending_recovery 状态决定 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 恢复期限等行为由 AI 分析服务内部配置决定，恢复/过期计数见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「AI分析恢复扫描」小节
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
    if result.get("scanned", 0) or result.get("sliceScanned", 0):
        logger.info(
            f"工单AI分析恢复扫描完成 | scanned={result.get('scanned', 0)} "
            f"recovered={result.get('recovered', 0)} expired={result.get('expired', 0)} "
            f"waiting={result.get('waiting', 0)} failed={result.get('failed', 0)} "
            f"sliceScanned={result.get('sliceScanned', 0)} sliceRepaired={result.get('sliceRepaired', 0)}"
        )
    return result


@register_job("module_task.scheduler_maintenance.cleanup_configuration_task_resources")
async def cleanup_configuration_task_resources(*args, **kwargs):
    """配置任务资源与传输过期清理任务。

    周期执行：把超过保留期的资源收敛为 EXPIRED、超过 TTL 的活动传输收敛为
    EXPIRED 并联动资源状态。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | limit | 数字 | 否 | 200 | 单次每类最多清理的记录数 |

    **参数示例：**

    ```json
    {"limit": 200}
    ```

    **注意事项：**
    - 清理动作只收敛状态不物理删除文件，保留期在配置任务系统设置中维护。

    详细文档：web/public/docs/job_tasks.md 的「配置任务资源清理」小节
    """
    from modules.configuration_task.service.task_maintenance_service import ConfigurationTaskMaintenanceService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    limit = int(kwargs.get("limit") or 200)
    try:
        # 维护服务已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动。
        async with JobAsyncSessionLocal() as db:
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
    Agent 断线导致的孤儿状态），供用户重试。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | timeoutMinutes | 数字 | 否 | 60 | 运行超过该分钟数仍无进展则收敛为失败（别名 timeout_minutes） |

    **参数示例：**

    ```json
    {"timeoutMinutes": 60}
    ```

    **注意事项：**
    - 收敛为失败后用户可在配置任务页面手动重试。

    详细文档：web/public/docs/job_tasks.md 的「配置任务运行恢复」小节
    """
    from modules.configuration_task.service.task_run_service import ConfigurationTaskRunService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    timeout_minutes = int(kwargs.get("timeout_minutes") or 60)
    try:
        # 运行恢复已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动。
        async with JobAsyncSessionLocal() as db:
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

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | pageSize | 数字（1-500） | 否 | 200 | 每批处理工单数量（别名 page_size） |
    | forceRebuild | 布尔 | 否 | false | true 时强制重建全部向量；默认仅重建哈希变化/缺失的工单 |

    **参数示例：**

    ```json
    {"pageSize": 200, "forceRebuild": false}
    ```

    **注意事项：**
    - 相似度配置调整后首次执行会产生较多外部 Embedding 调用，建议低峰期执行。
    - 单工单失败只记入 failedItems 不中断整体，失败明细见任务日志。

    详细文档：web/public/docs/job_tasks.md 的「相似度向量兜底重建」小节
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


@register_job("module_task.scheduler_maintenance.ticket_version_registration_check")
async def ticket_version_registration_check(*args, **kwargs):
    """
    工单版本登记对账定时任务。

    对比本地工单「预计修复版本」与飞书多维表格版本登记表「CR# or IN# or Jira No.」
    字段，找出已排期但未在表格登记的工单，并按配置的收件人发送飞书提醒；
    表格链接/字段名/收件人在「工单同步配置 → 版本登记对账」中维护。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无参数） | - | - | - | 全部使用全局配置，任务级暂不支持覆盖 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 配置未启用、收件人为空或表格链接/字段名不完整时任务跳过（skipReason 说明原因），不算失败。
    - 收件人支持邮箱或姓名（姓名经系统用户表解析邮箱），飞书私聊按邮箱发送。
    - 已关闭工单默认不参与对账，可在配置的排除状态中调整。

    详细文档：web/public/docs/job_tasks.md 的「工单版本登记对账」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.ticket_version_registration_check开始执行:{start_time}")
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    # 对账链路已异步化：任务注册为协程，由 _execute_job_function 统一 asyncio.run 驱动；
    # 异步会话必须在同一事件循环内创建和使用，不允许同步 with 持有 AsyncSession。
    async with JobAsyncSessionLocal() as db:
        result = await TicketSyncNotificationJobService.run_version_registration_check_services_async(
            db, trigger_source="scheduler"
        )
    logger.info(
        f"工单版本登记对账任务执行完成 | registered={result.get('registeredTicketNoCount')} "
        f"missing={result.get('missingCount')} skipped={result.get('skipped')} "
        f"skipReason={result.get('skipReason') or '-'}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.ticket_version_registration_check执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.sync_feishu_group_members")
async def sync_feishu_group_members(*args, **kwargs):
    """
    工单飞书群成员同步定时任务。

    按配置（groupMemberSync.chatIds，支持手动指定多个群）拉取飞书群成员
    （姓名+open_id），逐个补齐邮箱、计算姓名拼音、按邮箱匹配 sys_user 软关联，
    按群全量覆盖本地缓存表 ticket_feishu_group_member。
    用途：工单手动发消息输入框 @ 人的本地联系人查询数据源。

    **参数：**

    | 参数 | 别名 | 类型 | 默认值 | 说明 |
    | --- | --- | --- | --- | --- |
    | chatIds | chatIds | list[str] | 配置值 | 手动指定待同步群chat_id列表；留空读配置 groupMemberSync.chatIds |

    **参数示例：**

    ```json
    {
      "chatIds": ["oc_15203ab07d26c830240fdb9caa8de501"]
    }
    ```

    **注意事项：**

    - 需要「工单同步配置 → 群成员同步」中配置 chatIds，未配置时任务跳过并记日志。
    - groupMemberSync.enabled 关闭时定时触发跳过（手动刷新接口不受影响）。
    - 单群失败不影响其他群；邮箱详情逐个查询有间隔，群越大耗时越长。

    详细文档：web/public/docs/job_tasks.md 的「工单飞书群成员同步」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.sync_feishu_group_members开始执行:{start_time}")
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    chat_ids = kwargs.pop("chatIds", None)

    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
        TicketFeishuGroupMemberService,
    )

    async with JobAsyncSessionLocal() as db:
        # enabled 总开关在服务内读取配置判断，定时触发统一走 trigger_source=scheduler
        result = await TicketFeishuGroupMemberService.sync_group_members_async(
            db,
            chat_ids=[str(item or "").strip() for item in chat_ids] if isinstance(chat_ids, list) else None,
            trigger_source="scheduler",
        )
    logger.info(
        f"工单飞书群成员同步任务执行完成 | chats={result.get('chatCount')} "
        f"members={result.get('memberCount')} inserted={result.get('insertedCount')} "
        f"deleted={result.get('deletedCount')} skipped={result.get('skipped')} "
        f"skipReason={result.get('skipReason') or '-'} failed={len(result.get('failedChats') or [])}"
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.sync_feishu_group_members执行耗时："
        f"{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.retry_light_ai_timeout")
def retry_light_ai_timeout(*args, **kwargs):
    """
    工单轻量AI超时失败补偿任务。

    周期性执行：扫描最近时间窗内 AI 执行审计中错误码为 AI_TIMEOUT 的失败记录，
    按工单聚合去重（同一工单同任务类型只补最新一次失败）后重新执行对应轻量 AI
    任务（统一提取/翻译/标题总结），补跑使用工单当前数据而非旧请求回放。多层幂
    等防重：已有更晚成功记录跳过、工单侧同源缓存命中跳过、近期活跃工单跳过、补
    偿次数达上限跳过。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | windowHours | int | 否 | 48 | 失败扫描时间窗（小时），只补偿最近N小时内的超时失败 |
    | batchSize | int | 否 | 50 | 单轮最大补偿工单数，防止单轮打爆AI Provider |
    | maxRetryPerTicket | int | 否 | 3 | 单工单单任务最大补偿次数，超限留人工处理 |
    | activeMinutes | int | 否 | 30 | 活跃保护窗口（分钟），最近N分钟更新过的工单本轮跳过，防与同步链路并发写覆盖 |
    | syncScene | string | 否 | external_sync | 统一提取重跑使用的同步场景，场景开关按当前配置判定 |

    **参数示例：**

    ```json
    {"windowHours": 48, "batchSize": 50, "maxRetryPerTicket": 3, "activeMinutes": 30, "syncScene": "external_sync"}
    ```

    **注意事项：**
    - 补偿只重跑AI调用与字段写回，不触发群通知/多维表格自动化等同步副作用；
    - 失败审计记录保持历史不变，补偿结果以新审计记录呈现（来源类型 light_ai_retry）；
    - 达到补偿上限的工单需人工在 AI 执行审计中排查后再手动处理；
    - 建议调度周期 1~2 小时，时间窗设为调度周期的 2 倍以上避免漏扫。

    详细文档：web/public/docs/job_tasks.md 的「轻量AI超时补偿」小节
    """
    from modules.ticket.service.ai.ticket_light_ai_retry_service import TicketLightAiRetryService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    start_time = time.time()

    def _as_int(value: Any, default: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return default
        return parsed if parsed > 0 else default

    window_hours = _as_int(kwargs.get("windowHours"), 48)
    batch_size = min(_as_int(kwargs.get("batchSize"), 50), 200)
    max_retry_per_ticket = _as_int(kwargs.get("maxRetryPerTicket"), 3)
    active_minutes = _as_int(kwargs.get("activeMinutes"), 30)
    sync_scene = str(kwargs.get("syncScene") or "external_sync").strip() or "external_sync"

    result = TicketLightAiRetryService.run_light_ai_retry(
        window_hours=window_hours,
        batch_size=batch_size,
        max_retry_per_ticket=max_retry_per_ticket,
        active_minutes=active_minutes,
        sync_scene=sync_scene,
    )
    logger.info(
        f"任务module_task.scheduler_maintenance.retry_light_ai_timeout执行耗时：{time.time() - start_time}"
    )
    return result


@register_job("module_task.scheduler_maintenance.scan_exception_alerts")
async def scan_exception_alerts(*args, **kwargs):
    """服务端异常告警扫描任务。

    周期性执行：扫描异常事件表中自上次告警后有新增发生的指纹，按 sys_config
    `system.exceptionAlert` 配置完成黑白名单过滤、去重窗口、告警时段判定后，
    通过已配置的通知渠道（推送配置/飞书应用直发群）发送告警卡片与文本；
    达到电话加急阈值时对配置人员发起飞书电话加急。

    **参数：**

    | 参数 | 类型 | 必填 | 默认值 | 说明 |
    | ---- | ---- | ---- | ---- | ---- |
    | （无业务参数） | - | - | - | 行为全部由 `system.exceptionAlert` 配置驱动，建议 60 秒间隔调度 |

    **参数示例：**

    ```json
    {}
    ```

    **注意事项：**
    - 告警默认关闭：需在 sys_config 中将 `system.exceptionAlert.enabled` 设为 true 并配置渠道后才发送；
    - 告警时段（alertStartHour~alertEndHour）之外整轮静默，事件保留、时段恢复后统一发送；
    - 告警链路自身的异常固定不发告警（防自激）；发送失败不回写告警时间，下轮自动重试。

    详细文档：web/public/docs/job_tasks.md 的「服务端异常告警扫描」小节
    """
    from modules.monitor.service.exception_alert_service import ExceptionAlertService

    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    try:
        async with JobAsyncSessionLocal() as db:
            result = await ExceptionAlertService.scan_and_alert(db)
    except Exception as exc:
        logger.exception(f"服务端异常告警扫描任务执行失败: error={exc}")
        raise
    return result


@register_job("module_task.scheduler_maintenance.ticket_repo_ref_auto_probe")
async def ticket_repo_ref_auto_probe(*args, **kwargs):
    """
    工单仓库分支自动探测回填定时任务（二期方案B）。

    对「分支留空的启用仓库映射」与「默认分支为空的已确认版本」经 Agent
    执行只读远端 ref 探测（git ls-remote），服务端按版本号档位规则匹配
    分支/tag 后自动回填：映射分支留空补全（tag 命中写 tag:名 格式），
    版本中心 default_branch 空时沉淀匹配到的分支（tag 不沉淀）。
    全程只补空不覆盖，人工填写永远优先。

    **参数：**

    | 参数 | 别名 | 类型 | 默认值 | 说明 |
    | --- | --- | --- | --- | --- |
    | batchSize | batch_size | int | 20 | 单轮最多处理的映射/版本缺口数量 |
    | timeoutSeconds | timeout_seconds | int | 60 | 单仓探测等待 Agent 响应上限（秒） |

    **参数示例：**

    ```json
    {
      "batchSize": 20,
      "timeoutSeconds": 60
    }
    ```

    **注意事项：**

    - 无可用 Agent（AI 分析配置与在线列表均为空）时整轮跳过，不算失败；
    - 探测失败的仓库跳过并计入 skipReasons，不影响其他仓库；
    - 版本号无匹配分支/tag 时不回写（Agent 分析时回退默认分支）；
    - 版本中心只沉淀分支不沉淀 tag（tag 是代码快照，语义不符）；
    - 老版本 Agent 无 requestType=13 分支时探测返回"请求类型错误"，仓库按失败跳过。

    详细文档：web/public/docs/job_tasks.md 的「工单仓库分支自动探测回填」小节
    """
    start_time = time.time()
    logger.info(f"任务module_task.scheduler_maintenance.ticket_repo_ref_auto_probe开始执行:{start_time}")
    task_id = int(kwargs.pop("_task_id", 0) or 0)
    if task_id and is_task_stop_requested(task_id):
        raise TaskStopRequestedError("任务已手动终止")
    batch_size = kwargs.pop("batchSize", kwargs.pop("batch_size", 20))
    timeout_seconds = kwargs.pop("timeoutSeconds", kwargs.pop("timeout_seconds", 60))

    from modules.ticket.service.ai.ticket_repo_ref_probe_service import TicketRepoRefProbeService

    try:
        async with JobAsyncSessionLocal() as db:
            result = await TicketRepoRefProbeService.run_gap_backfill_async(
                db,
                batch_size=int(batch_size or 20),
                timeout_seconds=int(timeout_seconds or 60),
                trigger_source="scheduler",
            )
        logger.info(
            f"工单仓库分支自动探测回填任务执行完成 | probed={result.get('probedRepoCount')} "
            f"filledMapping={result.get('filledMappingCount')} filledVersion={result.get('filledVersionCount')} "
            f"skipped={result.get('skipCount')} skipReasons={result.get('skipReasons') or '-'}"
        )
    except Exception as exc:
        logger.exception(f"工单仓库分支自动探测回填任务执行失败: error={exc}")
        raise
    logger.info(
        f"任务module_task.scheduler_maintenance.ticket_repo_ref_auto_probe执行耗时："
        f"{time.time() - start_time}"
    )
    return result
