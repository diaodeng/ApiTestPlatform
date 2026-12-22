"""工单AI调用审计子服务：MCP 回调链路统一埋点写入与查询聚合。

设计要点：
1. 独立会话写入（loop_bound_session_factory 循环感知工厂）：审计记录不能随
   业务事务回滚丢失（如拉取被预算拒绝时业务 rollback，但"被拒绝"这件事正是
   要审计的）；调用循环不固定，按当前事件循环自动选池防跨循环复用；
   审计写入失败只打日志，绝不反噬工具调用主流程。
2. 只存摘要：request_digest 递归截断脱敏，result_summary 只保留标量关键字段，
   日志正文/知识正文一律不入库（原文在任务工作区与既有业务表）。
3. 轮询折叠：get_pos_log_result 工具内部每5秒轮询 status 接口，轮询请求不逐次
   落明细，只在到达终态时回填对应 pull_pos_logs 记录的最终结果，避免明细噪音。
"""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.database import loop_bound_session_factory
from modules.ticket.dao.ticket_ai_call_record_dao import TicketAiCallRecordDao
from modules.ticket.entity.do.ticket_ai_call_record_do import TicketAiCallRecord
from utils.log_util import logger

# 摘要截断上限：单个字符串值 / 整个摘要 JSON
_DIGEST_VALUE_MAX_CHARS = 200
_DIGEST_JSON_MAX_CHARS = 4000
# 回填终态时最多回看的近期拉取记录数（用于按 recordId 匹配）
_POS_MATCH_LOOKBACK = 5


def _sanitize_value(value: Any, depth: int = 0) -> Any:
    """递归截断脱敏：字符串超长截断，dict/list 保留结构但限制深度，标量原样。"""
    if depth > 4:
        return "…"
    if isinstance(value, str):
        return value if len(value) <= _DIGEST_VALUE_MAX_CHARS else value[:_DIGEST_VALUE_MAX_CHARS] + "…"
    if isinstance(value, dict):
        return {str(k)[:64]: _sanitize_value(v, depth + 1) for k, v in list(value.items())[:20]}
    if isinstance(value, (list, tuple)):
        return [_sanitize_value(v, depth + 1) for v in list(value)[:20]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:_DIGEST_VALUE_MAX_CHARS]


def sanitize_digest(value: Any) -> str:
    """请求参数摘要：递归截断后序列化为 JSON 字符串（超长整体截断）。"""
    try:
        text = json.dumps(_sanitize_value(value), ensure_ascii=False, default=str)
    except Exception:
        text = str(value)
    return text if len(text) <= _DIGEST_JSON_MAX_CHARS else text[:_DIGEST_JSON_MAX_CHARS] + "…"


def summarize_result(result: Any) -> str:
    """结果摘要：仅保留 dict 中的标量字段（状态/计数/耗时等），不存正文。"""
    picked: dict[str, Any] = {}
    if isinstance(result, dict):
        for key, value in result.items():
            if isinstance(value, (int, float, bool)) or value is None:
                picked[str(key)[:64]] = value
            elif isinstance(value, str):
                picked[str(key)[:64]] = value[:_DIGEST_VALUE_MAX_CHARS]
            elif isinstance(value, list):
                picked[str(key)[:64]] = f"list[{len(value)}]"
            elif isinstance(value, dict):
                picked[str(key)[:64]] = f"dict[{len(value)}]"
            if len(picked) >= 10:
                break
    else:
        picked["value"] = _sanitize_value(result)
    return sanitize_digest(picked)


class McpToolCallAuditTracker:
    """单次 MCP 工具调用的审计跟踪器：收集结果状态，结束时独立会话落库。

    用法：`async with TicketAiCallAuditService.track_call(...) as audit:` 包住
    端点业务逻辑，在每个返回点显式调用 success/rejected/failed 之一；
    全部未调用（异常中断）时按 failed 兜底落库，保证审计完整性。
    """

    def __init__(self, ticket_id: int, tool_name: str, request_digest: str, task_id: str):
        self.ticket_id = ticket_id
        self.tool_name = tool_name
        self.request_digest = request_digest
        self.task_id = task_id
        self._start_monotonic = time.monotonic()
        self._status = ""
        self._reject_reason = ""
        self._error_message = ""
        self._error_code: str | None = None
        self._result_summary = ""
        self._finished = False

    def success(self, result: Any = None) -> None:
        """标记调用成功（result 为响应数据，自动提炼摘要）。"""
        self._status = "success"
        self._result_summary = summarize_result(result)

    def rejected(self, reason: str) -> None:
        """标记调用被拒绝（预算耗尽/鉴权失败/参数校验失败/越权等业务拒绝）。"""
        self._status = "rejected"
        self._reject_reason = str(reason or "")[:500]
        self._result_summary = ""

    def failed(self, message: str, error_code: str | None = None) -> None:
        """标记调用失败（执行异常/下游错误）。"""
        self._status = "failed"
        self._error_message = str(message or "")[:2000]
        self._error_code = error_code
        self._result_summary = ""

    def _duration_ms(self) -> int:
        return max(0, int((time.monotonic() - self._start_monotonic) * 1000))

    async def finish(self) -> None:
        """落库（幂等）：未显式标记状态时按 failed 兜底；审计失败不影响主流程。"""
        if self._finished:
            return
        self._finished = True
        if not self._status:
            self._status = "failed"
            self._error_message = "调用结果未标记（请求异常中断）"
        await TicketAiCallAuditService.write_call_record(
            ticket_id=self.ticket_id,
            diagnosis_task_id=self.task_id,
            tool_name=self.tool_name,
            request_digest=self.request_digest,
            result_status=self._status,
            duration_ms=self._duration_ms(),
            reject_reason=self._reject_reason,
            error_message=self._error_message,
            error_code=self._error_code,
            result_summary=self._result_summary,
        )


# 同步桥接引擎工厂：默认 None（按连接串新建临时引擎）；测试可注入复用引擎
_sync_bridge_engine_factory = None


class TicketAiCallAuditService:
    """工单AI调用审计服务：MCP 回调埋点写入、轮询终态回填、查询聚合。"""

    @classmethod
    def _extract_task_id_hint(cls, authorization: str | None) -> str:
        """从 Authorization 头尽力解析任务ID（不校验签名，仅用于审计归属）。"""
        if not authorization or not authorization.lower().startswith("bearer "):
            return ""
        try:
            from utils.ticket_diag_task_token_util import TicketDiagTaskTokenUtil

            return str(TicketDiagTaskTokenUtil.extract_task_id(authorization[7:].strip()) or "")
        except Exception:
            return ""

    @classmethod
    @asynccontextmanager
    async def track_call(
        cls,
        ticket_id: int,
        tool_name: str,
        request_digest: Any,
        authorization: str | None = None,
        task_id: str = "",
    ):
        """端点埋点上下文：yield 审计跟踪器，退出时幂等落库。

        :param ticket_id: 工单ID
        :param tool_name: AI 侧 MCP 工具名（与 client_new 注册名一致）
        :param request_digest: 请求参数（自动截断脱敏）
        :param authorization: Authorization 头（鉴权失败前也能归属任务）
        :param task_id: 已解析的任务ID（鉴权成功后可直接传入，跳过头解析）
        """
        tracker = McpToolCallAuditTracker(
            ticket_id=ticket_id,
            tool_name=tool_name,
            request_digest=sanitize_digest(request_digest),
            task_id=task_id or cls._extract_task_id_hint(authorization),
        )
        try:
            yield tracker
        except Exception as exc:
            # 请求异常中断：捕获真实异常信息供兜底落库使用，不吞异常（原样向调用方传播）
            tracker.failed(f"请求异常中断: {type(exc).__name__}: {str(exc)[:500]}")
            raise
        finally:
            await tracker.finish()

    @classmethod
    async def _resolve_audit_execution_id(cls, db: AsyncSession, diagnosis_task_id: str) -> int | None:
        """按任务ID回填审计执行ID：分析任务先于 MCP 调用创建，通常能查到。"""
        try:
            task_id_int = int(diagnosis_task_id)
        except (TypeError, ValueError):
            return None
        from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask

        stmt = select(TicketAiAnalysisTask.audit_execution_id).where(TicketAiAnalysisTask.task_id == task_id_int)
        row = (await db.execute(stmt)).first()
        return int(row[0]) if row and row[0] else None

    @classmethod
    async def write_call_record(
        cls,
        ticket_id: int,
        diagnosis_task_id: str,
        tool_name: str,
        request_digest: str,
        result_status: str,
        duration_ms: int,
        reject_reason: str = "",
        error_message: str = "",
        error_code: str | None = None,
        result_summary: str = "",
        call_type: str = "mcp_tool",
        model_name: str = "",
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        call_seq: int | None = None,
    ) -> None:
        """写入一条调用明细（独立会话立即提交；失败仅告警不抛出）。

        :param call_seq: 显式序号（llm_turn 用轮次号续接）；缺省按任务已有条数自动递增
        """
        try:
            # 独立会话走循环感知工厂：MCP 回调可能在非主循环被触发
            async with loop_bound_session_factory()() as session:
                audit_execution_id = await cls._resolve_audit_execution_id(session, diagnosis_task_id)
                if call_seq is None:
                    call_seq = await TicketAiCallRecordDao.count_by_task(session, diagnosis_task_id) + 1
                record = TicketAiCallRecord(
                    ticket_id=ticket_id,
                    diagnosis_task_id=diagnosis_task_id or "",
                    audit_execution_id=audit_execution_id,
                    call_type=call_type,
                    tool_name=tool_name,
                    model_name=model_name,
                    call_seq=call_seq,
                    result_status=result_status,
                    reject_reason=reject_reason,
                    error_code=error_code,
                    error_message=error_message or None,
                    request_digest=request_digest,
                    result_summary=result_summary,
                    duration_ms=duration_ms,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                )
                await TicketAiCallRecordDao.insert_record(session, record)
                await session.commit()
                logger.info(
                    f"MCP调用审计落库 tool={tool_name} ticket={ticket_id} task={diagnosis_task_id} "
                    f"status={result_status} duration={duration_ms}ms seq={call_seq}"
                )
        except Exception as exc:
            # 审计是旁路能力：任何写入失败都不影响工具调用本身
            logger.warning(f"MCP调用审计写入失败 tool={tool_name} ticket={ticket_id}: {exc}")

    @classmethod
    async def write_llm_turn_records(
        cls,
        ticket_id: int,
        diagnosis_task_id: str,
        llm_turns: list[dict],
        model_name: str = "",
        attempt_offset: int = 0,
    ) -> int:
        """批量落 Agent 回传的逐轮 LLM 请求明细（llm_turn 行，独立会话提交）。

        :param llm_turns: Agent 回传的逐轮列表 [{turnIndex, inputTokens, cachedInputTokens, outputTokens}]
        :param model_name: 任务级模型名（Codex 逐轮事件无 model 字段，用任务级回填）
        :param attempt_offset: 轮次序号偏移（补救重试轮在失败轮之后续接，避免序号重叠）
        :return: 实际落库条数
        """
        if not llm_turns:
            return 0
        written = 0
        for turn in llm_turns:
            if not isinstance(turn, dict):
                continue
            try:
                input_tokens = int(turn.get("inputTokens") or 0)
                output_tokens = int(turn.get("outputTokens") or 0)
                cached_tokens = int(turn.get("cachedInputTokens") or 0)
            except (TypeError, ValueError):
                continue
            try:
                turn_index = int(turn.get("turnIndex") or (written + 1))
            except (TypeError, ValueError):
                turn_index = written + 1
            # 摘要：缓存命中与轮次号（不存任何正文）
            summary = sanitize_digest(
                {
                    "turnIndex": turn_index,
                    "inputTokens": input_tokens,
                    "cachedInputTokens": cached_tokens if cached_tokens else None,
                    "outputTokens": output_tokens,
                }
            )
            await cls.write_call_record(
                ticket_id=ticket_id,
                diagnosis_task_id=diagnosis_task_id,
                tool_name="",
                request_digest="",
                result_status="success",
                duration_ms=0,
                result_summary=summary,
                call_type="llm_turn",
                model_name=model_name,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                # call_seq 用轮次号：工具调用与 LLM 轮次各自从 1 递增（call_type 隔离），
                # attempt_offset 供重试轮续接序号
                call_seq=attempt_offset + turn_index,
            )
            written += 1
        if written:
            logger.info(
                f"LLM逐轮明细落库 ticket={ticket_id} task={diagnosis_task_id} "
                f"model={model_name} turns={written} offset={attempt_offset}"
            )
        return written

    @classmethod
    async def write_llm_turn_records_with_engine(
        cls,
        db: AsyncSession,
        ticket_id: int,
        diagnosis_task_id: str,
        llm_turns: list[dict],
        model_name: str = "",
        attempt_offset: int = 0,
    ) -> int:
        """批量落逐轮明细（引擎由调用方提供）：核心写入逻辑，事务内逐条落库。

        与 write_llm_turn_records 的区别是不自行开关会话，供同步桥接版在
        临时引擎上复用；常规异步调用请用 write_llm_turn_records。
        """
        written = 0
        for turn in llm_turns:
            if not isinstance(turn, dict):
                continue
            try:
                input_tokens = int(turn.get("inputTokens") or 0)
                output_tokens = int(turn.get("outputTokens") or 0)
                cached_tokens = int(turn.get("cachedInputTokens") or 0)
            except (TypeError, ValueError):
                continue
            try:
                turn_index = int(turn.get("turnIndex") or (written + 1))
            except (TypeError, ValueError):
                turn_index = written + 1
            # 摘要：轮次号与缓存命中（不存任何正文）
            summary = sanitize_digest(
                {
                    "turnIndex": turn_index,
                    "inputTokens": input_tokens,
                    "cachedInputTokens": cached_tokens if cached_tokens else None,
                    "outputTokens": output_tokens,
                }
            )
            audit_execution_id = await cls._resolve_audit_execution_id(db, diagnosis_task_id)
            record = TicketAiCallRecord(
                ticket_id=ticket_id,
                diagnosis_task_id=diagnosis_task_id or "",
                audit_execution_id=audit_execution_id,
                call_type="llm_turn",
                tool_name="",
                model_name=model_name,
                call_seq=attempt_offset + turn_index,
                result_status="success",
                request_digest="",
                result_summary=summary,
                duration_ms=0,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            await TicketAiCallRecordDao.insert_record(db, record)
            written += 1
        if written:
            logger.info(
                f"LLM逐轮明细落库 ticket={ticket_id} task={diagnosis_task_id} "
                f"model={model_name} turns={written} offset={attempt_offset}"
            )
        return written

    @classmethod
    def write_llm_turn_records_sync(
        cls,
        ticket_id: int,
        diagnosis_task_id: str,
        llm_turns: list[dict],
        model_name: str = "",
        attempt_offset: int = 0,
    ) -> int:
        """write_llm_turn_records 的同步桥接版：供无事件循环的后台工作线程调用。

        AI 分析任务链路（_process_task）跑在专用 ThreadPoolExecutor 的同步上下文中，
        没有 running loop，这里用 asyncio.run 驱动异步写入（异步化铁律的例外场景：
        仅限无循环的纯后台线程，请求处理链路禁止调用本方法）。

        ⚠️不能复用全局 AsyncSessionLocal：全局引擎的连接池绑定在主线程/服务
        事件循环上，本方法运行在无循环的工作线程新建的临时循环里，跨 loop 复用
        连接必报 "attached to a different loop"（2026-11-19 E2E 实测）。因此这里
        每次创建用完即弃的临时引擎（NullPool 不持连接），写完即关。
        """
        if not llm_turns:
            return 0
        try:
            from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
            from sqlalchemy.pool import NullPool

            from config.database import SQLALCHEMY_ASYNC_DATABASE_URL

            async def _write() -> int:
                injected = _sync_bridge_engine_factory is not None
                if injected:
                    temp_engine = _sync_bridge_engine_factory()
                else:
                    temp_engine = create_async_engine(SQLALCHEMY_ASYNC_DATABASE_URL, poolclass=NullPool)
                try:
                    factory = async_sessionmaker(temp_engine, expire_on_commit=False)
                    async with factory() as session:
                        written = await cls.write_llm_turn_records_with_engine(
                            session,
                            ticket_id,
                            diagnosis_task_id,
                            llm_turns,
                            model_name=model_name,
                            attempt_offset=attempt_offset,
                        )
                        await session.commit()
                        return written
                finally:
                    # 注入的引擎归调用方所有，不 dispose；自建临时引擎用完即弃
                    if not injected:
                        await temp_engine.dispose()

            return asyncio.run(_write())
        except Exception as exc:
            logger.warning(f"LLM逐轮明细同步落库失败 ticket={ticket_id} task={diagnosis_task_id}: {exc}")
            return 0

    @classmethod
    async def update_pos_pull_outcome(
        cls,
        ticket_id: int,
        diagnosis_task_id: str,
        record_id: str,
        is_success: bool,
        status_desc: str,
        error_message: str | None,
    ) -> None:
        """轮询终态回填：把拉取最终结果写回对应 pull_pos_logs 明细（幂等）。

        get_pos_log_result 工具内部轮询 status 接口，轮询请求本身不落明细；
        仅在 is_finished=True 时找到对应创建记录并回填最终状态。
        """
        if not diagnosis_task_id:
            return
        try:
            # 独立会话走循环感知工厂：终态回填同理防跨循环复用
            async with loop_bound_session_factory()() as session:
                stmt = (
                    select(TicketAiCallRecord)
                    .where(
                        TicketAiCallRecord.diagnosis_task_id == diagnosis_task_id,
                        TicketAiCallRecord.tool_name == "pull_pos_logs",
                        TicketAiCallRecord.result_status == "success",
                    )
                    .order_by(TicketAiCallRecord.called_at.desc(), TicketAiCallRecord.id.desc())
                    .limit(_POS_MATCH_LOOKBACK)
                )
                rows = list((await session.execute(stmt)).scalars().all())
                target = None
                for row in rows:
                    try:
                        summary = json.loads(row.result_summary or "{}")
                    except Exception:
                        continue
                    if str(summary.get("recordId") or "") == str(record_id):
                        target = row
                        break
                if target is None:
                    logger.warning(
                        f"MCP POS拉取终态回填未找到匹配明细 ticket={ticket_id} record_id={record_id}"
                    )
                    return
                if not is_success:
                    target.result_status = "failed"
                    target.error_message = str(error_message or status_desc or "")[:2000] or None
                # 摘要追加终态信息（保留原 recordId 便于排查）
                try:
                    summary = json.loads(target.result_summary or "{}")
                except Exception:
                    summary = {}
                summary["finalStatus"] = str(status_desc or ("success" if is_success else "failed"))
                if error_message:
                    summary["errorMessage"] = str(error_message)[:_DIGEST_VALUE_MAX_CHARS]
                target.result_summary = sanitize_digest(summary)
                await session.commit()
        except Exception as exc:
            logger.warning(f"MCP POS拉取终态回填失败 ticket={ticket_id} record_id={record_id}: {exc}")
