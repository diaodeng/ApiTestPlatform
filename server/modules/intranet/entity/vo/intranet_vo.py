"""内网工具箱对外接口契约模型。

约定（与 AGENTS.md 一致）：
- camelCase 别名：前端（uni-app）统一使用 camelCase 字段；
- 响应中 BIGINT 主键/关联 ID 一律字符串化，避免超出 JavaScript 安全整数范围；
- 请求模型负责解析并校验（字符串形式的数字 ID 可被 Pydantic 解析为 int）。
"""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from modules.intranet.entity.do.intranet_do import SITE_ADAPTERS

# 归属范围常量：P1 只实现个人站点；shared 为 P2 预留
OWNER_SCOPE_PERSONAL = "personal"
OWNER_SCOPE_SHARED = "shared"

# 允许的站点入口协议：禁止 file/ftp 等非 HTTP 形态被 WebView 加载
ALLOWED_URL_SCHEMES = ("http", "https")


class IntranetBaseModel(BaseModel):
    """内网工具箱接口模型基础类：camelCase 别名 + ORM 属性读取。"""

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)


def _validate_http_url(value: str) -> str:
    """校验 URL 必须是 http/https 协议的绝对地址，返回去尾斜杠后的规范化结果。"""
    raw = (value or "").strip()
    if not raw.lower().startswith(ALLOWED_URL_SCHEMES):
        raise ValueError("地址必须以 http:// 或 https:// 开头")
    return raw.rstrip("/")


def _normalize_site_url(value: str) -> str:
    """站点地址规范化：剥离 #fragment 与 ?query（从浏览器复制的控制台地址常带 #/页面路径）。

    fragment 不会发给服务器，混入地址会让代登录 API 路径拼接错位（POST 到站点根路径，
    返回 200 的 HTML 页面而非 JSON，表现为"登录成功但响应无法解析"）。
    站点只保留 scheme://host[:port]/path；书签场景需保留完整地址，不使用本函数。
    """
    parts = urlsplit(_validate_http_url(value))
    return f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")


class IntranetSiteSaveModel(IntranetBaseModel):
    """站点新增/更新请求。

    - siteId 为空表示新增，否则为更新（必须是本人站点）；
    - password 留空表示沿用原凭证（更新场景）；username+password 齐备时创建/覆盖凭证；
    - autoLogin=true 且未提供凭证时拒绝保存。
    """

    site_id: str | None = None
    site_name: str = Field(min_length=1, max_length=128)
    site_url: str = Field(min_length=1, max_length=500)
    # auto=自动识别：保存时后端按站点指纹探测（PVE版本接口/首页HTML特征），识别不出退化为纯浏览器打开
    adapter: Literal["auto", "pve", "dockge", "nginxui", "generic", "none"] = "auto"
    # 归属范围：personal=个人站点（仅创建者可见）；shared=共享站点（需 intranet:shared:edit 权限）
    scope: Literal["personal", "shared"] = "personal"
    auto_login: bool = False
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=256)
    ssl_ignore: bool = False
    # 置位 sslIgnore 时必须为 true：代表前端已完成红字风险二次确认，后端据此留痕
    confirm_ssl_ignore: bool = False
    sort: int = 0
    remark: str = Field(default="", max_length=500)

    @field_validator("site_url")
    @classmethod
    def check_site_url(cls, value: str) -> str:
        """入口地址必须是 http/https 绝对地址，并剥离 #fragment/?query（防代登录路径错位）。"""
        return _normalize_site_url(value)

    @field_validator("adapter")
    @classmethod
    def check_adapter(cls, value: str) -> str:
        """适配器必须在受支持清单内。"""
        if value not in SITE_ADAPTERS:
            raise ValueError(f"不支持的适配器类型：{value}")
        return value


class IntranetSiteResponseModel(IntranetBaseModel):
    """站点响应：不含任何凭证敏感信息（hasCredential 只暴露有无）。"""

    site_id: str
    site_name: str
    site_url: str
    adapter: str
    auto_login: bool = False
    has_credential: bool = False
    binding_id: str | None = None
    owner_scope: str = OWNER_SCOPE_PERSONAL
    ssl_ignore: bool = False
    enabled: bool = True
    sort: int = 0
    remark: str = ""
    update_time: object | None = None


class IntranetBookmarkSaveModel(IntranetBaseModel):
    """书签新增/更新请求：bookmarkId 为空表示新增；siteId 可空=纯外链书签。"""

    bookmark_id: str | None = None
    site_id: str | None = None
    title: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=1000)
    sort: int = 0

    @field_validator("url")
    @classmethod
    def check_bookmark_url(cls, value: str) -> str:
        """书签地址必须是 http/https 绝对地址。"""
        return _validate_http_url(value)


class IntranetBookmarkResponseModel(IntranetBaseModel):
    """书签响应：siteId 关联站点时前端按站点流程打开（可能代登录）。"""

    bookmark_id: str
    site_id: str | None = None
    site_name: str | None = None
    title: str
    url: str
    sort: int = 0
    update_time: object | None = None


class IntranetLoginInjectItemModel(IntranetBaseModel):
    """代登录注入项：key/value 为站点会话标识，domain 仅 cookie 注入时使用。"""

    key: str
    value: str
    domain: str = ""


class IntranetLoginInjectModel(IntranetBaseModel):
    """注入契约：type=cookie 由前端写 document.cookie，type=localStorage 写站点 localStorage。"""

    type: Literal["cookie", "localStorage"]
    items: list[IntranetLoginInjectItemModel] = Field(default_factory=list)


class IntranetLoginResponseModel(IntranetBaseModel):
    """代登录响应：ok=false 时 error_code 供前端映射提示文案。"""

    mode: Literal["api"] = "api"
    ok: bool = False
    error_code: Literal[
        "credential_invalid", "site_unreachable", "ssl_error", "adapter_failed", "adapter_not_implemented", ""
    ] = ""
    message: str = ""
    inject: IntranetLoginInjectModel | None = None
    landing_url: str = ""


class IntranetProbeResponseModel(IntranetBaseModel):
    """站点可达性/证书探测结果：tlsError=true 时前端弹 SSL 提示弹窗。"""

    reachable: bool = False
    status: int | None = None
    tls_error: bool = False
    message: str = ""
