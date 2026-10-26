from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from config.get_db import get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.data_scope import GetDataScope
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.common_vo import DataScopeExpr
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from module_hrm.entity.do.web_case_do import HrmWebCase
from module_hrm.entity.vo.web_case_vo import (
    AddWebCaseModel,
    WebCaseDetailModel,
    WebCasePageQueryModel,
    WebCaseRunCancelRequestModel,
    WebCaseRunContinueRequestModel,
    WebCaseRunRecordPageQueryModel,
    WebCaseRunRequestModel,
    WebCaseRunStopRequestModel,
    WebRecordingApplyRequestModel,
    WebRecordingCancelRequestModel,
    WebRecordingContinueRequestModel,
    WebRecordingCreateCredentialRequestModel,
    WebRecordingReplayRequestModel,
    WebRecordingSaveCaseRequestModel,
    WebRecordingSessionPageQueryModel,
    WebRecordingStartRequestModel,
    WebRecordingStepDeleteRequestModel,
    WebRecordingStopRequestModel,
    WebLocatorProbeRequestModel,
)
from module_hrm.service.web_case_service import WebCaseService
from module_hrm.service.web_locator_probe_service import WebLocatorProbeService
from utils.log_util import logger
from utils.page_util import PageResponseModel
from utils.response_util import ResponseUtil

webCaseController = APIRouter(
    prefix="/hrm/web-case",
    dependencies=[Depends(LoginService.get_current_user)],
)

PERSIST_CONTEXT_PERMISSION = "hrm:webCase:persistContext"


def _has_persist_context_permission(current_user: CurrentUserModel) -> bool:
    """判断当前用户是否允许使用保留浏览器状态能力。"""
    user = getattr(current_user, "user", None)
    if user is not None and getattr(user, "admin", False):
        return True
    permissions = set(current_user.permissions or [])
    return (
        PERSIST_CONTEXT_PERMISSION in permissions
        or "*:*:*" in permissions
        or "admin" in permissions
    )


@webCaseController.get(
    "/list",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:list"))],
)
async def get_web_case_list(
    request: Request,
    page_query: WebCasePageQueryModel = Depends(WebCasePageQueryModel.as_query),
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
    data_scope_sql: DataScopeExpr = Depends(GetDataScope(HrmWebCase, user_alias="manager")),
):
    try:
        page_query.manager = current_user.user.user_id
        page_result = WebCaseService.get_web_case_list_services(query_db, page_query, data_scope_sql)
        return ResponseUtil.success(model_content=page_result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/{web_case_id}",
    response_model=WebCaseDetailModel,
    dependencies=[Depends(CheckUserInterfaceAuth(["hrm:webCase:detail", "hrm:webCase:edit"], False))],
)
async def get_web_case_detail(
    request: Request,
    web_case_id: int,
    query_db: Session = Depends(get_db),
):
    try:
        detail = WebCaseService.web_case_detail_services(query_db, web_case_id)
        if detail is None:
            return ResponseUtil.failure(msg="Web用例不存在")
        return ResponseUtil.success(data=detail.model_dump(by_alias=True))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post("", dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:add"))])
@log_decorator(title="Web用例管理", business_type=1)
async def add_web_case(
    request: Request,
    add_case: AddWebCaseModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        add_case.manager = current_user.user.user_id
        add_case.dept_id = current_user.user.dept_id
        add_case.create_by = current_user.user.user_name
        add_case.update_by = current_user.user.user_name
        result = WebCaseService.add_web_case_services(query_db, add_case)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.put("", dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))])
@log_decorator(title="Web用例管理", business_type=2)
async def edit_web_case(
    request: Request,
    edit_case: WebCaseDetailModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        edit_case.manager = current_user.user.user_id
        edit_case.dept_id = current_user.user.dept_id
        edit_case.update_by = current_user.user.user_name
        edit_case.update_time = datetime.now()
        result = WebCaseService.edit_web_case_services(query_db, edit_case)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.delete(
    "/{web_case_ids}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:remove"))],
)
@log_decorator(title="Web用例管理", business_type=3)
async def delete_web_case(
    request: Request,
    web_case_ids: str,
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.delete_web_case_services(query_db, web_case_ids)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


'''旧 Runtime Profile 与 Browser Session CRUD 路由已移除，认证状态统一通过 /system/credentials 管理。'''
"""
async def list_runtime_profile(
    request: Request,
    page_query: WebRuntimeProfilePageQueryModel = Depends(WebRuntimeProfilePageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.list_runtime_profile_services(query_db, page_query)
        return ResponseUtil.success(data=[item.model_dump(mode="json", by_alias=True) for item in result])
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/runtime-profile",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web运行配置新增", business_type=1)
async def add_runtime_profile(
    request: Request,
    profile_model: WebRuntimeProfileSaveModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.save_runtime_profile_services(
            query_db,
            profile_model,
            user_name=current_user.user.user_name,
            require_existing=False,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.put(
    "/runtime-profile",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web运行配置更新", business_type=2)
async def update_runtime_profile(
    request: Request,
    profile_model: WebRuntimeProfileSaveModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.save_runtime_profile_services(
            query_db,
            profile_model,
            user_name=current_user.user.user_name,
            require_existing=True,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.delete(
    "/runtime-profile/{profile_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web运行配置删除", business_type=3)
async def delete_runtime_profile(
    request: Request,
    profile_id: str,
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.delete_runtime_profile_services(query_db, profile_id)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/browser-session/list",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:list"))],
)
async def list_browser_session(
    request: Request,
    page_query: WebBrowserSessionPageQueryModel = Depends(WebBrowserSessionPageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.list_browser_session_services(query_db, page_query)
        return ResponseUtil.success(data=[item.model_dump(mode="json", by_alias=True) for item in result])
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/browser-session",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web浏览器Session新增", business_type=1)
async def add_browser_session(
    request: Request,
    session_model: WebBrowserSessionSaveModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.save_browser_session_services(
            query_db,
            session_model,
            user_name=current_user.user.user_name,
            require_existing=False,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.put(
    "/browser-session",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web浏览器Session更新", business_type=2)
async def update_browser_session(
    request: Request,
    session_model: WebBrowserSessionSaveModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.save_browser_session_services(
            query_db,
            session_model,
            user_name=current_user.user.user_name,
            require_existing=True,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.delete(
    "/browser-session/{session_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="Web浏览器Session删除", business_type=3)
async def delete_browser_session(
    request: Request,
    session_id: str,
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.delete_browser_session_services(query_db, session_id)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


"""

@webCaseController.post(
    "/run",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:run"))],
)
@log_decorator(title="Web用例执行", business_type=0)
async def run_web_case(
    request: Request,
    run_request: WebCaseRunRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        if run_request.persist_context_enabled and not _has_persist_context_permission(current_user):
            return ResponseUtil.failure(msg="当前账号无权使用“保留浏览器状态”功能")
        result = await WebCaseService.run_web_case_services(
            query_db,
            run_request,
            manager=current_user.user.user_id,
            dept_id=current_user.user.dept_id,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/run/continue",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:run"))],
)
@log_decorator(title="Web用例继续执行", business_type=0)
async def continue_run_web_case(
    request: Request,
    continue_request: WebCaseRunContinueRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.continue_web_case_services(query_db, continue_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/run/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:run"))],
)
@log_decorator(title="Web用例停止执行", business_type=0)
async def stop_run_web_case(
    request: Request,
    stop_request: WebCaseRunStopRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.stop_web_case_services(query_db, stop_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/run/cancel",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:run"))],
)
@log_decorator(title="Web用例取消准备态", business_type=0)
async def cancel_run_web_case(
    request: Request,
    cancel_request: WebCaseRunCancelRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.cancel_web_case_services(query_db, cancel_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/run/list",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:history"))],
)
async def list_run_record(
    request: Request,
    page_query: WebCaseRunRecordPageQueryModel = Depends(WebCaseRunRecordPageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.list_run_record_services(query_db, page_query)
        return ResponseUtil.success(model_content=result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/run/{web_case_run_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:history"))],
)
async def get_run_record_detail(
    request: Request,
    web_case_run_id: int,
    query_db: Session = Depends(get_db),
):
    try:
        detail = WebCaseService.run_record_detail_services(query_db, web_case_run_id)
        if detail is None:
            return ResponseUtil.failure(msg="执行记录不存在")
        return ResponseUtil.success(data=detail.model_dump(mode="json", by_alias=True))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.delete(
    "/run/{web_case_run_ids}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:remove"))],
)
@log_decorator(title="Web执行记录删除", business_type=3)
async def delete_run_record(
    request: Request,
    web_case_run_ids: str,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.delete_run_record_services(query_db, web_case_run_ids)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/start",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="Web录制启动", business_type=0)
async def start_recording(
    request: Request,
    start_request: WebRecordingStartRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        if start_request.persist_context_enabled and not _has_persist_context_permission(current_user):
            return ResponseUtil.failure(msg="当前账号无权使用“保留浏览器状态”功能")
        result = await WebCaseService.start_recording_services(
            query_db,
            start_request,
            manager=current_user.user.user_id,
            dept_id=current_user.user.dept_id,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/continue",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="Web录制继续", business_type=0)
async def continue_recording(
    request: Request,
    continue_request: WebRecordingContinueRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.continue_recording_services(query_db, continue_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/cancel",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="Web录制取消准备态", business_type=0)
async def cancel_recording(
    request: Request,
    cancel_request: WebRecordingCancelRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.cancel_recording_services(query_db, cancel_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="Web录制停止", business_type=0)
async def stop_recording(
    request: Request,
    stop_request: WebRecordingStopRequestModel,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.stop_recording_services(query_db, stop_request)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post("/recording/{recording_id}/credential", dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))])
@log_decorator(title="录制状态保存统一凭证", business_type=1)
async def create_credential_from_recording(request: Request, recording_id: int, data: WebRecordingCreateCredentialRequestModel, query_db: Session = Depends(get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """将手工登录后的录制最终状态保存为统一浏览器凭证。"""
    result = await WebCaseService.create_credential_from_recording_services(query_db, recording_id, data.credential_name, data.binding_name or data.credential_name, data.target_url or "", data.sharing_mode, current_user)
    return ResponseUtil.success(msg=result.message, data=result.result) if result.is_success else ResponseUtil.failure(msg=result.message)


@webCaseController.post(
    "/recording/{recording_id}/credential/{binding_id}/writeback",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="录制状态回写凭证", business_type=2)
async def writeback_recording_state(
    request: Request,
    recording_id: int,
    binding_id: str,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """将录制最终浏览器状态回写到指定 Web 凭证绑定（要求绑定开启允许回写）。"""
    result = await WebCaseService.writeback_recording_state_services(
        query_db,
        recording_id,
        binding_id,
        current_user,
    )
    return (
        ResponseUtil.success(msg=result.message, data=result.result)
        if result.is_success
        else ResponseUtil.failure(msg=result.message)
    )


@webCaseController.delete(
    "/recording/{recording_ids}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:remove"))],
)
@log_decorator(title="Web录制记录删除", business_type=3)
async def delete_recording(
    request: Request,
    recording_ids: str,
    query_db: Session = Depends(get_db),
):
    try:
        result = await WebCaseService.delete_recording_services(query_db, recording_ids)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/recording/list",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
async def list_recording(
    request: Request,
    page_query: WebRecordingSessionPageQueryModel = Depends(WebRecordingSessionPageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        result = WebCaseService.list_recording_services(query_db, page_query)
        # is_page=true 返回分页对象；is_page=false 时 DAO 直接返回模型列表，
        # 与 Agent 列表接口的分支模式一致，不能把 list 传给 model_content。
        if page_query.is_page:
            return ResponseUtil.success(model_content=result)
        return ResponseUtil.success(data=result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.get(
    "/recording/{recording_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
async def get_recording_detail(
    request: Request,
    recording_id: int,
    query_db: Session = Depends(get_db),
):
    try:
        detail = WebCaseService.recording_detail_services(query_db, recording_id)
        if detail is None:
            return ResponseUtil.failure(msg="录制会话不存在")
        return ResponseUtil.success(data=detail.model_dump(by_alias=True))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/event/delete",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:record"))],
)
@log_decorator(title="Web录制步骤删除", business_type=3)
async def delete_recording_step(
    request: Request,
    delete_request: WebRecordingStepDeleteRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """删除单条 Web 录制步骤，对应录制事件会同步从存储中移除。"""
    try:
        result = WebCaseService.delete_recording_step_services(
            query_db,
            delete_request,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/replay",
    dependencies=[Depends(CheckUserInterfaceAuth(["hrm:webCase:run", "hrm:webCase:record"], False))],
)
@log_decorator(title="录制回放", business_type=0)
async def replay_recording(
    request: Request,
    replay_request: WebRecordingReplayRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = await WebCaseService.replay_recording_services(
            query_db,
            replay_request,
            manager=current_user.user.user_id,
            dept_id=current_user.user.dept_id,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/apply",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:edit"))],
)
@log_decorator(title="录制应用到Web用例", business_type=2)
async def apply_recording(
    request: Request,
    apply_request: WebRecordingApplyRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.apply_recording_to_case_services(
            query_db,
            apply_request,
            manager=current_user.user.user_id,
            dept_id=current_user.user.dept_id,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/recording/save-as-case",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:add"))],
)
@log_decorator(title="录制保存为Web用例", business_type=1)
async def save_recording_as_case(
    request: Request,
    save_request: WebRecordingSaveCaseRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        result = WebCaseService.save_recording_as_case_services(
            query_db,
            save_request,
            manager=current_user.user.user_id,
            dept_id=current_user.user.dept_id,
            user_name=current_user.user.user_name,
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message, data=result.result)
        return ResponseUtil.failure(msg=result.message, data=result.result)
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))


@webCaseController.post(
    "/locator-probe",
    dependencies=[Depends(CheckUserInterfaceAuth("hrm:webCase:locatorProbe"))],
)
@log_decorator(title="Web定位器探针", business_type=0)
async def locator_probe(
    request: Request,
    probe_request: WebLocatorProbeRequestModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """定位器探针：把编辑器生成器里的选择器下发 Agent 实测命中并返回摘要。

    只读动作（解析选择器统计命中数），不下发步骤、不写库；审计走 log_decorator。
    探针是编辑器交互动作，前端长超时等待；Agent 离线/超时/解析失败都在响应里
    给明确原因，不静默。
    """
    try:
        result = await WebLocatorProbeService.probe(
            query_db,
            probe_request,
            user_name=current_user.user.user_name,
        )
        return ResponseUtil.success(msg="探针完成", data=result.model_dump(by_alias=True))
    except ValueError as exc:
        # 参数/Agent 可用性问题：明确失败原因（探针接口不静默吞错）
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=str(exc))
