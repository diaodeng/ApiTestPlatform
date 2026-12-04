"""数据查询数据源配置控制器：只负责路由、参数模型与鉴权，业务编排下沉到 service。"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.service.login_service import LoginService
from modules.unidata.entity.vo.unidata_datasource_vo import (
    UnidataDatasourceQueryModel,
    UnidataDatasourceSaveModel,
    UnidataDatasourceTestModel,
    UnidataStatsCommandConfigModel,
)
from modules.unidata.service.unidata_datasource_service import UnidataDatasourceService
from modules.unidata.service.unidata_stats_command_config_service import UnidataStatsCommandConfigService
from utils.response_util import ResponseUtil

datasourceController = APIRouter(
    prefix="/unidata/datasources", dependencies=[Depends(LoginService.get_current_user)]
)


@datasourceController.get("")
async def list_datasources(
    request: Request,
    query: UnidataDatasourceQueryModel = Depends(UnidataDatasourceQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页查询数据源列表（响应不含密码，仅 hasPassword 标记）。"""
    try:
        page = await UnidataDatasourceService.list_page(query_db, query)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(
        data={"total": page.total, "rows": [row.model_dump(by_alias=True) for row in page.rows]}
    )


@datasourceController.get("/options")
async def list_datasource_options(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """启用数据源下拉选项（查询页数据源切换用，含 sourceType）。"""
    try:
        data = await UnidataDatasourceService.list_enabled_options(query_db)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@datasourceController.get("/stats-command-config")
async def get_stats_command_config(query_db: AsyncSession = Depends(async_get_db)):
    """读取飞书统计指令配置（默认数据源兜底；作用域仅会话统计指令链路）。

    静态路由必须先于动态路由 /{datasource_id} 注册：否则 PUT /stats-command-config
    会被动态路由吞掉（datasource_id 绑成字符串后 int 校验失败前按 SaveModel
    验 body 报 422 字段错，不回退匹配静态路由）。
    """
    config = await UnidataStatsCommandConfigService.load_config_async(query_db)
    return ResponseUtil.success(data=UnidataStatsCommandConfigModel(**config).model_dump(by_alias=True))


@datasourceController.put("/stats-command-config")
async def save_stats_command_config(
    request: Request,
    model: UnidataStatsCommandConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """保存飞书统计指令配置（编码须对应已启用数据源；空串=清空兜底）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        await UnidataStatsCommandConfigService.save_config_async(query_db, model.default_source, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="保存成功")


@datasourceController.post("")
async def create_datasource(
    request: Request,
    model: UnidataDatasourceSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """新增数据源（密码加密落库，响应不回传）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        datasource_id = await UnidataDatasourceService.create_datasource(query_db, model, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data={"datasourceId": datasource_id}, msg="保存成功")


@datasourceController.put("/{datasource_id}")
async def update_datasource(
    request: Request,
    datasource_id: int,
    model: UnidataDatasourceSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """编辑数据源（密码留空表示沿用旧密码）。"""
    operator = current_user.user.user_name if current_user.user else "unknown"
    try:
        await UnidataDatasourceService.update_datasource(query_db, datasource_id, model, operator)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="更新成功")


@datasourceController.delete("/{datasource_id}")
async def remove_datasource(
    request: Request,
    datasource_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """删除数据源（软删，物理数据保留）。"""
    try:
        await UnidataDatasourceService.remove_datasource(query_db, datasource_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="删除成功")


@datasourceController.post("/test-connection")
async def test_connection(
    request: Request,
    model: UnidataDatasourceTestModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """测试数据源连通性：未保存表单值直接测试；已保存数据源缺密码时沿用库存密文。"""
    try:
        data = await UnidataDatasourceService.test_connection(query_db, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data, msg="连接成功" if data.get("success") else "连接失败")
