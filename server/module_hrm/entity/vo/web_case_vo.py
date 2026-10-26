from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_form, as_query
from module_hrm.entity.vo.common_vo import CommonDataModel, QueryModel


class WebJsonModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)


class WebLocatorModel(WebJsonModel):
    locator_snapshot_id: int | str | None = None
    locator_type: str = ""
    locator_value: dict[str, Any] | list[Any] | str | int | float | bool | None = None
    priority: int = 0
    enabled: bool = True


class WebTargetContextModel(WebJsonModel):
    page_url: str | None = None
    frame_url: str | None = None
    frame_chain: list[WebLocatorModel] = Field(default_factory=list)
    shadow_chain: list[WebLocatorModel] = Field(default_factory=list)


class WebTargetSnapshotModel(WebJsonModel):
    target_snapshot_id: int | str | None = None
    fingerprint: str | None = None
    element_text: str | None = None
    stable_score: float = 0
    context: WebTargetContextModel = Field(default_factory=WebTargetContextModel)
    locators: list[WebLocatorModel] = Field(default_factory=list)


class WebAssertionModel(WebJsonModel):
    assert_type: str = ""
    expected: Any = None
    operator: str | None = None
    actual_source: str | None = None
    enabled: bool = True
    wait_ms: int | None = None
    target_snapshot: WebTargetSnapshotModel | None = None


class WebPersistContextScopeModel(WebJsonModel):
    """保留浏览器状态作用域配置。"""

    key: str = ""
    label: str = ""
    host_patterns: list[str] = Field(default_factory=list)
    enabled: bool = True
    remark: str | None = None


class WebStepModel(WebJsonModel):
    step_id: int | str | None = None
    step_index: int = 0
    step_name: str = ""
    action_type: str = ""
    enabled: bool = True
    timeout_ms: int | None = None
    continue_on_failure: bool = False
    record_origin: str = "manual"
    element_id: int | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    assertions: list[WebAssertionModel] = Field(default_factory=list)
    raw_event: dict[str, Any] = Field(default_factory=dict)
    target_snapshot: WebTargetSnapshotModel | None = None


class WebCaseModel(CommonDataModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )

    web_case_id: int | str | None = None
    case_name: str | None = None
    project_id: int | None = None
    module_id: int | None = None
    start_url: str | None = None
    browser_name: str = "chromium"
    headless: bool = False
    runtime_settings: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = None
    sort: int = 0
    status: int = 2
    remark: str | None = None


class WebCaseDetailModel(WebCaseModel):
    steps: list[WebStepModel] = Field(default_factory=list)


class WebCaseQueryModel(QueryModel):
    web_case_id: int | str | None = None
    case_name: str | None = None
    project_id: int | None = None
    module_id: int | None = None
    browser_name: str | None = None
    manager: int | None = None


@as_query
@as_form
class WebCasePageQueryModel(WebCaseQueryModel):
    pass


class AddWebCaseModel(WebCaseDetailModel):
    pass


class DeleteWebCaseModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)

    web_case_ids: str
    update_by: str | None = None
    update_time: datetime | None = None


class WebRecordingOptionsModel(WebJsonModel):
    mode: str = "custom"
    capture_navigation: bool = True
    capture_clicks: bool = True
    capture_inputs: bool = True
    capture_assertions: bool = True
    capture_hover: bool = False
    auto_assert_text_on_click: bool = False
    assertion_attach_mode: str = "inside_step"
    include_iframe_context: bool = True
    include_shadow_context: bool = True
    save_html_snapshot: bool = False
    text_assertion_max_length: int = 120
    close_browser_on_stop: bool | None = None
    window_maximize: bool = False
    window_width: int | None = None
    window_height: int | None = None
    prefer_locator_order: list[str] = Field(
        default_factory=lambda: ["role", "label", "placeholder", "text", "test_id", "css", "xpath"]
    )


class WebRecordingSessionModel(CommonDataModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )

    recording_id: int | str | None = None
    web_case_id: int | None = None
    # 录制来源：web_case=用例录制（默认），config_task=配置任务录制；
    # 仅用于列表筛选与展示，不影响录制与回放执行链路。
    source: str = "web_case"
    agent_id: int | None = None
    agent_code: str | None = None
    session_name: str | None = None
    start_url: str | None = None
    browser_name: str = "chromium"
    headless: bool = False
    options: WebRecordingOptionsModel = Field(default_factory=WebRecordingOptionsModel)
    status: int = 1
    started_at: datetime | None = None
    ended_at: datetime | None = None
    last_event_at: datetime | None = None
    error_message: str | None = None
    result_summary: dict[str, Any] = Field(default_factory=dict)


class WebRecordingEventModel(CommonDataModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )

    event_id: int | str | None = None
    recording_id: int | None = None
    event_index: int = 0
    event_type: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class WebRecordingStepDeleteRequestModel(WebJsonModel):
    """Web 录制步骤删除请求。"""

    recording_id: int
    step_id: int | str | None = None
    step_index: int | None = None
    event_id: int | str | None = None
    event_index: int | None = None


class WebRecordingDetailModel(WebRecordingSessionModel):
    events: list[WebRecordingEventModel] = Field(default_factory=list)
    steps: list[WebStepModel] = Field(default_factory=list)


class WebRecordingSessionQueryModel(QueryModel):
    recording_id: int | str | None = None
    web_case_id: int | None = None
    # 录制来源筛选：web_case=用例录制，config_task=配置任务录制；空=不过滤（全部）。
    source: str | None = None
    agent_id: int | None = None
    agent_code: str | None = None
    session_name: str | None = None


@as_query
class WebRecordingSessionPageQueryModel(WebRecordingSessionQueryModel):
    pass


class WebCaseRunRecordModel(CommonDataModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )

    web_case_run_id: int | str | None = None
    web_case_id: int | None = None
    # 录制回放执行记录指向来源录制会话；用例执行记录为空。
    recording_id: int | str | None = None
    agent_id: int | None = None
    agent_code: str | None = None
    trigger_type: str = "manual"
    status: int = 9
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_ms: int = 0
    result: dict[str, Any] = Field(default_factory=dict)
    error_message: str | None = None


class WebCaseRunDetailModel(WebCaseRunRecordModel):
    case_name: str | None = None


class WebCaseRunRecordQueryModel(QueryModel):
    web_case_run_id: int | str | None = None
    web_case_id: int | None = None
    # 录制回放记录筛选：按来源录制会话过滤。
    recording_id: int | str | None = None
    agent_id: int | None = None
    agent_code: str | None = None
    trigger_type: str | None = None


@as_query
class WebCaseRunRecordPageQueryModel(WebCaseRunRecordQueryModel):
    pass


class WebCaseRunRequestModel(WebJsonModel):
    web_case_id: int
    agent_id: int | None = None
    agent_code: str | None = None
    browser_name: str | None = None
    headless: bool | None = None
    close_browser_on_finish: bool | None = None
    state_source_type: str | None = None
    persist_context_enabled: bool = False
    persist_context_auto_sync_session: bool = True
    persist_context_key: str | None = None
    credential_binding_id: str | None = None
    runtime_overrides: dict[str, Any] = Field(default_factory=dict)
    manual_login_enabled: bool = False
    manual_login_wait_sec: int = 120
    manual_login_require_confirm: bool = False
    save_screenshot_on_failure: bool = True
    continue_on_failure: bool = False
    trigger_type: str = "manual"


class WebRecordingStartRequestModel(WebJsonModel):
    web_case_id: int | None = None
    # 录制来源：web_case=用例录制（默认，Web 测试管理页），config_task=配置任务录制。
    # 仅用于列表筛选与展示；不传时按 web_case 兼容既有调用方。
    source: str = "web_case"
    agent_id: int | None = None
    agent_code: str | None = None
    session_name: str | None = None
    start_url: str
    browser_name: str = "chromium"
    headless: bool = False
    state_source_type: str | None = None
    persist_context_enabled: bool = False
    persist_context_auto_sync_session: bool = True
    persist_context_key: str | None = None
    credential_binding_id: str | None = None
    runtime_overrides: dict[str, Any] = Field(default_factory=dict)
    manual_login_enabled: bool = False
    manual_login_wait_sec: int = 120
    manual_login_require_confirm: bool = False
    recording_options: WebRecordingOptionsModel = Field(default_factory=WebRecordingOptionsModel)


class WebCaseRunContinueRequestModel(WebJsonModel):
    web_case_run_id: int
    agent_id: int | None = None
    agent_code: str | None = None


class WebCaseRunStopRequestModel(WebJsonModel):
    web_case_run_id: int
    agent_id: int | None = None
    agent_code: str | None = None
    reason: str | None = None


class WebCaseRunCancelRequestModel(WebCaseRunStopRequestModel):
    pass


class WebRecordingStopRequestModel(WebJsonModel):
    recording_id: int
    agent_id: int | None = None
    agent_code: str | None = None
    close_browser_on_stop: bool | None = None


class WebRecordingCreateCredentialRequestModel(WebJsonModel):
    """将录制过程最终浏览器状态保存为统一凭证。"""

    credential_name: str
    binding_name: str | None = None
    target_url: str | None = None
    sharing_mode: str = "shared_read"


class WebRecordingContinueRequestModel(WebJsonModel):
    recording_id: int
    agent_id: int | None = None
    agent_code: str | None = None


class WebRecordingCancelRequestModel(WebJsonModel):
    recording_id: int
    agent_id: int | None = None
    agent_code: str | None = None
    reason: str | None = None


class WebRecordingApplyRequestModel(WebJsonModel):
    recording_id: int
    web_case_id: int | None = None
    replace_steps: bool = True


class WebRecordingSaveCaseRequestModel(WebJsonModel):
    recording_id: int
    case_name: str
    project_id: int | None = None
    module_id: int | None = None
    start_url: str | None = None
    browser_name: str | None = None
    headless: bool | None = None
    notes: str | None = None
    status: int = 2
    remark: str | None = None


class WebRecordingReplayRequestModel(WebJsonModel):
    recording_id: int
    agent_id: int | None = None
    agent_code: str | None = None
    browser_name: str | None = None
    headless: bool | None = None
    close_browser_on_finish: bool | None = None
    persist_context_enabled: bool = False
    persist_context_auto_sync_session: bool = True
    persist_context_key: str | None = None
    credential_binding_id: str | None = None
    runtime_overrides: dict[str, Any] = Field(default_factory=dict)
    save_screenshot_on_failure: bool = True
    continue_on_failure: bool = False


class WebLocatorProbeItemModel(WebJsonModel):
    """定位器探针的单个候选：与步骤定位器快照同构（type+value）。"""

    locator_type: str
    locator_value: dict[str, Any] = Field(default_factory=dict)


class WebLocatorProbeRequestModel(WebJsonModel):
    """定位器探针请求（编辑器生成器"验证"按钮下发）。

    agent_id/agent_code 与执行/录制同一套 AgentSelect 双值形态，至少传一个。
    url 可选：探针浏览器先导航到该地址再解析（免登录页面场景）；
    browser_session_id 可选：复用该录制会话的活跃页面（有登录态，URL 不生效）。
    """

    agent_id: int | None = None
    agent_code: str | None = None
    url: str | None = Field(default=None, max_length=2048)
    browser_session_id: str | None = None
    selectors: list[WebLocatorProbeItemModel] = Field(min_length=1, max_length=10)
    timeout_ms: int = Field(default=3000, ge=500, le=10000)


class WebLocatorProbeSampleModel(WebJsonModel):
    """探针命中元素的摘要（前 5 个）。"""

    index: int
    text: str = ""
    visible: bool = False


class WebLocatorProbeResultItemModel(WebJsonModel):
    """单个选择器的探针结果：count=None 表示解析异常（见 error）。"""

    locator_type: str
    locator_value: dict[str, Any] = Field(default_factory=dict)
    count: int | None = None
    samples: list[WebLocatorProbeSampleModel] = Field(default_factory=list)
    error: str | None = None


class WebLocatorProbeResponseModel(WebJsonModel):
    """探针响应：page_url 为实际解析页面（与请求 url 不一致说明被重定向）。"""

    probe_id: str = ""
    page_url: str = ""
    reused_session: bool = False
    results: list[WebLocatorProbeResultItemModel] = Field(default_factory=list)
