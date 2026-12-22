"""配置任务运行执行服务：运行快照、Agent 下发和终态落库。

复用现有 Web 用例 `run_case` 协议：输入绑定转换成 `runtimeOptions.resourceBindings`，
由 Agent 端既有 `upload_file` 资源解析逻辑消费，不新增第二套浏览器执行协议。

并发与取消约定：
- 同一 Agent 同时只允许一个 `RUNNING` 运行（数据库级状态约束，防止多浏览器会话互相干扰）；
- 取消复用 Agent 既有 `stop_run_case` 命令（run_id 数字兼容），服务端收敛为 `CANCELLED`；
- Agent 断开或进程重启导致 `RUNNING` 孤儿时，由恢复扫描任务收敛为 `FAILED`。
"""

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import loop_bound_session_factory
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.dao.agent_dao import AgentDao
from module_hrm.enums.enums import AgentResponseEnum
from module_hrm.service.web_case_service import WebCaseService
from module_qtr.util.agent_send_gateway import send_message_cross_process
from modules.configuration_task.dao.resource_dao import ResourceDao
from modules.configuration_task.dao.stage_artifact_dao import ConfigurationTaskStageDao
from modules.configuration_task.dao.task_dao import (
    ConfigurationTaskCredentialMappingDao,
    ConfigurationTaskDao,
    ConfigurationTaskRunDao,
    ConfigurationTaskVersionDao,
    load_json_list,
    load_json_object,
)
from modules.configuration_task.entity.do.task_do import ConfigurationTask, ConfigurationTaskVersion
from modules.configuration_task.entity.do.task_run_do import ConfigurationTaskRun
from modules.configuration_task.entity.vo.task_vo import (
    TaskRunCreateModel,
    TaskRunDetailModel,
    TaskRunStopModel,
)
from modules.configuration_task.service.evidence_status_service import (
    ConfigurationTaskEvidenceStatusService,
)
from modules.configuration_task.service.stage_service import ConfigurationTaskStageService
from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.vo.credential_vo import CredentialWritebackModel
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.credential.service.credential_writeback_service import CredentialWritebackService
from utils.page_util import PageResponseModel

# 登录失效启发式特征：失败页 URL / 错误信息命中即提示"疑似登录失效"。
_LOGIN_PAGE_URL_FLAGS = ("login", "signin", "sign-in", "sso", "oauth", "cas/", "auth")
_LOGIN_PAGE_MESSAGE_FLAGS = ("登录", "认证", "未登录", "login", "unauthorized", "401")

RUN_TERMINAL_STATUSES = {"SUCCESS", "FAILED", "CANCELLED"}
# 运行下发 Agent 的默认超时（秒）：配置任务可能包含多步骤页面操作，
# 不能沿用 send_message 内置的 120 秒默认值误杀长任务；可通过请求参数覆盖。
RUN_DEFAULT_TIMEOUT_SECONDS = 1800
# 手动登录场景下发送 prepare_run_case 的超时：浏览器启动加登录等待窗口。
_MANUAL_LOGIN_PREPARE_BASE_SECONDS = 120
# 允许手动确认继续执行的状态集合。
CONTINUABLE_RUN_STATUSES = {"RUNNING"}


@dataclass
class TaskRunServiceResult:
    """运行操作结果，供 Controller 转换为统一 HTTP 响应。"""

    is_success: bool
    message: str
    result: TaskRunDetailModel | None = None


def _dumps(value) -> str:
    """序列化为紧凑 JSON，供 ORM 文本列保存。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _build_evidence_plan(steps: list[dict[str, Any]], stage_rows: list[Any]) -> dict[str, Any]:
    """从冻结步骤和运行阶段快照构造 Agent 侧证据计划。"""
    stage_by_step_id: dict[str, str] = {}
    stages_payload: dict[str, Any] = {}
    for stage in stage_rows:
        step_ids = load_json_list(getattr(stage, "step_ids_json", "[]"))
        step_indexes = load_json_list(getattr(stage, "step_range_json", "[]"))
        stage_key = str(getattr(stage, "stage_key", "") or "")
        for step_id in step_ids:
            stage_by_step_id[str(step_id)] = stage_key
        for index in step_indexes:
            if 0 <= int(index) < len(steps):
                step_id = str(steps[int(index)].get("stepId") or "")
                if step_id:
                    stage_by_step_id[step_id] = stage_key
        stages_payload[stage_key] = {
            "stageKey": stage_key,
            "stepIds": [str(item) for item in step_ids],
            "evidencePolicy": json.loads(getattr(stage, "evidence_policy_json", "{}") or "{}"),
        }
    if not stages_payload:
        stages_payload["all"] = {
            "stageKey": "all",
            "stepIds": [str(step.get("stepId") or "") for step in steps],
            "evidencePolicy": {"mode": "NONE"},
        }

    plan_steps: dict[str, Any] = {}
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or step.get("actionType") != "capture_screenshot":
            continue
        step_id = str(step.get("stepId") or f"step-{index}").strip()
        params = step.get("params") if isinstance(step.get("params"), dict) else {}
        evidence_type = str(params.get("evidenceType") or "checkpoint_screenshot").strip()
        evidence_key = str(params.get("evidenceKey") or step_id).strip()
        plan_steps[step_id] = {
            "stageKey": stage_by_step_id.get(step_id, "all"),
            "evidenceType": evidence_type,
            "evidenceKey": evidence_key,
            "sequenceNo": max(int(params.get("sequenceNo") or 1), 1),
            "required": bool(params.get("required", False)),
        }
    return {"version": 1, "steps": plan_steps, "stages": stages_payload}


class ConfigurationTaskRunService:
    """配置任务运行服务；不复制浏览器执行逻辑，只编排版本快照和 Agent 命令。"""

    @staticmethod
    def _operator(current_user: CurrentUserModel) -> str:
        """提取当前用户名，用于审计字段。"""
        user = current_user.user
        return user.user_name if user else "system"

    @classmethod
    async def _prepare_run(
        cls,
        db: AsyncSession,
        task_id: int,
        model: TaskRunCreateModel,
        operator: str,
    ) -> tuple[Any, str, str, dict[str, Any], str]:
        """运行前置段：校验任务、Agent、版本，冻结快照并创建运行记录和 run_case 消息。

        全程在事件循环内以 await 完成（DAO 已异步化）；commit 后 ORM 属性会过期，
        因此方法内 refresh 回读并构造 run_case 消息（普通值），调用方不再触碰 ORM。
        :return: (运行实体, agent_code, run_id, run_case 消息, 错误文本)；成功时错误文本为空串。
        """
        task = await ConfigurationTaskDao.get_task(db, task_id)
        if not task:
            return None, "", "", {}, "任务不存在"
        if task.status != "ACTIVE":
            return None, "", "", {}, f"任务当前状态不允许运行：{task.status}"

        agent_code = (model.agent_code or task.agent_code or "").strip()
        agent = await AgentDao.get_agent_by_code(db, agent_code)
        if not agent:
            return None, "", "", {}, "Agent 未登记"

        # 同一 Agent 并发租约：已有未完成运行时拒绝新运行，避免多个浏览器
        # 会话在同一 Agent 上互相抢占页面和登录态。
        active_run = await ConfigurationTaskRunDao.get_active_by_agent(db, agent_code)
        if active_run:
            return (
                None,
                "",
                "",
                {},
                f"Agent {agent_code} 存在未完成的运行 {active_run.task_run_id}，请先等待完成或取消",
            )

        version = await cls._resolve_version(db, task, model.version_no)
        if isinstance(version, str):
            return None, "", "", {}, version
        # 调试运行放行草稿：显式 debug_run 且版本为 DRAFT 才允许，正式触发类型
        # （manual/scheduler）仍要求 PUBLISHED，定时与重跑链路行为不变。
        is_debug_run = bool(model.debug_run)
        if is_debug_run:
            if version.status != "DRAFT":
                return None, "", "", {}, f"调试运行仅支持草稿版本，版本 {version.version_no} 当前状态：{version.status}"
        elif version.status != "PUBLISHED":
            return None, "", "", {}, f"版本 {version.version_no} 未发布，不能运行；草稿调试请在版本编辑中勾选调试运行"
        # 按阶段试跑仅调试运行可用：正式运行必须全量执行，避免半量执行被误当正式结果。
        only_stage_keys = list(model.only_stage_keys or [])
        if only_stage_keys and not is_debug_run:
            return None, "", "", {}, "onlyStageKeys 仅调试运行可用；正式运行必须执行全部阶段"

        input_snapshot = await cls._build_input_snapshot(db, version)
        snapshot_error = cls._validate_input_snapshot(task, version, input_snapshot)
        if snapshot_error:
            return None, "", "", {}, snapshot_error

        # 阶段化凭证初始化：收集阶段声明的目标系统 → 查任务系统凭证映射 →
        # 合并各系统凭证登录态（按域合并，同域冲突拒绝），作为浏览器初始化 seed。
        stage_definitions = await ConfigurationTaskStageDao.list_version_stages(db, version.version_id)
        mapping_rows = await ConfigurationTaskCredentialMappingDao.list_by_task(db, task_id)
        # 按阶段试跑：先解析出本轮生效的步骤列表和阶段定义（含空步骤校验），
        # 后续快照冻结/阶段快照/凭证 seed/证据计划/下发消息全部使用生效值。
        effective_steps, effective_stages, stage_filter_error = cls._filter_steps_and_stages_by_stage_keys(
            load_json_list(version.steps_json),
            stage_definitions,
            only_stage_keys,
        )
        if stage_filter_error:
            return None, "", "", {}, stage_filter_error
        merged_seed, seed_error = await cls._merge_stage_credential_seed(
            db, version, effective_stages, mapping_rows
        )
        if seed_error:
            return None, "", "", {}, seed_error

        manual_login_enabled = bool(model.manual_login_enabled)
        manual_login_wait_sec = int(model.manual_login_wait_sec or 120)
        timeout_seconds = int(
            model.timeout_seconds
            or (max(_MANUAL_LOGIN_PREPARE_BASE_SECONDS, manual_login_wait_sec + 600) + 600)
            or RUN_DEFAULT_TIMEOUT_SECONDS
        )
        # 运行级步骤参数覆盖与凭证回写开关：仅作用于本次运行，不写回版本快照。
        default_step_timeout_ms = (
            int(model.default_step_timeout_ms) if model.default_step_timeout_ms else None
        )
        default_step_wait_ms = int(model.default_step_wait_ms) if model.default_step_wait_ms else None
        step_param_apply_mode = model.step_param_apply_mode or "default"
        writeback_credential_enabled = bool(model.writeback_credential_enabled)
        force_refresh_seed_state = bool(model.force_refresh_seed_state)
        # 失败策略：stop=失败后终止（Agent 默认行为）；continue=注入 continueOnFailure
        # 让 Agent 失败后继续执行后续步骤与阶段，失败阶段照常标记失败。
        failure_strategy = model.failure_strategy or "stop"
        # 运行级浏览器/无头覆盖：仅作用于本次运行，不回写版本快照；
        # 未传时沿用版本值，定时任务等既有链路行为不变。
        effective_browser_name = (model.browser_name or version.browser_name or "chromium").strip().lower()
        effective_headless = bool(version.headless) if model.headless is None else bool(model.headless)
        now = datetime.now()
        run_params = {
            "browserName": effective_browser_name,
            "headless": effective_headless,
            # 快照对照：版本原值保留，便于追溯本次运行是否用了运行级覆盖。
            "versionBrowserName": version.browser_name,
            "versionHeadless": bool(version.headless),
            "startUrl": version.start_url,
            "credentialBindingId": version.credential_binding_id or "",
            "variables": {**load_json_object(task.variables_json), **load_json_object(version.variables_json)},
            "manualLoginEnabled": manual_login_enabled,
            "manualLoginWaitSec": manual_login_wait_sec,
            "timeoutSeconds": timeout_seconds,
            "defaultStepTimeoutMs": default_step_timeout_ms,
            "defaultStepWaitMs": default_step_wait_ms,
            "stepParamApplyMode": step_param_apply_mode,
            "writebackCredentialEnabled": writeback_credential_enabled,
            "forceRefreshSeedState": force_refresh_seed_state,
            "failureStrategy": failure_strategy,
            "debugRun": is_debug_run,
            "onlyStageKeys": only_stage_keys,
        }
        if merged_seed:
            # 阶段引用的系统凭证登录态合并结果（可能含多系统多域 cookies/origins）。
            run_params["persistContextSeedState"] = merged_seed
        # 调试运行冻结草稿当时的步骤快照：草稿随后还会编辑，正式运行靠版本不可变
        # 保证可追溯，调试运行必须自持快照，运行记录才能还原"当时到底跑了什么"。
        # 按阶段试跑时冻结的是裁剪后的生效步骤，与实际下发内容一致。
        steps_snapshot_json = _dumps(effective_steps) if is_debug_run else ""
        effective_steps_text = _dumps(effective_steps)
        run = await ConfigurationTaskRunDao.add_run(
            db,
            {
                "task_id": task_id,
                "task_version_id": version.version_id,
                "version_no": version.version_no,
                "agent_code": agent_code,
                "trigger_type": model.trigger_type or "manual",
                "status": "RUNNING",
                "business_status": "RUNNING",
                "evidence_status": "NOT_REQUIRED",
                "evidence_missing_json": "[]",
                "input_snapshot_json": _dumps(input_snapshot),
                "run_params_json": _dumps(run_params),
                "steps_snapshot_json": steps_snapshot_json,
                "started_at": now,
                "create_by": operator,
                "create_time": now,
                "update_by": operator,
                "update_time": now,
            },
        )
        await db.commit()
        # commit 后属性已过期，refresh 回读一次完成消息构造，后续只用普通值。
        await db.refresh(run)
        # 阶段快照：按阶段试跑时只快照选中阶段（按原顺序），未选阶段不创建记录；
        # WRITE 阶段创建即挂起审批。放在 run_case 消息构造之前，保证事件处理时阶段已存在。
        await ConfigurationTaskStageService.snapshot_run_stages(
            db, run, version, stage_definitions=effective_stages, steps_text=effective_steps_text
        )
        run_params["evidencePlan"] = _build_evidence_plan(
            effective_steps,
            await ConfigurationTaskStageService.list_run_stage_entities(db, run.task_run_id),
        )
        await ConfigurationTaskRunDao.update_run(db, run.task_run_id, {"run_params_json": _dumps(run_params)})
        await db.commit()
        message = cls._build_run_case_message(
            run,
            task,
            version,
            run_params,
            manual_login_enabled=manual_login_enabled,
            manual_login_wait_sec=manual_login_wait_sec,
            effective_steps_text=effective_steps_text,
        )
        run_id = str(run.task_run_id)
        logger.info(
            f"创建配置任务运行，task_run_id={run_id}，task_id={task_id}，"
            f"version_no={version.version_no}，version_status={version.status}，"
            f"debug_run={is_debug_run}，agent_code={agent_code}，"
            f"manual_login={manual_login_enabled}，timeout_seconds={timeout_seconds}，operator={operator}"
        )
        return run, agent_code, run_id, message, ""

    @classmethod
    async def create_run_and_execute(
        cls,
        db: AsyncSession,
        task_id: int,
        model: TaskRunCreateModel,
        current_user: CurrentUserModel,
        inline_dispatch: bool = False,
    ) -> TaskRunServiceResult:
        """创建运行实例并执行：冻结版本快照后立即返回（web）或等终态后返回（定时）。

        下发模式由 inline_dispatch 决定：
        - False（默认，web 手动触发）：运行创建后 asyncio.create_task 后台下
          发 run_case，HTTP 请求立即返回。FastAPI 进程的事件循环在响应后仍然
          存活，后台协程能跑完。
        - True（定时触发，Celery worker）：在当前协程内联等待下发与终态落库
          后才返回。Celery 的执行模型是 asyncio.run(临时循环)，主协程返回即
          关循环并取消所有未完成任务——后台模式在这里会刚建完 RUNNING 记录
          就被腰斩，运行永远卡"执行中"（2026-10-22 prod 实锤）；内联等待则
          保证终态在循环关闭前落库。

        配置任务执行通常持续数分钟，HTTP 同步等待会触发前端超时；请求作用域
        内只做校验+建 RUNNING 记录。后台/内联任务使用独立 AsyncSessionLocal
        会话（请求会话随响应关闭），终态由下发任务或 Agent 事件链路落库，
        二者幂等（终态不回退守卫）。
        """
        operator = cls._operator(current_user)
        run, agent_code, run_id, message, prepare_error = await cls._prepare_run(
            db,
            task_id,
            model,
            operator,
        )
        if prepare_error:
            return TaskRunServiceResult(False, prepare_error)

        manual_login_enabled = bool(model.manual_login_enabled)
        manual_login_wait_sec = int(model.manual_login_wait_sec or 120)
        timeout_seconds = int(
            model.timeout_seconds
            or (max(_MANUAL_LOGIN_PREPARE_BASE_SECONDS, manual_login_wait_sec + 600) + 600)
            or RUN_DEFAULT_TIMEOUT_SECONDS
        )
        # 后台任务持有运行参数快照，请求会话关闭后独立会话内完成下发与终态。
        if inline_dispatch:
            # 定时链路（Celery worker）：内联等待下发与终态，asyncio.run 关循环
            # 前必须完成落库；锁 TTL（默认 3600s）需覆盖运行超时（默认 1800s）。
            await cls._dispatch_run_background(
                task_run_id=run.task_run_id,
                agent_code=agent_code,
                message=message,
                operator=operator,
                manual_login_enabled=manual_login_enabled,
                manual_login_wait_sec=manual_login_wait_sec,
                timeout_seconds=timeout_seconds,
            )
        else:
            background = asyncio.create_task(
                cls._dispatch_run_background(
                    task_run_id=run.task_run_id,
                    agent_code=agent_code,
                    message=message,
                    operator=operator,
                    manual_login_enabled=manual_login_enabled,
                    manual_login_wait_sec=manual_login_wait_sec,
                    timeout_seconds=timeout_seconds,
                )
            )
            background.add_done_callback(cls._log_background_task_exception)
        refreshed = await ConfigurationTaskRunDao.get_run(db, run.task_run_id)
        logger.info(
            f"配置任务运行已创建（{'内联' if inline_dispatch else '后台'}下发）: task_run_id={run.task_run_id}, "
            f"agent_code={agent_code}, manual_login={manual_login_enabled}"
        )
        return TaskRunServiceResult(True, "运行已创建，执行中；请到运行记录查看进度和结果", cls.to_run_model(refreshed))

    @staticmethod
    def _log_background_task_exception(task: "asyncio.Task") -> None:
        """后台下发任务异常兜底日志，避免 unretrieved exception 静默。"""
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.exception(f"配置任务运行后台任务异常退出: error={exc}")

    @classmethod
    async def _dispatch_run_background(
        cls,
        *,
        task_run_id: int,
        agent_code: str,
        message: dict[str, Any],
        operator: str,
        manual_login_enabled: bool,
        manual_login_wait_sec: int,
        timeout_seconds: int,
    ) -> None:
        """后台下发 run_case 并落终态；全程使用独立会话。

        手动登录两阶段第一阶段（prepare）只写等待确认中间态，第二阶段由
        confirm_run 在用户请求作用域内完成；普通运行等待最终响应落终态。
        """
        try:
            # 独立会话走循环感知工厂：本方法在主循环（web 后台任务）与 celery
            # 临时循环（内联等待）两种循环上执行，按当前循环自动选池
            async with loop_bound_session_factory()() as bg_db:
                run = await ConfigurationTaskRunDao.get_run(bg_db, task_run_id)
                if not run:
                    logger.error(f"后台下发失败：运行记录不存在 task_run_id={task_run_id}")
                    return
                try:
                    if manual_login_enabled:
                        # 手动登录两阶段（与 HRM Web 用例域一致）：第一阶段 prepare 打开
                        # 浏览器并停在登录确认闸门，返回的是"等待人工登录"中间态而非执行
                        # 结果；运行保持 RUNNING，由用户确认后走 confirm_run 接口下发
                        # continue_run_case 完成第二阶段。历史上这里把 prepare 的中间态
                        # 响应当最终结果落 SUCCESS，造成"秒回成功但页面未执行"的误判。
                        prepare_timeout = max(_MANUAL_LOGIN_PREPARE_BASE_SECONDS, manual_login_wait_sec + 90)
                        response = await send_message_cross_process(
                            agent_code,
                            {**message, "command": "prepare_run_case"},
                            timeout_seconds=prepare_timeout,
                        )
                    else:
                        response = await send_message_cross_process(
                            agent_code,
                            message,
                            timeout_seconds=timeout_seconds,
                        )
                except Exception as exc:
                    logger.exception(f"配置任务运行下发异常，task_run_id={task_run_id}，error={exc}")
                    await cls._finalize_failure(bg_db, run, "AGENT_SEND_ERROR", str(exc), operator)
                    return

                if response.status_code != AgentResponseEnum.SUCCESS.value:
                    await cls._finalize_failure(bg_db, run, "AGENT_SEND_FAILED", response.message, operator)
                    return

                if manual_login_enabled:
                    # prepare 阶段只校验"浏览器已就绪、等待确认"的中间态，不在此判终态。
                    prepare_success, prepare_result, prepare_message = (
                        WebCaseService._extract_webui_run_response(response)
                    )
                    if not prepare_success:
                        await cls._finalize_failure(
                            bg_db,
                            run,
                            "PREPARE_FAILED",
                            prepare_message or "运行准备失败",
                            operator,
                            prepare_result,
                        )
                        return
                    # 中间态快照写入 result_json，运行保持 RUNNING 等待人工确认。
                    waiting_result = dict(prepare_result or {})
                    waiting_result["awaitingManualConfirm"] = True
                    waiting_result["manualLoginStatus"] = "waiting_manual_login"
                    await ConfigurationTaskRunDao.update_run(
                        bg_db,
                        task_run_id,
                        {
                            "result_json": _dumps(waiting_result),
                            "update_by": operator,
                            "update_time": datetime.now(),
                        },
                    )
                    await bg_db.commit()
                    logger.info(
                        f"配置任务运行进入等待人工登录确认: task_run_id={task_run_id}, "
                        f"page_url={waiting_result.get('pageUrl')}"
                    )
                    return

                success, response_result, failure_message = WebCaseService._extract_webui_run_response(response)
                if success:
                    await cls._finalize_success(bg_db, run, response_result, operator)
                else:
                    await cls._finalize_failure(
                        bg_db,
                        run,
                        "EXECUTION_FAILED",
                        failure_message or "执行失败",
                        operator,
                        response_result,
                    )
        except Exception as exc:  # noqa: BLE001 后台任务兜底：避免运行滞留 RUNNING
            logger.exception(f"配置任务运行后台执行异常，task_run_id={task_run_id}，error={exc}")
            try:
                # 兜底落库同口径：循环感知工厂独立会话
                async with loop_bound_session_factory()() as bg_db:
                    run = await ConfigurationTaskRunDao.get_run(bg_db, task_run_id)
                    if run and run.status == "RUNNING":
                        await cls._finalize_failure(bg_db, run, "BACKGROUND_ERROR", str(exc), operator)
            except Exception:  # noqa: BLE001 兜底失败只剩日志，孤儿恢复扫描会收敛
                logger.exception(f"配置任务运行后台异常兜底失败，等待孤儿恢复收敛: task_run_id={task_run_id}")

    @classmethod
    async def confirm_run(
        cls,
        db: AsyncSession,
        task_run_id: int,
        current_user: CurrentUserModel,
    ) -> TaskRunServiceResult:
        """手动登录确认继续：下发 continue_run_case 并同步等待最终执行结果。

        仅允许 RUNNING 且结果标记 awaitingManualConfirm 的运行确认；确认后
        awaitManualConfirm 标记清除，终态由 Agent 最终响应或事件链路落库。
        """
        operator = cls._operator(current_user)
        run = await ConfigurationTaskRunDao.get_run(db, task_run_id)
        if not run:
            return TaskRunServiceResult(False, "运行记录不存在")
        if run.status != "RUNNING":
            return TaskRunServiceResult(False, f"当前运行不处于可确认状态：{run.status}")
        result_payload = load_json_object(run.result_json)
        if not isinstance(result_payload, dict) or result_payload.get("awaitingManualConfirm") is not True:
            return TaskRunServiceResult(False, "当前运行未处于等待人工登录确认状态")
        agent_code = run.agent_code
        if not agent_code:
            return TaskRunServiceResult(False, "运行记录缺少执行 Agent，无法确认继续")

        # 清除等待标记并记录确认人，避免确认请求重复下发时重复触发。
        result_payload["awaitingManualConfirm"] = False
        result_payload["manualLoginStatus"] = "confirmed"
        await ConfigurationTaskRunDao.update_run(
            db,
            run.task_run_id,
            {
                "result_json": _dumps(result_payload),
                "update_by": operator,
                "update_time": datetime.now(),
            },
        )
        await db.commit()

        try:
            # 确认继续后的执行可能持续较长时间，沿用运行默认超时。
            response = await send_message_cross_process(
                agent_code,
                {
                    "requestType": 3,
                    "command": "continue_run_case",
                    "webCaseRunId": int(run.task_run_id),
                },
                timeout_seconds=RUN_DEFAULT_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.exception(f"配置任务运行确认继续下发异常，task_run_id={task_run_id}，error={exc}")
            return await cls._finalize_failure(db, run, "AGENT_SEND_ERROR", str(exc), operator)
        if response.status_code != AgentResponseEnum.SUCCESS.value:
            return await cls._finalize_failure(db, run, "AGENT_SEND_FAILED", response.message, operator)

        success, response_result, failure_message = WebCaseService._extract_webui_run_response(response)
        if success:
            return await cls._finalize_success(db, run, response_result, operator)
        return await cls._finalize_failure(
            db,
            run,
            "EXECUTION_FAILED",
            failure_message or "执行失败",
            operator,
            response_result,
        )

    @classmethod
    async def _resolve_version(cls, db: AsyncSession, task: ConfigurationTask, version_no: int | None):
        """按版本号或任务当前版本解析执行版本；未发布当前版本时返回错误文本。"""
        if version_no:
            version = await ConfigurationTaskVersionDao.get_by_task_and_no(db, task.task_id, version_no)
            if not version:
                return f"版本 {version_no} 不存在"
            return version
        current_version_id = task.current_version_id
        if not current_version_id:
            return "任务没有已发布的版本"
        version = await ConfigurationTaskVersionDao.get_version(db, int(current_version_id))
        if not version:
            return "任务当前版本不存在"
        return version

    @staticmethod
    def _filter_steps_and_stages_by_stage_keys(
        steps: list[dict[str, Any]],
        stage_definitions: list[Any],
        only_stage_keys: list[str],
    ) -> tuple[list[dict[str, Any]], list[Any], str]:
        """按阶段 key 裁剪本轮生效的步骤列表和阶段定义（仅调试运行的按阶段试跑）。

        裁剪规则：
        - only_stage_keys 为空：全量返回，行为不变；
        - 版本未声明阶段时禁止按阶段试跑（无阶段边界可裁剪，避免误以为只跑了一部分）；
        - key 必须全部存在，拼错直接报错而不是静默全量；
        - 步骤按原相对顺序保留（阶段之间可能有共享/交错索引），同一阶段的
          step_ids 关联不受索引变化影响（稳定 stepId 是唯一关联键）；
        - 保留阶段必须至少覆盖一个生效步骤，否则报错（空阶段无法执行）。
        :return: (生效步骤列表, 生效阶段定义列表, 错误文本)；成功时错误文本为空串。
        """
        if not only_stage_keys:
            return steps, list(stage_definitions or []), ""
        if not stage_definitions:
            return [], [], "版本未切分阶段，无法按阶段试跑；请先在阶段编辑器中切分阶段"
        key_set = set(only_stage_keys)
        existing_keys = {str(stage.stage_key or "") for stage in stage_definitions}
        unknown = [key for key in only_stage_keys if key not in existing_keys]
        if unknown:
            known = "、".join(sorted(existing_keys))
            return [], [], f"阶段不存在：{'、'.join(unknown[:5])}；该版本已有阶段：{known}"

        # 先按原阶段顺序保留选中阶段的定义（试跑顺序与版本阶段顺序一致）。
        selected_stages = [
            stage for stage in stage_definitions if str(stage.stage_key or "") in key_set
        ]
        # 生效步骤 = 各选中阶段步骤的并集，按原步骤顺序排列；
        # 同一 stepId 只保留一次（正常切分不重叠，防御阶段配置重叠时下发重复步骤）。
        selected_step_ids: set[str] = set()
        for stage in selected_stages:
            for step_id in load_json_list(getattr(stage, "step_ids_json", "[]")):
                text = str(step_id or "").strip()
                if text:
                    selected_step_ids.add(text)
        if not selected_step_ids:
            return [], [], "选中阶段未关联任何步骤，无法试跑；请检查阶段切分"
        effective_steps = [
            step
            for step in steps
            if isinstance(step, dict) and str(step.get("stepId") or "").strip() in selected_step_ids
        ]
        if not effective_steps:
            return [], [], "选中阶段关联的步骤在版本步骤列表中不存在，请重新切分阶段"
        # 保留阶段必须真正覆盖生效步骤：step_ids 引用与步骤集合可能失配（幽灵引用），
        # 空阶段下发后 Agent 无步骤可执行，运行必然悬空。
        effective_ids = {str(step.get("stepId") or "").strip() for step in effective_steps}
        empty_stages = []
        for stage in selected_stages:
            stage_step_ids = {str(item) for item in load_json_list(getattr(stage, "step_ids_json", "[]")) if item}
            if not (stage_step_ids & effective_ids):
                empty_stages.append(str(stage.stage_key or ""))
        if empty_stages:
            return [], [], f"阶段 {'、'.join(empty_stages[:5])} 未覆盖任何步骤，请重新切分后再试跑"
        return effective_steps, selected_stages, ""

    @classmethod
    async def _build_input_snapshot(cls, db: AsyncSession, version: ConfigurationTaskVersion) -> dict[str, Any]:
        """把版本输入绑定复制为资源快照，记录资源元数据摘要。"""
        snapshot: dict[str, Any] = {}
        bindings = load_json_object(version.input_bindings_json)
        for file_key, resource_ids in bindings.items():
            entries = []
            for resource_id_text in resource_ids:
                try:
                    resource_id_int = int(resource_id_text)
                except (TypeError, ValueError):
                    continue
                resource = await ResourceDao.get_resource(db, resource_id_int)
                if not resource:
                    entries.append({"resourceId": resource_id_text, "status": "MISSING"})
                    continue
                entries.append(
                    {
                        "resourceId": str(resource.resource_id),
                        "version": resource.version,
                        "fileSize": resource.file_size,
                        "sha256": resource.sha256,
                        "originalFileName": resource.original_file_name,
                        "agentCode": resource.agent_code,
                        "status": resource.status,
                    }
                )
            snapshot[file_key] = entries
        return snapshot

    @classmethod
    def _validate_input_snapshot(
        cls,
        task: ConfigurationTask,
        version: ConfigurationTaskVersion,
        snapshot: dict[str, Any],
    ) -> str:
        """校验快照中的资源必须 READY 且归属执行 Agent，返回错误文本或空串。"""
        for file_key, entries in snapshot.items():
            for entry in entries:
                if entry.get("status") == "MISSING":
                    return f"fileKey {file_key} 绑定的资源不存在"
                if entry.get("status") != "READY":
                    return f"fileKey {file_key} 绑定的资源未就绪：{entry.get('status')}"
                if entry.get("agentCode") != task.agent_code:
                    return f"fileKey {file_key} 绑定的资源不属于执行Agent"
        return ""

    @classmethod
    def _build_run_case_message(
        cls,
        run: ConfigurationTaskRun,
        task: ConfigurationTask,
        version: ConfigurationTaskVersion,
        run_params: dict[str, Any],
        *,
        manual_login_enabled: bool = False,
        manual_login_wait_sec: int = 120,
        effective_steps_text: str = "",
    ) -> dict[str, Any]:
        """构造 run_case 消息；输入绑定注入 runtimeOptions.resourceBindings。

        effective_steps_text 是运行创建时冻结的生效步骤 JSON（按阶段试跑后）；
        未传时回退读版本 steps_json（全量运行）。
        注意：必须在 run_in_threadpool 的同步段内调用（本方法读取 ORM 属性）。
        """
        resource_bindings: dict[str, list[str]] = {}
        for file_key, entries in load_json_object(run.input_snapshot_json).items():
            ids = [str(entry.get("resourceId")) for entry in entries if entry.get("resourceId")]
            if ids:
                resource_bindings[file_key] = ids
        steps = load_json_list(effective_steps_text) if effective_steps_text else load_json_list(version.steps_json)
        # 浏览器/无头用 run_params 的生效值（含运行级覆盖）；run_params 在运行创建时
        # 已冻结，这里不再直读 version.browser_name，保证下发与运行记录一致。
        browser_name = str(run_params.get("browserName") or version.browser_name or "chromium")
        headless = bool(run_params.get("headless", version.headless))
        case_data = {
            "caseName": f"配置任务-{task.task_name}-v{version.version_no}-run{run.task_run_id}",
            "startUrl": version.start_url,
            "browserName": browser_name,
            "headless": headless,
            "steps": steps,
        }
        runtime_options = {
            "browserName": browser_name,
            "headless": headless,
            "variables": run_params.get("variables") or {},
            "resourceBindings": resource_bindings,
            "evidencePlan": run_params.get("evidencePlan") or {"version": 1, "steps": {}, "stages": {}},
            "agentCode": run.agent_code,
            "manualLoginEnabled": manual_login_enabled,
            "manualLoginWaitSec": manual_login_wait_sec,
            "manualLoginRequireConfirm": True,
        }
        if run_params.get("credentialBindingId"):
            runtime_options["credentialBindingId"] = run_params["credentialBindingId"]
            runtime_options["stateSourceType"] = "credential"
        else:
            runtime_options["stateSourceType"] = "none"
        # 阶段化凭证初始化：阶段引用的系统凭证登录态合并 seed 下发（结构与 web_case
        # 的 runtimeOverrides 语义一致，Agent 端合并进生效 runtime 后按域注入 context）。
        if run_params.get("persistContextSeedState"):
            runtime_options["runtimeOverrides"] = {
                **(runtime_options.get("runtimeOverrides") or {}),
                "persistContextSeedState": run_params["persistContextSeedState"],
            }
        if run_params.get("forceRefreshSeedState"):
            runtime_options["forceRefreshSeedState"] = True
        # 失败策略：continue 时注入 continueOnFailure（Agent 既有能力），
        # 步骤失败后继续执行后续步骤与阶段，失败阶段照常标记失败。
        if run_params.get("failureStrategy") == "continue":
            runtime_options["continueOnFailure"] = True
        # 运行级步骤参数覆盖：default 模式走 Agent 既有解析链（步骤值优先）；
        # force 模式下发 Override 键，Agent 端将其置于解析链最前强制覆盖所有步骤。
        if run_params.get("stepParamApplyMode") == "force":
            if run_params.get("defaultStepTimeoutMs"):
                runtime_options["stepTimeoutOverride"] = run_params["defaultStepTimeoutMs"]
            if run_params.get("defaultStepWaitMs"):
                runtime_options["stepThinkTimeOverride"] = run_params["defaultStepWaitMs"]
        else:
            if run_params.get("defaultStepTimeoutMs"):
                runtime_options["stepTimeoutMs"] = run_params["defaultStepTimeoutMs"]
            if run_params.get("defaultStepWaitMs"):
                runtime_options["stepThinkTimeMs"] = run_params["defaultStepWaitMs"]
        return {
            "requestType": 3,
            "command": "run_case",
            # 事件与停止命令统一使用 webCaseRunId 数字键；Agent 事件上报与
            # 取消命令均按该字段解析，服务端按它路由到配置任务运行表。
            "webCaseRunId": int(run.task_run_id),
            "taskRunId": str(run.task_run_id),
            "caseData": case_data,
            "runtimeOptions": runtime_options,
        }

    @classmethod
    async def _finalize_success(
        cls,
        db: AsyncSession,
        run: ConfigurationTaskRun,
        response_result: dict[str, Any],
        operator: str,
    ) -> TaskRunServiceResult:
        """运行成功终态落库并返回响应模型（事件循环内 await 完成）。"""
        now = datetime.now()
        duration_ms = int((now - (run.started_at or now)).total_seconds() * 1000)
        await ConfigurationTaskRunDao.update_run(
            db,
            run.task_run_id,
            {
                "status": "SUCCESS",
                "business_status": "SUCCESS",
                "result_json": _dumps(response_result),
                "error_code": "",
                "error_message": "",
                "ended_at": now,
                "duration_ms": duration_ms,
                "update_by": operator,
            },
        )
        await ConfigurationTaskEvidenceStatusService.refresh_run_and_stages(
            db,
            run.task_run_id,
            commit=False,
        )
        await db.commit()
        refreshed = await ConfigurationTaskRunDao.get_run(db, run.task_run_id)
        logger.info(f"配置任务运行成功，task_run_id={run.task_run_id}，duration_ms={duration_ms}")
        return TaskRunServiceResult(True, "运行成功", cls.to_run_model(refreshed))

    @classmethod
    async def _finalize_failure(
        cls,
        db: AsyncSession,
        run: ConfigurationTaskRun,
        error_code: str,
        error_message: str,
        operator: str,
        response_result: dict[str, Any] | None = None,
    ) -> TaskRunServiceResult:
        """运行失败终态落库并返回响应模型；错误消息截断保存。"""
        now = datetime.now()
        duration_ms = int((now - (run.started_at or now)).total_seconds() * 1000)
        safe_message = (error_message or "运行失败")[:2000]
        update_values: dict[str, Any] = {
            "status": "FAILED",
            "business_status": "FAILED",
            "error_code": error_code,
            "error_message": safe_message,
            "ended_at": now,
            "duration_ms": duration_ms,
            "update_by": operator,
        }
        if response_result:
            update_values["result_json"] = _dumps(response_result)
        await ConfigurationTaskRunDao.update_run(db, run.task_run_id, update_values)
        await ConfigurationTaskEvidenceStatusService.refresh_run_and_stages(
            db,
            run.task_run_id,
            commit=False,
        )
        await db.commit()
        refreshed = await ConfigurationTaskRunDao.get_run(db, run.task_run_id)
        logger.warning(
            f"配置任务运行失败，task_run_id={run.task_run_id}，error_code={error_code}，message={safe_message[:200]}"
        )
        return TaskRunServiceResult(False, safe_message, cls.to_run_model(refreshed))

    @classmethod
    async def stop_run(
        cls,
        db: AsyncSession,
        task_run_id: int,
        model: TaskRunStopModel,
        current_user: CurrentUserModel,
    ) -> TaskRunServiceResult:
        """停止运行：向 Agent 发送 stop_run_case，并把本地状态收敛为 CANCELLED。

        Agent 未连接或已结束时同样收敛本地状态，保证取消操作幂等。
        """
        operator = cls._operator(current_user)
        run, agent_code, stop_error = await cls._prepare_stop(db, task_run_id, operator)
        if stop_error:
            return TaskRunServiceResult(False, stop_error)

        reason = (model.reason or "").strip() or "用户手动停止配置任务运行"
        try:
            response = await send_message_cross_process(
                agent_code,
                {
                    "requestType": 3,
                    "command": "stop_run_case",
                    "webCaseRunId": int(run.task_run_id),
                    "reason": reason,
                },
                timeout_seconds=30,
            )
        except Exception as exc:
            logger.warning(f"停止配置任务运行时下发失败，将直接收敛本地状态: task_run_id={task_run_id}, error={exc}")
            return await cls._finalize_cancelled(db, run, reason, operator)
        if response.status_code != AgentResponseEnum.SUCCESS.value:
            # Agent 拒绝或会话已变化：运行可能已结束，本地仍收敛为 CANCELLED 保持幂等。
            logger.warning(
                f"停止配置任务运行 Agent 返回失败，仍收敛本地状态: task_run_id={task_run_id}, "
                f"message={response.message}"
            )
        return await cls._finalize_cancelled(db, run, reason, operator)

    @classmethod
    async def _prepare_stop(cls, db: AsyncSession, task_run_id: int, operator: str):
        """查询待停止运行并校验状态；返回 (运行实体, agent_code, 错误文本)。"""
        del operator
        run = await ConfigurationTaskRunDao.get_run(db, task_run_id)
        if not run:
            return None, "", "运行记录不存在"
        if run.status in RUN_TERMINAL_STATUSES:
            return None, "", f"运行已结束，无需停止：{run.status}"
        return run, run.agent_code, ""

    @classmethod
    async def _finalize_cancelled(
        cls,
        db: AsyncSession,
        run: ConfigurationTaskRun,
        reason: str,
        operator: str,
    ) -> TaskRunServiceResult:
        """取消终态落库；状态不回退已完成的运行。"""
        now = datetime.now()
        duration_ms = int((now - (run.started_at or now)).total_seconds() * 1000)
        await ConfigurationTaskRunDao.update_run(
            db,
            run.task_run_id,
            {
                "status": "CANCELLED",
                "business_status": "CANCELLED",
                "error_code": "RUN_CANCELLED",
                "error_message": reason[:2000],
                "ended_at": now,
                "duration_ms": duration_ms,
                "update_by": operator,
            },
        )
        await ConfigurationTaskEvidenceStatusService.refresh_run_and_stages(
            db,
            run.task_run_id,
            commit=False,
        )
        await db.commit()
        refreshed = await ConfigurationTaskRunDao.get_run(db, run.task_run_id)
        logger.warning(f"配置任务运行已取消: task_run_id={run.task_run_id}, operator={operator}, reason={reason}")
        return TaskRunServiceResult(True, "运行已取消", cls.to_run_model(refreshed))

    @classmethod
    async def _advance_stage_by_step(cls, db: AsyncSession, task_run_id: int, step_payload: dict[str, Any]) -> None:
        """按稳定步骤身份推进阶段，并依据阶段内全部步骤结果判定终态。

        新事件优先使用 stepId；旧 Agent 只提供展示用 stepIndex 时，先按当前
        Agent 的 1-based 索引转换为 0-based，再兼容旧的 0-based 事件。阶段只在
        所有步骤都已成功/跳过时成功，单个步骤的重复或乱序事件不能提前结束阶段。
        """
        try:
            stage_rows = await ConfigurationTaskStageDao.list_run_stages(db, task_run_id)
            if not stage_rows:
                return
            step_id = str(step_payload.get("stepId") or step_payload.get("step_id") or "").strip()
            raw_index = step_payload.get("stepIndex")
            if raw_index is None:
                raw_index = step_payload.get("step_index")
            try:
                display_index = int(raw_index) if raw_index is not None else None
            except (TypeError, ValueError):
                display_index = None
            status = str(step_payload.get("status") or "").strip().lower()

            target = None
            for stage in stage_rows:
                stage_step_ids = [str(item) for item in load_json_list(stage.step_ids_json) if item]
                stage_indexes = [int(item) for item in load_json_list(stage.step_range_json)]
                if step_id and stage_step_ids:
                    if step_id in stage_step_ids:
                        target = stage
                        break
                    continue
                if display_index is None:
                    continue
                # 当前 Agent 上报的是 1-based 展示索引；只有无法转换时才
                # 回退到历史 0-based 事件，避免阶段映射静默错位。
                candidates = [display_index - 1, display_index]
                matched_index = next((item for item in candidates if item in stage_indexes), None)
                if matched_index is not None:
                    target = stage
                    break
                if not stage_indexes and len(stage_rows) == 1:
                    target = stage
                    break

            if target is None:
                if step_id or display_index is not None:
                    logger.warning(
                        f"步骤事件无法映射运行阶段: task_run_id={task_run_id}, "
                        f"step_id={step_id}, step_index={display_index}"
                    )
                return
            if target.status in {"SUCCESS", "FAILED", "SKIPPED", "CANCELLED"}:
                return

            if status in {"failed", "failure", "error"}:
                # 登录失效启发式检测：失败页 URL / 错误信息命中登录特征时追加提示，
                # 便于用户手动登录或更新凭证后重跑。
                stage_error_message = cls._annotate_login_failure_hint(
                    str(step_payload.get("errorMessage") or "步骤执行失败"),
                    str(step_payload.get("pageUrl") or ""),
                )
                await ConfigurationTaskStageService.mark_stage_finished(
                    db,
                    target.run_stage_id,
                    False,
                    {"lastStep": step_payload},
                    error_code="STEP_FAILED",
                    error_message=stage_error_message,
                )
                return
            if status not in {"passed", "success", "succeeded", "skipped"}:
                if target.status != "RUNNING":
                    await ConfigurationTaskStageService.mark_stage_running(db, target.run_stage_id)
                return

            stage_step_ids = [str(item) for item in load_json_list(target.step_ids_json) if item]
            stage_indexes = [int(item) for item in load_json_list(target.step_range_json)]
            run = await ConfigurationTaskRunDao.get_run(db, task_run_id)
            result_payload = load_json_object(run.result_json if run else "")
            recorded_steps = result_payload.get("steps") if isinstance(result_payload, dict) else []
            if not isinstance(recorded_steps, list):
                recorded_steps = []
            recorded_steps = [item for item in recorded_steps if isinstance(item, dict)] + [step_payload]

            def _step_matches(item: dict[str, Any], expected_id: str, expected_index: int | None) -> bool:
                item_id = str(item.get("stepId") or item.get("step_id") or "").strip()
                if expected_id and item_id:
                    return item_id == expected_id
                item_index = item.get("stepIndex")
                if item_index is None:
                    item_index = item.get("step_index")
                try:
                    item_index_int = int(item_index) if item_index is not None else None
                except (TypeError, ValueError):
                    item_index_int = None
                if expected_index is None or item_index_int is None:
                    return False
                return item_index_int in {expected_index, expected_index + 1}

            expected_steps: list[tuple[str, int | None]] = []
            if stage_step_ids:
                expected_steps = [(item, None) for item in stage_step_ids]
            else:
                expected_steps = [("", item) for item in stage_indexes]
            if not expected_steps:
                if target.status != "RUNNING":
                    await ConfigurationTaskStageService.mark_stage_running(db, target.run_stage_id)
                return

            all_finished = True
            for expected_id, expected_index in expected_steps:
                matches = [
                    item for item in recorded_steps if _step_matches(item, expected_id, expected_index)
                ]
                latest = matches[-1] if matches else None
                latest_status = str((latest or {}).get("status") or "").strip().lower()
                if latest_status in {"failed", "failure", "error"}:
                    await ConfigurationTaskStageService.mark_stage_finished(
                        db,
                        target.run_stage_id,
                        False,
                        {"lastStep": latest},
                        error_code="STEP_FAILED",
                        error_message=str((latest or {}).get("errorMessage") or "步骤执行失败"),
                    )
                    return
                if latest_status not in {"passed", "success", "succeeded", "skipped"}:
                    all_finished = False
                    break
            if all_finished:
                await ConfigurationTaskStageService.mark_stage_finished(
                    db,
                    target.run_stage_id,
                    True,
                    {"lastStep": step_payload},
                )
            elif target.status != "RUNNING":
                await ConfigurationTaskStageService.mark_stage_running(db, target.run_stage_id)
        except Exception as exc:
            logger.warning(f"步骤阶段映射失败（不影响事件处理）: task_run_id={task_run_id}, error={exc}")

    @staticmethod
    def _cookie_domain_matches(cookie_domain: str, host: str) -> bool:
        """判断 origin 主机是否落在 cookie 域内（后缀匹配，用于同域冲突判定）。"""
        cookie_domain = cookie_domain.lstrip(".").lower()
        host = host.lower()
        return host == cookie_domain or host.endswith(f".{cookie_domain}")

    @classmethod
    async def _merge_stage_credential_seed(
        cls,
        db: AsyncSession,
        version: ConfigurationTaskVersion,
        stage_definitions: list,
        mapping_rows: list,
    ) -> tuple[dict[str, Any] | None, str]:
        """合并阶段引用的系统凭证登录态为单一浏览器初始化 seed。

        规则：
        - 阶段声明了 system_key 但任务映射缺失/未绑定 → 阻断（避免意外使用错误登录态）；
        - 合并集合 = 各阶段映射的凭证绑定（去重）+ 版本默认绑定（若有）；
        - 同一 cookie 域 / origin 出现在两个不同绑定时视为冲突 → 阻断并列出来源；
        - 单个凭证没有登录态（allow_empty_state）时跳过，阶段执行时靠手动登录。
        :return: (merged_seed, "") 或 (None, 错误信息)。
        """
        mapping = {
            (row.system_key or "").strip(): (row.credential_binding_id or "").strip()
            for row in mapping_rows
        }
        missing: list[str] = []
        binding_sources: dict[str, set[str]] = {}
        for stage in stage_definitions:
            key = (stage.system_key or "").strip()
            if not key:
                continue
            binding_id = mapping.get(key, "")
            if not binding_id:
                missing.append(f"阶段[{stage.stage_name or stage.stage_key}] 的系统[{key}] 未配置凭证映射")
                continue
            binding_sources.setdefault(binding_id, set()).add(key)
        if missing:
            return None, "；".join(missing) + "。请先在「凭证映射」中补齐"

        version_binding = (version.credential_binding_id or "").strip()
        if version_binding:
            binding_sources.setdefault(version_binding, set()).add("版本默认")

        merged_cookies: list[dict[str, Any]] = []
        merged_origins: list[dict[str, Any]] = []
        cookie_domain_owner: dict[str, str] = {}
        origin_owner: dict[str, str] = {}
        conflicts: list[str] = []
        for binding_id_text, sources in binding_sources.items():
            source_desc = "+".join(sorted(sources))
            try:
                binding_id = int(binding_id_text)
            except (TypeError, ValueError):
                conflicts.append(f"凭证绑定ID不合法：{binding_id_text}（来源 {source_desc}）")
                continue
            try:
                state = await CredentialResolveService.resolve_playwright_storage_state(
                    db, binding_id, allow_empty_state=True
                )
            except Exception as exc:  # noqa: BLE001 凭证解析失败需要反馈给用户
                return None, f"凭证绑定 {binding_id_text}（来源 {source_desc}）解析失败：{exc}"
            if not isinstance(state, dict):
                continue
            for cookie in state.get("cookies") or []:
                if not isinstance(cookie, dict):
                    continue
                domain = str(cookie.get("domain") or "").lstrip(".").lower()
                if not domain:
                    merged_cookies.append(cookie)
                    continue
                owner = cookie_domain_owner.get(domain)
                if owner and owner != binding_id_text:
                    conflicts.append(f"cookie 域 {domain} 同时来自 {owner} 与 {binding_id_text}（来源 {source_desc}）")
                    continue
                cookie_domain_owner.setdefault(domain, binding_id_text)
                merged_cookies.append(cookie)
            for origin_entry in state.get("origins") or []:
                if not isinstance(origin_entry, dict):
                    continue
                origin = str(origin_entry.get("origin") or "").strip()
                if not origin:
                    continue
                origin_key = origin.lower()
                owner = origin_owner.get(origin_key)
                if owner and owner != binding_id_text:
                    conflicts.append(f"origin {origin} 同时来自 {owner} 与 {binding_id_text}（来源 {source_desc}）")
                    continue
                origin_owner.setdefault(origin_key, binding_id_text)
                merged_origins.append(origin_entry)
        if conflicts:
            return (
                None,
                "多凭证登录态存在同域冲突：" + "；".join(sorted(set(conflicts))[:5]) +
                "。请调整阶段的目标系统或版本默认绑定",
            )
        if not merged_cookies and not merged_origins:
            return None, ""
        return {"cookies": merged_cookies, "origins": merged_origins}, ""

    @staticmethod
    def _looks_like_login_failure(page_url: str, error_message: str) -> bool:
        """启发式判断失败是否疑似登录失效：失败页 URL 或错误信息命中登录特征。"""
        url = (page_url or "").lower()
        message = (error_message or "").lower()
        if any(flag in url for flag in _LOGIN_PAGE_URL_FLAGS):
            return True
        return any(flag in message for flag in _LOGIN_PAGE_MESSAGE_FLAGS)

    @classmethod
    def _annotate_login_failure_hint(
        cls, error_message: str, page_url: str = ""
    ) -> str:
        """失败信息追加登录失效提示；命中特征时前缀提示，便于用户手动登录后重跑。"""
        message = (error_message or "").strip()
        if cls._looks_like_login_failure(page_url, message):
            return f"疑似登录失效，请手动登录或更新凭证后重跑。{message}".strip()
        return message

    @classmethod
    async def _writeback_credential_after_finish(
        cls, db: AsyncSession, run: ConfigurationTaskRun, payload: dict[str, Any]
    ) -> None:
        """运行结束后按开关回写最终浏览器状态到版本绑定的统一凭证。

        安全边界：绑定必须 writeback_enabled 且非 shared_read（回写服务内校验），
        回写失败只记日志，不影响运行终态与证据状态。
        """
        try:
            run_params = load_json_object(run.run_params_json)
            binding_id_text = str(run_params.get("credentialBindingId") or "").strip()
            if not binding_id_text:
                logger.debug(f"配置任务运行未绑定凭证，跳过回写: task_run_id={run.task_run_id}")
                return
            runtime_debug = payload.get("runtimeDebug") or payload.get("runtime_debug") or {}
            if not isinstance(runtime_debug, dict):
                runtime_debug = {}
            final_state = (
                runtime_debug.get("persistContextFinalState")
                or runtime_debug.get("persist_context_final_state")
            )
            if not isinstance(final_state, dict) or not final_state:
                logger.info(
                    f"配置任务运行结束事件缺少最终浏览器状态，跳过回写: task_run_id={run.task_run_id}"
                )
                return
            binding_id = int(binding_id_text)
            binding = await CredentialDao.get_binding(db, binding_id)
            if not binding:
                logger.info(f"配置任务运行回写跳过：凭证绑定不存在 binding_id={binding_id}")
                return
            # 期望版本号取自凭证（auth_credential.revision）而不是绑定：绑定表没有
            # revision 列，此前误用 binding.revision 恒抛 AttributeError 被下方
            # except 吞掉，导致配置任务自动回写从未成功且无审计痕迹。
            credential = await CredentialDao.get_credential(db, binding.credential_id)
            if not credential:
                logger.info(f"配置任务运行回写跳过：绑定的凭证不存在 credential_id={binding.credential_id}")
                return
            # 回写的是 Agent 上报的最终浏览器状态（persistContextFinalState），
            # 与 Agent 本地状态缓存文件无关；配置任务链路不启用本地缓存
            # （persistContextPath 恒为空），这里与 HRM 录制域一致直接放行该项检查。
            model = CredentialWritebackModel(
                expected_revision=int(credential.revision or 1),
                storage_state=final_state,
                local_cache_enabled=True,
            )
            operator = run.update_by or run.create_by or "system"
            result = await CredentialWritebackService.writeback_storage_state(db, binding_id, model, operator)
            logger.info(
                f"配置任务运行凭证回写: task_run_id={run.task_run_id}, binding_id={binding_id}, "
                f"success={result.get('success')}, message={result.get('message')}"
            )
        except Exception as exc:  # noqa: BLE001 回写失败不影响运行终态
            logger.warning(f"配置任务运行凭证回写异常: task_run_id={run.task_run_id}, error={exc}")

    @classmethod
    async def handle_agent_run_event(cls, db: AsyncSession, agent_code: str, message_data: dict[str, Any]) -> bool:
        """处理配置任务运行的实时事件（web_run_step/status/error/finished）。

        Agent 事件按 webCaseRunId 上报；该 ID 在配置任务运行与 Web 用例运行之间
        可能冲突（不同表各自的 Snowflake/自增 ID），因此只有当 ID 命中配置任务
        运行表且 Agent 一致时才按配置任务处理，否则交回调用方走 Web 用例链路。
        :return: True 表示本事件属于配置任务运行并已处理。
        """
        payload = message_data.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        raw_run_id = (
            message_data.get("webCaseRunId")
            or message_data.get("web_case_run_id")
            or payload.get("webCaseRunId")
            or payload.get("web_case_run_id")
        )
        try:
            run_id_int = int(raw_run_id)
        except (TypeError, ValueError):
            return False
        run = await ConfigurationTaskRunDao.get_run(db, run_id_int)
        if not run or run.agent_code != agent_code:
            return False
        if run.status in RUN_TERMINAL_STATUSES:
            # 终态运行不回退；同步返回路径已写过终态，事件只做日志。
            logger.debug(f"配置任务运行已是终态，忽略迟到事件: task_run_id={run_id_int}")
            return True

        message_type = str(message_data.get("type") or "").strip().lower()
        now = datetime.now()
        result_payload = load_json_object(run.result_json)
        if not isinstance(result_payload, dict):
            result_payload = {}

        def _attach_common() -> None:
            """把事件通用字段合并进结果 JSON。"""
            phase = str(payload.get("phase") or "").strip().lower()
            if phase:
                result_payload["runPhase"] = phase
            if payload.get("pageUrl"):
                result_payload["pageUrl"] = payload.get("pageUrl")
            progress = payload.get("progress")
            if isinstance(progress, dict):
                result_payload["progress"] = progress
            current_step = payload.get("currentStep")
            if isinstance(current_step, dict):
                result_payload["currentStep"] = current_step
            result_payload["lastProgressAt"] = now.isoformat()

        update_values: dict[str, Any] = {"update_by": run.update_by or run.create_by}
        if message_type == "web_run_step":
            _attach_common()
            step_payload = payload.get("step")
            if isinstance(step_payload, dict):
                steps = result_payload.get("steps")
                if not isinstance(steps, list):
                    steps = []
                step_id = step_payload.get("stepId")
                if step_id is None:
                    step_id = step_payload.get("step_id")
                step_index = step_payload.get("stepIndex")
                if step_index is None:
                    step_index = step_payload.get("step_index")
                replaced = False
                for position, item in enumerate(steps):
                    if not isinstance(item, dict):
                        continue
                    same_id = step_id is not None and item.get("stepId") == step_id
                    same_index = step_index is not None and item.get("stepIndex") == step_index
                    if same_id or same_index:
                        steps[position] = step_payload
                        replaced = True
                        break
                if not replaced:
                    steps.append(step_payload)
                result_payload["steps"] = steps
                # 步骤进度映射到运行阶段：步骤完成时推进所属阶段状态。
                await cls._advance_stage_by_step(db, run_id_int, step_payload)
            update_values["result_json"] = _dumps(result_payload)
            update_values["update_time"] = now
            await ConfigurationTaskRunDao.update_run(db, run_id_int, update_values)
            await db.commit()
            return True

        if message_type == "web_run_status":
            _attach_common()
            update_values["result_json"] = _dumps(result_payload)
            update_values["update_time"] = now
            await ConfigurationTaskRunDao.update_run(db, run_id_int, update_values)
            await db.commit()
            return True

        if message_type in ("web_run_error", "web_run_finished"):
            _attach_common()
            steps_payload = payload.get("steps")
            if isinstance(steps_payload, list):
                result_payload["steps"] = [item for item in steps_payload if isinstance(item, dict)]
            success = payload.get("success")
            if message_type == "web_run_error":
                final_status = "FAILED"
                error_message = (
                    str(message_data.get("message") or "").strip()
                    or str(payload.get("message") or "").strip()
                    or "执行失败"
                )
            else:
                final_status = "SUCCESS" if success is not False else "FAILED"
                if final_status == "FAILED":
                    # 运行失败同样做登录失效启发式检测：取最后失败页 URL/既有错误信息。
                    runtime_debug = payload.get("runtimeDebug") or payload.get("runtime_debug") or {}
                    last_url = (
                        runtime_debug.get("pageUrl")
                        or payload.get("pageUrl")
                        or (result_payload.get("lastStep") or {}).get("pageUrl")
                        if isinstance(runtime_debug, dict)
                        else ""
                    )
                    error_message = cls._annotate_login_failure_hint(
                        "执行失败",
                        str(last_url or ""),
                    )
                else:
                    error_message = ""
            update_values.update(
                {
                    "status": final_status,
                    "business_status": final_status,
                    "error_code": "" if final_status == "SUCCESS" else "EXECUTION_FAILED",
                    "error_message": error_message,
                    "ended_at": now,
                    "result_json": _dumps(result_payload),
                }
            )
            started_at = run.started_at or now
            update_values["duration_ms"] = max(0, int((now - started_at).total_seconds() * 1000))
            update_values["update_by"] = run.update_by or run.create_by
            await ConfigurationTaskRunDao.update_run(db, run_id_int, update_values)
            await ConfigurationTaskEvidenceStatusService.refresh_run_and_stages(
                db,
                run_id_int,
                commit=False,
            )
            await db.commit()
            logger.info(
                f"配置任务运行收到事件终态: task_run_id={run_id_int}, type={message_type}, status={final_status}"
            )
            # 执行结束后的凭证回写（开关开启且绑定满足回写条件时生效）。
            if load_json_object(run.run_params_json).get("writebackCredentialEnabled"):
                await cls._writeback_credential_after_finish(db, run, payload)
            return True
        return False

    @classmethod
    async def recover_orphan_running(cls, db: AsyncSession, timeout_minutes: int = 60) -> dict[str, int]:
        """收敛重启或断线遗留的 RUNNING 孤儿运行。

        服务重启后异步等待段丢失，超过阈值仍无进展的 RUNNING 记录收敛为
        FAILED，同时收敛运行阶段，避免运行与阶段状态长期分叉。
        :return: {scanned, recovered} 摘要。
        """
        timeout_minutes = max(int(timeout_minutes or 0), 1)
        rows = await ConfigurationTaskRunDao.list_runs(db, status="RUNNING", limit=200)
        now = datetime.now()
        recovered = 0
        for run in rows:
            last_progress = run.update_time or run.started_at or run.create_time or now
            if (now - last_progress).total_seconds() < timeout_minutes * 60:
                continue
            duration_ms = int((now - (run.started_at or now)).total_seconds() * 1000)
            await ConfigurationTaskRunDao.update_run(
                db,
                run.task_run_id,
                {
                    "status": "FAILED",
                    "business_status": "FAILED",
                    "error_code": "RUN_ORPHAN_RECOVERED",
                    "error_message": "运行中断（服务重启或 Agent 断线），已被恢复扫描收敛",
                    "ended_at": now,
                    "duration_ms": duration_ms,
                    "update_by": "system",
                },
            )
            for stage in await ConfigurationTaskStageDao.list_run_stages(db, run.task_run_id):
                if stage.status == "RUNNING":
                    await ConfigurationTaskStageDao.update_run_stage(
                        db,
                        stage.run_stage_id,
                        {
                            "status": "FAILED",
                            "error_code": "RUN_ORPHAN_RECOVERED",
                            "error_message": "运行中断，阶段已由恢复扫描收敛",
                            "ended_at": now,
                        },
                    )
                elif stage.status in {"PENDING", "WAITING_APPROVAL"}:
                    await ConfigurationTaskStageDao.update_run_stage(
                        db,
                        stage.run_stage_id,
                        {
                            "status": "SKIPPED",
                            "error_code": "RUN_ORPHAN_RECOVERED",
                            "error_message": "运行中断，阶段未执行",
                        },
                    )
            await ConfigurationTaskEvidenceStatusService.refresh_run_and_stages(
                db,
                run.task_run_id,
                commit=False,
            )
            recovered += 1
        if recovered:
            await db.commit()
            logger.warning(
                f"配置任务运行孤儿恢复完成: recovered={recovered}, timeout_minutes={timeout_minutes}"
            )
        return {"scanned": len(rows), "recovered": recovered}

    @classmethod
    async def get_run(cls, db: AsyncSession, task_run_id: int) -> TaskRunDetailModel | None:
        """查询运行详情。"""
        row = await ConfigurationTaskRunDao.get_run(db, task_run_id)
        return cls.to_run_model(row) if row else None

    @classmethod
    async def list_runs(
        cls,
        db: AsyncSession,
        task_id: str | None = None,
        agent_code: str | None = None,
        status: str | None = None,
        limit: int = 50,
        trigger_type: str | None = None,
    ) -> list[TaskRunDetailModel]:
        """查询运行列表，条件为空时按未传处理。"""
        task_id_int = int(task_id) if task_id else None
        rows = await ConfigurationTaskRunDao.list_runs(
            db,
            task_id=task_id_int,
            agent_code=(agent_code or "").strip() or None,
            status=(status or "").strip() or None,
            limit=limit,
            trigger_type=(trigger_type or "").strip() or None,
        )
        return [cls.to_run_model(row) for row in rows]

    @classmethod
    async def list_runs_paged(
        cls,
        db: AsyncSession,
        page_num: int,
        page_size: int,
        task_id: str | None = None,
        agent_code: str | None = None,
        status: str | None = None,
        trigger_type: str | None = None,
    ) -> PageResponseModel:
        """运行列表标准分页查询，返回 PageResponseModel（rows 为运行详情模型）。

        BIGINT 主键字符串化沿用 to_run_model，分页元信息由 AsyncPageUtil 填充。
        AsyncPageUtil 默认把行转成 camelCase dict（CamelCaseUtil），而 to_run_model
        需要 ORM 实体，因此这里单独取原始实体行，分页计数复用 DAO 构建的语句。
        """
        task_id_int = int(task_id) if task_id else None
        stmt = await ConfigurationTaskRunDao.build_run_stmt(
            task_id=task_id_int,
            agent_code=(agent_code or "").strip() or None,
            status=(status or "").strip() or None,
            trigger_type=(trigger_type or "").strip() or None,
        )
        total = (
            await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
        ).scalar() or 0
        offset = (max(page_num, 1) - 1) * page_size
        rows = (
            await db.execute(stmt.offset(offset).limit(page_size))
        ).scalars().all()
        has_next = (offset + len(rows)) < total
        return PageResponseModel(
            rows=[cls.to_run_model(row) for row in rows],
            page_num=page_num,
            page_size=page_size,
            total=total,
            has_next=has_next,
        )

    @staticmethod
    def to_run_model(row: ConfigurationTaskRun | None) -> TaskRunDetailModel | None:
        """将运行 ORM 转为响应模型，BIGINT ID 字符串化。"""
        if row is None:
            return None
        return TaskRunDetailModel(
            taskRunId=str(row.task_run_id),
            taskId=str(row.task_id),
            taskVersionId=str(row.task_version_id),
            versionNo=row.version_no,
            agentCode=row.agent_code,
            triggerType=row.trigger_type,
            status=row.status,
            businessStatus=getattr(row, "business_status", None) or row.status,
            evidenceStatus=getattr(row, "evidence_status", None) or "NOT_REQUIRED",
            evidenceMissing=load_json_list(getattr(row, "evidence_missing_json", "[]")),
            inputSnapshot=load_json_object(row.input_snapshot_json),
            result=load_json_object(row.result_json),
            # 调试运行冻结的步骤快照；正式运行为空列，前端据此展示"运行步骤对照"。
            stepsSnapshot=load_json_list(getattr(row, "steps_snapshot_json", "") or "[]"),
            errorCode=row.error_code or "",
            errorMessage=row.error_message or "",
            startedAt=row.started_at,
            endedAt=row.ended_at,
            durationMs=row.duration_ms,
            createBy=row.create_by or "",
            createTime=row.create_time,
        )
