"""工单AI调用明细 DO 实体。

一次工单AI分析（audit_execution_id 对应 sys_ai_task_execution 一条记录）产生的
所有调用事件各落一行：MCP 工具调用（call_type=mcp_tool，一期，服务端回调链路实时写入）
与 LLM 逐轮请求（call_type=llm_turn，二期由 Agent 回传）。
明细表只存摘要不存原文——参数/结果截断脱敏，原文在任务工作区与既有业务表（拉取/探查记录）中。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from config.database import Base
from config.sqlalchemy_types import long_text_type
from utils.snowflake import snowIdWorker


class TicketAiCallRecord(Base):
    """工单AI调用明细（ticket_ai_call_record）。"""

    __tablename__ = "ticket_ai_call_record"
    __table_args__ = (
        # 调用链视图：按审计执行ID取全部事件按时间排序
        Index("idx_ai_call_record_execution", "audit_execution_id", "called_at"),
        # 按工单聚合
        Index("idx_ai_call_record_ticket", "ticket_id"),
        # 按任务聚合（任务token鉴权上下文里只有task_id，先写task维度再回填execution）
        Index("idx_ai_call_record_task", "diagnosis_task_id"),
        # 按工具维度统计
        Index("idx_ai_call_record_tool", "call_type", "tool_name"),
        # 按模型维度统计（二期 llm_turn 行）
        Index("idx_ai_call_record_model", "call_type", "model_name"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, nullable=False, unique=True, default=snowIdWorker.get_id, comment="明细ID（雪花）"
    )
    ticket_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="工单ID")
    diagnosis_task_id: Mapped[str] = mapped_column(
        String(32), nullable=False, default="", comment="诊断任务ID（token中的taskId，字符串形式）"
    )
    audit_execution_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, comment="关联的AI审计执行ID（sys_ai_task_execution.execution_id），任务级回填"
    )
    call_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="mcp_tool", comment="调用类型: mcp_tool/llm_turn"
    )
    tool_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", comment="MCP工具名（llm_turn 为空串）"
    )
    model_name: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", comment="模型名（llm_turn 用，mcp_tool 为空串）"
    )
    call_seq: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="任务内调用序号（从1递增，用于还原调用链顺序）"
    )
    result_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="success", comment="结果状态: success/failed/rejected"
    )
    reject_reason: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", comment="拒绝原因（预算耗尽/鉴权失败/参数校验失败等）"
    )
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="失败错误码")
    error_message: Mapped[str] = mapped_column(Text, nullable=True, comment="失败信息（截断）")
    request_digest: Mapped[str] = mapped_column(
        long_text_type(), nullable=False, default="", comment="请求参数摘要（JSON字符串，截断脱敏，不存日志正文）"
    )
    result_summary: Mapped[str] = mapped_column(
        long_text_type(), nullable=False, default="", comment="结果摘要（JSON字符串，仅状态与关键计数，不存正文）"
    )
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="耗时毫秒数")
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="输入Token数（llm_turn 用）")
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="输出Token数（llm_turn 用）")
    called_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now, comment="调用时间")
