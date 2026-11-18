"""异常告警配置接口：查询/保存 sys_config `system.exceptionAlert` 配置（可视化配置卡用）。

controller 只做协议、鉴权与校验异常转换；配置语义（默认值 merge、扫描判定）
在 ExceptionAlertService。落点在 monitor_log 域控制器目录：告警配置与服务端日志
同属运维监控场景，前端配置卡也集成在服务端日志页。

权限模型：
- 查看配置：复用 MONITOR_LOG_PERM（能看服务端日志的人可看告警配置）；
- 保存配置：独立权限 monitor:exceptionAlert:config（需角色管理分配后可编辑）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import CurrentUserModel, LoginService
from modules.monitor.service.exception_alert_service import ExceptionAlertService
from modules.monitor_log.perms import MONITOR_LOG_PERM
from utils.log_util import logger
from utils.response_util import ResponseUtil

exceptionAlertController = APIRouter(
    prefix="/monitor/exception-alert", dependencies=[Depends(LoginService.get_current_user)]
)

# 保存权限标识：与查看（monitor:serverlog:view）分离，角色管理中按需分配
EXCEPTION_ALERT_CONFIG_PERM = "monitor:exceptionAlert:config"


@exceptionAlertController.get(
    "/config",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_exception_alert_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """查询异常告警配置（默认值 merge 后返回；appSecret 不回显明文，仅回显是否已配置）。"""
    try:
        config = await ExceptionAlertService.get_alert_config(query_db)
        if config.get("appSecret"):
            config["appSecretConfigured"] = True
            config["appSecret"] = ""
        else:
            config["appSecretConfigured"] = False
        return ResponseUtil.success(data={"config": config})
    except Exception as e:
        logger.exception(f"查询异常告警配置失败: {e}")
        return ResponseUtil.error(msg="查询异常告警配置失败")


@exceptionAlertController.put(
    "/config",
    dependencies=[Depends(CheckUserInterfaceAuth(EXCEPTION_ALERT_CONFIG_PERM))],
)
async def save_exception_alert_config(request: Request, config: dict, query_db: AsyncSession = Depends(async_get_db),
                                      current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """保存异常告警配置（服务端校验渠道/时段/电话加急；appSecret 空值沿用原配置防误清空）。"""
    try:
        # appSecret 前端不回显：提交为空且原配置已有值时沿用原值
        if not str(config.get("appSecret") or "").strip():
            existing = await ExceptionAlertService.get_alert_config(query_db)
            if existing.get("appSecret"):
                config["appSecret"] = existing["appSecret"]
        await ExceptionAlertService.save_alert_config(
            query_db, config, getattr(current_user, "user_name", "") or "system"
        )
        await query_db.commit()
        return ResponseUtil.success(msg="保存成功")
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"保存异常告警配置失败: {exc}")
        return ResponseUtil.error(msg=f"保存配置异常：{exc}")
