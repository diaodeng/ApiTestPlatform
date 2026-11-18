from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.get_db import async_get_db, get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.ai_task_execution_vo import AiTaskExecutionQueryModel
from module_admin.service.ai_task_execution_service import AiTaskExecutionService
from module_admin.service.login_service import LoginService
from modules.ticket.service.ai.ticket_ai_call_record_service import TicketAiCallRecordService
from utils.page_util import PageResponseModel
from utils.response_util import ResponseUtil

aiTaskExecutionController = APIRouter(
    prefix="/system/aitaskexecution", dependencies=[Depends(LoginService.get_current_user)]
)


@aiTaskExecutionController.get(
    "/list",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("system:aitaskexecution:list"))],
)
async def get_ai_task_execution_list(
    request: Request,
    ai_task_execution_query: AiTaskExecutionQueryModel = Depends(AiTaskExecutionQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    """
    获取 AI 执行审计分页列表。
    :param request: Request对象
    :param ai_task_execution_query: AI执行审计分页查询对象
    :param query_db: orm对象
    :return: AI执行审计分页列表
    """
    try:
        execution_list = AiTaskExecutionService.get_ai_task_execution_list_services(query_db, ai_task_execution_query)
        return ResponseUtil.success(model_content=execution_list)
    except Exception as exc:
        return ResponseUtil.error(msg=str(exc))


# 注意：tool-call-stats / model-turn-stats 为静态路径段，必须注册在 /{execution_id} 动态路径之前，
# 否则 FastAPI 按定义顺序匹配会把它们当作 execution_id 解析导致 422。
@aiTaskExecutionController.get(
    "/tool-call-stats",
    dependencies=[Depends(CheckUserInterfaceAuth("system:aitaskexecution:list"))],
)
async def get_ai_tool_call_stats(
    request: Request,
    # 前端契约使用 camelCase（ticketId），裸参数必须用 Query(alias) 显式映射，否则参数被静默忽略
    ticket_id: int | None = Query(default=None, alias="ticketId"),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按MCP工具聚合统计调用次数/成功率/被拒数/平均耗时（全局或工单维度）。
    :param request: Request对象
    :param ticket_id: 工单ID（可选，提供时只统计该工单，查询参数名 ticketId）
    :param query_db: 异步orm对象
    :return: 按工具聚合统计列表
    """
    try:
        stats = await TicketAiCallRecordService.get_tool_call_stats_services(query_db, ticket_id)
        return ResponseUtil.success(data=stats)
    except Exception as exc:
        return ResponseUtil.error(msg=str(exc))


@aiTaskExecutionController.get(
    "/model-turn-stats",
    dependencies=[Depends(CheckUserInterfaceAuth("system:aitaskexecution:list"))],
)
async def get_ai_model_turn_stats(
    request: Request,
    # 前端契约使用 camelCase（ticketId），裸参数必须用 Query(alias) 显式映射，否则参数被静默忽略
    ticket_id: int | None = Query(default=None, alias="ticketId"),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按模型聚合LLM逐轮请求统计（轮次数与token总量，全局或工单维度）。
    :param request: Request对象
    :param ticket_id: 工单ID（可选，提供时只统计该工单）
    :param query_db: 异步orm对象
    :return: 按模型聚合统计列表
    """
    try:
        stats = await TicketAiCallRecordService.get_model_turn_stats_services(query_db, ticket_id)
        return ResponseUtil.success(data=stats)
    except Exception as exc:
        return ResponseUtil.error(msg=str(exc))


@aiTaskExecutionController.get(
    "/{execution_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("system:aitaskexecution:query"))],
)
async def get_ai_task_execution_detail(
    request: Request,
    execution_id: int,
    query_db: Session = Depends(get_db),
):
    """
    获取 AI 执行审计详情。
    :param request: Request对象
    :param execution_id: 执行ID
    :param query_db: orm对象
    :return: 执行审计详情
    """
    try:
        execution_detail = AiTaskExecutionService.get_ai_task_execution_detail_services(query_db, execution_id)
        if not execution_detail:
            return ResponseUtil.failure(msg="审计记录不存在")
        return ResponseUtil.success(data=execution_detail)
    except Exception as exc:
        return ResponseUtil.error(msg=str(exc))


@aiTaskExecutionController.get(
    "/{execution_id}/call-records",
    dependencies=[Depends(CheckUserInterfaceAuth("system:aitaskexecution:query"))],
)
async def get_ai_task_execution_call_records(
    request: Request,
    execution_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取一次AI分析的调用链明细（MCP工具调用/LLM逐轮请求，按时间升序）。
    :param request: Request对象
    :param execution_id: 审计执行ID
    :param query_db: 异步orm对象
    :return: 调用链时间线（rows 按调用时间排序）
    """
    try:
        timeline = await TicketAiCallRecordService.get_timeline_by_execution_services(query_db, execution_id)
        return ResponseUtil.success(data=timeline)
    except Exception as exc:
        return ResponseUtil.error(msg=str(exc))
