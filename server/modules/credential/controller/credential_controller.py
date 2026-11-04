from fastapi import APIRouter, Depends, Request
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.credential.entity.vo.credential_vo import (
    CredentialBindingOptionQueryModel,
    CredentialBindingPageQueryModel,
    CredentialBindingSaveModel,
    CredentialFlowTestModel,
    CredentialOperationLogQueryModel,
    CredentialPageQueryModel,
    CredentialRefreshRequestModel,
    CredentialSaveModel,
    CredentialUpdateModel,
    CredentialWritebackModel,
)
from modules.credential.service.credential_alert_service import CredentialAlertService
from modules.credential.service.credential_audit_service import CredentialAuditService
from modules.credential.service.credential_binding_service import CredentialBindingService
from modules.credential.service.credential_browser_refresh_service import CredentialBrowserRefreshService
from modules.credential.service.credential_login_chain_service import CredentialLoginChainService
from modules.credential.service.credential_refresh_service import CredentialRefreshService
from modules.credential.service.credential_service import CredentialService
from modules.credential.service.credential_writeback_service import CredentialWritebackService
from utils.page_util import PageResponseModel
from utils.response_util import ResponseUtil

credentialController = APIRouter(prefix="/system/credentials", dependencies=[Depends(LoginService.get_current_user)])


@credentialController.get("/operation-logs", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:query"))])
async def list_credential_operation_logs(request: Request, query: CredentialOperationLogQueryModel = Depends(CredentialOperationLogQueryModel.as_query), query_db: AsyncSession = Depends(async_get_db)):
    """查询凭证操作审计摘要。"""
    return ResponseUtil.success(data=await CredentialAuditService.list_operation_logs(query_db, query.credential_id, query.limit))


@credentialController.get("/leases", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:query"))])
async def list_credential_leases(request: Request, query: CredentialOperationLogQueryModel = Depends(CredentialOperationLogQueryModel.as_query), query_db: AsyncSession = Depends(async_get_db)):
    """查询当前有效凭证租约摘要。"""
    return ResponseUtil.success(data=await CredentialAuditService.list_active_leases(query_db, query.credential_id))


@credentialController.get(
    "/notify-config",
    dependencies=[Depends(CheckUserInterfaceAuth("system:credential:list"))],
)
async def get_credential_notify_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """查询凭证提醒配置（含模板变量说明，供前端配置卡展示）。"""
    config = await CredentialAlertService.get_notify_config(query_db)
    # appSecret 不回显明文（与凭证密文同等对待），仅回显是否已配置
    if config.get("appSecret"):
        config["appSecretConfigured"] = True
        config["appSecret"] = ""
    else:
        config["appSecretConfigured"] = False
    return ResponseUtil.success(
        data={"config": config, "templateVariables": CredentialAlertService.TEMPLATE_VARIABLES}
    )


@credentialController.put(
    "/notify-config",
    dependencies=[Depends(CheckUserInterfaceAuth("system:credential:list"))],
)
@log_decorator(title="统一凭证管理", business_type=2)
async def save_credential_notify_config(request: Request, config: dict, query_db: AsyncSession = Depends(async_get_db),
                                        current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """保存凭证提醒配置（服务端校验渠道/提前量/模板；appSecret 空值沿用原配置防误清空）。"""
    try:
        # appSecret 前端不回显：提交为空且原配置已有值时沿用原值
        if not str(config.get("appSecret") or "").strip():
            existing = await CredentialAlertService.get_notify_config(query_db)
            if existing.get("appSecret"):
                config["appSecret"] = existing["appSecret"]
        await CredentialAlertService.save_notify_config(
            query_db, config, getattr(current_user, "user_name", "") or "system"
        )
        await query_db.commit()
        return ResponseUtil.success(msg="保存成功")
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"保存凭证提醒配置异常: {exc}")
        return ResponseUtil.error(msg=f"保存配置异常：{exc}")


@credentialController.get(
    "",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("system:credential:list"))],
)
async def list_credentials(
    request: Request,
    query: CredentialPageQueryModel = Depends(CredentialPageQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页获取统一凭证列表，返回值不包含任何明文或密文（rows/total 响应顶层）。"""
    return ResponseUtil.success(model_content=await CredentialService.page_credentials(query_db, query))


@credentialController.get(
    "/bindings",
    response_model=PageResponseModel,
    dependencies=[Depends(CheckUserInterfaceAuth("system:credential:list"))],
)
async def list_bindings(
    request: Request,
    query: CredentialBindingPageQueryModel = Depends(CredentialBindingPageQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页获取凭证绑定列表（rows/total 响应顶层）。"""
    return ResponseUtil.success(model_content=await CredentialBindingService.page_bindings(query_db, query))


@credentialController.get("/binding-options", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:list"))])
async def list_binding_options(request: Request, query: CredentialBindingOptionQueryModel = Depends(CredentialBindingOptionQueryModel.as_query), query_db: AsyncSession = Depends(async_get_db)):
    """获取业务配置可选择的凭证绑定。"""
    return ResponseUtil.success(data=await CredentialBindingService.list_options(query_db, query.business_type))


@credentialController.get("/{credential_id}", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:query"))])
async def get_credential(request: Request, credential_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """获取指定凭证的脱敏详情。"""
    result = await CredentialService.get_credential(query_db, credential_id)
    return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="凭证不存在")
@credentialController.get("/{credential_id}/secret", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:edit"))])
async def get_credential_secret(request: Request, credential_id: int, query_db: AsyncSession = Depends(async_get_db)):
    """获取指定凭证的解密后明文内容，用于编辑时回显。权限等同于编辑操作。"""
    result = await CredentialService.get_credential_secret(query_db, credential_id)
    return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="凭证不存在")



@credentialController.post("", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:add"))])
@log_decorator(title="统一凭证管理", business_type=1)
async def create_credential(request: Request, model: CredentialSaveModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """新增统一凭证。"""
    result = await CredentialService.create_credential(query_db, model, current_user)
    return ResponseUtil.success(msg=result.message, data=result.result) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.put("/{credential_id}", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:edit"))])
@log_decorator(title="统一凭证管理", business_type=2)
async def update_credential(request: Request, credential_id: int, model: CredentialUpdateModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """更新统一凭证。"""
    result = await CredentialService.update_credential(query_db, credential_id, model, current_user)
    return ResponseUtil.success(msg=result.message) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.delete("/{credential_id}", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:remove"))])
@log_decorator(title="统一凭证管理", business_type=3)
async def delete_credential(request: Request, credential_id: int, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """删除统一凭证。"""
    result = await CredentialService.delete_credential(query_db, credential_id, current_user)
    return ResponseUtil.success(msg=result.message) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.post("/{credential_id}/refresh", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:refresh"))])
@log_decorator(title="统一凭证刷新", business_type=2)
async def refresh_credential(request: Request, credential_id: int, model: CredentialRefreshRequestModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """手工触发 HTTP 凭证刷新。"""
    result = await CredentialRefreshService.refresh_credential(
        query_db,
        credential_id,
        model.expected_revision,
        current_user.user.user_name,
        model.otp_code,
    )
    return ResponseUtil.success(msg=result["message"], data=result) if result["success"] else ResponseUtil.failure(msg=result["message"], data=result)


@credentialController.post(
    "/{credential_id}/browser-refresh",
    dependencies=[Depends(CheckUserInterfaceAuth("system:credential:refresh"))],
)
@log_decorator(title="统一凭证浏览器刷新", business_type=2)
async def refresh_browser_credential(
    request: Request,
    credential_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """手工触发浏览器凭证刷新（browser_refresh）：调度 Agent 完成会话续期并回写。

    手动动作不受自动刷新开关与刷新间隔限制；凭证忙（业务运行/其他刷新持有租约）
    时返回失败原因。刷新耗时约 30 秒（Agent 冷启动+探活），前端已用长超时等待。
    """
    result = await CredentialBrowserRefreshService.manual_refresh(
        query_db, credential_id, current_user.user.user_name
    )
    if result["success"]:
        return ResponseUtil.success(msg=result["message"], data=result)
    return ResponseUtil.failure(msg=result["message"], data=result)


@credentialController.post("/{credential_id}/test-login-flow", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:refresh"))])
@log_decorator(title="统一凭证认证流程测试", business_type=2)
async def test_credential_login_flow(request: Request, credential_id: int, model: CredentialFlowTestModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """测试多步登录/刷新链认证流程；真实执行各步骤但无论成功与否都不写回凭证密文。"""
    try:
        result = await CredentialLoginChainService.test_auth_flow(query_db, credential_id, model.flow_type, model.otp_code)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg=result["message"], data=result)


@credentialController.post("/bindings", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:add"))])
@log_decorator(title="统一凭证绑定", business_type=1)
async def create_binding(request: Request, model: CredentialBindingSaveModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """新增业务凭证绑定。"""
    result = await CredentialBindingService.create_binding(query_db, model, current_user)
    return ResponseUtil.success(msg=result.message, data=result.result) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.put("/bindings/{binding_id}", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:edit"))])
@log_decorator(title="统一凭证绑定", business_type=2)
async def update_binding(request: Request, binding_id: int, model: CredentialBindingSaveModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """修改业务凭证绑定。"""
    result = await CredentialBindingService.update_binding(query_db, binding_id, model, current_user)
    return ResponseUtil.success(msg=result.message) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.delete("/bindings/{binding_id}", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:remove"))])
@log_decorator(title="统一凭证绑定", business_type=3)
async def delete_binding(request: Request, binding_id: int, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """删除业务凭证绑定。"""
    result = await CredentialBindingService.delete_binding(query_db, binding_id, current_user)
    return ResponseUtil.success(msg=result.message) if result.is_success else ResponseUtil.failure(msg=result.message)


@credentialController.post("/bindings/{binding_id}/writeback", dependencies=[Depends(CheckUserInterfaceAuth("system:credential:edit"))])
@log_decorator(title="统一凭证浏览器状态回写", business_type=2)
async def writeback_browser_storage_state(request: Request, binding_id: int, model: CredentialWritebackModel, query_db: AsyncSession = Depends(async_get_db), current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """在显式允许且本地缓存已启用时，回写浏览器最终状态。"""
    result = await CredentialWritebackService.writeback_storage_state(query_db, binding_id, model, current_user.user.user_name)
    return ResponseUtil.success(msg=result["message"], data=result) if result["success"] else ResponseUtil.failure(msg=result["message"], data=result)
