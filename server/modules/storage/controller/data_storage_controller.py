"""数据存储配置控制器：只负责路由、参数模型与鉴权，业务编排下沉到 service。"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.storage.entity.vo.data_storage_vo import (
    DataStorageQueryModel,
    DataStorageSaveModel,
    DataStorageTestModel,
)
from modules.storage.service.data_storage_service import DataStorageService
from utils.response_util import ResponseUtil

storageController = APIRouter(prefix="/storage/configs", dependencies=[Depends(LoginService.get_current_user)])


@storageController.get(
    "",
    dependencies=[Depends(CheckUserInterfaceAuth("storage:config:list"))],
)
async def list_storage_configs(
    request: Request,
    query: DataStorageQueryModel = Depends(DataStorageQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页查询数据存储配置列表（响应不含密码）。"""
    try:
        data = await DataStorageService.list_page(query_db, query)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data)


@storageController.get("/options")
async def list_storage_options(
    request: Request,
    storage_type: str = "",
    query_db: AsyncSession = Depends(async_get_db),
):
    """启用配置下拉选项（导数等业务页选择用，仅需登录）。"""
    data = await DataStorageService.list_enabled_options(query_db, storage_type)
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@storageController.post(
    "",
    dependencies=[Depends(CheckUserInterfaceAuth("storage:config:add"))],
)
async def create_storage_config(
    request: Request,
    model: DataStorageSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """新增存储配置（密码加密落库，响应不回传）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        config_id = await DataStorageService.create_storage(query_db, model, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data={"configId": config_id}, msg="保存成功")


@storageController.put(
    "/{config_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("storage:config:edit"))],
)
async def update_storage_config(
    request: Request,
    config_id: int,
    model: DataStorageSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """编辑存储配置（密码留空表示沿用旧密码）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        await DataStorageService.update_storage(query_db, config_id, model, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="更新成功")


@storageController.delete(
    "/{config_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("storage:config:delete"))],
)
async def remove_storage_config(
    request: Request,
    config_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """删除存储配置（软删，物理数据保留）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        await DataStorageService.remove_storage(query_db, config_id, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="删除成功")


@storageController.post(
    "/test-connection",
    dependencies=[Depends(CheckUserInterfaceAuth("storage:config:test"))],
)
async def test_storage_connection(
    request: Request,
    model: DataStorageTestModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """测试存储连通性：未保存表单值直接测试；已保存配置密码留空时沿用库存密文。"""
    data = await DataStorageService.test_connection(query_db, model, current_user)
    return ResponseUtil.success(data=data, msg="连接成功" if data.get("success") else data.get("message", "连接失败"))
