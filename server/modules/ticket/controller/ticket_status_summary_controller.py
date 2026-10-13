from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.get_db import async_get_db, get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_vo import (
    TicketStatusSummaryGenerateByQueryModel,
    TicketStatusSummaryGenerateModel,
)
from modules.ticket.service.ai.ticket_status_summary_service import TicketStatusSummaryService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketStatusSummaryController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])


@ticketStatusSummaryController.get(
    "/{ticket_id:int}/status-summary",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))],
)
async def get_ticket_status_summary(
    request: Request,
    ticket_id: int,
    query_db: Session = Depends(get_db),
):
    """
    获取工单当前一句话总结接口。
    总结存于工单扩展字段（extra_data.status_summary），读路径很轻，
    经线程池执行避免同步会话阻塞事件循环。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 同步数据库会话
    :return: 总结文本与元信息；未生成时 data 为 null
    """
    try:
        summary = await run_in_threadpool(TicketStatusSummaryService.get_status_summary_sync, query_db, ticket_id)
        return ResponseUtil.success(data=summary)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketStatusSummaryController.post(
    "/status-summary/generate",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statussummary:generate"))],
)
async def generate_ticket_status_summary(
    request: Request,
    generate_object: TicketStatusSummaryGenerateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    手动生成工单一句话总结接口（单条与批量统一入口）。
    逐单调用轻量 AI 并落库，单张失败不影响其余工单。
    :param request: 请求对象
    :param generate_object: 工单ID列表与可选 Provider/模型/提示词覆盖
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户
    :return: 逐单成功/失败摘要
    """
    try:
        result = await TicketStatusSummaryService.generate_for_tickets(
            query_db,
            generate_object.ticket_ids,
            current_user,
            override_provider_code=generate_object.provider_code,
            override_model_name=generate_object.model_name,
            override_prompt_code=generate_object.prompt_code,
            force=generate_object.force,
        )
        if result.get("isSuccess"):
            return ResponseUtil.success(data=result, msg=result.get("message") or "生成完成")
        return ResponseUtil.failure(msg=result.get("message") or "生成失败")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketStatusSummaryController.post(
    "/status-summary/generate-by-query",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:statussummary:generate"))],
)
async def generate_ticket_status_summary_by_query(
    request: Request,
    generate_object: TicketStatusSummaryGenerateByQueryModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    按筛选条件批量生成工单一句话总结接口（受理模式）。

    与导出接口的 query 语义一致：接收当前列表筛选条件，后台逐张生成；
    受理即返回，生成进度通过列表/详情数据查看。
    :param request: 请求对象
    :param generate_object: 筛选条件与可选 Provider/模型/提示词覆盖
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户
    :return: 受理摘要（matchedCount/dispatchMode）
    """
    try:
        result = await TicketStatusSummaryService.generate_by_query(
            query_db,
            generate_object.query,
            current_user,
            override_provider_code=generate_object.provider_code,
            override_model_name=generate_object.model_name,
            override_prompt_code=generate_object.prompt_code,
            force=generate_object.force,
        )
        if result.get("isSuccess"):
            return ResponseUtil.success(data=result, msg=result.get("message") or "已受理")
        return ResponseUtil.failure(msg=result.get("message") or "受理失败")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
