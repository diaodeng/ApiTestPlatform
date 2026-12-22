from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from dotenv import dotenv_values
from sqlalchemy import func, select, update
from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from config.database import SessionLocal, loop_bound_session_factory
from config.env import AppConfig
from exceptions.exception import QTRBaseError
from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.dao.ai_provider_model_dao import AiProviderModelDao
from module_admin.dao.ai_task_execution_dao import AiTaskExecutionDao
from module_admin.entity.do.config_do import SysConfig
from module_admin.entity.vo.common_vo import CrudResponseModel
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService
from module_hrm.dao.agent_dao import AgentDao
from module_hrm.entity.do.project_do import HrmProject
from module_hrm.enums.enums import AgentResponseEnum, QtrDataStatusEnum, TstepTypeEnum
from module_qtr.service.agent_dispatch_service import AgentDispatchService
from module_qtr.service.agent_service import HandleResponse
from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.dao.ticket_version_dao import TicketVersionDao
from modules.ticket.entity.do.ticket_do import (
    Ticket,
    TicketAiAnalysisTask,
    TicketAiRepoMapping,
    TicketComment,
    TicketEvent,
    TicketMessage,
    TicketRca,
    TicketSnapshot,
    TicketVersion,
)
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.entity.model.ticket_version_model import TicketAiRepoMappingListItem
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullContentQueryModel
from modules.ticket.entity.vo.ticket_vo import (
    TicketAiAnalysisRequestModel,
    TicketAiAnalysisTaskQueryModel,
    TicketAiRepoMappingCreateModel,
    TicketAiRepoMappingQueryModel,
    TicketAiRepoMappingResponseModel,
    TicketAiRepoMappingUpdateModel,
)
from modules.ticket.enums.ticket_enums import TicketAiAnalysisStatus, TicketEventType
from modules.ticket.service.ai.ticket_ai_backend_log_evidence_service import (
    TicketAiBackendLogEvidenceService,
)
from modules.ticket.service.ai.ticket_ai_call_audit_service import TicketAiCallAuditService
from modules.ticket.service.ai.ticket_ai_conclusion_vector_service import (
    SIMILAR_ANALYSIS_MAX_ITEMS,
    TicketAiConclusionVectorService,
)
from modules.ticket.service.ai.ticket_ai_observability_service import TicketAiObservabilityService
from modules.ticket.service.ai.ticket_ai_slice_service import TicketAiSliceService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_image_recognition_service import TicketImageRecognitionService
from modules.ticket.service.ai.ticket_prompt_service import TicketPromptService
from modules.ticket.service.ai.ticket_similarity_case_service import TicketSimilarityCaseService
from modules.ticket.service.ai.ticket_vector_refresh_service import TicketVectorRefreshService
from modules.ticket.service.diag_config.ticket_diag_code_repo_service import TicketDiagCodeRepoService
from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import TicketDiagConfigPromptService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.notification.ticket_notify_service import TicketNotifyService
from modules.ticket.util.ticket_ai_result_schema_util import TicketAiResultSchemaUtil
from utils.api_key_util import ApiKeyUtil
from utils.common_util import CamelCaseUtil
from utils.log_util import logger
from utils.metrics.task_memory import get_task_memory_observer
from utils.page_util import PageResponseModel
from utils.snowflake import snowIdWorker
from utils.ticket_ai_runtime_config_util import build_worker_runtime_config, convert_wire_protocol_for_executor
from utils.ticket_diag_task_token_util import TicketDiagTaskTokenUtil


class TicketAiAnalysisService:
    """
    工单 AI 分析服务层，负责仓库映射、分析任务编排和 Codex 执行结果回写。
    """

    CONFIG_WORKER_COMMAND = "ticket.ai.worker.command"
    CONFIG_WORKER_MODEL = "ticket.ai.worker.model"
    CONFIG_WORKER_SANDBOX = "ticket.ai.worker.sandbox"
    CONFIG_WORKER_TIMEOUT = "ticket.ai.worker.timeoutSec"
    CONFIG_WORKSPACE_ROOT = "ticket.ai.workspace.root"
    CONFIG_AGENT_CODE = "ticket.ai.agent.code"
    CONFIG_SERVER_MAX_CONCURRENT_TASKS = "ticket.ai.server.maxConcurrentTasks"
    CONFIG_LOG_ANALYSIS_MODE = "ticket.ai.logAnalysis.mode"
    CONFIG_LOG_WINDOW_MISSING_STRATEGY = "ticket.ai.logAnalysis.windowMissingStrategy"
    DEFAULT_WORKER_COMMAND = "codex exec"
    DEFAULT_WORKER_MODEL = ""
    DEFAULT_WORKER_SANDBOX = "workspace-write"
    DEFAULT_WORKER_TIMEOUT = 3600
    DEFAULT_WORKSPACE_ROOT = Path(__file__).resolve().parents[4] / "logs" / "ticket_ai_analysis"
    DEFAULT_AGENT_CODE = ""
    DEFAULT_SERVER_MAX_CONCURRENT_TASKS = 2
    DEFAULT_LOG_ANALYSIS_MODE = "digest"
    DEFAULT_LOG_WINDOW_MISSING_STRATEGY = "agent_extract"
    LOG_ANALYSIS_MODES = {"digest", "full_directory", "hybrid"}
    LOG_WINDOW_MISSING_STRATEGIES = {"server_extract", "agent_extract"}
    DEFAULT_CONTEXT_LOG_MAX_CHARS = 800_000
    SNAPSHOT_OWNER_MAX_LENGTH = 100
    # 连接中断恢复期限的额外缓冲（秒）：恢复截止时间 = 任务超时 + 本缓冲，
    # 覆盖 Agent 断连重连与 Worker 收尾回传所需的最长时间
    PENDING_RECOVERY_EXTRA_SECONDS = 15 * 60
    ACTIVE_STATUSES = {
        TicketAiAnalysisStatus.CREATED.value,
        TicketAiAnalysisStatus.RUNNING.value,
    }
    # 线程池仅作执行载体（上限池）：_run_task 会在等待 Agent 结果期间全程占用线程，
    # 真实并发上限由 _gate_semaphore 按 sys_config 配置门控（ThreadPoolExecutor 不支持
    # 在线调整 max_workers，故池大小固定为上限值，不承载并发语义）。
    EXECUTOR_MAX_WORKERS = 16
    _executor = ThreadPoolExecutor(max_workers=EXECUTOR_MAX_WORKERS, thread_name_prefix="ticket-ai-analysis")
    _executor_lock = threading.Lock()
    _active_task_ids: set[int] = set()
    _deferred_task_ids: set[int] = set()
    # 服务端总并发门控状态：信号量按配置值惰性创建，配置变更时在锁内重建（只影响后续任务）
    _gate_lock = threading.Lock()
    _gate_semaphore: threading.BoundedSemaphore | None = None
    _gate_limit = 0
    _gate_active = 0

    @staticmethod
    def _user_id(current_user: CurrentUserModel) -> int | None:
        """
        获取当前登录用户ID。
        :param current_user: 当前登录用户
        :return: 用户ID
        """
        return current_user.user.user_id if current_user and current_user.user else None

    @staticmethod
    def _user_name(current_user: CurrentUserModel) -> str:
        """
        获取当前登录用户名。
        :param current_user: 当前登录用户
        :return: 用户名
        """
        if not current_user or not current_user.user:
            return "system"
        return current_user.user.user_name or current_user.user.nick_name or "system"

    @staticmethod
    def _submission_user_placeholder(task: TicketAiAnalysisTask | None) -> CurrentUserModel | None:
        """
        根据任务上的提交人信息构造写回用的用户占位模型。

        任务执行线程中没有登录态，成功写回（AI 消息、RCA、快照）的创建者
        应归属任务提交人而不是 system。这里用提交人ID/名称构造一个最小占位，
        仅使用 _user_id/_user_name 读取的两个字段。
        :param task: AI 分析任务
        :return: 提交人占位模型，任务缺失提交人时返回 None
        """
        if not task or not getattr(task, "submitted_by_id", None):
            return None
        return CurrentUserModel(
            permissions=[],
            roles=[],
            user=SimpleNamespace(user_id=task.submitted_by_id, user_name=task.submitted_by_name, nick_name=None),
        )

    @classmethod
    def _resolve_message_owner(cls, task: TicketAiAnalysisTask | None) -> tuple[int | None, str]:
        """
        解析 AI 消息流的发起人归属（任务终态写消息统一使用）。

        归属优先级：任务提交人（手动发起）> 自动化发起标识（system）。
        自动化链路创建任务时 current_user=None，submitted_by_id/name 为空，
        此时消息创建人写 "system"，前端据此渲染"自动分析"标识。

        :param task: AI 分析任务
        :return: (创建人ID, 创建人名称)
        """
        placeholder = cls._submission_user_placeholder(task)
        if placeholder is not None:
            return cls._user_id(placeholder), cls._user_name(placeholder)
        # 提交人只有名称没有ID的兜底（防御 submitted_by_id 缺失但名称存在的历史数据）
        submitted_name = str(getattr(task, "submitted_by_name", "") or "").strip() if task else ""
        if submitted_name:
            return None, submitted_name
        return None, "system"

    @classmethod
    def _write_terminal_ai_message(
        cls,
        db: Session,
        *,
        task: TicketAiAnalysisTask,
        ticket_id: int,
        task_status: str,
        content: str,
        result_payload: dict[str, Any] | None = None,
        error_message: str = "",
    ) -> None:
        """
        写入 AI 分析终态消息（成功/失败/取消统一入口）。

        - 成功消息沿用 _persist_success_result 既有写入（本方法主要服务失败/取消）；
        - 写入失败只告警不抛出，保证不影响失败/取消终态主流程；
        - 调用方需保证当前会话可用且自行提交事务。

        :param db: 数据库会话
        :param task: AI 分析任务
        :param ticket_id: 工单ID
        :param task_status: 任务终态（success/failed/canceled）
        :param content: 消息正文（失败为错误摘要、取消为提示语）
        :param result_payload: 成功结果载荷（失败/取消传 None）
        :param error_message: 错误信息（失败时写入 attachments 供前端展示）
        """
        try:
            now = datetime.now()
            owner_id, owner_name = cls._resolve_message_owner(task)
            attachments: dict[str, Any] = {
                "taskStatus": task_status,
                "taskId": str(task.task_id) if task else "",
            }
            if error_message:
                attachments["errorMessage"] = str(error_message)[:500]
            if result_payload is not None:
                attachments["result"] = cls._json_safe_value(result_payload)
            TicketDao.add_message_sync(
                db,
                TicketMessage(
                    ticket_id=ticket_id,
                    role="ai",
                    message_type="analysis",
                    content=str(content or "").strip() or "AI分析任务结束",
                    attachments=attachments,
                    reference_type="ai_analysis",
                    reference_id=task.task_id if task else None,
                    created_by_id=owner_id,
                    created_by_name=owner_name,
                    create_time=now,
                ),
            )
            cls._log_task_step(
                task.task_id if task else None,
                "MESSAGE",
                f"AI终态消息已写入消息流: task_status={task_status}",
            )
        except Exception as exc:
            # 终态消息是辅助展示，写入失败不影响任务终态主流程
            logger.warning(
                f"AI终态消息写入失败(不影响任务状态): task_id={getattr(task, 'task_id', None)}, "
                f"task_status={task_status}, error={exc}"
            )

    @classmethod
    def _record_reuse_event(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        reused_task: TicketAiAnalysisTask,
        request_fingerprint: str,
        current_user: CurrentUserModel,
    ) -> None:
        """
        记录一次"复用历史成功结果"事件（轻量审计）。

        复用不发起模型调用，不产生 token 消耗，因此独立记一条 status=reused、
        usage_state=not_called 的事件，与真实调用的审计区分开，避免：
        1) 页面把复用误认为一次新的模型调用；
        2) Token 统计把复用事件重复累计。
        写失败只告警不影响幂等返回。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param reused_task: 被复用的历史成功任务
        :param request_fingerprint: 本次请求指纹
        :param current_user: 当前登录用户
        :return: 无
        """
        try:
            AiTaskExecutionDao.add_ai_task_execution_dao(
                db,
                cls._build_execution_payload(
                    task_type="ticket_ai_analysis",
                    task_name="工单AI分析",
                    source_type="ticket",
                    source_id=ticket.ticket_id,
                    source_ref=ticket.ticket_no or str(ticket.ticket_id),
                    request_payload={
                        "task_id": reused_task.task_id,
                        "ticket_id": ticket.ticket_id,
                        "request_fingerprint": request_fingerprint,
                        "reused_from_task_id": reused_task.task_id,
                        "reused_from_audit_execution_id": getattr(reused_task, "audit_execution_id", None),
                        "usage_state": "not_called",
                    },
                    status="reused",
                    created_by_id=cls._user_id(current_user),
                    created_by_name=cls._user_name(current_user),
                ),
            )
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.warning(f"记录复用事件审计失败（不影响结果返回）: task_id={reused_task.task_id}, error={exc}")

    @classmethod
    def _resolve_task_attempt_no(cls, task: TicketAiAnalysisTask) -> int:
        """
        解析任务当前已有的调用尝试序号（按审计链回溯），新重试将使用序号+1。
        首次创建的任务没有 attempt_of_task_id 记录，序号视为 1。
        :param task: AI 分析任务
        :return: 当前尝试次数
        """
        audit_execution_id = getattr(task, "audit_execution_id", None)
        if not audit_execution_id:
            return 1
        try:
            with SessionLocal() as audit_db:
                execution = AiTaskExecutionDao.get_ai_task_execution_by_id(audit_db, int(audit_execution_id))
                payload = getattr(execution, "request_payload", None) if execution else None
                if isinstance(payload, str):
                    payload = cls._loads(payload, {})
                if isinstance(payload, dict) and payload.get("attempt_of_task_id"):
                    return int(payload.get("attempt_no") or 1)
        except Exception as exc:
            logger.warning(f"解析任务尝试序号失败，按首次重试处理: task_id={task.task_id}, error={exc}")
        return 1

    @classmethod
    def _resolve_task_provider_code(cls, task: TicketAiAnalysisTask) -> str | None:
        """从任务上下文快照解析 Provider 编码，供重试审计记录沿用原配置。"""
        context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        return str(context.get("selectedAiProviderCode") or "").strip() or None

    @classmethod
    def _audit_chain_has_token_recorded(cls, audit_execution_id: int | None) -> bool:
        """
        沿任务的重试审计链回溯检查是否已有任何一条审计记录了 token 用量。

        缓存命中（Agent 回传工作区历史 result.json）时恢复出的 token 属于历史真实
        消耗：若链上已记过（如取消/结果校验失败路径收到过含 token 的响应），本次
        再记会统计翻倍；若链上从未记过（如补交超期置败，原始消耗从未入库），丢弃
        会让这次真实消耗永久丢失。以链上是否存在 token_usage 作为唯一判据。
        :param audit_execution_id: 当前审计记录ID（沿 prior_audit_execution_id 回溯）
        :return: 链上任一记录含 token_usage 返回 True；无链或遍历失败返回 False（保守放行计入）
        """
        visited_ids: set[int] = set()
        current_id = audit_execution_id
        # 深度护栏：正常重试链只有几层，200 层足够覆盖并防脏数据成环死循环。
        for _ in range(200):
            if not current_id or int(current_id) in visited_ids:
                return False
            visited_ids.add(int(current_id))
            try:
                with SessionLocal() as audit_db:
                    execution = AiTaskExecutionDao.get_ai_task_execution_by_id(audit_db, int(current_id))
            except Exception as exc:
                logger.warning(f"回溯审计链查询token失败，按未记录处理: execution_id={current_id}, error={exc}")
                return False
            if execution is None:
                return False
            if getattr(execution, "token_usage", None):
                return True
            payload = getattr(execution, "request_payload", None)
            if isinstance(payload, str):
                payload = cls._loads(payload, {})
            current_id = (payload or {}).get("prior_audit_execution_id") if isinstance(payload, dict) else None
        logger.warning(f"回溯审计链超过深度护栏，按未记录处理: start_id={audit_execution_id}")
        return False

    @classmethod
    def _resolve_task_model_name(cls, task: TicketAiAnalysisTask) -> str | None:
        """从任务上下文快照解析模型名，供重试审计记录沿用原配置。"""
        context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        return str(context.get("selectedWorkerModel") or "").strip() or None

    @staticmethod
    def _log_task_step(task_id: int, stage: str, message: str, **extra: Any) -> None:
        """
        记录 AI 分析任务阶段日志。
        :param task_id: 任务ID
        :param stage: 当前阶段
        :param message: 阶段说明
        :param extra: 额外上下文信息
        :return: 无
        """
        context = ", ".join(f"{key}={value}" for key, value in extra.items() if value not in (None, "", [], {}))
        if context:
            logger.info(f"AI分析任务[{task_id}] {stage}: {message} | {context}")
        else:
            logger.info(f"AI分析任务[{task_id}] {stage}: {message}")

    @staticmethod
    def _is_row_conflict_error(exc: OperationalError) -> bool:
        """
        判断数据库异常是否为可重试的行冲突/死锁类错误。
        覆盖两类场景（12-11 两单 AI 分析 1020 复盘）：
        - 1020: MariaDB REPEATABLE-READ 下 UPDATE 撞"Record has changed since last
          read"（行最新版本比本事务快照新，丢失更新防护拒绝写入）；
        - 1213: InnoDB 死锁回滚。
        :param exc: SQLAlchemy 包装的数据库异常
        :return: 是则 True（调用方 rollback 后幂等重试一次）
        """
        orig = getattr(exc, "orig", None)
        code = getattr(orig, "args", (None,))[0] if orig is not None else None
        if code in (1020, 1213):
            return True
        # 兜底按错误文本匹配（不同驱动包装层不一定保留 errno）
        text = str(exc)
        return "Record has changed since last read" in text or "Deadlock found" in text

    @staticmethod
    def _truncate_snapshot_owner(value: Any) -> str:
        """
        将 AI 建议负责人转换为快照字段可保存的长度。
        :param value: AI 返回的负责人建议文本
        :return: 最多 100 个字符的负责人建议；完整内容仍保留在结构化分析结果中
        """
        owner_text = str(value or "")
        if len(owner_text) <= TicketAiAnalysisService.SNAPSHOT_OWNER_MAX_LENGTH:
            return owner_text
        truncated = owner_text[: TicketAiAnalysisService.SNAPSHOT_OWNER_MAX_LENGTH - 3] + "..."
        logger.warning(
            f"AI分析结果建议负责人字段超长，已截断写入快照 | "
            f"original_length={len(owner_text)}, max_length={TicketAiAnalysisService.SNAPSHOT_OWNER_MAX_LENGTH}"
        )
        return truncated

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        """
        将值递归转换为可 JSON 序列化内容。
        :param value: 原始值
        :return: 可序列化内容
        """
        if isinstance(value, (datetime,)):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: TicketAiAnalysisService._json_safe_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [TicketAiAnalysisService._json_safe_value(item) for item in value]
        if isinstance(value, tuple):
            return [TicketAiAnalysisService._json_safe_value(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    # 下发给 AI 的工单 extraData 白名单：仅保留分析链路真正消费的键
    # （log_pull_hints=客户端程序化读取的日志预筛选提示；ai_sync_extract=结构化提取结果；
    #   ai_classification=分类理由）。raw_payload/external_sync 等同步管道元数据
    # 对分析无消费点，整包透传只会撑大 WS 传输与 Worker 上下文，不下发。
    AI_TICKET_EXTRA_DATA_KEYS = ("log_pull_hints", "ai_sync_extract", "ai_classification")

    # 相似工单额外保留的键：只带轻量结构化提取结果（约百字节/条），
    # 给模型提供历史工单的结构化信息参考；其余执行痕迹与同步元数据全部裁掉。
    AI_SIMILAR_TICKET_EXTRA_DATA_KEYS = ("ai_sync_extract",)

    @classmethod
    def _slim_extra_data_for_ai(
        cls,
        extra_data: Any,
        keep_keys: tuple[str, ...],
        *,
        keep_extract_meta: bool = False,
    ) -> dict[str, Any]:
        """
        裁剪工单 extraData 供 AI 下发：按白名单挑键，并丢弃提取结果的执行痕迹。
        :param extra_data: 原始 extraData（可能不是 dict，容错处理）
        :param keep_keys: 保留的顶层键白名单
        :param keep_extract_meta: 是否保留 ai_sync_extract.meta
                                  （本工单保留 ai_classification 需要的判定材料时用 False；
                                   True 仅用于调试场景，默认 False）
        :return: 裁剪后的 extraData（非 dict 输入返回空 dict）
        """
        source = extra_data if isinstance(extra_data, dict) else {}
        result: dict[str, Any] = {}
        for key in keep_keys:
            if key not in source:
                continue
            value = source[key]
            if key == "ai_sync_extract" and isinstance(value, dict):
                # meta 是提取执行痕迹（sourceSnapshot/raw_text/promptHash 等），
                # 缓存判定读的是 DB 存量，下发链路只需 result 与 applied 摘要
                slimmed = {k: value[k] for k in ("result", "applied", "executedAt") if k in value}
                if keep_extract_meta:
                    slimmed["meta"] = value.get("meta")
                result[key] = slimmed
            else:
                result[key] = value
        return result

    @classmethod
    def _slim_similar_tickets_for_ai(cls, similar_tickets: Any) -> list[dict[str, Any]]:
        """
        裁剪相似工单列表供 AI 下发：只保留复用经验所需的业务字段。
        相似工单经 ORM 整包转换而来，携带 30+KB/条的 extraData（同步管道元数据、
        多维表格原始载荷等），对分析无消费点；标题/描述/分类/分数已足够模型复用经验。
        :param similar_tickets: 相似工单列表（可能含未知结构，容错处理）
        :return: 裁剪后的相似工单列表
        """
        if not isinstance(similar_tickets, list):
            return []
        slimmed_list: list[dict[str, Any]] = []
        for item in similar_tickets:
            if not isinstance(item, dict):
                continue
            slimmed = {
                key: item[key]
                for key in (
                    "ticketId",
                    "ticketNo",
                    "title",
                    "description",
                    "categoryName",
                    "moduleName",
                    "score",
                    "ticketUrl",
                )
                if item.get(key) is not None
            }
            extra = cls._slim_extra_data_for_ai(item.get("extraData"), cls.AI_SIMILAR_TICKET_EXTRA_DATA_KEYS)
            if extra:
                slimmed["extraData"] = extra
            slimmed_list.append(slimmed)
        return slimmed_list

    @classmethod
    def _dumps(cls, value: Any, *, indent: int | None = 2) -> str:
        """
        将对象序列化为 JSON 字符串。
        :param value: 原始值
        :param indent: 缩进数
        :return: JSON 字符串
        """
        return json.dumps(cls._json_safe_value(value), ensure_ascii=False, indent=indent)

    @classmethod
    def _loads(cls, raw_value: Any, default: Any):
        """
        安全解析 JSON 数据。
        :param raw_value: 原始值
        :param default: 默认值
        :return: 解析结果
        """
        if raw_value in (None, ""):
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(str(raw_value))
        except Exception:
            return default

    @classmethod
    def _get_config_text(cls, db: Session, config_key: str, default: str) -> str:
        """
        获取系统参数文本值。
        :param db: 数据库会话
        :param config_key: 参数键名
        :param default: 默认值
        :return: 参数值
        """
        config_row = db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if not config_row or config_row.config_value in (None, ""):
            return default
        return str(config_row.config_value).strip()

    @classmethod
    def _get_config_int(cls, db: Session, config_key: str, default: int) -> int:
        """
        获取系统参数整数值。
        :param db: 数据库会话
        :param config_key: 参数键名
        :param default: 默认值
        :return: 整数值
        """
        raw_value = cls._get_config_text(db, config_key, "")
        if not raw_value:
            return default
        try:
            return int(raw_value)
        except Exception:
            return default

    @classmethod
    def _resolve_workspace_root(cls, db: Session) -> Path:
        """
        解析 AI 分析工作区根目录。
        :param db: 数据库会话
        :return: 工作区根目录
        """
        raw_root = cls._get_config_text(db, cls.CONFIG_WORKSPACE_ROOT, str(cls.DEFAULT_WORKSPACE_ROOT))
        root = Path(raw_root).expanduser()
        if not root.is_absolute():
            root = Path(__file__).resolve().parents[4] / root
        return root.resolve()

    @classmethod
    def _resolve_worker_settings(cls, db: Session) -> dict[str, Any]:
        """
        解析 AI Worker 执行配置。
        :param db: 数据库会话
        :return: 配置字典
        """
        return {
            "command": cls._get_config_text(db, cls.CONFIG_WORKER_COMMAND, cls.DEFAULT_WORKER_COMMAND),
            "model": cls._get_config_text(db, cls.CONFIG_WORKER_MODEL, cls.DEFAULT_WORKER_MODEL),
            "sandbox": cls._get_config_text(db, cls.CONFIG_WORKER_SANDBOX, cls.DEFAULT_WORKER_SANDBOX),
            "timeout_sec": cls._get_config_int(db, cls.CONFIG_WORKER_TIMEOUT, cls.DEFAULT_WORKER_TIMEOUT),
            "workspace_root": str(cls._resolve_workspace_root(db)),
        }

    @classmethod
    def _resolve_worker_command_parts(cls, command_parts: list[str]) -> list[str]:
        """
        解析 Worker 命令为可直接执行的进程参数。
        :param command_parts: 原始命令参数
        :return: 可执行的命令参数
        """
        parts = [str(part).strip() for part in command_parts if str(part).strip()]
        if not parts:
            parts = ["codex", "exec"]

        executable = parts[0]
        if Path(executable).suffix:
            return parts

        resolved_executable = shutil.which(executable)
        if not resolved_executable and Path(r"C:\nvm4w\nodejs\codex.cmd").exists():
            resolved_executable = str(Path(r"C:\nvm4w\nodejs\codex.cmd"))
        if not resolved_executable and Path(r"C:\nvm4w\nodejs\codex.exe").exists():
            resolved_executable = str(Path(r"C:\nvm4w\nodejs\codex.exe"))
        if not resolved_executable and Path(r"C:\nvm4w\nodejs\codex").exists():
            resolved_executable = str(Path(r"C:\nvm4w\nodejs\codex"))

        if not resolved_executable:
            raise FileNotFoundError(
                "未找到可执行的 codex Worker，请检查 codex 是否已安装并加入 PATH，或在系统参数中配置完整命令"
            )

        if resolved_executable.lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", resolved_executable, *parts[1:]]
        return [resolved_executable, *parts[1:]]

    @classmethod
    def _prepare_codex_home(
        cls,
        workspace_dir: Path,
        provider_env_overrides: dict[str, str] | None = None,
    ) -> Path:
        """
        准备独立的 Codex home 目录。
        :param workspace_dir: 当前任务工作区
        :param provider_env_overrides: Provider 环境变量覆盖项
        :return: Codex home 目录
        """
        source_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
        codex_home = workspace_dir / ".codex_home"
        codex_home.mkdir(parents=True, exist_ok=True)
        overrides = provider_env_overrides or {}
        has_provider_keys = bool(overrides.get("OPENAI_BASE_URL") or overrides.get("OPENAI_API_KEY"))
        for file_name in ("config.toml", "config.self.toml", "auth.json", "version.json"):
            source_file = source_home / file_name
            target_file = codex_home / file_name
            if source_file.exists() and not target_file.exists():
                shutil.copy2(source_file, target_file)
        source_env = source_home / ".env"
        target_env = codex_home / ".env"
        if source_env.exists() and not target_env.exists():
            shutil.copy2(source_env, target_env)
        if has_provider_keys:
            cls._patch_codex_config_for_provider(codex_home, overrides)
        return codex_home

    @staticmethod
    def _patch_codex_config_for_provider(codex_home: Path, overrides: dict[str, str]) -> None:
        """
        修改副本 config.toml 和 .env，使 Provider 下发的 base_url 和 api_key 生效。
        Codex CLI 读 config.toml 中 model_providers 的 base_url 优先级高于 OPENAI_BASE_URL 环境变量，
        读 auth.json 中的 OPENAI_API_KEY 优先级也高于环境变量，因此需要直接修改副本文件。
        :param codex_home: Codex home 目录
        :param overrides: Provider 环境变量覆盖项
        :return: 无
        """
        base_url = str(overrides.get("OPENAI_BASE_URL") or "").strip()
        api_key = str(overrides.get("OPENAI_API_KEY") or "").strip()
        # 修改 config.toml 中的 base_url
        if base_url:
            config_file = codex_home / "config.toml"
            if config_file.exists():
                try:
                    config_text = config_file.read_text(encoding="utf-8")
                    new_config = re.sub(
                        r'^(base_url\s*=\s*)"[^"]*"',
                        rf'\1"{base_url}"',
                        config_text,
                        flags=re.MULTILINE,
                    )
                    if new_config != config_text:
                        config_file.write_text(new_config, encoding="utf-8")
                        logger.info(f"已修改 Codex config.toml base_url: {base_url}")
                except Exception as exc:
                    logger.warning(f"修改 Codex config.toml 失败: {exc}")
        # 修改 .env 中的 OPENAI_API_KEY 和 OPENAI_BASE_URL
        if base_url or api_key:
            env_file = codex_home / ".env"
            try:
                lines: list[str] = []
                if env_file.exists():
                    lines = env_file.read_text(encoding="utf-8").splitlines()
                updated_keys: set[str] = set()
                new_lines: list[str] = []
                for line in lines:
                    stripped = line.strip()
                    if stripped.startswith("OPENAI_API_KEY=") and api_key:
                        new_lines.append(f"OPENAI_API_KEY={api_key}")
                        updated_keys.add("OPENAI_API_KEY")
                    elif stripped.startswith("OPENAI_BASE_URL=") and base_url:
                        new_lines.append(f"OPENAI_BASE_URL={base_url}")
                        updated_keys.add("OPENAI_BASE_URL")
                    else:
                        new_lines.append(line)
                if "OPENAI_API_KEY" not in updated_keys and api_key:
                    new_lines.append(f"OPENAI_API_KEY={api_key}")
                if "OPENAI_BASE_URL" not in updated_keys and base_url:
                    new_lines.append(f"OPENAI_BASE_URL={base_url}")
                env_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
                logger.info(f"已修改 Codex .env: api_key={'***' if api_key else ''}, base_url={base_url}")
            except Exception as exc:
                logger.warning(f"修改 Codex .env 失败: {exc}")
        # 修改 auth.json 中的 OPENAI_API_KEY，Codex CLI 的 requires_openai_auth 从 auth.json 读取认证
        if api_key:
            auth_file = codex_home / "auth.json"
            try:
                auth_data: dict[str, Any] = {}
                if auth_file.exists():
                    auth_data = json.loads(auth_file.read_text(encoding="utf-8"))
                    if not isinstance(auth_data, dict):
                        auth_data = {}
                auth_data["OPENAI_API_KEY"] = api_key
                auth_file.write_text(json.dumps(auth_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                logger.info("已修改 Codex auth.json 中的 OPENAI_API_KEY")
            except Exception as exc:
                logger.warning(f"修改 Codex auth.json 失败: {exc}")

    @classmethod
    def _load_codex_env(cls, codex_home: Path) -> dict[str, str]:
        """
        读取 Codex 配置目录中的 .env，并回退到当前进程环境变量。
        :param codex_home: Codex home 目录
        :return: 环境变量字典
        """
        env_values: dict[str, str] = {}
        env_file = codex_home / ".env"
        if env_file.exists():
            try:
                parsed = dotenv_values(env_file)
                for key, value in parsed.items():
                    if key and value is not None:
                        env_values[str(key)] = str(value)
            except Exception as exc:
                logger.warning(f"读取 Codex .env 失败: {exc}")
        for key, value in os.environ.items():
            env_values.setdefault(key, value)
        return env_values

    @classmethod
    def _describe_worker_env(cls, codex_home: Path) -> dict[str, bool]:
        """
        仅描述 Worker 关键环境变量是否存在。
        :param codex_home: Codex home 目录
        :return: 环境状态
        """
        env_values = cls._load_codex_env(codex_home)
        return {
            "CODEX_HOME": bool(env_values.get("CODEX_HOME")),
            "OPENAI_API_KEY": bool(env_values.get("OPENAI_API_KEY")),
            "K_CODEX": bool(env_values.get("K_CODEX")),
            "HTTP_PROXY": bool(env_values.get("HTTP_PROXY") or env_values.get("http_proxy")),
            "HTTPS_PROXY": bool(env_values.get("HTTPS_PROXY") or env_values.get("https_proxy")),
            "NO_PROXY": bool(env_values.get("NO_PROXY") or env_values.get("no_proxy")),
            "ALL_PROXY": bool(env_values.get("ALL_PROXY") or env_values.get("all_proxy")),
        }

    @classmethod
    def _describe_worker_env_detail(cls, codex_home: Path) -> dict[str, Any]:
        """
        描述 Worker 运行环境的关键来源，便于排查与手工终端差异。
        :param codex_home: Codex home 目录
        :return: 环境详情
        """
        env_values = cls._load_codex_env(codex_home)
        source_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
        detail = {
            "codex_home": str(codex_home),
            "source_home": str(source_home),
            "codex_home_exists": codex_home.exists(),
            "source_home_exists": source_home.exists(),
            "config_toml": (codex_home / "config.toml").exists(),
            "config_self_toml": (codex_home / "config.self.toml").exists(),
            "auth_json": (codex_home / "auth.json").exists(),
            "version_json": (codex_home / "version.json").exists(),
            "env_file": (codex_home / ".env").exists(),
            "openai_api_key_length": len(str(env_values.get("OPENAI_API_KEY") or "")),
            "k_codex_length": len(str(env_values.get("K_CODEX") or "")),
            "http_proxy_present": bool(env_values.get("HTTP_PROXY") or env_values.get("http_proxy")),
            "https_proxy_present": bool(env_values.get("HTTPS_PROXY") or env_values.get("https_proxy")),
            "no_proxy_present": bool(env_values.get("NO_PROXY") or env_values.get("no_proxy")),
            "all_proxy_present": bool(env_values.get("ALL_PROXY") or env_values.get("all_proxy")),
        }
        return detail

    @classmethod
    def ensure_param_config_rows(cls, db: Session) -> None:
        """
        初始化工单 AI 分析相关系统参数。
        :param db: 数据库会话
        :return: 无
        """
        defaults = [
            (cls.CONFIG_WORKER_COMMAND, "工单AI分析Worker命令", cls.DEFAULT_WORKER_COMMAND, "AI分析Worker执行命令"),
            (cls.CONFIG_WORKER_MODEL, "工单AI分析Worker模型", cls.DEFAULT_WORKER_MODEL, "AI分析Worker默认模型"),
            (cls.CONFIG_WORKER_SANDBOX, "工单AI分析Worker沙箱", cls.DEFAULT_WORKER_SANDBOX, "AI分析Worker沙箱模式"),
            (
                cls.CONFIG_WORKER_TIMEOUT,
                "工单AI分析Worker超时秒数",
                str(cls.DEFAULT_WORKER_TIMEOUT),
                "AI分析Worker最大执行时长",
            ),
            (
                cls.CONFIG_WORKSPACE_ROOT,
                "工单AI分析工作区根目录",
                str(cls.DEFAULT_WORKSPACE_ROOT),
                "AI分析任务工作区根目录",
            ),
            (
                cls.CONFIG_AGENT_CODE,
                "工单AI分析Agent编码",
                cls.DEFAULT_AGENT_CODE,
                "AI分析任务优先投递的Agent编码，留空则自动选择在线Agent",
            ),
            (
                cls.CONFIG_SERVER_MAX_CONCURRENT_TASKS,
                "工单AI分析服务端并发任务数",
                str(cls.DEFAULT_SERVER_MAX_CONCURRENT_TASKS),
                "服务端同时处理的AI分析任务总数上限（所有Agent合计），超出部分在线程池排队等待",
            ),
            (
                cls.CONFIG_LOG_ANALYSIS_MODE,
                "工单AI日志分析模式",
                cls.DEFAULT_LOG_ANALYSIS_MODE,
                "AI分析日志处理模式：digest摘要、full_directory完整目录、hybrid摘要加完整目录",
            ),
            (
                cls.CONFIG_LOG_WINDOW_MISSING_STRATEGY,
                "工单AI时间窗口缺失策略",
                cls.DEFAULT_LOG_WINDOW_MISSING_STRATEGY,
                "时间窗口模式下数据库无截取正文时的处理策略：server_extract服务端截取、agent_extract由Agent截取",
            ),
        ]
        now = datetime.now()
        for config_key, config_name, config_value, remark in defaults:
            existing = db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
            if existing:
                continue
            db.add(
                SysConfig(
                    config_name=config_name,
                    config_key=config_key,
                    config_value=config_value,
                    config_type="Y",
                    create_by="system",
                    update_by="system",
                    create_time=now,
                    update_time=now,
                    remark=remark,
                )
            )
        db.flush()

    @classmethod
    def _resolve_project_name(cls, db: Session, project_id: int | None) -> str:
        """
        根据项目ID获取项目名称。
        :param db: 数据库会话
        :param project_id: 项目ID
        :return: 项目名称
        """
        if not project_id:
            return ""
        project = (
            db.query(HrmProject)
            .filter(
                HrmProject.project_id == project_id,
                HrmProject.status == QtrDataStatusEnum.normal.value,
                HrmProject.del_flag == "0",
            )
            .first()
        )
        return getattr(project, "project_name", "") or ""

    @classmethod
    def _resolve_version_id(cls, ticket: Ticket, request: TicketAiAnalysisRequestModel | None = None) -> int | None:
        """解析 AI 分析使用的版本中心ID。"""
        return request.version_id if request and request.version_id else ticket.affected_version_id

    @classmethod
    def _get_version_key(cls, db: Session, version_id: int | None) -> str:
        """按版本中心ID读取版本标识，仅用于 AI 提示词和结果展示（同步链路走 sync DAO）。"""
        version = TicketVersionDao.get_version_by_id_sync(db, version_id) if version_id else None
        return version.version_key if version else ""

    @classmethod
    def _resolve_mapping(
        cls,
        db: Session,
        ticket: Ticket,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> TicketAiRepoMapping | None:
        """
        解析 AI 仓库映射。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param request: AI分析请求对象
        :return: 仓库映射对象
        """
        version_id = cls._resolve_version_id(ticket, request)
        if not version_id:
            return None
        if request and request.mapping_id:
            mapping = TicketAiDao.get_repo_mapping_by_id(db, request.mapping_id)
            if (
                mapping
                and mapping.enabled
                and mapping.project_id == ticket.project_id
                and (mapping.version_id == version_id)
            ):
                return mapping
        if ticket.project_id:
            return TicketAiDao.get_repo_mapping_by_project_and_version_id(db, ticket.project_id, version_id)
        return None

    # --- 仓库映射自动派生（autoCreateRepoMapping）---

    # 自动派生映射的 remark 来源标记前缀：页面据此识别非人工记录
    AUTO_MAPPING_REMARK_PREFIX = "auto:"
    # 同项目自动派生记录的软上限兜底（配置缺失时的类级默认，与配置默认值一致）
    AUTO_MAPPING_MAX_PER_PROJECT_DEFAULT = 3

    @classmethod
    def _build_auto_mapping_candidate(
        cls,
        source_mapping: TicketAiRepoMapping,
        ticket: Ticket,
        version_id: int,
        version_key: str,
    ) -> TicketAiRepoMapping:
        """
        按同项目既有映射构造自动派生映射实体（不落库）。

        字段口径：repo_url 抄源映射（保存链路的协议归一在这里手动套用，HTTP 形式
        对凭据管理器/克隆兜底最稳）；branch_name 留空——智能匹配按 versionKey 解析
        分支并在任务回传时沉淀；local/workspace/command 全空走 Agent 默认推导；
        remark 带 auto: 前缀与源映射 ID，页面可见可人工接管。
        :param source_mapping: 同项目既有映射（仓库地址来源）
        :param ticket: 工单对象（取项目信息）
        :param version_id: 版本中心ID
        :param version_key: 版本号文本（写入 remark 便于人工识别）
        :return: 未落库的映射实体
        """
        # 协议归一复用保存链路同一方法（scp/ssh → http），HTTP 形式对凭据管理器与克隆兜底最稳
        normalized_repo_url, _ = cls._normalize_mapping_repo_url(str(source_mapping.repo_url or ""))
        return TicketAiRepoMapping(
            project_id=ticket.project_id,
            project_name=str(getattr(ticket, "project_name", "") or ""),
            version_id=version_id,
            repo_url=normalized_repo_url,
            branch_name="",
            local_repo_path="",
            workspace_root="",
            worker_command="",
            is_default=False,
            enabled=True,
            remark=(
                f"{cls.AUTO_MAPPING_REMARK_PREFIX} 发起AI分析自动派生 | version={version_key or version_id} "
                f"| source_mapping_id={source_mapping.mapping_id}"
            ),
            create_by="system(auto)",
            update_by="system(auto)",
        )

    @classmethod
    def _try_auto_create_mapping(
        cls,
        db: Session,
        ticket: Ticket,
        version_id: int,
        version_key: str,
    ) -> tuple[TicketAiRepoMapping | None, str]:
        """
        尝试为缺失映射的版本自动派生仓库映射（同步链路）。

        前置条件（任一不满足返回 None+原因，调用方回退显式报错）：
        - 配置开关 logPullDefaults.autoCreateRepoMapping 开启（默认关）；
        - 同项目存在 enabled 映射（repo_url 抄最新一条）；
        - 同项目自动派生记录数未超上限（autoCreateRepoMappingMaxPerProject）。
        并发防护：创建前按唯一键预检，IntegrityError 撞键视为并发已建，回查返回。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param version_id: 版本中心ID
        :param version_key: 版本号文本
        :return: (新建/已存在的映射, 说明文本)；未满足条件返回 (None, 原因)
        """
        try:
            from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

            log_pull_defaults = (
                TicketSyncConfigService.load_sync_config_sync(db).get("logPullDefaults") or {}
            )
            auto_enabled = bool(log_pull_defaults.get("autoCreateRepoMapping"))
            max_per_project = int(
                log_pull_defaults.get("autoCreateRepoMappingMaxPerProject")
                or cls.AUTO_MAPPING_MAX_PER_PROJECT_DEFAULT
            )
        except Exception as config_exc:
            logger.warning(f"仓库映射自动派生读配置失败（跳过自动创建）: {config_exc}")
            return None, "auto_mapping_config_error"

        if not auto_enabled:
            return None, "auto_mapping_disabled"

        if not ticket.project_id:
            return None, "no_project"

        # 仓库地址来源：同项目 enabled 映射取最近更新的一条
        source_mapping = (
            db.query(TicketAiRepoMapping)
            .filter(TicketAiRepoMapping.project_id == ticket.project_id, TicketAiRepoMapping.enabled.is_(True))
            .order_by(TicketAiRepoMapping.is_default.desc(), TicketAiRepoMapping.update_time.desc())
            .first()
        )
        if not source_mapping or not str(source_mapping.repo_url or "").strip():
            return None, "no_source_mapping"

        # 同项目自动派生数量上限：按 remark 前缀识别来源（防版本混乱项目批量灌水）
        auto_count = (
            db.query(TicketAiRepoMapping)
            .filter(
                TicketAiRepoMapping.project_id == ticket.project_id,
                TicketAiRepoMapping.remark.like(f"{cls.AUTO_MAPPING_REMARK_PREFIX}%"),
            )
            .count()
        )
        if auto_count >= max_per_project:
            logger.warning(
                f"仓库映射自动派生已达单项目上限: project_id={ticket.project_id}, "
                f"auto_count={auto_count}, max={max_per_project}"
            )
            return None, "auto_mapping_limit_reached"

        # 唯一键预检（并发窗口内可能已被其他请求建好）
        existing = TicketAiDao.get_repo_mapping_by_project_and_version_id(db, ticket.project_id, version_id)
        if existing:
            return existing, "already_exists"

        candidate = cls._build_auto_mapping_candidate(source_mapping, ticket, version_id, version_key)
        try:
            created = TicketAiDao.add_repo_mapping(db, candidate)
            db.flush()
            logger.info(
                f"仓库映射自动派生成功: mapping_id={created.mapping_id}, project_id={ticket.project_id}, "
                f"version_id={version_id}, repo_url={created.repo_url}, source_mapping_id={source_mapping.mapping_id}"
            )
            return created, "created"
        except IntegrityError:
            # 并发撞唯一键：回滚本条插入后回查已存在映射（幂等语义）
            db.rollback()
            existing = TicketAiDao.get_repo_mapping_by_project_and_version_id(db, ticket.project_id, version_id)
            if existing:
                return existing, "created_by_concurrent"
            return None, "integrity_error_unknown"

    @classmethod
    async def _try_auto_create_mapping_async(
        cls,
        db: AsyncSession,
        ticket: Ticket,
        version_id: int,
        version_key: str,
    ) -> tuple[TicketAiRepoMapping | None, str]:
        """异步链路变体：语义与 _try_auto_create_mapping 一致。"""
        try:
            from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

            log_pull_defaults = (
                (await TicketSyncConfigService.load_sync_config(db)).get("logPullDefaults") or {}
            )
            auto_enabled = bool(log_pull_defaults.get("autoCreateRepoMapping"))
            max_per_project = int(
                log_pull_defaults.get("autoCreateRepoMappingMaxPerProject")
                or cls.AUTO_MAPPING_MAX_PER_PROJECT_DEFAULT
            )
        except Exception as config_exc:
            logger.warning(f"仓库映射自动派生读配置失败（跳过自动创建）: {config_exc}")
            return None, "auto_mapping_config_error"

        if not auto_enabled:
            return None, "auto_mapping_disabled"

        if not ticket.project_id:
            return None, "no_project"

        source_mapping = (
            (await db.execute(
                select(TicketAiRepoMapping)
                .where(
                    TicketAiRepoMapping.project_id == ticket.project_id,
                    TicketAiRepoMapping.enabled.is_(True),
                )
                .order_by(TicketAiRepoMapping.is_default.desc(), TicketAiRepoMapping.update_time.desc())
                .limit(1)
            )).scalars().first()
        )
        if not source_mapping or not str(source_mapping.repo_url or "").strip():
            return None, "no_source_mapping"

        auto_count = len((
            await db.execute(
                select(TicketAiRepoMapping.mapping_id).where(
                    TicketAiRepoMapping.project_id == ticket.project_id,
                    TicketAiRepoMapping.remark.like(f"{cls.AUTO_MAPPING_REMARK_PREFIX}%"),
                )
            )
        ).all())
        if auto_count >= max_per_project:
            logger.warning(
                f"仓库映射自动派生已达单项目上限: project_id={ticket.project_id}, "
                f"auto_count={auto_count}, max={max_per_project}"
            )
            return None, "auto_mapping_limit_reached"

        existing = await TicketAiDao.get_repo_mapping_by_project_and_version_id_async(
            db, ticket.project_id, version_id
        )
        if existing:
            return existing, "already_exists"

        candidate = cls._build_auto_mapping_candidate(source_mapping, ticket, version_id, version_key)
        try:
            created = await TicketAiDao.add_repo_mapping_async(db, candidate)
            await db.flush()
            logger.info(
                f"仓库映射自动派生成功: mapping_id={created.mapping_id}, project_id={ticket.project_id}, "
                f"version_id={version_id}, repo_url={created.repo_url}, source_mapping_id={source_mapping.mapping_id}"
            )
            return created, "created"
        except IntegrityError:
            await db.rollback()
            existing = await TicketAiDao.get_repo_mapping_by_project_and_version_id_async(
                db, ticket.project_id, version_id
            )
            if existing:
                return existing, "created_by_concurrent"
            return None, "integrity_error_unknown"

    @classmethod
    def _resolve_log_pull_record(
        cls, db: Session, ticket_id: int, record_id: int | None = None
    ) -> TicketLogPullRecord | None:
        """
        解析用于 AI 分析的日志拉取记录。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 指定日志记录ID
        :return: 日志拉取记录对象
        """
        if record_id:
            record = TicketLogPullDao.get_record_by_id(db, record_id)
            if not record or record.ticket_id != ticket_id or record.status != "success":
                return None
            return record
        # AI 分析只使用已完成下载的日志，避免“最新”记录仍在拉取或已经失败时下发无效日志。
        return TicketLogPullDao.get_latest_success_record_by_ticket_id(db, ticket_id)

    @classmethod
    def _ensure_version_id_for_analysis(
        cls,
        db: Session,
        ticket: Ticket,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> tuple[int | None, TicketLogPullRecord | None]:
        """
        解析 AI 分析版本中心ID，缺失时尝试从日志拉取记录提取并回填。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param request: AI分析请求对象
        :return: 版本中心ID与用于分析的日志记录
        """
        selected_log_record = cls._resolve_log_pull_record(
            db,
            ticket.ticket_id,
            request.log_pull_record_id if request else None,
        )
        version_id = cls._resolve_version_id(ticket, request)
        if version_id:
            return version_id, selected_log_record

        candidate_records: list[TicketLogPullRecord] = []
        if selected_log_record:
            candidate_records.append(selected_log_record)
        latest_success_record = TicketLogPullDao.get_latest_success_record_by_ticket_id(db, ticket.ticket_id)
        if latest_success_record and all(record.id != latest_success_record.id for record in candidate_records):
            candidate_records.append(latest_success_record)

        for record in candidate_records:
            version_id = TicketLogPullService.ensure_ticket_version_id_from_log(db, ticket.ticket_id, record.id)
            if version_id:
                refreshed_ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id)
                if refreshed_ticket:
                    ticket.affected_version_id = refreshed_ticket.affected_version_id
                return version_id, record
        return None, selected_log_record or latest_success_record

    @classmethod
    def _resolve_agent_code(cls, db: Session, requested_agent_code: str | None = None) -> str:
        """
        解析 AI 分析任务使用的 Agent 编码。
        :param db: 数据库会话
        :param requested_agent_code: 请求指定的 Agent 编码
        :return: Agent 编码
        """
        agent_model = cls._agent_model()
        requested_code = str(requested_agent_code or "").strip()
        if requested_code:
            # AgentDao 已异步化，本方法处于同步链路（同步 Session），此处内联同步查询避免协程泄漏
            if db.query(agent_model).filter(
                agent_model.agent_code == requested_code, agent_model.del_flag == 1
            ).first():
                return requested_code
            return ""
        configured_agent_code = cls._get_config_text(db, cls.CONFIG_AGENT_CODE, cls.DEFAULT_AGENT_CODE)
        if configured_agent_code and db.query(agent_model).filter(
            agent_model.agent_code == configured_agent_code, agent_model.del_flag == 1
        ).first():
            return configured_agent_code
        agent_model = cls._agent_model()
        online_agent = (
            db.query(agent_model.agent_code)
            .filter(
                agent_model.del_flag == 1,
                agent_model.status == 2,
                agent_model.agent_code.isnot(None),
                agent_model.agent_code != "",
            )
            .order_by(agent_model.agent_id)
            .first()
        )
        if online_agent and online_agent[0]:
            return str(online_agent[0]).strip()
        return ""

    @classmethod
    def _validate_agent_connected(cls, db: Session, requested_agent_code: str | None = None) -> tuple[bool, str, str]:
        """
        校验 AI 分析任务提交时是否存在可用 Agent。
        :param db: 数据库会话
        :param requested_agent_code: 请求或 Provider 指定的 Agent 编码
        :return: (是否可用, 错误信息, 实际解析到的 Agent 编码)
        """
        requested_code = str(requested_agent_code or "").strip()
        if requested_code and not AgentDao.get_agent_by_code(db, requested_code):
            return False, f"Agent[{requested_code}]不存在，请先在 Agent 管理中创建记录", ""
        agent_code = cls._resolve_agent_code(db, requested_agent_code)
        if not agent_code:
            return False, "未找到可用的 Agent，请先启动本地 Agent 并连接到服务端", ""
        return True, "", agent_code

    @staticmethod
    def _agent_model():
        """
        返回 Agent ORM 模型，避免循环导入时提前实例化。
        :return: Agent ORM 模型
        """
        from module_hrm.entity.do.agent_do import QtrAgent

        return QtrAgent

    @classmethod
    def _count_online_agents(cls, db: Session) -> int:
        """
        统计当前数据库里标记为在线的 Agent 数量。
        :param db: 数据库会话
        :return: 在线 Agent 数量
        """
        agent_model = cls._agent_model()
        return (
            db.query(agent_model)
            .filter(
                agent_model.del_flag == 1,
                agent_model.status == 2,
                agent_model.agent_code.isnot(None),
                agent_model.agent_code != "",
            )
            .count()
        )

    @classmethod
    def _build_agent_gateway_url(cls, path: str) -> str:
        """
        构建本机 FastAPI 网关地址。

        该请求通过 127.0.0.1 直连当前 FastAPI 进程，不经过反向代理，
        因此不能拼接面向浏览器的 ``app_root_path``。``root_path`` 只由
        反向代理转发外部请求时使用；拼接到本机请求会在未配置同样
        ``root_path`` 的 API 进程中直接命中 404。
        :param path: 访问路径
        :return: 完整 URL
        """
        normalized_path = str(path or "").strip()
        if not normalized_path.startswith("/"):
            normalized_path = f"/{normalized_path}"
        return f"http://127.0.0.1:{AppConfig.app_port}{normalized_path}"

    @classmethod
    def _build_agent_request_id(cls, task_id: int | str) -> str:
        """
        为一次 Agent 执行尝试生成唯一请求ID。

        服务端任务重试必须绕过 Agent 网关对旧请求的失败缓存，但同一个任务的
        请求指纹仍保持不变，用于服务端成功结果幂等。因此请求ID要区分每次
        执行尝试，不能直接使用任务ID。
        :param task_id: 工单 AI 分析任务ID
        :return: 本次 Agent 执行尝试的唯一请求ID
        """
        return f"ticket-ai-analysis:{task_id}:attempt:{snowIdWorker.get_id()}"

    @classmethod
    def _send_agent_request_via_gateway(
        cls,
        agent_code: str,
        request_payload: dict[str, Any],
        request_id: str,
        timeout_seconds: int | float,
    ) -> HandleResponse:
        """
        通过本机 FastAPI 网关发送 AI 分析请求。
        :param agent_code: Agent 编码
        :param request_payload: 发给 Agent 的请求内容
        :param request_id: 请求ID
        :param timeout_seconds: 请求超时时间
        :return: 网关返回结果
        """
        gateway_url = cls._build_agent_gateway_url(f"/qtr/agent/ai-analysis/send/{agent_code}")
        request_timeout = max(float(timeout_seconds or 120), 60.0) + 120.0
        payload = {
            "message": request_payload,
            "requestId": request_id,
            "timeoutSeconds": timeout_seconds,
        }
        with httpx.Client(timeout=request_timeout) as client:
            response = client.post(gateway_url, json=payload)
            response.raise_for_status()
            return HandleResponse.validate_transport_payload(response.text)


    @classmethod
    def _normalize_log_analysis_mode(cls, mode: str | None) -> str:
        """
        归一化日志分析模式。
        :param mode: 原始模式值
        :return: 可识别的日志分析模式
        """
        normalized = str(mode or "").strip().lower()
        return normalized if normalized in cls.LOG_ANALYSIS_MODES else cls.DEFAULT_LOG_ANALYSIS_MODE

    @classmethod
    def _normalize_log_window_missing_strategy(cls, strategy: str | None) -> str:
        """
        归一化时间窗口缺失策略。
        :param strategy: 原始策略值
        :return: 可识别的缺失策略
        """
        normalized = str(strategy or "").strip().lower()
        return (
            normalized if normalized in cls.LOG_WINDOW_MISSING_STRATEGIES else cls.DEFAULT_LOG_WINDOW_MISSING_STRATEGY
        )

    @classmethod
    def _resolve_log_analysis_options(
        cls,
        db: Session,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> dict[str, str]:
        """
        解析 AI 日志分析选项，手动请求优先，系统配置兜底。
        :param db: 数据库会话
        :param request: AI分析请求对象
        :return: 日志分析选项
        """
        configured_mode = cls._get_config_text(db, cls.CONFIG_LOG_ANALYSIS_MODE, cls.DEFAULT_LOG_ANALYSIS_MODE)
        configured_strategy = cls._get_config_text(
            db,
            cls.CONFIG_LOG_WINDOW_MISSING_STRATEGY,
            cls.DEFAULT_LOG_WINDOW_MISSING_STRATEGY,
        )
        return {
            "mode": cls._normalize_log_analysis_mode(
                request.log_analysis_mode if request and request.log_analysis_mode else configured_mode
            ),
            "windowMissingStrategy": cls._normalize_log_window_missing_strategy(
                request.log_window_missing_strategy
                if request and request.log_window_missing_strategy
                else configured_strategy
            ),
        }

    @staticmethod
    def _parse_request_datetime(value: datetime | str | None) -> datetime | None:
        """
        解析 AI 分析请求中的时间值。
        :param value: datetime 或字符串
        :return: datetime，无法解析时返回 None
        """
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(text[: len(fmt)], fmt)
            except Exception:
                continue
        try:
            return datetime.fromisoformat(text)
        except Exception:
            return None

    @classmethod
    def _resolve_request_log_time_range(
        cls,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> tuple[datetime | None, datetime | None]:
        """
        解析本次 AI 分析指定的日志时间窗口。
        :param request: AI分析请求对象
        :return: 开始时间和结束时间
        """
        if not request:
            return None, None
        begin_time = cls._parse_request_datetime(request.log_begin_time)
        end_time = cls._parse_request_datetime(request.log_end_time)
        if begin_time or end_time:
            return begin_time, end_time
        point_time = cls._parse_request_datetime(request.log_point_time)
        if not point_time:
            return None, None
        before_minutes = max(int(request.range_before_minutes or 0), 0)
        after_minutes = max(int(request.range_after_minutes or 0), 0)
        if before_minutes == 0 and after_minutes == 0:
            return None, None
        return point_time - timedelta(minutes=before_minutes), point_time + timedelta(minutes=after_minutes)

    @classmethod
    def _resolve_ai_provider(cls, db: Session, provider_code: str | None = None):
        """
        解析 AI Provider 配置。
        :param db: 数据库会话
        :param provider_code: Provider编码
        :return: Provider数据库对象或None
        """
        normalized_code = str(provider_code or "").strip()
        if not normalized_code:
            return None
        return AiProviderDao.get_ai_provider_by_code(db, normalized_code)

    @staticmethod
    async def _build_worker_runtime_config_context(
        selected_provider,
        requested_model_name: str,
        db: Session | AsyncSession,
        selected_executor: str | None = None,
    ) -> dict[str, Any]:
        """
        合并 Provider 级与模型级运行时配置（wire 协议/上下文窗口/思考档位）。

        模型级 capability_overrides 需按编码查询模型目录行获取；按会话类型
        分派同步/异步 DAO（异步会话传给同步 db.query 会抛 AttributeError，
        2026-10-01 prod 第六次复现），同步/异步两条任务启动链路共用本方法，
        保证 context 快照结构一致。合并后按本次执行器转换 wire 协议取值
        （codex 只认 responses/chat，平台协议编码直接下发会导致 Worker 启动失败）。
        :param selected_provider: 已解析的 Provider 数据库对象
        :param requested_model_name: 用户显式选择的模型名（可为空）
        :param db: 数据库会话（同步或异步，用于查询模型目录）
        :param selected_executor: 本次任务的执行器编码（可为空，空时按平台编码透传）
        :return: 运行时配置字典，无有效配置时为空 dict
        """
        model_overrides = None
        if requested_model_name:
            if isinstance(db, AsyncSession):
                model_row = await AiProviderModelDao.get_provider_model_by_id_async(
                    db, getattr(selected_provider, "provider_id", 0), requested_model_name
                )
            else:
                model_row = AiProviderModelDao.get_provider_model_by_id(
                    db, getattr(selected_provider, "provider_id", 0), requested_model_name
                )
            if model_row is not None:
                model_overrides = getattr(model_row, "capability_overrides", None)
        runtime_config = build_worker_runtime_config(
            getattr(selected_provider, "connection_config", None),
            model_overrides,
            str(getattr(selected_provider, "api_protocol", "") or ""),
        )
        return convert_wire_protocol_for_executor(runtime_config, selected_executor)

    @classmethod
    def _resolve_executor(
        cls,
        provider,
        requested_executor: str | None = None,
    ) -> str | None:
        """
        解析工单 AI 分析本次使用的执行器。
        解析优先级：请求显式指定 > Provider 默认执行器 > Provider 支持的首个分析执行器 > codex 兜底。
        :param provider: Provider 数据库对象
        :param requested_executor: 请求指定的执行器编码
        :return: 解析后的执行器编码
        """
        requested = str(requested_executor or "").strip()
        if requested:
            return requested
        if provider:
            preferred = AiProviderCapabilityService.resolve_preferred_executor(provider)
            if preferred:
                return preferred
        return "codex"

    @staticmethod
    def _normalize_provider_worker_env(worker_env: Any) -> dict[str, str]:
        """
        将 Provider Worker环境配置归一化为环境变量字典。
        :param worker_env: Worker环境配置
        :return: 环境变量字典
        """
        if not isinstance(worker_env, dict):
            return {}
        env_overrides: dict[str, str] = {}
        for key, value in worker_env.items():
            if key in (None, "") or value in (None, ""):
                continue
            env_overrides[str(key)] = str(value)
        return env_overrides

    @classmethod
    def _build_provider_env_overrides(
        cls,
        provider,
        observability_config: dict[str, Any] | None = None,
        session_id: str | None = None,
        observability_trace: dict[str, str] | None = None,
        user_id: str | None = None,
    ) -> dict[str, str]:
        """
        根据 Provider 配置构建 Worker 环境变量覆盖项。
        Codex 使用 OPENAI_API_KEY，Claude Code 使用 ANTHROPIC_API_KEY，
        同时保留对方 key 的兼容性。
        :param provider: Provider数据库对象
        :param observability_config: 可观测上报配置，非空时注入OTEL变量（供Agent任务span上报）
        :param session_id: 可观测会话ID，用于Agent任务span与平台Sessions聚合
        :param observability_trace: 任务级trace上下文（trace_id/span_id），下发供Agent任务span复用
        :return: 环境变量覆盖项
        """
        if not provider:
            return {}
        # 先合并扩展环境变量，再写入 Provider 的核心连接信息。
        # workerEnv 只用于补充 Worker 参数，不能覆盖当前工单明确选择的 Provider
        # 的密钥、地址和模型，否则会出现“界面选择了 Provider，但 Agent 仍调用旧地址”的问题。
        env_overrides: dict[str, str] = cls._normalize_provider_worker_env(getattr(provider, "worker_env", None))
        try:
            secret_key = ApiKeyUtil.decrypt_api_key(provider.api_key_cipher_text)
        except Exception as exc:
            raise ValueError(f"Provider密钥解密失败: {exc}") from exc
        api_protocol = str(getattr(provider, "api_protocol", "") or "").strip().lower()
        if secret_key:
            if api_protocol == "anthropic_messages":
                env_overrides["ANTHROPIC_API_KEY"] = secret_key
                env_overrides["OPENAI_API_KEY"] = secret_key
            else:
                env_overrides["OPENAI_API_KEY"] = secret_key
                env_overrides["ANTHROPIC_API_KEY"] = secret_key
        base_url = str(getattr(provider, "base_url", "") or "").strip()
        if base_url:
            if api_protocol == "anthropic_messages":
                env_overrides["ANTHROPIC_BASE_URL"] = base_url
            env_overrides["OPENAI_BASE_URL"] = base_url
        model_name = str(getattr(provider, "default_model", "") or "").strip()
        if model_name:
            env_overrides["OPENAI_MODEL"] = model_name
            env_overrides["ANTHROPIC_MODEL"] = model_name
        provider_code = str(getattr(provider, "provider_code", "") or "").strip()
        provider_name = str(getattr(provider, "provider_name", "") or "").strip()
        if provider_code:
            env_overrides["AI_PROVIDER_CODE"] = provider_code
        # 可观测环境注入：主开关开启即下发基础 OTLP 配置——任务级 span 由 Agent
        # 侧直连平台上报（服务端与可观测平台可能网络隔离，Agent 机器天然可达）。
        # CLI 原生遥测（CODEX_OTEL_ENABLED/CLAUDE_CODE_ENABLE_TELEMETRY/
        # TRACEPARENT 等）已下线：CLI SDK 批量导出会在平台拆出多行并重复计数 token，
        # 任务粒度统一由 Agent 任务span承担。
        if observability_config and provider is not None and bool(
            getattr(provider, "observability_enabled", False)
        ):
            otel_endpoint = str(observability_config.get("endpoint") or "").strip()
            otel_auth = str(observability_config.get("auth_header") or "").strip()
            if otel_endpoint and otel_auth:
                env_overrides.update(
                    {
                        "OTEL_EXPORTER_OTLP_ENDPOINT": otel_endpoint,
                        "OTEL_EXPORTER_OTLP_PROTOCOL": "http/protobuf",
                        "OTEL_EXPORTER_OTLP_HEADERS": f"Authorization={otel_auth}",
                        "OTEL_SERVICE_NAME": str(observability_config.get("service_name") or "ticket-ai-analysis"),
                    }
                )
                if session_id:
                    env_overrides["OTEL_SESSION_ID"] = session_id
                if user_id:
                    env_overrides["OTEL_USER_ID"] = user_id
                if observability_trace:
                    env_overrides["OTEL_TRACE_ID"] = str(observability_trace.get("trace_id") or "")
                    env_overrides["OTEL_SPAN_ID"] = str(observability_trace.get("span_id") or "")
        if provider_name:
            env_overrides["AI_PROVIDER_NAME"] = provider_name
        platform_code = str(getattr(provider, "platform_code", "") or "").strip()
        if platform_code:
            env_overrides["AI_PROVIDER_PLATFORM"] = platform_code
        if getattr(provider, "provider_level", None) is not None:
            env_overrides["AI_PROVIDER_LEVEL"] = str(provider.provider_level)
        return env_overrides

    @staticmethod
    def _build_agent_request_payload(
        *,
        task_id: int,
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        context_payload: dict[str, Any],
        provider_env_overrides: dict[str, str] | None = None,
        ticket_payload: dict[str, Any],
        timeline_payload: Any,
        prompt_template: str,
        schema_payload: dict[str, Any],
        result_path: str,
        timeout_sec: int,
        resume: bool = False,
        resume_from_workspace_path: str | None = None,
        submitted_by_name: str | None = None,
        submitted_by_id: int | None = None,
        backend_log_tid: str = "",
        slice_plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        构建发送给 Agent 的 AI 分析请求体。
        :param task_id: 任务ID
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :param context_payload: 上下文快照
        :param ticket_payload: 工单快照
        :param timeline_payload: 工单时间线快照
        :param prompt_template: 提示词模板
        :param schema_payload: JSON Schema
        :param result_path: 结果文件路径
        :param resume: 是否复用上次分析会话
        :param resume_from_workspace_path: 上次任务 workspace 路径
        :param slice_plan: 拆分链路扩展段（planning/forensic/merge 角色契约；
            None 即传统单任务，不下发该段）
        :return: 请求体
        """
        # 顶层 ticket 写入工作区 ticket.json（Worker prompt 引导优先阅读）且
        # 客户端用于日志摘要关键词，extraData 按分析白名单裁剪后再下发；
        # context 内原样含有一份相同 ticket（41550B/份），消费方只有服务端轻量
        # 快照（取 ticketId/projectId）与指纹组装（取 AI 回写字段），客户端零读取，
        # 这里从下发的 context 副本中移除 ticket 键，重复内容只保留顶层一份。
        # 注意：本方法是 staticmethod（签名无 cls 且全 keyword-only，classmethod
        # 隐式注入的 cls 会占第一个位置参数直接 TypeError），须用显式类名调用。
        slim_ticket_payload = TicketAiAnalysisService._json_safe_value(ticket_payload)
        if isinstance(slim_ticket_payload, dict):
            slim_ticket_payload["extraData"] = TicketAiAnalysisService._slim_extra_data_for_ai(
                slim_ticket_payload.get("extraData"), TicketAiAnalysisService.AI_TICKET_EXTRA_DATA_KEYS
            )
        slim_context = dict(context_payload) if isinstance(context_payload, dict) else {}
        slim_context.pop("ticket", None)
        # 顶层 mapping 注入版本号：与 context.mapping.versionKey 同源（context 构建时已注入），
        # Agent 端仓库分支智能解析直接读顶层 mapping.versionKey，不必解析嵌套 context。
        top_mapping_payload = TicketAiAnalysisService._json_safe_value(
            CamelCaseUtil.transform_result(mapping)
        )
        top_version_key = ""
        if isinstance(context_payload, dict):
            context_mapping = context_payload.get("mapping")
            if isinstance(context_mapping, dict):
                top_version_key = str(context_mapping.get("versionKey") or "").strip()
        if top_version_key:
            top_mapping_payload["versionKey"] = top_version_key
        payload = {
            "requestType": TstepTypeEnum.ai_analysis.value,
            "command": "run_ticket_ai_analysis",
            "taskId": task_id,
            "ticketId": ticket.ticket_id,
            "projectId": ticket.project_id,
            "ticketNo": ticket.ticket_no,
            "mapping": top_mapping_payload,
            "context": TicketAiAnalysisService._json_safe_value(slim_context),
            "ticket": slim_ticket_payload,
            "timeline": TicketAiAnalysisService._json_safe_value(timeline_payload),
            "promptTemplate": prompt_template,
            "resultSchema": schema_payload,
            "resultPath": result_path,
            "timeoutSec": timeout_sec,
            "providerEnv": TicketAiAnalysisService._json_safe_value(provider_env_overrides or {}),
        }
        # 提交人信息随 payload 下发：Agent 上报可观测 span 时映射为 user.id（平台 Users 页签）
        if submitted_by_name:
            payload["submittedByName"] = submitted_by_name
        if submitted_by_id:
            payload["submittedById"] = submitted_by_id
        # 后端日志取证目标 tid（顶层下发；Agent 端据此预拉取 evidence。tid 无敏感内容）
        if backend_log_tid:
            payload["backendLogTid"] = backend_log_tid
        if resume:
            payload["resume"] = True
        if resume_from_workspace_path:
            payload["resumeFromWorkspacePath"] = resume_from_workspace_path
        # 拆分链路契约段：Agent 侧按 sliceRole 区分规划轮（只出 manifest 概要）、
        # 取证子任务（只出 findings.json）与汇总任务（出标准 result schema）。
        # 传统单任务不下发该段，Agent 行为与历史完全一致。
        if slice_plan:
            payload["slicePlan"] = slice_plan
        return payload

    @staticmethod
    def _extract_agent_response_result(response: Any) -> dict[str, Any]:
        """
        提取 Agent 响应中的 result 内容。
        :param response: Agent 响应对象
        :return: result 字典
        """
        if response is None:
            return {}
        if isinstance(response, dict):
            result = response.get("result")
            if isinstance(result, dict):
                return result
            if isinstance(response.get("analysis_result"), dict):
                return response["analysis_result"]
            return {}
        result = getattr(response, "result", None)
        if isinstance(result, dict):
            return result
        return {}

    # 旧版 Agent 兜底截断长度：与新版 Agent 回传摘要长度（RAW_OUTPUT_SUMMARY_CHARS=8000）
    # 保持同量级，超长部分就地丢弃；完整内容以 Agent 本地 stdout_path 文件为准。
    RESPONSE_RAW_OUTPUT_MAX_CHARS = 8000

    # MCP 自助取证兜底 POS 拉取预算（实际以配置 logPullDefaults.mcpPosPullMaxPerTask
    # 为准，与 MCP 回调 controller 同口径）；下发给 Agent 端写入 MCP 工具说明，
    # 实际预算以服务端 controller 校验为准。
    MCP_POS_PULL_MAX_PER_TASK = 20

    @classmethod
    def _truncate_response_raw_output(cls, response_object: Any) -> None:
        """
        就地截断 Agent 响应 result 内的超大 raw_output 字段。

        背景：raw_output 曾整包回传完整 stdout（实测单次 8MB），WebSocket 分片
        接收 + JSON 序列化 + 响应模型驻留会叠加出百 MB 级内存峰值，是两次容器
        OOM 的直接诱因。新版 Agent 已在回传前截断；本方法兜底旧版 Agent。截断
        只影响响应在服务端的驻留与审计摘要，不影响 analysis_result 的解析与写回。

        :param response_object: Agent 内层响应对象（dict 或 pydantic 模型）
        :return: 无
        """
        if response_object is None:
            return
        try:
            result: Any
            if isinstance(response_object, dict):
                result = response_object.get("result")
            else:
                result = getattr(response_object, "result", None)
            if not isinstance(result, dict):
                return
            raw_output = result.get("raw_output")
            if isinstance(raw_output, str) and len(raw_output) > cls.RESPONSE_RAW_OUTPUT_MAX_CHARS:
                result["raw_output"] = raw_output[: cls.RESPONSE_RAW_OUTPUT_MAX_CHARS]
                logger.warning(
                    f"Agent响应raw_output超长已截断: originalChars={len(raw_output)}, "
                    f"truncatedTo={cls.RESPONSE_RAW_OUTPUT_MAX_CHARS}"
                )
        except Exception as exc:
            # 截断失败不影响响应解析主流程。
            logger.debug(f"截断Agent响应raw_output失败: error={exc}")

    @staticmethod
    def _summarize_failure_diagnostics(diagnostics: Any) -> str:
        """
        汇总 Agent 失败诊断明细为一段可读摘要，用于并入任务失败信息。

        典型输入是客户端 ai_analysis_error 事件携带的 diagnostics 列表，
        每项含 code / message（如 AI_WORKER_RESULT_UNPARSEABLE + 输出头部预览）。
        解析层失败时任务表 error_message 只剩通用文案，排查必须翻审计；
        摘要并入后列表页即可直接看到具体断点（生产 INC00002000624N 排查产物）。
        :param diagnostics: 诊断明细（列表/字典/None 等）
        :return: 摘要文本；无有效内容时返回空字符串
        """
        if not diagnostics:
            return ""
        entries: list[dict[str, Any]] = []
        if isinstance(diagnostics, dict):
            entries = [diagnostics]
        elif isinstance(diagnostics, list):
            entries = [item for item in diagnostics if isinstance(item, dict)]
        messages: list[str] = []
        for item in entries:
            code = str(item.get("code") or "").strip()
            message = re.sub(r"\s+", " ", str(item.get("message") or "").strip())
            if not message:
                continue
            # 预览类信息截断，避免长输出撑爆 error_message（Text 字段但通知会引用）
            if len(message) > 160:
                message = message[:160] + "…"
            messages.append(f"{code}: {message}" if code else message)
        return "；".join(messages[:3])

    @staticmethod
    def _resolve_agent_failure_message(
        response_object: Any,
        agent_response: Any,
        response_payload: dict[str, Any],
        raw_stdout: str = "",
        raw_stderr: str = "",
    ) -> str:
        """
        提取 Agent 失败原因，优先使用内层响应的真实错误而不是外层通用成功消息。
        :param response_object: Agent 内层响应对象
        :param agent_response: 网关包装响应对象
        :param response_payload: Agent result 字典
        :param raw_stdout: 网关响应原始文本
        :param raw_stderr: 网关错误文本
        :return: 面向任务记录的失败原因
        """
        candidates: list[Any] = []
        if isinstance(response_payload, dict):
            candidates.extend([response_payload.get("error_message"), response_payload.get("message")])
        if isinstance(response_object, dict):
            candidates.extend([response_object.get("error_message"), response_object.get("message")])
        else:
            candidates.extend(
                [
                    getattr(response_object, "error_message", None),
                    getattr(response_object, "message", None),
                ]
            )
        candidates.extend(
            [
                getattr(agent_response, "error_message", None),
                getattr(agent_response, "message", None),
            ]
        )
        generic_messages = {"操作成功", "success", "ok"}
        for candidate in candidates:
            message = str(candidate or "").strip()
            if message and message.lower() not in generic_messages:
                return message
        return TicketAiAnalysisService._summarize_worker_error(
            raw_stderr,
            raw_stdout,
            "AI Agent 未返回可解析的分析结果",
        )

    @staticmethod
    def _to_optional_int(value: Any) -> int | None:
        """
        将 Token 计数字段安全转换为整数。
        :param value: 原始值
        :return: 整数值，无法转换时返回 None
        """
        if value in (None, ""):
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        text_value = str(value).strip().replace(",", "")
        if not text_value:
            return None
        try:
            return int(text_value)
        except Exception:
            try:
                return int(float(text_value))
            except Exception:
                return None

    @classmethod
    def _find_token_usage_payload(cls, candidate: Any) -> dict[str, Any] | None:
        """
        递归查找结构中的 Token 用量对象。
        :param candidate: 待查找对象
        :return: Token 用量字典
        """
        if isinstance(candidate, dict):
            direct_keys = {
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "input_tokens",
                "output_tokens",
                "inputTokens",
                "outputTokens",
                "totalTokens",
            }
            if any(key in candidate for key in direct_keys):
                return candidate
            for key in ("usage", "token_usage", "tokenUsage"):
                payload = candidate.get(key)
                if isinstance(payload, dict):
                    return payload
            for key in ("result", "data", "message", "response", "structured_output", "structuredOutput"):
                payload = cls._find_token_usage_payload(candidate.get(key))
                if payload is not None:
                    return payload
            for value in candidate.values():
                payload = cls._find_token_usage_payload(value)
                if payload is not None:
                    return payload
            return None
        if isinstance(candidate, (list, tuple)):
            for item in candidate:
                payload = cls._find_token_usage_payload(item)
                if payload is not None:
                    return payload
        return None

    @classmethod
    def _extract_token_usage_payload(cls, *candidates: Any) -> dict[str, Any] | None:
        """
        从多个候选对象中提取原始 Token 用量。
        :param candidates: 候选对象列表
        :return: 原始 Token 用量字典
        """
        for candidate in candidates:
            payload = cls._find_token_usage_payload(candidate)
            if payload is not None:
                return payload
        return None

    @classmethod
    def _extract_repo_resolution(
        cls,
        response_dump: dict[str, Any] | None,
        response_payload: Any,
        response_object: Any,
    ) -> dict[str, Any] | None:
        """
        从 Agent 成功响应的多路形态中提取 ref 解析事实（一期回传）。

        四路兼容（与 candidateRepoSummary 同口径）：
        1. response_dump["repoResolution"]：跨进程 HTTP 网关链路 json.loads 载荷；
        2. response_dump["repo_resolution"]：蛇形键兜底；
        3. response_payload["repoResolution"]：同进程链路 _extract_agent_response_result
           还原的内层 dict（CamelCase 别名）；
        4. response_object.repo_resolution：同进程链路 Pydantic 模型对象属性
           （AgentResponseWebUI 声明缺失时 Pydantic 会静默丢弃该键）。
        仅接受 dict 形态；全部缺失返回 None（缓存命中分支保留解析事实，
        不在此处清除——清除语义由调用方按 cache_hit 口径另行决定）。
        :param response_dump: 响应反序列化字典（可能为 None）
        :param response_payload: 响应内层结果（dict 或模型）
        :param response_object: 响应模型对象（可 None）
        :return: ref 解析事实字典或 None
        """
        dump = response_dump if isinstance(response_dump, dict) else {}
        raw = (
            dump.get("repoResolution")
            or dump.get("repo_resolution")
            or (response_payload.get("repoResolution") if isinstance(response_payload, dict) else None)
            or getattr(response_object, "repo_resolution", None)
        )
        return raw if isinstance(raw, dict) else None

    @classmethod
    def _normalize_token_usage(cls, token_usage: Any) -> dict[str, int | None] | None:
        """
        归一化 Token 用量字段，统一输入/输出/总量键名。
        :param token_usage: 原始 Token 用量对象
        :return: 归一化后的 Token 统计
        """
        if not isinstance(token_usage, dict):
            return None
        input_token_count = cls._to_optional_int(
            token_usage.get("input_tokens")
            if token_usage.get("input_tokens") is not None
            else token_usage.get("inputTokens")
        )
        if input_token_count is None:
            input_token_count = cls._to_optional_int(token_usage.get("prompt_tokens"))

        output_token_count = cls._to_optional_int(
            token_usage.get("output_tokens")
            if token_usage.get("output_tokens") is not None
            else token_usage.get("outputTokens")
        )
        if output_token_count is None:
            output_token_count = cls._to_optional_int(token_usage.get("completion_tokens"))

        total_token_count = cls._to_optional_int(
            token_usage.get("total_tokens")
            if token_usage.get("total_tokens") is not None
            else token_usage.get("totalTokens")
        )
        if total_token_count is None and input_token_count is not None and output_token_count is not None:
            total_token_count = input_token_count + output_token_count

        if input_token_count is None and output_token_count is None and total_token_count is None:
            return None
        return {
            "input_token_count": input_token_count,
            "output_token_count": output_token_count,
            "total_token_count": total_token_count,
        }

    @classmethod
    def _build_execution_payload(
        cls,
        *,
        task_type: str,
        task_name: str,
        source_type: str | None = None,
        source_id: int | None = None,
        source_ref: str | None = None,
        provider_code: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
        request_payload: Any = None,
        response_payload: Any = None,
        response_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        status: str = "pending",
        error_message: str | None = None,
        created_by_id: int | None = None,
        created_by_name: str | None = None,
    ) -> dict[str, Any]:
        """
        构建工单 AI 审计记录载荷。
        :return: 审计记录字典
        """
        return {
            "task_type": task_type,
            "task_name": task_name,
            "source_type": source_type,
            "source_id": source_id,
            "source_ref": source_ref,
            "provider_code": provider_code,
            "model_name": model_name,
            "base_url": base_url,
            "status": status,
            "request_payload": cls._json_safe_value(request_payload) if request_payload is not None else None,
            "response_payload": cls._json_safe_value(response_payload) if response_payload is not None else None,
            "response_text": response_text,
            "token_usage": cls._json_safe_value(token_usage) if token_usage is not None else None,
            "error_message": error_message,
            "created_by_id": created_by_id,
            "created_by_name": created_by_name or "system",
        }

    @classmethod
    def _ensure_task_execution_record(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        ticket: Ticket | None = None,
    ) -> int | None:
        """
        为工单 AI 任务补齐审计记录，并回写审计ID。
        :param db: 数据库会话
        :param task: AI任务
        :param ticket: 工单对象
        :return: 审计ID
        """
        if getattr(task, "audit_execution_id", None):
            return int(task.audit_execution_id)

        context_payload = (
            task.analysis_context if isinstance(task.analysis_context, dict) else cls._loads(task.analysis_context, {})
        )
        provider_code = str((context_payload or {}).get("selectedAiProviderCode") or "").strip() or None
        selected_provider = AiProviderDao.get_ai_provider_by_code(db, provider_code) if provider_code else None
        model_name = str((context_payload or {}).get("selectedWorkerModel") or "").strip() or None
        if not model_name and selected_provider and str(selected_provider.default_model or "").strip():
            model_name = str(selected_provider.default_model).strip()

        execution = AiTaskExecutionDao.add_ai_task_execution_dao(
            db,
            cls._build_execution_payload(
                task_type="ticket_ai_analysis",
                task_name="工单AI分析",
                source_type="ticket",
                source_id=int(getattr(ticket, "ticket_id", None) or task.ticket_id),
                source_ref=str(getattr(ticket, "ticket_no", "") or getattr(task, "ticket_id", "") or ""),
                provider_code=provider_code,
                model_name=model_name,
                base_url=(str(getattr(selected_provider, "base_url", "") or "").strip() or None),
                request_payload={
                    "task_id": task.task_id,
                    "ticket_id": task.ticket_id,
                    "version_id": task.version_id,
                    "agent_code": (context_payload or {}).get("selectedAgentCode"),
                },
                status="pending",
                created_by_id=getattr(task, "submitted_by_id", None),
                created_by_name=getattr(task, "submitted_by_name", None),
            ),
        )
        TicketAiDao.update_task(
            db,
            task.task_id,
            {
                "audit_execution_id": execution.execution_id,
                "update_time": datetime.now(),
            },
        )
        task.audit_execution_id = execution.execution_id
        return int(execution.execution_id)

    # 审计记录响应文本与 JSON 载荷的最大保留长度。
    # 完整内容已随任务/工作区文件留档（result_path、raw_output），审计只保留定位所需的头部信息，
    # 避免每次分析把几十万字节的上下文和响应整包写入内存再落到数据库长文本列。
    EXECUTION_TEXT_MAX_CHARS = 20000
    EXECUTION_PAYLOAD_MAX_CHARS = 20000

    @classmethod
    def _truncate_execution_text(cls, value: Any) -> str | None:
        """
        将审计文本按上限截断。
        :param value: 原始文本
        :return: 截断后的文本，空值返回 None
        """
        text = str(value).strip() if value not in (None, "") else ""
        if not text:
            return None
        if len(text) <= cls.EXECUTION_TEXT_MAX_CHARS:
            return text
        return (
            f"{text[: cls.EXECUTION_TEXT_MAX_CHARS]}\n...（审计文本超长已截断，原始 {len(text)} 字符，"
            f"完整内容见任务工作区）..."
        )

    @classmethod
    def _compact_execution_payload(cls, value: Any) -> Any:
        """
        将审计 JSON 载荷归一化并裁剪超大字符串字段。

        AI 分析请求载荷中包含 80 万字符级的日志正文（context.sourceLogPull.text）、
        工单描述和时间线等大文本；直接整包序列化会在执行线程内翻倍占用内存，
        且审计查询页并不需要完整正文。这里递归遍历载荷，把超过阈值的字符串字段
        替换为"前缀 + 长度说明"的占位文本，小字段原样保留。

        :param value: 原始载荷（dict/list/str 等任意 JSON 安全结构）
        :return: 裁剪后的载荷
        """

        def _walk(node: Any, depth: int = 0):
            if depth > 8:  # 防御异常深嵌套，超深的整体截断为占位文本
                return "<deep payload truncated>"
            if isinstance(node, str):
                if len(node) <= cls.EXECUTION_PAYLOAD_MAX_CHARS:
                    return node
                return f"{node[:512]}...（审计载荷长文本已截断，原始 {len(node)} 字符）"
            if isinstance(node, dict):
                return {key: _walk(item, depth + 1) for key, item in node.items()}
            if isinstance(node, list):
                walk_result = [_walk(item, depth + 1) for item in node]
                if len(walk_result) > 200:  # 列表项过多时仅保留前 200 项，避免大列表膨胀
                    return walk_result[:200]
                return walk_result
            return node

        return _walk(cls._json_safe_value(value))

    @classmethod
    def _update_execution_record(
        cls,
        db: Session,
        execution_id: int | None,
        **kwargs: Any,
    ) -> None:
        """
        更新工单 AI 审计记录。响应文本和 JSON 载荷会先做超长裁剪，控制审计写入的内存峰值。
        :param db: 数据库会话
        :param execution_id: 审计ID
        :param kwargs: 更新字段
        :return: 无
        """
        if not execution_id:
            return
        update_data: dict[str, Any] = {}
        for key in (
            "status",
            "provider_code",
            "model_name",
            "base_url",
            "error_code",
            "response_text",
            "error_message",
        ):
            if key in kwargs:
                value = kwargs.get(key)
                update_data[key] = cls._truncate_execution_text(value)
        for key in ("request_payload", "response_payload", "token_usage"):
            if key in kwargs:
                value = kwargs.get(key)
                update_data[key] = cls._compact_execution_payload(value) if value is not None else None
        if not update_data:
            return
        update_data["update_time"] = datetime.now()
        AiTaskExecutionDao.edit_ai_task_execution_dao(db, execution_id, update_data)

    @classmethod
    def _decode_log_text(cls, text: str | None) -> str:
        """
        将日志内容解码为可读文本。
        :param text: 原始日志文本
        :return: 可读文本
        """
        if not text:
            return ""
        try:
            return TicketLogPullService._decompress_text(text)
        except Exception:
            return str(text)

    @staticmethod
    def _truncate_middle(text: str | None, max_chars: int) -> str:
        """
        对长文本做中间截断，保留首尾关键上下文。
        :param text: 原始文本
        :param max_chars: 最大字符数
        :return: 截断后的文本
        """
        raw_text = str(text or "")
        if max_chars <= 0 or len(raw_text) <= max_chars:
            return raw_text
        head_size = max_chars // 2
        tail_size = max_chars - head_size
        return "\n".join(
            [
                raw_text[:head_size],
                f"\n... 日志内容已截断，原始长度 {len(raw_text)} 字符，仅保留首尾 {max_chars} 字符 ...\n",
                raw_text[-tail_size:],
            ]
        )

    @classmethod
    def _build_context_payload(
        cls,
        db: Session,
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        log_record: TicketLogPullRecord | None,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> dict[str, Any]:
        """
        构建 AI 分析上下文快照。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :param log_record: 日志拉取记录
        :param request: AI分析请求对象
        :return: 上下文字典
        """
        ticket_payload = CamelCaseUtil.transform_result(ticket)
        timeline_payload = TicketDao.get_timeline_sync(db, ticket.ticket_id)
        latest_log_summary = TicketLogPullService.get_latest_summary_sync(db, ticket.ticket_id)
        messages_payload = CamelCaseUtil.transform_result(TicketDao.list_messages_sync(db, ticket.ticket_id, 80))
        snapshots_payload = CamelCaseUtil.transform_result(TicketDao.list_snapshots_sync(db, ticket.ticket_id, 10))
        search_text = " ".join(
            str(item)
            for item in [
                ticket.title,
                ticket.description,
                ticket.root_cause,
                ticket.solution,
                ticket.module_name,
                ticket.category_name,
            ]
            if item
        )
        similar_tickets = [
            item
            for item in TicketEmbeddingService.search_tickets(db, search_text, 6)
            if item.get("ticketId") != ticket.ticket_id
        ][:5]
        # 历史案例自动关联（阶段四）：按当前工单症状检索历史 AI 分析结论（根因/修复建议），
        # 注入 similarAnalysis 供 AI 复用历史结论；检索失败/配置未启用返回空列表不影响主链路
        similar_analysis = TicketAiConclusionVectorService.search_similar_conclusions(
            db, search_text, exclude_ticket_id=ticket.ticket_id
        )
        log_content_payload: dict[str, Any] | None = None
        source_log_view_mode = "stored"
        source_log_record_id: int | None = None
        log_options = cls._resolve_log_analysis_options(db, request)
        request_begin_time, request_end_time = cls._resolve_request_log_time_range(request)
        has_request_time_window = bool(request_begin_time or request_end_time)
        if log_record:
            source_log_record_id = log_record.id
            try:
                log_query = TicketLogPullContentQueryModel(view_mode="stored")
                if has_request_time_window and log_options["windowMissingStrategy"] == "server_extract":
                    log_query = TicketLogPullContentQueryModel(
                        view_mode="original",
                        log_begin_time=request_begin_time,
                        log_end_time=request_end_time,
                    )
                log_content_model = TicketLogPullService.get_log_pull_content_services(db, log_record.id, log_query)
                if log_content_model:
                    log_text = cls._decode_log_text(log_content_model.text)
                    should_agent_extract_window = bool(
                        has_request_time_window
                        and log_options["windowMissingStrategy"] == "agent_extract"
                        and not log_text.strip()
                    )
                    log_content_payload = {
                        "recordId": log_content_model.record_id,
                        "viewBeginTime": log_content_model.view_begin_time,
                        "viewEndTime": log_content_model.view_end_time,
                        "viewSource": log_content_model.view_source,
                        "wholeArchiveMode": should_agent_extract_window
                        or not bool(log_content_model.view_begin_time or log_content_model.view_end_time),
                        "contentSummary": log_content_model.content_summary,
                        "matchedEntryCount": log_content_model.matched_entry_count,
                        "archiveEntryCount": log_content_model.archive_entry_count,
                        "storagePath": log_content_model.storage_path,
                        "commandResultUrl": log_content_model.command_result_url,
                        "text": cls._truncate_middle(log_text, cls.DEFAULT_CONTEXT_LOG_MAX_CHARS),
                        "textTruncatedForAi": len(log_text) > cls.DEFAULT_CONTEXT_LOG_MAX_CHARS,
                        "textOriginalCharCount": len(log_text),
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "serverExtractedForAi": bool(
                            has_request_time_window and log_options["windowMissingStrategy"] == "server_extract"
                        ),
                        "agentShouldExtractWindow": should_agent_extract_window,
                    }
                    source_log_view_mode = str(log_content_model.view_source or "stored")
                elif has_request_time_window:
                    log_content_payload = {
                        "recordId": log_record.id,
                        "viewBeginTime": None,
                        "viewEndTime": None,
                        "viewSource": "agent_extract",
                        "wholeArchiveMode": True,
                        "contentSummary": "数据库无已截取正文，AI 分析将由 Agent 按时间窗口从整包日志截取。",
                        "matchedEntryCount": 0,
                        "archiveEntryCount": getattr(log_record, "archive_entry_count", 0) or 0,
                        "storagePath": getattr(log_record, "storage_path", "") or "",
                        "commandResultUrl": getattr(log_record, "command_result_url", "") or "",
                        "text": "",
                        "textTruncatedForAi": False,
                        "textOriginalCharCount": 0,
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "agentShouldExtractWindow": True,
                    }
                    source_log_view_mode = "agent_extract"
            except Exception as exc:
                logger.warning(f"获取工单日志上下文失败: {exc}")
                if has_request_time_window:
                    log_content_payload = {
                        "recordId": log_record.id,
                        "viewBeginTime": None,
                        "viewEndTime": None,
                        "viewSource": "agent_extract_fallback",
                        "wholeArchiveMode": True,
                        "contentSummary": "服务端截取日志失败，AI 分析将降级为 Agent 按时间窗口从整包日志截取。",
                        "matchedEntryCount": 0,
                        "archiveEntryCount": getattr(log_record, "archive_entry_count", 0) or 0,
                        "storagePath": getattr(log_record, "storage_path", "") or "",
                        "commandResultUrl": getattr(log_record, "command_result_url", "") or "",
                        "text": "",
                        "textTruncatedForAi": False,
                        "textOriginalCharCount": 0,
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "agentShouldExtractWindow": True,
                    }
                    source_log_view_mode = "agent_extract_fallback"
        elif has_request_time_window:
            log_content_payload = {
                "recordId": None,
                "viewBeginTime": None,
                "viewEndTime": None,
                "viewSource": "missing",
                "wholeArchiveMode": False,
                "contentSummary": "本次 AI 分析指定了日志时间窗口，但未关联日志拉取记录。",
                "matchedEntryCount": 0,
                "archiveEntryCount": 0,
                "storagePath": "",
                "commandResultUrl": "",
                "text": "",
                "textTruncatedForAi": False,
                "textOriginalCharCount": 0,
                "analysisMode": log_options["mode"],
                "windowMissingStrategy": log_options["windowMissingStrategy"],
                "requestedBeginTime": request_begin_time,
                "requestedEndTime": request_end_time,
            }
        # 版本号注入 mapping 下发载荷：Agent 端按版本号智能匹配分支/tag 依赖此字段，
        # 历史上 mapping 直接由 ORM transform，永远不含 versionKey，导致 Agent 的
        # "版本:" 提示词行与任务快照 versionKey 恒为空。恢复链路读 context.json 天然带回。
        mapping_payload = cls._json_safe_value(CamelCaseUtil.transform_result(mapping))
        version_key = cls._get_version_key(db, mapping.version_id)
        if version_key:
            mapping_payload["versionKey"] = version_key
        return {
            "ticket": ticket_payload,
            "timeline": cls._json_safe_value(CamelCaseUtil.transform_result(timeline_payload)),
            "messages": cls._json_safe_value(messages_payload),
            "snapshots": cls._json_safe_value(snapshots_payload),
            "latestSnapshot": cls._json_safe_value(snapshots_payload[0]) if snapshots_payload else None,
            "similarTickets": cls._json_safe_value(cls._slim_similar_tickets_for_ai(similar_tickets)),
            "similarAnalysis": cls._json_safe_value(similar_analysis),
            "latestLogPull": cls._json_safe_value(latest_log_summary),
            "sourceLogPull": cls._json_safe_value(log_content_payload),
            "mapping": mapping_payload,
            "sourceLogPullRecordId": source_log_record_id,
            "sourceLogViewMode": source_log_view_mode,
            "logAnalysisMode": log_options["mode"],
            "logWindowMissingStrategy": log_options["windowMissingStrategy"],
            "logRequestedBeginTime": request_begin_time,
            "logRequestedEndTime": request_end_time,
        }

    @classmethod
    def _build_task_context_snapshot(
        cls,
        context_payload: dict[str, Any],
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> dict[str, Any]:
        """
        构建写入任务表的轻量上下文快照。
        :param context_payload: 完整任务上下文
        :param request: AI分析提交参数
        :return: 轻量上下文快照
        """
        latest_log_pull = context_payload.get("latestLogPull") if isinstance(context_payload, dict) else {}
        source_log_pull = context_payload.get("sourceLogPull") if isinstance(context_payload, dict) else {}
        is_context = isinstance(context_payload, dict)
        ticket_context = context_payload.get("ticket") or {} if is_context else {}
        mapping_context = context_payload.get("mapping") or {} if is_context else {}
        force_refresh = bool(request.force_refresh) if request else bool(context_payload.get("forceRefresh"))
        selected_agent_code = (
            str(request.agent_code or "").strip()
            if request and request.agent_code
            else str(context_payload.get("selectedAgentCode") or "").strip()
        )
        selected_prompt_template_codes = (
            list(request.prompt_template_codes or [])
            if request and request.prompt_template_codes
            else list(context_payload.get("selectedPromptTemplateCodes") or [])
        )
        extra_instruction = (
            str(request.extra_instruction or "").strip()
            if request and request.extra_instruction
            else str(context_payload.get("extraInstruction") or "").strip()
        )
        snapshot: dict[str, Any] = {
            "ticketId": ticket_context.get("ticketId"),
            "projectId": ticket_context.get("projectId"),
            "versionKey": mapping_context.get("versionKey"),
            "sourceLogPullRecordId": context_payload.get("sourceLogPullRecordId") if is_context else None,
            "sourceLogViewMode": context_payload.get("sourceLogViewMode") if is_context else None,
            "logAnalysisMode": context_payload.get("logAnalysisMode") if is_context else None,
            "logWindowMissingStrategy": context_payload.get("logWindowMissingStrategy") if is_context else None,
            "logRequestedBeginTime": context_payload.get("logRequestedBeginTime") if is_context else None,
            "logRequestedEndTime": context_payload.get("logRequestedEndTime") if is_context else None,
            "forceRefresh": force_refresh,
            "selectedAgentCode": selected_agent_code,
            "selectedPromptTemplateCodes": selected_prompt_template_codes,
            "extraInstruction": extra_instruction,
            # 手动触发时用户对"分析完成后回帖工单群话题"的三态选择，终态回帖时读取。
            "aiResultFollowUpOverride": (
                str(request.ai_result_follow_up or "").strip().lower()
                if request
                else str(context_payload.get("aiResultFollowUpOverride") or "").strip().lower()
            ),
        }
        selected_provider_code = (
            str(request.ai_provider_code or "").strip()
            if request and request.ai_provider_code
            else str(context_payload.get("selectedAiProviderCode") or "").strip()
        )
        if selected_provider_code:
            snapshot["selectedAiProviderCode"] = selected_provider_code
            snapshot["selectedAiProviderName"] = (
                str(context_payload.get("selectedAiProviderName") or "").strip() or None
            )
            snapshot["selectedAiProviderPlatform"] = (
                str(context_payload.get("selectedAiProviderPlatform") or "").strip() or None
            )
            snapshot["selectedAiProviderProtocol"] = (
                str(context_payload.get("selectedAiProviderProtocol") or "").strip() or None
            )
            snapshot["selectedWorkerModel"] = str(context_payload.get("selectedWorkerModel") or "").strip() or None
            snapshot["selectedExecutor"] = str(context_payload.get("selectedExecutor") or "").strip() or None
            # 运行时配置随快照落库：执行阶段与重试链路从任务快照恢复，
            # 保证重试时仍按提交时刻的 Provider/模型运行时参数执行。
            runtime_config_snapshot = context_payload.get("workerRuntimeConfig")
            if isinstance(runtime_config_snapshot, dict) and runtime_config_snapshot:
                snapshot["workerRuntimeConfig"] = runtime_config_snapshot

        if isinstance(context_payload.get("promptLayers"), dict):
            snapshot["promptLayers"] = context_payload.get("promptLayers")
        # MCP 自助取证开关随快照落库（diagMcp/token 不落库：重试时重新签发）
        if bool(context_payload.get("mcpEnabled")):
            snapshot["mcpEnabled"] = True
        # 诊断配置注入段落随快照落库：重试/恢复时按创建时刻的配置重建 prompt
        if context_payload.get("diagInjection"):
            snapshot["diagInjection"] = context_payload.get("diagInjection")
        # 附件识别文本随快照落库：重试回退分支（task.prompt_text 缺失时）按创建时刻口径重建 prompt
        if str(context_payload.get("imageInfoText") or "").strip():
            snapshot["imageInfoText"] = context_payload.get("imageInfoText")
        # 评论时间线文本随快照落库：同 imageInfoText 口径，重试回退分支按创建时刻重建
        if str(context_payload.get("commentTimelineText") or "").strip():
            snapshot["commentTimelineText"] = context_payload.get("commentTimelineText")
        # 候选仓库是任务创建时解析的逻辑事实；重试不得读入后续新增的仓库卡。
        if isinstance(context_payload.get("candidateCodeRepos"), list):
            snapshot["candidateCodeRepos"] = context_payload["candidateCodeRepos"]
        if isinstance(context_payload.get("selectedPromptTemplates"), list):
            snapshot["selectedPromptTemplates"] = context_payload.get("selectedPromptTemplates")
        if isinstance(latest_log_pull, dict) and latest_log_pull:
            snapshot["latestLogPullSummary"] = {
                "id": latest_log_pull.get("id"),
                "status": latest_log_pull.get("status"),
                "statusDesc": latest_log_pull.get("statusDesc"),
                "contentSummary": latest_log_pull.get("contentSummary"),
                "matchedEntryCount": latest_log_pull.get("matchedEntryCount"),
                "archiveEntryCount": latest_log_pull.get("archiveEntryCount"),
                "contentCharCount": latest_log_pull.get("contentCharCount"),
                "contentTruncated": latest_log_pull.get("contentTruncated"),
            }
        if isinstance(source_log_pull, dict) and source_log_pull:
            snapshot["sourceLogPullSummary"] = {
                "recordId": source_log_pull.get("recordId"),
                "viewBeginTime": source_log_pull.get("viewBeginTime"),
                "viewEndTime": source_log_pull.get("viewEndTime"),
                "viewSource": source_log_pull.get("viewSource"),
                "wholeArchiveMode": source_log_pull.get("wholeArchiveMode"),
                "contentSummary": source_log_pull.get("contentSummary"),
                "matchedEntryCount": source_log_pull.get("matchedEntryCount"),
                "archiveEntryCount": source_log_pull.get("archiveEntryCount"),
                "storagePath": source_log_pull.get("storagePath"),
                "commandResultUrl": source_log_pull.get("commandResultUrl"),
                "hasText": bool(str(source_log_pull.get("text") or "").strip()),
            }
        return cls._json_safe_value(snapshot)

    @classmethod
    def _build_vendor_log_hint_text(cls, db: Session, project_id: int | None) -> str:
        """按工单所属项目组装商家日志提示段文本（同步链路）。

        实现过程：项目→商家映射取 vender_no 与展示名 → 参数示例配置
        （ticket.logPull.parameterExamples）全量注入（示例与页面拉取同一来源，
        当前不按示例名过滤商家，保持配置侧单点维护）。任何一步无数据返回空串，
        prompt 不产生该段、指纹不变。
        :param db: 数据库会话
        :param project_id: 工单所属项目ID
        :return: 注入文本；无可用配置返回空串
        """
        try:
            from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
            from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService

            if not project_id:
                return ""
            vendor_map = TicketLogPullService.get_project_vendor_map_by_project_services(db, project_id)
            if not vendor_map or not str(vendor_map.vender_no or "").strip():
                return ""
            # 商家展示名（无匹配保持空串，用 vender_no 兜底展示）
            vendor_name = ""
            vendor_row = TicketLogPullDao.get_vendor_config_row(db)
            for item in TicketLogPullService._normalize_vendor_options(
                TicketLogPullService._json_loads(getattr(vendor_row, "config_value", None), [])
            ):
                if str(item.vender_no or "").strip() == str(vendor_map.vender_no).strip():
                    vendor_name = str(item.vendor_name or "").strip()
                    break
            # 参数示例（与页面拉取弹窗同源同清洗口径）
            example_row = TicketLogPullDao.get_param_example_config_row(db)
            examples = TicketLogPullService._normalize_parameter_examples(
                TicketLogPullService._json_loads(getattr(example_row, "config_value", None), [])
            )
            if not examples:
                return ""
            lines = [f"商家: {vendor_name or vendor_map.vender_no}（venderNo={vendor_map.vender_no}）"]
            lines.extend(f"- {item['name']}: {item['value']}" for item in examples)
            return "\n".join(lines)
        except Exception as exc:
            logger.warning(f"商家日志提示段组装失败(不影响主链路): project_id={project_id}, reason={exc}")
            return ""

    @classmethod
    async def _build_vendor_log_hint_text_async(cls, db: AsyncSession, project_id: int | None) -> str:
        """异步链路变体：语义与 _build_vendor_log_hint_text 一致。"""
        try:
            from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
            from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService

            if not project_id:
                return ""
            vendor_map = await TicketLogPullService.get_project_vendor_map_by_project_services_async(db, project_id)
            if not vendor_map or not str(vendor_map.vender_no or "").strip():
                return ""
            vendor_name = ""
            vendor_row = await TicketLogPullDao.get_vendor_config_row_async(db)
            for item in TicketLogPullService._normalize_vendor_options(
                TicketLogPullService._json_loads(getattr(vendor_row, "config_value", None), [])
            ):
                if str(item.vender_no or "").strip() == str(vendor_map.vender_no).strip():
                    vendor_name = str(item.vendor_name or "").strip()
                    break
            example_row = await TicketLogPullDao.get_param_example_config_row_async(db)
            examples = TicketLogPullService._normalize_parameter_examples(
                TicketLogPullService._json_loads(getattr(example_row, "config_value", None), [])
            )
            if not examples:
                return ""
            lines = [f"商家: {vendor_name or vendor_map.vender_no}（venderNo={vendor_map.vender_no}）"]
            lines.extend(f"- {item['name']}: {item['value']}" for item in examples)
            return "\n".join(lines)
        except Exception as exc:
            logger.warning(f"商家日志提示段组装失败(不影响主链路): project_id={project_id}, reason={exc}")
            return ""

    @classmethod
    def _resolve_inherit_mcp_enabled(cls, db: Session, ticket_id: int, request) -> bool:
        """解析本次任务的 MCP 自助取证开关：显式传值优先，未传沿用上轮任务快照。

        背景：手动发起/追问链路此前 mcpEnabled 每次按 request 默认值取 False，
        forceRefresh 追问时开关丢失（第二轮 context.mcpEnabled=None 实锤）。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param request: 分析请求模型（mcp_enabled 为 None 表示未显式传值）
        :return: 本任务 MCP 开关最终取值
        """
        request_mcp = getattr(request, "mcp_enabled", None)
        if request_mcp is not None:
            return bool(request_mcp)
        latest_task = TicketAiDao.get_latest_task_by_ticket_id_sync(db, ticket_id)
        if latest_task and isinstance(latest_task.analysis_context, dict):
            return bool(latest_task.analysis_context.get("mcpEnabled"))
        return False

    @classmethod
    async def _resolve_inherit_mcp_enabled_async(cls, db: AsyncSession, ticket_id: int, request) -> bool:
        """异步链路变体：语义与 _resolve_inherit_mcp_enabled 一致（显式传值优先，未传沿用上轮快照）。"""
        request_mcp = getattr(request, "mcp_enabled", None)
        if request_mcp is not None:
            return bool(request_mcp)
        latest_task = await TicketAiDao.get_latest_task_by_ticket_id(db, ticket_id)
        if latest_task and isinstance(latest_task.analysis_context, dict):
            return bool(latest_task.analysis_context.get("mcpEnabled"))
        return False

    @staticmethod
    def _read_json_file(path: Path) -> dict[str, Any] | None:
        """读取 JSON 文件为字典。
        :param path: JSON 文件路径
        :return: 解析后的字典，失败返回 None
        """
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _load_workspace_context_payload(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        workspace_dir: Path,
    ) -> dict[str, Any]:
        """
        加载执行阶段完整上下文，优先读取工作区文件，失败时回退到数据库重建。
        :param db: 数据库会话
        :param task: AI分析任务
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :param workspace_dir: 任务工作区目录
        :return: 完整上下文
        """
        context_payload = cls._read_json_file(workspace_dir / "context.json")
        if not context_payload:
            log_record = cls._resolve_log_pull_record(db, task.ticket_id, task.source_log_pull_record_id)
            context_payload = cls._build_context_payload(db, ticket, mapping, log_record)
        compact_context = cls._json_safe_value(task.analysis_context or {})
        if isinstance(compact_context, dict):
            # 用户配置项：始终优先使用紧凑快照中的值（代表用户提交时的原始选择），
            # 避免无 request 重建时被系统默认值覆盖。
            user_config_keys = (
                "logAnalysisMode",
                "logWindowMissingStrategy",
                "logRequestedBeginTime",
                "logRequestedEndTime",
                "forceRefresh",
                "extraInstruction",
                "selectedAgentCode",
                "selectedAiProviderCode",
                "selectedAiProviderName",
                "selectedAiProviderPlatform",
                "selectedAiProviderProtocol",
                "selectedWorkerModel",
                "selectedExecutor",
                # 运行时配置属于用户提交时刻的选择，重试/恢复时必须随快照恢复，
                # 否则 glm 等"始终思考"渠道重试会因丢失思考档位再次失败。
                "workerRuntimeConfig",
                # MCP 自助取证开关：重试时从快照恢复开关，taskToken 由派发时重新签发
                # （diagMcp 本身不入快照，token 有时效，恢复旧 token 会校验失败）
                "mcpEnabled",
            )
            for key in user_config_keys:
                compact_val = compact_context.get(key)
                if compact_val not in (None, "", {}):
                    context_payload[key] = compact_val
            # 其他配置项：仅在缺失时从快照补充
            other_keys = (
                "sourceLogPullRecordId",
                "sourceLogViewMode",
                "promptLayers",
                "diagInjection",
                "candidateCodeRepos",
            )
            for key in other_keys:
                if key not in context_payload or context_payload.get(key) in (None, "", {}):
                    context_payload[key] = compact_context.get(key)
        return cls._json_safe_value(context_payload)

    @classmethod
    @classmethod
    def _build_diag_injection_safe_sync(
        cls, db: Session, ticket: Ticket, context_payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """
        同步构建诊断配置注入段落（异常安全）。

        配置解析失败只记日志不阻断分析主链路（知识注入是增强能力而非依赖项）。
        :param db: 同步会话
        :param ticket: 工单对象
        :param context_payload: 任务上下文（读取 mcpEnabled 决定注入口径）
        :return: 注入段落 dict（含段落文本与 config_digest）；无配置时 None
        """
        try:
            from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import (
                TicketDiagConfigPromptService as _DiagPromptService,
            )

            injection_model = _DiagPromptService.build_injection_sync(
                db,
                project_id=ticket.project_id or 0,
                module_code=str(ticket.module_code or "").strip(),
                mcp_enabled=bool(context_payload.get("mcpEnabled")),
                ticket_text=cls._build_ticket_relevance_text(ticket),
            )
            if not injection_model.config_digest:
                return None
            return injection_model.model_dump(by_alias=True)
        except Exception as e:
            # 知识注入是增强能力：任何异常都不影响分析主流程
            logger.warning(f"诊断配置注入解析失败，本次分析跳过注入 ticket_id={ticket.ticket_id} error={e}")
            return None

    @classmethod
    async def _build_diag_injection_safe_async(
        cls, db: AsyncSession, ticket: Ticket, context_payload: dict[str, Any]
    ) -> dict[str, Any] | None:
        """
        异步构建诊断配置注入段落（异常安全）。
        :param db: 异步会话
        :param ticket: 工单对象
        :param context_payload: 任务上下文（读取 mcpEnabled 决定注入口径）
        :return: 注入段落 dict；无配置或失败时 None
        """
        try:
            from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import (
                TicketDiagConfigPromptService as _DiagPromptService,
            )

            injection_model = await _DiagPromptService.build_injection_async(
                db,
                project_id=ticket.project_id or 0,
                module_code=str(ticket.module_code or "").strip(),
                mcp_enabled=bool(context_payload.get("mcpEnabled")),
                ticket_text=cls._build_ticket_relevance_text(ticket),
            )
            if not injection_model.config_digest:
                return None
            return injection_model.model_dump(by_alias=True)
        except Exception as e:
            logger.warning(f"诊断配置注入解析失败，本次分析跳过注入 ticket_id={ticket.ticket_id} error={e}")
            return None

    @staticmethod
    def _build_ticket_relevance_text(ticket: Ticket) -> str:
        """
        构建工单相关性匹配文本（诊断配置 MCP 关闭时选材用）。
        实现过程：只取标题、描述与标签；标签是 JSON 数组时展开拼接，其他存量
        形态原样保留。不含 root_cause/solution 等历史结论——相关性只反映本次症状。
        :param ticket: 工单实体
        :return: 拼接文本（可能为空串）
        """
        tags_raw = getattr(ticket, "tags", None)
        if isinstance(tags_raw, str) and tags_raw.strip():
            try:
                parsed = json.loads(tags_raw)
                tags_text = " ".join(str(item) for item in parsed) if isinstance(parsed, list) else tags_raw
            except ValueError:
                tags_text = tags_raw
        else:
            tags_text = ""
        return " ".join(
            part for part in (
                str(getattr(ticket, "title", "") or "").strip(),
                str(getattr(ticket, "description", "") or "").strip(),
                str(tags_text or "").strip(),
            ) if part
        )

    @classmethod
    async def _resolve_image_info_for_analysis_async(
        cls,
        db: AsyncSession,
        ticket: Ticket,
        context_payload: dict[str, Any],
    ) -> tuple[str, str]:
        """
        深度分析附件识别文本与评论时间线解析（异步主方法，任务创建前调用）。

        实现过程：
        1. 查评论时间线条目（不依赖识别开关：评论沟通脉络始终注入深度分析）；
        2. 识别主开关未启用 → 跳过识别编排，时间线图片只占位；
           注入开关 injectIntoAnalysis 关闭 → 同样跳过识别编排（补齐该键
           后端真实消费，此前三键只在前端表单出现、后端零消费）；
        3. 识别编排（缓存命中为主，首次遇到新附件才真实调用视觉模型）：
           工单附件图走平铺注入文本（sources 过滤），评论图由时间线按
           归属内联，避免同一张图在两段重复出现；
        4. 任何异常返回双空串不阻塞分析任务创建，识别状态已在缓存表留痕。

        :param db: 异步数据库会话
        :param ticket: 工单对象
        :param context_payload: 分析上下文（预留扩展，当前未使用）
        :return: (工单附件识别文本, 评论时间线文本)；无内容返回空串
        """
        try:
            from modules.ticket.service.ai.ticket_comment_timeline_service import (
                TicketCommentTimelineService,
            )
            from modules.ticket.service.ai.ticket_image_recognition_service import TicketImageRecognitionService

            image_config = await TicketImageRecognitionService.load_config_async(db)
            recognize_ready = TicketImageRecognitionService.is_enabled(image_config) and bool(
                image_config.get("injectIntoAnalysis")
            )
            # 评论时间线条目：始终查询（时间线不依赖识别开关）
            comment_items = await TicketCommentTimelineService.fetch_comment_rows_async(
                db, ticket_id=ticket.ticket_id
            )
            if not recognize_ready:
                # 主开关或注入开关关闭：时间线仍输出，图片只占位
                timeline_text = TicketCommentTimelineService.build_comment_timeline_text(
                    comment_items, None, include_image_text=False
                )
                return "", timeline_text
            # 识别编排：评论 attachments 原样 JSON 供收集util解析
            comment_rows = (
                await db.execute(
                    select(TicketComment.attachments)
                    .where(TicketComment.ticket_id == ticket.ticket_id)
                    .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
                    .limit(30)
                )
            ).scalars().all()
            image_result = await TicketImageRecognitionService.recognize_ticket_images_async(
                db,
                ticket_id=ticket.ticket_id,
                ticket_extra_data=ticket.extra_data,
                comment_attachments_list=list(comment_rows),
                config=image_config,
            )
            # 工单附件图平铺注入；评论图由时间线内联（sources 过滤防重复）
            image_info_text = TicketImageRecognitionService.build_injection_text(
                image_result, sources=("bitable_attachment",)
            )
            timeline_text = TicketCommentTimelineService.build_comment_timeline_text(
                comment_items, image_result, include_image_text=True
            )
            return image_info_text, timeline_text
        except Exception as exc:
            logger.warning(f"深度分析附件识别注入失败(不阻塞): ticket_id={ticket.ticket_id}, reason={exc}")
            return "", ""

    @classmethod
    def _build_prompt(
        cls,
        workspace_path: str,
        mapping: TicketAiRepoMapping,
        ticket: Ticket,
        *,
        version_key: str = "",
        prompt_layers: dict[str, Any] | None = None,
        prompt_templates: list[dict[str, Any]] | None = None,
        extra_instruction: str = "",
        log_analysis_mode: str = "digest",
        source_logs_path: str | None = None,
        diag_injection: dict[str, Any] | None = None,
        mcp_enabled: bool = False,
        image_info_text: str = "",
        comment_timeline_text: str = "",
        vendor_log_hint_text: str = "",
        result_schema: dict[str, Any] | None = None,
    ) -> str:
        """
        构建 Codex 分析提示词。
        :param workspace_path: 任务工作区路径
        :param mapping: 仓库映射
        :param ticket: 工单对象
        :param prompt_layers: 项目/模块默认提示词分层。
        :param prompt_templates: 选择追加的提示词模板列表。
        :param extra_instruction: 本次提交的额外说明。
        :param log_analysis_mode: 日志分析模式（digest/full_directory/hybrid）。
        :param source_logs_path: Agent 实际读取的原始日志目录；未指定时使用任务目录中的 source_logs。
        :param diag_injection: 诊断配置注入段落（资源清单/字段字典摘录/排查知识），
            由 TicketDiagConfigPromptService 构建；空时跳过注入。
        :param mcp_enabled: 是否启用 MCP 自助取证；未启用时剔除注入段落中的
            MCP 工具引用尾注，避免 AI 尝试调用不存在的工具。
        :param image_info_text: 工单附件识别文本（空=无识别结果，prompt 结构与历史版本一致）。
        :param vendor_log_hint_text: 商家日志提示段（该商家日志拉取参数示例/路径约定），
            任务创建时按工单所属项目的商家映射从 ticket.logPull.parameterExamples 组装；
            空串时不产生该段（prompt 结构与无配置版本一致）。
        :param result_schema: 本次任务的输出 JSON Schema，用于生成对象元素数组的
            结构约定文本（三条链路统一携带，防模型把对象数组写成字符串数组）。
        :return: 提示词文本
        """
        prompt_layers = prompt_layers or {}
        default_prompt_text = str(prompt_layers.get("defaultPromptText") or "").strip()
        selected_prompt_texts = []
        for template in prompt_templates or []:
            prompt_content = str(template.get("promptContent") or "").strip()
            template_name = str(template.get("templateName") or template.get("templateCode") or "").strip()
            if not prompt_content:
                continue
            selected_prompt_texts.append(
                TicketPromptService._build_prompt_block(
                    f"选择提示词：{template_name}",
                    [prompt_content],
                )
            )
        extra_instruction_text = str(extra_instruction or "").strip()
        resolved_source_logs_path = str(source_logs_path or f"{workspace_path}/source_logs")
        layered_prompt_text = TicketPromptService._join_text(
            [
                default_prompt_text,
                TicketPromptService._join_text(selected_prompt_texts, separator="\n\n"),
                TicketPromptService._build_prompt_block(
                    "本次额外说明",
                    [
                        extra_instruction_text,
                        "额外说明只用于补充本次分析重点，不覆盖系统约束和输出 schema。",
                    ],
                ),
            ],
            separator="\n\n",
        )
        # 诊断配置注入段落：资源清单/字段字典摘录/排查知识，按预算裁剪后拼接。
        # 无配置时保持为空串，prompt 结构与历史版本一致。
        # MCP 未启用时同步剔除工具引用尾注（search_knowledge 等悬空引用防御）。
        diag_injection_text = TicketDiagConfigPromptService.join_injection_blocks(
            diag_injection, mcp_enabled=mcp_enabled
        )
        # 附件识别文本段：服务端视觉识别的附件信息（门店/机台/时间/报错文字等），
        # 空串时不产生该段（与历史版本 prompt 完全一致，指纹也不变）。
        image_info_block = ""
        if str(image_info_text or "").strip():
            image_info_block = TicketPromptService._build_prompt_block(
                "工单附件图片信息（AI识别）",
                [
                    "以下内容为工单附件图片经服务端视觉模型识别的结构化信息，可直接引用，"
                    "无需再向用户确认图片内容：",
                    image_info_text.strip(),
                ],
            )
        # 评论时间线段：按时间升序的评论沟通脉络，评论图片识别文本按评论归属内联；
        # 空串时不产生该段（历史 prompt 指纹不变）。评论此前从未进入深度分析
        # prompt，AI 看不到处理脉络——该段补齐此缺口。
        comment_timeline_block = ""
        if str(comment_timeline_text or "").strip():
            comment_timeline_block = TicketPromptService._build_prompt_block(
                "工单评论时间线",
                [
                    "以下为工单评论按时间升序的沟通记录（外部时间优先），反映处理过程中"
                    "先后做了什么、纠正了什么；评论中的图片经视觉模型识别后内联在对应"
                    "评论下方，未识别图片以占位标注，可直接引用，无需再向用户确认：",
                    comment_timeline_text.strip(),
                ],
            )
        # 商家日志提示段：该商家日志拉取参数示例/路径约定（modifyTime/path 写法、
        # 离线日志路径），任务创建时按商家映射组装；空串时不产生该段（指纹不变）。
        vendor_log_hint_block = ""
        if str(vendor_log_hint_text or "").strip():
            vendor_log_hint_block = TicketPromptService._build_prompt_block(
                "商家日志拉取参数示例（本工单所属商家）",
                [
                    "以下为该商家日志拉取的参数示例与路径约定（页面拉取同一配置来源），"
                    "通过 MCP pull_pos_logs 自助拉取日志时按此构造 modifyTime/path 参数；"
                    "示例未覆盖的场景按工单额外说明与日志内线索推断：",
                    vendor_log_hint_text.strip(),
                ],
            )
        # 结果结构约定文本：从本次任务 schema 动态生成"元素为对象的数组字段"契约，
        # 拼进第 9 条末尾。三条链路（主弹窗/协同追问/自动分析）统一携带，不再依赖
        # 是否选择了提示词模板（INC00002334448：追问链路漏模板+模型漂移双重叠加）。
        result_contract_text = ""
        if result_schema:
            contract_lines = TicketAiResultSchemaUtil.build_object_array_contract_text(result_schema)
            if contract_lines:
                result_contract_text = (
                    "   【结果结构约定（元素为对象的数组字段）】\n"
                    + contract_lines.replace("\n", "\n   ")
                    + "\n"
                )
        return f"""你是工单自动分析 Worker，请基于当前工作区中的上下文进行根因分析。

当前任务目录:
{workspace_path}

仓库信息:
- 项目: {mapping.project_name}
- 版本: {version_key}
- 仓库地址: {mapping.repo_url}
- 分支: {mapping.branch_name or f"按版本号 {version_key} 自动匹配远端分支/tag，无匹配时用默认分支"}
- 本地仓库路径: {mapping.local_repo_path}
        - 说明: 如果 Agent 本地配置中提供了本地仓库路径或工作区根目录，则以 Agent 本地配置为准；
          映射中的路径仅保留兼容和审计用途.

{layered_prompt_text}

{diag_injection_text}

{image_info_block}

{comment_timeline_block}

{vendor_log_hint_block}

工单要求:
1. 只做分析，不修改代码、不提交代码。
2. 优先阅读 {workspace_path}/ticket.json、{workspace_path}/timeline.json、{workspace_path}/logs.txt。
3. **本次日志分析模式为 `{log_analysis_mode}`**（已写入 context.json 的 logAnalysisMode 字段）：
   - `digest`：优先阅读 {workspace_path}/logs_ai_digest.txt，证据不足时按摘要中的文件名和行号去
     {resolved_source_logs_path}/ 定点读取原始日志。
   - `full_directory`：不要依赖摘要，直接读取 {resolved_source_logs_path}/；先用 rg 搜索错误关键词、
     工单号、门店/POS、交易号和用户额外说明中的关键词，再打开命中文件上下文。
   - `hybrid`：摘要只作为定位索引。阅读摘要后，必须查看 {workspace_path}/source_logs_manifest.json
     或列出 {resolved_source_logs_path}/ 文件清单，并至少对 {resolved_source_logs_path}/ 执行一次
     rg 关键词检索；最终证据尽量引用原始日志文件路径和行号，不要只引用 logs_ai_digest.txt。
   **请严格按照上述模式执行，不要自行切换为其他模式。**
4. 如果 `sourceLogPull.agentShouldExtractWindow` 为 true，请按 `requestedBeginTime/requestedEndTime`
   在 {resolved_source_logs_path}/ 中筛选对应时间窗口；内存问题必须检索 MemoryError、OOM、
   OutOfMemory、out of memory、heap、GC overhead、内存不足等关键词。
5. 工单不是一次性分析，请结合 messages、snapshots 和 similarTickets：
   - messages 是持续追问和协同排查上下文，必须优先参考最新用户追问。
   - snapshots 是历史 ACR 版本，新的结论需要说明相对上一版的变化。
   - similarTickets 是历史相似工单，若可复用经验，请写入 similar_cases、sop_suggestion、
     owner_suggestion、monitoring_suggestion。
   - similarAnalysis 是历史相似工单的 AI 分析结论（根因/修复建议/置信度），若与当前
     工单场景匹配，可作为排查起点复用其根因假设与修复步骤，并在 evidence 中注明
     "参考历史分析 ticketNo"；不匹配则忽略，不要照搬。
6. 输出严格 JSON，不要输出多余说明文本。不要调用 shell、python 或 PowerShell
   去创建、写入、拼接任何结果文件；尤其不要使用 heredoc（如 `<<EOF`、`@'...'@`）
   写 JSON。直接把最终 JSON 作为最后一条回复输出，系统会自动保存结果文件。
7. 【Markdown 输出格式】root_cause、analysis_summary、fix_suggestion 以及 risk_items、
   next_steps、evidence 的每一项（即数组中的每个字符串元素）都必须使用 Markdown 语法书写，最终会在网页和飞书卡片中渲染：
   - root_cause：用二级标题（## 现象 / ## 根因）分节叙述，根因结论放在最前面。
   - analysis_summary：先给 2~3 句话的结论段，再用有序列表展开排查过程要点。
   - fix_suggestion：按“操作步骤”用有序列表编号，每步一句话；涉及命令或代码时用行内代码
     `...` 或代码块包裹。
   - 多要素对比（如不同门店/环境/版本的表现差异、参数对照）优先使用 Markdown 表格，表头一行、
     数据行紧凑，避免在单元格内堆长文本；无对比关系时不要硬造表格。
   - 日志摘录必须用代码块（```）包裹并标注语言（如 ```log 或 ```text），保留关键日志的完整行，
     不要截断成省略号；代码块内的日志原文保留英文原文不作翻译。
   - 全文禁止使用一级标题（#）和 HTML 标签；引用文件路径、函数名、配置键一律用行内代码。
   - Markdown 的换行在 JSON 字符串中表示为 \n，表格每行末尾同样用 \n 分隔，不要输出真实换行。
8. 【JSON 字符串编码约束】最终结果必须能够被标准 JSON parser 直接解析（json.loads 成功），
   字符串字段特别注意：
   1) 字符串内部出现英文双引号 " 时，必须进行 JSON 转义为 \"。
   2) 字符串内部出现反斜杠 \ 时，必须进行 JSON 转义为 \\。
   3) 字符串内部不得包含裸换行，换行必须编码为 \n；Markdown 表格、列表的每行同样以 \n 分隔。
   4) 字符串内部不得包含裸制表符，制表符必须编码为 \t。
   5) 如果需要引用 HTTP JSON 请求体、响应体、Python dict、日志内容等，必须保证这些内容作为
      字符串值时符合 JSON 编码规则；不要输出未转义的 JSON/字典文本作为字符串内容。
   6) 中文双引号（“”）不需要进行 JSON 转义；描述中引用中文术语请优先使用中文引号，
      不要直接输出未转义的英文双引号，否则结果无法通过解析校验。
   7) 所有输出结果除了原始日志以外都以简体中文输出。
9. 结果必须包含以下核心字段，输出严格按 schema 返回：
   - ticket_id
   - project_id
   - version_key
   - repo_url
   - branch_name
   - root_cause
   - analysis_summary
   - related_files
   - related_functions
   - fix_suggestion
   - confidence
   - evidence
   - risk_items
   - next_steps
   除上述字段和 schema 中的扩展字段外，**禁止输出任何其他字段**（如 ticket_no、
   merchant_name、version、root_cause_type 等 schema 外字段），多出的字段会导致结果校验失败。
   evidence 必须是字符串数组：每条证据是一个字符串，格式为"来源文件路径:行号: 证据内容摘要"，
   路径部分保持纯文本便于系统解析，摘要部分可用行内代码包裹日志片段；
   禁止把证据写成 {{source, content}} 之类的 JSON 对象。
   risk_items、next_steps、evidence、related_files、related_functions 必须
   是 JSON 字符串数组（["要点一", "要点二", ...]）：每条风险/每个步骤/每条
   证据/每个文件/每个函数都是数组的一个独立元素，禁止把多条要点合并成一个
   长字符串（如 "1. xxx 2. xxx" 挤在一个字符串值里），这会直接导致校验失败。
{result_contract_text}
   schema 中不存在 final_summary 等任何额外总结字段；本次额外说明/用户追问的
   补充回答必须写进 analysis_summary、root_cause、fix_suggestion 等既有字段的
   对应小节，禁止新增字段承载。输出前请先阅读当前任务目录下的 result.schema.json，
   逐字段核对名称与类型。
10. 如果你能从上下文中推断协同增强信息，可在分析内容里自然体现；服务端会负责把缺省增强字段补为空值。
11. 【诊断规划前置（先规划后执行）】工单归属模块只是初始线索，问题表现系统与根因系统可能不同
   （如促销工单可能根因在 POS 组装参数、商品数据或后端同步）。开始检索代码/日志前，先明确：
   - 业务场景与操作环节：用户在什么操作中遇到什么问题，问题表现出现在哪个系统；
   - 候选排查范围：按业务操作链列出可能的系统（写入 suspected_systems，附优先级与理由），
     不要被工单归属模块锚定，也不要为覆盖面强行排查没有证据指向的系统；
   - 初始诊断计划：先查什么、拿什么证据、验证什么（写入 diagnostic_plan）；
   - 排查过程中若证据指向新系统，允许修订计划继续追踪，并把每条关键证据写入
     evidence_chain（来源系统/证据类型/结论/引用定位），跨系统结论必须有证据链支撑。
   注意：诊断配置的"关联仓库"仅是候选事实，不代表本次已可读取。主仓库按项目版本映射指定；
   其他系统代码仅当 Agent 的本次仓库清单标记为"可读"时才可检索。未覆盖仓库不能作为排除异常的证据。
   可读仓库的提交标注了证据新鲜度："已从远端刷新"表示本次任务提交后从远端拉取的最新提交；
   "使用本地已同步引用"表示本地仓库上次同步时的提交（非远端最新），分析结论涉及该仓库最新
   改动时需在 risk_items 中注明代码版本可能滞后。

工单基础信息:
- ticket_id: {ticket.ticket_id}
- ticket_no: {ticket.ticket_no}
- title: {ticket.title}
- description: {ticket.description or ""}
"""

    @classmethod
    def _build_result_schema(cls, ticket: Ticket, mapping: TicketAiRepoMapping, version_key: str) -> dict[str, Any]:
        """
        构建 Codex 输出 JSON Schema。
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :return: JSON Schema
        """
        return {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "type": "object",
            "additionalProperties": False,
            "properties": {
                # BIGINT 在接口和 Agent JSON 中允许按字符串传输，避免超过 JavaScript 安全整数范围。
                "ticket_id": {"type": ["integer", "string"], "default": str(ticket.ticket_id)},
                "project_id": {"type": ["integer", "string", "null"], "default": ticket.project_id},
                "version_key": {"type": ["string", "null"], "default": version_key},
                "repo_url": {"type": ["string", "null"], "default": mapping.repo_url},
                "branch_name": {"type": ["string", "null"], "default": mapping.branch_name},
                "root_cause": {"type": "string", "default": ""},
                "analysis_summary": {"type": "string", "default": ""},
                "related_files": {"type": "array", "items": {"type": "string"}, "default": []},
                "related_functions": {"type": "array", "items": {"type": "string"}, "default": []},
                "fix_suggestion": {"type": "string", "default": ""},
                "confidence": {"type": ["number", "string"], "default": 0},
                "evidence": {"type": "array", "items": {"type": "string"}, "default": []},
                "risk_items": {"type": "array", "items": {"type": "string"}, "default": []},
                "next_steps": {"type": "array", "items": {"type": "string"}, "default": []},
                "symptom": {"type": ["array", "string"], "default": []},
                "investigation_steps": {"type": ["array", "string"], "default": []},
                "prevention_actions": {"type": ["array", "string"], "default": []},
                # 与其他增强字段一致允许 string：模型倾向把历史相似工单写成叙述文字，
                # 仅允许 array 曾导致 AI_WORKER_RESULT_INVALID（如 INC00001894981 分析失败）。
                "similar_cases": {"type": ["array", "string"], "default": []},
                "sop_suggestion": {"type": ["array", "string"], "default": []},
                "owner_suggestion": {"type": "string", "default": ""},
                "monitoring_suggestion": {"type": ["array", "string"], "default": []},
                "needs_human_review": {"type": "boolean", "default": True},
                # ===== 诊断规划前置段（先规划后执行约定）=====
                # suspected_systems：候选系统与排查优先级，输出"候选范围"而非根因结论，
                # 防止锚定效应（一开始认定某系统后倾向在该系统内找问题）。
                "suspected_systems": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "system": {"type": "string", "description": "系统/应用编码，如 cpos-df"},
                            "priority": {"type": ["integer", "string"], "description": "排查优先级，1最高"},
                            "reason": {"type": "string", "description": "为什么排查该系统"},
                        },
                    },
                    "default": [],
                },
                # diagnostic_plan：初始诊断计划（每步目标/所需证据/验证点）
                "diagnostic_plan": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "step": {"type": ["integer", "string"], "description": "步骤序号"},
                            "objective": {"type": "string", "description": "该步诊断目标"},
                            "target_system": {"type": "string", "description": "目标系统/仓库"},
                            "evidence_needed": {"type": "string", "description": "所需证据（日志/代码/数据）"},
                        },
                    },
                    "default": [],
                },
                # evidence_chain：证据链（跨系统排查时每条证据的来源与结论），供回溯与知识沉淀
                "evidence_chain": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "system": {"type": "string", "description": "证据来源系统"},
                            "evidence_type": {"type": "string", "description": "证据类型：log/code/db/config"},
                            "finding": {"type": "string", "description": "该证据说明了什么"},
                            "reference": {"type": "string", "description": "引用定位：文件路径/日志时间/traceId"},
                        },
                    },
                    "default": [],
                },
            },
            "required": [
                "ticket_id",
                "project_id",
                "version_key",
                "repo_url",
                "branch_name",
                "root_cause",
                "analysis_summary",
                "related_files",
                "related_functions",
                "fix_suggestion",
                "confidence",
                "evidence",
                "risk_items",
                "next_steps",
            ],
        }

    @classmethod
    def _build_worker_command(
        cls,
        db: Session,
        mapping: TicketAiRepoMapping,
        workspace_dir: Path,
        schema_file: Path,
        result_file: Path,
        *,
        model_override: str | None = None,
        provider_env_overrides: dict[str, str] | None = None,
    ) -> tuple[list[str], Path, int, Path]:
        """
        构建 Codex Worker 命令行。
        :param db: 数据库会话
        :param mapping: 仓库映射对象
        :param workspace_dir: 工作区目录
        :param schema_file: 输出 schema 文件
        :param result_file: 结果文件
        :return: 命令参数、工作目录和超时时间
        """
        settings = cls._resolve_worker_settings(db)
        command_text = str(mapping.worker_command or settings["command"] or cls.DEFAULT_WORKER_COMMAND).strip()
        command_parts = shlex.split(command_text) if command_text else ["codex", "exec"]
        command_parts = cls._resolve_worker_command_parts(command_parts)

        repo_path = Path(mapping.local_repo_path or "").expanduser()
        if not repo_path.is_absolute():
            repo_path = Path(__file__).resolve().parents[4] / repo_path
        if not str(repo_path).strip() or not repo_path.exists():
            # 映射路径缺失时不再静默兜底到服务端程序目录（那会把服务端代码目录当分析目录，
            # 与 Agent 端语义不一致）。服务端本地 Worker 执行必须有明确仓库路径。
            raise QTRBaseError(
                message=(
                    f"仓库映射 localRepoPath 为空或目录不存在，无法在服务端本地执行 AI 分析: "
                    f"local_repo_path={mapping.local_repo_path!r}。"
                    "请在仓库映射中填写有效的本地仓库路径，或改用 Agent 执行（Agent 端支持仓库根目录自动推导）。"
                )
            )
        timeout_sec = int(settings["timeout_sec"] or cls.DEFAULT_WORKER_TIMEOUT)
        worker_model = str(model_override or settings.get("model") or "").strip()
        worker_sandbox = (
            str(settings.get("sandbox") or cls.DEFAULT_WORKER_SANDBOX).strip() or cls.DEFAULT_WORKER_SANDBOX
        )

        command = list(command_parts)
        if worker_model:
            command.extend(["-m", worker_model])
        if worker_sandbox:
            command.extend(["-s", worker_sandbox])
        command.extend(
            [
                "-C",
                str(repo_path),
                "--skip-git-repo-check",
                "--output-schema",
                str(schema_file),
                "--output-last-message",
                str(result_file),
            ]
        )
        return command, repo_path, timeout_sec, cls._prepare_codex_home(workspace_dir, provider_env_overrides)

    @classmethod
    def _execute_worker(
        cls,
        *,
        command: list[str],
        prompt_text: str,
        timeout_sec: int,
        cwd: Path,
        codex_home: Path,
        env_overrides: dict[str, str] | None = None,
    ) -> tuple[int, str, str]:
        """
        执行 Codex Worker 命令。
        :param command: 命令参数
        :param prompt_text: 提示词
        :param timeout_sec: 超时时间
        :param cwd: 工作目录
        :return: 返回码、标准输出和标准错误
        """
        worker_env = os.environ.copy()
        worker_env.update(cls._load_codex_env(codex_home))
        if env_overrides:
            worker_env.update(
                {str(key): str(value) for key, value in env_overrides.items() if key and value is not None}
            )
        worker_env["CODEX_HOME"] = str(codex_home)
        process = subprocess.run(
            command,
            input=prompt_text,
            text=True,
            capture_output=True,
            cwd=str(cwd),
            env=worker_env,
            timeout=max(timeout_sec, 60),
        )
        return process.returncode, process.stdout or "", process.stderr or ""

    @staticmethod
    def _persist_worker_streams(workspace_dir: Path, stdout_text: str | None, stderr_text: str | None) -> None:
        """
        将 Worker 的 stdout 和 stderr 记录到任务工作区，便于后续离线排查。
        :param workspace_dir: 任务工作区
        :param stdout_text: 标准输出
        :param stderr_text: 标准错误
        :return: 无
        """
        try:
            workspace_dir.mkdir(parents=True, exist_ok=True)
            (workspace_dir / "worker.stdout.txt").write_text(stdout_text or "", encoding="utf-8")
            (workspace_dir / "worker.stderr.txt").write_text(stderr_text or "", encoding="utf-8")
        except Exception as exc:
            logger.warning(f"写入 Worker 流文件失败: {exc}")

    @staticmethod
    def _extract_stderr_context(
        stderr_text: str | None,
        keywords: tuple[str, ...] = ("invalid_request_error", "stream disconnected", "error sending request"),
    ) -> str:
        """
        从 stderr 中提取更长的上下文，便于定位上游错误。
        :param stderr_text: 标准错误
        :param keywords: 关键词列表
        :return: 摘要文本
        """
        if not stderr_text:
            return ""
        lines = [line.rstrip() for line in str(stderr_text).splitlines() if line.strip()]
        if not lines:
            return ""
        lowered_keywords = tuple(keyword.lower() for keyword in keywords)
        for idx, line in enumerate(lines):
            normalized = line.strip()
            lower_line = normalized.lower()
            if any(keyword in lower_line for keyword in lowered_keywords):
                start = max(0, idx - 10)
                end = min(len(lines), idx + 11)
                window = [
                    re.sub(r"\s+", " ", item.strip())
                    for item in lines[start:end]
                    if item.strip() not in {"{", "}", "[", "]"}
                ]
                if window:
                    return " | ".join(window)[:4000]
        tail_lines = [
            re.sub(r"\s+", " ", item.strip()) for item in lines[-20:] if item.strip() not in {"{", "}", "[", "]"}
        ]
        return " | ".join(tail_lines)[:4000] if tail_lines else ""

    @staticmethod
    def _summarize_worker_error(stderr_text: str | None, stdout_text: str | None, default_message: str) -> str:
        """
        提取 Worker 失败摘要，便于数据库回写。
        :param stderr_text: 标准错误
        :param stdout_text: 标准输出
        :param default_message: 默认失败信息
        :return: 失败摘要
        """
        priority_patterns = (
            "invalid_request_error",
            "stream disconnected",
            "error sending request",
            "failed to initialize",
            "request failed",
            "permission denied",
            "access denied",
            "refused",
            "not found",
            "拒绝访问",
            "找不到",
            "错误",
            "failed",
            "error:",
        )
        for raw_text in (stderr_text, stdout_text):
            if not raw_text:
                continue
            lines = [line.rstrip() for line in str(raw_text).splitlines() if line.strip()]
            if not lines:
                continue
            for idx, line in enumerate(lines):
                normalized = line.strip()
                lower_line = normalized.lower()
                if any(pattern.lower() in lower_line for pattern in priority_patterns):
                    start = max(0, idx - 4)
                    end = min(len(lines), idx + 5)
                    window = [
                        re.sub(r"\s+", " ", item.strip())
                        for item in lines[start:end]
                        if item.strip() not in {"{", "}", "[", "]"}
                    ]
                    if window:
                        return " | ".join(window)[:1000]
            tail_lines = [
                re.sub(r"\s+", " ", item.strip()) for item in lines[-5:] if item.strip() not in {"{", "}", "[", "]"}
            ]
            if tail_lines:
                return " | ".join(tail_lines)[:1000]
        return default_message

    @classmethod
    def _normalize_analysis_result(
        cls,
        *,
        result_payload: dict[str, Any],
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        version_key: str,
    ) -> dict[str, Any]:
        """
        将 AI 输出归一化为工单保存结构。
        :param result_payload: AI 输出结果
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :return: 归一化结果
        """
        normalized = dict(result_payload or {})
        # 工单和项目 ID 以服务端实体为准，避免模型把项目名称或字符串描述误写入关联字段。
        normalized["ticket_id"] = ticket.ticket_id
        normalized["project_id"] = ticket.project_id
        normalized.setdefault("version_key", version_key)
        normalized.setdefault("repo_url", mapping.repo_url)
        normalized.setdefault("branch_name", mapping.branch_name)
        normalized.setdefault("root_cause", "")
        normalized.setdefault("analysis_summary", "")
        normalized.setdefault("related_files", [])
        normalized.setdefault("related_functions", [])
        normalized.setdefault("fix_suggestion", "")
        normalized.setdefault("confidence", 0)
        normalized.setdefault("evidence", [])
        normalized.setdefault("risk_items", [])
        normalized.setdefault("next_steps", [])
        normalized.setdefault("symptom", [])
        normalized.setdefault("investigation_steps", [])
        normalized.setdefault("prevention_actions", [])
        normalized.setdefault("similar_cases", [])
        normalized.setdefault("sop_suggestion", [])
        normalized.setdefault("owner_suggestion", "")
        normalized.setdefault("monitoring_suggestion", [])
        normalized.setdefault("needs_human_review", True)
        # 诊断规划前置段字段（suspected_systems/diagnostic_plan/evidence_chain）：
        # 模型未输出时补空数组，输出为字符串时包装为单元素数组保持类型稳定
        normalized.setdefault("suspected_systems", [])
        normalized.setdefault("diagnostic_plan", [])
        normalized.setdefault("evidence_chain", [])
        # 模型可能把增强字段写成叙述字符串而非数组（schema 已放宽为双类型），
        # 这里统一包装为单元素数组，保证下游 RCA 结构化数据和前端拿到稳定类型。
        flexible_fields = (
            "symptom",
            "investigation_steps",
            "prevention_actions",
            "similar_cases",
            "sop_suggestion",
            "monitoring_suggestion",
            "suspected_systems",
            "diagnostic_plan",
            "evidence_chain",
        )
        for flexible_field in flexible_fields:
            if isinstance(normalized.get(flexible_field), str):
                normalized[flexible_field] = [normalized[flexible_field]] if normalized[flexible_field].strip() else []
        return cls._json_safe_value(normalized)

    @classmethod
    def _build_analysis_request_fingerprint(
        cls,
        *,
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        version_key: str,
        context_payload: dict[str, Any],
        prompt_template: str,
        schema_payload: dict[str, Any],
        request: TicketAiAnalysisRequestModel,
        task_id: int,
    ) -> str:
        """
        根据会影响分析结果的输入生成稳定请求指纹。
        工单、版本、日志来源、仓库分支、提示词、Provider/模型/执行器和 schema 均纳入指纹；
        强制刷新额外使用当前任务ID，确保明确要求重新分析时不会命中历史成功结果。
        :param ticket: 工单对象
        :param mapping: 仓库映射对象
        :param version_key: 版本标识
        :param context_payload: 分析上下文
        :param prompt_template: 最终提示词
        :param schema_payload: 输出 schema
        :param request: 用户提交参数
        :param task_id: 当前任务ID，仅强制刷新时参与计算
        :return: 64位十六进制请求指纹
        """
        ticket_payload = cls._json_safe_value(CamelCaseUtil.transform_result(ticket))
        if isinstance(ticket_payload, dict):
            for field_name in (
                "aiAnalysis",
                "ai_analysis",
                "updateTime",
                "update_time",
                "updateBy",
                "update_by",
            ):
                ticket_payload.pop(field_name, None)
        fingerprint_context = cls._build_fingerprint_context(context_payload)
        material: dict[str, Any] = {
            "ticket": ticket_payload,
            "version_key": version_key,
            "mapping": {
                "mapping_id": mapping.mapping_id,
                "project_id": mapping.project_id,
                "repo_url": mapping.repo_url,
                "branch_name": mapping.branch_name,
                # local_repo_path 不参与指纹：同一仓库换本地路径（或 Agent 根目录推导回写）
                # 不应被误判为新请求触发重跑，仓库身份由 repo_url + branch 唯一确定
            },
            "context": fingerprint_context,
            "prompt_template": prompt_template,
            "schema": cls._json_safe_value(schema_payload),
            "provider": {
                "provider_code": context_payload.get("selectedAiProviderCode"),
                "provider_platform": context_payload.get("selectedAiProviderPlatform"),
                "provider_protocol": context_payload.get("selectedAiProviderProtocol"),
                "model": context_payload.get("selectedWorkerModel"),
                "executor": context_payload.get("selectedExecutor"),
                "agent_code": context_payload.get("selectedAgentCode") or request.agent_code,
            },
            "options": {
                "resume": bool(request.resume),
                "log_analysis_mode": context_payload.get("logAnalysisMode"),
                "log_window_missing_strategy": context_payload.get("logWindowMissingStrategy"),
            },
        }
        if request.force_refresh:
            material["force_refresh_task_id"] = task_id
        canonical = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def _build_fingerprint_context(cls, context_payload: dict[str, Any]) -> dict[str, Any]:
        """
        构建用于幂等指纹的上下文副本，排除本次 AI 分析产生的回写数据。
        用户消息、非 AI 历史快照和业务事件仍保留，后续人工追问会自然形成新指纹。
        :param context_payload: 完整 AI 分析上下文
        :return: 不包含 AI 自身回写数据的上下文副本
        """
        context = cls._json_safe_value(context_payload)
        if not isinstance(context, dict):
            return {}
        ticket_context = context.get("ticket")
        if isinstance(ticket_context, dict):
            for field_name in (
                "aiAnalysis",
                "ai_analysis",
                "updateTime",
                "update_time",
                "updateBy",
                "update_by",
            ):
                ticket_context.pop(field_name, None)
        messages = context.get("messages")
        if isinstance(messages, list):
            context["messages"] = [
                item
                for item in messages
                if not (
                    isinstance(item, dict)
                    and (
                        str(item.get("referenceType") or item.get("reference_type") or "").lower() == "ai_analysis"
                        or (
                            str(item.get("role") or "").lower() == "ai"
                            and str(item.get("messageType") or item.get("message_type") or "").lower() == "analysis"
                        )
                    )
                )
            ]
        snapshots = context.get("snapshots")
        if isinstance(snapshots, list):
            context["snapshots"] = [
                item
                for item in snapshots
                if not (
                    isinstance(item, dict)
                    and str(item.get("sourceType") or item.get("source_type") or "").lower() == "ai_analysis"
                )
            ]
        timeline = context.get("timeline")
        if isinstance(timeline, list):
            context["timeline"] = [
                item
                for item in timeline
                if not (
                    isinstance(item, dict)
                    and str(item.get("eventType") or item.get("event_type") or "").upper()
                    in {TicketEventType.AI_ANALYZED.value, TicketEventType.ANALYSIS.value}
                )
            ]
        latest_snapshot = context.get("latestSnapshot")
        if (
            isinstance(latest_snapshot, dict)
            and str(latest_snapshot.get("sourceType") or latest_snapshot.get("source_type") or "").lower()
            == "ai_analysis"
        ):
            context["latestSnapshot"] = None
        return context

    @classmethod
    def _validate_analysis_result_schema(cls, payload: Any, schema: dict[str, Any]) -> bool:
        """
        校验 Agent 返回的结构化分析结果。
        工单分析 schema 只使用基础 JSON Schema 类型、required、properties、items 和
        additionalProperties，服务端在归一化前再次校验，避免错误结果被补默认值后误写回。
        :param payload: Agent 返回结果
        :param schema: 本次任务的输出 schema
        :return: 是否通过校验
        """
        return not cls._collect_schema_violations(payload, schema)

    @classmethod
    def _collect_schema_violations(cls, payload: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
        """
        收集结构化分析结果相对输出 Schema 的全部违规路径，用于失败诊断。
        判定规则与 _validate_analysis_result_schema 完全一致，只是把违规点以
        `字段路径: 期望类型/实际类型` 的形式返回，便于直接写入日志和 error_message。
        :param payload: Agent 返回结果
        :param schema: 本次任务的输出 schema
        :param path: 当前校验的 JSON 路径
        :return: 违规描述列表，空列表表示通过校验
        """
        expected_type = schema.get("type")

        def _type_name(value: Any) -> str:
            if value is None:
                return "null"
            if isinstance(value, bool):
                return "boolean"
            if isinstance(value, (int, float)):
                return "number"
            if isinstance(value, str):
                return "string"
            if isinstance(value, list):
                return "array"
            if isinstance(value, dict):
                return "object"
            return type(value).__name__

        if isinstance(expected_type, list):
            # 联合类型：任一分支通过即通过，全部分支失败才报告违规。
            branch_violations = [
                cls._collect_schema_violations(payload, {**schema, "type": item}, path) for item in expected_type
            ]
            if all(branch_violations):
                expected_desc = "/".join(expected_type)
                return [f"{path}: 期望 {expected_desc}，实际 {_type_name(payload)}"]
            return []
        if expected_type == "object":
            if not isinstance(payload, dict):
                return [f"{path}: 期望 object，实际 {_type_name(payload)}"]
            violations: list[str] = []
            required = schema.get("required") or []
            properties = schema.get("properties") or {}
            violations.extend(f"{path}.{field}: required 字段缺失" for field in required if field not in payload)
            if schema.get("additionalProperties") is False:
                violations.extend(
                    f"{path}.{key}: additionalProperties 不允许的额外字段" for key in payload if key not in properties
                )
            for key, child_schema in properties.items():
                if key in payload:
                    violations.extend(cls._collect_schema_violations(payload[key], child_schema, f"{path}.{key}"))
            return violations
        if expected_type == "array":
            if not isinstance(payload, list):
                return [f"{path}: 期望 array，实际 {_type_name(payload)}"]
            violations = []
            items_schema = schema.get("items") or {}
            for index, item in enumerate(payload):
                violations.extend(cls._collect_schema_violations(item, items_schema, f"{path}[{index}]"))
            return violations
        if expected_type == "string":
            if not isinstance(payload, str):
                return [f"{path}: 期望 string，实际 {_type_name(payload)}"]
            return []
        if expected_type == "number":
            if not (isinstance(payload, (int, float)) and not isinstance(payload, bool)):
                return [f"{path}: 期望 number，实际 {_type_name(payload)}"]
            return []
        if expected_type == "integer":
            if not (isinstance(payload, int) and not isinstance(payload, bool)):
                return [f"{path}: 期望 integer，实际 {_type_name(payload)}"]
            return []
        if expected_type == "null":
            if payload is not None:
                return [f"{path}: 期望 null，实际 {_type_name(payload)}"]
            return []
        if expected_type == "boolean":
            if not isinstance(payload, bool):
                return [f"{path}: 期望 boolean，实际 {_type_name(payload)}"]
            return []
        return []

    @classmethod
    def _create_rca_from_result(
        cls,
        db: Session,
        ticket: Ticket,
        result_payload: dict[str, Any],
        current_user: CurrentUserModel | None = None,
    ) -> TicketRca:
        """
        根据 AI 分析结果生成/更新 RCA。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param result_payload: AI 分析结果
        :param current_user: 当前用户
        :return: RCA 对象
        """
        now = datetime.now()
        return TicketDao.upsert_rca_sync(
            db,
            TicketRca(
                ticket_id=ticket.ticket_id,
                symptom=(
                    TicketAiResultSchemaUtil.join_list_or_text(result_payload.get("symptom"))
                    or ticket.description
                    or result_payload.get("analysis_summary")
                    or ""
                ),
                root_cause_category="AI分析",
                root_cause_detail=str(result_payload.get("root_cause") or ""),
                trigger_reason=str(result_payload.get("analysis_summary") or ""),
                impact_scope="",
                reproduce_steps="",
                investigation_process=(
                    TicketAiResultSchemaUtil.join_list_or_text(result_payload.get("investigation_steps"))
                    or str(result_payload.get("analysis_summary") or "")
                ),
                fix_solution=str(result_payload.get("fix_suggestion") or ""),
                verify_method="",
                prevention_solution=TicketAiResultSchemaUtil.join_list_or_text(
                    result_payload.get("prevention_actions") or result_payload.get("next_steps")
                ),
                structured_data=cls._json_safe_value(result_payload),
                created_by_id=cls._user_id(current_user) if current_user else None,
                created_by_name=cls._user_name(current_user) if current_user else "system",
                create_time=now,
                update_time=now,
            ),
        )

    @classmethod
    def _persist_success_result(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        ticket: Ticket,
        result_payload: dict[str, Any],
        raw_output: str,
        current_user: CurrentUserModel | None = None,
    ) -> None:
        """
        持久化 AI 分析成功结果。
        :param db: 数据库会话
        :param task: 任务对象
        :param ticket: 工单对象
        :param result_payload: AI结果
        :param raw_output: 原始输出
        :param current_user: 当前用户
        :return: 无
        """
        now = datetime.now()
        # AI 消息发起人归属任务提交人（自动化任务无提交人时写 system）
        owner_id, owner_name = cls._resolve_message_owner(task)
        TicketDao.update_ticket_sync(
            db,
            ticket.ticket_id,
            {
                "ai_analysis": cls._json_safe_value(result_payload),
                "update_by": cls._user_name(current_user) if current_user else "system",
                "update_time": now,
            },
        )
        ai_message = TicketDao.add_message_sync(
            db,
            TicketMessage(
                ticket_id=ticket.ticket_id,
                role="ai",
                message_type="analysis",
                content=str(result_payload.get("analysis_summary") or result_payload.get("root_cause") or "AI分析完成"),
                attachments=cls._json_safe_value(result_payload),
                reference_type="ai_analysis",
                reference_id=task.task_id,
                # 发起人归属任务提交人；自动化任务（无提交人）写 system，前端渲染"自动分析"标识
                created_by_id=owner_id,
                created_by_name=owner_name,
                create_time=now,
            ),
        )
        rca = cls._create_rca_from_result(db, ticket, result_payload, current_user)
        TicketSimilarityCaseService.upsert_draft(db, ticket, rca=rca, source="ai")
        TicketDao.add_snapshot_sync(
            db,
            TicketSnapshot(
                ticket_id=ticket.ticket_id,
                version=TicketDao.get_next_snapshot_version_sync(db, ticket.ticket_id),
                summary=str(result_payload.get("analysis_summary") or ""),
                root_cause=str(result_payload.get("root_cause") or ""),
                solution=str(result_payload.get("fix_suggestion") or ""),
                prevention=TicketAiResultSchemaUtil.join_list_or_text(
                    result_payload.get("prevention_actions") or result_payload.get("next_steps")
                ),
                risk=TicketAiResultSchemaUtil.join_list_or_text(result_payload.get("risk_items")),
                owner=cls._truncate_snapshot_owner(result_payload.get("owner_suggestion")),
                source_type="ai_analysis",
                source_id=task.task_id,
                structured_data=cls._json_safe_value(result_payload),
                created_by_id=cls._user_id(current_user) if current_user else None,
                created_by_name=cls._user_name(current_user) if current_user else "system",
                create_time=now,
            ),
        )
        TicketDao.add_event_sync(
            db,
            TicketEvent(
                ticket_id=ticket.ticket_id,
                event_type=TicketEventType.AI_ANALYZED.value,
                operator_id=cls._user_id(current_user) if current_user else None,
                operator_name=cls._user_name(current_user) if current_user else "system",
                content="AI分析完成",
                event_data={
                    "task_id": task.task_id,
                    "version_id": task.version_id,
                    "repo_url": task.repo_url,
                    "branch_name": task.branch_name,
                    "analysis_result": cls._json_safe_value(result_payload),
                    "raw_output": raw_output[:5000],
                    "message_id": ai_message.id,
                },
                create_time=now,
            ),
        )

    @classmethod
    def _finish_duplicate_task_without_writeback(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        winner: TicketAiAnalysisTask,
        audit_execution_id: int | None = None,
    ) -> None:
        """
        将并发重复任务标记为取消，不重复写入工单消息、RCA、快照和事件。
        :param db: 数据库会话
        :param task: 当前重复任务
        :param winner: 已成功占用指纹的任务
        :param audit_execution_id: 当前任务对应的审计记录ID
        :return: 无
        """
        cls._mark_task_status(
            db,
            task.task_id,
            status=TicketAiAnalysisStatus.CANCELED.value,
            status_desc="重复请求已复用成功结果",
            error_message=f"相同分析请求已由任务 {winner.task_id} 成功完成",
            finished_at=datetime.now(),
            command_line=task.command_line or "",
        )
        if audit_execution_id:
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="canceled",
                error_message=f"相同分析请求已由任务 {winner.task_id} 成功完成",
            )
        db.commit()
        logger.info(
            f"工单 AI 分析并发重复任务跳过结果写回: task_id={task.task_id}, winner_task_id={winner.task_id}, "
            f"request_fingerprint={task.request_fingerprint}"
        )

    @classmethod
    def _mark_task_status(
        cls,
        db: Session,
        task_id: int,
        *,
        status: str,
        status_desc: str,
        error_code: str | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        analysis_result: dict[str, Any] | None = None,
        raw_output: str | None = None,
        command_line: str | None = None,
        input_token_count: int | None = None,
        output_token_count: int | None = None,
        total_token_count: int | None = None,
        resolved_branch_name: str | None = None,
        resolved_ref_type: str | None = None,
        resolved_ref_source: str | None = None,
        active_lock_fingerprint: str | None = None,
    ) -> None:
        """
        更新 AI 分析任务状态。
        :param db: 数据库会话
        :param task_id: 任务ID
        :param status: 任务状态
        :param status_desc: 状态描述
        :param error_code: 稳定的业务错误码
        :param error_message: 错误信息
        :param started_at: 开始时间
        :param finished_at: 结束时间
        :param analysis_result: 分析结果
        :param raw_output: 原始输出
        :param command_line: 执行命令
        :param resolved_branch_name: Agent 实际使用的分支/tag（tag:名称），一期回传落库展示
        :param resolved_ref_type: 实际 ref 类型（branch/tag）
        :param resolved_ref_source: 实际 ref 来源（explicit/version_branch/version_tag/default）
        :param active_lock_fingerprint: 活跃锁指纹；活跃态（created/running）传请求指纹占锁，
            终态无需传（自动清锁）。占锁冲突由唯一索引兜底，并发同指纹任务写入失败。
        :return: 无
        """
        update_data = {
            "status": status,
            "status_desc": status_desc,
            "error_code": error_code,
            "error_message": error_message,
            "started_at": started_at,
            "finished_at": finished_at,
            # 数据库字段 command_line 为非空字段；历史任务恢复时可能没有执行命令，
            # 此时统一写入空字符串，避免批量更新显式写入 NULL 导致启动失败。
            "command_line": command_line if command_line is not None else "",
            "update_time": datetime.now(),
        }
        if status != TicketAiAnalysisStatus.SUCCESS.value:
            update_data["success_fingerprint"] = None
        # 活跃锁维护：终态释放；活跃态（含恢复等待 pending_recovery）按调用方传入的指纹占锁
        # （未传则同样释放，兼容无指纹的历史任务）。并发同指纹占锁冲突由唯一索引兜底。
        if status in (
            TicketAiAnalysisStatus.CREATED.value,
            TicketAiAnalysisStatus.RUNNING.value,
            TicketAiAnalysisStatus.PENDING_RECOVERY.value,
        ):
            update_data["active_lock"] = active_lock_fingerprint
        else:
            update_data["active_lock"] = None
        if analysis_result is not None:
            update_data["analysis_result"] = analysis_result
        if raw_output is not None:
            update_data["raw_output"] = raw_output
        if input_token_count is not None:
            update_data["input_token_count"] = input_token_count
        if output_token_count is not None:
            update_data["output_token_count"] = output_token_count
        if total_token_count is not None:
            update_data["total_token_count"] = total_token_count
        # ref 解析事实：Agent 回传才写（None 不写），历史任务保持 NULL 由前端按未记录展示
        if resolved_branch_name is not None:
            update_data["resolved_branch_name"] = resolved_branch_name
        if resolved_ref_type is not None:
            update_data["resolved_ref_type"] = resolved_ref_type
        if resolved_ref_source is not None:
            update_data["resolved_ref_source"] = resolved_ref_source
        TicketAiDao.update_task(db, task_id, update_data)

    @classmethod
    def _build_slice_merge_prompt_from_children(
        cls,
        db: Session,
        parent_task_id: int,
        child_rows: list[Any],
    ) -> str:
        """
        从子任务取证结果构建汇总 prompt。

        各子任务 findings.json 内容在取证成功写回时已存入其 analysis_result
        （SliceFindings 结构），此处只取轻量摘要（片号/目标/条数/前几条线索）
        注入汇总 prompt，避免整包 findings 撑爆汇总上下文。
        :param db: 数据库会话
        :param parent_task_id: 主任务ID
        :param child_rows: 子任务行列表（含 slice_no/analysis_result）
        :return: 汇总 prompt 文本
        """
        summaries: list[dict[str, Any]] = []
        for row in child_rows:
            slice_no = getattr(row, "slice_no", None)
            if slice_no == 0 or slice_no is None:
                continue
            result = row.analysis_result if isinstance(row.analysis_result, dict) else {}
            findings = result.get("slices") or []
            slice_findings: list[dict[str, Any]] = []
            if isinstance(findings, list):
                for seg in findings:
                    if isinstance(seg, dict) and seg.get("findings"):
                        slice_findings = list(seg.get("findings") or [])
                        break
            top = []
            for f in slice_findings[:8]:
                if not isinstance(f, dict):
                    continue
                top.append(
                    {
                        "summary": str(f.get("summary") or "")[:200],
                        "file": str(f.get("file") or ""),
                        "line": f"{f.get('lineStart')}-{f.get('lineEnd')}",
                        "severity": str(f.get("severity") or "info"),
                    }
                )
            summaries.append(
                {
                    "sliceNo": slice_no,
                    "target": str(row.prompt_text or ""),
                    "findingCount": len(slice_findings),
                    "topFindings": top,
                }
            )
        return TicketAiSliceService.build_merge_prompt(parent_task_id, summaries)

    @staticmethod
    def _resolve_task_slice_role(task: TicketAiAnalysisTask) -> str | None:
        """
        解析任务在拆分链路中的角色。
        :param task: 任务行
        :return: planning=主任务规划轮 | forensic=取证子任务 | merge=汇总任务 | None=传统单任务
        """
        if getattr(task, "parent_task_id", None):
            return "merge" if (task.slice_no or 0) == 0 else "forensic"
        ctx = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        if str(ctx.get("sliceRole") or "").strip() == "planning":
            return "planning"
        return None
    def ensure_pending_task_support(cls) -> None:
        """
        保持与启动恢复逻辑兼容的说明占位。
        :return: 无
        """
        return None

    @classmethod
    def create_analysis_task_services(
        cls,
        db: Session,
        ticket_id: int,
        request: TicketAiAnalysisRequestModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        创建工单 AI 分析任务。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param request: AI分析提交参数
        :param current_user: 当前登录用户
        :return: 创建结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        version_id, log_record = cls._ensure_version_id_for_analysis(db, ticket, request)
        if request.log_pull_record_id and not log_record:
            return CrudResponseModel(
                is_success=False,
                message="选择的日志记录不存在、不属于当前工单，或尚未下载成功",
            )
        if not version_id:
            return CrudResponseModel(
                is_success=False,
                message="未获取到版本中心记录，请先选择版本或确认日志中包含版本号",
            )
        mapping = cls._resolve_mapping(db, ticket, request)
        auto_mapping_note = ""
        if not mapping:
            # 映射缺失自动派生（开关默认关）：按同项目既有映射补一条分支留空的映射，
            # 分支由 Agent 智能匹配按 versionKey 回填；未开启/前置不满足时回退显式报错。
            version_key_for_auto = cls._get_version_key(db, version_id)
            mapping, auto_reason = cls._try_auto_create_mapping(db, ticket, version_id, version_key_for_auto)
            if not mapping:
                return CrudResponseModel(is_success=False, message="未找到可用的项目版本仓库映射，请先维护映射配置")
            if auto_reason == "created":
                auto_mapping_note = (
                    f"已按同项目既有映射自动创建版本 {version_key_for_auto or version_id} 的仓库映射"
                    "（分支留空，将由智能匹配自动解析）"
                )
        version_key = cls._get_version_key(db, version_id)
        context_payload = cls._build_context_payload(db, ticket, mapping, log_record, request)
        prompt_layers = TicketPromptService.resolve_prompt_layers_sync(db, ticket)
        # MCP 开关先落 context，再构建诊断注入：注入段落按本次 MCP 状态定稿
        # （MCP 关闭时注入知识正文摘要与关键字段摘录），重试沿用快照口径不漂移。
        # MCP 开关解析：显式传值优先；未传（追问/forceRefresh）沿用该工单最近
        # 一轮任务快照口径，避免手动追问链路丢失 MCP 能力。
        context_payload["mcpEnabled"] = cls._resolve_inherit_mcp_enabled(db, ticket.ticket_id, request)
        context_payload["forceRefresh"] = bool(request.force_refresh)
        # 诊断配置注入：按工单项目+模块解析分层配置（解析失败不阻断分析主链路）
        # 与异步路径一致：返回值即注入段落 dict（无配置/失败时为 None），非元组
        diag_injection_model = cls._build_diag_injection_safe_sync(db, ticket, context_payload)
        if diag_injection_model:
            context_payload["diagInjection"] = diag_injection_model
        # 服务端仅下发候选仓库地址与用途；本机根目录和实际可读路径由 Agent 决定。
        candidate_repos = TicketDiagCodeRepoService.list_candidates_safe_sync(
            db,
            project_id=ticket.project_id or 0,
            module_code=str(ticket.module_code or "").strip(),
            primary_repo_url=mapping.repo_url,
        )
        context_payload["candidateCodeRepos"] = [item.to_agent_payload() for item in candidate_repos]
        selected_prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(
            db, request.prompt_template_codes
        )
        if request.prompt_template_codes:
            context_payload["selectedPromptTemplateCodes"] = request.prompt_template_codes
        if selected_prompt_templates:
            context_payload["selectedPromptTemplates"] = selected_prompt_templates
        selected_provider = None
        selected_provider_code = str(request.ai_provider_code or "").strip()
        selected_executor = None
        requested_model_name = ""
        if selected_provider_code:
            selected_provider = cls._resolve_ai_provider(db, selected_provider_code)
            if not selected_provider:
                return CrudResponseModel(is_success=False, message="未找到可用的AI Provider配置")
            selected_executor = cls._resolve_executor(selected_provider, request.executor)
            try:
                AiProviderCapabilityService.require_provider_eligibility(
                    selected_provider,
                    usage="ticket_analysis_worker",
                    executor=selected_executor,
                )
            except ValueError as exc:
                return CrudResponseModel(is_success=False, message=str(exc))
            context_payload["selectedAiProviderCode"] = selected_provider.provider_code
            context_payload["selectedAiProviderName"] = selected_provider.provider_name
            context_payload["selectedAiProviderPlatform"] = selected_provider.platform_code
            context_payload["selectedAiProviderProtocol"] = selected_provider.api_protocol
            requested_model_name = str(request.ai_model_name or "").strip()
            if requested_model_name:
                selected_model = AiProviderModelDao.get_provider_model_by_id(
                    db, selected_provider.provider_id, requested_model_name
                )
                if not selected_model or not bool(selected_model.enabled):
                    return CrudResponseModel(
                        is_success=False,
                        message=f"模型[{requested_model_name}]不属于当前Provider的启用模型目录",
                    )
            context_payload["selectedWorkerModel"] = requested_model_name or selected_provider.default_model
            context_payload["selectedExecutor"] = selected_executor
            # 合并 Provider/模型级运行时配置，随 context 下发 Agent（同步链路，
            # 本方法为同步后台线程链路，运行时配置合并保持同步实现）。
            model_overrides = None
            if requested_model_name:
                model_row = AiProviderModelDao.get_provider_model_by_id(
                    db, getattr(selected_provider, "provider_id", 0), requested_model_name
                )
                if model_row is not None:
                    model_overrides = getattr(model_row, "capability_overrides", None)
            runtime_config = build_worker_runtime_config(
                getattr(selected_provider, "connection_config", None),
                model_overrides,
                str(getattr(selected_provider, "api_protocol", "") or ""),
            )
            # 按本次执行器转换 wire 协议取值（codex 只认 responses/chat），
            # 快照落库即为目标值，Agent 客户端仅需对历史快照兜底。
            runtime_config = convert_wire_protocol_for_executor(runtime_config, selected_executor)
            if runtime_config:
                context_payload["workerRuntimeConfig"] = runtime_config
                logger.info(
                    f"工单 AI 分析运行时配置: provider={selected_provider_code}, "
                    f"model={context_payload['selectedWorkerModel']}, runtime_config={runtime_config}"
                )
            # 判断是否需要 resume
            resume_from_workspace_path: str | None = None
            if request.resume and selected_provider_code:
                last_task = TicketAiDao.get_last_successful_task_by_ticket(db, ticket.ticket_id)
                if last_task:
                    last_ctx = last_task.analysis_context or {}
                    last_provider = str(last_ctx.get("selectedAiProviderCode") or "").strip()
                    last_provider_protocol = str(last_ctx.get("selectedAiProviderProtocol") or "").strip()
                    current_provider_protocol = str(selected_provider.api_protocol or "").strip().lower()
                    if last_provider == selected_provider_code and last_provider_protocol == current_provider_protocol:
                        last_ws = str(getattr(last_task, "workspace_path", "") or "").strip()
                        if last_ws:
                            resume_from_workspace_path = last_ws
                            logger.info(
                                f"工单 AI 分析 resume: ticket_id={ticket.ticket_id}, "
                                f"provider={selected_provider_code}, protocol={current_provider_protocol}, "
                                f"from={resume_from_workspace_path}"
                            )
            if not request.agent_code and str(selected_provider.preferred_agent_code or "").strip():
                provider_agent_code = str(selected_provider.preferred_agent_code).strip()
                context_payload["selectedAgentCode"] = (
                    provider_agent_code if AgentDao.get_agent_by_code(db, provider_agent_code) else ""
                )
        if request.agent_code:
            context_payload["selectedAgentCode"] = request.agent_code
        if str(request.extra_instruction or "").strip():
            context_payload["extraInstruction"] = str(request.extra_instruction).strip()
        context_payload["promptLayers"] = prompt_layers
        schema_payload = cls._build_result_schema(ticket, mapping, version_key)
        workspace_root = cls._resolve_workspace_root(db)
        task_id = snowIdWorker.get_id()
        workspace_dir = workspace_root / f"ticket_{ticket.ticket_id}" / f"task_{task_id}"
        task_context_payload = cls._build_task_context_snapshot(context_payload, request)

        # 附件识别文本注入（一期）：同步版走同步桥接（独立异步会话自洽）；
        # 识别文本拼入最终提示词参与指纹，识别口径变化自然触发重分析。
        # injectIntoAnalysis 开关在此桥接内消费：关闭时识别文本为空串。
        ticket_image_info_text = TicketImageRecognitionService.resolve_ticket_image_info_sync(
            ticket_id=ticket.ticket_id,
            ticket_extra_data=ticket.extra_data,
            inject_key="injectIntoAnalysis",
        )
        if ticket_image_info_text:
            context_payload["imageInfoText"] = ticket_image_info_text
        # 评论时间线（二期）：同步桥接独立执行；评论图片是否识别只由识别主开关
        # 与注入开关决定（修复：此前 include_image_text 耦合在"附件识别文本非空"上，
        # 导致 SN 等无 bitable 图片段的工单评论图片识别被整体跳过）。
        image_recognition_config = TicketImageRecognitionService.load_config(db)
        comment_include_image_text = TicketImageRecognitionService.is_enabled(
            image_recognition_config
        ) and bool(image_recognition_config.get("injectIntoAnalysis"))
        ticket_comment_timeline_text = TicketImageRecognitionService.resolve_comment_timeline_sync(
            ticket_id=ticket.ticket_id,
            ticket_extra_data=ticket.extra_data,
            include_image_text=comment_include_image_text,
        )
        if ticket_comment_timeline_text:
            context_payload["commentTimelineText"] = ticket_comment_timeline_text
        # 商家日志提示段：按工单所属项目组装该商家的拉取参数示例（页面拉取同源），
        # 空串时 prompt 不产生该段、指纹不变。
        vendor_log_hint_text = cls._build_vendor_log_hint_text(db, ticket.project_id)
        if vendor_log_hint_text:
            context_payload["vendorLogHintText"] = vendor_log_hint_text

        prompt_template = cls._build_prompt(
            "{workspace_path}",
            mapping,
            ticket,
            version_key=version_key,
            prompt_layers=prompt_layers,
            prompt_templates=selected_prompt_templates,
            extra_instruction=request.extra_instruction or "",
            log_analysis_mode=str(context_payload.get("logAnalysisMode") or "digest"),
            source_logs_path="{source_logs_path}",
            diag_injection=context_payload.get("diagInjection"),
            mcp_enabled=bool(context_payload.get("mcpEnabled")),
            image_info_text=ticket_image_info_text,
            comment_timeline_text=ticket_comment_timeline_text,
            vendor_log_hint_text=vendor_log_hint_text,
            result_schema=schema_payload,
        )
        # 最终提示词包含系统约束和用户选择，必须以最终文本参与指纹计算。
        request_fingerprint = cls._build_analysis_request_fingerprint(
            ticket=ticket,
            mapping=mapping,
            version_key=version_key,
            context_payload=context_payload,
            prompt_template=prompt_template,
            schema_payload=schema_payload,
            request=request,
            task_id=task_id,
        )
        task_context_payload["requestFingerprint"] = request_fingerprint

        if not request.force_refresh:
            successful_task = TicketAiDao.get_successful_task_by_request_fingerprint(db, request_fingerprint)
            if successful_task:
                logger.info(
                    f"工单 AI 分析命中成功指纹，复用历史结果: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={successful_task.task_id}"
                )
                cls._record_reuse_event(
                    db,
                    ticket=ticket,
                    reused_task=successful_task,
                    request_fingerprint=request_fingerprint,
                    current_user=current_user,
                )
                return CrudResponseModel(
                    is_success=True,
                    message="AI分析请求已命中，直接返回历史成功结果",
                    result=CamelCaseUtil.transform_result(successful_task),
                    outcome="reused",
                )
            active_task = TicketAiDao.get_active_task_by_request_fingerprint(db, request_fingerprint)
            if active_task:
                logger.info(
                    f"工单 AI 分析命中执行中的请求，复用任务: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={active_task.task_id}"
                )
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )

        # 幂等命中不需要 Agent 在线；只有确实要创建新任务时才校验连接状态。
        agent_available, agent_error_message, resolved_agent_code = cls._validate_agent_connected(
            db, str(context_payload.get("selectedAgentCode") or "").strip()
        )
        if not agent_available:
            return CrudResponseModel(is_success=False, message=agent_error_message)
        context_payload["selectedAgentCode"] = resolved_agent_code
        task_context_payload = cls._build_task_context_snapshot(context_payload, request)
        task_context_payload["requestFingerprint"] = request_fingerprint

        now = datetime.now()
        audit_execution = AiTaskExecutionDao.add_ai_task_execution_dao(
            db,
            cls._build_execution_payload(
                task_type="ticket_ai_analysis",
                task_name="工单AI分析",
                source_type="ticket",
                source_id=ticket.ticket_id,
                source_ref=ticket.ticket_no or str(ticket.ticket_id),
                provider_code=(
                    selected_provider.provider_code if selected_provider else (selected_provider_code or None)
                ),
                model_name=requested_model_name or (selected_provider.default_model if selected_provider else None),
                base_url=(str(selected_provider.base_url or "").strip() or None) if selected_provider else None,
                request_payload={
                    "task_id": task_id,
                    "ticket_id": ticket.ticket_id,
                    "version_id": version_id,
                    "mapping_id": mapping.mapping_id,
                    "agent_code": context_payload.get("selectedAgentCode"),
                    "source_log_pull_record_id": context_payload.get("sourceLogPullRecordId"),
                    "prompt_template_codes": list(request.prompt_template_codes or []),
                },
                status="pending",
                created_by_id=cls._user_id(current_user),
                created_by_name=cls._user_name(current_user),
            ),
        )
        task = TicketAiAnalysisTask(
            task_id=task_id,
            ticket_id=ticket.ticket_id,
            project_id=ticket.project_id,
            mapping_id=mapping.mapping_id,
            version_id=version_id,
            project_name=cls._resolve_project_name(db, ticket.project_id),
            repo_url=mapping.repo_url,
            branch_name=mapping.branch_name,
            local_repo_path=mapping.local_repo_path,
            workspace_root=str(workspace_root),
            workspace_path=str(workspace_dir),
            prompt_path=str(workspace_dir / "prompt.txt"),
            result_path=str(workspace_dir / "result.json"),
            command_line="",
            status=TicketAiAnalysisStatus.CREATED.value,
            status_desc="待执行",
            error_message=None,
            prompt_text=prompt_template,
            raw_output="",
            analysis_result=None,
            analysis_context=task_context_payload,
            audit_execution_id=audit_execution.execution_id,
            source_log_pull_record_id=context_payload.get("sourceLogPullRecordId"),
            source_log_view_mode=str(context_payload.get("sourceLogViewMode") or "stored"),
            request_fingerprint=request_fingerprint,
            success_fingerprint=None,
            # 新任务即为活跃任务：直接占活跃锁，同指纹并发创建由唯一索引兜底。
            active_lock=request_fingerprint,
            submitted_by_id=cls._user_id(current_user),
            submitted_by_name=cls._user_name(current_user),
            create_by=cls._user_name(current_user),  # type: ignore[arg-type]
            update_by=cls._user_name(current_user),  # type: ignore[arg-type]
            create_time=now,
            update_time=now,
        )
        try:
            cls._mark_repo_default_if_needed(db, mapping)
            TicketAiDao.add_task(db, task)
            # 实际创建新任务时，把用户本次分析的重点说明（追问内容）写入消息流，
            # 供 AI 分析记录区完整展示“我的追问 → AI分析”链路。
            # 协同消息链路已提前写入 question 消息（skip_question_message=True），此处不再重复。
            extra_instruction_text = str(request.extra_instruction or "").strip()
            if not request.skip_question_message and extra_instruction_text:
                TicketDao.add_message_sync(
                    db,
                    TicketMessage(
                        ticket_id=ticket.ticket_id,
                        role="user",
                        message_type="question",
                        content=extra_instruction_text,
                        reference_type="ai_analysis",
                        reference_id=task.task_id,
                        created_by_id=cls._user_id(current_user),
                        created_by_name=cls._user_name(current_user) or "system",
                        create_time=now,
                    ),
                )
            TicketDao.add_event_sync(
                db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.ANALYSIS.value,
                    operator_id=cls._user_id(current_user),
                    operator_name=cls._user_name(current_user),
                    content="提交AI分析任务",
                    event_data={
                        "task_id": task.task_id,
                        "mapping_id": mapping.mapping_id,
                        "version_id": version_id,
                        "repo_url": mapping.repo_url,
                        "branch_name": mapping.branch_name,
                        "agent_code": request.agent_code or None,
                        "ai_provider_code": selected_provider.provider_code if selected_provider else None,
                    },
                    create_time=now,
                ),
            )
            db.commit()
            cls.queue_task(task.task_id)
            result = CamelCaseUtil.transform_result(task)
            # 自动派生映射时在提交消息中透出（用户可感知映射是自动建的，发现不对可去映射页改）
            success_message = (
                "AI分析任务已提交；" + auto_mapping_note
                if auto_mapping_note
                else "AI分析任务已提交"
            )
            return CrudResponseModel(is_success=True, message=success_message, result=result, outcome="created")
        except IntegrityError:
            # 并发提交同一指纹：活跃锁唯一索引冲突。回滚后按幂等语义返回原活跃任务。
            db.rollback()
            active_task = TicketAiDao.get_active_task_by_request_fingerprint(db, request_fingerprint)
            if active_task:
                logger.info(
                    f"工单 AI 分析并发提交命中活跃锁，复用原任务: request_fingerprint={request_fingerprint}, "
                    f"task_id={active_task.task_id}"
                )
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )
            raise
        except Exception:
            db.rollback()
            raise

    @classmethod
    def retry_analysis_task_services(
        cls,
        db: Session,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        重新提交指定任务ID的 AI 分析任务。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param task_id: 任务ID
        :param current_user: 当前登录用户
        :return: 重试结果
        """
        task = TicketAiDao.get_task_by_id(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        if task.status == TicketAiAnalysisStatus.PENDING_RECOVERY.value:
            # 恢复等待中的任务不允许重试：补交结果随时可能到达并自动写回，
            # 重新派发会与客户端仍在执行的 Worker 冲突；需要立即重跑请先取消。
            return CrudResponseModel(
                is_success=False,
                message="任务正在等待 Agent 补交结果自动恢复，请稍候；如需立即重新执行请先取消任务",
                result=CamelCaseUtil.transform_result(task),
            )
        if task.status == TicketAiAnalysisStatus.SUCCESS.value and task.analysis_result:
            cls._record_reuse_event(
                db,
                ticket=ticket,
                reused_task=task,
                request_fingerprint=str(getattr(task, "request_fingerprint", "") or ""),
                current_user=current_user,
            )
            return CrudResponseModel(
                is_success=True,
                message="AI分析任务已完成，直接返回历史结果",
                result=CamelCaseUtil.transform_result(task),
                outcome="reused",
            )
        request_fingerprint = str(getattr(task, "request_fingerprint", "") or "").strip()
        if request_fingerprint:
            successful_task = TicketAiDao.get_successful_task_by_request_fingerprint(db, request_fingerprint)
            if successful_task and successful_task.task_id != task.task_id:
                logger.info(
                    f"工单 AI 分析重试命中成功指纹，复用历史结果: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={successful_task.task_id}"
                )
                cls._record_reuse_event(
                    db,
                    ticket=ticket,
                    reused_task=successful_task,
                    request_fingerprint=request_fingerprint,
                    current_user=current_user,
                )
                return CrudResponseModel(
                    is_success=True,
                    message="AI分析请求已命中，直接返回历史成功结果",
                    result=CamelCaseUtil.transform_result(successful_task),
                    outcome="reused",
                )
            active_task = TicketAiDao.get_active_task_by_request_fingerprint(db, request_fingerprint)
            if active_task and active_task.task_id != task.task_id:
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )
        with cls._executor_lock:
            if task_id in cls._active_task_ids:
                return CrudResponseModel(is_success=False, message="当前AI分析任务正在执行中，请稍后重试")
        now = datetime.now()
        update_data: dict[str, Any] = {
            "update_by": cls._user_name(current_user),
            "update_time": now,
        }
        new_audit_execution_id: int | None = None
        if task.status in (TicketAiAnalysisStatus.FAILED.value, TicketAiAnalysisStatus.CANCELED.value):
            # 重试=一次新的真实调用尝试：新建独立审计记录并关联到任务，
            # 原审计记录保持终态不可变，历次尝试的 token 与失败原因各自可追溯。
            prior_audit_id = getattr(task, "audit_execution_id", None)
            prior_attempt_no = cls._resolve_task_attempt_no(task)
            new_audit_execution = AiTaskExecutionDao.add_ai_task_execution_dao(
                db,
                cls._build_execution_payload(
                    task_type="ticket_ai_analysis",
                    task_name="工单AI分析",
                    source_type="ticket",
                    source_id=task.ticket_id,
                    # 来源引用与首次创建保持同一口径：优先业务工单号，工单号缺失时才回退系统ID，
                    # 避免重试审计的来源引用从 INC 编号变成纯数字 ticket_id。
                    source_ref=str(getattr(ticket, "ticket_no", "") or task.ticket_id),
                    provider_code=cls._resolve_task_provider_code(task),
                    model_name=cls._resolve_task_model_name(task),
                    request_payload={
                        "task_id": task.task_id,
                        "ticket_id": task.ticket_id,
                        "version_id": task.version_id,
                        "mapping_id": task.mapping_id,
                        "request_fingerprint": request_fingerprint or None,
                        "attempt_of_task_id": task.task_id,
                        "attempt_no": prior_attempt_no + 1,
                        "attempt_source": "retry",
                        "prior_audit_execution_id": prior_audit_id,
                    },
                    status="pending",
                    created_by_id=cls._user_id(current_user),
                    created_by_name=cls._user_name(current_user),
                ),
            )
            new_audit_execution_id = int(new_audit_execution.execution_id)
            update_data.update(
                {
                    "status": TicketAiAnalysisStatus.CREATED.value,
                    "status_desc": "待重试",
                    "error_message": None,
                    "started_at": None,
                    "finished_at": None,
                    "success_fingerprint": None,
                    "audit_execution_id": new_audit_execution_id,
                }
            )
        try:
            if (
                update_data.get("status") == TicketAiAnalysisStatus.CREATED.value
                and getattr(task, "parent_task_id", None)
            ):
                # 显式重试才允许重开失败父任务；与子任务重置同事务提交，先锁父再写子。
                TicketAiSliceService.reopen_parent_for_retry(db, int(task.parent_task_id))
            if update_data:
                TicketAiDao.update_task(db, task_id, update_data)
            TicketDao.add_event_sync(
                db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.ANALYSIS.value,
                    operator_id=cls._user_id(current_user),
                    operator_name=cls._user_name(current_user),
                    content="重试AI分析任务",
                    event_data={
                        "task_id": task.task_id,
                        "origin_status": task.status,
                        "version_id": task.version_id,
                        "repo_url": task.repo_url,
                        "branch_name": task.branch_name,
                    },
                    create_time=now,
                ),
            )
            db.commit()
            cls.queue_task(task_id)
            return CrudResponseModel(
                is_success=True,
                message="AI分析任务已重新提交",
                result=CamelCaseUtil.transform_result(TicketAiDao.get_task_by_id(db, task_id) or task),
                outcome="retried",
            )
        except Exception:
            db.rollback()
            raise

    @classmethod
    def cancel_analysis_task_services(
        cls,
        db: Session,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        协作式取消指定 AI 分析任务。

        只允许取消 created/running/pending_recovery 任务（终态任务无需取消，直接返回当前状态）。
        数据库状态先落为 canceled 并写审计与工单事件；执行中的任务再向 Agent
        发送取消通知，Agent 在 Worker 前后检查点感知后放弃继续执行/回传。
        Worker 若已完成，迟到结果由"回传后重读状态"逻辑丢弃写回（不覆盖取消态）。
        恢复等待中的任务取消后同样进入终态，后续补交的迟到结果不再写回。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param task_id: 任务ID
        :param current_user: 当前登录用户
        :return: 取消结果
        """
        task = TicketAiDao.get_task_by_id(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        if task.status not in (
            TicketAiAnalysisStatus.CREATED.value,
            TicketAiAnalysisStatus.RUNNING.value,
            TicketAiAnalysisStatus.PENDING_RECOVERY.value,
        ):
            return CrudResponseModel(
                is_success=True,
                message="任务已结束，无需取消",
                result=CamelCaseUtil.transform_result(task),
            )
        origin_status = task.status
        now = datetime.now()
        notify_agent_code = str((task.analysis_context or {}).get("selectedAgentCode") or "").strip() if isinstance(
            task.analysis_context, dict
        ) else ""
        if not notify_agent_code:
            notify_agent_code = cls._resolve_agent_code(db, None)
        cls._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.CANCELED.value,
            status_desc="用户取消",
            error_message=f"任务由 {cls._user_name(current_user)} 手动取消",
            finished_at=now,
            command_line=task.command_line or "",
        )
        audit_execution_id = getattr(task, "audit_execution_id", None)
        cls._update_execution_record(
            db,
            audit_execution_id,
            status="canceled",
            error_message=f"任务由 {cls._user_name(current_user)} 手动取消",
        )
        TicketDao.add_event_sync(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.ANALYSIS.value,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="取消AI分析任务",
                event_data={
                    "task_id": task.task_id,
                    "origin_status": task.status,
                    "version_id": task.version_id,
                },
                create_time=now,
            ),
        )
        # 取消结果写入消息流：AI分析记录无论成败/取消都完整展示（写入失败不影响取消主流程）
        cls._write_terminal_ai_message(
            db,
            task=task,
            ticket_id=ticket_id,
            task_status=TicketAiAnalysisStatus.CANCELED.value,
            content=f"AI 分析已取消（任务由 {cls._user_name(current_user)} 手动取消）",
        )
        db.commit()
        logger.info(
            f"工单 AI 分析任务已取消: task_id={task_id}, ticket_id={ticket_id}, operator={cls._user_name(current_user)}"
        )
        # 取消结果提交后，主任务级联和子任务聚合统一走已持久化终态。
        canceled_task = TicketAiDao.get_task_by_id(db, task_id)
        if canceled_task is not None:
            TicketAiSliceService.finalize_task_terminal(db, canceled_task, queue_task=cls.queue_task_after_active)
        # 执行中的任务向 Agent 发送取消通知（协作式：Agent 尽力停止 Worker，
        # 通知失败不影响取消结果，Worker 迟到结果会被服务端丢弃写回）。
        if origin_status == TicketAiAnalysisStatus.RUNNING.value and notify_agent_code:
            cls._notify_agent_task_canceled(notify_agent_code, task_id)
        return CrudResponseModel(
            is_success=True,
            message="AI分析任务已取消",
            result=CamelCaseUtil.transform_result(TicketAiDao.get_task_by_id(db, task_id) or task),
        )

    @staticmethod
    def _notify_agent_task_canceled(agent_code: str, task_id: int) -> None:
        """
        向 Agent 发送任务取消通知（fire-and-forget，不等待响应）。

        同步入口，双形态兼容：有运行中的事件循环时调度后台任务发送（异步取消
        链路），无循环时用临时循环同步发送（后台线程域）。直接经 WebSocket 发送
        request_chunk 消息，不走通用 send_message 的 Future 等待通道——取消通知
        无需响应，Agent 收到后注册取消标记即可。
        Agent 离线或发送失败时仅告警：取消已在服务端生效，Worker 迟到结果
        会被"回传后重读状态"逻辑丢弃。
        :param agent_code: Agent 编码
        :param task_id: 任务ID
        :return: 无
        """
        try:
            from module_hrm.utils.util import compress_dict_to_str
            from module_qtr.service.agent_service import CHUNK_SIZE, agents

            websocket = agents.get(agent_code)
            if websocket is None:
                logger.warning(f"Agent 不在线，跳过取消通知: task_id={task_id}, agent={agent_code}")
                return
            message = {
                "requestType": "cancel_task",
                "command": "cancel_ticket_ai_analysis",
                "taskId": task_id,
            }
            compress_data = compress_dict_to_str(message)
            request_chunks = [compress_data[i:i + CHUNK_SIZE] for i in range(0, len(compress_data), CHUNK_SIZE)]
            total = len(request_chunks) or 1
            cancel_request_id = f"cancel-{task_id}"
            chunks_payload = [
                {
                    "type": "request_chunk",
                    "index": idx,
                    "total": total,
                    "request_id": cancel_request_id,
                    "data": chunk,
                    "finished": (idx == total - 1),
                    "binary": False,
                    "meta": {},
                }
                for idx, chunk in enumerate(request_chunks)
            ]

            async def _send() -> None:
                for chunk_message in chunks_payload:
                    await websocket.send_text(json.dumps(chunk_message))

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                # 已在事件循环内（异步取消链路）：调度后台任务发送，不阻塞当前请求。
                # 禁止用 asyncio.run——运行中的循环上它必抛 RuntimeError，导致通知静默失败。
                loop.create_task(_send())
            else:
                # 无运行中的事件循环（同步域/后台线程）：临时循环内完成发送。
                asyncio.run(_send())
            logger.info(f"任务取消通知已发送到 Agent: task_id={task_id}, agent={agent_code}")
        except Exception as exc:
            logger.warning(
                f"发送任务取消通知失败（取消已在服务端生效）: task_id={task_id}, agent={agent_code}, error={exc}"
            )

    @classmethod
    def _mark_repo_default_if_needed(
        cls, db: Session, mapping: TicketAiRepoMapping, exclude_mapping_id: int | None = None
    ) -> None:
        """
        若映射被设置为默认，则清理同项目下其他默认项。
        :param db: 数据库会话
        :param mapping: 仓库映射对象
        :return: 无
        """
        if not mapping.is_default:
            return
        filters = [
            TicketAiRepoMapping.project_id == mapping.project_id,
            TicketAiRepoMapping.is_default.is_(True),
        ]
        if exclude_mapping_id:
            filters.append(TicketAiRepoMapping.mapping_id != exclude_mapping_id)
        db.query(TicketAiRepoMapping).filter(*filters).update(
            {"is_default": False, "update_time": datetime.now()}, synchronize_session=False
        )

    @classmethod
    async def _mark_repo_default_if_needed_async(
        cls, db: AsyncSession, mapping: TicketAiRepoMapping, exclude_mapping_id: int | None = None
    ) -> None:
        """
        若映射被设置为默认，则清理同项目下其他默认项（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param mapping: 仓库映射对象
        :param exclude_mapping_id: 需要排除的映射ID
        :return: 无
        """
        if not mapping.is_default:
            return
        filters = [
            TicketAiRepoMapping.project_id == mapping.project_id,
            TicketAiRepoMapping.is_default.is_(True),
        ]
        if exclude_mapping_id:
            filters.append(TicketAiRepoMapping.mapping_id != exclude_mapping_id)
        # Core update：仅清默认标记，不触发 ORM 级联加载。
        await db.execute(
            update(TicketAiRepoMapping)
            .where(*filters)
            .values(is_default=False, update_time=datetime.now())
        )

    @classmethod
    def list_repo_mapping_services(cls, db: Session, query: TicketAiRepoMappingQueryModel):
        """
        查询工单 AI 仓库映射列表。
        :param db: 数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        mapping_query = TicketAiDao.build_repo_mapping_query(db, query)

        def decorate(rows: list[TicketAiRepoMapping]) -> list[TicketAiRepoMappingResponseModel]:
            version_ids = {row.version_id for row in rows if row.version_id}
            version_map = (
                {
                    version.version_id: version
                    for version in db.query(TicketVersion).filter(TicketVersion.version_id.in_(version_ids)).all()
                }
                if version_ids
                else {}
            )
            items = [TicketAiRepoMappingListItem(mapping=row, version=version_map.get(row.version_id)) for row in rows]
            return [
                TicketAiRepoMappingResponseModel(
                    mapping_id=item.mapping.mapping_id,
                    project_id=item.mapping.project_id,
                    project_name=item.mapping.project_name,
                    version_id=item.mapping.version_id,
                    repo_url=item.mapping.repo_url,
                    branch_name=item.mapping.branch_name,
                    local_repo_path=item.mapping.local_repo_path,
                    workspace_root=item.mapping.workspace_root,
                    worker_command=item.mapping.worker_command,
                    is_default=item.mapping.is_default,
                    enabled=item.mapping.enabled,
                    remark=item.mapping.remark,
                    extra_data=item.mapping.extra_data,
                    create_by=item.mapping.create_by,
                    update_by=item.mapping.update_by,
                    create_time=item.mapping.create_time,
                    update_time=item.mapping.update_time,
                    version_name=item.version.version_name if item.version else "",
                    version_key=item.version.version_key if item.version else "",
                )
                for item in items
            ]

        if query.is_page:
            total = mapping_query.count()
            rows = mapping_query.offset((query.page_num - 1) * query.page_size).limit(query.page_size).all()
            return PageResponseModel(
                rows=decorate(rows),
                page_num=query.page_num,
                page_size=query.page_size,
                total=total,
                has_next=total > query.page_num * query.page_size,
            )
        return decorate(mapping_query.all())


    @classmethod
    def delete_repo_mapping_services(cls, db: Session, mapping_id: int) -> CrudResponseModel:
        """
        删除仓库映射。
        :param db: 数据库会话
        :param mapping_id: 映射ID
        :return: 删除结果
        """
        mapping = TicketAiDao.get_repo_mapping_by_id(db, mapping_id)
        if not mapping:
            return CrudResponseModel(is_success=False, message="仓库映射不存在")
        try:
            TicketAiDao.delete_repo_mapping(db, mapping_id)
            db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception:
            db.rollback()
            raise

    @classmethod
    def get_task_list_services(cls, db: Session, ticket_id: int, query: TicketAiAnalysisTaskQueryModel):
        """
        查询工单 AI 分析任务列表。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param query: 查询参数
        :return: 分页结果或列表
        """
        result = TicketAiDao.list_ticket_tasks(db, ticket_id, query)
        if query.is_page:
            result.rows = cls._attach_task_version_labels(
                db, [CamelCaseUtil.transform_result(row) for row in result.rows]
            )
            return result
        return cls._attach_task_version_labels(db, [CamelCaseUtil.transform_result(row) for row in result])

    @staticmethod
    async def _attach_task_version_labels(db, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """按任务版本中心ID补充展示字段，不将版本文本写回任务表（异步主方法）。"""
        version_ids = {int(item["versionId"]) for item in items if item.get("versionId")}
        if version_ids:
            rows = (
                (await db.execute(select(TicketVersion).where(TicketVersion.version_id.in_(version_ids))))
                .scalars()
                .all()
            )
            version_map = {version.version_id: version for version in rows}
        else:
            version_map = {}
        for item in items:
            version_id = int(item["versionId"]) if item.get("versionId") else None
            version = version_map.get(version_id)
            for field_name in (
                "taskId",
                "ticketId",
                "projectId",
                "mappingId",
                "auditExecutionId",
                "sourceLogPullRecordId",
                "submittedById",
            ):
                if item.get(field_name) not in (None, ""):
                    item[field_name] = str(item[field_name])
            version = version_map.get(version_id)
            if version_id:
                item["versionId"] = str(version_id)
            item["versionKey"] = version.version_key if version else ""
            item["versionName"] = version.version_name if version else ""
        return items

    @staticmethod
    def _attach_task_version_labels_sync(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        version_ids = {int(item["versionId"]) for item in items if item.get("versionId")}
        version_map = (
            {
                version.version_id: version
                for version in db.query(TicketVersion).filter(TicketVersion.version_id.in_(version_ids)).all()
            }
            if version_ids
            else {}
        )
        for item in items:
            version_id = int(item["versionId"]) if item.get("versionId") else None
            version = version_map.get(version_id)
            for field_name in (
                "taskId",
                "ticketId",
                "projectId",
                "mappingId",
                "auditExecutionId",
                "sourceLogPullRecordId",
                "submittedById",
            ):
                if item.get(field_name) not in (None, ""):
                    item[field_name] = str(item[field_name])
            version = version_map.get(version_id)
            if version_id:
                item["versionId"] = str(version_id)
            item["versionKey"] = version.version_key if version else ""
            item["versionName"] = version.version_name if version else ""
        return items

    @classmethod
    async def get_latest_summary_map(cls, db, ticket_ids: list[int]) -> dict[int, dict[str, Any]]:
        """
        查询多个工单的最新 AI 分析摘要（异步主方法）。
        :param db: 数据库会话
        :param ticket_ids: 工单ID列表
        :return: 以工单ID为键的摘要映射
        """
        latest_map = await TicketAiDao.list_latest_tasks_by_ticket_ids(db, ticket_ids)
        summary_map = {ticket_id: cls._serialize_task_summary(task) for ticket_id, task in latest_map.items()}
        await cls._attach_task_version_labels(db, list(summary_map.values()))
        return summary_map

    @classmethod
    def get_latest_summary_map_sync(cls, db: Session, ticket_ids: list[int]) -> dict[int, dict[str, Any]]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        latest_map = TicketAiDao.list_latest_tasks_by_ticket_ids_sync(db, ticket_ids)
        summary_map = {ticket_id: cls._serialize_task_summary(task) for ticket_id, task in latest_map.items()}
        cls._attach_task_version_labels_sync(db, list(summary_map.values()))
        return summary_map

    @classmethod
    async def get_latest_summary(cls, db, ticket_id: int) -> dict[str, Any] | None:
        """
        查询单个工单的最新 AI 分析摘要（异步主方法）。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :return: 摘要信息
        """
        task = await TicketAiDao.get_latest_task_by_ticket_id(db, ticket_id)
        if not task:
            return None
        return (await cls._attach_task_version_labels(db, [cls._serialize_task_summary(task)]))[0]

    @classmethod
    def get_latest_summary_sync(cls, db: Session, ticket_id: int) -> dict[str, Any] | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        task = TicketAiDao.get_latest_task_by_ticket_id_sync(db, ticket_id)
        if not task:
            return None
        return cls._attach_task_version_labels_sync(db, [cls._serialize_task_summary(task)])[0]

    @classmethod
    def _serialize_task_summary(cls, task: TicketAiAnalysisTask) -> dict[str, Any]:
        """
        将分析任务转换为摘要字典。

        大字段（promptText/rawOutput/analysisContext）由 DAO 层 defer 延迟加载，
        这里只序列化已加载的列，未加载的列显式置 None。既避免摘要场景把大文本
        拉进内存，也避免在异步链路（AsyncSession/aiomysql）下访问延迟列触发
        同步懒加载抛 MissingGreenlet（批9 结论）。

        :param task: 任务对象（大列为延迟加载）
        :return: 不包含大字段内容的摘要字典
        """
        # 跳过未加载列：getattr 触发懒加载是同步 IO，异步会话中直接抛 MissingGreenlet。
        unloaded = sqlalchemy_inspect(task).unloaded
        item = CamelCaseUtil.transform_result(
            {c.name: getattr(task, c.name) for c in task.__table__.columns if c.name not in unloaded}
        )
        result_payload = item.get("analysisResult") if isinstance(item, dict) else None
        if not isinstance(result_payload, dict):
            result_payload = {}
        # analysis_result 入库键为 snake_case（_normalize_analysis_result 写入），
        # 兼容驼峰键仅防止历史上存在异常写入；取值顺序 snake_case 优先。
        item["analysisSummary"] = result_payload.get("analysis_summary") or result_payload.get("analysisSummary")
        item["rootCause"] = result_payload.get("root_cause") or result_payload.get("rootCause")
        item["fixSuggestion"] = result_payload.get("fix_suggestion") or result_payload.get("fixSuggestion")
        return item

    @classmethod
    def queue_task(cls, task_id: int) -> None:
        """
        将 AI 分析任务放入后台线程池执行。
        :param task_id: 任务ID
        :return: 无
        """
        with cls._executor_lock:
            if task_id in cls._active_task_ids:
                return
            cls._active_task_ids.add(task_id)
        cls._executor.submit(cls._run_task, task_id)

    @classmethod
    def queue_task_after_active(cls, task_id: int) -> None:
        """请求当前执行线程退出并释放 active 标记后再排队，供同任务 fallback 使用。"""
        with cls._executor_lock:
            if task_id in cls._active_task_ids:
                cls._deferred_task_ids.add(task_id)
                return
        cls.queue_task(task_id)

    @classmethod
    def resume_pending_tasks(cls) -> None:
        """
        服务启动后清理待执行和运行中的 AI 任务。

        恢复前先按任务上次的 Agent request_id 查询 Redis 结果缓存：
        Agent 在服务重启期间执行完成并通过补交机制回传了结果时，
        任务不标记失败，改为重新排队走正常执行流程——执行开头命中缓存
        结果直接补写回，任务最终成功，token 如实入库。
        注意：pending_recovery（连接中断恢复等待）任务不在此处理——
        其恢复期限由恢复扫描任务（TicketAiRecoveryService）负责判定，
        启动时保持等待状态，Agent 重连补交后由扫描任务自动写回。
        :return: 无
        """
        with SessionLocal() as db:
            tasks = TicketAiDao.list_recoverable_tasks(db, list(cls.ACTIVE_STATUSES))
            now = datetime.now()
            recoverable_request_ids: dict[int, str] = {}
            for task in tasks:
                # 审计 payload 中的 requestId 是上次真实派发的调用标识；
                # 有缓存结果说明 Agent 已完成，可重新排队恢复。
                request_id = cls._resolve_task_last_request_id(task)
                if request_id and cls._peek_agent_result_cache(request_id):
                    recoverable_request_ids[task.task_id] = request_id
                    logger.info(
                        f"AI分析任务[{task.task_id}] 检测到迟到结果缓存，重新排队恢复写回: request_id={request_id}"
                    )
                    continue
                interrupted_message = "服务重启前任务未完成，已清理为失败"
                cls._mark_task_status(
                    db,
                    task.task_id,
                    status=TicketAiAnalysisStatus.FAILED.value,
                    status_desc="服务重启前任务未完成，已清理为失败",
                    error_code="AI_TASK_INTERRUPTED",
                    error_message=interrupted_message,
                    finished_at=now,
                )
                cls._update_execution_record(
                    db,
                    getattr(task, "audit_execution_id", None),
                    status="failed",
                    error_code="AI_TASK_INTERRUPTED",
                    error_message=interrupted_message,
                )
            if tasks:
                db.commit()
            # 提交后再入队，避免未提交状态被执行线程提前读取。
            for task_id in recoverable_request_ids:
                cls.queue_task(task_id)

    @classmethod
    def _resolve_task_last_request_id(cls, task: TicketAiAnalysisTask) -> str | None:
        """
        从任务审计记录的请求载荷中解析上次派发的 Agent request_id。
        :param task: AI 分析任务
        :return: request_id，无法解析时返回 None
        """
        audit_execution_id = getattr(task, "audit_execution_id", None)
        if not audit_execution_id:
            return None
        try:
            with SessionLocal() as audit_db:
                execution = AiTaskExecutionDao.get_ai_task_execution_by_id(audit_db, int(audit_execution_id))
                payload = getattr(execution, "request_payload", None) if execution else None
                if isinstance(payload, str):
                    payload = cls._loads(payload, {})
                if isinstance(payload, dict):
                    return str(payload.get("requestId") or "").strip() or None
        except Exception as exc:
            logger.warning(f"解析任务上次 request_id 失败: task_id={task.task_id}, error={exc}")
        return None

    @classmethod
    def _peek_agent_result_cache(cls, request_id: str) -> bool:
        """
        检查 Redis 结果缓存中是否存在指定请求的迟到结果（只查询不消费）。

        同步上下文驱动短生命周期异步查询，兼容两种调用环境：
        - 后台线程（无运行中事件循环）：直接 asyncio.run；
        - 事件循环内（如 FastAPI lifespan 启动恢复）：asyncio.run 会抛
          "cannot be called from a running event loop"，改用独立线程 +
          run_coroutine_threadsafe 串行等待结果。
        缓存后端可能是 redis 或 memory，统一走 RedisUtil 创建。
        :param request_id: Agent 请求ID
        :return: 是否存在缓存结果
        """
        try:
            import asyncio
            import concurrent.futures

            from config.get_redis import RedisUtil

            async def _exists() -> bool:
                redis = await RedisUtil.create_redis_pool()
                try:
                    return bool(await redis.get(AgentDispatchService._result_key(request_id)))
                finally:
                    await redis.close()

            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(_exists())

            # 事件循环已运行：借独立线程驱动协程，避免在循环内嵌套 asyncio.run。
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                return executor.submit(lambda: asyncio.run(_exists())).result(timeout=10)
        except Exception as exc:
            logger.warning(f"查询迟到结果缓存失败，按无缓存处理: request_id={request_id}, error={exc}")
            return False

    @classmethod
    def _inspect_agent_result_cache(cls, task_id: int, task: TicketAiAnalysisTask) -> tuple[bool, bool]:
        """
        检查 Redis 结果缓存迟到结果的三态探测：是否为成功信封、是否存在任何缓存。

        背景（2026-12-07 任务 2079748338658304 恢复死循环）：恢复扫描此前用
        _peek_agent_result_cache 只判断缓存 key 是否存在——Agent 补交的失败信封
        （事件发送异常污染整个响应为 AI_AGENT_EXECUTION_ERROR）同样存在缓存，
        扫描据此反复重新排队，而执行入口 _load_recovered_agent_response 只接受
        成功信封，任务仍处 pending_recovery 被"继续等待"拦下，恢复扫描在期限
        检查之前提前 return，导致死循环到缓存 TTL 结束。
        本方法区分"成功信封（可写回）"与"存在缓存但非成功（不可写回）"，
        供恢复扫描决策：只有成功信封才重新排队，非成功缓存落入恢复期限检查
        自然超期置败，消除空转循环。

        :param task_id: 任务ID（日志用）
        :param task: AI 分析任务
        :return: (是否存在成功信封, 是否存在任何缓存)
        """
        request_id = cls._resolve_task_last_request_id(task)
        if not request_id:
            return False, False
        try:
            import asyncio

            from config.get_redis import RedisUtil

            async def _load() -> str | None:
                redis = await RedisUtil.create_redis_pool()
                try:
                    return await redis.get(AgentDispatchService._result_key(request_id))
                finally:
                    await redis.close()

            cached_raw = asyncio.run(_load())
            if not cached_raw:
                return False, False
            cached_response = HandleResponse.validate_transport_payload(cached_raw)
            response_object = getattr(cached_response, "response", None)
            is_success = getattr(cached_response, "status_code", 500) == 200 and bool(
                getattr(response_object, "success", True)
            )
            if not is_success:
                logger.info(
                    f"AI分析任务[{task_id}] 迟到结果缓存为非成功信封（Agent 补交的失败契约），"
                    f"不重新排队，交由恢复期限判定: request_id={request_id}"
                )
            return is_success, True
        except Exception as exc:
            logger.warning(f"检查迟到结果缓存状态失败，按无缓存处理: task_id={task_id}, error={exc}")
            return False, False

    @classmethod
    def _acquire_server_concurrency_gate(cls, task_id: int) -> int:
        """
        按配置读取服务端总并发上限并阻塞等待并发槽位。

        实现说明：
        - 阻塞发生在线程池工作线程中（_run_task 调用），不占用事件循环；
        - 配置键 CONFIG_SERVER_MAX_CONCURRENT_TASKS 每次任务开始时实时读取（DB 直查），
          保存配置后对新提交的任务立即生效，已在执行中的任务不受影响；
        - 配置值变化时在锁内重建信号量：旧信号量上等待/持有的任务按旧上限走完，
          新任务按新上限排队。
        :param task_id: 任务ID（仅日志用）
        :return: 本次生效的并发上限值（日志与排查用）
        """
        limit = cls.DEFAULT_SERVER_MAX_CONCURRENT_TASKS
        try:
            with SessionLocal() as db:
                limit = max(
                    cls._get_config_int(
                        db, cls.CONFIG_SERVER_MAX_CONCURRENT_TASKS, cls.DEFAULT_SERVER_MAX_CONCURRENT_TASKS
                    ),
                    1,
                )
        except Exception as exc:
            logger.warning(
                f"AI分析任务[{task_id}] 读取服务端总并发配置失败，使用默认值 "
                f"{cls.DEFAULT_SERVER_MAX_CONCURRENT_TASKS}: {exc}"
            )
        with cls._gate_lock:
            if cls._gate_limit != limit or cls._gate_semaphore is None:
                cls._gate_semaphore = threading.BoundedSemaphore(limit)
                cls._gate_limit = limit
                logger.info(f"AI分析服务端总并发上限生效: limit={limit}")
        logger.info(f"AI分析任务[{task_id}] 等待服务端并发槽位: limit={limit}")
        cls._gate_semaphore.acquire()
        with cls._gate_lock:
            cls._gate_active += 1
            active = cls._gate_active
        logger.info(f"AI分析任务[{task_id}] 已获得服务端并发槽位: active={active}, limit={limit}")
        return limit

    @classmethod
    def _release_server_concurrency_gate(cls) -> None:
        """释放服务端并发槽位（与 _acquire_server_concurrency_gate 成对调用）。"""
        with cls._gate_lock:
            cls._gate_active = max(cls._gate_active - 1, 0)
            active = cls._gate_active
        try:
            if cls._gate_semaphore is not None:
                cls._gate_semaphore.release()
        except ValueError:
            # 配置缩容重建信号量后，旧信号量上的释放可能越过计数边界，忽略即可
            pass
        logger.info(f"AI分析任务服务端并发槽位已释放: active={active}")

    @classmethod
    def _run_task(cls, task_id: int) -> None:
        """
        在线程池中执行单条 AI 分析任务。
        :param task_id: 任务ID
        :return: 无
        """
        observation = get_task_memory_observer().start(
            {
                "task_id": task_id,
                "task_key": "ticket_ai_analysis",
                "task_family": "ticket_ai_analysis",
                "queue_name": "ticket-ai-analysis",
                "owner_type": "ticket",
                "trigger_type": "background",
            }
        )
        status = "success"
        gate_acquired = False
        try:
            # 服务端总并发门控：超出上限的任务在此排队等待（线程级阻塞，不影响事件循环）
            cls._acquire_server_concurrency_gate(task_id)
            gate_acquired = True
            with SessionLocal() as db:
                cls._log_task_step(task_id, "RUN", "开始执行 AI 分析任务")
                try:
                    cls._process_task(db, task_id)
                finally:
                    # 包括契约组装等派发前异常；按数据库真实终态补做层级聚合。
                    db.rollback()
                    terminal_task = TicketAiDao.get_task_by_id(db, task_id)
                    if terminal_task is not None:
                        TicketAiSliceService.finalize_task_terminal(
                            db, terminal_task, queue_task=cls.queue_task_after_active
                        )
        except Exception as exc:
            status = "failed"
            logger.exception(f"AI分析任务[{task_id}] 线程执行异常: {exc}")
            try:
                with SessionLocal() as db:
                    task = TicketAiDao.get_task_by_id(db, task_id)
                    if task and task.status in cls.ACTIVE_STATUSES:
                        failure_message = f"AI分析后台执行异常: {exc}"
                        cls._mark_task_status(
                            db,
                            task_id,
                            status=TicketAiAnalysisStatus.FAILED.value,
                            status_desc="分析失败",
                            error_code="AI_ANALYSIS_THREAD_ERROR",
                            error_message=failure_message,
                            finished_at=datetime.now(),
                            command_line=task.command_line or "",
                        )
                        cls._update_execution_record(
                            db,
                            getattr(task, "audit_execution_id", None),
                            status="failed",
                            error_code="AI_ANALYSIS_THREAD_ERROR",
                            error_message=failure_message,
                        )
                        db.commit()
                        terminal_task = TicketAiDao.get_task_by_id(db, task_id)
                        if terminal_task is not None:
                            TicketAiSliceService.finalize_task_terminal(
                                db, terminal_task, queue_task=cls.queue_task_after_active
                            )
            except Exception as finalize_exc:
                logger.exception(f"AI分析任务[{task_id}] 线程异常收尾失败: {finalize_exc}")
        finally:
            if gate_acquired:
                cls._release_server_concurrency_gate()
            with cls._executor_lock:
                cls._active_task_ids.discard(task_id)
                should_requeue = task_id in cls._deferred_task_ids
                cls._deferred_task_ids.discard(task_id)
            get_task_memory_observer().finish(
                {
                    "task_id": task_id,
                    "task_key": "ticket_ai_analysis",
                    "task_family": "ticket_ai_analysis",
                    "queue_name": "ticket-ai-analysis",
                    "owner_type": "ticket",
                    "trigger_type": "background",
                },
                observation,
                status,
            )
            if should_requeue:
                cls.queue_task(task_id)

    @classmethod
    def _enter_pending_recovery(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        *,
        agent_code: str,
        timeout_sec: int,
        audit_execution_id: int | None,
    ) -> None:
        """
        Agent 连接中途断开时把任务置为 pending_recovery（连接中断，等待补交结果）。

        该状态为非终态：不发送失败通知（网络闪断不是真实失败）；恢复期限写入任务
        上下文 pendingRecoveryDeadline，恢复扫描任务按该期限决定自动写回或置败。
        Agent 侧 Worker 在后台线程继续执行，完成后结果经待补交机制回传并写入
        Redis 结果缓存，由恢复扫描任务重新排队走迟到结果写回（不重复消耗 token）。
        :param db: 数据库会话
        :param task: AI 分析任务
        :param agent_code: Agent 编码
        :param timeout_sec: 本次任务超时时间（秒）
        :param audit_execution_id: 审计执行记录ID
        :return: 无
        """
        task_id = task.task_id
        recovery_deadline = datetime.now() + timedelta(
            seconds=max(int(timeout_sec or cls.DEFAULT_WORKER_TIMEOUT), 60) + cls.PENDING_RECOVERY_EXTRA_SECONDS
        )
        context = dict(task.analysis_context) if isinstance(task.analysis_context, dict) else {}
        context["pendingRecoveryDeadline"] = recovery_deadline.isoformat(timespec="seconds")
        cls._log_task_step(
            task_id,
            "STATUS",
            "Agent 连接中断，任务进入恢复等待",
            agent_code=agent_code,
            recovery_deadline=context["pendingRecoveryDeadline"],
        )
        cls._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.PENDING_RECOVERY.value,
            status_desc="连接中断，等待Agent补交结果",
            error_code="AI_AGENT_CONNECTION_LOST",
            error_message="Agent 连接中断，等待 Agent 重连补交结果后自动恢复",
            command_line=f"agent:{agent_code}",
        )
        TicketAiDao.update_task(db, task_id, {"analysis_context": context})
        cls._update_execution_record(
            db,
            audit_execution_id,
            status="running",
            error_message="Agent 连接中断，等待补交结果恢复",
        )
        db.commit()
        logger.info(
            f"AI分析任务[{task_id}] Agent 连接中断，进入恢复等待 | "
            f"agent_code={agent_code}, recovery_deadline={context['pendingRecoveryDeadline']}"
        )

    @classmethod
    def _load_recovered_agent_response(
        cls,
        task_id: int,
        task: TicketAiAnalysisTask,
    ) -> dict[str, Any] | None:
        """
        读取服务重启期间 Agent 补交的迟到结果。

        按审计 payload 中记录的上次 request_id 查询 Redis 结果缓存，
        仅接受传输成功且业务成功的响应，其余情况返回 None 交由正常执行流程处理。
        :param task_id: 任务ID
        :param task: AI 分析任务
        :return: 迟到的 Agent 响应 dict，无可用结果时返回 None
        """
        request_id = cls._resolve_task_last_request_id(task)
        if not request_id:
            return None
        try:
            import asyncio

            from config.get_redis import RedisUtil

            async def _load() -> str | None:
                redis = await RedisUtil.create_redis_pool()
                try:
                    return await redis.get(AgentDispatchService._result_key(request_id))
                finally:
                    await redis.close()

            cached_raw = asyncio.run(_load())
            if not cached_raw:
                return None
            cached_response = HandleResponse.validate_transport_payload(cached_raw)
            response_object = getattr(cached_response, "response", None)
            if getattr(cached_response, "status_code", 500) != 200 or not bool(
                getattr(response_object, "success", True)
            ):
                logger.warning(
                    f"AI分析任务[{task_id}] 迟到结果缓存不可用（非成功响应），按正常流程执行: "
                    f"request_id={request_id}"
                )
                return None
            if response_object is None:
                # 历史 bug 兜底：旧版孤儿补交路径曾把业务裸响应错当信封解析，
                # 业务字段被 Pydantic 静默丢弃后缓存实际存的是 response:null 的空壳
                # （生产"恢复的迟到结果无法解析（响应键: []）"根因）。
                # 这类脏缓存不含任何业务载荷，按无缓存处理交由正常流程执行，
                # 避免走到 _process_recovered_success 必然置败。
                logger.warning(
                    f"AI分析任务[{task_id}] 迟到结果缓存为空壳（response 缺失，"
                    f"疑为历史口径写入的脏数据），按无缓存处理: request_id={request_id}"
                )
                return None
            logger.info(
                f"AI分析任务[{task_id}] 命中迟到结果缓存，跳过重新调用直接写回: request_id={request_id}"
            )
            response_dump = (
                response_object
                if isinstance(response_object, dict)
                else (response_object.model_dump() if hasattr(response_object, "model_dump") else {})
            )
            return response_dump
        except Exception as exc:
            logger.warning(f"读取迟到结果缓存失败，按正常流程执行: task_id={task_id}, error={exc}")
            return None

    @classmethod
    def _process_recovered_success(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        ticket: Ticket,
        response_dump: dict[str, Any],
        audit_execution_id: int | None,
        slice_routed: bool = False,
    ) -> None:
        """
        使用迟到结果完成成功写回（消息、RCA、快照、任务与审计状态、token）。
        :param db: 数据库会话
        :param task: AI 分析任务
        :param ticket: 工单对象
        :param response_dump: 迟到的 Agent 响应字典
        :param audit_execution_id: 审计记录ID
        :return: 无
        """
        task_id = task.task_id
        cls._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.RUNNING.value,
            status_desc="恢复迟到结果，写回中",
        )
        # 迟到结果存在多种回传形态（取决于写入缓存时的序列化路径）：
        # A. AgentResponseWebUI.dump → extract() 返回"包裹层"（含 analysis_result 键，主链路同款）；
        # B. 生产审计 payload 形态 → extract() 返回"结果本体"（顶层就是 root_cause 等字段，
        #    INC00002105432/414 实测形态；此前对它再取 .analysis_result 恒为 None 导致必然置败）。
        # 统一策略：extract() 拿到候选后，若候选仍含 dict 形态的 analysis_result 键则再剥一层。
        response_payload = cls._extract_agent_response_result(response_dump)
        parsed_result = response_payload if response_payload else None
        if parsed_result is None and isinstance(response_dump, dict):
            # extract() 返回空时回退原始 dump 找包裹层（兼容旧版回传形态）。
            raw_analysis = response_dump.get("analysis_result") or response_dump.get("analysisResult")
            if isinstance(raw_analysis, dict) and raw_analysis:
                parsed_result = raw_analysis
        # 形态 A（包裹层）：剥掉 analysis_result 外壳取结果本体。
        if isinstance(parsed_result, dict) and isinstance(parsed_result.get("analysis_result"), dict):
            parsed_result = parsed_result["analysis_result"]
        elif isinstance(parsed_result, dict) and isinstance(parsed_result.get("analysisResult"), dict):
            parsed_result = parsed_result["analysisResult"]
        if isinstance(parsed_result, str):
            try:
                parsed_result = json.loads(parsed_result)
            except Exception:
                parsed_result = None
        if not isinstance(parsed_result, dict) or not parsed_result:
            # 缓存结果损坏时按中断失败处理，让用户重试真实执行。
            # 带上原始响应顶层键列表，便于排查形态错配类问题（无需再翻审计表）。
            payload_keys = (
                list(response_dump.keys()) if isinstance(response_dump, dict) else type(response_dump).__name__
            )
            failure_message = f"恢复的迟到结果无法解析（响应键: {payload_keys}），任务已标记失败，请重试"
            cls._log_task_step(task_id, "FAIL", failure_message)
            db.rollback()
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                status_desc="恢复迟到结果失败",
                error_code="AI_TASK_RECOVERED_RESULT_INVALID",
                error_message=failure_message,
                finished_at=datetime.now(),
            )
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="failed",
                error_code="AI_TASK_RECOVERED_RESULT_INVALID",
                error_message=failure_message,
            )
            db.commit()
            return
        # ---- 拆分链路恢复分流（补交恢复也要按角色轻量终态）----
        # 规划轮/取证子任务/汇总任务的产物不是标准 result schema，不能走下方
        # _persist_success_result 标准写回（会把 manifest 概要/ findings 当最终结论
        # 覆盖主任务，前端表现为"成功但无分析结果"）。三种角色镜像主链路早期分流：
        # planning → handle_planning_result（拆分派发 or 回落）、forensic → 轻量终态 +
        # aggregate_parent_status、merge → 标准写回 + finalize_parent_on_merge_done。
        # slice_routed=True 表示 merge 角色已在 _process_recovered_slice_result 分流过、
        # 此处递归复用标准写回，不再二次进分支（merge 任务 parent_task_id 恒非空，
        # 按角色判断会永远命中导致死循环）。
        slice_role_recovered = None if slice_routed else cls._resolve_task_slice_role(task)
        if slice_role_recovered in ("planning", "forensic", "merge"):
            cls._process_recovered_slice_result(
                db,
                task,
                ticket,
                response_dump,
                response_payload,
                parsed_result,
                slice_role_recovered,
                audit_execution_id,
            )
            return
        token_usage_payload = cls._extract_token_usage_payload(response_payload, response_dump)
        # 逐轮 LLM 明细（二期审计）：恢复链路透传同一 payload，缓存命中同样丢弃
        recovered_llm_turns = (
            response_dump.get("llm_turns") or response_payload.get("llm_turns") or []
        )
        # 与主执行链路同口径：Agent 回传的是本地缓存结果时，恢复出的 token 属于历史尝试。
        # 审计链上已有记录则丢弃（防翻倍）；链上从未记过则计入本次审计，
        # 避免补交场景下真实模型消耗永久丢失。
        recovered_cache_hit = bool(
            response_dump.get("cache_hit")
            or response_payload.get("cache_hit")
            or str(response_payload.get("command_line") or "").strip() == "cached:result.json"
        )
        # ref 解析事实（一期回传）：恢复链路与主链路同口径提取；缓存命中也保留
        # （解析是任务执行的事实，回传形态与主链路一致，来自 Agent 成功响应顶层键）。
        recovered_repo_resolution = cls._extract_repo_resolution(
            response_dump, response_payload, None
        )
        if recovered_cache_hit and token_usage_payload is not None:
            if cls._audit_chain_has_token_recorded(audit_execution_id):
                logger.info(
                    f"AI分析任务[{task_id}] 恢复的迟到结果来自 Agent 本地缓存且审计链已记录token，"
                    f"不重复计入: recovered_token_usage={token_usage_payload}"
                )
                token_usage_payload = None
            else:
                logger.info(
                    f"AI分析任务[{task_id}] 恢复的迟到结果来自 Agent 本地缓存且审计链无token记录，"
                    f"恢复出的历史消耗计入本次审计: token_usage={token_usage_payload}"
                )
        elif recovered_cache_hit:
            logger.info(f"AI分析任务[{task_id}] 恢复的迟到结果来自 Agent 本地缓存，响应未携带token用量")
        normalized_token_usage = cls._normalize_token_usage(token_usage_payload)
        mapping = TicketAiDao.get_repo_mapping_by_id(db, getattr(task, "mapping_id", None) or 0)
        version_key = cls._get_version_key(db, task.version_id)
        normalized = cls._normalize_analysis_result(
            result_payload=parsed_result,
            ticket=ticket,
            mapping=mapping,
            version_key=version_key,
        )
        result_text = cls._dumps(response_payload)
        cls._persist_success_result(
            db,
            task,
            ticket,
            normalized,
            result_text,
            cls._submission_user_placeholder(task),
        )
        cls._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.SUCCESS.value,
            status_desc=(
                "复用 Agent 缓存结果（恢复服务重启前的执行结果）" if recovered_cache_hit
                else "分析成功（恢复服务重启前的执行结果）"
            ),
            finished_at=datetime.now(),
            analysis_result=normalized,
            raw_output=result_text[:5000],
            command_line="agent:recovered",
            input_token_count=(normalized_token_usage or {}).get("input_token_count"),
            output_token_count=(normalized_token_usage or {}).get("output_token_count"),
            total_token_count=(normalized_token_usage or {}).get("total_token_count"),
            resolved_branch_name=str((recovered_repo_resolution or {}).get("resolvedBranchName") or "") or None,
            resolved_ref_type=str((recovered_repo_resolution or {}).get("resolvedRefType") or "") or None,
            resolved_ref_source=str((recovered_repo_resolution or {}).get("resolvedRefSource") or "") or None,
        )
        cls._update_execution_record(
            db,
            audit_execution_id,
            status="success",
            response_payload=response_payload,
            response_text=result_text,
            # token_usage 已按上方审计链判定收敛：链上已记录（recovered_cache_hit 且判定重复）
            # 时为 None 防翻倍；链上无记录或非缓存形态时写入真实消耗。
            token_usage=token_usage_payload if token_usage_payload is not None else None,
        )
        db.commit()
        # 逐轮 LLM 明细落库（独立会话旁路）：恢复链路与主链路同口径，缓存命中丢弃。
        # 模型名取任务上下文快照的 selectedWorkerModel（恢复链路无 provider 上下文）。
        # 本方法为同步链路（无事件循环），用同步桥接版驱动。
        if recovered_llm_turns and not recovered_cache_hit:
            TicketAiCallAuditService.write_llm_turn_records_sync(
                ticket_id=ticket.ticket_id,
                diagnosis_task_id=str(task_id),
                llm_turns=recovered_llm_turns,
                model_name=str(cls._resolve_task_model_name(task) or ""),
            )

        cls._log_task_step(task_id, "DONE", "迟到结果恢复写回完成")
        TicketSimilarityCaseService.enqueue_index_for_ticket(ticket.ticket_id)
        # AI 摘要参与向量文本（aiSummary 字段），分析结果提交后刷新 symptom 向量，
        # 避免向量哈希过期导致相似工单不可用；幂等刷新走后台独立会话，失败只告警。
        TicketVectorRefreshService.submit_ticket_vector_refresh(ticket.ticket_id, source="ai_analysis_recovery")
        # 历史案例自动关联（阶段四）：结构化结论向量化（scope=analysis_conclusion），
        # 后续新工单分析时检索历史结论注入 similarAnalysis；后台独立会话失败只告警。
        TicketAiConclusionVectorService.submit_vectorize_conclusion(ticket.ticket_id, normalized)

    @classmethod
    def _process_recovered_slice_result(
        cls,
        db: Session,
        task: TicketAiAnalysisTask,
        ticket: Ticket,
        response_dump: dict[str, Any],
        response_payload: dict[str, Any],
        parsed_result: dict[str, Any],
        slice_role: str,
        audit_execution_id: int | None,
    ) -> None:
        """
        补交恢复链路的拆分角色分流（镜像主链路早期分流口径）。

        规划轮/取证/汇总的补交产物不是标准 result schema，按角色走各自轻量终态：
        - planning：manifest 写上下文 sliceManifest 段 → handle_planning_result
          （拆分派发 or 回落单任务重新排队）；
        - forensic：findings 直入 analysis_result → _after_slice_task_terminal 聚合；
        - merge：标准链路写回 + finalize_parent_on_merge_done 回填主任务。
        :param db: 数据库会话
        :param task: 已解析出补交结果的任务行
        :param ticket: 工单对象
        :param response_dump: 迟到的 Agent 响应原始 dump
        :param response_payload: extract 后的响应载荷
        :param parsed_result: 已剥壳解析的产物 dict
        :param slice_role: 拆分角色（planning/forensic/merge）
        :param audit_execution_id: 审计记录ID
        :return: 无
        """
        task_id = task.task_id
        finished_at = datetime.now()
        token_usage_payload = cls._extract_token_usage_payload(response_payload, response_dump)
        slice_tokens = cls._normalize_token_usage(token_usage_payload) or {}
        result_text = cls._dumps(response_payload)
        slice_llm_turns = list(response_dump.get("llm_turns") or [])

        if slice_role == "planning":
            # 规划轮恢复：与主链路成功分支同口径——manifest 写上下文、任务置 success、
            # 随后立即分流规划（拆分派发 or 回落单任务重新排队）。
            plan_ctx = task.analysis_context if isinstance(task.analysis_context, dict) else {}
            plan_ctx["sliceManifest"] = parsed_result
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.SUCCESS.value,
                status_desc="日志清单就绪（规划轮，补交恢复）",
                finished_at=finished_at,
                analysis_result=parsed_result,
                raw_output=(result_text or "")[:2000],
                input_token_count=slice_tokens.get("input_token_count"),
                output_token_count=slice_tokens.get("output_token_count"),
                total_token_count=slice_tokens.get("total_token_count"),
            )
            TicketAiDao.update_task(db, task_id, {"analysis_context": plan_ctx})
            db.commit()
            if audit_execution_id:
                cls._update_execution_record(
                    db,
                    audit_execution_id,
                    status="success",
                    response_payload={"slicePlanning": parsed_result},
                    response_text=result_text,
                    token_usage=token_usage_payload,
                )
                db.commit()
            fresh_parent = TicketAiDao.get_task_by_id(db, task_id)
            if fresh_parent is None:
                logger.error(f"AI分析任务[{task_id}] 规划轮补交恢复后主任务行读取失败")
                return
            action = TicketAiSliceService.handle_planning_result(db, fresh_parent, queue_task=cls.queue_task)
            cls._log_task_step(task_id, "SLICE", "规划轮补交恢复并已分流", action=action)
            if action == "fallback":
                fb_ctx = (
                    fresh_parent.analysis_context
                    if isinstance(fresh_parent.analysis_context, dict)
                    else {}
                )
                fb_ctx.pop("sliceRole", None)
                fb_ctx.pop("sliceManifest", None)
                TicketAiDao.update_task(db, task_id, {"analysis_context": fb_ctx})
                db.commit()
                cls.queue_task_after_active(task_id)
            return
        if slice_role == "forensic":
            # 恢复补交必须通过与实时回传相同的 findings 结构契约，避免只凭成功信封误确认成功。
            if not TicketAiSliceService.is_valid_forensic_result(parsed_result):
                failure_message = "恢复的取证结果结构无效（findings.json 缺少有效 slices/findings）"
                cls._mark_task_status(
                    db,
                    task_id,
                    status=TicketAiAnalysisStatus.FAILED.value,
                    status_desc="取证结果契约失败",
                    error_code="AI_SLICE_FINDINGS_INVALID",
                    error_message=failure_message,
                    finished_at=finished_at,
                )
                cls._update_execution_record(
                    db,
                    audit_execution_id,
                    status="failed",
                    error_code="AI_SLICE_FINDINGS_INVALID",
                    error_message=failure_message,
                )
                db.commit()
                fresh_task = TicketAiDao.get_task_by_id(db, task_id) or task
                TicketAiSliceService.finalize_task_terminal(db, fresh_task, queue_task=cls.queue_task_after_active)
                cls._log_task_step(task_id, "FAIL", failure_message)
                return
            # 取证子任务恢复：findings 直入 analysis_result 供汇总任务读取，
            # 随后走层级终态聚合（可能触发汇总任务创建派发）。
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.SUCCESS.value,
                status_desc=f"取证完成（slice{task.slice_no}，补交恢复）",
                finished_at=finished_at,
                analysis_result=parsed_result,
                raw_output=(result_text or "")[:2000],
                input_token_count=slice_tokens.get("input_token_count"),
                output_token_count=slice_tokens.get("output_token_count"),
                total_token_count=slice_tokens.get("total_token_count"),
            )
            db.commit()
            if audit_execution_id:
                cls._update_execution_record(
                    db,
                    audit_execution_id,
                    status="success",
                    response_payload={"sliceFindings": parsed_result},
                    response_text=result_text,
                    token_usage=token_usage_payload,
                )
                db.commit()
            if slice_llm_turns:
                TicketAiCallAuditService.write_llm_turn_records_sync(
                    ticket_id=ticket.ticket_id,
                    diagnosis_task_id=str(task_id),
                    llm_turns=slice_llm_turns,
                    model_name=str(cls._resolve_task_model_name(task) or ""),
                )
            TicketAiSliceService.finalize_task_terminal(db, task, queue_task=cls.queue_task_after_active)
            cls._log_task_step(task_id, "DONE", f"取证子任务 slice{task.slice_no} 补交恢复完成")
            return
        # merge 汇总任务恢复：产物即标准 result schema，走标准成功写回
        # （消息、RCA、快照、token），再回填主任务。slice_routed=True 让递归
        # 调用绕过角色分流分支（merge 任务 parent_task_id 恒非空，不绕会死循环）。
        merge_ctx = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        merge_ctx.pop("sliceRole", None)
        TicketAiDao.update_task(db, task_id, {"analysis_context": merge_ctx})
        db.commit()
        cls._process_recovered_success(
            db, task, ticket, response_dump, audit_execution_id, slice_routed=True
        )
        fresh_task = TicketAiDao.get_task_by_id(db, task_id)
        if fresh_task is not None:
            TicketAiSliceService.finalize_parent_on_merge_done(db, fresh_task)
        cls._log_task_step(task_id, "DONE", "汇总任务补交恢复完成并已回填主任务")

    @classmethod
    def _finalize_sync_publish_after_ai(
        cls,
        db: Session,
        *,
        ticket_id: int,
        status: str,
        task_id: int | None = None,
        result_payload: dict[str, Any] | None = None,
        error_message: str = "",
        follow_up_override: str = "",
    ) -> None:
        """
        AI 任务终态后回写工单同步发布状态并按配置回帖 AI 结果。
        不再硬编码同步场景：由 finalize_sync_after_ai 从工单同步元数据解析最近一次入库场景，
        避免多维表格拉取等场景的工单被 external_sync 场景开关误拦截。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param status: AI任务状态
        :param task_id: AI任务ID，用于结果回帖幂等
        :param result_payload: AI分析结果载荷（成功时供回帖渲染）
        :param error_message: AI失败原因（失败时供回帖渲染）
        :param follow_up_override: 结果回帖覆盖意图（follow/on/off，手动触发时使用）
        :return: 无
        """
        try:
            from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

            TicketSyncGroupPushService.finalize_sync_after_ai(
                db,
                ticket_id=ticket_id,
                ai_task_status=status,
                ai_task_id=task_id,
                ai_result_payload=result_payload,
                ai_error_message=error_message,
                follow_up_override=follow_up_override,
            )
        except Exception as exc:
            logger.warning(f"AI任务终态回写同步发布状态失败: ticket_id={ticket_id}, status={status}, error={exc}")

    @classmethod
    def _process_task(cls, db: Session, task_id: int) -> None:
        """
        执行 AI 分析全流程。
        :param db: 数据库会话
        :param task_id: 任务ID
        :return: 无
        """
        cls._log_task_step(task_id, "LOAD", "读取任务记录")
        task = TicketAiDao.get_task_by_id(db, task_id)
        if not task or task.status == TicketAiAnalysisStatus.SUCCESS.value:
            cls._log_task_step(task_id, "LOAD", "任务不存在或已成功，跳过")
            return
        # 手动触发时快照在任务上下文里的"结果回帖"三态选择；自动触发快照缺失时按跟随全局处理。
        task_context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        follow_up_override = str(task_context.get("aiResultFollowUpOverride") or "").strip().lower()
        # 执行入口状态白名单：只允许新建、重试后的任务和恢复等待中的任务进入执行，
        # 防止并发失败者（canceled）或其它终态任务被误排队后再次执行、重复消耗模型调用。
        if task.status not in (
            TicketAiAnalysisStatus.CREATED.value,
            TicketAiAnalysisStatus.RUNNING.value,
            TicketAiAnalysisStatus.PENDING_RECOVERY.value,
        ):
            cls._log_task_step(
                task_id,
                "LOAD",
                f"任务状态为 {task.status}，不在可执行白名单内，跳过",
            )
            return
        cls._log_task_step(task_id, "LOAD", "读取工单记录", ticket_id=getattr(task, "ticket_id", None))
        ticket = TicketDao.get_ticket_by_id_sync(db, task.ticket_id)
        if not ticket:
            cls._log_task_step(task_id, "FAIL", "工单不存在或已删除", ticket_id=task.ticket_id)
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                status_desc="工单不存在",
                error_code="AI_TICKET_NOT_FOUND",
                error_message="工单不存在或已删除",
                finished_at=datetime.now(),
            )
            cls._update_execution_record(
                db,
                getattr(task, "audit_execution_id", None),
                status="failed",
                error_code="AI_TICKET_NOT_FOUND",
                error_message="工单不存在或已删除",
            )
            db.commit()
            return
        source_log_pull_record = None
        notify_config: dict[str, Any] | None = None
        if getattr(task, "source_log_pull_record_id", None):
            # 仅读取 command_content 中的通知配置，使用轻量查询避免加载压缩正文。
            source_log_pull_record = TicketLogPullDao.get_record_meta_by_id(db, int(task.source_log_pull_record_id))
        if source_log_pull_record and isinstance(source_log_pull_record.command_content, dict):
            notify_config = source_log_pull_record.command_content.get(
                "notifyConfig"
            ) or source_log_pull_record.command_content.get("notify_config")
        audit_execution_id = cls._ensure_task_execution_record(db, task, ticket)
        cls._log_task_step(
            task_id,
            "RESOLVE",
            "解析仓库映射",
            project_id=ticket.project_id,
            version_id=task.version_id,
        )
        mapping = TicketAiDao.get_repo_mapping_by_id(db, getattr(task, "mapping_id", None) or 0)
        if not mapping:
            mapping = cls._resolve_mapping(db, ticket)
        if not mapping:
            # 重试链路同样支持映射缺失自动派生（开关默认关）：任务记录的 version_id
            # 已固定，派生后继续执行；未开启/前置不满足时保持原失败口径。
            auto_mapping, auto_reason = cls._try_auto_create_mapping(
                db, ticket, task.version_id, cls._get_version_key(db, task.version_id)
            )
            if auto_mapping:
                mapping = auto_mapping
                cls._log_task_step(
                    task_id,
                    "RESOLVE",
                    "仓库映射缺失已自动派生（分支留空，由智能匹配回填）",
                    mapping_id=mapping.mapping_id,
                    auto_reason=auto_reason,
                )
                db.commit()
        if not mapping:
            cls._log_task_step(
                task_id,
                "FAIL",
                "未找到仓库映射",
                project_id=ticket.project_id,
                version_id=task.version_id,
            )
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                status_desc="未找到仓库映射",
                error_code="AI_REPO_MAPPING_NOT_FOUND",
                error_message="未找到可用的项目版本仓库映射",
                finished_at=datetime.now(),
            )
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="failed",
                error_code="AI_REPO_MAPPING_NOT_FOUND",
                error_message="未找到可用的项目版本仓库映射",
            )
            db.commit()
            cls._finalize_sync_publish_after_ai(
                db,
                ticket_id=ticket.ticket_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                task_id=task_id,
                error_message='未找到可用的项目版本仓库映射',
                follow_up_override=follow_up_override,
            )
            return

        cls._log_task_step(
            task_id,
            "WORKSPACE",
            "准备工作区",
            workspace_path=task.workspace_path,
            workspace_root=task.workspace_root,
            result_path=task.result_path,
        )
        workspace_dir = Path(task.workspace_path or "").expanduser()
        if not workspace_dir.is_absolute():
            workspace_dir = (
                Path(task.workspace_root or cls.DEFAULT_WORKSPACE_ROOT)
                / f"ticket_{ticket.ticket_id}"
                / f"task_{task.task_id}"
            )
        result_file = str(task.result_path or workspace_dir / "result.json")
        # 优先使用任务创建时生成的 prompt；若缺失则重建，从紧凑快照中取 logAnalysisMode
        fallback_log_mode = "digest"
        fallback_prompt_layers: dict[str, Any] = {}
        fallback_prompt_templates: list[dict[str, Any]] = []
        fallback_extra_instruction = ""
        if isinstance(task.analysis_context, dict):
            fallback_log_mode = str(task.analysis_context.get("logAnalysisMode") or "digest")
            if isinstance(task.analysis_context.get("promptLayers"), dict):
                fallback_prompt_layers = task.analysis_context.get("promptLayers")
            if isinstance(task.analysis_context.get("selectedPromptTemplates"), list):
                fallback_prompt_templates = task.analysis_context.get("selectedPromptTemplates")
            fallback_extra_instruction = str(task.analysis_context.get("extraInstruction") or "").strip()
        version_key = cls._get_version_key(db, task.version_id)
        # 诊断配置注入快照恢复：重试链路使用任务创建时刻的配置段落，与 promptLayers 同口径
        fallback_diag_injection = None
        if isinstance(task.analysis_context, dict) and task.analysis_context.get("diagInjection"):
            fallback_diag_injection = task.analysis_context.get("diagInjection")
        # 重试链路 MCP 开关同样从任务快照恢复，保证剔除尾注口径与首次派发一致
        fallback_mcp_enabled = bool(
            isinstance(task.analysis_context, dict) and task.analysis_context.get("mcpEnabled")
        )
        schema_payload = cls._build_result_schema(ticket, mapping, version_key)
        prompt_template = task.prompt_text or cls._build_prompt(
            "{workspace_path}",
            mapping,
            ticket,
            version_key=version_key,
            prompt_layers=fallback_prompt_layers,
            prompt_templates=fallback_prompt_templates,
            extra_instruction=fallback_extra_instruction,
            log_analysis_mode=fallback_log_mode,
            source_logs_path="{source_logs_path}",
            diag_injection=fallback_diag_injection,
            mcp_enabled=fallback_mcp_enabled,
            # 重试回退分支（task.prompt_text 缺失时重建 prompt）：识别文本从任务上下文
            # 快照恢复，与 diagInjection 同口径，保证重试派发与首次创建一致。
            image_info_text=str(
                (task.analysis_context or {}).get("imageInfoText") or ""
            ) if isinstance(task.analysis_context, dict) else "",
            # 评论时间线同样从快照恢复（与 imageInfoText 同口径）
            comment_timeline_text=str(
                (task.analysis_context or {}).get("commentTimelineText") or ""
            ) if isinstance(task.analysis_context, dict) else "",
            result_schema=schema_payload,
        )
        timeout_sec = cls._get_config_int(db, cls.CONFIG_WORKER_TIMEOUT, cls.DEFAULT_WORKER_TIMEOUT)
        context_payload = cls._load_workspace_context_payload(db, task, ticket, mapping, workspace_dir)
        requested_provider_code = str((context_payload or {}).get("selectedAiProviderCode") or "").strip()
        selected_provider = cls._resolve_ai_provider(db, requested_provider_code) if requested_provider_code else None
        selected_executor = str((context_payload or {}).get("selectedExecutor") or "").strip()
        if not selected_executor:
            selected_executor = cls._resolve_executor(selected_provider)
        if selected_provider:
            AiProviderCapabilityService.require_provider_eligibility(
                selected_provider,
                usage="ticket_analysis_worker",
                executor=selected_executor,
            )
        # 可观测上报为旁路能力：配置解析失败只记日志，绝不阻断分析任务执行。
        try:
            observability_config = TicketAiObservabilityService.build_provider_config(selected_provider)
        except Exception as obs_exc:
            logger.warning(f"AI分析任务[{task_id}] 可观测配置解析失败，跳过上报: {obs_exc}")
            observability_config = None
        # 可观测链路上下文：任务级 traceId/spanId 供 Agent 侧任务span上报复用。
        observability_trace: dict[str, str] | None = None
        observability_session_id: str | None = None
        if observability_config:
            observability_session_id = f"ticket-ai-task-{task_id}"
            observability_trace = {
                "trace_id": secrets.token_hex(16),
                "span_id": secrets.token_hex(8),
            }
        if selected_provider:
            provider_env_overrides = cls._build_provider_env_overrides(
                selected_provider,
                observability_config=observability_config,
                session_id=observability_session_id,
                observability_trace=observability_trace,
                user_id=str(getattr(task, "submitted_by_name", None) or "") or None,
            )
        else:
            provider_env_overrides = {}
        # 后端日志取证准备（旁路能力）：按 sys_config 开关 + tid 提取结果决定是否启用。
        # 启用时把 LOG_PROBE_RUNTIME（含凭证 Cookie，仅内存）并入 providerEnv，
        # Agent 端 worker 启动前预拉取落 evidence；失败只跳过该数据源，不阻断分析。
        backend_log_evidence = None
        try:
            backend_log_evidence = TicketAiBackendLogEvidenceService.prepare_evidence_context(db, ticket)
        except Exception as evidence_exc:
            logger.warning(f"AI分析任务[{task_id}] 后端日志取证准备异常（跳过该数据源）: {evidence_exc}")
        if backend_log_evidence:
            provider_env_overrides = dict(provider_env_overrides or {})
            provider_env_overrides["LOG_PROBE_RUNTIME"] = json.dumps(
                backend_log_evidence["logProbeRuntime"], ensure_ascii=False
            )
            # 提示词追加"后端日志证据"段（Agent 端预拉取后才真正有内容；
            # 占位符 {workspace_path} 由 Agent 端解析，INDEX.md 不存在时 AI 自行忽略）
            prompt_template = (
                prompt_template
                + TicketAiBackendLogEvidenceService.build_prompt_block(True, "{workspace_path}")
            )
        backend_log_tid = str((backend_log_evidence or {}).get("tid") or "").strip()
        # MCP 自助取证开关（旁路能力）：context 中的 mcpEnabled 为真时签发任务 token，
        # 连同 diagMcp 配置写入 context 下发；Agent 端据此 patch codex config.toml
        # 注册 ticket_diag MCP Server（stdio 子进程，回调服务端 /ticket/ai-diagnosis/mcp/*）。
        # 签发/注入失败只跳过 MCP 能力，不阻断分析主链路。
        if bool((context_payload or {}).get("mcpEnabled")):
            try:
                # 拉取预算从配置读取（logPullDefaults.mcpPosPullMaxPerTask），
                # 缺失/非法退回类兜底常量；与 MCP 回调 controller 同口径。
                # 函数内导入避免与 sync 域循环依赖（与 6125 行同风格）。
                from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

                mcp_pos_pull_budget = cls.MCP_POS_PULL_MAX_PER_TASK
                try:
                    budget_raw = (
                        (TicketSyncConfigService.load_sync_config_sync(db).get("logPullDefaults") or {}).get(
                            "mcpPosPullMaxPerTask"
                        )
                    )
                    if budget_raw:
                        mcp_pos_pull_budget = int(budget_raw)
                except Exception as budget_exc:
                    logger.warning(f"AI分析任务[{task_id}] MCP拉取预算读配置失败，退回默认值: {budget_exc}")
                context_payload["diagMcp"] = {
                    # token 与 taskId 绑定（2 小时有效），Agent 端 MCP 工具回调时携带
                    "taskToken": TicketDiagTaskTokenUtil.create_task_token(task_id),
                    # callbackBase 留空：Agent 端按 WS 连接地址推导 HTTP 基址（服务端
                    # 不感知自身外部地址，app_host=0.0.0.0 无法反推）
                    "callbackBase": "",
                    "maxPosPulls": mcp_pos_pull_budget,
                }
                logger.info(f"AI分析任务[{task_id}] 已启用MCP自助取证，任务token已签发随context下发")
            except Exception as mcp_exc:
                logger.warning(f"AI分析任务[{task_id}] MCP任务token签发失败（跳过MCP能力）: {mcp_exc}")
                context_payload.pop("diagMcp", None)
        requested_agent_code = str((context_payload or {}).get("selectedAgentCode") or "").strip()
        if not requested_agent_code and selected_provider and str(selected_provider.preferred_agent_code or "").strip():
            requested_agent_code = str(selected_provider.preferred_agent_code).strip()
        worker_model_override = str((context_payload or {}).get("selectedWorkerModel") or "").strip()
        if not worker_model_override and selected_provider and str(selected_provider.default_model or "").strip():
            worker_model_override = str(selected_provider.default_model).strip()
        agent_code = cls._resolve_agent_code(db, requested_agent_code)
        cls._log_task_step(
            task_id,
            "AGENT",
            "解析 AI 执行 Agent",
            agent_code=agent_code or "<none>",
            provider_code=requested_provider_code or "<none>",
            configured_agent_code=cls._get_config_text(db, cls.CONFIG_AGENT_CODE, cls.DEFAULT_AGENT_CODE) or "<auto>",
            online_agent_count=cls._count_online_agents(db),
        )
        if not agent_code:
            cls._log_task_step(task_id, "FAIL", "未找到可用的 Agent")
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                status_desc="未找到Agent",
                error_code="AI_AGENT_NOT_AVAILABLE",
                error_message="未找到可用的 Agent，请先启动本地 Agent 并连接到服务端",
                finished_at=datetime.now(),
                command_line="agent:<none>",
            )
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="failed",
                provider_code=requested_provider_code or None,
                model_name=worker_model_override or None,
                base_url=(str(selected_provider.base_url or "").strip() or None) if selected_provider else None,
                error_code="AI_AGENT_NOT_AVAILABLE",
                error_message="未找到可用的 Agent，请先启动本地 Agent 并连接到服务端",
            )
            db.commit()
            cls._finalize_sync_publish_after_ai(
                db,
                ticket_id=ticket.ticket_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                task_id=task_id,
                error_message='未找到可用的 Agent，请先启动本地 Agent 并连接到服务端',
                follow_up_override=follow_up_override,
            )
            return
        started_at = datetime.now()
        # 服务重启恢复场景：Agent 迟到结果已进入 Redis 结果缓存时，直接读取缓存
        # 走成功写回，不再重新派发调用（避免重复消耗 token）。
        recovered_response = cls._load_recovered_agent_response(task_id, task)
        if recovered_response is not None:
            cls._process_recovered_success(db, task, ticket, recovered_response, audit_execution_id)
            return
        if recovered_response is None and task.status == TicketAiAnalysisStatus.PENDING_RECOVERY.value:
            # 恢复等待中且尚无补交结果：保持 pending_recovery 继续等待，不派发新尝试，
            # 避免与客户端仍在执行的 Worker 并发跑同一任务（Agent 端会拒绝并发同任务执行）。
            cls._log_task_step(task_id, "LOAD", "恢复等待中，尚未收到 Agent 补交结果，继续等待")
            return
        cls._log_task_step(
            task_id,
            "STATUS",
            "更新任务状态为执行中",
            started_at=started_at.isoformat(),
            agent_code=agent_code,
            timeout_sec=timeout_sec,
        )
        cls._mark_task_status(
            db,
            task_id,
            status=TicketAiAnalysisStatus.RUNNING.value,
            status_desc="分析中",
            started_at=started_at,
            command_line=f"agent:{agent_code}",
        )
        db.commit()

        ticket_payload = cls._json_safe_value(CamelCaseUtil.transform_result(ticket))
        timeline_payload = cls._json_safe_value(
            CamelCaseUtil.transform_result(TicketDao.get_timeline_sync(db, ticket.ticket_id))
        )
        # 派发 Agent 前切断事务（1020 根因修复）：上面 transform_result/get_timeline_sync
        # 在本会话开启了新事务（读集含 ticket 行）。若不提交，事务将横跨整个 Agent 执行期
        # （可达 1 小时），期间 snow_pull 等同步链路提交对同一 ticket 行的 UPDATE 后，
        # MariaDB REPEATABLE-READ 下写回 UPDATE 会撞"Record has changed since last read"
        # （错误码 1020），成功结果写回整体回滚、任务误置失败。
        # 此处显式提交，让读事务只覆盖 payload 构建这几秒；Agent 执行期间会话无活跃事务。
        db.commit()
        raw_stdout = ""
        raw_stderr = ""
        result_text = ""
        request_payload: dict[str, Any] | None = None
        response_payload: dict[str, Any] = {}
        token_usage_payload: dict[str, Any] | None = None
        error_code: str | None = None
        failure_message: str | None = None
        # 拆分链路角色契约组装：主任务=规划轮（只出 manifest 概要）、子任务=取证
        # （只出 findings.json）、汇总任务=标准 result schema。传统单任务三段全 None。
        slice_plan_extension: dict[str, Any] | None = None
        slice_effective_prompt = prompt_template
        slice_task_role = cls._resolve_task_slice_role(task)
        if slice_task_role == "planning":
            # 主任务规划轮：不跑取证不跑结论，Agent 完成日志下载/解压/manifest 后
            # 只回传文件清单概要（服务端创建时拿不到压缩包内容，规划必须等 manifest）。
            try:
                from modules.ticket.service.ai.ticket_ai_slice_service import (
                    SLICE_ROLE_PLANNING,
                )

                slice_plan_extension = TicketAiSliceService.build_slice_payload_extension(
                    SLICE_ROLE_PLANNING, 0, 0, 0, "日志清单规划"
                )
                slice_effective_prompt = TicketAiSliceService.build_planning_prompt()
                cls._log_task_step(task_id, "SLICE", "规划轮角色契约已组装（不跑取证）")
            except Exception as slice_exc:
                logger.exception(f"AI分析任务[{task_id}] 规划轮契约组装失败: {slice_exc}")
                # 本段在大 try（下方派发链）之外，raise 会穿透 _process_task 被
                # _run_task 裸 except 吞掉且无置败写库（任务永远停 running，
                # 12-15 任务2082869253299200 等四子任务实锤），必须先显式置败再抛。
                db.rollback()
                cls._mark_task_status(
                    db,
                    task_id,
                    status=TicketAiAnalysisStatus.FAILED.value,
                    status_desc="分析失败",
                    error_code="AI_SLICE_CONTRACT_ASSEMBLE_ERROR",
                    error_message=f"规划轮契约组装失败: {slice_exc}",
                    finished_at=datetime.now(),
                )
                db.commit()
                raise ValueError(f"规划轮契约组装失败: {slice_exc}") from slice_exc
        elif slice_task_role in ("forensic", "merge"):
            parent_id_int = int(getattr(task, "parent_task_id", 0) or 0)
            try:
                from modules.ticket.service.ai.ticket_ai_slice_service import (
                    SLICE_ROLE_FORENSIC,
                    SLICE_ROLE_MERGE,
                    SlicePlanItem,
                )

                child_rows = TicketAiDao.list_child_tasks(db, parent_id_int)
                if slice_task_role == "merge":
                    # 汇总任务：注入各片取证摘要，输出标准 result schema
                    slice_plan_extension = TicketAiSliceService.build_slice_payload_extension(
                        SLICE_ROLE_MERGE, parent_id_int, 0, len(child_rows), "汇总归因"
                    )
                    slice_effective_prompt = cls._build_slice_merge_prompt_from_children(
                        db, parent_id_int, child_rows
                    )
                    cls._log_task_step(task_id, "SLICE", "汇总任务角色契约已组装", child_count=len(child_rows))
                else:
                    # 取证子任务：按本片目标组装配证 prompt，只输出 findings.json。
                    # 片元数据在创建子任务时写入 analysis_context.sliceItem（handle_planning_result 落库）。
                    plan_ctx = task.analysis_context if isinstance(task.analysis_context, dict) else {}
                    slice_meta = plan_ctx.get("sliceItem") if isinstance(plan_ctx.get("sliceItem"), dict) else {}
                    slice_item = SlicePlanItem(
                        slice_no=int(getattr(task, "slice_no", 0) or 0),
                        slice_target=str(slice_meta.get("sliceTarget") or task.prompt_text or ""),
                        slice_scope=str(slice_meta.get("sliceScope") or "file"),
                        content_bytes=int(slice_meta.get("contentBytes") or 0),
                        summary=str(slice_meta.get("summary") or ""),
                    )
                    total = len([r for r in child_rows if (r.slice_no or 0) != 0])
                    slice_plan_extension = TicketAiSliceService.build_slice_payload_extension(
                        SLICE_ROLE_FORENSIC,
                        parent_id_int,
                        int(getattr(task, "slice_no", 0) or 0),
                        total,
                        slice_item.slice_target,
                    )
                    slice_effective_prompt = TicketAiSliceService.build_forensic_prompt(slice_item, total)
                    cls._log_task_step(
                        task_id,
                        "SLICE",
                        "取证子任务角色契约已组装",
                        slice_no=int(getattr(task, "slice_no", 0) or 0),
                        target=slice_item.slice_target,
                    )
            except Exception as slice_exc:
                # 契约组装失败按普通失败处理（不静默回落：子任务缺契约会导致 Agent 误跑全量分析）
                logger.exception(f"AI分析任务[{task_id}] 拆分契约组装失败: {slice_exc}")
                # 本段在大 try（下方派发链）之外，raise 会穿透 _process_task 被
                # _run_task 裸 except 吞掉且无置败写库（任务永远停 running，
                # 12-15 四个取证子任务实锤），必须先显式置败再抛。
                db.rollback()
                cls._mark_task_status(
                    db,
                    task_id,
                    status=TicketAiAnalysisStatus.FAILED.value,
                    status_desc="分析失败",
                    error_code="AI_SLICE_CONTRACT_ASSEMBLE_ERROR",
                    error_message=f"拆分子任务契约组装失败: {slice_exc}",
                    finished_at=datetime.now(),
                )
                db.commit()
                raise ValueError(f"拆分子任务契约组装失败: {slice_exc}") from slice_exc
        try:
            request_payload = cls._build_agent_request_payload(
                task_id=task_id,
                ticket=ticket,
                mapping=mapping,
                context_payload=context_payload,
                provider_env_overrides=provider_env_overrides,
                ticket_payload=ticket_payload,
                timeline_payload=timeline_payload,
                prompt_template=slice_effective_prompt,
                schema_payload=schema_payload,
                result_path=result_file,
                timeout_sec=timeout_sec,
                submitted_by_name=getattr(task, "submitted_by_name", None),
                submitted_by_id=getattr(task, "submitted_by_id", None),
                backend_log_tid=backend_log_tid,
                slice_plan=slice_plan_extension,
            )
            request_id = cls._build_agent_request_id(task_id)
            # request_id 是本次真实 Agent 调用的唯一标识，写入审计 payload 后
            # 迟到结果补全、重试对账都能按 request_id 关联（重试新增 attempt 的前置条件）。
            if request_payload is None:
                request_payload = {}
            request_payload["requestId"] = request_id
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="running",
                provider_code=requested_provider_code or None,
                model_name=worker_model_override or None,
                base_url=(str(selected_provider.base_url or "").strip() or None) if selected_provider else None,
                request_payload=request_payload,
            )
            cls._log_task_step(
                task_id,
                "EXEC",
                "发送 AI 分析任务到 Agent",
                agent_code=agent_code,
                request_type=TstepTypeEnum.ai_analysis.value,
                request_id=request_id,
                timeout_sec=timeout_sec,
            )
            agent_response = cls._send_agent_request_via_gateway(
                agent_code,
                request_payload,
                request_id,
                timeout_sec,
            )
            response_object = getattr(agent_response, "response", None)
            if isinstance(response_object, dict):
                response_dump = response_object
            elif response_object is not None and hasattr(response_object, "model_dump"):
                response_dump = response_object.model_dump()
            else:
                response_dump = {}
            # 响应瘦身兜底：新版 Agent 已把 raw_output 截断为头部摘要，但旧版
            # Agent 仍可能回传数 MB 的完整 stdout（历史 OOM 诱因）。在内存驻留
            # 之前就地截断，完整内容以 Agent 本地 stdout_path 文件为准。
            cls._truncate_response_raw_output(response_object)
            raw_stdout = cls._dumps(cls._json_safe_value(response_dump))
            raw_stderr = ""
            response_result_preview = None
            if hasattr(response_object, "result"):
                try:
                    response_result_preview = getattr(response_object, "result", None)
                    if isinstance(response_result_preview, dict):
                        response_result_preview = list(response_result_preview.keys())
                except Exception:
                    response_result_preview = "<error>"
            cls._log_task_step(
                task_id,
                "EXEC",
                "Agent 返回结果",
                status_code=getattr(agent_response, "status_code", None),
                response_type=type(response_object).__name__ if response_object is not None else "None",
                response_message=getattr(agent_response, "message", None),
                response_error_code=getattr(response_object, "error_code", None),
                response_error_message=getattr(response_object, "error_message", None),
                response_result_preview=response_result_preview,
            )
            # 回传后重读任务状态与工单（1020 根因修复配套）：派发前事务已切断，
            # ticket 对象是派发前的旧快照；结果写回会更新 ticket 行并插入消息/RCA/
            # 快照/事件，必须基于最新行执行。这里在新事务里重读，读集只覆盖写回
            # 短暂窗口，与同步链路撞行的概率趋近于零。
            # 任务在等待 Agent 执行期间被用户取消时，丢弃结果不做写回（不覆盖取消态），
            # 仅把已发生的真实 token 消耗补进审计。
            refreshed_task = TicketAiDao.get_task_by_id(db, task_id)
            if refreshed_task and refreshed_task.status == TicketAiAnalysisStatus.CANCELED.value:
                canceled_token_usage = cls._extract_token_usage_payload(response_dump, response_object)
                logger.info(
                    f"AI分析任务[{task_id}] 已被取消，丢弃Agent结果不写回，"
                    f"仅保留已消耗token进审计: token_usage={canceled_token_usage}"
                )
                db.rollback()
                cls._update_execution_record(
                    db,
                    audit_execution_id,
                    token_usage=canceled_token_usage,
                )
                db.commit()
                cls._finalize_sync_publish_after_ai(
                    db,
                    ticket_id=ticket.ticket_id,
                    status=TicketAiAnalysisStatus.CANCELED.value,
                    task_id=task_id,
                    follow_up_override=follow_up_override,
                )
                return

            # Agent 连接中途断开：区别于真实执行失败，任务进入 pending_recovery
            # 等待 Agent 重连后补交结果自动写回，恢复扫描任务负责超期置败兜底。
            if getattr(agent_response, "status_code", None) == AgentResponseEnum.AGENT_CONNECTION_LOST.value:
                # 断连分支用派发前的旧 task 对象进入恢复流程（_enter_pending_recovery 只写
                # 任务表，不触碰 ticket 行）；先 commit 关闭当前读事务再进入，避免恢复
                # 写入又叠在旧读集上（与 1020 同类问题）。
                db.commit()
                cls._enter_pending_recovery(
                    db,
                    task,
                    agent_code=agent_code,
                    timeout_sec=timeout_sec,
                    audit_execution_id=audit_execution_id,
                )
                return

            if getattr(agent_response, "status_code", 500) != 200:
                error_code = "AI_AGENT_TRANSPORT_ERROR"
                failure_message = (
                    getattr(response_object, "error_message", None)
                    or getattr(response_object, "message", None)
                    or getattr(agent_response, "message", None)
                    or "Agent 网关传输失败"
                )
                response_payload = response_dump
                cls._log_task_step(task_id, "FAIL", "Agent HTTP 请求失败", error=failure_message)
                # 失败终态写前先提交，关闭上面的取消检查开启的读事务（读集含 ticket 行），
                # 避免置败 UPDATE 叠在旧读集上撞 1020。
                db.commit()
                raise ValueError(failure_message)

            # Agent 业务失败与网关传输成功是两个独立状态。失败时不再尝试从
            # result、响应文本或工单正文推断异常，直接使用客户端返回的结构化错误。
            if not bool(getattr(response_object, "success", True)):
                error_code = str(getattr(response_object, "error_code", None) or "AI_AGENT_EXECUTION_ERROR")
                failure_message = str(
                    getattr(response_object, "error_message", None)
                    or getattr(response_object, "message", None)
                    or "Agent 执行失败，但未返回错误信息"
                )
                response_payload = response_dump
                # 失败也可能已产生真实模型消耗（Agent 失败 payload 内嵌 token_usage），
                # 失败路径同样提取 token，供审计记录真实消耗。
                token_usage_payload = cls._extract_token_usage_payload(response_dump, response_object)
                # 失败前的逐轮 LLM 调用同样落审计（消耗真实，审计要完整）
                failure_llm_turns = list(response_dump.get("llm_turns") or [])
                if token_usage_payload is not None:
                    logger.info(
                        f"AI分析任务[{task_id}] 失败路径提取到Token用量，将计入审计: {token_usage_payload}"
                    )
                cls._log_task_step(
                    task_id,
                    "FAIL",
                    "Agent 返回结构化失败",
                    error_code=error_code,
                    error=failure_message,
                    worker_exit_code=getattr(response_object, "worker_exit_code", None),
                    diagnostics=getattr(response_object, "diagnostics", None),
                )
                # 失败终态写前先提交，关闭取消检查开启的读事务（读集含 ticket 行），
                # 避免置败 UPDATE 叠在旧读集上撞 1020。
                db.commit()
                raise ValueError(failure_message)

            response_payload = cls._extract_agent_response_result(response_object)
            result_text = ""
            if response_payload:
                result_text = cls._dumps(response_payload)
            # ---- 拆分链路早期分流（标准 schema 校验前）----
            # 规划轮与取证子任务的产物（slice_plan_result 概要 / findings 结构）
            # 不是标准 result schema，不走下方 schema 校验与工单写回，走各自的
            # 轻量终态路径；汇总任务产物与标准 schema 一致，走正常链路。
            slice_task_role_early = cls._resolve_task_slice_role(task)
            if slice_task_role_early in ("planning", "forensic"):
                token_usage_payload = cls._extract_token_usage_payload(response_payload, response_dump, response_object)
                parsed_slice_result = (
                    response_payload.get("analysis_result")
                    or response_payload.get("analysisResult")
                    or response_payload.get("result")
                )
                if isinstance(parsed_slice_result, str):
                    try:
                        parsed_slice_result = json.loads(parsed_slice_result)
                    except Exception:
                        parsed_slice_result = None
                if not isinstance(parsed_slice_result, dict):
                    error_code = "AI_SLICE_RESULT_INVALID"
                    role_label = "规划轮" if slice_task_role_early == "planning" else "取证子任务"
                    failure_message = f"{role_label}未返回可解析的产物结果"
                    cls._log_task_step(task_id, "FAIL", failure_message, error_code=error_code)
                    db.commit()
                    raise ValueError(failure_message)
                # 取证子任务守卫：analysis_result 必须携带 slices 线索结构
                # （Agent 端读盘回传 findings.json 全文）。旧版只回一行 ack 时
                # 汇总组装器按 slices 键取数永远 0 条线索（INC00002380675 定案），
                # 无结构直接置败走重试，不放行进汇总。
                if (
                    slice_task_role_early == "forensic"
                    and not TicketAiSliceService.is_valid_forensic_result(parsed_slice_result)
                ):
                    error_code = "AI_SLICE_FINDINGS_INVALID"
                    failure_message = "取证子任务产物缺少 slices 线索结构（findings.json 未回传）"
                    cls._log_task_step(task_id, "FAIL", failure_message, error_code=error_code)
                    db.commit()
                    raise ValueError(failure_message)
                finished_at = datetime.now()
                slice_tokens = cls._normalize_token_usage(token_usage_payload) or {}
                if slice_task_role_early == "planning":
                    # 规划轮成功：manifest 概要写进任务上下文 sliceManifest 段，
                    # 状态置 success（前端可见），随后立即分流规划
                    plan_ctx = task.analysis_context if isinstance(task.analysis_context, dict) else {}
                    plan_ctx["sliceManifest"] = parsed_slice_result
                    cls._mark_task_status(
                        db,
                        task_id,
                        status=TicketAiAnalysisStatus.SUCCESS.value,
                        status_desc="日志清单就绪（规划轮）",
                        finished_at=finished_at,
                        analysis_result=parsed_slice_result,
                        raw_output=(result_text or "")[:2000],
                        command_line=f"agent:{agent_code}",
                        input_token_count=slice_tokens.get("input_token_count"),
                        output_token_count=slice_tokens.get("output_token_count"),
                        total_token_count=slice_tokens.get("total_token_count"),
                    )
                    TicketAiDao.update_task(db, task_id, {"analysis_context": plan_ctx})
                    db.commit()
                    if audit_execution_id:
                        cls._update_execution_record(
                            db,
                            audit_execution_id,
                            status="success",
                            provider_code=requested_provider_code or None,
                            model_name=worker_model_override or None,
                            response_payload={"slicePlanning": parsed_slice_result},
                            response_text=result_text,
                            token_usage=token_usage_payload,
                        )
                        db.commit()
                    # 重新读取主任务行，交给规划分流（拆分派发 or 回落单任务）
                    fresh_parent = TicketAiDao.get_task_by_id(db, task_id)
                    if fresh_parent is None:
                        logger.error(f"AI分析任务[{task_id}] 规划轮完成后主任务行读取失败")
                        return

                    action = TicketAiSliceService.handle_planning_result(db, fresh_parent, queue_task=cls.queue_task)
                    cls._log_task_step(
                        task_id,
                        "SLICE",
                        "规划轮完成并已分流",
                        action=action,
                    )
                    if action == "fallback":
                        # 回落单任务：清掉规划契约标记后重新排队普通分析
                        # （日志已由规划轮下载缓存，回落轮直接复用工作区）
                        fb_ctx = (
                            fresh_parent.analysis_context
                            if isinstance(fresh_parent.analysis_context, dict)
                            else {}
                        )
                        fb_ctx.pop("sliceRole", None)
                        fb_ctx.pop("sliceManifest", None)
                        TicketAiDao.update_task(db, task_id, {"analysis_context": fb_ctx})
                        db.commit()
                        cls.queue_task_after_active(task_id)
                    return
                # 取证子任务成功：findings 结构直接入库 analysis_result（供汇总任务读取）
                cls._mark_task_status(
                    db,
                    task_id,
                    status=TicketAiAnalysisStatus.SUCCESS.value,
                    status_desc=f"取证完成（slice{task.slice_no}）",
                    finished_at=finished_at,
                    analysis_result=parsed_slice_result,
                    raw_output=(result_text or "")[:2000],
                    command_line=f"agent:{agent_code}",
                    input_token_count=slice_tokens.get("input_token_count"),
                    output_token_count=slice_tokens.get("output_token_count"),
                    total_token_count=slice_tokens.get("total_token_count"),
                )
                db.commit()
                if audit_execution_id:
                    cls._update_execution_record(
                        db,
                        audit_execution_id,
                        status="success",
                        provider_code=requested_provider_code or None,
                        model_name=worker_model_override or None,
                        response_payload={"sliceFindings": parsed_slice_result},
                        response_text=result_text,
                        token_usage=token_usage_payload,
                    )
                    db.commit()
                slice_llm_turns = list(response_dump.get("llm_turns") or [])
                if slice_llm_turns:
                    TicketAiCallAuditService.write_llm_turn_records_sync(
                        ticket_id=ticket.ticket_id,
                        diagnosis_task_id=str(task_id),
                        llm_turns=slice_llm_turns,
                        model_name=str(worker_model_override or ""),
                    )
                # 子任务终态回调：聚合主任务状态（全部终态时创建派发汇总任务）
                TicketAiSliceService.finalize_task_terminal(db, task, queue_task=cls.queue_task_after_active)
                cls._log_task_step(task_id, "DONE", f"取证子任务 slice{task.slice_no} 完成")
                return
            parsed_result = (
                response_payload.get("analysis_result")
                or response_payload.get("analysisResult")
                or response_payload.get("result")
            )
            if isinstance(parsed_result, str):
                try:
                    parsed_result = json.loads(parsed_result)
                except Exception:
                    parsed_result = None
            if not isinstance(parsed_result, dict):
                error_code = "AI_WORKER_RESULT_INVALID"
                failure_message = "Agent 未返回可解析的分析结果"
                # 结果不可解析时同样尽力提取已消耗 token（响应中可能内嵌 usage）。
                token_usage_payload = cls._extract_token_usage_payload(response_payload, response_dump, response_object)
                # 解析层失败的诊断明细（含输出预览/违规摘要）此前只进审计记录和
                # 事件流，任务表 error_message 仍是通用文案，排查必须翻审计；
                # 这里把诊断摘要并入任务失败信息，让列表页直接可见具体原因
                # （生产 INC00002000624N 排查产物，纯任务表字段写入，无库结构变更）。
                failure_diagnostics = getattr(response_object, "diagnostics", None) or (
                    response_payload.get("diagnostics") if isinstance(response_payload, dict) else None
                )
                diagnostic_summary = cls._summarize_failure_diagnostics(failure_diagnostics)
                if diagnostic_summary:
                    failure_message = f"{failure_message}（{diagnostic_summary}）"
                cls._log_task_step(
                    task_id,
                    "FAIL",
                    failure_message,
                    error_code=error_code,
                )
                # 失败终态写前先提交，关闭取消检查开启的读事务（读集含 ticket 行），
                # 避免置败 UPDATE 叠在旧读集上撞 1020。
                db.commit()
                raise ValueError(failure_message)
            token_usage_payload = cls._extract_token_usage_payload(response_payload, response_dump, response_object)
            # 候选仓刷新摘要：Agent 回传每仓分支/提交/刷新状态（fresh/stale），落
            # 执行审计响应侧；缓存命中时本次没有真实执行，不重复记录。
            raw_candidate_summary = (
                response_dump.get("candidateRepoSummary")
                or response_dump.get("candidate_repo_summary")
                or (response_payload.get("candidateRepoSummary") if isinstance(response_payload, dict) else None)
                or list(getattr(response_object, "candidate_repo_summary", None) or [])
            )
            candidate_repo_summary = raw_candidate_summary if isinstance(raw_candidate_summary, list) else []
            # ref 解析事实（一期回传）：Agent 回传本次实际使用的分支/tag 与来源，
            # 落任务表 resolved_* 三列供任务历史展示。缓存命中也如实保留——解析是
            # 本次任务执行的事实，与 candidateRepoSummary 的"本次真实刷新"语义不同。
            repo_resolution = cls._extract_repo_resolution(
                response_dump, response_payload, response_object
            )
            # 逐轮 LLM 请求明细（二期审计）：Agent 回传的 llmTurns 批量落
            # ticket_ai_call_record（call_type=llm_turn）；是否丢弃见下方 cache_hit 判定。
            llm_turns_payload = (
                response_dump.get("llm_turns")
                or response_payload.get("llm_turns")
                or list(getattr(response_object, "llm_turns", None) or [])
            )
            # 缓存命中（Agent 直接回传工作区历史 result.json）说明本次没有发生新的模型调用。
            # 恢复出的 token 属于历史尝试的真实消耗：仅当审计链上已有记录时丢弃（防翻倍）；
            # 链上从未记过（如补交超期置败后重试，原始消耗未入库）则计入本次审计，
            # 避免真实模型消耗永久丢失（token 统计口径见 web/public/docs/ticket_ai_analysis.md）。
            cache_hit = bool(
                getattr(response_object, "cache_hit", False)
                or response_dump.get("cache_hit")
                or response_payload.get("cache_hit")
                # 兼容未回传 cache_hit 字段的旧版 Agent：缓存命中时 result 内
                # command_line 固定为 cached:result.json（真实执行时是完整命令行）。
                or str(response_payload.get("command_line") or "").strip() == "cached:result.json"
            )
            if cache_hit and token_usage_payload is not None:
                if cls._audit_chain_has_token_recorded(audit_execution_id):
                    logger.info(
                        f"AI分析任务[{task_id}] Agent 命中本地缓存结果且审计链已记录token，"
                        f"本次不重复计入: recovered_token_usage={token_usage_payload}"
                    )
                    token_usage_payload = None
                else:
                    logger.info(
                        f"AI分析任务[{task_id}] Agent 命中本地缓存结果且审计链无token记录，"
                        f"恢复出的历史消耗计入本次审计: token_usage={token_usage_payload}"
                    )
            elif cache_hit:
                logger.info(
                    f"AI分析任务[{task_id}] Agent 命中本地缓存结果，本次未发生模型调用且响应未携带token用量"
                )
            if cache_hit:
                # 缓存命中说明本次没有发生新的模型调用，逐轮明细同样丢弃
                # （与 token 防翻倍口径一致）
                llm_turns_payload = []
                candidate_repo_summary = []
            # Schema 校验前先做保守清洗：部分模型未被 --output-schema 真实约束，
            # 会输出 schema 外字段或把 evidence 写成对象数组，清洗后再校验可挽救此类结果。
            parsed_result, sanitize_actions = TicketAiResultSchemaUtil.sanitize_result_payload(
                parsed_result, schema_payload
            )
            if sanitize_actions:
                logger.info(f"AI分析任务[{task_id}] 分析结果已按 schema 清洗: {sanitize_actions}")
            normalized_token_usage = cls._normalize_token_usage(token_usage_payload)
            normalized = cls._normalize_analysis_result(
                result_payload=parsed_result,
                ticket=ticket,
                mapping=mapping,
                version_key=version_key,
            )
            if not cls._validate_analysis_result_schema(parsed_result, schema_payload):
                error_code = "AI_WORKER_RESULT_INVALID"
                # 输出具体违规字段，避免只留笼统信息导致需要人工比对 result.json 定位。
                schema_violations = cls._collect_schema_violations(parsed_result, schema_payload)
                violation_summary = "; ".join(schema_violations[:10])
                failure_message = "AI Agent 返回的分析结果未通过 JSON Schema 校验"
                if violation_summary:
                    failure_message = f"{failure_message}: {violation_summary}"
                # Schema 校验失败时模型调用已真实发生，保留已提取的 token 用量。
                cls._log_task_step(
                    task_id,
                    "FAIL",
                    failure_message,
                    error_code=error_code,
                    violations=schema_violations,
                )
                # 失败终态写前先提交，关闭取消检查开启的读事务（读集含 ticket 行），
                # 避免置败 UPDATE 叠在旧读集上撞 1020。
                db.commit()
                raise ValueError(failure_message)

            # 结果写回前基于最新数据重读工单（1020 根因修复核心）：派发前事务已切断，
            # 内存里的 ticket 是派发前快照；写回链路（update_ticket_sync + 消息/RCA/
            # 快照/事件）会 UPDATE ticket 行，若沿旧快照的读集写回，Agent 执行期间
            # snow_pull 等同步链路对该行的提交会让 MariaDB RR 下 UPDATE 撞 1020
            # "Record has changed since last read"。重读后本事务读集只覆盖写回
            # 短暂窗口，与同步链路撞行的概率趋近于零；兜底重试见 _persist_success_result
            # 调用处的 except 段。
            fresh_ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id)
            if fresh_ticket is None:
                error_code = "AI_TICKET_NOT_FOUND"
                failure_message = "工单在分析执行期间被删除，结果无法写回"
                cls._log_task_step(task_id, "FAIL", failure_message, error_code=error_code)
                db.commit()
                raise ValueError(failure_message)
            ticket = fresh_ticket

            # 先用成功指纹占位，再执行消息、RCA、快照和事件写回，确保并发重复任务只有
            # 一个事务可以进入成功写回流程。唯一约束冲突时，当前任务直接取消。
            request_fingerprint = str(getattr(task, "request_fingerprint", "") or "").strip()
            if request_fingerprint:
                winner = TicketAiDao.get_successful_task_by_request_fingerprint(db, request_fingerprint)
                if winner and winner.task_id != task.task_id:
                    db.rollback()
                    cls._finish_duplicate_task_without_writeback(db, task, winner, audit_execution_id)
                    return
                try:
                    task.success_fingerprint = request_fingerprint
                    db.flush()
                except IntegrityError:
                    db.rollback()
                    winner = TicketAiDao.get_successful_task_by_request_fingerprint(db, request_fingerprint)
                    if winner and winner.task_id != task.task_id:
                        cls._finish_duplicate_task_without_writeback(db, task, winner, audit_execution_id)
                        return
                    raise
            cls._log_task_step(task_id, "PERSIST", "写回工单与 RCA 结果")
            # raw_output 仅保留摘要级输出；原始 Agent 响应中可能包含大体积日志上下文
            # 或 Codex --json 的 JSONL 事件流，完整内容以工作区 result.json /
            # 分析结果结构化字段为准，Token 用量经 token_usage 字段单独入库。
            # 写回创建者归属任务提交人（执行线程无登录态，用提交人占位）。
            # 1020/1213 兜底重试（12-11 两单 1020 复盘）：重读 ticket 已把读集窗口压到
            # 最短，但理论上写回瞬间仍可能与同步链路撞行（MariaDB 1020）或撞死锁
            # （1213）。这里精确捕获这两类 OperationalError，rollback 后重跑一次
            # （_persist_success_result 按主键幂等 upsert/插入，重跑前 ticket 对象
            # 会再次重读），失败直接上抛走通用失败终态。
            try:
                cls._persist_success_result(
                    db,
                    task,
                    ticket,
                    normalized,
                    result_text or raw_stdout,
                    cls._submission_user_placeholder(task),
                )
            except OperationalError as persist_exc:
                if not cls._is_row_conflict_error(persist_exc):
                    raise
                logger.warning(
                    f"AI分析任务[{task_id}] 结果写回撞行冲突（1020/1213），回滚后重试一次: {persist_exc}"
                )
                db.rollback()
                retried_ticket = TicketDao.get_ticket_by_id_sync(db, ticket.ticket_id)
                if retried_ticket is None:
                    raise
                ticket = retried_ticket
                cls._persist_success_result(
                    db,
                    task,
                    ticket,
                    normalized,
                    result_text or raw_stdout,
                    cls._submission_user_placeholder(task),
                )
            finished_at = datetime.now()
            # 缓存命中时状态描述明确提示"复用 Agent 缓存结果"，让用户知道本次没有重新跑模型。
            cache_status_desc = "复用 Agent 缓存结果" if cache_hit else "分析成功"
            # 候选仓刷新摘要并入审计响应载荷（Agent 本轮真实执行的逐仓快照）；
            # 缓存命中已置空，避免把历史执行的快照重复记入本次审计。
            audit_response_payload = dict(response_payload or response_dump)
            if candidate_repo_summary:
                audit_response_payload["candidateRepoSummary"] = candidate_repo_summary
            if repo_resolution:
                audit_response_payload["repoResolution"] = repo_resolution
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.SUCCESS.value,
                status_desc=cache_status_desc,
                finished_at=finished_at,
                analysis_result=normalized,
                raw_output=(result_text or raw_stdout or "")[:5000],
                command_line=f"agent:{agent_code}",
                input_token_count=(normalized_token_usage or {}).get("input_token_count"),
                output_token_count=(normalized_token_usage or {}).get("output_token_count"),
                total_token_count=(normalized_token_usage or {}).get("total_token_count"),
                # ref 解析事实落任务表（缓存命中也保留：解析是本次执行的事实）
                resolved_branch_name=str((repo_resolution or {}).get("resolvedBranchName") or "") or None,
                resolved_ref_type=str((repo_resolution or {}).get("resolvedRefType") or "") or None,
                resolved_ref_source=str((repo_resolution or {}).get("resolvedRefSource") or "") or None,
            )
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="success",
                provider_code=requested_provider_code or None,
                model_name=worker_model_override or None,
                base_url=(str(selected_provider.base_url or "").strip() or None) if selected_provider else None,
                response_payload=audit_response_payload,
                response_text=result_text or raw_stdout,
                # 缓存命中不写 token_usage：本次审计记录代表一次未发生的调用，
                # 真实消耗以首次尝试的失败/中断审计记录为准，避免统计翻倍。
                token_usage=None if cache_hit else token_usage_payload,
            )
            db.commit()
            # 逐轮 LLM 明细落库（独立会话旁路，失败只告警）：放在主事务提交后，
            # 避免写失败影响分析结果落库；模型名用任务级 worker_model_override
            # （Codex 逐轮事件无 model 字段）。本方法跑在后台工作线程（无事件循环），
            # 用同步桥接版驱动独立会话异步写入。
            if llm_turns_payload:
                TicketAiCallAuditService.write_llm_turn_records_sync(
                    ticket_id=ticket.ticket_id,
                    diagnosis_task_id=str(task_id),
                    llm_turns=llm_turns_payload,
                    model_name=str(worker_model_override or ""),
                )
            TicketSimilarityCaseService.enqueue_index_for_ticket(ticket.ticket_id)
            # AI 摘要参与向量文本（aiSummary 字段），分析结果提交后刷新 symptom 向量，
            # 避免向量哈希过期导致相似工单不可用；幂等刷新走后台独立会话，失败只告警。
            TicketVectorRefreshService.submit_ticket_vector_refresh(ticket.ticket_id, source="ai_analysis")
            # 历史案例自动关联（阶段四）：结构化结论向量化（scope=analysis_conclusion），
            # 后续新工单分析时检索历史结论注入 similarAnalysis；后台独立会话失败只告警。
            TicketAiConclusionVectorService.submit_vectorize_conclusion(ticket.ticket_id, normalized)
            # ---- 拆分链路分流：主任务规划轮 / 层级任务终态回调 ----
            # 主任务（无 parent_task_id）且下发过规划轮契约时，本任务的成功产物是
            # slice_plan_result.json（manifest 概要，写回时已存 analysis_result），
            # 此处读取并分流：拆分 → 创建子任务派发；不拆 → 回落普通单任务分析。
            # 层级任务（子任务/汇总任务）在终态写回后聚合主任务状态或回填产物。
            task_parent_id_after = getattr(task, "parent_task_id", None)
            if not task_parent_id_after and isinstance((task.analysis_context or {}), dict) and (
                task.analysis_context or {}
            ).get("sliceRole") == "planning":
                # 重新读取主任务行（写回链路已更新 analysis_result），交给规划分流
                fresh_parent = TicketAiDao.get_task_by_id(db, task_id)
                if fresh_parent is not None:

                    action = TicketAiSliceService.handle_planning_result(db, fresh_parent, queue_task=cls.queue_task)
                    if action == "sliced":
                        # 已拆分派发：主任务进入子任务执行中，规划轮到此完成。
                        cls._log_task_step(task_id, "SLICE", "规划轮完成，已拆分派发子任务")
                        return
                    # 回落单任务：直接用规划轮已缓存的工作区重新排队普通分析
                    # （清掉规划契约标记，避免回落轮再次进入本分支）
                    plan_ctx = fresh_parent.analysis_context if isinstance(fresh_parent.analysis_context, dict) else {}
                    plan_ctx.pop("sliceRole", None)
                    TicketAiDao.update_task(db, task_id, {"analysis_context": plan_ctx})
                    db.commit()
                    cls._log_task_step(task_id, "SLICE", "规划轮完成，不满足拆分条件，回落单任务分析")
                    cls.queue_task_after_active(task_id)
                    return
            else:
                TicketAiSliceService.finalize_task_terminal(db, task, queue_task=cls.queue_task_after_active)
            cls._finalize_sync_publish_after_ai(
                db,
                ticket_id=ticket.ticket_id,
                status=TicketAiAnalysisStatus.SUCCESS.value,
                task_id=task_id,
                result_payload=normalized,
                follow_up_override=follow_up_override,
            )
            TicketNotifyService.send_ticket_notification(
                db,
                ticket,
                title="工单AI分析结果通知",
                status="success",
                message="AI分析已完成",
                detail=f"task_id={task_id}, version_id={task.version_id}",
                notify_config=notify_config,
                stage="ai_analysis",
            )

            cls._log_task_step(task_id, "DONE", "AI 分析任务完成")
            return
        except Exception as exc:
            failure_code = error_code or "AI_ANALYSIS_EXECUTION_ERROR"
            failure_message = failure_message or str(exc)
            cls._log_task_step(
                task_id,
                "ERROR",
                "AI 分析任务执行失败",
                error_code=failure_code,
                error=failure_message,
            )
            logger.exception(f"AI分析任务[{task_id}] 执行失败")
            # 持久化阶段可能已经触发数据库 flush 失败，必须先回滚才能继续写入失败终态；
            # 否则 SQLAlchemy 会拒绝后续状态更新，任务会长期停留在“执行中”。
            db.rollback()
            cls._mark_task_status(
                db,
                task_id,
                status=TicketAiAnalysisStatus.FAILED.value,
                status_desc="分析失败",
                error_code=failure_code,
                error_message=failure_message,
                finished_at=datetime.now(),
                command_line=f"agent:{agent_code}",
            )
            # 失败结果写入消息流：前端AI分析记录无论成败都完整展示（终态消息写入失败不影响主流程）
            task_for_message = locals().get("task") or TicketAiDao.get_task_by_id(db, task_id)
            if "ticket" in locals() and ticket:
                failure_detail = str(failure_message or "").strip() or "执行异常，请查看任务历史获取详情"
                cls._write_terminal_ai_message(
                    db,
                    task=task_for_message,
                    ticket_id=ticket.ticket_id,
                    task_status=TicketAiAnalysisStatus.FAILED.value,
                    content=f"AI 分析失败：{failure_code}\n{failure_detail}",
                    error_message=f"{failure_code}: {failure_message}",
                )
            cls._update_execution_record(
                db,
                audit_execution_id,
                status="failed",
                error_code=failure_code,
                provider_code=locals().get("requested_provider_code") or None,
                model_name=locals().get("worker_model_override") or None,
                base_url=(
                    str(selected_provider.base_url or "").strip() or None
                    if "selected_provider" in locals() and selected_provider
                    else None
                ),
                response_payload=response_payload or None,
                response_text=result_text or raw_stdout or raw_stderr,
                token_usage=token_usage_payload,
                error_message=failure_message,
            )
            db.commit()
            failed_task = TicketAiDao.get_task_by_id(db, task_id)
            if failed_task is not None:
                TicketAiSliceService.finalize_task_terminal(db, failed_task, queue_task=cls.queue_task_after_active)
            # 失败前已发生的逐轮 LLM 调用落审计（消耗真实，审计要完整）：
            # failure_llm_turns 在 Agent 结构化失败分支提取，其他异常路径无该变量。
            failure_llm_turns = locals().get("failure_llm_turns") or []
            if failure_llm_turns and "ticket" in locals() and ticket:
                TicketAiCallAuditService.write_llm_turn_records_sync(
                    ticket_id=ticket.ticket_id,
                    diagnosis_task_id=str(task_id),
                    llm_turns=failure_llm_turns,
                    model_name=str(locals().get("worker_model_override") or ""),
                )

            if "ticket" in locals() and ticket:
                cls._finalize_sync_publish_after_ai(
                    db,
                    ticket_id=ticket.ticket_id,
                    status=TicketAiAnalysisStatus.FAILED.value,
                    task_id=task_id,
                    error_message=failure_message,
                    follow_up_override=follow_up_override,
                )
            if "ticket" in locals() and ticket:
                TicketNotifyService.send_ticket_notification(
                    db,
                    ticket,
                    title="工单AI分析结果通知",
                    status="failed",
                    message="AI分析执行失败",
                    detail=f"task_id={task_id}, error={failure_message}",
                    notify_config=notify_config,
                    stage="ai_analysis",
                )
            return

    # ---- AI 结果回帖手动补发（2026-09 阶段二）----

    REPLY_RESEND_ALLOWED_STATUSES = {
        TicketAiAnalysisStatus.SUCCESS.value,
        TicketAiAnalysisStatus.FAILED.value,
    }

    @classmethod
    def resend_result_reply_services(
        cls,
        db: Session,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        手动补发 AI 分析结果回帖到工单群话题。

        面向"分析已完成但结果未回帖"的任务（锚点丢失的历史工单、回帖发送失败、
        当时配置未开启等场景）；不重新执行分析，直接读取任务持久化结果渲染发送。
        补发视为明确手动意图：跳过回帖总开关与 sendOn 时机匹配、跳过工单级幂等，
        但保留任务级幂等（已回帖过的任务拒绝重复补发）与无锚点策略判定。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param task_id: AI任务ID
        :param current_user: 当前登录用户
        :return: 补发结果
        """
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

        task = TicketAiDao.get_task_by_id(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在或已删除")
        if task.status not in cls.REPLY_RESEND_ALLOWED_STATUSES:
            return CrudResponseModel(
                is_success=False,
                message=f"任务状态为 {task.status}，仅分析成功或失败的任务支持补发回帖",
            )
        if TicketAiDao.is_result_replied(db, task_id):
            return CrudResponseModel(
                is_success=False,
                message="该任务结果已回帖过，无需补发；如需再次通知请重新提交分析",
            )
        config = TicketSyncConfigService.load_sync_config_sync(db)
        group_config = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
        raw_follow_up = (
            group_config.get("aiResultFollowUp")
            if isinstance(group_config.get("aiResultFollowUp"), dict)
            else {}
        )
        # 手动补发为明确意图：强制 enabled+sendOn=always（终态非取消即匹配），
        # 保留 replyInThread/template/noAnchorStrategy 等形式配置跟随当前全局配置。
        follow_up_config = {**raw_follow_up, "enabled": True, "sendOn": "always"}
        meta = TicketSyncGroupPushService.build_meta(
            ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        )
        result, _, _ = TicketSyncGroupPushService.send_ai_result_thread_reply(
            db,
            ticket=ticket,
            meta=meta,
            follow_up_config=follow_up_config,
            ai_task_status=str(task.status or ""),
            ai_task_id=task_id,
            ai_result_payload=task.analysis_result if isinstance(task.analysis_result, dict) else None,
            ai_error_message=str(getattr(task, "error_message", "") or ""),
            override="on",
            sync_scene=TicketSyncGroupPushService.resolve_sync_scene_from_meta(meta),
        )
        operator = cls._user_name(current_user) if current_user else "system"
        TicketDao.add_event_sync(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.AI_ANALYZED.value,
                operator_id=cls._user_id(current_user) if current_user else None,
                operator_name=operator,
                content=(
                    f"手动补发AI结果回帖: task_id={task_id}, "
                    f"{'成功' if result.get('successCount') else '未成功'}"
                    + (f", 原因={result.get('skipReason')}" if result.get("skipped") else "")
                ),
                create_time=datetime.now(),
            ),
        )
        db.commit()
        if bool(result.get("skipped")):
            return CrudResponseModel(
                is_success=False,
                message=f"回帖未发送: {result.get('skipReason') or '-'}",
            )
        success_count = int(result.get("successCount") or 0)
        if success_count <= 0:
            return CrudResponseModel(is_success=False, message="回帖发送失败，请检查群锚点与飞书凭证后重试")
        return CrudResponseModel(
            is_success=True,
            message=f"回帖已补发到 {success_count} 个群",
        )


    # ------------------------------------------------------------------
    # 批12 异步化：接口层异步主方法（语义与同步版逐行对照）。
    # 后台执行链（_run_task→_process_task，专用 ThreadPoolExecutor）保留同步版。
    # ------------------------------------------------------------------

    @classmethod
    async def _get_config_text_async(cls, db: AsyncSession, config_key: str, default: str) -> str:
        """
        获取系统参数文本值（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_key: 参数键名
        :param default: 默认值
        :return: 参数值
        """
        stmt = select(SysConfig).where(SysConfig.config_key == config_key).limit(1)
        config_row = (await db.execute(stmt)).scalars().first()
        if not config_row or config_row.config_value in (None, ""):
            return default
        return str(config_row.config_value).strip()

    @classmethod
    async def _get_config_int_async(cls, db: AsyncSession, config_key: str, default: int) -> int:
        """
        获取系统参数整数值（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param config_key: 参数键名
        :param default: 默认值
        :return: 整数值
        """
        raw_value = await cls._get_config_text_async(db, config_key, "")
        if not raw_value:
            return default
        try:
            return int(raw_value)
        except Exception:
            return default

    @classmethod
    async def _resolve_workspace_root_async(cls, db: AsyncSession) -> Path:
        """
        解析 AI 分析工作区根目录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 工作区根目录
        """
        raw_root = await cls._get_config_text_async(db, cls.CONFIG_WORKSPACE_ROOT, str(cls.DEFAULT_WORKSPACE_ROOT))
        root = Path(raw_root).expanduser()
        if not root.is_absolute():
            root = Path(__file__).resolve().parents[4] / root
        return root.resolve()

    @classmethod
    async def _resolve_project_name_async(cls, db: AsyncSession, project_id: int | None) -> str:
        """
        根据项目ID获取项目名称（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param project_id: 项目ID
        :return: 项目名称
        """
        if not project_id:
            return ""
        stmt = (
            select(HrmProject)
            .where(
                HrmProject.project_id == project_id,
                HrmProject.status == QtrDataStatusEnum.normal.value,
                HrmProject.del_flag == "0",
            )
            .limit(1)
        )
        project = (await db.execute(stmt)).scalars().first()
        return getattr(project, "project_name", "") or ""

    @classmethod
    async def _get_version_key_async(cls, db: AsyncSession, version_id: int | None) -> str:
        """按版本中心ID读取版本标识（异步主方法，语义与同步版一致）。"""
        version = await TicketVersionDao.get_version_by_id(db, version_id) if version_id else None
        return version.version_key if version else ""

    @classmethod
    async def _resolve_mapping_async(
        cls,
        db: AsyncSession,
        ticket: Ticket,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> TicketAiRepoMapping | None:
        """
        解析 AI 仓库映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket: 工单对象
        :param request: AI分析请求对象
        :return: 仓库映射对象
        """
        version_id = cls._resolve_version_id(ticket, request)
        if not version_id:
            return None
        if request and request.mapping_id:
            mapping = await TicketAiDao.get_repo_mapping_by_id_async(db, request.mapping_id)
            if (
                mapping
                and mapping.enabled
                and mapping.project_id == ticket.project_id
                and (mapping.version_id == version_id)
            ):
                return mapping
        if ticket.project_id:
            return await TicketAiDao.get_repo_mapping_by_project_and_version_id_async(
                db, ticket.project_id, version_id
            )
        return None

    @classmethod
    async def _resolve_log_pull_record_async(
        cls, db: AsyncSession, ticket_id: int, record_id: int | None = None
    ) -> TicketLogPullRecord | None:
        """
        解析用于 AI 分析的日志拉取记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param record_id: 指定日志记录ID
        :return: 日志拉取记录对象
        """
        if record_id:
            record = await TicketLogPullDao.get_record_by_id_async(db, record_id)
            if not record or record.ticket_id != ticket_id or record.status != "success":
                return None
            return record
        # AI 分析只使用已完成下载的日志，避免“最新”记录仍在拉取或已经失败时下发无效日志。
        return await TicketLogPullDao.get_latest_success_record_by_ticket_id_async(db, ticket_id)

    @classmethod
    async def _ensure_version_id_for_analysis_async(
        cls,
        db: AsyncSession,
        ticket: Ticket,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> tuple[int | None, TicketLogPullRecord | None]:
        """
        解析 AI 分析版本中心ID，缺失时尝试从日志拉取记录提取并回填（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket: 工单对象
        :param request: AI分析请求对象
        :return: 版本中心ID与用于分析的日志记录
        """
        selected_log_record = await cls._resolve_log_pull_record_async(
            db,
            ticket.ticket_id,
            request.log_pull_record_id if request else None,
        )
        version_id = cls._resolve_version_id(ticket, request)
        if version_id:
            return version_id, selected_log_record

        candidate_records: list[TicketLogPullRecord] = []
        if selected_log_record:
            candidate_records.append(selected_log_record)
        latest_success_record = await TicketLogPullDao.get_latest_success_record_by_ticket_id_async(
            db, ticket.ticket_id
        )
        if latest_success_record and all(record.id != latest_success_record.id for record in candidate_records):
            candidate_records.append(latest_success_record)

        for record in candidate_records:
            version_id = await TicketLogPullService.ensure_ticket_version_id_from_log_async(
                db, ticket.ticket_id, record.id
            )
            if version_id:
                refreshed_ticket = await TicketDao.get_ticket_by_id(db, ticket.ticket_id)
                if refreshed_ticket:
                    ticket.affected_version_id = refreshed_ticket.affected_version_id
                return version_id, record
        return None, selected_log_record or latest_success_record

    @classmethod
    async def _resolve_agent_code_async(cls, db: AsyncSession, requested_agent_code: str | None = None) -> str:
        """
        解析 AI 分析任务使用的 Agent 编码（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param requested_agent_code: 请求指定的 Agent 编码
        :return: Agent 编码
        """
        agent_model = cls._agent_model()
        requested_code = str(requested_agent_code or "").strip()
        if requested_code:
            agent = await AgentDao.get_agent_by_code(db, requested_code)
            return requested_code if agent else ""
        configured_agent_code = await cls._get_config_text_async(db, cls.CONFIG_AGENT_CODE, cls.DEFAULT_AGENT_CODE)
        if configured_agent_code and await AgentDao.get_agent_by_code(db, configured_agent_code):
            return configured_agent_code
        online_agent = (
            await db.execute(
                select(agent_model.agent_code)
                .where(
                    agent_model.del_flag == 1,
                    agent_model.status == 2,
                    agent_model.agent_code.isnot(None),
                    agent_model.agent_code != "",
                )
                .order_by(agent_model.agent_id)
                .limit(1)
            )
        ).first()
        if online_agent and online_agent[0]:
            return str(online_agent[0]).strip()
        return ""

    @classmethod
    async def _validate_agent_connected_async(
        cls, db: AsyncSession, requested_agent_code: str | None = None
    ) -> tuple[bool, str, str]:
        """
        校验 Agent 是否可用并返回解析后的编码（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param requested_agent_code: 请求指定的 Agent 编码
        :return: (是否可用, 错误信息, 解析后的编码)
        """
        resolved_code = await cls._resolve_agent_code_async(db, requested_agent_code)
        if resolved_code:
            agent = await AgentDao.get_agent_by_code(db, resolved_code)
            if agent:
                return True, "", resolved_code
            return False, "Agent配置不存在或已删除", ""
        return False, "没有可用的在线 Agent，请检查 Agent 连接或系统参数配置", ""

    @classmethod
    async def _resolve_log_analysis_options_async(
        cls,
        db: AsyncSession,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> dict[str, str]:
        """
        解析 AI 日志分析选项，手动请求优先，系统配置兜底（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param request: AI分析请求对象
        :return: 日志分析选项
        """
        configured_mode = await cls._get_config_text_async(
            db, cls.CONFIG_LOG_ANALYSIS_MODE, cls.DEFAULT_LOG_ANALYSIS_MODE
        )
        configured_strategy = await cls._get_config_text_async(
            db,
            cls.CONFIG_LOG_WINDOW_MISSING_STRATEGY,
            cls.DEFAULT_LOG_WINDOW_MISSING_STRATEGY,
        )
        return {
            "mode": cls._normalize_log_analysis_mode(
                request.log_analysis_mode if request and request.log_analysis_mode else configured_mode
            ),
            "windowMissingStrategy": cls._normalize_log_window_missing_strategy(
                request.log_window_missing_strategy
                if request and request.log_window_missing_strategy
                else configured_strategy
            ),
        }

    @classmethod
    async def _resolve_ai_provider_async(cls, db: AsyncSession, provider_code: str | None = None):
        """
        解析 AI Provider 配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param provider_code: Provider编码
        :return: Provider数据库对象或None
        """
        normalized_code = str(provider_code or "").strip()
        if not normalized_code:
            return None
        return await AiProviderDao.get_ai_provider_by_code_async(db, normalized_code)

    @classmethod
    async def _build_context_payload_async(
        cls,
        db: AsyncSession,
        ticket: Ticket,
        mapping: TicketAiRepoMapping,
        log_record: TicketLogPullRecord | None,
        request: TicketAiAnalysisRequestModel | None = None,
    ) -> dict[str, Any]:
        """
        构建 AI 分析上下文载荷（异步主方法，与同步版逐行对齐（嵌套结构））。
        :param db: 异步数据库会话
        :param ticket: 工单对象
        :param mapping: 仓库映射
        :param log_record: 日志拉取记录
        :param request: AI分析请求对象
        :return: 上下文载荷字典
        """
        ticket_payload = CamelCaseUtil.transform_result(ticket)
        timeline_payload = await TicketDao.get_timeline(db, ticket.ticket_id)
        latest_log_summary = await TicketLogPullService.get_latest_summary(db, ticket.ticket_id)
        messages_rows = await TicketDao.list_messages(db, ticket.ticket_id, 80)
        snapshots_rows = await TicketDao.list_snapshots(db, ticket.ticket_id, 10)
        messages_payload = CamelCaseUtil.transform_result(messages_rows)
        snapshots_payload = CamelCaseUtil.transform_result(snapshots_rows)
        search_text = " ".join(
            str(item)
            for item in [
                ticket.title,
                ticket.description,
                ticket.root_cause,
                ticket.solution,
                ticket.module_name,
                ticket.category_name,
            ]
            if item
        )
        similar_tickets = [
            item
            for item in await TicketEmbeddingService.search_tickets_async(db, search_text, 6)
            if item.get("ticketId") != ticket.ticket_id
        ][:5]
        # 历史案例自动关联（阶段四）：按当前工单症状检索历史 AI 分析结论（根因/修复建议），
        # 注入 similarAnalysis 供 AI 复用历史结论；检索失败/配置未启用返回空列表不影响主链路。
        # 必须走异步版方法：此前用 run_in_threadpool 把 AsyncSession 传进同步版，
        # 同步版内部 db.query 直接抛 'AsyncSession' object has no attribute 'query'
        # （2026-11-17 prod 复现，提交 AI 分析接口 500）。
        similar_analysis = await TicketAiConclusionVectorService.search_similar_conclusions_async(
            db,
            search_text,
            SIMILAR_ANALYSIS_MAX_ITEMS,
            ticket.ticket_id,
        )
        # 相似度检索的分页扫描曾用 expire_all() 清空会话身份映射（批9 内存优化，
        # 异步链路已改为只 expunge 页内向量记录），但这里仍保留防御刷新：
        # 方法链中任何 commit（如日志版本回填）都会让已载入实体过期，异步会话
        # 属性访问触发同步刷新直接抛 MissingGreenlet。
        await db.refresh(ticket)
        await db.refresh(mapping)
        if log_record is not None:
            try:
                await db.refresh(log_record)
            except Exception:
                # 记录在扫描间隙被删除时不阻断主流程，下方 log_record 分支会按
                # 属性缺省值降级。
                pass
        log_content_payload: dict[str, Any] | None = None
        source_log_view_mode = "stored"
        source_log_record_id: int | None = None
        log_options = await cls._resolve_log_analysis_options_async(db, request)
        request_begin_time, request_end_time = cls._resolve_request_log_time_range(request)
        has_request_time_window = bool(request_begin_time or request_end_time)
        if log_record:
            source_log_record_id = log_record.id
            try:
                log_query = TicketLogPullContentQueryModel(view_mode="stored")
                if has_request_time_window and log_options["windowMissingStrategy"] == "server_extract":
                    log_query = TicketLogPullContentQueryModel(
                        view_mode="original",
                        log_begin_time=request_begin_time,
                        log_end_time=request_end_time,
                    )
                log_content_model = await TicketLogPullService.get_log_pull_content_services_async(
                    db, log_record.id, log_query
                )
                if log_content_model:
                    log_text = cls._decode_log_text(log_content_model.text)
                    should_agent_extract_window = bool(
                        has_request_time_window
                        and log_options["windowMissingStrategy"] == "agent_extract"
                        and not log_text.strip()
                    )
                    log_content_payload = {
                        "recordId": log_content_model.record_id,
                        "viewBeginTime": log_content_model.view_begin_time,
                        "viewEndTime": log_content_model.view_end_time,
                        "viewSource": log_content_model.view_source,
                        "wholeArchiveMode": should_agent_extract_window
                        or not bool(log_content_model.view_begin_time or log_content_model.view_end_time),
                        "contentSummary": log_content_model.content_summary,
                        "matchedEntryCount": log_content_model.matched_entry_count,
                        "archiveEntryCount": log_content_model.archive_entry_count,
                        "storagePath": log_content_model.storage_path,
                        "commandResultUrl": log_content_model.command_result_url,
                        "text": cls._truncate_middle(log_text, cls.DEFAULT_CONTEXT_LOG_MAX_CHARS),
                        "textTruncatedForAi": len(log_text) > cls.DEFAULT_CONTEXT_LOG_MAX_CHARS,
                        "textOriginalCharCount": len(log_text),
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "serverExtractedForAi": bool(
                            has_request_time_window and log_options["windowMissingStrategy"] == "server_extract"
                        ),
                        "agentShouldExtractWindow": should_agent_extract_window,
                    }
                    source_log_view_mode = str(log_content_model.view_source or "stored")
                elif has_request_time_window:
                    log_content_payload = {
                        "recordId": log_record.id,
                        "viewBeginTime": None,
                        "viewEndTime": None,
                        "viewSource": "agent_extract",
                        "wholeArchiveMode": True,
                        "contentSummary": "数据库无已截取正文，AI 分析将由 Agent 按时间窗口从整包日志截取。",
                        "matchedEntryCount": 0,
                        "archiveEntryCount": getattr(log_record, "archive_entry_count", 0) or 0,
                        "storagePath": getattr(log_record, "storage_path", "") or "",
                        "commandResultUrl": getattr(log_record, "command_result_url", "") or "",
                        "text": "",
                        "textTruncatedForAi": False,
                        "textOriginalCharCount": 0,
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "agentShouldExtractWindow": True,
                    }
                    source_log_view_mode = "agent_extract"
            except Exception as exc:
                logger.warning(f"获取工单日志上下文失败: {exc}")
                if has_request_time_window:
                    log_content_payload = {
                        "recordId": log_record.id,
                        "viewBeginTime": None,
                        "viewEndTime": None,
                        "viewSource": "agent_extract_fallback",
                        "wholeArchiveMode": True,
                        "contentSummary": "服务端截取日志失败，AI 分析将降级为 Agent 按时间窗口从整包日志截取。",
                        "matchedEntryCount": 0,
                        "archiveEntryCount": getattr(log_record, "archive_entry_count", 0) or 0,
                        "storagePath": getattr(log_record, "storage_path", "") or "",
                        "commandResultUrl": getattr(log_record, "command_result_url", "") or "",
                        "text": "",
                        "textTruncatedForAi": False,
                        "textOriginalCharCount": 0,
                        "analysisMode": log_options["mode"],
                        "windowMissingStrategy": log_options["windowMissingStrategy"],
                        "requestedBeginTime": request_begin_time,
                        "requestedEndTime": request_end_time,
                        "agentShouldExtractWindow": True,
                    }
                    source_log_view_mode = "agent_extract_fallback"
        elif has_request_time_window:
            log_content_payload = {
                "recordId": None,
                "viewBeginTime": None,
                "viewEndTime": None,
                "viewSource": "missing",
                "wholeArchiveMode": False,
                "contentSummary": "本次 AI 分析指定了日志时间窗口，但未关联日志拉取记录。",
                "matchedEntryCount": 0,
                "archiveEntryCount": 0,
                "storagePath": "",
                "commandResultUrl": "",
                "text": "",
                "textTruncatedForAi": False,
                "textOriginalCharCount": 0,
                "analysisMode": log_options["mode"],
                "windowMissingStrategy": log_options["windowMissingStrategy"],
                "requestedBeginTime": request_begin_time,
                "requestedEndTime": request_end_time,
            }
        # 版本号注入 mapping 下发载荷：Agent 端按版本号智能匹配分支/tag 依赖此字段，
        # 历史上 mapping 直接由 ORM transform，永远不含 versionKey，导致 Agent 的
        # "版本:" 提示词行与任务快照 versionKey 恒为空。恢复链路读 context.json 天然带回。
        mapping_payload = cls._json_safe_value(CamelCaseUtil.transform_result(mapping))
        version_key = await cls._get_version_key_async(db, mapping.version_id)
        if version_key:
            mapping_payload["versionKey"] = version_key
        return {
            "ticket": ticket_payload,
            "timeline": cls._json_safe_value(CamelCaseUtil.transform_result(timeline_payload)),
            "messages": cls._json_safe_value(messages_payload),
            "snapshots": cls._json_safe_value(snapshots_payload),
            "latestSnapshot": cls._json_safe_value(snapshots_payload[0]) if snapshots_payload else None,
            "similarTickets": cls._json_safe_value(cls._slim_similar_tickets_for_ai(similar_tickets)),
            "similarAnalysis": cls._json_safe_value(similar_analysis),
            "latestLogPull": cls._json_safe_value(latest_log_summary),
            "sourceLogPull": cls._json_safe_value(log_content_payload),
            "mapping": mapping_payload,
            "sourceLogPullRecordId": source_log_record_id,
            "sourceLogViewMode": source_log_view_mode,
            "logAnalysisMode": log_options["mode"],
            "logWindowMissingStrategy": log_options["windowMissingStrategy"],
            "logRequestedBeginTime": request_begin_time,
            "logRequestedEndTime": request_end_time,
        }

    @classmethod
    async def _resolve_task_attempt_no_async(cls, task: TicketAiAnalysisTask) -> int:
        """
        解析任务当前已有的调用尝试序号（异步主方法，语义与同步版一致）。
        首次创建的任务没有 attempt_of_task_id 记录，序号视为 1。
        :param task: AI 分析任务
        :return: 当前尝试次数
        """
        audit_execution_id = getattr(task, "audit_execution_id", None)
        if not audit_execution_id:
            return 1
        try:
            # 审计读取走循环感知工厂：本方法可能在派发循环（@机器人指令重试）等
            # 非主循环上执行，硬编码全局 AsyncSessionLocal 会跨循环 checkout
            async with loop_bound_session_factory()() as audit_db:
                execution = await AiTaskExecutionDao.get_ai_task_execution_by_id_async(
                    audit_db, int(audit_execution_id)
                )
                payload = getattr(execution, "request_payload", None) if execution else None
                if isinstance(payload, str):
                    payload = cls._loads(payload, {})
                if isinstance(payload, dict) and payload.get("attempt_of_task_id"):
                    return int(payload.get("attempt_no") or 1)
        except Exception as exc:
            logger.warning(f"解析任务尝试序号失败，按首次重试处理: task_id={task.task_id}, error={exc}")
        return 1

    @classmethod
    async def _record_reuse_event_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        reused_task: TicketAiAnalysisTask,
        request_fingerprint: str,
        current_user: CurrentUserModel,
    ) -> None:
        """
        记录一次“复用历史成功结果”事件（异步主方法，语义与同步版一致）。
        写失败只告警不影响幂等返回。
        :param db: 异步数据库会话
        :param ticket: 工单对象
        :param reused_task: 被复用的历史成功任务
        :param request_fingerprint: 本次请求指纹
        :param current_user: 当前登录用户
        :return: 无
        """
        try:
            await AiTaskExecutionDao.add_ai_task_execution_dao_async(
                db,
                cls._build_execution_payload(
                    task_type="ticket_ai_analysis",
                    task_name="工单AI分析",
                    source_type="ticket",
                    source_id=ticket.ticket_id,
                    source_ref=ticket.ticket_no or str(ticket.ticket_id),
                    request_payload={
                        "task_id": reused_task.task_id,
                        "ticket_id": ticket.ticket_id,
                        "request_fingerprint": request_fingerprint,
                        "reused_from_task_id": reused_task.task_id,
                        "reused_from_audit_execution_id": getattr(reused_task, "audit_execution_id", None),
                        "usage_state": "not_called",
                    },
                    status="reused",
                    created_by_id=cls._user_id(current_user),
                    created_by_name=cls._user_name(current_user),
                ),
            )
            await db.commit()
        except Exception as exc:
            await db.rollback()
            logger.warning(f"记录复用事件审计失败（不影响结果返回）: task_id={reused_task.task_id}, error={exc}")

    @classmethod
    async def _ensure_task_execution_record_async(
        cls,
        db: AsyncSession,
        task: TicketAiAnalysisTask,
        ticket: Ticket | None = None,
    ) -> int | None:
        """
        为工单 AI 任务补齐审计记录，并回写审计ID（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param task: AI任务
        :param ticket: 工单对象
        :return: 审计ID
        """
        if getattr(task, "audit_execution_id", None):
            return int(task.audit_execution_id)

        context_payload = (
            task.analysis_context if isinstance(task.analysis_context, dict) else cls._loads(task.analysis_context, {})
        )
        provider_code = str((context_payload or {}).get("selectedAiProviderCode") or "").strip() or None
        selected_provider = (
            await AiProviderDao.get_ai_provider_by_code_async(db, provider_code) if provider_code else None
        )
        model_name = str((context_payload or {}).get("selectedWorkerModel") or "").strip() or None
        if not model_name and selected_provider and str(selected_provider.default_model or "").strip():
            model_name = str(selected_provider.default_model).strip()

        execution = await AiTaskExecutionDao.add_ai_task_execution_dao_async(
            db,
            cls._build_execution_payload(
                task_type="ticket_ai_analysis",
                task_name="工单AI分析",
                source_type="ticket",
                source_id=int(getattr(ticket, "ticket_id", None) or task.ticket_id),
                source_ref=str(getattr(ticket, "ticket_no", "") or getattr(task, "ticket_id", "") or ""),
                provider_code=provider_code,
                model_name=model_name,
                base_url=(str(getattr(selected_provider, "base_url", "") or "").strip() or None),
                request_payload={
                    "task_id": task.task_id,
                    "ticket_id": task.ticket_id,
                    "version_id": task.version_id,
                    "agent_code": (context_payload or {}).get("selectedAgentCode"),
                },
                status="pending",
                created_by_id=getattr(task, "submitted_by_id", None),
                created_by_name=getattr(task, "submitted_by_name", None),
            ),
        )
        await TicketAiDao.update_task_async(
            db,
            task.task_id,
            {
                "audit_execution_id": execution.execution_id,
                "update_time": datetime.now(),
            },
        )
        task.audit_execution_id = execution.execution_id
        return int(execution.execution_id)

    @classmethod
    async def _mark_task_status_async(cls, db: AsyncSession, task_id: int, **fields: Any) -> None:
        """
        落库任务状态与附加字段（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param task_id: 任务主键
        :param fields: 状态与附加字段
        :return: 无
        """
        await TicketAiDao.update_task_async(db, task_id, fields)

    @classmethod
    async def _update_execution_record_async(
        cls,
        db: AsyncSession,
        execution_id: int | None,
        *,
        status: str | None = None,
        response_payload: dict[str, Any] | None = None,
        response_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> None:
        """
        更新审计执行记录（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param execution_id: 审计记录ID
        :param status: 执行状态
        :param response_payload: 响应载荷
        :param response_text: 响应文本
        :param token_usage: Token用量
        :param error_message: 错误信息
        :return: 无
        """
        if not execution_id:
            return
        update_data: dict[str, Any] = {}
        if status is not None:
            update_data["status"] = status
        if response_payload is not None:
            update_data["request_payload"] = cls._compact_execution_payload(
                cls._json_safe_value(response_payload)
            )
        if response_text is not None:
            update_data["response_text"] = cls._truncate_execution_text(response_text)
        if token_usage is not None:
            update_data["token_usage"] = cls._json_safe_value(token_usage)
        if error_message is not None:
            update_data["error_message"] = cls._truncate_execution_text(error_message)
        if not update_data:
            return
        await AiTaskExecutionDao.edit_ai_task_execution_dao_async(db, int(execution_id), update_data)

    @classmethod
    async def list_repo_mapping_services_async(cls, db: AsyncSession, query: TicketAiRepoMappingQueryModel):
        """
        查询工单 AI 仓库映射列表（异步主方法，语义与同步版一致：保持 ORM 实体分页）。
        :param db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        stmt = await TicketAiDao.build_repo_mapping_stmt_async(query)

        def decorate(
            rows: list[TicketAiRepoMapping], version_map: dict[int, TicketVersion]
        ) -> list[TicketAiRepoMappingResponseModel]:
            items = [TicketAiRepoMappingListItem(mapping=row, version=version_map.get(row.version_id)) for row in rows]
            return [
                TicketAiRepoMappingResponseModel(
                    mapping_id=item.mapping.mapping_id,
                    project_id=item.mapping.project_id,
                    project_name=item.mapping.project_name,
                    version_id=item.mapping.version_id,
                    repo_url=item.mapping.repo_url,
                    branch_name=item.mapping.branch_name,
                    local_repo_path=item.mapping.local_repo_path,
                    workspace_root=item.mapping.workspace_root,
                    worker_command=item.mapping.worker_command,
                    is_default=item.mapping.is_default,
                    enabled=item.mapping.enabled,
                    remark=item.mapping.remark,
                    extra_data=item.mapping.extra_data,
                    create_by=item.mapping.create_by,
                    update_by=item.mapping.update_by,
                    create_time=item.mapping.create_time,
                    update_time=item.mapping.update_time,
                    version_name=item.version.version_name if item.version else "",
                    version_key=item.version.version_key if item.version else "",
                )
                for item in items
            ]

        # 先取当前页（或全量）实体，再按实体上的版本ID批量查版本中心
        if query.is_page:
            total = (
                await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))
            ).scalar() or 0
            rows = (
                (await db.execute(stmt.offset((query.page_num - 1) * query.page_size).limit(query.page_size)))
                .scalars()
                .all()
            )
        else:
            rows = (await db.execute(stmt)).scalars().all()
        version_ids = {row.version_id for row in rows if row.version_id}
        version_map: dict[int, TicketVersion] = {}
        if version_ids:
            version_rows = (
                (await db.execute(select(TicketVersion).where(TicketVersion.version_id.in_(version_ids))))
                .scalars()
                .all()
            )
            version_map = {version.version_id: version for version in version_rows}
        if query.is_page:
            return PageResponseModel(
                rows=decorate(rows, version_map),
                page_num=query.page_num,
                page_size=query.page_size,
                total=total,
                has_next=total > query.page_num * query.page_size,
            )
        return decorate(rows, version_map)

    @classmethod
    def _normalize_mapping_repo_url(cls, repo_url: str | None) -> tuple[str, bool]:
        """
        归一仓库映射的 repoUrl 为 HTTP 形式（保存时落库，与 Agent 端运行时归一互补）。
        :param repo_url: 原始仓库地址。
        :return: (归一后地址, 是否发生了改写)。
        """
        text = str(repo_url or "").strip()
        if not text:
            return text, False
        scp_match = re.match(r"^git@([^:/]+):(.+)$", text)
        if scp_match:
            return f"http://{scp_match.group(1)}/{scp_match.group(2)}", True
        if text.startswith("ssh://"):
            return text.replace("ssh://", "http://", 1), True
        return text, False

    @classmethod
    async def _check_repo_mapping_conflict_async(
        cls, db: AsyncSession, project_id: int, version_id: int, exclude_mapping_id: int | None = None
    ) -> str:
        """
        保存前校验项目+版本的映射唯一性（与唯一键 uk_ticket_ai_repo_mapping_project_version 同口径，含停用记录）。
        :param db: 异步数据库会话
        :param project_id: 项目ID
        :param version_id: 版本中心ID
        :param exclude_mapping_id: 编辑场景排除自身的主键，新增传 None
        :return: 冲突时返回友好提示文案，无冲突返回空字符串
        """
        conflict = await TicketAiDao.get_repo_mapping_by_project_version_any_async(
            db, project_id, version_id, exclude_mapping_id
        )
        if not conflict:
            return ""
        status_text = "启用" if conflict.enabled else "停用"
        return (
            f"该项目的此版本已存在仓库映射（分支 {conflict.branch_name or '-'}，当前{status_text}），"
            f"请直接编辑该条映射，不要重复添加"
        )

    @classmethod
    async def save_repo_mapping_services_async(
        cls,
        db: AsyncSession,
        mapping_object: TicketAiRepoMappingCreateModel | TicketAiRepoMappingUpdateModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        保存工单 AI 仓库映射（异步主方法，校验与分支语义与同步版一致）。
        :param db: 异步数据库会话
        :param mapping_object: 映射参数
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        now = datetime.now()
        payload = mapping_object.model_dump(exclude_none=True, by_alias=False)
        version = (
            await TicketVersionDao.get_version_by_id(db, int(payload["version_id"]))
            if payload.get("version_id")
            else None
        )
        if not version:
            return CrudResponseModel(is_success=False, message="请选择版本中心中的有效版本")
        payload["version_id"] = version.version_id
        payload["project_id"] = version.project_id
        payload["project_name"] = version.project_name
        payload["worker_command"] = payload.get("worker_command") or await cls._get_config_text_async(
            db, cls.CONFIG_WORKER_COMMAND, cls.DEFAULT_WORKER_COMMAND
        )
        # repoUrl 归一：SSH 形式（git@host:path / ssh://host/path）自动转 HTTP。
        # Agent 机器凭据管理器只存 HTTP 域凭证，SSH key 未在 GitLab 侧登记，
        # SSH 地址克隆必然 publickey 失败；归一后落库，后续克隆直接走 HTTP 凭证。
        normalized_url, url_changed = cls._normalize_mapping_repo_url(payload.get("repo_url"))
        if url_changed:
            payload["repo_url"] = normalized_url
            logger.info(f"仓库映射 repoUrl SSH 形式已自动归一为 HTTP: target={normalized_url}")
        payload["create_by"] = payload.get("create_by") or cls._user_name(current_user)
        payload["update_by"] = cls._user_name(current_user)
        payload["update_time"] = now
        try:
            if "mapping_id" in payload and payload["mapping_id"]:
                mapping = await TicketAiDao.get_repo_mapping_by_id_async(db, int(payload["mapping_id"]))
                if not mapping:
                    return CrudResponseModel(is_success=False, message="仓库映射不存在")
                payload.pop("mapping_id", None)
                # 唯一性预检：编辑时如果改绑到已有映射的版本，提前给出友好提示，避免 1062 裸抛。
                conflict = await cls._check_repo_mapping_conflict_async(
                    db, version.project_id, version.version_id, exclude_mapping_id=mapping.mapping_id
                )
                if conflict:
                    return CrudResponseModel(is_success=False, message=conflict)
                mapping.is_default = bool(payload.get("is_default"))
                if mapping.is_default:
                    await cls._mark_repo_default_if_needed_async(db, mapping, mapping.mapping_id)
                await TicketAiDao.update_repo_mapping_async(db, mapping.mapping_id, payload)
                await db.commit()
                return CrudResponseModel(is_success=True, message="更新成功")
            # 唯一性预检：同一项目+版本只允许一条映射（含停用记录），重复时提示走编辑而非裸抛数据库错误。
            conflict = await cls._check_repo_mapping_conflict_async(db, version.project_id, version.version_id)
            if conflict:
                return CrudResponseModel(is_success=False, message=conflict)
            payload["create_time"] = now
            mapping = TicketAiRepoMapping(**payload)
            await TicketAiDao.add_repo_mapping_async(db, mapping)
            if mapping.is_default:
                await cls._mark_repo_default_if_needed_async(db, mapping, mapping.mapping_id)
            await db.commit()
            return CrudResponseModel(is_success=True, message="新增成功")
        except IntegrityError as exc:
            # 并发窗口兜底：预检通过后仍可能撞唯一键，此时也不能把原始 SQL 错误透给前端。
            await db.rollback()
            logger.warning(f"仓库映射保存撞唯一键约束（预检后并发窗口）: {exc.orig if exc.orig else exc}")
            return CrudResponseModel(is_success=False, message="该项目+版本已存在仓库映射，请刷新列表后直接编辑")
        except Exception:
            await db.rollback()
            raise

    @classmethod
    async def delete_repo_mapping_services_async(cls, db: AsyncSession, mapping_id: int) -> CrudResponseModel:
        """
        删除工单 AI 仓库映射（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param mapping_id: 映射主键
        :return: 删除结果
        """
        mapping = await TicketAiDao.get_repo_mapping_by_id_async(db, mapping_id)
        if not mapping:
            return CrudResponseModel(is_success=False, message="仓库映射不存在")
        await TicketAiDao.delete_repo_mapping_async(db, mapping_id)
        await db.commit()
        return CrudResponseModel(is_success=True, message="删除成功")

    @classmethod
    async def get_task_list_services_async(
        cls, db: AsyncSession, ticket_id: int, query: TicketAiAnalysisTaskQueryModel
    ):
        """
        查询工单 AI 分析任务列表（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param query: 查询参数
        :return: 分页结果或列表
        """
        result = await TicketAiDao.list_ticket_tasks_async(db, ticket_id, query)
        if query.is_page:
            # AsyncPageUtil.paginate 的 rows 已是 CamelCase dict，直接补充版本标签。
            result.rows = await cls._attach_task_version_labels(db, list(result.rows))
            return result
        return await cls._attach_task_version_labels(db, list(result))



    # ------------------------------------------------------------------
    # 批12 异步化：create/retry/cancel/resend 入口（语义与同步版逐行对照）
    # ------------------------------------------------------------------

    @classmethod
    async def create_analysis_task_services_async(
        cls,
        db: AsyncSession,
        ticket_id: int,
        request: TicketAiAnalysisRequestModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        创建工单 AI 分析任务（异步主方法，流程与同步版逐行对齐）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param request: AI分析提交参数
        :param current_user: 当前登录用户
        :return: 创建结果
        """
        ticket = await TicketDao.get_ticket_by_id(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        version_id, log_record = await cls._ensure_version_id_for_analysis_async(db, ticket, request)
        if request.log_pull_record_id and not log_record:
            return CrudResponseModel(
                is_success=False,
                message="选择的日志记录不存在、不属于当前工单，或尚未下载成功",
            )
        if not version_id:
            return CrudResponseModel(
                is_success=False,
                message="未获取到版本中心记录，请先选择版本或确认日志中包含版本号",
            )
        mapping = await cls._resolve_mapping_async(db, ticket, request)
        auto_mapping_note = ""
        if not mapping:
            # 映射缺失自动派生（开关默认关）：与同步链路同口径，分支留空走智能匹配。
            version_key_for_auto = await cls._get_version_key_async(db, version_id)
            mapping, auto_reason = await cls._try_auto_create_mapping_async(
                db, ticket, version_id, version_key_for_auto
            )
            if not mapping:
                return CrudResponseModel(is_success=False, message="未找到可用的项目版本仓库映射，请先维护映射配置")
            if auto_reason == "created":
                auto_mapping_note = (
                    f"已按同项目既有映射自动创建版本 {version_key_for_auto or version_id} 的仓库映射"
                    "（分支留空，将由智能匹配自动解析）"
                )
        version_key = await cls._get_version_key_async(db, version_id)
        context_payload = await cls._build_context_payload_async(db, ticket, mapping, log_record, request)
        prompt_layers = await TicketPromptService.resolve_prompt_layers(db, ticket)
        # MCP 开关先落 context，再构建诊断注入：注入段落按本次 MCP 状态定稿
        # （MCP 关闭时注入知识正文摘要与关键字段摘录），重试沿用快照口径不漂移。
        # MCP 开关解析与同步链路同口径：显式传值优先，未传沿用上轮任务快照。
        context_payload["mcpEnabled"] = await cls._resolve_inherit_mcp_enabled_async(
            db, ticket.ticket_id, request
        )
        context_payload["forceRefresh"] = bool(request.force_refresh)
        # 诊断配置注入：异步路径同样解析（失败不阻断主链路）
        diag_injection_model = await cls._build_diag_injection_safe_async(db, ticket, context_payload)
        if diag_injection_model:
            context_payload["diagInjection"] = diag_injection_model
        # 候选仓库沿用诊断作用域解析，但不把服务端文件路径下发给 Agent。
        candidate_repos = await TicketDiagCodeRepoService.list_candidates_safe_async(
            db,
            project_id=ticket.project_id or 0,
            module_code=str(ticket.module_code or "").strip(),
            primary_repo_url=mapping.repo_url,
        )
        context_payload["candidateCodeRepos"] = [item.to_agent_payload() for item in candidate_repos]
        selected_prompt_templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(
            db, request.prompt_template_codes
        )
        if request.prompt_template_codes:
            context_payload["selectedPromptTemplateCodes"] = request.prompt_template_codes
        if selected_prompt_templates:
            context_payload["selectedPromptTemplates"] = selected_prompt_templates
        selected_provider = None
        selected_provider_code = str(request.ai_provider_code or "").strip()
        selected_executor = None
        requested_model_name = ""
        if selected_provider_code:
            selected_provider = await cls._resolve_ai_provider_async(db, selected_provider_code)
            if not selected_provider:
                return CrudResponseModel(is_success=False, message="未找到可用的AI Provider配置")
            selected_executor = cls._resolve_executor(selected_provider, request.executor)
            try:
                AiProviderCapabilityService.require_provider_eligibility(
                    selected_provider,
                    usage="ticket_analysis_worker",
                    executor=selected_executor,
                )
            except ValueError as exc:
                return CrudResponseModel(is_success=False, message=str(exc))
            context_payload["selectedAiProviderCode"] = selected_provider.provider_code
            context_payload["selectedAiProviderName"] = selected_provider.provider_name
            context_payload["selectedAiProviderPlatform"] = selected_provider.platform_code
            context_payload["selectedAiProviderProtocol"] = selected_provider.api_protocol
            requested_model_name = str(request.ai_model_name or "").strip()
            if requested_model_name:
                selected_model = await AiProviderModelDao.get_provider_model_by_id_async(
                    db, selected_provider.provider_id, requested_model_name
                )
                if not selected_model or not bool(selected_model.enabled):
                    return CrudResponseModel(
                        is_success=False,
                        message=f"模型[{requested_model_name}]不属于当前Provider的启用模型目录",
                    )
            context_payload["selectedWorkerModel"] = requested_model_name or selected_provider.default_model
            context_payload["selectedExecutor"] = selected_executor
            # 合并 Provider/模型级运行时配置，随 context 下发 Agent（异步链路）。
            runtime_config = await cls._build_worker_runtime_config_context(
                selected_provider, requested_model_name, db, selected_executor=selected_executor
            )
            if runtime_config:
                context_payload["workerRuntimeConfig"] = runtime_config
                logger.info(
                    f"工单 AI 分析运行时配置: provider={selected_provider_code}, "
                    f"model={context_payload['selectedWorkerModel']}, runtime_config={runtime_config}"
                )
            # 判断是否需要 resume
            resume_from_workspace_path: str | None = None
            if request.resume and selected_provider_code:
                last_task = await TicketAiDao.get_last_successful_task_by_ticket_async(db, ticket.ticket_id)
                if last_task:
                    last_ctx = last_task.analysis_context or {}
                    last_provider = str(last_ctx.get("selectedAiProviderCode") or "").strip()
                    last_provider_protocol = str(last_ctx.get("selectedAiProviderProtocol") or "").strip()
                    current_provider_protocol = str(selected_provider.api_protocol or "").strip().lower()
                    if last_provider == selected_provider_code and last_provider_protocol == current_provider_protocol:
                        last_ws = str(getattr(last_task, "workspace_path", "") or "").strip()
                        if last_ws:
                            resume_from_workspace_path = last_ws
                            logger.info(
                                f"工单 AI 分析 resume: ticket_id={ticket.ticket_id}, "
                                f"provider={selected_provider_code}, protocol={current_provider_protocol}, "
                                f"from={resume_from_workspace_path}"
                            )
            if not request.agent_code and str(selected_provider.preferred_agent_code or "").strip():
                provider_agent_code = str(selected_provider.preferred_agent_code).strip()
                context_payload["selectedAgentCode"] = (
                    provider_agent_code if await AgentDao.get_agent_by_code(db, provider_agent_code) else ""
                )
        if request.agent_code:
            context_payload["selectedAgentCode"] = request.agent_code
        if str(request.extra_instruction or "").strip():
            context_payload["extraInstruction"] = str(request.extra_instruction).strip()
        context_payload["promptLayers"] = prompt_layers
        schema_payload = cls._build_result_schema(ticket, mapping, version_key)
        workspace_root = await cls._resolve_workspace_root_async(db)
        task_id = snowIdWorker.get_id()
        workspace_dir = workspace_root / f"ticket_{ticket.ticket_id}" / f"task_{task_id}"
        task_context_payload = cls._build_task_context_snapshot(context_payload, request)

        # 附件识别文本注入（一期）：深度分析异步链路直接走识别编排；
        # 识别文本拼入最终提示词 → prompt_template 参与请求指纹，识别口径变化自然触发重分析。
        # 主开关关闭/无附件/识别失败时为空串，prompt 结构与历史版本一致。
        # 评论时间线（二期）：评论沟通脉络始终注入，评论图片识别文本按归属内联；
        # 主开关或 injectIntoAnalysis 关闭时时间线仍输出、图片只占位。
        ticket_image_info_text, ticket_comment_timeline_text = (
            await cls._resolve_image_info_for_analysis_async(db, ticket, context_payload)
        )
        if ticket_image_info_text:
            context_payload["imageInfoText"] = ticket_image_info_text
        if ticket_comment_timeline_text:
            context_payload["commentTimelineText"] = ticket_comment_timeline_text
        # 商家日志提示段：与同步链路同口径（按项目商家映射组装参数示例）。
        vendor_log_hint_text = await cls._build_vendor_log_hint_text_async(db, ticket.project_id)
        if vendor_log_hint_text:
            context_payload["vendorLogHintText"] = vendor_log_hint_text

        prompt_template = cls._build_prompt(
            "{workspace_path}",
            mapping,
            ticket,
            version_key=version_key,
            prompt_layers=prompt_layers,
            prompt_templates=selected_prompt_templates,
            extra_instruction=request.extra_instruction or "",
            log_analysis_mode=str(context_payload.get("logAnalysisMode") or "digest"),
            source_logs_path="{source_logs_path}",
            diag_injection=context_payload.get("diagInjection"),
            mcp_enabled=bool(context_payload.get("mcpEnabled")),
            image_info_text=ticket_image_info_text,
            comment_timeline_text=ticket_comment_timeline_text,
            vendor_log_hint_text=vendor_log_hint_text,
            result_schema=schema_payload,
        )
        # 最终提示词包含系统约束和用户选择，必须以最终文本参与指纹计算。
        request_fingerprint = cls._build_analysis_request_fingerprint(
            ticket=ticket,
            mapping=mapping,
            version_key=version_key,
            context_payload=context_payload,
            prompt_template=prompt_template,
            schema_payload=schema_payload,
            request=request,
            task_id=task_id,
        )
        task_context_payload["requestFingerprint"] = request_fingerprint

        if not request.force_refresh:
            successful_task = await TicketAiDao.get_successful_task_by_request_fingerprint_async(
                db, request_fingerprint
            )
            if successful_task:
                logger.info(
                    f"工单 AI 分析命中成功指纹，复用历史结果: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={successful_task.task_id}"
                )
                await cls._record_reuse_event_async(
                    db,
                    ticket=ticket,
                    reused_task=successful_task,
                    request_fingerprint=request_fingerprint,
                    current_user=current_user,
                )
                return CrudResponseModel(
                    is_success=True,
                    message="AI分析请求已命中，直接返回历史成功结果",
                    result=CamelCaseUtil.transform_result(successful_task),
                    outcome="reused",
                )
            active_task = await TicketAiDao.get_active_task_by_request_fingerprint_async(db, request_fingerprint)
            if active_task:
                logger.info(
                    f"工单 AI 分析命中执行中的请求，复用任务: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={active_task.task_id}"
                )
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )

        # 幂等命中不需要 Agent 在线；只有确实要创建新任务时才校验连接状态。
        agent_available, agent_error_message, resolved_agent_code = await cls._validate_agent_connected_async(
            db, str(context_payload.get("selectedAgentCode") or "").strip()
        )
        if not agent_available:
            return CrudResponseModel(is_success=False, message=agent_error_message)
        context_payload["selectedAgentCode"] = resolved_agent_code
        task_context_payload = cls._build_task_context_snapshot(context_payload, request)
        task_context_payload["requestFingerprint"] = request_fingerprint

        now = datetime.now()
        audit_execution = await AiTaskExecutionDao.add_ai_task_execution_dao_async(
            db,
            cls._build_execution_payload(
                task_type="ticket_ai_analysis",
                task_name="工单AI分析",
                source_type="ticket",
                source_id=ticket.ticket_id,
                source_ref=ticket.ticket_no or str(ticket.ticket_id),
                provider_code=(
                    selected_provider.provider_code if selected_provider else (selected_provider_code or None)
                ),
                model_name=requested_model_name or (selected_provider.default_model if selected_provider else None),
                base_url=(str(selected_provider.base_url or "").strip() or None) if selected_provider else None,
                request_payload={
                    "task_id": task_id,
                    "ticket_id": ticket.ticket_id,
                    "version_id": version_id,
                    "mapping_id": mapping.mapping_id,
                    "agent_code": context_payload.get("selectedAgentCode"),
                    "source_log_pull_record_id": context_payload.get("sourceLogPullRecordId"),
                    "prompt_template_codes": list(request.prompt_template_codes or []),
                },
                status="pending",
                created_by_id=cls._user_id(current_user),
                created_by_name=cls._user_name(current_user),
            ),
        )
        # 拆分链路开关（阶段三）：开启且本次带日志拉取记录时，主任务先走规划轮
        # （Agent 只下载日志出 manifest 概要，不跑取证），规划轮成功后按 manifest
        # 拆分子任务。无日志记录的分析（纯工单上下文）内容量不构成拆分意义，不走规划。
        slice_enabled = False
        try:

            slice_enabled = await TicketAiSliceService.is_slice_enabled_async(db) and bool(
                context_payload.get("sourceLogPullRecordId")
            )
        except Exception as slice_cfg_exc:
            logger.warning(f"工单 AI 分析拆分开关读取失败，按关闭处理: {slice_cfg_exc}")
        if slice_enabled:
            task_context_payload["sliceRole"] = "planning"
            logger.info(
                f"工单 AI 分析拆分链路启用，主任务走规划轮: ticket_id={ticket_id}, task_id={task_id}"
            )
        task = TicketAiAnalysisTask(
            task_id=task_id,
            ticket_id=ticket.ticket_id,
            project_id=ticket.project_id,
            mapping_id=mapping.mapping_id,
            version_id=version_id,
            project_name=await cls._resolve_project_name_async(db, ticket.project_id),
            repo_url=mapping.repo_url,
            branch_name=mapping.branch_name,
            local_repo_path=mapping.local_repo_path,
            workspace_root=str(workspace_root),
            workspace_path=str(workspace_dir),
            prompt_path=str(workspace_dir / "prompt.txt"),
            result_path=str(workspace_dir / "result.json"),
            command_line="",
            status=TicketAiAnalysisStatus.CREATED.value,
            status_desc="待执行",
            error_message=None,
            prompt_text=prompt_template,
            raw_output="",
            analysis_result=None,
            analysis_context=task_context_payload,
            audit_execution_id=audit_execution.execution_id,
            source_log_pull_record_id=context_payload.get("sourceLogPullRecordId"),
            source_log_view_mode=str(context_payload.get("sourceLogViewMode") or "stored"),
            request_fingerprint=request_fingerprint,
            success_fingerprint=None,
            # 新任务即为活跃任务：直接占活跃锁，同指纹并发创建由唯一索引兜底。
            active_lock=request_fingerprint,
            submitted_by_id=cls._user_id(current_user),
            submitted_by_name=cls._user_name(current_user),
            create_by=cls._user_name(current_user),  # type: ignore[arg-type]
            update_by=cls._user_name(current_user),  # type: ignore[arg-type]
            create_time=now,
            update_time=now,
        )
        try:
            await cls._mark_repo_default_if_needed_async(db, mapping)
            await TicketAiDao.add_task_async(db, task)
            # 实际创建新任务时，把用户本次分析的重点说明（追问内容）写入消息流，
            # 供 AI 分析记录区完整展示“我的追问 → AI分析”链路。
            # 协同消息链路已提前写入 question 消息（skip_question_message=True），此处不再重复。
            extra_instruction_text = str(request.extra_instruction or "").strip()
            if not request.skip_question_message and extra_instruction_text:
                await TicketDao.add_message(
                    db,
                    TicketMessage(
                        ticket_id=ticket.ticket_id,
                        role="user",
                        message_type="question",
                        content=extra_instruction_text,
                        reference_type="ai_analysis",
                        reference_id=task.task_id,
                        created_by_id=cls._user_id(current_user),
                        created_by_name=cls._user_name(current_user) or "system",
                        create_time=now,
                    ),
                )
            await TicketDao.add_event(
                db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.ANALYSIS.value,
                    operator_id=cls._user_id(current_user),
                    operator_name=cls._user_name(current_user),
                    content="提交AI分析任务",
                    event_data={
                        "task_id": task.task_id,
                        "mapping_id": mapping.mapping_id,
                        "version_id": version_id,
                        "repo_url": mapping.repo_url,
                        "branch_name": mapping.branch_name,
                        "agent_code": request.agent_code or None,
                        "ai_provider_code": selected_provider.provider_code if selected_provider else None,
                    },
                    create_time=now,
                ),
            )
            await db.commit()
            cls.queue_task(task.task_id)
            result = CamelCaseUtil.transform_result(task)
            # 自动派生映射时在提交消息中透出（与同步链路同口径）
            success_message = (
                "AI分析任务已提交；" + auto_mapping_note
                if auto_mapping_note
                else "AI分析任务已提交"
            )
            return CrudResponseModel(is_success=True, message=success_message, result=result, outcome="created")
        except IntegrityError:
            # 并发提交同一指纹：活跃锁唯一索引冲突。回滚后按幂等语义返回原活跃任务。
            await db.rollback()
            active_task = await TicketAiDao.get_active_task_by_request_fingerprint_async(db, request_fingerprint)
            if active_task:
                logger.info(
                    f"工单 AI 分析并发提交命中活跃锁，复用原任务: request_fingerprint={request_fingerprint}, "
                    f"task_id={active_task.task_id}"
                )
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )
            raise
        except Exception:
            await db.rollback()
            raise

    @classmethod
    async def retry_analysis_task_services_async(
        cls,
        db: AsyncSession,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        重新提交指定任务ID的 AI 分析任务（异步主方法，校验分支与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param task_id: 任务ID
        :param current_user: 当前登录用户
        :return: 重试结果
        """
        task = await TicketAiDao.get_task_by_id_async(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        ticket = await TicketDao.get_ticket_by_id(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        if task.status == TicketAiAnalysisStatus.PENDING_RECOVERY.value:
            # 恢复等待中的任务不允许重试：补交结果随时可能到达并自动写回，
            # 重新派发会与客户端仍在执行的 Worker 冲突；需要立即重跑请先取消。
            return CrudResponseModel(
                is_success=False,
                message="任务正在等待 Agent 补交结果自动恢复，请稍候；如需立即重新执行请先取消任务",
                result=CamelCaseUtil.transform_result(task),
            )
        if task.status == TicketAiAnalysisStatus.SUCCESS.value and task.analysis_result:
            await cls._record_reuse_event_async(
                db,
                ticket=ticket,
                reused_task=task,
                request_fingerprint=str(getattr(task, "request_fingerprint", "") or ""),
                current_user=current_user,
            )
            return CrudResponseModel(
                is_success=True,
                message="AI分析任务已完成，直接返回历史结果",
                result=CamelCaseUtil.transform_result(task),
                outcome="reused",
            )
        request_fingerprint = str(getattr(task, "request_fingerprint", "") or "").strip()
        if request_fingerprint:
            successful_task = await TicketAiDao.get_successful_task_by_request_fingerprint_async(
                db, request_fingerprint
            )
            if successful_task and successful_task.task_id != task.task_id:
                logger.info(
                    f"工单 AI 分析重试命中成功指纹，复用历史结果: ticket_id={ticket_id}, "
                    f"request_fingerprint={request_fingerprint}, task_id={successful_task.task_id}"
                )
                await cls._record_reuse_event_async(
                    db,
                    ticket=ticket,
                    reused_task=successful_task,
                    request_fingerprint=request_fingerprint,
                    current_user=current_user,
                )
                return CrudResponseModel(
                    is_success=True,
                    message="AI分析请求已命中，直接返回历史成功结果",
                    result=CamelCaseUtil.transform_result(successful_task),
                    outcome="reused",
                )
            active_task = await TicketAiDao.get_active_task_by_request_fingerprint_async(db, request_fingerprint)
            if active_task and active_task.task_id != task.task_id:
                return CrudResponseModel(
                    is_success=True,
                    message="相同AI分析请求已在执行中，直接返回原任务",
                    result=CamelCaseUtil.transform_result(active_task),
                    outcome="attached",
                )
        with cls._executor_lock:
            if task_id in cls._active_task_ids:
                return CrudResponseModel(is_success=False, message="当前AI分析任务正在执行中，请稍后重试")
        now = datetime.now()
        update_data: dict[str, Any] = {
            "update_by": cls._user_name(current_user),
            "update_time": now,
        }
        if task.status in (TicketAiAnalysisStatus.FAILED.value, TicketAiAnalysisStatus.CANCELED.value):
            # 重试=一次新的真实调用尝试：新建独立审计记录并关联到任务，
            # 原审计记录保持终态不可变，历次尝试的 token 与失败原因各自可追溯。
            prior_audit_id = getattr(task, "audit_execution_id", None)
            prior_attempt_no = await cls._resolve_task_attempt_no_async(task)
            new_audit_execution = await AiTaskExecutionDao.add_ai_task_execution_dao_async(
                db,
                cls._build_execution_payload(
                    task_type="ticket_ai_analysis",
                    task_name="工单AI分析",
                    source_type="ticket",
                    source_id=task.ticket_id,
                    # 来源引用与首次创建保持同一口径：优先业务工单号，工单号缺失时才回退系统ID，
                    # 避免重试审计的来源引用从 INC 编号变成纯数字 ticket_id。
                    source_ref=str(getattr(ticket, "ticket_no", "") or task.ticket_id),
                    provider_code=cls._resolve_task_provider_code(task),
                    model_name=cls._resolve_task_model_name(task),
                    request_payload={
                        "task_id": task.task_id,
                        "ticket_id": task.ticket_id,
                        "version_id": task.version_id,
                        "mapping_id": task.mapping_id,
                        "request_fingerprint": request_fingerprint or None,
                        "attempt_of_task_id": task.task_id,
                        "attempt_no": prior_attempt_no + 1,
                        "attempt_source": "retry",
                        "prior_audit_execution_id": prior_audit_id,
                    },
                    status="pending",
                    created_by_id=cls._user_id(current_user),
                    created_by_name=cls._user_name(current_user),
                ),
            )
            update_data.update(
                {
                    "status": TicketAiAnalysisStatus.CREATED.value,
                    "status_desc": "待重试",
                    "error_message": None,
                    "started_at": None,
                    "finished_at": None,
                    "success_fingerprint": None,
                    "audit_execution_id": int(new_audit_execution.execution_id),
                }
            )
        try:
            if (
                update_data.get("status") == TicketAiAnalysisStatus.CREATED.value
                and getattr(task, "parent_task_id", None)
            ):
                # 使用适配会话等待父行锁，不把 AsyncSession 传给同步聚合 DAO。
                await db.run_sync(TicketAiSliceService.reopen_parent_for_retry, int(task.parent_task_id))
            if update_data:
                await TicketAiDao.update_task_async(db, task_id, update_data)
            await TicketDao.add_event(
                db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.ANALYSIS.value,
                    operator_id=cls._user_id(current_user),
                    operator_name=cls._user_name(current_user),
                    content="重试AI分析任务",
                    event_data={
                        "task_id": task.task_id,
                        "origin_status": task.status,
                        "version_id": task.version_id,
                        "repo_url": task.repo_url,
                        "branch_name": task.branch_name,
                    },
                    create_time=now,
                ),
            )
            await db.commit()
            cls.queue_task(task_id)
            refreshed = await TicketAiDao.get_task_by_id_async(db, task_id)
            return CrudResponseModel(
                is_success=True,
                message="AI分析任务已重新提交",
                result=CamelCaseUtil.transform_result(refreshed or task),
                outcome="retried",
            )
        except Exception:
            await db.rollback()
            raise

    @classmethod
    async def cancel_analysis_task_services_async(
        cls,
        db: AsyncSession,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        协作式取消指定 AI 分析任务（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param task_id: 任务ID
        :param current_user: 当前登录用户
        :return: 取消结果
        """
        task = await TicketAiDao.get_task_by_id_async(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        if task.status not in (
            TicketAiAnalysisStatus.CREATED.value,
            TicketAiAnalysisStatus.RUNNING.value,
            TicketAiAnalysisStatus.PENDING_RECOVERY.value,
        ):
            return CrudResponseModel(
                is_success=True,
                message="任务已结束，无需取消",
                result=CamelCaseUtil.transform_result(task),
            )
        origin_status = task.status
        now = datetime.now()
        notify_agent_code = str((task.analysis_context or {}).get("selectedAgentCode") or "").strip() if isinstance(
            task.analysis_context, dict
        ) else ""
        if not notify_agent_code:
            notify_agent_code = await cls._resolve_agent_code_async(db, None)
        await cls._mark_task_status_async(
            db,
            task_id,
            status=TicketAiAnalysisStatus.CANCELED.value,
            status_desc="用户取消",
            error_message=f"任务由 {cls._user_name(current_user)} 手动取消",
            finished_at=now,
            command_line=task.command_line or "",
        )
        audit_execution_id = getattr(task, "audit_execution_id", None)
        await cls._update_execution_record_async(
            db,
            audit_execution_id,
            status="canceled",
            error_message=f"任务由 {cls._user_name(current_user)} 手动取消",
        )
        await TicketDao.add_event(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.ANALYSIS.value,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="取消AI分析任务",
                event_data={
                    "task_id": task.task_id,
                    "origin_status": task.status,
                    "version_id": task.version_id,
                },
                create_time=now,
            ),
        )
        # 取消结果写入消息流：AI分析记录无论成败/取消都完整展示（写入失败不影响取消主流程）。
        # 异步链路复用同步写入器（DAO add_message_sync 走同一会话，提交由下方 commit 统一完成）。
        cls._write_terminal_ai_message(
            db,
            task=task,
            ticket_id=ticket_id,
            task_status=TicketAiAnalysisStatus.CANCELED.value,
            content=f"AI 分析已取消（任务由 {cls._user_name(current_user)} 手动取消）",
        )
        await db.commit()
        logger.info(
            f"工单 AI 分析任务已取消: task_id={task_id}, ticket_id={ticket_id}, operator={cls._user_name(current_user)}"
        )

        def finalize_canceled_family(sync_db: Session) -> None:
            """在 AsyncSession 的同步适配会话内执行行锁与层级终态收尾。"""
            canceled_task = TicketAiDao.get_task_by_id(sync_db, task_id)
            if canceled_task is not None:
                TicketAiSliceService.finalize_task_terminal(
                    sync_db, canceled_task, queue_task=cls.queue_task_after_active
                )

        await db.run_sync(finalize_canceled_family)
        # 执行中的任务向 Agent 发送取消通知（协作式：Agent 尽力停止 Worker，
        # 通知失败不影响取消结果，Worker 迟到结果会被服务端丢弃写回）。
        if origin_status == TicketAiAnalysisStatus.RUNNING.value and notify_agent_code:
            cls._notify_agent_task_canceled(notify_agent_code, task_id)
        refreshed = await TicketAiDao.get_task_by_id_async(db, task_id)
        return CrudResponseModel(
            is_success=True,
            message="AI分析任务已取消",
            result=CamelCaseUtil.transform_result(refreshed or task),
        )

    @classmethod
    async def resend_result_reply_services_async(
        cls,
        db: AsyncSession,
        ticket_id: int,
        task_id: int,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        手动补发 AI 分析结果回帖到工单群话题（异步主方法）。

        补发视为明确手动意图：跳过回帖总开关与 sendOn 时机匹配、跳过工单级幂等，
        但保留任务级幂等（已回帖过的任务拒绝重复补发）与无锚点策略判定。
        群推送主编排（send_ai_result_thread_reply）依赖未迁移的同步域，
        该段经 run_in_threadpool 桥接（阶段5 迁移后拆除）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param task_id: AI任务ID
        :param current_user: 当前登录用户
        :return: 补发结果
        """
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

        task = await TicketAiDao.get_task_by_id_async(db, task_id)
        if not task or task.ticket_id != ticket_id:
            return CrudResponseModel(is_success=False, message="AI分析任务不存在")
        ticket = await TicketDao.get_ticket_by_id(db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在或已删除")
        if task.status not in cls.REPLY_RESEND_ALLOWED_STATUSES:
            return CrudResponseModel(
                is_success=False,
                message=f"任务状态为 {task.status}，仅分析成功或失败的任务支持补发回帖",
            )
        if await TicketAiDao.is_result_replied_async(db, task_id):
            return CrudResponseModel(
                is_success=False,
                message="该任务结果已回帖过，无需补发；如需再次通知请重新提交分析",
            )
        config = await TicketSyncConfigService.load_sync_config(db)
        group_config = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
        raw_follow_up = (
            group_config.get("aiResultFollowUp")
            if isinstance(group_config.get("aiResultFollowUp"), dict)
            else {}
        )
        # 手动补发为明确意图：强制 enabled+sendOn=always（终态非取消即匹配），
        # 保留 replyInThread/template/noAnchorStrategy 等形式配置跟随当前全局配置。
        follow_up_config = {**raw_follow_up, "enabled": True, "sendOn": "always"}
        meta = TicketSyncGroupPushService.build_meta(
            ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        )
        sync_scene = TicketSyncGroupPushService.resolve_sync_scene_from_meta(meta)

        def _send_via_sync_chain():
            # 群推送主编排仍为同步域（send_auto_group_message_once 依赖同步飞书外发），
            # 经线程池执行；桥接闭包内用独立同步会话重查工单，避免跨会话共享 ORM。
            with SessionLocal() as bridge_db:
                bridge_ticket = TicketDao.get_ticket_by_id_sync(bridge_db, ticket_id)
                if not bridge_ticket:
                    return {"skipped": True, "skipReason": "工单不存在或已删除"}
                result, _, _ = TicketSyncGroupPushService.send_ai_result_thread_reply(
                    bridge_db,
                    ticket=bridge_ticket,
                    meta=meta,
                    follow_up_config=follow_up_config,
                    ai_task_status=str(task.status or ""),
                    ai_task_id=task_id,
                    ai_result_payload=task.analysis_result if isinstance(task.analysis_result, dict) else None,
                    ai_error_message=str(getattr(task, "error_message", "") or ""),
                    override="on",
                    sync_scene=sync_scene,
                )
                return result

        result = await run_in_threadpool(_send_via_sync_chain)
        operator = cls._user_name(current_user) if current_user else "system"
        await TicketDao.add_event(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.AI_ANALYZED.value,
                operator_id=cls._user_id(current_user) if current_user else None,
                operator_name=operator,
                content=(
                    f"手动补发AI结果回帖: task_id={task_id}, "
                    f"{'成功' if result.get('successCount') else '未成功'}"
                    + (f", 原因={result.get('skipReason')}" if result.get("skipped") else "")
                ),
                create_time=datetime.now(),
            ),
        )
        await db.commit()
        if bool(result.get("skipped")):
            return CrudResponseModel(
                is_success=False,
                message=f"回帖未发送: {result.get('skipReason') or '-'}",
            )
        success_count = int(result.get("successCount") or 0)
        if success_count <= 0:
            return CrudResponseModel(is_success=False, message="回帖发送失败，请检查群锚点与飞书凭证后重试")
        return CrudResponseModel(
            is_success=True,
            message=f"回帖已补发到 {success_count} 个群",
        )
