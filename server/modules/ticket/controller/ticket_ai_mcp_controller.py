from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from exceptions.exception import QTRBaseError
from module_admin.entity.vo.user_vo import CurrentUserModel, UserInfoModel
from modules.ticket.service.ai.ticket_ai_call_audit_service import TicketAiCallAuditService
from modules.ticket.service.diag_config.ticket_diag_config_resolve_service import TicketDiagConfigResolveService
from modules.ticket.service.log_pull.ticket_backend_log_probe_service import TicketBackendLogProbeService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from utils.log_util import logger
from utils.response_util import ResponseUtil
from utils.ticket_diag_task_token_util import TicketDiagTaskTokenUtil

ticketAiMcpController = APIRouter(
    prefix="/ticket/ai-diagnosis/mcp",
    dependencies=[],
)

# 每诊断任务的 POS 拉取次数上限兜底默认值：实际以配置 logPullDefaults.mcpPosPullMaxPerTask
# 为准（超限返回明确错误，AI 转向其他证据）；配置缺失或非法时退回该兜底值
POS_PULL_MAX_PER_TASK = 20

# MCP 后端日志探查动作白名单：locate（参与图谱）/ fetch（拉取正文），
# list-apps/list-files 属页面运维动作，AI 自助取证用不到，不放行
MCP_BACKEND_LOG_ACTIONS = ("locate", "fetch")

# MCP 后端日志探查关键字上限（与探查执行器 KEYWORD_MAX_COUNT/KEYWORD_MAX_LENGTH 对齐）
MCP_BACKEND_LOG_KEYWORD_MAX_COUNT = 5
MCP_BACKEND_LOG_KEYWORD_MAX_LENGTH = 128


class McpAuthContext:
    """
    MCP 回调鉴权上下文：从 Authorization 头解析任务 token 并校验任务绑定。
    """

    def __init__(self, task_id: str, claims: dict):
        self.task_id = task_id
        self.claims = claims


async def _resolve_mcp_auth(
    request: Request,
    ticket_id: int,
    authorization: str | None,
    query_db: AsyncSession | None = None,
) -> McpAuthContext:
    """
    校验 MCP 回调的任务 token。
    :param request: 请求对象
    :param ticket_id: 路径中的工单ID，token 绑定发起分析的任务
    :param authorization: Authorization 头（Bearer <token>）
    :param query_db: 数据库会话（提供时校验 token 任务确实属于该工单，防止
        拿 A 工单任务 token 读 B 工单上下文；仅签名校验时任务可伪造归属）
    :return: 鉴权上下文
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise QTRBaseError(message="缺少 MCP 任务token")
    token = authorization[7:].strip()
    # 先按 token 中的 task_id 校验签名与类型，再确认任务归属该工单
    task_id_str = TicketDiagTaskTokenUtil.extract_task_id(token)
    if not task_id_str:
        raise QTRBaseError(message="MCP 任务token无效")
    claims = TicketDiagTaskTokenUtil.verify_task_token(token, task_id_str)
    # 任务归属工单校验：token 的 taskId 对应的分析任务必须属于当前工单
    if query_db is not None:
        from sqlalchemy import select

        from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask

        try:
            token_task_id = int(task_id_str)
        except (TypeError, ValueError) as exc:
            raise QTRBaseError(message="MCP 任务token无效") from exc
        stmt = select(TicketAiAnalysisTask.ticket_id).where(
            TicketAiAnalysisTask.task_id == token_task_id,
        )
        row = (await query_db.execute(stmt)).first()
        if row is None or int(row[0] or 0) != int(ticket_id):
            raise QTRBaseError(message="MCP 任务token与当前工单不匹配")
    return McpAuthContext(task_id=task_id_str, claims=claims)


class McpPosLogPullRequestModel(BaseModel):
    """
    MCP pull_pos_logs 回调请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    store_id: str = Field(description="门店org_no")
    pos_no: int = Field(description="POS机台编号")
    command_data_type: int = Field(default=1, description="数据类型：1日志/2DB")
    modify_time: str | None = Field(default=None, description="命令内容里的修改日期（与path至少一个）")
    path: str | None = Field(default=None, description="命令内容里的指定路径（与modifyTime至少一个）")
    log_begin_time: str | None = Field(default=None, description="日志开始时间")
    log_end_time: str | None = Field(default=None, description="日志结束时间")
    log_point_time: str | None = Field(default=None, description="时间点（与前后分钟数配合）")
    range_before_minutes: int | None = Field(default=None, description="时间点前回溯分钟数")
    range_after_minutes: int | None = Field(default=None, description="时间点后延伸分钟数")
    file_max_size: int = Field(default=500, description="单文件最大大小")
    zip_max_size: int = Field(default=500, description="压缩包最大大小")

    @model_validator(mode="before")
    @classmethod
    def validate_time_params(cls, data):
        """
        校验时间窗参数：显式范围与时间点模式二选一，且必须至少提供一种。
        :param data: 原始数据
        :return: 原始数据
        """
        if isinstance(data, dict):
            has_range = bool(data.get("logBeginTime") or data.get("log_begin_time")) and bool(
                data.get("logEndTime") or data.get("log_end_time")
            )
            has_point = bool(data.get("logPointTime") or data.get("log_point_time"))
            if not has_range and not has_point:
                raise ValueError("必须提供 logBeginTime+logEndTime 或 logPointTime（配合前后分钟数）")
        return data


class McpPosLogPullResponseModel(BaseModel):
    """
    MCP pull_pos_logs 回调响应模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    record_id: str = Field(description="拉取记录ID（后续轮询与取内容用）")
    status: str = Field(description="记录当前状态")
    status_desc: str = Field(default="", description="状态说明")
    poll_interval_seconds: int = Field(default=10, description="建议轮询间隔秒数")


class McpPosLogStatusResponseModel(BaseModel):
    """
    MCP 轮询状态响应模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    record_id: str = Field(description="拉取记录ID")
    status: str = Field(description="内部状态")
    status_desc: str = Field(default="", description="状态说明")
    is_finished: bool = Field(description="是否到达终态（成功或失败）")
    is_success: bool = Field(default=False, description="是否拉取成功")
    content_available: bool = Field(default=False, description="内容是否可取")
    error_message: str | None = Field(default=None, description="失败原因")
    matched_entry_count: int = Field(default=0, description="命中日志条目数")
    content_char_count: int = Field(default=0, description="日志文本字符数")


def _mcp_service_user() -> CurrentUserModel:
    """
    构造 MCP 服务身份用户（拉取记录 create_by 标记为 ai-mcp，可审计区分）。
    :return: 服务身份 CurrentUserModel
    """
    return CurrentUserModel(
        permissions=[],
        roles=[],
        user=UserInfoModel(user_name="ai-mcp", nick_name="AI自助拉取"),
        auth_type="user",
    )


class McpBackendLogProbeRequestModel(BaseModel):
    """
    MCP pull_backend_logs 回调请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    action: str = Field(description="探查动作：locate（参与图谱）/ fetch（拉取命中日志正文）")
    tid: str | None = Field(default=None, description="三段式 trace 标识（与 keywords 二选一）")
    keywords: list[str] | None = Field(
        default=None,
        description="关键字模式键（最多5个、单键≤128字符，OR 合并；与 tid 二选一且优先）",
    )
    apps: list[str] | None = Field(default=None, description="限定应用编码列表；缺省用探查配置的候选应用全集")
    use_all: bool = Field(default=False, description="探测注册表全部应用（默认 false）")
    max_lines: int | None = Field(default=None, description="fetch 每应用最大行数（上限 1000）")
    context_lines: int | None = Field(default=None, description="fetch 命中行前后上下文行数（0-50）")
    date_filter: str | None = Field(default=None, description="日期过滤（YYYY-MM-DD）：只扫文件名含该日期的文件")
    deep_scan: bool = Field(default=False, description="深度探查（历史 tid）：全量日志文件参与 grep，分钟级耗时")

    @model_validator(mode="before")
    @classmethod
    def validate_action_params(cls, data):
        """
        校验动作与证据键：action 必须在白名单内，tid/keywords 至少一个。
        :param data: 原始数据
        :return: 原始数据
        """
        if isinstance(data, dict):
            action = str(data.get("action") or "").strip().lower()
            if action not in MCP_BACKEND_LOG_ACTIONS:
                raise ValueError(f"action 仅支持 {'/'.join(MCP_BACKEND_LOG_ACTIONS)}")
            has_tid = bool(str(data.get("tid") or "").strip())
            has_keywords = bool(data.get("keywords"))
            if not has_tid and not has_keywords:
                raise ValueError("必须提供 tid 或 keywords 之一作为探查证据键")
        return data


async def _resolve_pos_pull_budget_async(db: AsyncSession) -> int:
    """
    解析本次 MCP POS 拉取预算：读工单同步配置 logPullDefaults.mcpPosPullMaxPerTask。
    配置缺失、非法或解析异常时退回模块兜底常量 POS_PULL_MAX_PER_TASK。
    :param db: 异步数据库会话
    :return: 本任务允许的最大 AI 自助拉取次数
    """
    try:
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

        sync_config = await TicketSyncConfigService.load_sync_config(db)
        budget_raw = (sync_config.get("logPullDefaults") or {}).get("mcpPosPullMaxPerTask")
        return int(budget_raw) if budget_raw else POS_PULL_MAX_PER_TASK
    except Exception as exc:
        logger.warning(f"MCP POS拉取预算读取配置失败，退回默认值: reason={exc}")
        return POS_PULL_MAX_PER_TASK


@ticketAiMcpController.post(
    "/ticket/{ticket_id}/pos-log/pull",
)
async def mcp_pull_pos_log(
    request: Request,
    ticket_id: int,
    pull_object: McpPosLogPullRequestModel,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP pull_pos_logs 回调接口：创建一次 POS 日志拉取（走现有厂商接口链路，天然留痕）。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param pull_object: 拉取参数（门店/机台/时间窗）
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 拉取记录ID与状态
    """
    # 调用审计：包住鉴权与业务全链路，各返回点显式标记状态，异常中断按 failed 兜底
    async with TicketAiCallAuditService.track_call(
        ticket_id, "pull_pos_logs", pull_object.model_dump(by_alias=True), authorization
    ) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            # 每任务拉取次数预算：防止 AI 循环拉取失控（当前按工单维度统计）；
            # 预算取配置 logPullDefaults.mcpPosPullMaxPerTask，缺失/非法退回模块兜底值
            pull_count = await TicketLogPullService.count_ai_self_pulls_async(
                query_db, task_id=None, ticket_id=ticket_id
            )
            pull_budget = await _resolve_pos_pull_budget_async(query_db)
            if pull_count >= pull_budget:
                audit.rejected(f"POS拉取次数已达上限（{pull_budget}次）")
                return ResponseUtil.error(
                    msg=f"本次诊断的POS拉取次数已达上限（{pull_budget}次），请基于已有证据继续分析"
                )
            # 按工单所属项目解析商户映射（vendor_id），与自动化链路同口径
            vendor_map = await TicketLogPullService.get_project_vendor_map_by_project_services_async(
                query_db, ticket.project_id
            )
            if not vendor_map or not vendor_map.vender_no:
                audit.rejected("工单所属项目未配置日志拉取商家映射")
                return ResponseUtil.error(msg="工单所属项目未配置日志拉取商家映射，无法自助拉取POS日志")
            # vendor_id 语义 = 外部接口 venderId（即映射的 vender_no 数字值），
            # 与历史拉取记录（vendor_id=58964）一致；不能用映射行主键（雪花ID溢出 int 列）
            try:
                vendor_id = int(str(vendor_map.vender_no).strip())
            except (TypeError, ValueError) as exc:
                # ResponseUtil.error 不是异常类，不能 raise ... from；转为 QTRBaseError 保持异常语义
                raise QTRBaseError(
                    message=f"商家映射的商户编号不是数字，无法自助拉取: {vendor_map.vender_no}"
                ) from exc
            # 解析默认环境与默认拉取参数（工单同步配置的 logPullDefaults，与自动分析一致）
            from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

            sync_config = await TicketSyncConfigService.load_sync_config(query_db)
            log_pull_defaults = sync_config.get("logPullDefaults") or {}
            environment = str(log_pull_defaults.get("environment") or "").strip().split(":", 1)[0].strip()
            if not environment:
                audit.rejected("工单同步配置未设置日志拉取默认环境")
                return ResponseUtil.error(msg="工单同步配置未设置日志拉取默认环境，无法自助拉取")
            payload = TicketLogPullCreateModelForMcp.build(
                pull_object, ticket, vendor_id, environment, log_pull_defaults
            )
            result = await TicketLogPullService.create_log_pull_services_async(
                query_db,
                ticket_id,
                payload,
                _mcp_service_user(),
                pull_source="automation",
                pull_source_scene="ai_self_service",
                diagnosis_task_id=auth_context.task_id,
            )
            if not result.is_success:
                await query_db.rollback()
                audit.failed(str(result.message or "创建拉取记录失败"))
                return ResponseUtil.error(msg=str(result.message or "创建拉取记录失败"))
            await query_db.commit()
            record = result.result
            # CamelCaseUtil.transform_result 返回 dict，取主键 id 兜底两种形态
            record_id_value = record.get("id") if isinstance(record, dict) else getattr(record, "id", None)
            if not record_id_value:
                audit.failed("创建拉取记录失败：未获取到记录ID")
                return ResponseUtil.error(msg="创建拉取记录失败：未获取到记录ID")
            logger.info(f"MCP自助POS拉取创建成功 ticket_id={ticket_id} record_id={record_id_value}")
            response_data = McpPosLogPullResponseModel(
                record_id=str(record_id_value),
                status=str(record.get("status") or "") if isinstance(record, dict) else str(record.status or ""),
                status_desc=(
                    str(record.get("statusDesc") or "") if isinstance(record, dict) else str(record.status_desc or "")
                ),
            )
            # 摘要只留 recordId/status，正文不落审计
            audit.success(response_data.model_dump(by_alias=True))
            return ResponseUtil.success(data=response_data)
        except QTRBaseError as e:
            await query_db.rollback()
            # 鉴权失败/参数错误等业务拒绝：审计归属尽力而为（token 可解析时能拿到任务ID）
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            await query_db.rollback()
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


class TicketLogPullCreateModelForMcp:
    """
    从 MCP 请求模型构建 TicketLogPullCreateModel 的适配器。
    独立类避免与 VO 循环导入。
    """

    @staticmethod
    def build(
        pull_object: McpPosLogPullRequestModel, ticket, vendor_id: int, environment: str, log_pull_defaults: dict
    ) -> Any:
        """
        构建拉取参数模型。
        :param pull_object: MCP 请求模型
        :param ticket: 工单实体
        :param vendor_id: 项目商家映射ID（vendor_id 与自动化链路同口径）
        :param environment: 日志拉取环境标识
        :param log_pull_defaults: 工单同步配置的默认拉取参数（存储模式/文件大小上限兜底）
        :return: TicketLogPullCreateModel
        """
        from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel

        return TicketLogPullCreateModel(
            ticket_id=ticket.ticket_id,
            environment=environment,
            vendor_id=vendor_id,
            store_id=pull_object.store_id,
            pos_no=pull_object.pos_no,
            command_data_type=pull_object.command_data_type,
            modify_time=pull_object.modify_time,
            path=pull_object.path,
            file_max_size=pull_object.file_max_size or log_pull_defaults.get("fileMaxSize") or 500,
            zip_max_size=pull_object.zip_max_size or log_pull_defaults.get("zipMaxSize") or 500,
            storage_mode=str(log_pull_defaults.get("storageMode") or "local"),
            log_begin_time=pull_object.log_begin_time,
            log_end_time=pull_object.log_end_time,
            **(
                {"log_point_time": pull_object.log_point_time}
                if pull_object.log_point_time
                else {}
            ),
            # 仅在 MCP 请求显式提供时透传（None 不入 model_fields_set），
            # 否则 VO 的"二选一"校验会把默认 None 当成时间点模式显式填写
            **(
                {"range_before_minutes": pull_object.range_before_minutes}
                if pull_object.range_before_minutes is not None
                else {}
            ),
            **(
                {"range_after_minutes": pull_object.range_after_minutes}
                if pull_object.range_after_minutes is not None
                else {}
            ),
        )


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/pos-log/{record_id}/status",
)
async def mcp_pos_log_status(
    request: Request,
    ticket_id: int,
    record_id: str,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP 轮询接口：查询 POS 拉取记录状态。

    轮询请求本身不落调用明细（get_pos_log_result 工具内部每5秒轮询一次，
    逐次落库只会产生噪音）；仅在到达终态时回填对应 pull_pos_logs 明细的
    最终结果，保持"一次工具调用一条明细"的口径。

    :param request: 请求对象
    :param ticket_id: 工单ID
    :param record_id: 拉取记录ID
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 记录状态摘要
    """
    try:
        auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
        record = await TicketLogPullService.get_pull_record_for_mcp_async(query_db, record_id, ticket_id)
        if not record:
            return ResponseUtil.error(msg="拉取记录不存在或不属于该工单")
        # 终态集合：success/partial 之外，failed/exception/cancelled 也是终态
        # （exception 未列入会导致 AI 对"用户未登录"这类外部凭证问题无限轮询）
        finished_statuses = {"success", "partial", "failed", "exception", "cancelled"}
        status_value = str(record.status or "")
        is_finished = status_value in finished_statuses
        response_data = McpPosLogStatusResponseModel(
            record_id=str(record.id),
            status=status_value,
            status_desc=record.status_desc or "",
            is_finished=is_finished,
            is_success=status_value in {"success", "partial"},
            content_available=bool(record.compressed_content),
            error_message=record.error_message,
            matched_entry_count=record.matched_entry_count or 0,
            content_char_count=record.content_char_count or 0,
        )
        # 终态回填：把拉取最终结果写回 pull_pos_logs 明细（幂等）
        if is_finished:
            await TicketAiCallAuditService.update_pos_pull_outcome(
                ticket_id,
                auth_context.task_id,
                str(record.id),
                response_data.is_success,
                response_data.status_desc,
                record.error_message,
            )
        return ResponseUtil.success(data=response_data)
    except QTRBaseError as e:
        return ResponseUtil.error(msg=str(e.message or e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/pos-log/{record_id}/content",
)
async def mcp_pos_log_content(
    request: Request,
    ticket_id: int,
    record_id: str,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP 取内容接口：拉取成功后获取日志正文（复用现有内容服务，含压缩读取）。

    该接口由 get_pos_log_result 工具在轮询成功后调用一次，作为拉取链路的
    内部步骤不单独落明细（结果已由终态回填写入 pull_pos_logs 明细）。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param record_id: 拉取记录ID
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 日志文本内容
    """
    try:
        await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
        # 状态校验记录归属后取内容（get_log_pull_content_services_async 自带 record_id 归属校验）
        record = await TicketLogPullService.get_pull_record_for_mcp_async(query_db, record_id, ticket_id)
        if not record:
            return ResponseUtil.error(msg="拉取记录不存在或不属于该工单")
        content = await TicketLogPullService.get_log_pull_content_services_async(query_db, int(record_id))
        if not content:
            return ResponseUtil.error(msg="拉取记录内容尚未生成")
        # 内容服务返回 dict：text/summary/truncated 等，原样透传给 MCP 工具
        return ResponseUtil.success(data=content)
    except QTRBaseError as e:
        return ResponseUtil.error(msg=str(e.message or e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/module-context",
)
async def mcp_module_context(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP get_module_info 回调接口：返回工单所属项目+模块的解析后诊断上下文
    （生效资源/排查知识/字段字典），与 prompt 注入同口径。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 模块诊断上下文
    """
    async with TicketAiCallAuditService.track_call(ticket_id, "get_module_info", {}, authorization) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            context = await TicketDiagConfigResolveService.resolve_module_context(
                query_db, project_id=ticket.project_id or 0, module_code=str(ticket.module_code or "").strip()
            )
            context = await TicketDiagConfigResolveService.attach_db_dict(query_db, context)
            data = context.model_dump(by_alias=True)
            # 摘要只留条目计数，不落资源/知识正文
            audit.success(
                {
                    "entryCount": len(data.get("resolvedEntries") or data.get("resolved_entries") or []),
                    "knowledgeCount": len(data.get("knowledgeEntries") or data.get("knowledge_entries") or []),
                    "dbDictCount": len(context.db_dict),
                }
            )
            return ResponseUtil.success(data=data)
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/knowledge",
)
async def mcp_search_knowledge(
    request: Request,
    ticket_id: int,
    query: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP search_knowledge 回调接口：按关键词筛选排查知识（标题/标签/正文匹配）。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query: 检索关键词
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 命中的知识条目列表
    """
    async with TicketAiCallAuditService.track_call(
        ticket_id, "search_knowledge", {"query": query}, authorization
    ) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            context = await TicketDiagConfigResolveService.resolve_module_context(
                query_db, project_id=ticket.project_id or 0, module_code=str(ticket.module_code or "").strip()
            )
            keyword = str(query or "").strip().lower()
            rows = context.knowledge_entries or []
            if keyword:
                matched = []
                for row in rows:
                    haystack = " ".join(
                        str(row.get(key) or "") for key in ("title", "tags", "content")
                    ).lower()
                    if keyword in haystack:
                        matched.append(row)
                rows = matched
            audit.success({"total": len(rows)})
            return ResponseUtil.success(data={"total": len(rows), "entries": rows})
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/db-schema",
)
async def mcp_db_schema(
    request: Request,
    ticket_id: int,
    db_key: str = "",
    table_name: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP get_database_schema 回调接口：按 db_key/table_name 查询字段字典行。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param db_key: 数据库标识筛选（空=全部关联库）
    :param table_name: 表名筛选（可选）
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 字典行列表
    """
    request_digest = {"db_key": db_key, "table_name": table_name}
    async with TicketAiCallAuditService.track_call(
        ticket_id, "get_database_schema", request_digest, authorization
    ) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao
            from modules.ticket.dao.ticket_diag_config_dao import TicketDiagConfigDao

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            # 先解析上下文拿到本模块可用的 db_key 集合，防止任意 db_key 越权查询
            context = await TicketDiagConfigResolveService.resolve_module_context(
                query_db, project_id=ticket.project_id or 0, module_code=str(ticket.module_code or "").strip()
            )
            allowed_keys = TicketDiagConfigResolveService.collect_db_keys(context.resolved_entries)
            requested_keys = [k.strip() for k in str(db_key or "").split(",") if k.strip()]
            if requested_keys:
                invalid = [k for k in requested_keys if k not in allowed_keys]
                if invalid:
                    audit.rejected(f"数据库标识未授权：{', '.join(invalid)}")
                    return ResponseUtil.error(msg=f"数据库标识未授权：{', '.join(invalid)}")
            else:
                requested_keys = allowed_keys
            if not requested_keys:
                logger.info(f"MCP字段字典查询跳过 ticket_id={ticket_id} reason=本模块无授权数据库资源")
                audit.success({"total": 0})
                return ResponseUtil.success(data={"total": 0, "columns": []})
            rows = await TicketDiagConfigDao.list_enabled_dict_by_db_keys(
                query_db, requested_keys, str(ticket.module_code or "").strip()
            )
            data = [
                {
                    "dbKey": row.db_key,
                    "tableName": row.table_name,
                    "columnName": row.column_name,
                    "columnType": row.column_type,
                    "columnDesc": row.column_desc,
                    "enumValues": row.enum_values,
                }
                for row in rows
                if not table_name or row.table_name == table_name
            ]
            audit.success({"total": len(data)})
            return ResponseUtil.success(data={"total": len(data), "columns": data})
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.post(
    "/ticket/{ticket_id}/backend-log/probe",
)
async def mcp_backend_log_probe(
    request: Request,
    ticket_id: int,
    probe_object: McpBackendLogProbeRequestModel,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP pull_backend_logs 回调接口：发起一次后端应用日志探查并同步等待结果。

    复用现有探查链路（TicketBackendLogProbeService.probe → send_message_cross_process
    派发回 Agent 执行 → 落探查记录），凭证由服务端解密组装，不下发 MCP 侧。
    locate 返回参与图谱（哪些应用/实例命中），fetch 返回各应用命中日志行。

    :param request: 请求对象
    :param ticket_id: 工单ID
    :param probe_object: 探查参数（action/tid或keywords/apps等）
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: Agent 端统一探查结果（success/pods/probedApps/skippedApps/...）
    """
    async with TicketAiCallAuditService.track_call(
        ticket_id, "pull_backend_logs", probe_object.model_dump(by_alias=True), authorization
    ) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao
            from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            # Agent 编码解析：请求未指定时复用 AI 分析的默认 Agent 解析逻辑
            # （探查必须在网络可达的 Agent 上执行，与 AI 分析执行器同机即可复用其拓扑）
            agent_code = await TicketAiAnalysisService._resolve_agent_code_async(query_db)
            if not agent_code:
                audit.rejected("未找到可用的 Agent")
                return ResponseUtil.error(msg="未找到可用的 Agent，无法执行后端日志探查")
            # 关键字护栏（与探查执行器上限一致；超限直接拒绝避免执行器侧报错难定位）
            keywords = [k.strip() for k in (probe_object.keywords or []) if str(k).strip()]
            if len(keywords) > MCP_BACKEND_LOG_KEYWORD_MAX_COUNT:
                audit.rejected(f"keywords 最多 {MCP_BACKEND_LOG_KEYWORD_MAX_COUNT} 个")
                return ResponseUtil.error(
                    msg=f"keywords 最多 {MCP_BACKEND_LOG_KEYWORD_MAX_COUNT} 个"
                )
            for key in keywords:
                if len(key) > MCP_BACKEND_LOG_KEYWORD_MAX_LENGTH:
                    audit.rejected(f"单个关键字长度不能超过 {MCP_BACKEND_LOG_KEYWORD_MAX_LENGTH} 字符")
                    return ResponseUtil.error(
                        msg=f"单个关键字长度不能超过 {MCP_BACKEND_LOG_KEYWORD_MAX_LENGTH} 字符"
                    )
            result = await TicketBackendLogProbeService.probe(
                query_db,
                agent_code=agent_code,
                action=probe_object.action.strip().lower(),
                tid=(probe_object.tid or "").strip() or None,
                apps=[a.strip() for a in (probe_object.apps or []) if str(a).strip()] or None,
                use_all=bool(probe_object.use_all),
                max_lines=probe_object.max_lines,
                keywords=keywords or None,
                files=None,
                register_content=False,
                context_lines=probe_object.context_lines,
                ticket_id=ticket_id,
                deep_scan=bool(probe_object.deep_scan),
                date_filter=(probe_object.date_filter or "").strip() or None,
                create_by="ai-mcp",
            )
            logger.info(
                f"MCP后端日志探查完成 ticket_id={ticket_id} action={probe_object.action} "
                f"agent={agent_code} success={result.get('success')}"
            )
            # 探查失败按 failed 记录（服务端链路完成但业务结果失败）
            if not result.get("success"):
                audit.failed(str(result.get("message") or "探查执行失败"), error_code="PROBE_FAILED")
            else:
                audit.success(
                    {
                        "action": probe_object.action,
                        "pods": f"list[{len(result.get('pods') or [])}]",
                        "probedApps": f"list[{len(result.get('probedApps') or result.get('probed_apps') or [])}]",
                    }
                )
            return ResponseUtil.success(data=result)
        except ValueError as e:
            # 配置缺失/参数不合法：可预期业务错误（探查未开启/凭证缺失等）
            logger.warning(f"MCP后端日志探查被拒绝 ticket_id={ticket_id}: {e}")
            audit.rejected(str(e))
            return ResponseUtil.error(msg=str(e))
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


class McpDatastoreQueryRequestModel(BaseModel):
    """
    MCP query_datastore 回调请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    db_key: str = Field(description="数据库标识（诊断配置 database 资源的 dbKey，=数据源编码）")
    sql: str = Field(min_length=1, max_length=20000, description="只读 SQL，仅支持单条查询语句")
    max_rows: int = Field(default=100, ge=1, le=100, description="最大返回行数（AI 场景上限 100）")
    timeout_seconds: int = Field(default=120, ge=1, le=120, description="查询超时秒数（AI 场景上限 120）")
    engine: str | None = Field(default=None, description="查询引擎（仅 unidata 类型可选）")


@ticketAiMcpController.get(
    "/ticket/{ticket_id}/datastore/sources",
)
async def mcp_datastore_sources(
    request: Request,
    ticket_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP query_datastore 数据源清单接口：列出本工单授权范围内可 AI 查询的数据源。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 数据源描述列表（不含任何连接信息）
    """
    async with TicketAiCallAuditService.track_call(ticket_id, "list_datastore_sources", {}, authorization) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao
            from modules.ticket.service.diag_config.ticket_ai_datastore_query_service import (
                TicketAiDatastoreQueryService,
            )

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            # 与 get_database_schema 同口径：db_key 白名单来自诊断配置生效的 database/sqlite 资源
            context = await TicketDiagConfigResolveService.resolve_module_context(
                query_db, project_id=ticket.project_id or 0, module_code=str(ticket.module_code or "").strip()
            )
            allowed_keys = TicketDiagConfigResolveService.collect_db_keys(context.resolved_entries)
            sources = await TicketAiDatastoreQueryService.list_queryable_sources(query_db, allowed_keys)
            audit.success({"total": len(sources)})
            return ResponseUtil.success(data={"total": len(sources), "sources": sources})
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))


@ticketAiMcpController.post(
    "/ticket/{ticket_id}/datastore/query",
)
async def mcp_datastore_query(
    request: Request,
    ticket_id: int,
    query_object: McpDatastoreQueryRequestModel,
    query_db: AsyncSession = Depends(async_get_db),
    authorization: str | None = Header(default=None),
):
    """
    MCP query_datastore 回调接口：对授权数据源执行一次只读查询。

    服务端仲裁：任务token 鉴权 → db_key 必须在诊断配置授权白名单内（防任意库越权）
    → 数据源必须显式开启 ai_query_enabled → SQL 只读护栏（单语句白名单+方言解析）
    → 复用既有执行链路（执行节点代理/服务端网关/DBAPI 直连），凭证不下发。

    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query_object: 查询参数（dbKey/sql/maxRows/timeoutSeconds/engine）
    :param query_db: 数据库会话
    :param authorization: Bearer 任务token
    :return: 归一化查询结果（columns/rows/rowCount/truncated/elapsedMs/executorAgent）
    """
    # SQL 截断进摘要（护栏上限20000字符，摘要只留前200）
    request_digest = {
        "dbKey": query_object.db_key,
        "sql": str(query_object.sql or "")[:200],
        "maxRows": query_object.max_rows,
        "timeoutSeconds": query_object.timeout_seconds,
        "engine": query_object.engine,
    }
    async with TicketAiCallAuditService.track_call(
        ticket_id, "query_datastore", request_digest, authorization
    ) as audit:
        try:
            auth_context = await _resolve_mcp_auth(request, ticket_id, authorization, query_db)
            audit.task_id = auth_context.task_id
            from modules.ticket.dao.ticket_dao import TicketDao
            from modules.ticket.service.diag_config.ticket_ai_datastore_query_service import (
                TicketAiDatastoreQueryService,
            )

            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                audit.rejected("工单不存在")
                return ResponseUtil.error(msg="工单不存在")
            # db_key 白名单校验（与 get_database_schema 同口径，防任意库越权）
            context = await TicketDiagConfigResolveService.resolve_module_context(
                query_db, project_id=ticket.project_id or 0, module_code=str(ticket.module_code or "").strip()
            )
            allowed_keys = TicketDiagConfigResolveService.collect_db_keys(context.resolved_entries)
            db_key = (query_object.db_key or "").strip()
            if db_key not in allowed_keys:
                audit.rejected(f"数据库标识未授权：{db_key}")
                return ResponseUtil.error(
                    msg=f"数据库标识未授权：{db_key}（授权范围：{', '.join(allowed_keys) or '无'}）"
                )
            result = await TicketAiDatastoreQueryService.execute_ai_query(
                query_db,
                db_key=db_key,
                sql=query_object.sql,
                max_rows=query_object.max_rows,
                timeout_seconds=query_object.timeout_seconds,
                engine=(query_object.engine or "").strip() or None,
            )
            audit.success(
                {
                    "rowCount": result.row_count,
                    "truncated": result.truncated,
                    "elapsedMs": result.elapsed_ms,
                    "executorAgent": result.executor_agent,
                }
            )
            return ResponseUtil.success(
                data={
                    "sqlType": result.sql_type,
                    "columns": [c.model_dump(by_alias=True) for c in result.columns],
                    "rows": result.rows,
                    "rowCount": result.row_count,
                    "truncated": result.truncated,
                    "elapsedMs": result.elapsed_ms,
                    "executorAgent": result.executor_agent,
                }
            )
        except ValueError as e:
            # 数据源不存在/未授权 AI 查询/SQL 不合法：可预期业务错误，可读消息直接给 AI
            logger.warning(f"MCP数据库查询被拒绝 ticket_id={ticket_id}: {e}")
            audit.rejected(str(e))
            return ResponseUtil.error(msg=str(e))
        except QTRBaseError as e:
            audit.rejected(str(e.message or e))
            return ResponseUtil.error(msg=str(e.message or e))
        except Exception as e:
            logger.exception(e)
            audit.failed(str(e))
            return ResponseUtil.error(msg=str(e))
