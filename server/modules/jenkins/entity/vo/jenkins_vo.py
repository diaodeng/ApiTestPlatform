from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query

# 顶层 Job 名称约束：仅允许字母数字与 . _ -，禁止斜杠/反斜杠/..，
# 便于直接拼接 URL 路径段（/job/{job_name}/...）且天然排除目录穿越与多级路径。
JOB_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"

# 绑定归属范围：shared=管理员配置的共享实例；personal=用户自助的个人实例
OWNER_SCOPE_SHARED = "shared"
OWNER_SCOPE_PERSONAL = "personal"


class JenkinsBaseModel(BaseModel):
    """Jenkins 接口模型基础类：camelCase 别名 + ORM 属性读取。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)


class JenkinsBindingResponseModel(JenkinsBaseModel):
    """可用实例（jenkins 绑定）响应模型：不含任何凭证敏感信息。

    ownerScope=shared 为管理员配置的共享实例；personal 为用户自建的个人实例；
    isDefault 为该用户当前的默认连接（进面板自动选中），由 sys_user_config 存储。
    """

    binding_id: int
    binding_name: str
    base_url: str
    owner_scope: Literal["shared", "personal"] = OWNER_SCOPE_SHARED
    is_default: bool = False
    enabled: bool = True
    credential_name: str = ""
    update_time: object | None = None


@as_query
class JenkinsBindingQueryModel(JenkinsBaseModel):
    """实例列表查询模型（保留位：当前全量返回，不分页）。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    keyword: str | None = None


class JenkinsMyBindingSaveModel(JenkinsBaseModel):
    """我的 Jenkins 新增/更新请求（用户自助）。

    更新时带 bindingId 且必须是本人 personal 绑定；token 留空表示沿用原 Token。
    """

    binding_id: int | None = None
    binding_name: str = Field(min_length=1, max_length=128)
    base_url: str = Field(min_length=1, max_length=500)
    username: str = Field(min_length=1, max_length=64)
    token: str = Field(default="", max_length=256)

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        """归一化基础地址：去首尾空白与结尾斜杠，仅允许 http/https。"""
        url = value.strip().rstrip("/")
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("Jenkins 地址必须以 http:// 或 https:// 开头")
        return url


class JenkinsDefaultBindingSaveModel(JenkinsBaseModel):
    """默认连接设置请求：bindingId 必须是当前用户可见的实例。"""

    binding_id: int


class JenkinsBuildTriggerModel(JenkinsBaseModel):
    """参数化构建触发请求：参数键值对原样透传给 buildWithParameters。"""

    parameters: dict[str, str] = Field(default_factory=dict, description="构建参数（键=参数名，值=字符串化参数值）")


@as_query
class JenkinsConsoleQueryModel(JenkinsBaseModel):
    """增量日志查询模型：start 为 Jenkins progressiveText 的偏移量。"""

    start: int = Field(default=0, ge=0)


@as_query
class JenkinsAuditQueryModel(JenkinsBaseModel):
    """操作审计分页查询模型。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    binding_id: int | None = None
    job_name: str | None = None
    page_num: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class JenkinsJobResponseModel(JenkinsBaseModel):
    """Job 列表项响应模型。"""

    name: str
    url: str = ""
    color: str = ""
    # color=notbuilt 时 last_build 可能为空
    last_build_number: int | None = None
    last_build_result: str | None = None
    last_build_timestamp: int | None = None


class JenkinsJobDetailResponseModel(JenkinsJobResponseModel):
    """Job 详情响应模型：含参数定义（供 App 动态渲染构建表单）。"""

    display_name: str = ""
    description: str = ""
    in_queue: bool = False
    next_build_number: int | None = None
    parameters: list["JenkinsParameterModel"] = Field(default_factory=list)


class JenkinsParameterModel(JenkinsBaseModel):
    """构建参数定义（已归一为 App 可直接渲染的四类）。"""

    name: str
    # text=文本输入 / choice=下拉 / boolean=开关 / password=密码输入
    param_type: Literal["text", "choice", "boolean", "password"] = "text"
    default_value: str = ""
    choices: list[str] = Field(default_factory=list)
    description: str = ""
    # choices 为空时为 True：下拉参数的选项不可用（如 Active Choices 动态脚本参数），
    # App 应降级为文本输入并预填默认值
    choices_missing: bool = False


class JenkinsBuildParameterModel(JenkinsBaseModel):
    """构建触发参数键值对（密码参数已掩码）。"""

    name: str
    value: str = ""


class JenkinsBuildResponseModel(JenkinsBaseModel):
    """构建状态响应模型。"""

    number: int
    building: bool = False
    result: str | None = None
    timestamp: int | None = None
    duration: int | None = None
    estimated_duration: int | None = None
    url: str = ""
    parameters: list[JenkinsBuildParameterModel] = Field(default_factory=list)


class JenkinsBuildTriggerResponseModel(JenkinsBaseModel):
    """触发构建响应：build_number 可能暂缺（队列尚未调度完成）。"""

    queue_item_id: int | None = None
    build_number: int | None = None
    resolved: bool = False
    message: str = ""


class JenkinsConsoleResponseModel(JenkinsBaseModel):
    """增量日志响应：text 为已清洗 ANSI 后的文本；offset 供下一次请求透传。"""

    text: str = ""
    offset: int = 0
    more_data: bool = False
    building: bool = False
    result: str | None = None
    truncated: bool = Field(default=False, description="本次返回是否因单次上限被截断")


JenkinsJobDetailResponseModel.model_rebuild()
