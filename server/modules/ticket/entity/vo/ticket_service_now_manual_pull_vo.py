"""ServiceNow 手动拉取接口的请求与响应模型。"""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ServiceNowManualPullTableModel(BaseModel):
    """描述本轮是否拉取某张表以及可选查询覆盖。"""

    model_config = ConfigDict(extra="forbid")

    table: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    query_override: str | list[str] | None = Field(default=None, alias="queryOverride")

    @field_validator("table")
    @classmethod
    def normalize_table(cls, value: str) -> str:
        """去除表名两侧空格并拒绝空值。"""
        normalized = value.strip()
        if not normalized:
            raise ValueError("表名不能为空")
        if not re.fullmatch(r"[a-zA-Z0-9_]+", normalized):
            raise ValueError("ServiceNow 表名仅允许字母、数字和下划线")
        return normalized


class ServiceNowManualPullRequestModel(BaseModel):
    """定义一次性 ServiceNow 拉取的表选择与查询覆盖。"""

    model_config = ConfigDict(extra="forbid")

    tables: list[ServiceNowManualPullTableModel] = Field(min_length=1, max_length=20)
    override_apply_window: bool | None = Field(default=None, alias="overrideApplyWindow")

    @field_validator("tables")
    @classmethod
    def require_selected_table(
        cls, value: list[ServiceNowManualPullTableModel]
    ) -> list[ServiceNowManualPullTableModel]:
        """要求至少勾选一张表且表名不能重复。"""
        selected = [row.table for row in value if row.enabled]
        if not selected:
            raise ValueError("请至少选择一张 ServiceNow 表")
        if len(selected) != len(set(selected)):
            raise ValueError("ServiceNow 表不能重复选择")
        return value


class ServiceNowManualPullFailureModel(BaseModel):
    """约束手动拉取摘要中的单条失败信息。"""

    table: str | None = None
    recordId: str | None = None
    ticketNo: str | None = None
    reason: str | None = None
    detail: str | None = None


class ServiceNowManualPullResponseModel(BaseModel):
    """约束手动拉取接口实际返回的核心统计摘要。"""

    triggerSource: str
    skipped: bool = False
    skipReason: str | None = None
    forceSync: bool = False
    conflictPolicy: str | None = None
    recordCount: int = 0
    syncedCount: int = 0
    skippedCount: int = 0
    failedCount: int = 0
    skipReasons: dict[str, int] = Field(default_factory=dict)
    failures: list[ServiceNowManualPullFailureModel] = Field(default_factory=list)
    configErrors: list[str] = Field(default_factory=list)
    model_config = ConfigDict(extra="ignore")


class ServiceNowManualPullApiResponseModel(BaseModel):
    """定义平台统一响应信封中的手动拉取数据结构。"""

    code: int
    msg: str
    data: ServiceNowManualPullResponseModel | None = None
    success: bool | None = None
    time: str | None = None
