import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.get_db import async_get_db, get_db
from context.request_context import get_current_trace_id
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_service_now_manual_pull_vo import (
    ServiceNowManualPullApiResponseModel,
    ServiceNowManualPullRequestModel,
)
from modules.ticket.entity.vo.ticket_vo import (
    TicketBatchReclassifyRequestModel,
    TicketCustomStatisticsRunModel,
    TicketExternalSyncUpsertModel,
    TicketGroupMemberRefreshModel,
    TicketGroupMessageSendModel,
    TicketManualAutomationRunModel,
    TicketSnowWritebackFieldPreviewModel,
    TicketSyncAckRequestModel,
    TicketSyncGroupPushSendModel,
    TicketSyncMentionRulePreviewModel,
    TicketSyncPersonReminderPreviewModel,
    TicketSyncPersonReminderRunModel,
    TicketSyncPullQueryModel,
    TicketSyncSummaryRunModel,
    TicketSyncVersionRegistrationCheckRunModel,
)
from modules.ticket.service.stats.ticket_custom_statistics_definition_service import (
    TicketCustomStatisticsDefinitionService,
)
from modules.ticket.service.stats.ticket_custom_statistics_service import TicketCustomStatisticsService
from modules.ticket.service.sync.ticket_batch_reclassification_service import TicketBatchReclassificationService
from modules.ticket.service.sync.ticket_bitable_pull_service import TicketBitablePullService
from modules.ticket.service.sync.ticket_bitable_record_comment_service import TicketBitableRecordCommentService
from modules.ticket.service.sync.ticket_external_sync_request_service import TicketExternalSyncRequestService
from modules.ticket.service.sync.ticket_manual_automation_service import TicketManualAutomationService
from modules.ticket.service.sync.ticket_service_now_manual_pull_service import TicketServiceNowManualPullService
from modules.ticket.service.sync.ticket_snow_writeback_option_service import TicketSnowWritebackOptionService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_delivery_service import TicketSyncDeliveryService
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from modules.ticket.service.sync.ticket_sync_notification_job_service import TicketSyncNotificationJobService
from modules.ticket.service.sync.ticket_sync_post_process_service import TicketSyncPostProcessService
from modules.ticket.service.sync.ticket_sync_service import TicketSyncService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketSyncController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])


@ticketSyncController.post("/sync/external", dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:external"))])
async def sync_external_ticket(
    request: Request,
    background_tasks: BackgroundTasks,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    外部工单系统同步数据入库接口。

    兼容 JSON 和 `multipart/form-data` / `application/x-www-form-urlencoded` 提交。
    表单模式下支持扁平字段，会自动归一化为 `TicketExternalSyncUpsertModel`。
    必填字段：`ticketNo`、`description`、`internalPriority`、`ticketVender`、`ticketModle`、`createTime`、`reporterName`。
    可选门店字段：`ticketStore` / `storeInfo` / `storeId`（用于匹配门店配置并支持消息模板变量）。
    可选链接字段：`url` / `ticketUrl` / `detailUrl`（将写入 `ticket_url` 供页面跳转和消息模板使用）。
    `title` 可选，缺省时由服务层按“轻量AI总结 -> 描述前100字符”规则补齐。
    为避免长时间阻塞主请求，AI翻译、AI标题总结、自动化和群推送改为入库成功后后台异步执行。
    若 Celery Worker 可用，优先投递 Celery 任务；否则回退 FastAPI 本地后台任务。
    """
    try:
        payload = await TicketExternalSyncRequestService.load_external_sync_payload(request)
        sync_config = await run_in_threadpool(TicketSyncConfigService.load_sync_config, query_db)
        external_sync_required_fields = (
            sync_config.get("externalSyncRequiredFields") if isinstance(sync_config, dict) else None
        )
        payload = TicketExternalSyncRequestService.normalize_external_sync_payload(
            payload,
            external_sync_required_fields,
        )
        sync_object = TicketExternalSyncUpsertModel.model_validate(payload)
    except ValidationError as exc:
        logger.warning(
            f"外部工单同步模型校验失败: {exc.errors()}; payload="
            f"{json.dumps(payload, ensure_ascii=False) if 'payload' in locals() else ''}"
        )
        raise HTTPException(
            status_code=422,
            detail={
                "message": "外部工单同步模型校验失败",
                "errors": exc.errors(),
            },
        ) from exc
    except HTTPException as exc:
        raise exc
    except Exception as exc:
        logger.exception(exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    try:
        trace_id = get_current_trace_id()
        result = await run_in_threadpool(
            TicketSyncService.sync_external_ticket,
            query_db,
            sync_object,
            current_user,
            "external_sync",
        )
        if result.is_success:
            deferred_dispatch = await run_in_threadpool(
                TicketSyncPostProcessService.dispatch_deferred_sync_post_process_task,
                sync_object.model_dump(),
                current_user.model_dump(),
                "external_sync",
                trace_id,
            )
            if deferred_dispatch.get("mode") != TicketSyncPostProcessService.CELERY_DISPATCH_MODE:
                background_tasks.add_task(
                    TicketSyncPostProcessService.run_deferred_sync_post_process,
                    sync_object.model_dump(),
                    current_user.model_dump(),
                    "external_sync",
                    trace_id,
                )

            result_data = dict(result.result or {}) if isinstance(result.result, dict) else {"rawResult": result.result}
            result_data["deferredDispatch"] = deferred_dispatch
            return ResponseUtil.success(data=result_data, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get("/sync/pending", dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:pull"))])
async def pull_pending_sync_tickets(
    request: Request,
    query: TicketSyncPullQueryModel = Depends(),
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    内网系统拉取未同步或更新后的工单数据。
    """
    try:
        result = await TicketSyncDeliveryService.pull_pending_tickets(query_db, query, current_user)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post("/sync/ack", dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:pull"))])
async def ack_sync_tickets(
    request: Request,
    ack_object: TicketSyncAckRequestModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    内网系统回执本次拉取数据的交付状态。
    """
    try:
        result = await TicketSyncDeliveryService.ack_sync_delivery(
            query_db,
            ack_object,
            current_user,
        )
        if result.is_success:
            return ResponseUtil.success(data=result.result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/automation",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_sync_automation_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单同步自动化配置。
    """
    try:
        return ResponseUtil.success(
            data=await TicketSyncConfigService.get_sync_automation_config_services_async(query_db)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.put(
    "/sync/automation",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def update_sync_automation_config(
    request: Request,
    config_value: dict,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单同步自动化配置。
    """
    try:
        result = await TicketSyncConfigService.update_sync_automation_config_services_async(
            query_db,
            config_value,
            current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(data=result.result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/automation/bitable-pull/fields-preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def preview_bitable_pull_fields(
    request: Request,
    config_value: dict,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    根据当前主动拉取配置预览多维表格字段列表。
    """
    try:
        result = await TicketBitablePullService.preview_bitable_pull_fields_services_async(
            query_db,
            bitable_pull_override=config_value,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/automation/snow-writeback/fields-preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def preview_snow_writeback_fields(
    request: Request,
    preview_object: TicketSnowWritebackFieldPreviewModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按 SN/SG 业务段配置预览目标多维表格字段列表（含飞书字段类型与写入类型建议）。

    支持回写段（bitableWriteback，默认）与模块回填段（bitableModuleBackfill）两段；
    支持拉取主段 snowPull（默认，SN）与 sgPull（SG 工单提取，回写/模块回填复用 SN 模式）；
    供「表格列名」「反查字段」「工单号反查列」「系统模块列」下拉选择；
    页面临时配置覆盖库内配置（空值回退）。
    """
    try:
        result = await TicketSnowWritebackOptionService.preview_target_table_fields_services_async(
            query_db,
            config_override={
                preview_object.pull_section: {
                    "bitableWriteback": preview_object.bitable_writeback or {},
                    "bitableModuleBackfill": preview_object.bitable_module_backfill or {},
                },
                "bitableCommon": preview_object.bitable_common or {},
                "feishuAuth": preview_object.feishu_auth or {},
            },
            section_key=preview_object.section_key or "bitableWriteback",
            pull_section=preview_object.pull_section or "snowPull",
        )
        return ResponseUtil.success(data=result)
    except ValueError as e:
        # 目标表/凭证未配置等用户可自查场景：返回失败提示而非 500
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/automation/snow-writeback/ticket-fields",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_snow_writeback_ticket_fields(request: Request):
    """
    获取 SN 回写内部工单字段选项（全量 ORM 列反射 + SN 扩展键，按语义分组）。

    供「SN 回写多维表格」配置区「内部字段」下拉分组展示；纯反射无数据库访问。
    """
    try:
        result = await run_in_threadpool(TicketSnowWritebackOptionService.build_ticket_field_options)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/automation/bitable-record-comments/run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_bitable_record_comment_pull(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    手动执行多维表格记录评论拉取。

    扫描本地带 bitableRecordId 的工单，逐条拉取记录自带评论并幂等同步为工单评论；
    需 messageSync.syncBitableRecordComments 开启，单次处理量由配置上限控制。
    """
    try:
        result = await TicketBitableRecordCommentService.run_record_comment_pull_services_async(
            query_db,
            trigger_source="manual",
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/automation/service-now/run",
    response_model=ServiceNowManualPullApiResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_manual_service_now_pull(
    request: Request,
    query_object: ServiceNowManualPullRequestModel,
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """按本次勾选表和查询条件执行 ServiceNow 手动拉取。"""
    try:
        result = await run_in_threadpool(
            TicketServiceNowManualPullService.run,
            query_object,
            current_user,
        )
        return ServiceNowManualPullApiResponseModel(code=200, msg="ServiceNow 手动拉取完成", data=result, success=True)
    except ValueError as exc:
        logger.warning(f"ServiceNow 手动拉取参数校验失败: {exc}")
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception(f"ServiceNow 手动拉取失败: {exc}")
        return ResponseUtil.error(msg=str(exc))


@ticketSyncController.post(
    "/sync/automation/manual-run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_manual_ticket_automation(
    request: Request,
    query_object: TicketManualAutomationRunModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    按指定工单号手动重放多维表格主动拉取后的自动化流程。

    多维表格模式只按工单号查询记录，不依赖主动拉取定时任务开关；
    数据库模式不会覆盖本地工单字段，只重新执行后处理自动化。
    """
    try:
        result = await run_in_threadpool(
            TicketManualAutomationService.run_services,
            query_db,
            query_object,
            current_user,
        )
        return ResponseUtil.success(data=result, msg="工单自动化执行完成")
    except ValueError as exc:
        logger.warning(f"手动工单自动化参数或数据校验失败: {exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"手动工单自动化执行失败: {exc}")
        return ResponseUtil.error(msg=str(exc))


@ticketSyncController.get(
    "/sync/notify/push-options",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_sync_notify_push_options(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单通知可用推送配置选项。
    :param request: 请求对象。
    :param query_db: 数据库会话。
    :return: 推送配置列表。
    """
    try:
        return ResponseUtil.success(
            data=await TicketSyncConfigService.get_sync_notify_push_options_services_async(query_db)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/person/preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def preview_sync_person_reminder(
    request: Request,
    query_object: TicketSyncPersonReminderPreviewModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按用户ID或邮箱预览工单催办统计。
    :param request: 请求对象。
    :param query_object: 预览参数，支持 userId 或 email。
    :param query_db: 数据库会话。
    :return: 人维度超时统计结果。
    """
    try:
        result = await TicketSyncNotificationJobService.preview_person_reminder_services_async(
            query_db,
            user_id=query_object.user_id,
            email=query_object.email,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/person/run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_sync_person_reminder(
    request: Request,
    query_object: TicketSyncPersonReminderRunModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    手动执行工单人维度催办通知。
    :param request: 请求对象。
    :param query_object: 执行参数，支持限定 userId 或 email。
    :param query_db: 数据库会话。
    :return: 执行结果摘要。
    """
    try:
        result = await TicketSyncNotificationJobService.run_person_reminder_services_async(
            query_db,
            trigger_source="manual",
            user_id=query_object.user_id,
            email=query_object.email,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/version-registration-check/run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_sync_version_registration_check(
    request: Request,
    query_object: TicketSyncVersionRegistrationCheckRunModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    手动执行工单版本登记对账通知。

    实现过程：读取同步自动化配置中的版本登记对账段，拉取多维表格登记工单号
    与本地工单预计修复版本对比；dryRun=true 只返回缺失明细不发送消息。

    :param request: 请求对象。
    :param query_object: 执行参数（dryRun / overrideRegisteredTicketNos）。
    :param query_db: 数据库会话。
    :return: 执行结果摘要（缺失明细与发送结果）。
    """
    logger.info(
        f"/sync/notify/version-registration-check/run 请求参数: dryRun={query_object.dry_run}, "
        f"overrideCount={len(query_object.override_registered_ticket_nos or [])}"
    )
    try:
        result = await TicketSyncNotificationJobService.run_version_registration_check_services_async(
            query_db,
            trigger_source="manual",
            registered_ticket_nos_override=(
                set(query_object.override_registered_ticket_nos)
                if query_object.override_registered_ticket_nos is not None
                else None
            ),
            dry_run=query_object.dry_run,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(f"版本登记对账手动执行失败: {e}")
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/mention-rule/preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def preview_sync_mention_rule(
    request: Request,
    query_object: TicketSyncMentionRulePreviewModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按工单号预览圈人规则解析结果（不发送任何消息）。

    :param request: 请求对象。
    :param query_object: 预览参数：ticketNo + scene（group_push 群推送圈人 / person_reminder 催办收件人）。
    :param query_db: 数据库会话。
    :return: 命中规则、目标解析明细、最终收件人邮箱/姓名、是否回退现状行为。
    """
    logger.info(f"/sync/notify/mention-rule/preview 请求参数： {query_object.model_dump_json()}")
    try:
        result = await TicketSyncNotificationJobService.preview_mention_rule_services_async(
            query_db,
            ticket_no=query_object.ticket_no,
            scene=query_object.scene,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/summary/run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_sync_summary_report(
    request: Request,
    query_object: TicketSyncSummaryRunModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    手动执行工单汇总统计通知。
    :param request: 请求对象。
    :param query_object: 汇总统计执行参数，支持可选起止时间。
    :param query_db: 数据库会话。
    :return: 执行结果摘要。
    """
    try:
        result = await TicketSyncNotificationJobService.run_summary_report_services_async(
            query_db,
            trigger_source="manual",
            start_time=query_object.start_time,
            end_time=query_object.end_time,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/custom-statistics/definitions",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_custom_statistics_definitions(request: Request):
    """获取自定义统计方案支持的字段、时间口径和运算符。"""
    return ResponseUtil.success(data=TicketCustomStatisticsDefinitionService.get_definitions())


@ticketSyncController.post(
    "/sync/custom-statistics/run",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def run_custom_statistics(
    request: Request,
    query_object: TicketCustomStatisticsRunModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """手动执行配置化实时统计，可选择仅预览不发送。"""
    try:
        result = await TicketCustomStatisticsService.run_profiles_async(
            query_db,
            trigger_source="manual",
            profile_codes=query_object.profile_codes,
            start_time=query_object.start_time,
            end_time=query_object.end_time,
            send=query_object.send,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(f"手动执行自定义工单统计失败: error={e}")
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/notify/group/send-by-ticket",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def send_sync_group_push_by_ticket(
    request: Request,
    query_object: TicketSyncGroupPushSendModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    按工单号手动发送群消息通知。
    :param request: 请求对象。
    :param query_object: 发送参数，包含工单号、可选推送渠道和模板、是否强制推送。
    :param query_db: 数据库会话。
    :param current_user: 当前登录用户，用于写入推送状态更新人。
    :return: 推送执行结果。
    """
    logger.info(f"/sync/notify/group/send-by-ticket 请求参数： {query_object.model_dump_json()}")
    try:
        result = await TicketSyncGroupPushService.send_group_push_by_ticket_no_services_async(
            query_db,
            ticket_no=query_object.ticket_no,
            push_ids=query_object.push_ids,
            message_template=query_object.message_template,
            force_push=query_object.force_push,
            update_by=str(current_user.user.user_name or "system"),
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/group-members/search",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def search_ticket_group_members(
    request: Request,
    keyword: str = "",
    chatIds: str | None = None,
    limit: int = 20,
    ticketId: int | None = None,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    群成员本地缓存模糊搜索（@ 人下拉数据源）。

    匹配口径：姓名包含、邮箱包含、拼音全拼前缀、拼音首字母前缀，命中任一即返回。
    同一人在多个已同步群会聚合为一行（chats 汇总所在群），不按群重复展示。
    :param request: 请求对象。
    :param keyword: 搜索关键字。
    :param chatIds: 逗号分隔的限定群列表；为空表示全部已同步群。
    :param limit: 返回条数上限（默认 20，最大 100，按去重后人数计）。
    :param ticketId: 工单 ID；提供时按该工单最新锚点群为每个成员附加 inAnchorChat
        标识（是否在本群；工单无锚点为 null），供前端提示"不在本群"。
    :param query_db: 数据库会话。
    :return: 成员列表。
    """
    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
        TicketFeishuGroupMemberService,
    )

    chat_id_list = [item.strip() for item in str(chatIds or "").split(",") if item.strip()]
    try:
        rows = await TicketFeishuGroupMemberService.search_members_async(
            query_db, keyword=keyword, chat_ids=chat_id_list, limit=limit, ticket_id=ticketId
        )
        return ResponseUtil.success(data={"rows": rows})
    except Exception as e:
        logger.exception(f"群成员搜索失败: keyword={keyword}, error={e}")
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/group-members/status",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_ticket_group_members_status(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询群成员缓存状态（各群成员数与最近同步时间）。
    :param request: 请求对象。
    :param query_db: 数据库会话。
    :return: 缓存状态摘要。
    """
    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
        TicketFeishuGroupMemberService,
    )

    try:
        result = await TicketFeishuGroupMemberService.get_sync_status_async(query_db)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(f"群成员缓存状态查询失败: error={e}")
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/group-members/refresh",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def refresh_ticket_group_members(
    request: Request,
    query_object: TicketGroupMemberRefreshModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    手动触发群成员同步（可指定群列表，缺省读配置 groupMemberSync.chatIds）。
    :param request: 请求对象。
    :param query_object: 刷新参数（可选 chatIds）。
    :param query_db: 数据库会话。
    :param current_user: 当前登录用户。
    :return: 同步结果摘要。
    """
    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
        TicketFeishuGroupMemberService,
    )

    logger.info(
        f"/sync/group-members/refresh 请求参数： {query_object.model_dump_json(by_alias=True)}，"
        f"操作人：{current_user.user.user_name}"
    )
    try:
        result = await TicketFeishuGroupMemberService.sync_group_members_async(
            query_db, chat_ids=query_object.chat_ids, trigger_source="manual"
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/group-members/send-message",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def send_ticket_group_message(
    request: Request,
    query_object: TicketGroupMessageSendModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    工单群手动发消息（自由文本 + @ 人）。

    服务端将正文中的 @显示名 占位替换为飞书 at 标签后按 text 消息发送到目标群。
    :param request: 请求对象。
    :param query_object: 发送参数（目标群、正文、mentions）。
    :param query_db: 数据库会话。
    :param current_user: 当前登录用户。
    :return: 发送结果（成功群数与明细）。
    """
    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
        TicketFeishuGroupMemberService,
    )

    logger.info(
        f"/sync/group-members/send-message 请求参数： chats={query_object.chat_ids}, "
        f"mentions={len(query_object.mentions)}, content_len={len(query_object.content)}, "
        f"操作人：{current_user.user.user_name}"
    )
    try:
        result = await TicketFeishuGroupMemberService.send_group_message_async(
            query_db,
            chat_ids=query_object.chat_ids,
            content=query_object.content,
            mentions=[{"openId": item.open_id, "name": item.name} for item in query_object.mentions],
            operator=str(current_user.user.user_name or "system"),
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.post(
    "/sync/auto-category/reclassify",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
def batch_reclassify_sync_tickets(
    request: Request,
    query_object: TicketBatchReclassifyRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    批量重跑工单自动分类。
    :param request: 请求对象。
    :param query_object: 批量重归类参数，支持指定 ticketNos（ticketNo 列表）或按分页扫描。
    :param query_db: 数据库会话。
    :param current_user: 当前登录用户。
    :return: 批量重归类执行结果。
    """
    logger.info(
        f"/sync/auto-category/reclassify 请求参数: {query_object.model_dump_json()}, "
        f"user={current_user.user.user_name if current_user and current_user.user else 'system'}"
    )
    try:
        result = TicketBatchReclassificationService.batch_reclassify_ticket_categories_services(
            query_db,
            query_object,
            current_user,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketSyncController.get(
    "/sync/auto-category/stats",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_sync_auto_category_stats(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单自动归类统计摘要。
    :param request: 请求对象。
    :param query_db: 数据库会话。
    :return: 未归类统计结果。
    """
    logger.info("/sync/auto-category/stats 请求到达: 仅统计未归类数量，不执行自动归类")
    try:
        result = await TicketBatchReclassificationService.get_uncategorized_ticket_statistics_services_async(query_db)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
