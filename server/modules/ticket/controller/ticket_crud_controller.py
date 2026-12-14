from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.get_db import async_get_db, get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.vo.ticket_export_vo import TicketExportRequestModel
from modules.ticket.entity.vo.ticket_read_vo import (
    TicketMessagesPageQueryModel,
    TicketSimilarQueryModel,
    TicketSnapshotsPageQueryModel,
    TicketSuggestedReplyModel,
    TicketSuggestedReplyReferenceModel,
)
from modules.ticket.entity.vo.ticket_vo import (
    TicketAssignModel,
    TicketCommentCreateModel,
    TicketCreateModel,
    TicketEventCreateModel,
    TicketMessageCreateModel,
    TicketQueryModel,
    TicketRcaModel,
    TicketSimilarityCaseStatusModel,
    TicketSnapshotModel,
    TicketStatusChangeModel,
    TicketUpdateModel,
    TicketUserOptionQueryModel,
)
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_similar_result_cache_service import TicketSimilarResultCacheService
from modules.ticket.service.ai.ticket_similarity_case_service import TicketSimilarityCaseService
from modules.ticket.service.ai.ticket_suggested_reply_service import TicketSuggestedReplyService
from modules.ticket.service.attachment.ticket_attachment_url_service import TicketAttachmentUrlService
from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.collaboration.ticket_comment_file_service import TicketCommentFileService
from modules.ticket.service.collaboration.ticket_comment_image_service import TicketCommentImageService
from modules.ticket.service.core.ticket_import_service import TicketImportService
from modules.ticket.service.core.ticket_read_service import TicketReadService
from modules.ticket.service.core.ticket_service import TicketService
from modules.ticket.service.export.ticket_export_service import TicketExportService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketCrudController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])


@ticketCrudController.get("/list", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:list"))])
async def get_ticket_list(
    request: Request,
    query: TicketQueryModel = Depends(TicketQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单列表接口。
    :param request: 请求对象
    :param query: 工单查询条件，支持工单状态、工单号、处理状态、项目、商家、模块、优先级、来源和关键字筛选
    :param query_db: 数据库会话
    :return: 工单分页列表
    """
    try:
        query_result = await TicketService.get_ticket_list_services(query_db, query)
        if query.is_page:
            return ResponseUtil.success(model_content=query_result)
        return ResponseUtil.success(data=query_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get("/import/template", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:import"))])
async def download_ticket_import_template(request: Request):
    """
    下载工单 Excel 导入模板接口。
    :param request: 请求对象
    :return: 工单导入模板 Excel 文件
    """
    try:
        filename = "工单导入模板.xlsx"
        return Response(
            content=TicketImportService.build_import_template(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                "download-filename": quote(filename),
            },
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post("/import", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:import"))])
@log_decorator(title="工单导入", business_type=1)
async def import_ticket_excel(
    request: Request,
    file: UploadFile = File(...),
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    导入工单 Excel 接口。
    :param request: 请求对象
    :param file: 飞书多维表格导出的 Excel 文件或系统导入模板文件
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户，用于写入导入审计信息
    :return: 导入汇总，包含重复工单号和失败行
    """
    try:
        if not file.filename.lower().endswith(".xlsx"):
            return ResponseUtil.failure(msg="仅支持 xlsx 文件")
        result = await TicketImportService.import_excel(query_db, await file.read(), current_user)
        return ResponseUtil.success(data=result, msg="导入完成")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/search/natural-language",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:list"))],
)
async def search_ticket_natural_language(
    request: Request,
    keyword: str,
    query: TicketQueryModel = Depends(TicketQueryModel.as_query),
    limit: int = 20,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    自然语言搜索工单接口，支持其他过滤条件。
    先执行自然语言搜索得到工单ID和分数，再用这些ID作为过滤条件查询工单列表。
    :param request: 请求对象
    :param keyword: 自然语言搜索文本
    :param query: 工单查询条件，支持工单状态、项目、商家、模块、优先级等筛选
    :param limit: 返回数量限制
    :param query_db: 异步数据库会话；向量检索的外部 IO 已由服务层用独立短会话
        隔离，这里只需一个请求会话完成结果装配与列表查询
    :return: 按相关性排序的工单列表，包含过滤条件和相似度分数
    """
    try:
        # 先执行自然语言搜索，得到工单ID和分数的映射（外部 Embedding/Qdrant IO
        # 在服务层独立短会话内执行，不占用本请求会话的连接）。
        search_results = await TicketEmbeddingService.search_tickets_async(query_db, keyword, limit)
        if not search_results:
            return ResponseUtil.success(data=[])

        # 提取工单ID列表和分数映射
        ticket_id_score_map = {
            item.get("ticketId"): item.get("score", 0) for item in search_results if item.get("ticketId")
        }
        ticket_ids = list(ticket_id_score_map.keys())

        if not ticket_ids:
            return ResponseUtil.success(data=[])

        # 自然语言搜索按相似度排序，清除关键字和排序字段
        # keyword 会被 DAO 层当作 SQL LIKE 条件，自然语言文本不适合 LIKE 匹配，必须清除
        query.keyword = None
        query.ticket_ids = ",".join(str(tid) for tid in ticket_ids)
        query.sort_field = None
        query.sort_order = None
        query.is_page = False
        query_result = await TicketService.get_ticket_list_services(query_db, query)

        rows = (
            query_result
            if isinstance(query_result, list)
            else (query_result.rows if hasattr(query_result, "rows") and query_result.rows else [])
        )
        # 为结果添加相似度分数
        for item in rows:
            if isinstance(item, dict):
                ticket_id = item.get("ticketId")
                if ticket_id and ticket_id in ticket_id_score_map:
                    item["similarityScore"] = ticket_id_score_map[ticket_id]
        # 按相似度分数由高到低排序
        rows.sort(
            key=lambda item: item.get("similarityScore", 0) if isinstance(item, dict) else 0,
            reverse=True,
        )
        return ResponseUtil.success(data=rows)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post("", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:add"))])
@log_decorator(title="工单管理", business_type=1)
async def add_ticket(
    request: Request,
    add_ticket_object: TicketCreateModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增工单接口。
    :param request: 请求对象
    :param add_ticket_object: 工单标题、描述、所属项目ID、所属模块ID、1线人员、内部负责人、优先级、来源和扩展上下文
    :param query_db: 数据库会话，仅用于操作日志记录；保存逻辑在线程池独立会话中执行
    :param current_user: 当前登录用户，用于写入提单人和审计信息
    :return: 新增结果
    """
    try:
        _ = query_db
        result = await run_in_threadpool(
            TicketService.create_ticket_with_independent_session,
            add_ticket_object,
            current_user,
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.put("", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:edit"))])
@log_decorator(title="工单管理", business_type=2)
async def edit_ticket(
    request: Request,
    edit_ticket_object: TicketUpdateModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    编辑工单接口。
    :param request: 请求对象
    :param edit_ticket_object: 工单基础字段、1线人员、内部负责人、标签、扩展上下文和 AI 分析预留字段
    :param query_db: 数据库会话，仅用于操作日志记录；保存逻辑在线程池独立会话中执行
    :param current_user: 当前登录用户，用于写入更新人
    :return: 编辑结果
    """
    try:
        _ = query_db
        result = await run_in_threadpool(
            TicketService.update_ticket_with_independent_session,
            edit_ticket_object,
            current_user,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/translate-description",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:edit"))],
)
@log_decorator(title="工单描述翻译", business_type=2)
async def translate_ticket_description(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    手动翻译工单描述接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 翻译后的工单详情
    """
    try:
        result = await TicketService.translate_ticket_description_services(query_db, ticket_id, current_user)
        if result.is_success:
            return ResponseUtil.success(data=result.result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.delete("/{ticket_id:int}", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:remove"))])
@log_decorator(title="工单管理", business_type=3)
async def delete_ticket(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    删除工单接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入删除审计信息
    :return: 删除结果
    """
    try:
        result = await TicketService.delete_ticket(query_db, ticket_id, current_user)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/summary", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))]
)
async def get_ticket_summary(
    request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)
):
    """获取轻量工单概览，不读取消息、快照、相似工单和提示词。"""
    try:
        result = await TicketReadService.get_summary_async(query_db, ticket_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/edit-detail", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))]
)
async def get_ticket_edit_detail(
    request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)
):
    """获取工单编辑回填数据，仅包含编辑表单字段，不读取消息、快照、相似工单和提示词。"""
    try:
        result = await TicketReadService.get_edit_detail_async(query_db, ticket_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/attachments", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))]
)
async def get_ticket_attachments(
    request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)
):
    """
    获取工单附件元信息列表（来自多维表格附件字段，只含 fileToken/name/size/type）。

    前端拿到 fileToken 后调用 /{ticket_id}/attachments/{file_token}/url 换取临时下载链接。
    """
    try:
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return ResponseUtil.failure(msg="工单不存在")
        attachments = TicketAttachmentUrlService.collect_ticket_extra_attachments(ticket.extra_data)
        return ResponseUtil.success(data={"ticketId": ticket_id, "attachments": attachments})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/attachments/{file_token}/url",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))],
)
async def get_ticket_attachment_url(
    request: Request,
    ticket_id: int,
    file_token: str,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按附件 fileToken 换取飞书临时下载链接，302 跳转。

    临时链接约 24 小时有效，由服务端实时换取并做短 TTL 缓存；前端可直接用于 <img>/下载。
    """
    del ticket_id  # fileToken 全局唯一，ticket_id 仅用于路由鉴权归属
    try:
        config = await TicketAttachmentUrlService.resolve_bitable_runtime_async(query_db)
        tmp_url = await TicketAttachmentUrlService.get_tmp_download_url_async(
            config=config,
            file_token=file_token,
        )
        if not tmp_url:
            return ResponseUtil.failure(msg="附件临时链接获取失败，请稍后重试")
        return RedirectResponse(url=tmp_url, status_code=302)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/sg-attachments/{index}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))],
)
async def get_ticket_sg_attachment(
    request: Request,
    ticket_id: int,
    index: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查看 SG（OTRS）拉取附件：mediaKey 形态流式代理回源字节，url 形态 302 跳转直链。

    实现过程：按 index 取 extra_data.sg_otrs_attachments.attachments 条目——
    - mediaKey（飞书 im 文件）：feishuAuth 凭证 + get_uploaded_file_async 取字节，
      以 Response 输出（im 文件无临时链接，不能 302）；
    - url（匿名直连）：302 跳转。
    """
    try:
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return ResponseUtil.failure(msg="工单不存在")
        groups = TicketAttachmentUrlService.collect_ticket_extra_attachments(ticket.extra_data)
        sg_items = groups.get("sg_otrs_attachments") or []
        if index < 0 or index >= len(sg_items):
            return ResponseUtil.failure(msg="附件不存在或已变更，请刷新后重试")
        item = sg_items[index]
        media_key = str(item.get("mediaKey") or "").strip()
        if media_key:
            # feishuAuth 凭证（嵌套段 + 总配置平铺，resolve_feishu_auth 只读平铺键）
            from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
            from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

            sync_config = await run_in_threadpool(TicketSyncConfigService.load_sync_config_sync, query_db)
            feishu_auth_config = {**dict(sync_config.get("feishuAuth") or {}), **dict(sync_config or {})}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(feishu_auth_config)
            if not app_id or not app_secret:
                return ResponseUtil.failure(msg="飞书凭证未配置，附件暂不可查看")
            content, content_type = await TicketCommentMediaUrlService.get_uploaded_file_async(
                app_id=app_id, app_secret=app_secret, file_key=media_key
            )
            if content is None:
                return ResponseUtil.failure(msg="附件读取失败，请稍后重试")
            filename = str(item.get("name") or "attachment")
            headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
            return Response(content=content, media_type=content_type or "application/octet-stream", headers=headers)
        direct_url = str(item.get("url") or "").strip()
        if direct_url:
            return RedirectResponse(url=direct_url, status_code=302)
        return ResponseUtil.failure(msg="附件形态不支持查看")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/similar-tickets", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))]
)
async def get_ticket_similar_tickets(
    request: Request,
    ticket_id: int,
    query: TicketSimilarQueryModel = Depends(TicketSimilarQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """获取相似工单摘要，limit 默认 5、最大 100。"""
    try:
        result = await TicketReadService.get_similar_tickets_async(query_db, ticket_id, query.limit)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/similarity-case/status",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:case"))],
)
async def update_ticket_similarity_case_status(
    request: Request,
    ticket_id: int,
    payload: TicketSimilarityCaseStatusModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """更新相似处理案例状态并记录人工确认。"""
    try:
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return ResponseUtil.failure(msg="工单不存在")
        operator_name = current_user.user.user_name if current_user and current_user.user else "system"
        case = await TicketSimilarityCaseService.update_status_with_event_async(
            query_db,
            ticket,
            payload.status,
            operator_name,
            current_user.user.user_id if current_user and current_user.user else None,
            payload.remark or "",
        )
        await query_db.commit()
        if case.case_status in {"draft", "verified"}:
            TicketSimilarityCaseService.enqueue_index_for_ticket(ticket.ticket_id, case.case_status)
        # 案例状态变化会改变 case 相似结果，失效该工单的相似结果缓存
        TicketSimilarResultCacheService.invalidate_ticket(ticket.ticket_id)
        return ResponseUtil.success(
            data={"ticketId": str(ticket_id), "caseStatus": case.case_status}, msg="案例状态更新成功"
        )
    except Exception as exc:
        await query_db.rollback()
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@ticketCrudController.post(
    "/{ticket_id:int}/suggested-reply", dependencies=[Depends(CheckUserInterfaceAuth("ticket:similarity:case"))]
)
async def generate_ticket_suggested_reply(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    基于已验证案例生成建议回复草稿。

    权限沿用 ticket:similarity:case（建议回复是相似案例能力的消费端）。
    服务层返回 success=False 时按业务错误 400 返回 errorCode/errorMessage；
    全程无自动发送，前端弹窗展示后人工审核插入回复编辑器。
    """
    try:
        operator_name = current_user.user.user_name if current_user and current_user.user else "system"
        result = await TicketSuggestedReplyService.generate_reply_async(query_db, ticket_id, operator_name)
        if not result.get("success"):
            return ResponseUtil.failure(
                msg=str(result.get("errorMessage") or "生成失败"), data={"errorCode": result.get("errorCode")}
            )
        data = TicketSuggestedReplyModel(
            success=True,
            reply_text=str(result.get("replyText") or ""),
            references=[TicketSuggestedReplyReferenceModel(**ref) for ref in result.get("references") or []],
            provider_code=str(result.get("providerCode") or ""),
            model_name=str(result.get("modelName") or ""),
            token_usage=result.get("tokenUsage") or {},
        )
        # by_alias 输出 camelCase 键，统一走 Pydantic 模型校验与序列化边界
        return ResponseUtil.success(msg="生成成功", data=data.model_dump(by_alias=True))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@ticketCrudController.get(
    "/{ticket_id:int}/messages/page", dependencies=[Depends(CheckUserInterfaceAuth("ticket:message:list"))]
)
async def get_ticket_messages_page(
    request: Request,
    ticket_id: int,
    query: TicketMessagesPageQueryModel = Depends(TicketMessagesPageQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """按需获取最近工单消息，limit 默认 20、最大 100；支持按类型过滤（messageTypes）与向前翻页（beforeId）。"""
    try:
        # 类型白名单与游标由查询模型归一化：message_types 逗号串转列表，before_id 保持字符串主键形态
        message_types = (
            [item for item in str(query.message_types or "").split(",") if item] or None
        )
        before_id = int(query.before_id) if query.before_id else None
        result = await TicketReadService.get_messages_page_async(
            query_db, ticket_id, query.limit, message_types=message_types, before_id=before_id
        )
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/snapshots/page", dependencies=[Depends(CheckUserInterfaceAuth("ticket:message:list"))]
)
async def get_ticket_snapshots_page(
    request: Request,
    ticket_id: int,
    query: TicketSnapshotsPageQueryModel = Depends(TicketSnapshotsPageQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """按需获取最近工单 ACR 快照，limit 默认 10、最大 100。"""
    try:
        result = await TicketReadService.get_snapshots_page_async(query_db, ticket_id, query.limit)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get("/{ticket_id:int}", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:query"))])
async def get_ticket_detail(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    sync_db: Session = Depends(get_db),
):
    """
    获取工单详情接口。
    主链路走异步会话；协同消息、快照和相似推荐 bundle 依赖未迁移的同步域，经线程池执行。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 异步数据库会话
    :param sync_db: 同步数据库会话
    :return: 工单详情
    """
    try:
        result = await TicketService.get_ticket_detail_services(query_db, ticket_id)
        if not result:
            return ResponseUtil.failure(msg="工单不存在")
        bundle = await run_in_threadpool(TicketService.get_ticket_messages_bundle_sync, sync_db, ticket_id)
        result["messages"] = bundle.get("messages") or []
        result["snapshots"] = bundle.get("snapshots") or []
        result["latestSnapshot"] = bundle.get("latestSnapshot")
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/assign", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:assign"))]
)
@log_decorator(title="工单指派", business_type=2)
async def assign_ticket(
    request: Request,
    ticket_id: int,
    assign_object: TicketAssignModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    指派工单接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param assign_object: 目标处理人ID、名称和指派原因
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入指派人
    :return: 指派结果
    """
    try:
        result = await TicketService.assign_ticket(query_db, ticket_id, assign_object, current_user)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/status", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:status"))]
)
@log_decorator(title="工单状态流转", business_type=2)
async def change_ticket_status(
    request: Request,
    ticket_id: int,
    status_object: TicketStatusChangeModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    工单状态流转接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param status_object: 目标状态、流转说明、根因、解决方案和是否真实问题
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入操作人
    :return: 状态流转结果
    """
    try:
        result = await run_in_threadpool(
            TicketService.change_ticket_status, query_db, ticket_id, status_object, current_user
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/comments/image", dependencies=[Depends(CheckUserInterfaceAuth("ticket:comment:add"))]
)
async def upload_ticket_comment_image(
    request: Request,
    file: UploadFile = File(...),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    上传评论图片接口（评论输入区选择/粘贴/拖拽共用，即时转传飞书换 image_key）。

    说明：本系统不落地图片文件，图片二进制校验类型与大小后直接上传飞书
    im/v1/images（image_type=message），返回 image_key 由前端随评论发布一并提交；
    服务方法为原生异步（httpx.AsyncClient），事件循环内直接 await 不阻塞。
    注意：静态路由必须声明在 /{ticket_id:int} 参数路由之前，避免被参数路由捕获。

    :param request: 请求对象
    :param file: 图片文件（jpg/png/webp/bmp/gif，单图不超过 10MB）
    :param query_db: 异步数据库会话（读取同步配置中的飞书应用凭证）
    :return: {"imageKey": "img_v3_..."}
    """
    del request
    try:
        image_bytes = await file.read()
        result = await TicketCommentImageService.upload_image_for_comment_async(
            query_db,
            image_bytes=image_bytes,
            filename=str(file.filename or ""),
            content_type=str(file.content_type or ""),
        )
        return ResponseUtil.success(data=result, msg="上传成功")
    except ValueError as e:
        # 类型/大小等校验失败：消息可直接展示给用户
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/comments/file", dependencies=[Depends(CheckUserInterfaceAuth("ticket:comment:add"))]
)
async def upload_ticket_comment_file(
    request: Request,
    file: UploadFile = File(...),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    上传评论文件接口（评论输入区选择文件后调用，即时转传飞书换 file_key）。

    说明：本系统不落地文件，文件二进制校验名称与大小后直接上传飞书
    im/v1/files（file_type 按扩展名映射 pdf/doc/xls/ppt/mp4/opus，其余统一
    stream），返回 file_key 与原始文件名由前端随评论发布一并提交；
    服务方法为原生异步（httpx.AsyncClient），事件循环内直接 await 不阻塞。
    注意：静态路由必须声明在 /{ticket_id:int} 参数路由之前，避免被参数路由捕获。

    :param request: 请求对象
    :param file: 任意类型文件（单文件不超过 30MB，名称不能为空）
    :param query_db: 异步数据库会话（读取同步配置中的飞书应用凭证）
    :return: {"fileKey": "file_v3_...", "fileName": "report.pdf", "fileType": "pdf"}
    """
    del request
    try:
        file_bytes = await file.read()
        result = await TicketCommentFileService.upload_file_for_comment_async(
            query_db,
            file_bytes=file_bytes,
            filename=str(file.filename or ""),
            content_type=str(file.content_type or ""),
        )
        return ResponseUtil.success(data=result, msg="上传成功")
    except ValueError as e:
        # 名称/大小等校验失败：消息可直接展示给用户
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/comments", dependencies=[Depends(CheckUserInterfaceAuth("ticket:comment:add"))]
)
async def add_ticket_comment(
    request: Request,
    ticket_id: int,
    comment_object: TicketCommentCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增工单评论接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param comment_object: 评论内容和是否内部评论
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入评论人
    :return: 评论结果
    """
    try:
        result = await TicketService.add_comment_async(query_db, ticket_id, comment_object, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/comments", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:timeline"))]
)
async def list_ticket_comments(request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """
    查询工单评论列表接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :return: 工单评论列表
    """
    try:
        result = await TicketService.list_comment_services(query_db, ticket_id)
        return ResponseUtil.success(data=result) if result is not None else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/comments/{comment_id:int}/media/url",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:timeline"))],
)
async def get_comment_media_url(
    request: Request,
    comment_id: int,
    request_media_index: int | None = Query(default=None, alias="mediaIndex", ge=0),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    按评论获取群消息媒体（图片/文件）内容，服务端代理流式下发。

    懒加载设计：评论列表接口只返回 attachments.message_type/media_content 元信息，
    前端渲染评论列表时 <img src>/下载 href 才指向本接口（浏览器按需触发），
    后端实时外呼飞书 im/v1/messages/{id}/resources/{key} 取媒体二进制返回
    （该接口直接 200 返回文件内容，非临时链接），并做 30 分钟进程内缓存，
    避免打开详情页就并发外呼飞书与重复下载。
    :param request: 请求对象
    :param comment_id: 评论ID
    :param query_db: 数据库会话
    :return: 媒体二进制响应（按飞书返回的 content-type 透传）
    """
    del request
    try:
        comment = await TicketDao.get_comment_by_id_async(query_db, comment_id)
        if not comment:
            return ResponseUtil.failure(msg="评论不存在")
        attachments = comment.attachments if isinstance(comment.attachments, dict) else {}
        message_id = str(attachments.get("message_id") or "").strip()
        message_type = str(attachments.get("message_type") or "").strip()
        media_content = attachments.get("media_content")
        # post 富文本消息可内嵌多个媒体，前端按 postMediaIndex 选择取第几个；
        # 独立媒体消息（image/file）仍走单媒体解析
        media_index = request_media_index if request_media_index is not None else 0
        post_queries = TicketCommentMediaUrlService.build_post_media_queries(media_content)
        if post_queries:
            if media_index < 0 or media_index >= len(post_queries):
                return ResponseUtil.failure(msg=f"媒体序号超范围（共 {len(post_queries)} 个）")
            content_key, resource_type = post_queries[media_index]
        else:
            resource_query = TicketCommentMediaUrlService.build_resource_query(message_type, media_content)
            if not message_id or not resource_query:
                return ResponseUtil.failure(msg="该评论不包含可展示的群消息媒体")
            content_key, resource_type = resource_query
        app_id, app_secret = await TicketCommentMediaUrlService.resolve_message_auth_async(query_db)
        # 本地评论自传媒体分支的文件名还原：attachments.comment_images/comment_files
        # 由发布链路归一化（image_key/file_key + 文件名），post_media 按序与之一一对应，
        # 下载响应头按持久化文件名还原（图片无关紧要，文件名是文件的信息本体）
        media_file_name = ""
        if post_queries and not message_id:
            post_media = TicketCommentMediaUrlService.parse_media_content(media_content).get("post_media")
            if isinstance(post_media, list) and 0 <= media_index < len(post_media) and isinstance(
                post_media[media_index], dict
            ):
                media_item = post_media[media_index]
                image_key = str(media_item.get("image_key") or "").strip()
                file_key = str(media_item.get("file_key") or "").strip()
                if image_key:
                    # 本地评论自传图分支：评论由 web 发布、图片经本应用 im/v1/images 上传，
                    # attachments 只存 image_key 无承载消息 message_id，走
                    # GET /im/v1/images/{image_key} 直连下载（入站群消息图片必有 message_id，走 resources 路径）
                    media_file_name = f"comment_image_{comment_id}.png"
                    for item in attachments.get("comment_images") or []:
                        if isinstance(item, dict) and str(item.get("image_key") or "") == image_key:
                            media_file_name = str(item.get("file_name") or "").strip() or media_file_name
                            break
                    content, content_type = await TicketCommentMediaUrlService.get_uploaded_image_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        image_key=image_key,
                    )
                elif file_key:
                    # 本地评论自传文件分支：文件经 im/v1/files 上传，走
                    # GET /im/v1/files/{file_key} 直连下载，文件名由 comment_files 还原
                    media_file_name = f"comment_file_{comment_id}"
                    for item in attachments.get("comment_files") or []:
                        if isinstance(item, dict) and str(item.get("file_key") or "") == file_key:
                            media_file_name = str(item.get("file_name") or "").strip() or media_file_name
                            break
                    content, content_type = await TicketCommentMediaUrlService.get_uploaded_file_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        file_key=file_key,
                    )
                else:
                    content, content_type = None, "post_media 项缺少内容键"
            else:
                content, content_type = None, "媒体序号解析失败"
        else:
            content, content_type = await TicketCommentMediaUrlService.get_media_content_async(
                app_id=app_id,
                app_secret=app_secret,
                message_id=message_id,
                content_key=content_key,
                resource_type=resource_type,
            )
        if content is None:
            return ResponseUtil.failure(msg=f"媒体获取失败（{content_type}）")
        # 透传媒体二进制；文件类媒体附带下载头，图片类由 <img> 直接渲染；
        # 本地自传媒体按持久化的原始文件名还原（入站媒体保持既有编号命名）
        headers = {"Cache-Control": "private, max-age=1800"}
        if resource_type != "image":
            if post_queries and not message_id and media_file_name:
                filename = media_file_name
            else:
                filename = f"comment_media_{comment_id}.{resource_type}"
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(filename)}"
        return Response(content=content, media_type=content_type, headers=headers)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/events",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:event:add"))],
)
async def add_ticket_event(
    request: Request,
    ticket_id: int,
    event_object: TicketEventCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增工单事件接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param event_object: 事件类型、说明和结构化事件数据，用于排查过程、日志分析、复现、修复和验证记录
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入操作人
    :return: 事件记录结果
    """
    try:
        result = await TicketService.add_event(query_db, ticket_id, event_object, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/timeline", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:timeline"))]
)
async def get_ticket_timeline(request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单时间线接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :return: 状态历史、指派历史、事件和 RCA
    """
    try:
        result = await TicketService.get_timeline_services(query_db, ticket_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.put(
    "/{ticket_id:int}/rca",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:rca:edit"))],
)
async def upsert_ticket_rca(
    request: Request,
    ticket_id: int,
    rca_object: TicketRcaModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单 RCA 接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param rca_object: 现象、影响范围、复现步骤、排查过程、根因、修复方案、验证方式和预防方案
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入创建人
    :return: RCA 保存结果
    """
    try:
        result = await TicketService.upsert_rca_async(query_db, ticket_id, rca_object, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/{ticket_id:int}/messages", dependencies=[Depends(CheckUserInterfaceAuth("ticket:message:list"))]
)
async def get_ticket_messages(request: Request, ticket_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单协同消息接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :return: 工单消息流、ACR快照和相似工单推荐
    """
    try:
        result = await TicketService.get_messages_services_async(query_db, ticket_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="工单不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/messages", dependencies=[Depends(CheckUserInterfaceAuth("ticket:message:add"))]
)
async def add_ticket_message(
    request: Request,
    ticket_id: int,
    message_object: TicketMessageCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增工单协同消息接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param message_object: 角色、消息类型、内容、附件和是否立即发起 AI 追问
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入消息创建人
    :return: 消息保存结果及可选 AI 任务结果
    """
    try:
        result = await TicketService.add_message_async(query_db, ticket_id, message_object, current_user)
        if result.is_success:
            return ResponseUtil.success(data=result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/snapshots", dependencies=[Depends(CheckUserInterfaceAuth("ticket:snapshot:add"))]
)
async def add_ticket_snapshot(
    request: Request,
    ticket_id: int,
    snapshot_object: TicketSnapshotModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增工单 ACR 快照接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param snapshot_object: 摘要、根因、解决方案、预防、风险和负责人
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入快照创建人
    :return: 快照保存结果
    """
    try:
        result = await TicketService.create_snapshot(query_db, ticket_id, snapshot_object, current_user)
        if result.is_success:
            return ResponseUtil.success(data=result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.post(
    "/{ticket_id:int}/knowledge/extract",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:knowledge:add"))],
)
async def extract_ticket_knowledge(
    request: Request,
    ticket_id: int,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    从工单自动生成知识库案例接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入知识库创建人
    :return: 知识库案例生成结果
    """
    try:
        result = await run_in_threadpool(TicketService.create_knowledge_from_ticket, query_db, ticket_id, current_user)
        if result.is_success:
            await run_in_threadpool(query_db.commit)
            return ResponseUtil.success(data=result, msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        await run_in_threadpool(query_db.rollback)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get(
    "/users/options",
    dependencies=[Depends(CheckUserInterfaceAuth(["ticket:ticket:assign", "ticket:workflow:edit"], False))],
)
async def get_ticket_user_options(
    request: Request,
    query: TicketUserOptionQueryModel = Depends(TicketUserOptionQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单指派用户选择器选项接口。
    :param request: 请求对象
    :param query: 用户名、昵称或手机号关键字，以及返回数量限制
    :param query_db: 数据库会话
    :return: 可指派用户选项
    """
    try:
        return ResponseUtil.success(
            data=await TicketService.get_user_options_services(query_db, query.keyword, query.limit)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get("/projects/options", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:list"))])
async def get_ticket_project_options(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单可选测试项目列表接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 项目选项列表
    """
    try:
        return ResponseUtil.success(data=await TicketService.get_project_options_services(query_db))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketCrudController.get("/modules/options", dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:list"))])
async def get_ticket_module_options(
    request: Request,
    projectId: int | None = None,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单可选测试模块列表接口。
    :param request: 请求对象
    :param project_id: 项目ID；传入后仅返回当前项目下的模块
    :param query_db: 数据库会话
    :return: 模块选项列表，包含模块ID、名称和模块业务码
    """
    try:
        return ResponseUtil.success(
            data=await TicketService.get_module_options_services(query_db, projectId)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


# === 工单导出 ===
@ticketCrudController.post(
    "/export",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:ticket:export"))],
)
async def export_ticket_list(
    request: Request,
    export_request: TicketExportRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    导出工单列表接口。
    如果复选框有选择则导出选择的工单，没有选择则按照筛选条件导出。
    导出的列可手动选择，默认全部列，列名与Web页面列名一致。
    :param request: 请求对象
    :param export_request: 工单导出范围、筛选条件和列配置
    :param query_db: 数据库会话
    :return: 工单 Excel 文件流
    """
    try:
        content = await run_in_threadpool(
            TicketExportService.export_tickets,
            query_db,
            export_request,
        )
        from datetime import datetime

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"工单列表导出_{timestamp}.xlsx"
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                "download-filename": quote(filename),
            },
        )
    except ValueError as e:
        logger.warning(f"工单导出参数错误: {e}")
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
