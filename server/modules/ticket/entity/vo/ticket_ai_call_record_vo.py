"""工单AI调用明细 VO：调用链时间线与按工具聚合统计的响应契约。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class AiCallRecordModel(BaseModel):
    """
    工单AI调用明细模型（调用链时间线单行）。
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
        protected_namespaces=(),
    )

    id: str = Field(description="明细ID（雪花ID序列化为字符串，防前端精度丢失）")
    ticket_id: str = Field(description="工单ID（字符串，防精度丢失）")
    diagnosis_task_id: str = Field(default="", description="诊断任务ID")
    audit_execution_id: str | None = Field(default=None, description="关联审计执行ID（未回填时为空）")
    call_type: str = Field(default="mcp_tool", description="调用类型: mcp_tool/llm_turn")
    tool_name: str = Field(default="", description="MCP工具名")
    model_name: str = Field(default="", description="模型名（llm_turn 用）")
    call_seq: int = Field(default=0, description="任务内调用序号")
    result_status: str = Field(default="success", description="结果状态: success/failed/rejected")
    reject_reason: str = Field(default="", description="拒绝原因")
    error_code: str | None = Field(default=None, description="失败错误码")
    error_message: str | None = Field(default=None, description="失败信息")
    request_digest: str = Field(default="", description="请求参数摘要（JSON字符串，已截断脱敏）")
    result_summary: str = Field(default="", description="结果摘要（JSON字符串，仅状态与计数）")
    duration_ms: int = Field(default=0, description="耗时毫秒数")
    called_at: datetime | None = Field(default=None, description="调用时间")


class AiCallRecordTimelineModel(BaseModel):
    """
    调用链时间线响应：一次分析（或一个任务）的全部调用事件按时间排序。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    audit_execution_id: str | None = Field(default=None, description="审计执行ID")
    diagnosis_task_id: str = Field(default="", description="诊断任务ID")
    total: int = Field(default=0, description="明细总数")
    rows: list[AiCallRecordModel] = Field(default_factory=list, description="明细列表（called_at 升序）")


class AiToolCallStatModel(BaseModel):
    """
    按工具聚合统计单行。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    tool_name: str = Field(description="MCP工具名")
    total: int = Field(default=0, description="调用总次数")
    success: int = Field(default=0, description="成功次数")
    failed: int = Field(default=0, description="失败次数")
    rejected: int = Field(default=0, description="被拒次数")
    avg_duration_ms: int = Field(default=0, description="平均耗时毫秒数")


class AiToolCallStatResponseModel(BaseModel):
    """
    按工具聚合统计响应。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str | None = Field(default=None, description="工单ID（提供时为工单维度统计）")
    total_calls: int = Field(default=0, description="调用总次数")
    rows: list[AiToolCallStatModel] = Field(default_factory=list, description="按工具聚合列表")


class AiModelTurnStatModel(BaseModel):
    """
    按模型聚合统计单行（llm_turn）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    model_name: str = Field(description="模型名")
    turns: int = Field(default=0, description="LLM请求轮次数")
    input_tokens: int = Field(default=0, description="输入Token总量（含缓存命中）")
    output_tokens: int = Field(default=0, description="输出Token总量")


class AiModelTurnStatResponseModel(BaseModel):
    """
    按模型聚合统计响应。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str | None = Field(default=None, description="工单ID（提供时为工单维度统计）")
    total_turns: int = Field(default=0, description="LLM请求总轮次")
    total_input_tokens: int = Field(default=0, description="输入Token总量")
    total_output_tokens: int = Field(default=0, description="输出Token总量")
    rows: list[AiModelTurnStatModel] = Field(default_factory=list, description="按模型聚合列表")
