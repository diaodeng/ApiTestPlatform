
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Body, Depends, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import SessionLocal
from config.get_db import async_get_db
from context.request_context import get_current_trace_id
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_vo import (
    KnowledgeArticleModel,
    KnowledgeArticleQueryModel,
    TicketAiSliceConfigModel,
    TicketEmbeddingRebuildRequestModel,
    TicketSimilarityConfigModel,
    TicketStatisticsExcludedQueryModel,
    TicketStatisticsExcludeModel,
    TicketStatisticsQueryModel,
    TicketStatisticsSnapshotRebuildModel,
    TicketStatisticsTimeConfigModel,
    WorkflowStatusModel,
    WorkflowTransitionModel,
)
from modules.ticket.service.ai.ticket_ai_slice_service import TicketAiSliceService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.stats.ticket_custom_metric_service import TicketCustomMetricService
from modules.ticket.service.stats.ticket_processing_stats_service import TicketProcessingStatsService
from modules.ticket.service.stats.ticket_statistics_exclude_service import TicketStatisticsExcludeService
from modules.ticket.service.stats.ticket_statistics_snapshot_service import TicketStatisticsSnapshotService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_statistics_time_util import TicketStatisticsTimeUtil
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketConfigController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])

@ticketConfigController.get(
    "/similarity/config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:config:list"))],
)
async def get_ticket_similarity_config(
    request: Request, query_db: AsyncSession = Depends(async_get_db)
):
    """
    获取工单相似度检索配置接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 当前相似度 Provider、Embedding 和 Qdrant 配置
    """
    try:
        config = await TicketEmbeddingService.ensure_default_config_async(query_db)
        return ResponseUtil.success(data=config)
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.put(
    "/similarity/config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:config:edit"))],
)
async def save_ticket_similarity_config(
    request: Request,
    config_object: TicketSimilarityConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单相似度检索配置接口。
    :param request: 请求对象
    :param config_object: Provider、Embedding、Qdrant 和场景触发开关配置
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存后的规范化配置
    """
    try:
        data = config_object.model_dump(by_alias=True, exclude_none=False)
        saved_config = await TicketEmbeddingService.save_similarity_config_async(
            query_db,
            data,
            current_user_name=current_user.user.user_name if current_user and current_user.user else "system",
        )
        return ResponseUtil.success(data=saved_config, msg="保存成功")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/ai/analysis/slice-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:config:list"))],
)
async def get_ticket_ai_slice_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单 AI 分析拆分配置接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 拆分开关、最大子任务数与拆分阈值
    """
    try:
        config = await TicketAiSliceService.get_slice_config_async(query_db)
        return ResponseUtil.success(data=config)
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.put(
    "/ai/analysis/slice-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:config:edit"))],
)
async def save_ticket_ai_slice_config(
    request: Request,
    config_object: TicketAiSliceConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单 AI 分析拆分配置接口。
    :param request: 请求对象
    :param config_object: 拆分开关、最大子任务数与拆分阈值
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存后的规范化配置
    """
    try:
        saved_config = await TicketAiSliceService.save_slice_config_async(
            query_db,
            config_object.model_dump(by_alias=True, exclude_none=False),
            operator_name=current_user.user.user_name if current_user and current_user.user else "system",
        )
        return ResponseUtil.success(data=saved_config, msg="保存成功")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/similarity/qdrant/collections",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:config:list"))],
)
async def list_ticket_similarity_qdrant_collections(
    request: Request,
    payload: dict = Body(default_factory=dict),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询 Qdrant collection 列表接口，用于配置页显示 collection 维度。
    :param request: 请求对象
    :param payload: 页面当前 Qdrant 与 Embedding 表单配置
    :param query_db: 数据库会话
    :return: collection 名称、维度、距离算法和状态
    """
    try:
        config = await TicketEmbeddingService.build_config_with_qdrant_override_async(
            query_db,
            payload.get("qdrant") if isinstance(payload, dict) else None,
            payload.get("embedding") if isinstance(payload, dict) else None,
        )
        result = await TicketEmbeddingService.list_qdrant_collections_async(config)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/similarity/rebuild",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:rebuild"))],
)
async def rebuild_ticket_similarity_embeddings(
    request: Request,
    background_tasks: BackgroundTasks,
    rebuild_object: TicketEmbeddingRebuildRequestModel,
):
    """
    重建工单相似度向量接口。
    :param request: 请求对象
    :param background_tasks: FastAPI 后台任务容器
    :param rebuild_object: 重建范围、批大小和 Provider 参数
    :return: 后台提交结果或同步重建摘要
    """
    try:
        if rebuild_object.run_in_background:
            trace_id = get_current_trace_id()
            # 后台任务为 async def 形态：响应返回后由事件循环 await 执行，
            # 长时间重建不再阻塞事件循环（服务使用独立异步会话，无需请求会话）
            background_tasks.add_task(
                TicketEmbeddingService.rebuild_with_independent_session_async, rebuild_object, trace_id
            )
            return ResponseUtil.success(
                data={
                    "mode": "background",
                    "ticketNos": rebuild_object.ticket_nos,
                    "ticketIds": rebuild_object.ticket_ids,
                    "allTickets": rebuild_object.all_tickets,
                    "pageSize": rebuild_object.page_size,
                    "provider": rebuild_object.provider,
                    "includeQdrant": rebuild_object.include_qdrant,
                },
                msg="工单向量重建任务已提交后台执行",
            )
        result = await TicketEmbeddingService.rebuild_result_with_independent_session_async(rebuild_object)
        return ResponseUtil.success(data=result, msg="工单向量重建完成")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
@ticketConfigController.get(
    "/workflow/config",
    dependencies=[Depends(CheckUserInterfaceAuth(["ticket:workflow:list", "ticket:ticket:status"], False))],
)
async def get_ticket_workflow(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单工作流配置接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 状态列表和流转配置
    """
    try:
        return ResponseUtil.success(data=await TicketService.get_workflow_services(query_db))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post("/workflow/status", dependencies=[Depends(CheckUserInterfaceAuth("ticket:workflow:edit"))])
async def save_workflow_status(
    request: Request,
    status_object: WorkflowStatusModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    保存工作流状态节点接口。
    :param request: 请求对象
    :param status_object: 状态ID、编码、名称、是否开始状态、是否结束状态和排序
    :param query_db: 数据库会话
    :return: 保存结果
    """
    try:
        result = await TicketService.save_workflow_status(query_db, status_object)
        if result.is_success:
            return ResponseUtil.success(data=result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.delete(
    "/workflow/status/{status_id}", dependencies=[Depends(CheckUserInterfaceAuth("ticket:workflow:remove"))]
)
async def delete_workflow_status(request: Request, status_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """
    删除工作流状态节点接口。
    :param request: 请求对象
    :param status_id: 状态节点ID
    :param query_db: 数据库会话
    :return: 删除结果；已被工单、历史或流转规则引用时会拒绝删除
    """
    try:
        result = await TicketService.delete_workflow_status(query_db, status_id)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/workflow/transition",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:workflow:edit"))],
)
async def save_workflow_transition(
    request: Request, transition_object: WorkflowTransitionModel, query_db: AsyncSession = Depends(async_get_db)
):
    """
    保存工作流流转规则接口。
    :param request: 请求对象
    :param transition_object: 流转ID、原状态、目标状态、允许角色、是否需要说明和是否需要解决方案
    :param query_db: 数据库会话
    :return: 保存结果
    """
    try:
        result = await TicketService.save_workflow_transition(query_db, transition_object)
        if result.is_success:
            return ResponseUtil.success(data=result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.delete(
    "/workflow/transition/{transition_id}", dependencies=[Depends(CheckUserInterfaceAuth("ticket:workflow:remove"))]
)
async def delete_workflow_transition(
    request: Request, transition_id: int, query_db: AsyncSession = Depends(async_get_db)
):
    """
    删除工作流流转规则接口。
    :param request: 请求对象
    :param transition_id: 流转规则ID
    :param query_db: 数据库会话
    :return: 删除结果
    """
    try:
        result = await TicketService.delete_workflow_transition(query_db, transition_id)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
@ticketConfigController.get(
    "/stat-classification/options",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:list"))],
)
async def get_ticket_stat_classification_options(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单分类统计枚举选项接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 工单类型、根因分类、解决方式和关闭结果选项
    """
    try:
        return ResponseUtil.success(
            data=await TicketSyncConfigService.get_ticket_stat_classification_options(query_db)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/statistics/time-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:list"))],
)
async def get_ticket_statistics_time_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单统计页默认时间配置接口。
    :param request: 请求对象
    :param query_db: 异步数据库会话
    :return: 规范化配置、默认时间范围和展示文案
    """
    try:
        config = await TicketStatisticsTimeUtil.ensure_default_config(query_db)
        return ResponseUtil.success(data=config)
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.put(
    "/statistics/time-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:timeConfig"))],
)
@log_decorator(title="工单统计时间口径", business_type=2)
async def save_ticket_statistics_time_config(
    request: Request,
    time_config: TicketStatisticsTimeConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单统计页默认时间口径接口（统计页「时间口径」弹窗）。
    字段约束由 TicketStatisticsTimeConfigModel 承担（模式白名单、天数 1-366、
    星期 1-7、时刻格式），保存时再次 normalize 兜底，保存后即生效。
    :param request: 请求对象
    :param time_config: 默认时间范围模式、滚动天数、业务周起始星期/时刻、默认窗口和趋势分桶
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户（审计字段）
    :return: 保存后的规范化配置
    """
    try:
        config = await TicketStatisticsTimeUtil.save_config(
            query_db, time_config, update_by=current_user.user.user_name
        )
        return ResponseUtil.success(data=config, msg="时间口径已保存")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/statistics/overview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:list"))],
)
async def get_ticket_statistics(
    request: Request,
    query: TicketStatisticsQueryModel = Depends(TicketStatisticsQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单统计接口，时间范围按工单提交时间统计。
    :param request: 请求对象
    :param query: 提交时间范围、项目ID、模块ID和模块业务码筛选参数
    :param query_db: 异步数据库会话
    :return: 总量、平均处理耗时、状态分布、分类分布和人员处理量
    """
    try:
        statistics = await TicketProcessingStatsService.get_statistics_async(
            query_db,
            query.begin_time,
            query.end_time,
            query.project_ids,
            query.module_ids,
            query.module_codes,
            query.issue_type_ids,
            query.statistics_mode,
            query.week_bucket_mode,
            query.automation_scope_only,
            query.include_excluded,
        )
        return ResponseUtil.success(data=statistics)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/statistics/trend",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:list"))],
)
async def get_ticket_statistics_trend(
    request: Request,
    query: TicketStatisticsQueryModel = Depends(TicketStatisticsQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单趋势统计接口，新增和存量按工单提交时间归属趋势桶。
    :param request: 请求对象
    :param query: 提交时间范围、项目、模块、粒度和细分问题筛选参数
    :param query_db: 异步数据库会话
    :return: 按天、周或月分桶的新增、关闭、存量和分类趋势
    """
    try:
        statistics = await TicketProcessingStatsService.get_statistics_trend_async(
            query_db,
            query.begin_time,
            query.end_time,
            query.project_ids,
            query.module_ids,
            query.module_codes,
            query.granularity,
            query.issue_type_ids,
            query.problem_pattern_codes,
            query.statistics_mode,
            query.week_bucket_mode,
            query.metric_codes,
            query.automation_scope_only,
            query.include_excluded,
        )
        return ResponseUtil.success(data=statistics)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/statistics/metric-definitions",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:list"))],
)
async def get_ticket_statistics_metric_definitions(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """获取可配置趋势指标定义和允许使用的字段。"""
    try:
        data = await TicketCustomMetricService.get_definitions_async(query_db)
        return ResponseUtil.success(data=data)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/statistics/exclude",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:exclude"))],
)
async def exclude_tickets_from_statistics(
    request: Request,
    exclude_object: TicketStatisticsExcludeModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    批量统计排除工单接口。
    :param request: 请求对象
    :param exclude_object: 工单ID列表和操作原因
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户
    :return: 操作摘要
    """
    try:
        result = await TicketStatisticsExcludeService.set_statistics_excluded(
            query_db,
            exclude_object.ticket_ids,
            True,
            current_user,
            exclude_object.reason,
        )
        if result.get("isSuccess"):
            return ResponseUtil.success(data=result, msg=result.get("message") or "统计排除成功")
        return ResponseUtil.failure(msg=result.get("message") or "统计排除失败")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/statistics/include",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:exclude"))],
)
async def include_tickets_in_statistics(
    request: Request,
    exclude_object: TicketStatisticsExcludeModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    批量恢复工单参与统计接口。
    :param request: 请求对象
    :param exclude_object: 工单ID列表和操作原因
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户
    :return: 操作摘要
    """
    try:
        result = await TicketStatisticsExcludeService.set_statistics_excluded(
            query_db,
            exclude_object.ticket_ids,
            False,
            current_user,
            exclude_object.reason,
        )
        if result.get("isSuccess"):
            return ResponseUtil.success(data=result, msg=result.get("message") or "恢复统计成功")
        return ResponseUtil.failure(msg=result.get("message") or "恢复统计失败")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/statistics/excluded",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:list"))],
)
async def list_statistics_excluded_tickets(
    request: Request,
    query: TicketStatisticsExcludedQueryModel = Depends(TicketStatisticsExcludedQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    分页查询被统计排除的工单列表接口。
    :param request: 请求对象
    :param query: 提交时间范围和分页参数
    :param query_db: 异步数据库会话
    :return: 被统计排除的工单分页列表
    """
    try:
        result = await TicketStatisticsExcludeService.list_excluded_tickets(
            query_db,
            begin_time=query.begin_time,
            end_time=query.end_time,
            page_num=query.page_num,
            page_size=query.page_size,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post(
    "/statistics/snapshot/rebuild",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statistics:exclude"))],
)
async def rebuild_ticket_statistics_snapshots(
    request: Request,
    rebuild_object: TicketStatisticsSnapshotRebuildModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    重算历史统计快照接口，用于统计排除标记变化后修正历史数据。

    实现过程：快照生成为同步重 CPU/DB 链路，这里用 run_in_threadpool 包装避免阻塞事件循环。
    :param request: 请求对象
    :param rebuild_object: 重算范围（daily: beginDate/endDate 或 businessWeek: beginStartTime/endStartTime）
    :param query_db: 异步数据库会话（仅用于校验，重算走独立同步会话）
    :return: 重算摘要
    """
    try:
        mode = (rebuild_object.mode or "daily").strip().lower()
        if mode == "daily":
            if not rebuild_object.begin_date or not rebuild_object.end_date:
                return ResponseUtil.failure(msg="每日快照重算必须提供 beginDate 和 endDate")
            begin_date = datetime.strptime(str(rebuild_object.begin_date)[:10], "%Y-%m-%d").date()
            end_date = datetime.strptime(str(rebuild_object.end_date)[:10], "%Y-%m-%d").date()
            with SessionLocal() as sync_db:
                result = await run_in_threadpool(
                    TicketStatisticsSnapshotService.rebuild_daily_snapshots, sync_db, begin_date, end_date
                )
        elif mode == "business_week":
            if not rebuild_object.begin_start_time or not rebuild_object.end_start_time:
                return ResponseUtil.failure(msg="业务周快照重算必须提供 beginStartTime 和 endStartTime")
            begin_start = datetime.fromisoformat(str(rebuild_object.begin_start_time))
            end_start = datetime.fromisoformat(str(rebuild_object.end_start_time))
            with SessionLocal() as sync_db:
                result = await run_in_threadpool(
                    TicketStatisticsSnapshotService.rebuild_business_week_snapshots,
                    sync_db,
                    begin_start,
                    end_start,
                )
        else:
            return ResponseUtil.failure(msg=f"不支持的重算模式：{mode}，仅支持 daily/business_week")
        if result.get("isSuccess"):
            return ResponseUtil.success(data=result, msg=result.get("message") or "重算完成")
        return ResponseUtil.failure(msg=result.get("message") or "重算失败")
    except ValueError as e:
        return ResponseUtil.failure(msg=f"日期格式错误：{e}，请使用 YYYY-MM-DD")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get("/knowledge/list", dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:list"))])
async def get_knowledge_list(
    request: Request,
    query: KnowledgeArticleQueryModel = Depends(KnowledgeArticleQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取知识库文章列表接口。
    :param request: 请求对象
    :param query: 文章标题、分类和关键字查询条件
    :param query_db: 数据库会话
    :return: 知识库文章分页列表
    """
    try:
        query_result = await TicketService.get_knowledge_list_services(query_db, query)
        if query.is_page:
            return ResponseUtil.success(model_content=query_result)
        return ResponseUtil.success(data=query_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.post("/knowledge", dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:add"))])
async def add_knowledge(
    request: Request,
    article_object: KnowledgeArticleModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增知识库文章接口。
    :param request: 请求对象
    :param article_object: 标题、内容、分类、标签和关联工单ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入创建人
    :return: 新增结果
    """
    try:
        result = await TicketService.create_knowledge(query_db, article_object, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.put("/knowledge", dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:edit"))])
async def edit_knowledge(
    request: Request,
    article_object: KnowledgeArticleModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    编辑知识库文章接口。
    :param request: 请求对象
    :param article_object: 文章ID、标题、内容、分类、标签和关联工单ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 编辑结果
    """
    try:
        result = await TicketService.update_knowledge(query_db, article_object, current_user)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.get(
    "/knowledge/{article_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:query"))],
)
async def get_knowledge_detail(request: Request, article_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取知识库文章详情接口。
    :param request: 请求对象
    :param article_id: 文章ID
    :param query_db: 数据库会话
    :return: 文章详情
    """
    try:
        result = await TicketService.get_knowledge_detail_services(query_db, article_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="知识库文章不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketConfigController.delete(
    "/knowledge/{article_id}", dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:remove"))]
)
async def delete_knowledge(
    request: Request,
    article_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    删除知识库文章接口。
    :param request: 请求对象
    :param article_id: 文章ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 删除结果
    """
    try:
        result = await TicketService.delete_knowledge(query_db, article_id, current_user)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
