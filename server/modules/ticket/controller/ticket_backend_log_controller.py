"""工单后端应用日志探查 controller：只做协议、鉴权与编排调用，不堆业务规则。

⚠️ @log_decorator 契约：被装饰函数的 `request` 参数必须是 Starlette 的
`Request` 对象（装饰器经 kwargs.get("request") 取请求上下文记审计日志），
body 模型必须用其他参数名（如 `model`/`config`），否则装饰器取到 None 直接
AttributeError 500（业务代码一行不执行、无业务日志）。
"""

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_backend_log_vo import TicketBackendLogProbeRequestModel
from modules.ticket.service.log_pull.ticket_backend_log_probe_service import TicketBackendLogProbeService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketBackendLogController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])


class TicketBackendLogContentModel(BaseModel):
    """探查产物正文查看请求（POST /ticket/backend-log/content）。

    resourceId/sha256 均来自 fetch 结果（Agent 登记受控资源时生成），
    服务端不做落库，仅按形态校验后转发 Agent file_read。
    """

    agent_code: str = Field(alias="agentCode", description="fetch 执行时使用的 Agent 编码")
    resource_id: str = Field(alias="resourceId", description="探查产物资源 ID（evidlog_ 前缀）")
    sha256: str = Field(description="登记时的内容摘要（Agent 端二次校验防错位）")

    def normalize(self) -> None:
        self.agent_code = str(self.agent_code or "").strip()
        self.resource_id = str(self.resource_id or "").strip()
        self.sha256 = str(self.sha256 or "").strip().lower()


@ticketBackendLogController.post(
    "/backend-log/probe",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def probe_backend_log(request: Request, model: TicketBackendLogProbeRequestModel,
                            query_db: AsyncSession = Depends(async_get_db),
                            current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    后端应用日志探查（下发 Agent 执行，同步等待结果）。

    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param model: 探查请求（agentCode/action/tid/apps/maxLines/includeLarge/files/registerContent/contextLines）
    :param query_db: 异步会话
    :param current_user: 当前登录用户
    :return: Agent 端统一结果（locate 参与图谱 / fetch 拉取结果 / list-apps 应用清单 / list-files 文件清单）
    """
    model.normalize()
    try:
        result = await TicketBackendLogProbeService.probe(
            query_db,
            agent_code=model.agent_code,
            action=model.action,
            tid=model.tid,
            apps=model.apps,
            use_all=model.use_all,
            max_lines=model.max_lines,
            include_large=model.include_large,
            keywords=model.keywords,
            files=model.files,
            register_content=model.register_content,
            context_lines=model.context_lines,
        )
        return ResponseUtil.success(data=result)
    except ValueError as exc:
        # 配置缺失/参数不合法：可预期业务错误，返回明确原因
        logger.warning(f"后端日志探查请求被拒绝: {exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"后端日志探查执行异常: {exc}")
        return ResponseUtil.error(msg=f"后端日志探查执行异常：{exc}")


@ticketBackendLogController.post(
    "/backend-log/content",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def get_backend_log_content(request: Request, model: TicketBackendLogContentModel,
                                  query_db: AsyncSession = Depends(async_get_db),
                                  current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    探查产物正文查看：凭 fetch 结果回传的 resourceId+sha256 走 Agent 受控 file_read 取回。

    ⚠️ query_db 必须显式注入（本方法不使用数据库，但 @log_decorator 经
    kwargs.get("query_db") 取会话传给 get_current_user 记审计——缺依赖拿到
    None 会 AttributeError 500，业务一行不执行）。
    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param model: 正文查看请求（agentCode/resourceId/sha256）
    :param query_db: 异步会话（log_decorator 审计链路用，业务不消费）
    """
    model.normalize()
    try:
        result = await TicketBackendLogProbeService.get_fetch_content(
            model.agent_code, model.resource_id, model.sha256
        )
        # dict 结果必须走 data=（model_content 要求 BaseModel，传 dict 会 AttributeError）
        return ResponseUtil.success(data=result)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"探查产物正文查看异常: {exc}")
        return ResponseUtil.error(msg=f"探查产物正文查看异常：{exc}")


@ticketBackendLogController.get(
    "/backend-log/config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def get_backend_log_config(request: Request, query_db: AsyncSession = Depends(async_get_db),
                                 current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    返回后端日志探查配置（脱敏：不含凭证内容，仅回显端点/应用清单/限额，供前端展示与校验）。

    :param request: HTTP 请求上下文（log_decorator 审计用）
    """
    try:
        config = await TicketBackendLogProbeService.get_runtime_config(query_db)
        # 脱敏：凭证相关字段绝不出网——回显绑定 ID 与名称（前端下拉可改绑），Cookie 永不回传
        config.pop("credential", None)
        config["credentialBindingId"] = str(config.get("credentialBindingId") or "")
        config["credentialBindingName"] = await TicketBackendLogProbeService.get_binding_display_name(
            query_db, config["credentialBindingId"]
        )
        # dict 结果必须走 data=（model_content 要求 BaseModel，传 dict 会 AttributeError）
        return ResponseUtil.success(data=config)
    except Exception as exc:
        logger.exception(f"获取后端日志探查配置异常: {exc}")
        return ResponseUtil.error(msg=f"获取配置异常：{exc}")


@ticketBackendLogController.put(
    "/backend-log/config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="工单管理", business_type=2)
async def save_backend_log_config(request: Request, config: dict,
                                  query_db: AsyncSession = Depends(async_get_db),
                                  current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    保存后端日志探查配置（配置可视化页入口，含校验）。

    凭证绑定字段不下发（GET 脱敏接口不回传），保存时缺省沿用原值，不会误清空。
    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param config: 配置 JSON（body）
    """
    try:
        await TicketBackendLogProbeService.save_runtime_config(
            query_db, config, getattr(current_user, "user_name", "") or "system"
        )
        await query_db.commit()
        return ResponseUtil.success(msg="保存成功")
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"保存后端日志探查配置异常: {exc}")
        return ResponseUtil.error(msg=f"保存配置异常：{exc}")
