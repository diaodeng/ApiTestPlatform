from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query


class _TicketLimitQueryModel(BaseModel):
    """工单按需读取接口的数量参数基类。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    limit: int = Field(description="返回最近或最相似的数量")

    @model_validator(mode="after")
    def normalize_limit(self):
        """将数量限制在安全范围内，避免一次读取过多记录。"""
        try:
            self.limit = int(self.limit)
        except (TypeError, ValueError):
            self.limit = 5
        self.limit = min(max(self.limit, 1), 100)
        return self


@as_query
class TicketSimilarQueryModel(_TicketLimitQueryModel):
    """相似工单查询参数，默认返回 5 条。"""

    limit: int = Field(default=5, description="返回相似工单数量，默认5，最大100")


@as_query
class TicketMessagesPageQueryModel(_TicketLimitQueryModel):
    """协同消息按需查询参数，默认返回最近 20 条。"""

    limit: int = Field(default=20, description="返回最近消息数量，默认20，最大100")
    message_types: str | None = Field(
        default=None,
        description="按消息类型过滤，逗号分隔（如 question,analysis,conclusion）；为空时返回全类型（兼容旧行为）",
    )
    before_id: str | None = Field(
        default=None,
        description="向前翻页游标：只返回 ID 小于该值的消息（取上一页最早一条的 ID）；为空时从最新开始",
    )

    @model_validator(mode="after")
    def normalize_message_page_filters(self):
        """归一化类型白名单与游标：类型转小写去重，游标转 int 便于 ID 比较。"""
        types: list[str] = []
        for item in str(self.message_types or "").split(","):
            normalized = item.strip().lower()
            if normalized and normalized not in types:
                types.append(normalized)
        self.message_types = ",".join(types) if types else None
        normalized_before = str(self.before_id or "").strip()
        if normalized_before.isdigit():
            self.before_id = normalized_before
        else:
            self.before_id = None
        return self


@as_query
class TicketSnapshotsPageQueryModel(_TicketLimitQueryModel):
    """ACR 快照按需查询参数，默认返回最近 10 条。"""

    limit: int = Field(default=10, description="返回最近快照数量，默认10，最大100")


class TicketCustomerDisplayModel(BaseModel):
    """列表和详情共用的客户侧只读展示契约，不进入人工编辑模型。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    customer_external_status: str = Field(default="", description="客户外部状态原文或派生状态")
    resolution_business_time_left: str = Field(default="", description="Resolution SLA 剩余业务时间，保留零值")
    resolution_sla_fetched_at: str = Field(default="", description="Resolution SLA 最近成功刷新时间")


class TicketSimilarItemModel(BaseModel):
    """相似工单摘要白名单模型，禁止透出完整工单描述和扩展数据。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str
    ticket_no: str | None = None
    ticket_url: str | None = None
    title: str | None = None
    status: str | None = None
    project_name: str | None = None
    module_name: str | None = None
    # 候选工单归属的问题实例ID（字符串化防精度丢失），前端据此隐藏"归入同一问题"按钮
    issue_id: str | None = None
    issue_type_id: str | None = None
    issue_type_name: str | None = None
    problem_pattern_code: str | None = None
    problem_pattern_name: str | None = None
    customer_priority: str | None = None
    internal_priority: str | None = None
    severity: str | None = None
    root_cause_type: str | None = None
    solution_type: str | None = None
    resolution_code: str | None = None
    resolution_name: str | None = None
    root_cause: str | None = None
    solution: str | None = None
    score: float = 0.0
    semantic_score: float = 0.0
    keyword_score: float = 0.0
    exact_signal_score: float = 0.0
    context_score: float = 0.0
    match_type: str = "symptom"
    case_status: str = "none"
    match_reasons: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class TicketSimilarResponseModel(BaseModel):
    """相似工单查询响应 data 模型。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    status: str
    message: str = ""
    items: list[TicketSimilarItemModel] = Field(default_factory=list)
    symptom_tickets: list[TicketSimilarItemModel] = Field(default_factory=list)
    case_tickets: list[TicketSimilarItemModel] = Field(default_factory=list)


class TicketSuggestedReplyReferenceModel(BaseModel):
    """建议回复引用来源条目（相似已验证案例投影）。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str = ""
    ticket_no: str = ""
    title: str = ""
    score: float | None = None
    case_status: str = "verified"
    root_cause_summary: str = ""
    solution_summary: str = ""


class TicketSuggestedReplyModel(BaseModel):
    """建议回复生成响应 data 模型（回复文本 + 引用来源 + 生成元信息）。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    success: bool = True
    error_code: str = ""
    error_message: str = ""
    reply_text: str = ""
    references: list[TicketSuggestedReplyReferenceModel] = Field(default_factory=list)
    provider_code: str = ""
    model_name: str = ""
    token_usage: dict[str, Any] = Field(default_factory=dict)


class TicketMessagePageItemModel(BaseModel):
    """按需消息返回模型，主键统一序列化为字符串。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: str | None = None
    ticket_id: str | None = None
    role: str | None = None
    message_type: str | None = None
    content: str | None = None
    attachments: dict[str, Any] | list[dict[str, Any]] | None = None
    reference_type: str | None = None
    reference_id: str | None = None
    created_by_id: str | None = None
    created_by_name: str | None = None
    create_time: Any | None = None

    @field_validator("id", "ticket_id", "reference_id", "created_by_id", mode="before")
    @classmethod
    def serialize_message_ids(cls, value: Any) -> str | None:
        """将消息主键转换为字符串，避免前端整数精度丢失。"""
        return str(value) if value is not None else None


class TicketSnapshotPageItemModel(BaseModel):
    """按需快照返回模型，主键统一序列化为字符串。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: str | None = None
    ticket_id: str | None = None
    version: int | None = None
    summary: str | None = None
    root_cause: str | None = None
    solution: str | None = None
    prevention: str | None = None
    risk: str | None = None
    owner: str | None = None
    source_type: str | None = None
    source_id: str | None = None
    structured_data: dict[str, Any] | None = None
    created_by_id: str | None = None
    create_time: Any | None = None

    @field_validator("id", "ticket_id", "source_id", "created_by_id", mode="before")
    @classmethod
    def serialize_snapshot_ids(cls, value: Any) -> str | None:
        """将快照主键转换为字符串，避免前端整数精度丢失。"""
        return str(value) if value is not None else None


class TicketMessagesPageResponseModel(BaseModel):
    """协同消息按需查询响应 data 模型。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    items: list[TicketMessagePageItemModel] = Field(default_factory=list)
    limit: int
    has_more: bool = False


class TicketSnapshotsPageResponseModel(BaseModel):
    """ACR 快照按需查询响应 data 模型。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    items: list[TicketSnapshotPageItemModel] = Field(default_factory=list)
    limit: int
    has_more: bool = False


class TicketAiTokenSummaryModel(BaseModel):
    """工单 AI Token 汇总信息。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    input_token_count: int = 0
    output_token_count: int = 0
    total_token_count: int = 0
    task_count: int = 0
    success_task_count: int = 0


class TicketEditModel(BaseModel):
    """
    工单编辑回填模型，只包含编辑表单需要的字段。
    说明：
    - 主键与关联 ID 统一序列化为字符串，避免 BIGINT 超出 JavaScript 安全整数范围导致前端精度失真；
      更新接口的 TicketUpdateModel 按 Pydantic 宽松模式负责把字符串解析回整数。
    - 不包含消息、快照、相似工单、AI 提示词分层等编辑表单用不到的数据。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str
    ticket_no: str | None = None
    ticket_url: str | None = None
    title: str | None = None
    description: str | None = None
    original_description: str | None = None
    ai_translation: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    project_code: str | None = None
    merchant_name: str | None = None
    module_id: str | None = None
    module_name: str | None = None
    module_code: str | None = None
    category_id: str | None = None
    category_name: str | None = None
    issue_type_id: str | None = None
    issue_type_name: str | None = None
    status: str | None = None
    customer_priority: str | None = None
    internal_priority: str | None = None
    severity: str | None = None
    source: str | None = None
    reporter_id: str | None = None
    reporter_name: str | None = None
    current_assignee_id: str | None = None
    current_assignee_name: str | None = None
    first_line_assignee_id: str | None = None
    first_line_assignee_name: str | None = None
    internal_owner_id: str | None = None
    internal_owner_name: str | None = None
    is_problem: bool | None = None
    root_cause_type: str | None = None
    solution_type: str | None = None
    resolution_code: str | None = None
    resolution_name: str | None = None
    problem_pattern_code: str | None = None
    problem_pattern_name: str | None = None
    problem_pattern_verified: bool | None = None
    issue_id: str | None = None
    affected_version_id: str | None = None
    affected_version: str | None = None
    planned_fix_version_id: str | None = None
    planned_fix_version: str | None = None
    fixed_version_id: str | None = None
    fixed_version: str | None = None
    released_version_id: str | None = None
    released_version: str | None = None
    version_key: str | None = None
    root_cause: str | None = None
    solution: str | None = None
    tags: dict[str, Any] | list[str] | None = None
    extra_data: dict[str, Any] | None = Field(default=None, description="工单扩展上下文，编辑表单从中还原自动化配置")
    latest_log_pull: dict[str, Any] | None = None


class TicketSummaryModel(BaseModel):
    """工单轻量概览响应模型，只保留基础、版本、Issue、关系码和必要摘要。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: str
    ticket_no: str | None = None
    ticket_url: str | None = None
    title: str | None = None
    description: str | None = None
    original_description: str | None = None
    ai_translation: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    project_code: str | None = None
    merchant_name: str | None = None
    module_id: str | None = None
    module_name: str | None = None
    module_code: str | None = None
    # 问题分类（2026-10-08 起 app 详情“全部字段”视图需要；与编辑详情口径一致，ID 字符串化）
    category_id: str | None = None
    category_name: str | None = None
    status: str | None = None
    issue_type_id: str | None = None
    issue_type_name: str | None = None
    issue_id: str | None = None
    issue_no: str | None = None
    issue_title: str | None = None
    issue_relation_type: str | None = None
    issue_confirmed: bool | None = None
    issue: dict[str, Any] | None = None
    affected_version_id: str | None = None
    affected_version: str | None = None
    planned_fix_version_id: str | None = None
    planned_fix_version: str | None = None
    fixed_version_id: str | None = None
    fixed_version: str | None = None
    released_version_id: str | None = None
    released_version: str | None = None
    version_key: str | None = None
    customer_priority: str | None = None
    internal_priority: str | None = None
    severity: str | None = None
    root_cause_type: str | None = None
    solution_type: str | None = None
    resolution_code: str | None = None
    resolution_name: str | None = None
    problem_pattern_code: str | None = None
    problem_pattern_name: str | None = None
    is_problem: bool | None = None
    root_cause: str | None = None
    solution: str | None = None
    # 工单标签（JSON 列，2026-10-08 起透出给“全部字段”视图）
    tags: dict[str, Any] | list[str] | None = None
    source: str | None = None
    extra_data: dict[str, Any] | None = Field(default=None, description="工单扩展上下文，包含日志拉取回填提示")
    reporter_id: str | None = None
    reporter_name: str | None = None
    current_assignee_id: str | None = None
    current_assignee_name: str | None = None
    first_line_assignee_id: str | None = None
    first_line_assignee_name: str | None = None
    internal_owner_id: str | None = None
    internal_owner_name: str | None = None
    submit_time: Any | None = None
    started_at: Any | None = None
    # 首次响应时间与处理总耗时（2026-10-08 起补齐；web 端列表详情弹窗此前读不到 totalProcessSeconds）
    first_response_at: Any | None = None
    total_process_seconds: int | None = None
    resolved_at: Any | None = None
    closed_at: Any | None = None
    processed_at: Any | None = None
    released_at: Any | None = None
    verified_at: Any | None = None
    processing_conclusion_status: str | None = None
    # 系统审计字段（2026-10-08 起补齐，供“全部字段”视图展示）
    create_by: str | None = None
    create_time: Any | None = None
    update_by: str | None = None
    update_time: Any | None = None
    latest_log_pull: dict[str, Any] | None = None
    latest_ai_analysis: dict[str, Any] | None = None
    ai_token_summary: TicketAiTokenSummaryModel | None = None
    ai_prompt_layers: dict[str, Any] | None = None
    # 发起AI分析弹窗默认值注入（2026-12-06 起，不落库）：全局 logPullDefaults 摘要，
    # 前端弹窗 MCP 开关默认值的事实源；与全量详情 ticket_service 注入口径一致
    ticket_automation_defaults: dict[str, Any] | None = None
    # 当前工单自身的相似处理案例摘要；未形成案例时 case_status 为 none，前端据此展示确认入口
    similarity_case: "TicketSimilarityCaseSummaryModel | None" = None


class TicketSimilarityCaseSummaryModel(BaseModel):
    """当前工单相似处理案例摘要模型，仅透出案例确认所需的最小字段集。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    case_status: str = "none"
    case_source: str | None = None
    case_revision: int = 1
    reusable: bool = False
    root_cause_summary: str | None = None
    solution_summary: str | None = None
    evidence_summary: str | None = None
    investigation_summary: str | None = None
    verify_summary: str | None = None
    verified_by: str | None = None
    verified_at: Any | None = None
    rejected_by: str | None = None
    rejected_at: Any | None = None
    reject_reason: str | None = None
    last_index_status: str | None = None
    last_index_error: str | None = None
