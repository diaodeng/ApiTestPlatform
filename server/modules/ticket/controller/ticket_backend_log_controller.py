"""工单后端应用日志探查 controller：只做协议、鉴权与编排调用，不堆业务规则。

⚠️ @log_decorator 契约：被装饰函数的 `request` 参数必须是 Starlette 的
`Request` 对象（装饰器经 kwargs.get("request") 取请求上下文记审计日志），
body 模型必须用其他参数名（如 `model`/`config`），否则装饰器取到 None 直接
AttributeError 500（业务代码一行不执行、无业务日志）。
"""

from fastapi import APIRouter, Depends, Query, Request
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
    服务端不做落库，仅按形态校验后转发 Agent file_read（分页 offset/length）。
    """

    agent_code: str = Field(alias="agentCode", description="fetch 执行时使用的 Agent 编码")
    resource_id: str = Field(alias="resourceId", description="探查产物资源 ID（evidlog_ 前缀）")
    sha256: str = Field(description="登记时的内容摘要（Agent 端二次校验防错位）")
    offset: int = Field(default=0, description="字节偏移（0=首页；翻页传上次响应的 nextOffset）")

    def normalize(self) -> None:
        self.agent_code = str(self.agent_code or "").strip()
        self.resource_id = str(self.resource_id or "").strip()
        self.sha256 = str(self.sha256 or "").strip().lower()
        self.offset = max(0, int(self.offset or 0))


class TicketBackendLogStopModel(BaseModel):
    """探查任务手动停止请求（POST /ticket/backend-log/stop）。

    stopToken 与执行中的 locate/fetch 请求一一对应（前端生成），Agent 端
    按令牌置位停止事件真实中断（非断连——远端终端会话随连接关闭被回收）。
    """

    agent_code: str = Field(alias="agentCode", description="执行探查任务的 Agent 编码")
    stop_token: str = Field(alias="stopToken", description="探查请求下发时携带的停止令牌")

    def normalize(self) -> None:
        self.agent_code = str(self.agent_code or "").strip()
        self.stop_token = str(self.stop_token or "").strip()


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
    :param model: 探查请求（agentCode/action/tid/apps/maxLines/dateFilter/files/
                  registerContent/contextLines/deepScan/podIps）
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
            keywords=model.keywords,
            files=model.files,
            register_content=model.register_content,
            context_lines=model.context_lines,
            ticket_id=model.ticket_id,
            caps_override=model.caps_override,
            deep_scan=model.deep_scan,
            pod_ips=model.pod_ips,
            date_filter=model.date_filter,
            create_by=getattr(current_user, "user_name", "") or None,
            stop_token=model.stop_token,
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
    "/backend-log/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def stop_backend_log_probe(request: Request, model: TicketBackendLogStopModel,
                                 query_db: AsyncSession = Depends(async_get_db),
                                 current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    手动停止执行中的探查/拉取任务（按 stopToken 真实中断，Agent 端关终端 WS 回收会话）。

    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param model: 停止请求（agentCode/stopToken）
    :param query_db: 异步会话（log_decorator 审计链路用，业务不消费）
    """
    model.normalize()
    try:
        result = await TicketBackendLogProbeService.stop_probe(model.agent_code, model.stop_token)
        return ResponseUtil.success(data=result)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(f"后端日志探查停止异常: {exc}")
        return ResponseUtil.error(msg=f"后端日志探查停止异常：{exc}")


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
            model.agent_code, model.resource_id, model.sha256, offset=model.offset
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
        # caps 默认值回显（执行参数弹窗展示"留空用默认"的具体数值）：
        # sys_config caps 显式配置的键用配置值（管理员改过的默认），其余用代码内置默认
        caps_echo = dict(TicketBackendLogProbeService._DEFAULT_CAPS_ECHO)
        caps_echo.update(config.get("caps") or {})
        # fetchMaxBytes 以字节存储，弹窗按 M 展示，这里换算为 M（保留 1 位小数）
        caps_echo["fetchMaxBytesM"] = round(int(caps_echo.get("fetchMaxBytes") or 0) / (1024 * 1024), 1)
        config["capsDefaults"] = caps_echo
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


@ticketBackendLogController.get(
    "/backend-log/records",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def list_backend_log_probe_records(request: Request,
                                         page_current: int = Query(default=1, ge=1, alias="pageCurrent"),
                                         page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
                                         ticket_id: int | None = Query(default=None, alias="ticketId"),
                                         agent_code: str | None = Query(default=None, alias="agentCode"),
                                         query_mode: str | None = Query(default=None, alias="queryMode"),
                                         status: str | None = Query(default=None),
                                         only_valid: bool = Query(default=False, alias="onlyValid"),
                                         query_db: AsyncSession = Depends(async_get_db),
                                         current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    历史拉取记录分页查询（历史页签列表数据源，create_time 倒序）。

    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param only_valid: True=只返回产物未过期的记录
    :return: rows/total 顶层契约（rows 行含 expires 倒计时判定 expired 标记）
    """
    try:
        from modules.ticket.service.log_pull.ticket_backend_log_probe_record_service import (
            TicketBackendLogProbeRecordService,
        )
        result = await TicketBackendLogProbeRecordService.list_records_paged(
            query_db,
            page_current=page_current,
            page_size=page_size,
            ticket_id=ticket_id,
            agent_code=(agent_code or "").strip() or None,
            query_mode=(query_mode or "").strip() or None,
            status=(status or "").strip() or None,
            only_valid=only_valid,
        )
        return ResponseUtil.success(data=result)
    except Exception as exc:
        logger.exception(f"查询后端日志拉取记录异常: {exc}")
        return ResponseUtil.error(msg=f"查询拉取记录异常：{exc}")


@ticketBackendLogController.get(
    "/backend-log/records/{record_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
@log_decorator(title="工单管理", business_type=0)
async def get_backend_log_probe_record(request: Request, record_id: int,
                                       query_db: AsyncSession = Depends(async_get_db),
                                       current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    拉取记录详情（重拉回填参数用；含 pods 产物引用 resourceId/sha256/expires）。

    :param request: HTTP 请求上下文（log_decorator 审计用）
    :param record_id: 记录 ID
    """
    try:
        from modules.ticket.service.log_pull.ticket_backend_log_probe_record_service import (
            TicketBackendLogProbeRecordService,
        )
        detail = await TicketBackendLogProbeRecordService.get_record_detail(query_db, record_id)
        if detail is None:
            return ResponseUtil.failure(msg="拉取记录不存在")
        return ResponseUtil.success(data=detail)
    except Exception as exc:
        logger.exception(f"查询后端日志拉取记录详情异常: {exc}")
        return ResponseUtil.error(msg=f"查询拉取记录详情异常：{exc}")
