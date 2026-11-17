"""POS 日志拉取下载环节分流派发（方案B：服务端链路不变，下载旁路分发给 Agent）。

背景（2026-11-17，AI 诊断 MCP 自助取证）：
- AI 自助拉取（pull_source_scene=ai_self_service）复用服务端 POS 日志拉取链路，
  下载产物只落服务端容器临时目录，AI（运行在 Agent 机器的 codex worker 沙箱）
  拿不到本地文件，检索优势用不上。
- 方案B：服务端提交/轮询/状态机/审计/凭证全链路原封不动，服务端照常下载；
  仅在拿到外部 db 地址（command_result_url）进入下载阶段时，若记录来自
  AI 自助场景（pull_source_scene=ai_self_service 且 diagnosis_task_id 非空），
  额外把下载分发给 Agent 执行，产物落 AI 任务工作区 evidence/pos/{recordId}/
  供 AI 本地检索。

行为口径（best-effort 旁路）：
- 派发为 fire-and-forget：不等待 Agent 下载完成（下载可达分钟级，不阻塞
  _process_download 所在同步线程池），仅记录派发结果；Agent 侧失败不影响
  服务端自身下载与状态机。
- 凭证不下发：Agent 收到的只有一次性下载 URL（外部平台 command_result_url），
  不含任何凭证。
- Web 正常拉取路径（非 ai_self_service 场景）零影响：条件不满足直接跳过。

线程模型：同步实现体（DB 查询 + 网关调用），调用方 _process_download 在
同步线程池中执行，天然安全；网关调用走 send_message_cross_process
（Celery worker 兼容：进程内直发失败回落本机 HTTP 网关）。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from module_qtr.util.agent_send_gateway import AgentResponseEnum, send_message_cross_process
from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

# 下发给 Agent 的请求类型（client_new/server/agent_server.py RequestTypeEnum.pos_pull_download）
POS_PULL_DOWNLOAD_REQUEST_TYPE = 12

# AI 自助拉取场景标识（MCP pull_pos_logs 创建记录时写入 pull_source_scene）
AI_SELF_SERVICE_SCENE = "ai_self_service"

# 派发等待超时（秒）：Agent 收到请求后立即返回"已受理"，真实下载在 Agent
# 侧异步进行，因此这里只需覆盖消息往返与 Agent 受理开销，不给分钟级余量
DISPATCH_TIMEOUT_SECONDS = 30


class TicketLogPullAgentDispatchService:
    """POS 日志拉取下载分流派发服务（服务端侧）。"""

    @classmethod
    def dispatch_download_to_agent(cls, db: Session, record_id: int) -> dict[str, Any] | None:
        """按 AI 自助场景把下载分发给 Agent（fire-and-forget，异常全吞）。

        实现过程：
        1. 加载拉取记录（轻量版，不含大列），校验分流条件：
           pull_source_scene=ai_self_service + diagnosis_task_id + command_result_url；
        2. 加载 AI 分析任务，取工单归属与 selectedAgentCode（回退默认 Agent 解析）；
        3. 组装消息（requestType=12，含一次性下载 URL 与任务定位信息，
           不含凭证与 workspace 绝对路径——Agent 侧用自己的 workspace 解析器定位）；
        4. 经 send_message_cross_process 发送（跨进程兼容），同步等待受理响应；
        5. 任何一步失败只记日志返回 None，绝不影响服务端自身下载链路。

        :param db: 同步数据库会话（_process_download 线程池域）
        :param record_id: 日志拉取记录ID
        :return: 派发摘要 dict（派发成功/失败均可读）；未触发分流返回 None
        """
        try:
            summary = cls._dispatch(db, record_id)
            if summary:
                logger.info(f"POS拉取下载分流派发完成: {json.dumps(summary, ensure_ascii=False)}")
            return summary
        except Exception as exc:
            # best-effort 旁路：派发失败（Agent 离线/网关异常/DB 异常）只告警，
            # 服务端自身下载照常进行
            logger.warning(f"POS拉取下载分流派发失败（跳过，不影响服务端下载）: record_id={record_id}, "
                           f"error={type(exc).__name__}: {exc}")
            return None

    @classmethod
    def _dispatch(cls, db: Session, record_id: int) -> dict[str, Any] | None:
        """派发实现体（异常由 dispatch_download_to_agent 统一兜底）。"""
        record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
        if record is None:
            return None
        # 分流条件：AI 自助场景 + 任务关联 + 已拿到外部下载地址。
        # Web 手工/自动化链路（scene 为空或其他值）不满足条件直接跳过，零影响。
        scene = str(record.pull_source_scene or "").strip()
        diagnosis_task_id = str(record.diagnosis_task_id or "").strip()
        result_url = str(record.command_result_url or "").strip()
        if scene != AI_SELF_SERVICE_SCENE or not diagnosis_task_id or not result_url:
            logger.info(
                f"POS拉取下载分流跳过（非AI自助场景或缺少必要字段）: record_id={record_id}, "
                f"scene={scene or '-'}, diagnosis_task_id={diagnosis_task_id or '-'}, "
                f"has_result_url={bool(result_url)}"
            )
            return None

        task_id_value = cls._parse_task_id(diagnosis_task_id)
        if task_id_value is None:
            logger.warning(f"POS拉取记录 diagnosis_task_id 无法解析为任务ID: record_id={record_id}, "
                           f"diagnosis_task_id={diagnosis_task_id}")
            return None
        task = TicketAiDao.get_task_by_id(db, task_id_value)
        if task is None:
            logger.warning(f"POS拉取记录关联的AI分析任务不存在: record_id={record_id}, "
                           f"task_id={task_id_value}")
            return None

        agent_code = cls._resolve_agent_code(db, task)
        if not agent_code:
            logger.warning(f"POS拉取下载分流未解析到可用Agent: record_id={record_id}, "
                           f"task_id={task_id_value}")
            return None

        message = cls._build_message(record, task)
        logger.info(
            f"下发POS拉取下载分流请求 | record_id={record_id}, task_id={task_id_value}, "
            f"ticket_id={record.ticket_id}, agent_code={agent_code}, "
            f"url={cls._mask_url(result_url)}, timeout={DISPATCH_TIMEOUT_SECONDS}s"
        )
        # send_message_cross_process 是协程；本方法处于同步线程池域（无运行中
        # 事件循环），用临时循环同步驱动，与 _notify_agent_task_canceled 同款桥接。
        response = asyncio.run(
            send_message_cross_process(agent_code, message, timeout_seconds=DISPATCH_TIMEOUT_SECONDS)
        )
        status_code = getattr(response, "status_code", None)
        dispatched = status_code == AgentResponseEnum.SUCCESS.value
        message_text = str(getattr(response, "message", "") or "")
        return {
            "recordId": record_id,
            "taskId": task_id_value,
            "ticketId": record.ticket_id,
            "agentCode": agent_code,
            "dispatched": dispatched,
            "statusCode": status_code,
            "message": message_text[:200],
        }

    @classmethod
    def _build_message(cls, record: Any, task: Any) -> dict[str, Any]:
        """组装下发消息（不含凭证与 workspace 路径，Agent 侧自行解析工作区）。"""
        selected_agent = ""
        context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        if context:
            selected_agent = str(context.get("selectedAgentCode") or "").strip()
        message: dict[str, Any] = {
            "requestType": POS_PULL_DOWNLOAD_REQUEST_TYPE,
            "command": "pos_pull_download",
            "recordId": int(record.id),
            "ticketId": int(record.ticket_id or 0),
            "taskId": int(task.task_id or 0),
            "resultUrl": str(record.command_result_url or "").strip(),
        }
        # 工单号/门店/POS 编号等定位信息供 Agent 侧 INDEX.md 展示与排障
        if selected_agent:
            message["selectedAgentCode"] = selected_agent
        return message

    @classmethod
    def _resolve_agent_code(cls, db: Session, task: Any) -> str:
        """解析派发目标 Agent：任务上下文 selectedAgentCode 优先，回退默认解析。"""
        selected = ""
        context = task.analysis_context if isinstance(task.analysis_context, dict) else {}
        if context:
            selected = str(context.get("selectedAgentCode") or "").strip()
        if selected:
            return selected
        # 延迟导入避免循环依赖（analysis_service 依赖本包其他服务）
        from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

        return TicketAiAnalysisService._resolve_agent_code(db, None)

    @staticmethod
    def _parse_task_id(diagnosis_task_id: str) -> int | None:
        """diagnosis_task_id 列为 String(32)，尝试解析为任务整型主键。"""
        try:
            return int(diagnosis_task_id)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _mask_url(url: str) -> str:
        """日志脱敏：一次性下载 URL 只保留路径段，去掉 query（可能含临时票据）。"""
        from urllib.parse import urlparse

        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
