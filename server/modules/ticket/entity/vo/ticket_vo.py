from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query
from module_hrm.entity.vo.common_vo import QueryModel
from modules.ticket.enums.ticket_enums import TicketEventType, TicketStatus


class TicketBaseModel(BaseModel):
    """
    工单基础模型，用于新增、编辑和详情返回。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    ticket_id: int | None = None
    ticket_no: str | None = None
    ticket_url: str | None = Field(default=None, description="工单详情链接")
    title: str | None = Field(default=None, description="工单标题")
    description: str | None = Field(default=None, description="工单描述")
    project_id: int | None = Field(default=None, description="所属项目ID")
    project_name: str | None = Field(default=None, description="所属项目名称")
    project_code: str | None = Field(default=None, description="所属项目业务码")
    merchant_name: str | None = Field(default=None, description="所属项目名称（兼容历史字段 merchantName）")
    module_id: int | None = Field(default=None, description="所属模块ID")
    module_name: str | None = Field(default=None, description="所属模块名称")
    module_code: str | None = Field(default=None, description="所属模块业务码")
    need_log_pull: bool | None = Field(default=None, description="创建工单后是否自动拉取日志")
    log_pull_config: dict[str, Any] | None = Field(default=None, description="创建工单时的日志拉取配置")
    category_id: int | None = Field(default=None, description="问题分类ID")
    category_name: str | None = Field(default=None, description="问题分类名称")
    issue_type_id: str | None = Field(default=None, description="工单类型编码")
    issue_type_name: str | None = Field(default=None, description="工单类型名称")
    status: str | None = Field(default=TicketStatus.PENDING.value, description="当前状态")
    is_problem: bool | None = Field(default=None, description="是否真实问题")
    root_cause_type: str | None = Field(default=None, description="根因分类")
    solution_type: str | None = Field(default=None, description="解决方式")
    resolution_code: str | None = Field(default=None, description="关闭结果编码")
    resolution_name: str | None = Field(default=None, description="关闭结果名称")
    problem_pattern_code: str | None = Field(default=None, description="细分问题类型编码")
    problem_pattern_name: str | None = Field(default=None, description="细分问题类型名称")
    problem_pattern_confidence: int | None = Field(default=None, description="细分问题类型置信度，0-100")
    problem_pattern_source: str | None = Field(default=None, description="细分问题类型来源")
    problem_pattern_verified: bool | None = Field(default=None, description="细分问题类型是否人工确认")
    problem_pattern_verified_by: str | None = Field(default=None, description="细分问题类型确认人")
    problem_pattern_verified_at: datetime | None = Field(default=None, description="细分问题类型确认时间")
    issue_id: int | None = Field(default=None, description="归属问题实例ID")
    issue_no: str | None = Field(default=None, description="归属问题实例编号")
    issue_title: str | None = Field(default=None, description="归属问题实例标题")
    issue_relation_type: str | None = Field(default=None, description="问题实例归属类型")
    issue_confirmed: bool | None = Field(default=False, description="问题归因是否人工确认")
    affected_version_id: int | None = Field(default=None, description="问题发生版本中心ID")
    planned_fix_version_id: int | None = Field(default=None, description="计划修复版本中心ID")
    fixed_version_id: int | None = Field(default=None, description="实际修复版本中心ID")
    released_version_id: int | None = Field(default=None, description="实际发版版本中心ID")
    customer_priority: str | None = Field(default="P3", description="对方优先级")
    internal_priority: str | None = Field(default="P3", description="内部优先级")
    severity: str | None = Field(default=None, description="严重等级")
    source: str | None = Field(default=None, description="工单来源")
    reporter_id: int | None = Field(default=None, description="提单人ID")
    reporter_name: str | None = Field(default=None, description="提单人名称")
    current_assignee_id: int | None = Field(default=None, description="当前处理人ID")
    current_assignee_name: str | None = Field(default=None, description="当前处理人名称")
    first_line_assignee_id: int | None = Field(default=None, description="1线人员ID")
    first_line_assignee_name: str | None = Field(default=None, description="1线人员名称")
    internal_owner_id: int | None = Field(default=None, description="内部工单负责人ID")
    internal_owner_name: str | None = Field(default=None, description="内部工单负责人名称")
    root_cause: str | None = Field(default=None, description="最终根因")
    solution: str | None = Field(default=None, description="最终解决方案")
    submit_time: datetime | None = Field(default=None, description="工单业务提交时间")
    started_at: datetime | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    first_response_at: datetime | None = None
    processed_at: datetime | None = Field(default=None, description="首次形成处理结论时间")
    released_at: datetime | None = Field(default=None, description="实际发版时间")
    verified_at: datetime | None = Field(default=None, description="验证完成时间")
    total_process_seconds: int | None = None
    tags: dict[str, Any] | list[str] | None = Field(default=None, description="标签")
    extra_data: dict[str, Any] | None = Field(default=None, description="扩展上下文")
    ai_analysis: dict[str, Any] | None = Field(default=None, description="AI分析预留结果")
    create_by: str | None = None
    update_by: str | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None


class TicketCreateModel(TicketBaseModel):
    """
    新增工单模型。
    """

    ticket_no: str = Field(description="工单编号")
    title: str = Field(description="工单标题")


class TicketUpdateModel(TicketBaseModel):
    """
    编辑工单模型。
    """

    ticket_id: int = Field(description="工单ID")


@as_query
class TicketQueryModel(QueryModel):
    """
    工单列表查询模型。
    """

    handling_scope: Literal["required", "done", "unknown", "returned"] | None = Field(
        default=None, description="外部处理范围或历史回流筛选"
    )
    ticket_no: str | None = Field(default=None, description="工单编号")
    title: str | None = Field(default=None, description="工单标题")
    status: str | None = Field(default=None, description="当前状态")
    statuses: str | None = Field(default=None, description="当前状态多选，逗号分隔字符串")
    process_status: str | None = Field(default=None, description="工单处理状态")
    process_statuses: str | None = Field(default=None, description="工单处理状态多选，逗号分隔字符串")
    project_id: int | None = Field(default=None, description="所属项目ID")
    project_ids: str | None = Field(default=None, description="所属项目ID多选，逗号分隔字符串")
    module_id: int | None = Field(default=None, description="所属模块ID")
    module_ids: str | None = Field(default=None, description="所属模块ID多选，逗号分隔字符串")
    module_code: str | None = Field(default=None, description="所属模块业务码")
    module_codes: str | None = Field(default=None, description="所属模块业务码多选，逗号分隔字符串")
    category_id: int | None = Field(default=None, description="问题分类ID")
    issue_type_id: str | None = Field(default=None, description="工单类型编码")
    issue_type_ids: str | None = Field(default=None, description="工单类型编码多选，逗号分隔字符串")
    issue_type_name: str | None = Field(default=None, description="工单类型名称")
    is_problem: bool | None = Field(default=None, description="是否真实问题")
    is_problems: str | None = Field(default=None, description="是否真实问题多选，true/false 逗号分隔字符串")
    root_cause_type: str | None = Field(default=None, description="根因分类")
    root_cause_types: str | None = Field(default=None, description="根因分类多选，逗号分隔字符串")
    solution_type: str | None = Field(default=None, description="解决方式")
    solution_types: str | None = Field(default=None, description="解决方式多选，逗号分隔字符串")
    resolution_code: str | None = Field(default=None, description="关闭结果编码")
    resolution_codes: str | None = Field(default=None, description="关闭结果编码多选，逗号分隔字符串")
    resolution_name: str | None = Field(default=None, description="关闭结果名称")
    problem_pattern_code: str | None = Field(default=None, description="细分问题类型编码")
    problem_pattern_codes: str | None = Field(default=None, description="细分问题类型编码多选，逗号分隔字符串")
    problem_pattern_name: str | None = Field(default=None, description="细分问题类型名称")
    issue_id: int | None = Field(default=None, description="归属问题实例ID")
    issue_no: str | None = Field(default=None, description="归属问题实例编号")
    issue_title: str | None = Field(default=None, description="归属问题实例标题")
    issue_relation_type: str | None = Field(default=None, description="问题实例归属类型")
    issue_confirmed: bool | None = Field(default=None, description="问题归因是否人工确认")
    customer_priority: str | None = Field(default=None, description="对方优先级")
    internal_priority: str | None = Field(default=None, description="内部优先级")
    internal_priorities: str | None = Field(default=None, description="内部优先级多选，逗号分隔字符串")
    source: str | None = Field(default=None, description="工单来源")
    current_assignee_id: int | None = Field(default=None, description="当前处理人ID")
    current_assignee_ids: str | None = Field(default=None, description="当前处理人ID多选，逗号分隔字符串")
    current_assignee_name: str | None = Field(default=None, description="当前处理人名称")
    first_line_assignee_id: int | None = Field(default=None, description="1线人员ID")
    first_line_assignee_ids: str | None = Field(default=None, description="1线人员ID多选，逗号分隔字符串")
    first_line_assignee_name: str | None = Field(default=None, description="1线人员名称")
    internal_owner_id: int | None = Field(default=None, description="内部工单负责人ID")
    internal_owner_ids: str | None = Field(default=None, description="内部工单负责人ID多选，逗号分隔字符串")
    internal_owner_name: str | None = Field(default=None, description="内部工单负责人名称")
    reporter_id: int | None = Field(default=None, description="提单人ID")
    reporter_name: str | None = Field(default=None, description="提单人名称，模糊匹配")
    keyword: str | None = Field(default=None, description="关键字，匹配工单编号、标题、描述、根因、解决方案")
    ticket_ids: str | None = Field(default=None, description="工单ID列表，逗号分隔字符串，用于自然语言搜索后的过滤")
    submit_begin_time: datetime | None = Field(default=None, description="工单业务提交时间筛选开始（submit_time）")
    submit_end_time: datetime | None = Field(default=None, description="工单业务提交时间筛选结束（submit_time）")
    processing_conclusion_status: str | None = Field(default=None, description="处理结论状态：processed/unprocessed")
    processed_begin_time: datetime | None = Field(default=None, description="处理完成时间筛选开始")
    processed_end_time: datetime | None = Field(default=None, description="处理完成时间筛选结束")
    affected_version_id: int | None = Field(default=None, description="问题发生版本中心ID")
    planned_fix_version_id: int | None = Field(default=None, description="计划修复版本中心ID")
    fixed_version_id: int | None = Field(default=None, description="实际修复版本中心ID")
    released_version_id: int | None = Field(default=None, description="实际发版版本中心ID")
    sort_field: str | None = Field(default="submitTime", description="排序字段，默认按提交时间排序")
    sort_order: str | None = Field(default="desc", description="排序方向，支持 asc/desc 或 ascending/descending")

    sync_consumer: str | None = Field(default=None, description="同步消费者标识，用于筛选未同步数据")


class TicketAssignModel(BaseModel):
    """
    工单指派模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    to_user_id: int | None = Field(default=None, description="目标处理人ID")
    to_user_name: str | None = Field(default=None, description="目标处理人名称")
    reason: str | None = Field(default=None, description="指派原因")


class TicketStatusChangeModel(BaseModel):
    """
    工单状态流转模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    to_status: str = Field(description="目标状态")
    comment: str | None = Field(default=None, description="流转说明")
    root_cause: str | None = Field(default=None, description="最终根因")
    solution: str | None = Field(default=None, description="最终解决方案")
    is_problem: bool | None = Field(default=None, description="是否真实问题")
    root_cause_type: str | None = Field(default=None, description="根因分类")
    solution_type: str | None = Field(default=None, description="解决方式")
    resolution_code: str | None = Field(default=None, description="关闭结果编码")
    resolution_name: str | None = Field(default=None, description="关闭结果名称")
    problem_pattern_code: str | None = Field(default=None, description="细分问题类型编码")
    problem_pattern_name: str | None = Field(default=None, description="细分问题类型名称")
    problem_pattern_verified: bool | None = Field(default=None, description="细分问题类型是否人工确认")
    planned_fix_version_id: int | None = Field(default=None, description="计划修复版本中心ID")
    fixed_version_id: int | None = Field(default=None, description="实际修复版本中心ID")
    released_version_id: int | None = Field(default=None, description="实际发版版本中心ID")


class TicketReleaseBatchUpdateModel(BaseModel):
    """
    工单版本治理批量维护模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_ids: list[int] = Field(default_factory=list, description="待维护工单ID列表")
    planned_fix_version_id: int | None = Field(default=None, description="计划修复版本中心ID")
    fixed_version_id: int | None = Field(default=None, description="实际修复版本中心ID")
    released_version_id: int | None = Field(default=None, description="实际发版版本中心ID")
    released_at: datetime | None = Field(default=None, description="实际发版时间")
    verified_at: datetime | None = Field(default=None, description="验证完成时间")
    mark_released: bool = Field(default=False, description="是否标记发版完成，未传发版时间时使用当前时间")
    mark_verified: bool = Field(default=False, description="是否标记验证完成，未传验证时间时使用当前时间")
    comment: str | None = Field(default=None, description="批量维护说明")

    @model_validator(mode="after")
    def normalize_payload(self):
        """
        归一化批量维护参数，清理空字符串并校验至少存在一个更新字段。
        :return: 当前模型
        """
        normalized_ids: list[int] = []
        for ticket_id in self.ticket_ids or []:
            try:
                parsed_id = int(ticket_id)
            except Exception:
                continue
            if parsed_id > 0 and parsed_id not in normalized_ids:
                normalized_ids.append(parsed_id)
        self.ticket_ids = normalized_ids
        for field_name in ("comment",):
            value = getattr(self, field_name)
            setattr(self, field_name, str(value).strip() if value is not None else None)
        if not self.ticket_ids:
            raise ValueError("请选择需要维护的工单")
        has_update = any(
            [
                self.planned_fix_version_id is not None,
                self.fixed_version_id is not None,
                self.released_version_id is not None,
                self.released_at is not None,
                self.verified_at is not None,
                self.mark_released,
                self.mark_verified,
            ]
        )
        if not has_update:
            raise ValueError("请至少填写一个版本治理字段")
        return self


@as_query
class TicketVersionStatisticsQueryModel(QueryModel):
    """
    工单版本统计查询模型。
    """

    begin_time: date | datetime | str | None = Field(default=None, description="创建时间开始")
    end_time: date | datetime | str | None = Field(default=None, description="创建时间结束")
    submit_begin_time: datetime | str | None = Field(default=None, description="提交时间开始")
    submit_end_time: datetime | str | None = Field(default=None, description="提交时间结束")
    processed_begin_time: datetime | str | None = Field(default=None, description="处理完成时间开始")
    processed_end_time: datetime | str | None = Field(default=None, description="处理完成时间结束")
    project_ids: str | None = Field(default=None, description="项目ID多选，逗号分隔字符串")
    module_ids: str | None = Field(default=None, description="模块ID多选，逗号分隔字符串")
    issue_type_ids: str | None = Field(default=None, description="工单类型编码多选，逗号分隔字符串")
    root_cause_types: str | None = Field(default=None, description="根因分类多选，逗号分隔字符串")
    solution_types: str | None = Field(default=None, description="解决方式多选，逗号分隔字符串")
    resolution_codes: str | None = Field(default=None, description="关闭结果编码多选，逗号分隔字符串")
    problem_pattern_codes: str | None = Field(default=None, description="细分问题编码多选，逗号分隔字符串")
    version_keyword: str | None = Field(default=None, description="版本关键字，匹配发生/计划/修复/发版版本")
    top_limit: int = Field(default=5, description="Top 维度返回数量")
    version_limit: int = Field(default=50, description="每组版本最大返回数量")

    @model_validator(mode="after")
    def normalize_query(self):
        """
        限制版本统计返回规模，避免一次返回过多维度数据。
        :return: 当前模型
        """
        self.top_limit = min(max(int(self.top_limit or 5), 1), 20)
        self.version_limit = min(max(int(self.version_limit or 50), 1), 200)
        self.version_keyword = str(self.version_keyword or "").strip() or None
        self.is_page = False
        return self


class TicketCommentCreateModel(BaseModel):
    """
    新增工单评论模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    content: str = Field(description="评论内容")
    is_internal: bool = Field(default=False, description="是否内部评论")
    attachments: dict[str, Any] | list[dict[str, Any]] | None = Field(default=None, description="评论附件或引用信息")


class TicketMessageCreateModel(BaseModel):
    """
    新增工单消息模型，用于持续追问、AI回复和协同排查记录。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    role: str = Field(default="user", description="消息角色，如 user、ai、developer、tester、system")
    message_type: str = Field(
        default="question",
        description="消息类型，如 question、analysis、log、conclusion、action",
    )
    content: str = Field(description="消息内容")
    attachments: dict[str, Any] | list[dict[str, Any]] | None = Field(default=None, description="附件或引用信息")
    run_ai: bool = Field(default=False, description="提交后是否立即发起 AI 追问分析")
    version_id: int | None = Field(default=None, description="发起 AI 追问时使用的版本中心ID")
    log_pull_record_id: int | None = Field(
        default=None,
        description="发起 AI 追问时使用的日志拉取记录ID；不传时后端兜底最新一次成功拉取记录",
    )
    agent_code: str | None = Field(default=None, description="发起 AI 追问时使用的 Agent 编码")
    ai_provider_code: str | None = Field(default=None, description="发起 AI 追问时使用的 Provider 编码")
    ai_model_name: str | None = Field(default=None, description="发起 AI 追问时使用的模型标识")
    prompt_template_codes: list[str] | None = Field(
        default=None,
        description=(
            "发起 AI 追问时追加的提示词模板编码列表；"
            "传空数组=明确不追加任何模板，不传（None，含旧客户端）=默认追加工单分析默认模板"
        ),
    )
    ai_result_follow_up: str = Field(
        default="follow",
        description=(
            "本次追问分析完成后是否回帖 AI 结果到工单群话题："
            "follow 跟随群推送 aiResultFollowUp 配置（默认）、on 本次回帖、off 本次不回帖"
        ),
    )
    mcp_enabled: bool | None = Field(
        default=None,
        description=(
            "发起 AI 追问时的 MCP 自助取证开关（三态）："
            "不传（None）=沿用上轮任务快照，无上轮时按全局 aiMcpEnabled；"
            "true/false=用户显式选择，按显式值执行"
        ),
    )


class TicketMessageModel(BaseModel):
    """
    工单消息返回模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: int | None = None
    ticket_id: int | None = None
    role: str | None = None
    message_type: str | None = None
    content: str | None = None
    attachments: dict[str, Any] | list[dict[str, Any]] | None = None
    reference_type: str | None = None
    reference_id: int | None = None
    created_by_id: int | None = None
    created_by_name: str | None = None
    create_time: datetime | None = None


class TicketEventCreateModel(BaseModel):
    """
    新增工单事件模型，用于排查过程、复现步骤、日志分析、修复上线等结构化记录。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    event_type: str = Field(default=TicketEventType.ANALYSIS.value, description="事件类型")
    content: str | None = Field(default=None, description="事件说明")
    event_data: dict[str, Any] | None = Field(default=None, description="结构化事件数据")


class TicketRcaModel(BaseModel):
    """
    工单 RCA 模型，用于结构化保存现象、影响范围、排查过程、根因、修复和预防方案。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: int | None = None
    ticket_id: int | None = None
    symptom: str | None = None
    root_cause_category: str | None = None
    root_cause_detail: str | None = None
    trigger_reason: str | None = None
    impact_scope: str | None = None
    reproduce_steps: str | None = None
    investigation_process: str | None = None
    fix_solution: str | None = None
    verify_method: str | None = None
    prevention_solution: str | None = None
    structured_data: dict[str, Any] | None = None
    created_by_id: int | None = None
    created_by_name: str | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None


class TicketSnapshotModel(BaseModel):
    """
    工单 ACR 快照模型，用于保存和返回当前结论版本。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: int | None = None
    ticket_id: int | None = None
    version: int | None = None
    summary: str | None = Field(default=None, description="当前摘要")
    root_cause: str | None = Field(default=None, description="当前根因")
    solution: str | None = Field(default=None, description="当前解决方案")
    prevention: str | None = Field(default=None, description="预防建议")
    risk: str | None = Field(default=None, description="风险说明")
    owner: str | None = Field(default=None, description="建议负责人")
    source_type: str | None = Field(default="manual", description="快照来源")
    source_id: int | None = Field(default=None, description="来源对象ID")
    structured_data: dict[str, Any] | None = Field(default=None, description="结构化快照数据")
    created_by_id: int | None = None
    created_by_name: str | None = None
    create_time: datetime | None = None


class TicketAiRepoMappingBaseModel(BaseModel):
    """
    工单 AI 仓库映射基础模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    mapping_id: int | None = None
    project_id: int = Field(description="所属项目ID")
    project_name: str = Field(default="", description="项目名称")
    version_id: int = Field(description="版本中心ID")
    repo_url: str = Field(default="", description="仓库地址")
    branch_name: str = Field(default="", description="分支名称")
    local_repo_path: str = Field(default="", description="本地仓库路径（Agent 本地配置优先）")
    workspace_root: str = Field(default="", description="工作区根目录（Agent 本地配置优先）")
    worker_command: str = Field(default="", description="Worker执行命令")
    is_default: bool = Field(default=False, description="是否默认映射")
    enabled: bool = Field(default=True, description="是否启用")
    remark: str | None = Field(default=None, description="备注")
    extra_data: dict[str, Any] | None = Field(default=None, description="扩展字段")
    create_by: str | None = None
    update_by: str | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None


@as_query
class TicketAiRepoMappingQueryModel(QueryModel):
    """
    工单 AI 仓库映射查询模型。
    """

    project_id: int | None = Field(default=None, description="所属项目ID")
    version_id: int | None = Field(default=None, description="版本中心ID")
    enabled: bool | None = Field(default=None, description="是否启用")
    keyword: str | None = Field(default=None, description="项目名、版本或仓库关键字")


class TicketAiRepoMappingCreateModel(TicketAiRepoMappingBaseModel):
    """
    工单 AI 仓库映射新增模型。
    """

    project_id: int = Field(description="所属项目ID")

    @model_validator(mode="after")
    def validate_version_reference(self):
        """校验仓库映射必须关联版本中心。"""
        if not self.version_id:
            raise ValueError("请选择版本")
        return self


class TicketAiRepoMappingUpdateModel(TicketAiRepoMappingBaseModel):
    """
    工单 AI 仓库映射编辑模型。
    """

    mapping_id: int = Field(description="映射ID")


class TicketAiRepoMappingResponseModel(TicketAiRepoMappingBaseModel):
    """工单 AI 仓库映射接口响应模型。"""

    version_id: str = Field(description="版本中心ID，字符串避免前端整数精度丢失")
    version_name: str = Field(default="", description="版本展示名称")
    version_key: str = Field(default="", description="版本标识")

    @field_validator("version_id", mode="before")
    @classmethod
    def serialize_version_id(cls, value: int | str) -> str:
        """将 ORM 版本ID转换为浏览器可精确传输的字符串。"""
        return str(value)


class TicketAiAnalysisRequestModel(BaseModel):
    """
    工单 AI 分析提交模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    mapping_id: int | None = Field(default=None, description="仓库映射ID")
    version_id: int | None = Field(default=None, description="版本中心ID；留空时后端会尝试从日志提取")
    log_pull_record_id: int | None = Field(default=None, description="指定日志拉取记录ID")
    agent_code: str | None = Field(default=None, description="执行AI分析的Agent编码")
    ai_provider_code: str | None = Field(default=None, description="执行AI分析的Provider编码")
    ai_model_name: str | None = Field(default=None, description="执行AI分析的模型标识")
    executor: str | None = Field(default=None, description="执行AI分析的执行器，如 codex/claude_code")
    force_refresh: bool = Field(default=False, description="是否强制重新分析")
    resume: bool = Field(default=False, description="是否复用上次 AI 分析会话继续分析")
    extra_instruction: str | None = Field(default="", description="本次分析的额外说明")
    prompt_template_codes: list[str] | None = Field(default=None, description="本次分析追加的提示词模板编码列表")
    log_analysis_mode: str | None = Field(
        default=None,
        description="日志分析模式：digest摘要、full_directory完整目录、hybrid摘要+完整目录",
    )
    log_window_missing_strategy: str | None = Field(
        default=None,
        description="时间窗口模式下缺少已截取日志时的处理策略：server_extract服务端截取、agent_extract下发Agent截取",
    )
    log_begin_time: datetime | str | None = Field(default=None, description="AI分析日志窗口开始时间")
    log_end_time: datetime | str | None = Field(default=None, description="AI分析日志窗口结束时间")
    log_point_time: datetime | str | None = Field(default=None, description="AI分析时间点")
    range_before_minutes: int | None = Field(default=None, description="AI分析时间点前回溯分钟数")
    range_after_minutes: int | None = Field(default=None, description="AI分析时间点后延伸分钟数")
    skip_question_message: bool = Field(
        default=False,
        description="是否跳过写入用户追问消息；协同消息链路已提前写入 question 消息时置为 True，避免重复记录",
    )
    mcp_enabled: bool | None = Field(
        default=None,
        description=(
            "是否启用MCP自助取证：开启后签发任务token随context下发，"
            "Agent侧注册ticket_diag MCP Server，AI可多次自助拉取POS日志/查询模块知识；"
            "None（未传）时沿用该工单最近一轮分析任务的快照口径，无历史任务时按关闭处理"
        ),
    )
    ai_result_follow_up: str = Field(
        default="follow",
        description=(
            "分析完成后是否回帖 AI 结果到工单群话题："
            "follow 跟随群推送 aiResultFollowUp 配置（默认）、on 本次回帖、off 本次不回帖"
        ),
    )

    @model_validator(mode="after")
    def validate_request(self):
        """
        校验 AI 分析提交参数。
        :return: 当前模型
        """
        self.agent_code = str(self.agent_code or "").strip() or None
        self.ai_provider_code = str(self.ai_provider_code or "").strip() or None
        self.ai_model_name = str(self.ai_model_name or "").strip() or None
        self.executor = str(self.executor or "").strip() or None
        self.log_analysis_mode = str(self.log_analysis_mode or "").strip() or None
        self.log_window_missing_strategy = str(self.log_window_missing_strategy or "").strip() or None
        self.extra_instruction = str(self.extra_instruction or "").strip()
        normalized_codes: list[str] = []
        for item in self.prompt_template_codes or []:
            template_code = str(item or "").strip()
            if template_code and template_code not in normalized_codes:
                normalized_codes.append(template_code)
        self.prompt_template_codes = normalized_codes or None
        for attr_name in ("range_before_minutes", "range_after_minutes"):
            value = getattr(self, attr_name)
            if value is None:
                continue
            setattr(self, attr_name, max(int(value), 0))
        normalized_follow_up = str(self.ai_result_follow_up or "").strip().lower()
        if normalized_follow_up not in {"follow", "on", "off"}:
            normalized_follow_up = "follow"
        self.ai_result_follow_up = normalized_follow_up
        return self


class TicketAiAnalysisTaskModel(BaseModel):
    """
    工单 AI 分析任务模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    task_id: int | None = None
    ticket_id: int | None = None
    project_id: int | None = None
    mapping_id: int | None = None
    project_name: str | None = None
    version_id: int | None = None
    repo_url: str | None = None
    branch_name: str | None = None
    local_repo_path: str | None = None
    workspace_root: str | None = None
    workspace_path: str | None = None
    prompt_path: str | None = None
    result_path: str | None = None
    command_line: str | None = None
    status: str | None = None
    status_desc: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    prompt_text: str | None = None
    raw_output: str | None = None
    analysis_result: dict[str, Any] | None = None
    analysis_context: dict[str, Any] | None = None
    audit_execution_id: int | None = None
    input_token_count: int | None = None
    output_token_count: int | None = None
    total_token_count: int | None = None
    source_log_pull_record_id: int | None = None
    source_log_view_mode: str | None = None
    submitted_by_id: int | None = None
    submitted_by_name: str | None = None
    # AI 结果回帖状态透出：任务历史页据此显示"补发回帖"按钮（仅终态且未回帖时可见）
    result_replied_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None


@as_query
class TicketAiAnalysisTaskQueryModel(QueryModel):
    """
    工单 AI 分析任务查询模型。
    """

    status: str | None = Field(default=None, description="任务状态")
    ticket_id: int | None = Field(default=None, description="工单ID")
    version_id: int | None = Field(default=None, description="版本中心ID")


class TicketSyncSourcePayloadModel(BaseModel):
    """
    外部工单同步来源信息模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    system: str = Field(description="外部系统标识")
    record_id: str | None = Field(default=None, description="外部记录 ID")
    record_url: str | None = Field(default=None, description="外部记录链接")
    pushed_at: datetime | None = Field(default=None, description="外部推送时间")

    @model_validator(mode="after")
    def validate_source(self):
        self.system = str(self.system or "").strip()
        if not self.system:
            raise ValueError("source.system 不能为空")
        self.record_id = str(self.record_id or "").strip() or None
        self.record_url = str(self.record_url or "").strip() or None
        return self


class TicketSyncAutomationModel(BaseModel):
    """
    工单同步后自动化配置模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    auto_identify: bool = Field(default=True, description="是否自动识别工单归属信息")
    auto_log_pull: bool = Field(default=False, description="是否根据识别结果自动拉取日志")
    auto_ai_analysis: bool = Field(default=False, description="是否自动发起 AI 分析")
    auto_translate: bool = Field(default=False, description="是否自动翻译工单描述")
    ai_agent_code: str | None = Field(default=None, description="自动 AI 使用的 Agent 编码")
    ai_provider_code: str | None = Field(default=None, description="自动 AI 使用的 Provider 编码")
    log_pull_config: dict[str, Any] | None = Field(default=None, description="默认日志拉取参数")
    status_mappings: list[dict[str, Any]] | None = Field(default=None, description="外部状态到本地状态的映射")
    assignee_mappings: list[dict[str, Any]] | None = Field(default=None, description="外部处理人到本地用户的映射")
    extra_instruction: str | None = Field(default=None, description="自动 AI 额外说明")

    @model_validator(mode="after")
    def validate_automation(self):
        self.ai_agent_code = str(self.ai_agent_code or "").strip() or None
        self.ai_provider_code = str(self.ai_provider_code or "").strip() or None
        self.extra_instruction = str(self.extra_instruction or "").strip() or None
        self.status_mappings = self.status_mappings if isinstance(self.status_mappings, list) else None
        self.assignee_mappings = self.assignee_mappings if isinstance(self.assignee_mappings, list) else None
        if self.auto_ai_analysis and not (self.ai_provider_code or self.ai_agent_code):
            raise ValueError("启用自动 AI 时需要 aiProviderCode 或 aiAgentCode")
        return self


class TicketExternalSyncUpsertModel(TicketBaseModel):
    """
    外部工单同步入参模型。
    """

    source: TicketSyncSourcePayloadModel = Field(description="同步来源信息")
    automation: TicketSyncAutomationModel | None = Field(default=None, description="同步后自动化配置")
    sync_consumer: str | None = Field(default=None, description="同步消费者名称，用于预初始化交付状态")
    raw_payload: dict[str, Any] | None = Field(default=None, description="外部工单原始载荷")
    step_reason: str | None = Field(default=None, description="外部排查过程原始文本")
    l1_response: str | None = Field(default=None, description="外部一线回复（L1 Response）原始文本")
    detected_version_key: str | None = Field(default=None, description="外部来源识别到的版本文本，仅用于解析版本中心ID")
    ticket_no: str = Field(description="工单编号")
    title: str | None = Field(default=None, description="工单标题，可为空后由服务端自动生成")

    @model_validator(mode="after")
    def validate_sync_upsert(self):
        self.ticket_no = str(self.ticket_no or "").strip()
        self.title = str(self.title or "").strip() or None
        self.sync_consumer = str(self.sync_consumer or "").strip() or None
        self.step_reason = str(self.step_reason or "").strip() or None
        self.l1_response = str(self.l1_response or "").strip() or None
        if not self.ticket_no:
            raise ValueError("ticketNo 不能为空")
        return self


class TicketManualAutomationRunModel(BaseModel):
    """
    指定工单手动执行同步自动化的请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_no: str = Field(description="要执行自动化的工单号")
    source: Literal["bitable", "database"] = Field(
        default="bitable",
        description="数据来源：bitable 查询飞书多维表格，database 使用本地工单快照",
    )

    @model_validator(mode="after")
    def validate_manual_automation_run(self):
        """
        归一化手动自动化请求中的工单号。

        :return: 当前请求模型。
        """
        self.ticket_no = str(self.ticket_no or "").strip()
        if not self.ticket_no:
            raise ValueError("ticketNo 不能为空")
        return self


class TicketSyncPullQueryModel(BaseModel):
    """
    内网同步拉取查询模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    consumer: str = Field(description="内网消费者标识")
    limit: int = Field(default=50, description="最大返回条数")
    include_closed: bool = Field(default=True, description="是否包含结束状态工单")

    @model_validator(mode="after")
    def validate_pull_query(self):
        self.consumer = str(self.consumer or "").strip()
        if not self.consumer:
            raise ValueError("consumer 不能为空")
        self.limit = min(max(int(self.limit or 50), 1), 200)
        return self


class TicketSyncAckItemModel(BaseModel):
    """
    同步回执条目模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_id: int = Field(description="宸ュ崟ID")
    sync_revision: int = Field(description="工单同步版本")
    delivery_status: str = Field(default="delivered", description="交付状态")
    message: str | None = Field(default=None, description="回执说明")
    detail: dict[str, Any] | None = Field(default=None, description="额外回执明细")

    @model_validator(mode="after")
    def validate_ack_item(self):
        self.delivery_status = str(self.delivery_status or "delivered").strip() or "delivered"
        self.message = str(self.message or "").strip() or None
        return self


class TicketSyncAckRequestModel(BaseModel):
    """
    同步回执请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    consumer: str = Field(description="内网消费者标识")
    items: list[TicketSyncAckItemModel] = Field(default_factory=list, description="回执条目")

    @model_validator(mode="after")
    def validate_ack_request(self):
        self.consumer = str(self.consumer or "").strip()
        if not self.consumer:
            raise ValueError("consumer 不能为空")
        if not self.items:
            raise ValueError("items 不能为空")
        return self


class TicketSyncPersonReminderPreviewModel(BaseModel):
    """
    人维度催办统计预览请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    user_id: int | None = Field(default=None, description="系统用户ID")
    email: str | None = Field(default=None, description="用户邮箱")

    @model_validator(mode="after")
    def validate_preview_request(self):
        """
        校验预览请求参数。
        :return: 当前模型。
        """
        self.email = str(self.email or "").strip() or None
        if not self.user_id and not self.email:
            raise ValueError("userId 或 email 至少填写一个")
        return self


class TicketSyncPersonReminderRunModel(BaseModel):
    """
    人维度催办执行请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    user_id: int | None = Field(default=None, description="系统用户ID，留空表示全量执行")
    email: str | None = Field(default=None, description="用户邮箱，留空表示全量执行")

    @model_validator(mode="after")
    def validate_run_request(self):
        """
        校验执行请求参数。
        :return: 当前模型。
        """
        self.email = str(self.email or "").strip() or None
        return self


class TicketSyncVersionRegistrationCheckRunModel(BaseModel):
    """
    工单版本登记对账手动执行请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    dry_run: bool = Field(default=False, description="试运行：只对比不发送消息，返回缺失明细")
    override_registered_ticket_nos: list[str] | None = Field(
        default=None,
        description="覆盖已登记工单号集合（联调用）；传空列表表示表格无登记",
    )

    @model_validator(mode="after")
    def validate_run_request(self):
        """
        校验执行请求参数。
        :return: 当前模型。
        """
        if self.override_registered_ticket_nos is not None:
            self.override_registered_ticket_nos = [
                str(item or "").strip() for item in self.override_registered_ticket_nos if str(item or "").strip()
            ]
        return self


class TicketSyncGroupPushSendModel(BaseModel):
    """
    按工单号手动发送群消息请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_no: str = Field(description="工单号")
    push_ids: list[int] | None = Field(default=None, description="覆盖推送配置ID列表")
    message_template: str | None = Field(default=None, description="覆盖消息模板")
    force_push: bool = Field(default=False, description="是否强制推送（忽略已推送状态）")

    @model_validator(mode="after")
    def validate_group_push_request(self):
        """
        校验手动群推送请求参数。
        :return: 当前模型。
        """
        self.ticket_no = str(self.ticket_no or "").strip()
        if not self.ticket_no:
            raise ValueError("ticketNo 不能为空")
        if isinstance(self.push_ids, list):
            normalized_ids: list[int] = []
            for item in self.push_ids:
                try:
                    parsed = int(item)
                except Exception:
                    continue
                if parsed > 0 and parsed not in normalized_ids:
                    normalized_ids.append(parsed)
            self.push_ids = normalized_ids or None
        else:
            self.push_ids = None
        self.message_template = str(self.message_template or "").strip() or None
        self.force_push = bool(self.force_push)
        return self


class TicketSyncMentionRulePreviewModel(BaseModel):
    """
    圈人规则预览请求模型：按工单号预览圈人规则解析结果，不发送任何消息。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_no: str = Field(description="工单号")
    scene: str = Field(
        default="group_push",
        description="预览场景：group_push=群推送圈人规则（mentionRules）；person_reminder=催办收件人规则（receiverRules）",
    )

    @model_validator(mode="after")
    def validate_mention_rule_preview_request(self):
        """
        校验预览请求参数。
        :return: 当前模型。
        """
        self.ticket_no = str(self.ticket_no or "").strip()
        if not self.ticket_no:
            raise ValueError("ticketNo 不能为空")
        scene = str(self.scene or "").strip().lower()
        if scene not in {"group_push", "person_reminder"}:
            raise ValueError("scene 仅支持 group_push / person_reminder")
        self.scene = scene
        return self


class TicketSyncSummaryRunModel(BaseModel):
    """
    工单汇总统计通知手动执行请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    start_time: datetime | None = Field(default=None, description="统计开始时间，可选")
    end_time: datetime | None = Field(default=None, description="统计结束时间，可选")

    @model_validator(mode="after")
    def validate_summary_run_request(self):
        """
        校验汇总统计执行参数。
        :return: 当前模型。
        """
        if self.start_time and self.end_time and self.start_time > self.end_time:
            raise ValueError("startTime 不能晚于 endTime")
        return self


class TicketCustomStatisticsRunModel(BaseModel):
    """自定义工单统计手动执行请求模型。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    profile_codes: list[str] | None = Field(default=None, description="统计方案编码列表，留空执行全部启用方案")
    start_time: datetime | None = Field(default=None, description="可选统一统计开始时间")
    end_time: datetime | None = Field(default=None, description="可选统一统计结束时间")
    send: bool = Field(default=True, description="是否按方案配置发送通知")

    @model_validator(mode="after")
    def validate_custom_statistics_run_request(self):
        """校验方案编码和可选时间覆盖范围。"""
        normalized_codes: list[str] = []
        for item in self.profile_codes or []:
            code = str(item or "").strip()
            if code and code not in normalized_codes:
                normalized_codes.append(code)
        self.profile_codes = normalized_codes or None
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("startTime 和 endTime 必须同时传入")
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValueError("startTime 必须早于 endTime")
        self.send = bool(self.send)
        return self


class TicketBatchReclassifyRequestModel(BaseModel):
    """
    工单批量重归类请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_nos: list[str] | None = Field(default=None, description="指定重归类的工单号列表(ticketNo)，留空时按分页扫描")
    all_tickets: bool = Field(default=False, description="是否忽略分页直接扫描全部工单")
    only_uncategorized: bool = Field(default=False, description="是否仅处理未归类工单")
    page_num: int = Field(default=1, description="分页页码，ticketNos 为空时生效")
    page_size: int = Field(default=100, description="分页大小，ticketNos 为空时生效")
    strategy: str = Field(default="ai", description="归类策略：ai/regex/external_mapping")
    ai_prompt_code: str | None = Field(default=None, description="AI归类提示词编码，留空走系统配置")
    regex_rules: list[dict[str, Any]] | None = Field(
        default=None,
        description='正则归类规则列表，元素示例：{"pattern":"支付|扣款","category":"支付问题"}',
    )
    force_reclassify: bool = Field(default=False, description="是否覆盖已归类工单")

    @model_validator(mode="after")
    def validate_batch_reclassify_request(self):
        """
        校验批量重归类请求参数。
        :return: 当前模型。
        """
        normalized_nos: list[str] = []
        for item in self.ticket_nos or []:
            item_str = str(item).strip()
            if item_str and item_str not in normalized_nos:
                normalized_nos.append(item_str)
        self.ticket_nos = normalized_nos or None
        self.all_tickets = bool(self.all_tickets)
        self.only_uncategorized = bool(self.only_uncategorized)
        self.page_num = max(int(self.page_num or 1), 1)
        self.page_size = min(max(int(self.page_size or 100), 1), 500)
        strategy_value = str(self.strategy or "ai").strip().lower()
        self.strategy = strategy_value if strategy_value in {"ai", "regex", "external_mapping"} else "ai"
        self.ai_prompt_code = str(self.ai_prompt_code or "").strip() or None
        normalized_rules: list[dict[str, Any]] = []
        for item in self.regex_rules or []:
            if not isinstance(item, dict):
                continue
            pattern = str(item.get("pattern") or "").strip()
            category = str(item.get("category") or item.get("categoryName") or "").strip()
            if not pattern or not category:
                continue
            normalized_rules.append(
                {
                    "pattern": pattern,
                    "category": category,
                    "flags": str(item.get("flags") or "").strip(),
                }
            )
        self.regex_rules = normalized_rules or None
        self.force_reclassify = bool(self.force_reclassify)
        return self


class KnowledgeArticleModel(BaseModel):
    """
    知识库文章模型，用于沉淀历史解决方案和复盘内容。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    article_id: int | None = None
    title: str | None = Field(default=None, description="文章标题")
    content: str | None = Field(default=None, description="文章内容")
    category: str | None = Field(default=None, description="文章分类")
    tags: dict[str, Any] | list[str] | None = Field(default=None, description="标签")
    related_ticket_ids: dict[str, Any] | list[int] | None = Field(default=None, description="关联工单ID")
    embedding_status: str | None = Field(default="pending", description="向量生成状态")
    created_by_id: int | None = None
    created_by_name: str | None = None
    create_time: datetime | None = None
    update_time: datetime | None = None


@as_query
class KnowledgeArticleQueryModel(QueryModel):
    """
    知识库文章查询模型。
    """

    title: str | None = Field(default=None, description="文章标题")
    category: str | None = Field(default=None, description="文章分类")
    keyword: str | None = Field(default=None, description="关键字，匹配标题和内容")


class TicketEmbeddingRebuildRequestModel(BaseModel):
    """
    工单向量重建请求模型，用于手工批量刷新本地向量和外部向量库。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    ticket_ids: list[int] | None = Field(default=None, description="兼容旧入口的系统工单ID列表")
    ticket_nos: list[str] | None = Field(
        default=None, description="指定重建的工单号列表(ticketNo)，为空时按条件批量重建"
    )
    all_tickets: bool = Field(default=True, description="是否重建全部有效工单")
    page_size: int = Field(default=100, description="每批处理数量")
    provider: str | None = Field(default=None, description="指定检索提供方，默认读取系统配置")
    include_qdrant: bool | None = Field(default=None, description="是否同步写入 Qdrant，默认由系统配置决定")
    force_rebuild: bool = Field(default=False, description="是否强制重新生成向量，默认按内容哈希幂等跳过")
    run_in_background: bool = Field(default=True, description="是否后台执行，避免长任务阻塞接口")

    @model_validator(mode="after")
    def normalize_payload(self):
        """
        归一化重建参数，限制分页大小并清理无效工单ID。
        :return: 当前模型
        """
        ids: list[int] = []
        for ticket_id in self.ticket_ids or []:
            try:
                normalized_id = int(ticket_id)
            except Exception:
                continue
            if normalized_id > 0 and normalized_id not in ids:
                ids.append(normalized_id)
        self.ticket_ids = ids or None
        ticket_nos: list[str] = []
        for ticket_no in self.ticket_nos or []:
            normalized_no = str(ticket_no or "").strip()
            if normalized_no and normalized_no not in ticket_nos:
                ticket_nos.append(normalized_no)
        self.ticket_nos = ticket_nos or None
        self.all_tickets = bool(self.all_tickets or not (self.ticket_nos or self.ticket_ids))
        self.page_size = min(max(int(self.page_size or 100), 1), 500)
        self.provider = str(self.provider or "").strip() or None
        self.force_rebuild = bool(self.force_rebuild)
        return self


class TicketSimilarityCaseStatusModel(BaseModel):
    """相似处理案例状态变更请求。"""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    status: str = Field(description="案例状态：draft/verified/rejected")
    remark: str | None = Field(default="", max_length=2000, description="状态变更说明")


class TicketAiSliceConfigModel(BaseModel):
    """
    工单 AI 分析拆分配置模型（阶段三拆分链路的接口契约）。

    四个配置项与 sys_config 独立键一一对应（ticket.ai.slice.*），
    maxSlices 与执行链同口径收敛 2~6。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    enabled: bool = Field(default=False, description="是否启用拆分链路（主任务规划轮+N子任务+汇总）")
    max_slices: int = Field(default=4, ge=2, le=6, description="最大子任务数（2-6）")
    min_bytes_to_slice: int = Field(default=61440, ge=1, description="不拆分阈值（日志内容总字节数）")
    single_file_max_bytes: int = Field(default=153600, ge=1, description="单文件独立成片阈值（字节数）")


class TicketSimilarityConfigModel(BaseModel):
    """
    工单相似度配置模型，用于可视化保存 Provider、Embedding、Qdrant 和场景触发开关。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    enabled: bool = Field(default=True, description="是否启用相似工单检索")
    provider: str = Field(default="local_hash", description="相似度检索 Provider")
    fallback_provider: str = Field(default="local_hash", description="历史兼容字段，严格模式不使用")
    top_k: int = Field(default=20, description="默认召回数量")
    threshold: float = Field(default=0.05, description="相似度阈值")
    keyword_weight: float = Field(default=0.15, description="关键词加权")
    vector_weight: float = Field(default=0.85, description="向量加权")
    fields: list[str] = Field(default_factory=list, description="参与向量化的字段")
    embedding: dict[str, Any] = Field(default_factory=dict, description="Embedding 服务配置")
    qdrant: dict[str, Any] = Field(default_factory=dict, description="Qdrant 配置")
    scene_triggers: dict[str, bool] = Field(default_factory=dict, description="不同业务场景的自动向量化开关")


class TicketStatisticsTimeConfigModel(BaseModel):
    """
    工单统计默认时间口径模型（ticket.statistics.time.config 的接口契约）。

    语义：决定统计页打开时的默认查询区间与周趋势分桶口径；
    存储格式与既有键保持一致（camelCase JSON），字段约束与
    TicketStatisticsTimeUtil.normalize_config 的白名单/范围对齐。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    default_range_mode: str = Field(
        default="business_week",
        description="默认时间范围模式：rolling_days=滚动天数 / business_week=业务周",
    )
    rolling_days: int = Field(
        default=7, ge=1, le=366, description="滚动天数模式的窗口大小（1-366）"
    )
    business_week_start_weekday: int = Field(
        default=4, ge=1, le=7, description="业务周起始星期（1-7 对应周一到周日）"
    )
    business_week_start_time: str = Field(
        default="18:00:00",
        pattern=r"^\d{2}:\d{2}:\d{2}$",
        description="业务周起始时刻（HH:MM:SS）",
    )
    business_week_default_window: str = Field(
        default="current",
        description="业务周默认窗口：current=当前业务周 / previous_completed=上一完整业务周",
    )
    trend_week_bucket_mode: str = Field(
        default="business_week",
        description="周趋势分桶口径：calendar_week=日历周 / business_week=业务周",
    )


class WorkflowStatusModel(BaseModel):
    """
    工作流状态模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: int | None = None
    code: str = Field(description="状态编码")
    name: str = Field(description="状态名称")
    is_start: bool = Field(default=False, description="是否开始状态")
    is_end: bool = Field(default=False, description="是否结束状态")
    order_num: int = Field(default=0, description="排序")


class WorkflowTransitionModel(BaseModel):
    """
    工作流流转模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    id: int | None = None
    from_status: str = Field(description="原状态")
    to_status: str = Field(description="目标状态")
    allowed_roles: dict[str, Any] | list[str] | None = Field(default=None, description="允许角色")
    target_assignee_id: int | None = Field(default=None, description="流转后默认处理人ID")
    target_assignee_name: str | None = Field(default=None, description="流转后默认处理人名称")
    notify_enabled: bool = Field(default=False, description="流转完成后是否保留通知入口")
    notify_remark: str | None = Field(default=None, description="通知备注或后续渠道预留说明")
    need_comment: bool = Field(default=False, description="是否需要说明")
    need_resolution: bool = Field(default=False, description="是否需要解决方案")


@as_query
class TicketUserOptionQueryModel(BaseModel):
    """
    工单用户选择器查询模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    keyword: str | None = Field(default=None, description="用户名、昵称或手机号关键字")
    limit: int = Field(default=20, description="返回数量限制")


@as_query
class TicketStatisticsQueryModel(QueryModel):
    """
    工单统计查询模型。
    """

    begin_time: date | datetime | str | None = Field(default=None, description="开始时间")
    end_time: date | datetime | str | None = Field(default=None, description="结束时间")
    statistics_mode: str | None = Field(default="realtime", description="统计口径：realtime/snapshot")
    project_ids: str | None = Field(default=None, description="项目ID多选，逗号分隔字符串")
    module_ids: str | None = Field(default=None, description="模块ID多选，逗号分隔字符串")
    module_codes: str | None = Field(default=None, description="模块业务码多选，逗号分隔字符串")
    issue_type_ids: str | None = Field(default=None, description="工单类型编码多选，逗号分隔字符串")
    granularity: str | None = Field(default="week", description="趋势粒度：day/week/month")
    week_bucket_mode: str | None = Field(default="calendar_week", description="周趋势分桶：calendar_week/business_week")
    problem_pattern_codes: str | None = Field(default=None, description="细分问题类型编码多选，逗号分隔字符串")
    metric_codes: str | None = Field(default=None, description="自定义趋势指标编码多选，逗号分隔字符串")
    automation_scope_only: bool = Field(
        default=True,
        description="是否默认仅统计自动化关注范围内的模块；false 时统计全部模块",
    )
    include_excluded: bool = Field(
        default=False,
        description="是否包含「统计排除」工单；默认剔除（治理口径），全量视角传 true",
    )


@as_query
class TicketStatisticsExcludedQueryModel(BaseModel):
    """
    被统计排除工单分页查询模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    begin_time: date | datetime | str | None = Field(default=None, description="提交开始时间")
    end_time: date | datetime | str | None = Field(default=None, description="提交结束时间")
    page_num: int = Field(default=1, description="页码，从1开始")
    page_size: int = Field(default=50, description="每页数量，最大200")


class TicketStatisticsExcludeModel(BaseModel):
    """
    工单统计排除/恢复操作模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_ids: list[str] = Field(description="工单ID列表；BIGINT 主键以字符串传递避免前端精度丢失")
    reason: str | None = Field(default=None, description="操作原因，写入工单事件供审计")


class TicketStatusSummaryGenerateModel(BaseModel):
    """
    工单一句话总结手动生成请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    ticket_ids: list[str] = Field(description="工单ID列表；BIGINT 主键以字符串传递避免前端精度丢失")
    provider_code: str | None = Field(default=None, description="可选覆盖 Provider 编码；留空使用状态总结配置")
    model_name: str | None = Field(default=None, description="可选覆盖模型名称；留空使用状态总结配置")
    prompt_code: str | None = Field(default=None, description="可选覆盖提示词编码；留空使用状态总结配置")
    force: bool = Field(default=False, description="强制覆盖；true 时无视输入指纹全部重新生成")


class TicketStatusSummaryGenerateByQueryModel(BaseModel):
    """
    按筛选条件批量生成工单一句话总结请求模型（受理后后台执行）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    query: TicketQueryModel = Field(description="当前列表筛选条件；与导出接口的 query 语义一致")
    provider_code: str | None = Field(default=None, description="可选覆盖 Provider 编码；留空使用状态总结配置")
    model_name: str | None = Field(default=None, description="可选覆盖模型名称；留空使用状态总结配置")
    prompt_code: str | None = Field(default=None, description="可选覆盖提示词编码；留空使用状态总结配置")
    force: bool = Field(default=False, description="强制覆盖；true 时后台执行无视输入指纹全部重新生成")


class TicketStatisticsSnapshotRebuildModel(BaseModel):
    """
    工单统计快照重算请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    mode: str = Field(default="daily", description="重算模式：daily=每日快照，business_week=业务周快照")
    begin_date: date | str | None = Field(default=None, description="daily 模式开始日期，YYYY-MM-DD（含）")
    end_date: date | str | None = Field(default=None, description="daily 模式结束日期，YYYY-MM-DD（含）")
    begin_start_time: datetime | str | None = Field(
        default=None, description="business_week 模式第一个业务周开始时间"
    )
    end_start_time: datetime | str | None = Field(
        default=None, description="business_week 模式最后一个业务周开始时间（含）"
    )


class TicketGroupMentionItemModel(BaseModel):
    """
    手动发消息 @ 人条目模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    open_id: str = Field(description="飞书成员open_id")
    name: str = Field(default="", description="显示名（用于正文占位替换）")


class TicketGroupMemberSearchModel(BaseModel):
    """
    群成员本地缓存搜索请求模型（@ 人下拉数据源）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    keyword: str = Field(default="", description="搜索关键字：姓名/拼音全拼/拼音首字母/邮箱模糊匹配")
    chat_ids: list[str] | None = Field(default=None, description="限定群chat_id列表；为空表示全部已同步群")
    limit: int = Field(default=20, description="返回条数上限，默认20，最大100")

    @model_validator(mode="after")
    def validate_group_member_search(self):
        """
        归一化搜索参数。
        :return: 当前模型。
        """
        self.keyword = str(self.keyword or "").strip()
        if isinstance(self.chat_ids, list):
            normalized = []
            for item in self.chat_ids:
                chat_id = str(item or "").strip()
                if chat_id and chat_id not in normalized:
                    normalized.append(chat_id)
            self.chat_ids = normalized or None
        try:
            self.limit = max(1, min(int(self.limit or 20), 100))
        except Exception:
            self.limit = 20
        return self


class TicketGroupMessageSendModel(BaseModel):
    """
    工单群手动发消息请求模型（自由文本 + @ 人）。

    mentions 提供被 @ 成员的 open_id 与显示名；正文中的占位标记由前端以
    `@显示名` 形式嵌入，服务端按 open_id 顺序将占位替换为飞书 at 标签。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    chat_ids: list[str] = Field(description="目标群chat_id列表")
    content: str = Field(description="消息正文，@ 人位置以 @显示名 占位")
    mentions: list[TicketGroupMentionItemModel] = Field(
        default_factory=list, description="被@成员列表（openId+name），按正文占位顺序排列"
    )

    @model_validator(mode="after")
    def validate_group_message_send(self):
        """
        校验手动发消息参数：chat_id 去重非空、正文非空、mention 字段归一化。
        :return: 当前模型。
        """
        normalized_chats: list[str] = []
        for item in self.chat_ids or []:
            chat_id = str(item or "").strip()
            if chat_id and chat_id not in normalized_chats:
                normalized_chats.append(chat_id)
        if not normalized_chats:
            raise ValueError("chatIds 不能为空")
        self.chat_ids = normalized_chats
        self.content = str(self.content or "").strip()
        if not self.content:
            raise ValueError("content 不能为空")
        normalized_mentions: list[TicketGroupMentionItemModel] = []
        for item in self.mentions or []:
            if isinstance(item, TicketGroupMentionItemModel):
                open_id = str(item.open_id or "").strip()
                name = str(item.name or "").strip()
            else:
                open_id = str((item or {}).get("openId") or (item or {}).get("open_id") or "").strip()
                name = str((item or {}).get("name") or "").strip()
            if open_id:
                normalized_mentions.append(TicketGroupMentionItemModel(openId=open_id, name=name))
        self.mentions = normalized_mentions
        return self


class TicketGroupMemberRefreshModel(BaseModel):
    """
    手动刷新群成员缓存请求模型。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    chat_ids: list[str] | None = Field(default=None, description="手动指定的群chat_id列表；为空读配置")

    @model_validator(mode="after")
    def validate_group_member_refresh(self):
        """
        归一化刷新参数。
        :return: 当前模型。
        """
        if isinstance(self.chat_ids, list):
            normalized = []
            for item in self.chat_ids:
                chat_id = str(item or "").strip()
                if chat_id and chat_id not in normalized:
                    normalized.append(chat_id)
            self.chat_ids = normalized or None
        return self


class TicketSnowWritebackFieldPreviewModel(BaseModel):
    """
    SN 回写/模块回填目标表字段预览请求模型（复用业务段与公共段配置覆盖）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    section_key: Literal["bitableWriteback", "bitableModuleBackfill"] = Field(
        default="bitableWriteback",
        description="业务段键名：bitableWriteback=SN 回写段；bitableModuleBackfill=SN 模块回填段",
    )
    pull_section: Literal["snowPull", "sgPull"] = Field(
        default="snowPull",
        description="拉取主段键名：snowPull=ServiceNow 拉取段（默认）；sgPull=SG 工单提取段（复用 SN 模式）",
    )
    bitable_writeback: dict[str, Any] | None = Field(
        default=None,
        description="回写段临时配置覆盖（snowPull.bitableWriteback 结构，空值字段回退库内配置）",
    )
    bitable_module_backfill: dict[str, Any] | None = Field(
        default=None,
        description="模块回填段临时配置覆盖（snowPull.bitableModuleBackfill 的 appToken/tableId，空值回退库内配置）",
    )
    bitable_common: dict[str, Any] | None = Field(
        default=None, description="多维表格公共配置临时覆盖（appId/appSecret/appToken/tableId）"
    )
    feishu_auth: dict[str, Any] | None = Field(default=None, description="飞书凭证临时覆盖（appId/appSecret）")

    @model_validator(mode="after")
    def validate_writeback_preview(self):
        """
        归一化覆盖段：整体非 dict 时置空，避免下游逐键判断。
        :return: 当前模型。
        """
        if not isinstance(self.bitable_writeback, dict):
            self.bitable_writeback = None
        if not isinstance(self.bitable_module_backfill, dict):
            self.bitable_module_backfill = None
        if not isinstance(self.bitable_common, dict):
            self.bitable_common = None
        if not isinstance(self.feishu_auth, dict):
            self.feishu_auth = None
        return self


class TicketSnowWritebackTicketFieldOptionModel(BaseModel):
    """
    SN 回写内部工单字段选项（分组结构单项）。
    """

    model_config = ConfigDict(alias_generator=to_camel)

    value: str = Field(description="内部字段名（ORM 列名或 extra_data 顶层键）")
    label: str = Field(description="展示文案（中文注释+字段名）")
    is_datetime: bool = Field(default=False, description="是否时间类型字段（供写入类型建议=日期）")


class TicketSnowWritebackTicketFieldGroupModel(BaseModel):
    """
    SN 回写内部工单字段分组（分组结构）。
    """

    model_config = ConfigDict(alias_generator=to_camel)

    key: str = Field(description="分组键")
    label: str = Field(description="分组展示名")
    options: list[TicketSnowWritebackTicketFieldOptionModel] = Field(default_factory=list, description="分组内选项")


class TicketSnowWritebackTicketFieldOptionsResponseModel(BaseModel):
    """
    SN 回写内部工单字段选项响应模型。
    """

    model_config = ConfigDict(alias_generator=to_camel)

    groups: list[TicketSnowWritebackTicketFieldGroupModel] = Field(default_factory=list, description="分组列表")
    total_count: int = Field(default=0, description="选项总数")
