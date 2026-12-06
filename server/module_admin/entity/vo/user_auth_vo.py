from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel

# 三方登录渠道常量（一期企业微信，二期飞书）
OAUTH_PROVIDER_WECOM = 'wecom'
OAUTH_PROVIDER_FEISHU = 'feishu'
# 当前支持的渠道集合
OAUTH_SUPPORTED_PROVIDERS = [OAUTH_PROVIDER_WECOM, OAUTH_PROVIDER_FEISHU]
# 渠道展示名映射（返回给前端使用）
OAUTH_PROVIDER_LABELS = {
    OAUTH_PROVIDER_WECOM: '企业微信',
    OAUTH_PROVIDER_FEISHU: '飞书',
}

# 三方登录 sys_config 配置键
OAUTH_CONFIG_KEY = 'sys.login.oauth'

# OAuth 错误码（前端按 code 决定提示与跳转）
OAUTH_ERROR_STATE_INVALID = 'OAUTH_STATE_INVALID'
OAUTH_ERROR_CODE_EXCHANGE_FAILED = 'OAUTH_CODE_EXCHANGE_FAILED'
OAUTH_ERROR_PROVIDER_DISABLED = 'OAUTH_PROVIDER_DISABLED'
OAUTH_ERROR_EMAIL_EXISTS = 'OAUTH_EMAIL_EXISTS'
OAUTH_ERROR_NOT_BOUND = 'OAUTH_NOT_BOUND'
OAUTH_ERROR_AUTO_REGISTER_DISABLED = 'OAUTH_AUTO_REGISTER_DISABLED'
OAUTH_ERROR_USER_DISABLED = 'OAUTH_USER_DISABLED'
OAUTH_ERROR_ALREADY_BOUND = 'OAUTH_ALREADY_BOUND'


class OAuthWecomConfigModel(BaseModel):
    """
    企业微信渠道配置模型（sys.login.oauth JSON 内嵌段）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 渠道开关：关闭时登录页不展示入口、authUrl/login 接口直接拒绝
    enabled: Optional[bool] = False
    # 企业ID（corpid）
    corp_id: Optional[str] = ''
    # 自建应用 AgentId
    agent_id: Optional[str] = ''
    # 自建应用 Secret（管理端回显脱敏，掩码提交时保留原值）
    app_secret: Optional[str] = ''
    # 扫码登录回调地址（完整 URL，须与企业微信后台可信域名一致）
    redirect_uri: Optional[str] = ''


class OAuthFeishuConfigModel(BaseModel):
    """
    飞书渠道配置模型（sys.login.oauth JSON 内嵌段）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 渠道开关：关闭时登录页不展示入口、authUrl/login 接口直接拒绝
    enabled: Optional[bool] = False
    # 飞书应用 App ID（复用工单推送应用或独立登录应用均可）
    app_id: Optional[str] = ''
    # 飞书应用 App Secret（管理端回显脱敏，掩码提交时保留原值）
    app_secret: Optional[str] = ''
    # 授权回调地址（完整 URL，须与飞书开放平台应用的重定向 URL 一致）
    redirect_uri: Optional[str] = ''


class OAuthConfigModel(BaseModel):
    """
    三方登录管理员配置读取/保存模型（对应 sys_config 键 sys.login.oauth 的 JSON 内容）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    wecom: Optional[OAuthWecomConfigModel] = OAuthWecomConfigModel()
    feishu: Optional[OAuthFeishuConfigModel] = OAuthFeishuConfigModel()
    # 首次扫码登录且邮箱无法匹配到已有账号时，是否自动注册新系统账号
    auto_register: Optional[bool] = False


class OAuthProviderModel(BaseModel):
    """
    登录页渠道展示模型（免鉴权下发，仅含开关与展示名，不携带任何凭证）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: Optional[str] = None
    name: Optional[str] = None
    enabled: Optional[bool] = False


class OAuthAuthUrlModel(BaseModel):
    """
    授权跳转地址响应模型
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    auth_url: Optional[str] = None
    state: Optional[str] = None
    # 随 state 一起存入 Redis 的站内回跳目标（如 /ticket/detail/123），登录成功后回调页据此跳转
    redirect: Optional[str] = ''


class OAuthLoginModel(BaseModel):
    """
    三方登录请求模型（回调页携带授权码与状态码调用）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: str
    code: str
    state: str
    # 回调页发来的原始完整地址（含 query），用于服务端兜底解析回跳目标；仅放行站内路径
    from_url: Optional[str] = ''

    @field_validator('provider')
    @classmethod
    def validate_provider(cls, value: str) -> str:
        """
        校验渠道取值合法性
        :param value: 渠道值
        :return: 归一化后的渠道值
        """
        normalized = (value or '').strip().lower()
        if normalized not in OAUTH_SUPPORTED_PROVIDERS:
            raise ValueError(f'不支持的三方登录渠道：{value}')
        return normalized

    @field_validator('code', 'state')
    @classmethod
    def validate_non_empty(cls, value: str) -> str:
        """
        校验授权码与状态码非空
        :param value: 原始值
        :return: 归一化后的值
        """
        normalized = (value or '').strip()
        if not normalized:
            raise ValueError('授权码或状态码不能为空')
        return normalized


class OAuthLarkLoginModel(BaseModel):
    """
    飞书客户端内免登请求模型（webview打开平台时携带免登码，无state）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: str
    code: str

    @field_validator('provider')
    @classmethod
    def validate_provider(cls, value: str) -> str:
        """
        校验渠道取值合法性（免登仅支持飞书）
        :param value: 渠道值
        :return: 归一化后的渠道值
        """
        normalized = (value or '').strip().lower()
        if normalized != OAUTH_PROVIDER_FEISHU:
            raise ValueError(f'免登仅支持飞书渠道，不支持：{value}')
        return normalized

    @field_validator('code')
    @classmethod
    def validate_code(cls, value: str) -> str:
        """
        校验免登码非空
        :param value: 免登码
        :return: 归一化后的值
        """
        normalized = (value or '').strip()
        if not normalized:
            raise ValueError('免登码不能为空')
        return normalized


class OAuthBindModel(BaseModel):
    """
    登录态绑定三方账号请求模型（个人中心发起，回调页携带授权码调用）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    provider: str
    code: str
    state: str

    @field_validator('provider')
    @classmethod
    def validate_provider(cls, value: str) -> str:
        """
        校验渠道取值合法性
        :param value: 渠道值
        :return: 归一化后的渠道值
        """
        normalized = (value or '').strip().lower()
        if normalized not in OAUTH_SUPPORTED_PROVIDERS:
            raise ValueError(f'不支持的三方登录渠道：{value}')
        return normalized

    @field_validator('code', 'state')
    @classmethod
    def validate_non_empty(cls, value: str) -> str:
        """
        校验授权码与状态码非空
        :param value: 原始值
        :return: 归一化后的值
        """
        normalized = (value or '').strip()
        if not normalized:
            raise ValueError('授权码或状态码不能为空')
        return normalized


class SysUserAuthModel(BaseModel):
    """
    三方登录绑定信息模型（个人中心绑定列表展示）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    # BIGINT 主键按平台规范序列化为字符串，前端禁止 Number() 解析
    id: Optional[str] = None
    user_id: Optional[str] = None
    auth_type: Optional[str] = None
    # 三方身份标识（企业微信为 userid），对用户无意义、仅审计展示
    open_id: Optional[str] = None
    nick_name: Optional[str] = None
    create_time: Optional[datetime] = None


class OAuthBindingListModel(BaseModel):
    """
    当前用户三方绑定列表响应模型（含可用渠道，供个人中心渲染）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    bindings: Optional[list[SysUserAuthModel]] = []
    providers: Optional[list[OAuthProviderModel]] = []


class OAuthUnbindModel(BaseModel):
    """
    解除三方绑定请求模型（需校验登录密码）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 绑定记录ID（字符串透传，前端不得 Number() 解析）
    auth_id: str
    # 登录密码（解绑安全校验）
    password: str

    @field_validator('auth_id')
    @classmethod
    def validate_auth_id(cls, value: str) -> str:
        """
        校验绑定ID为纯数字字符串
        :param value: 绑定ID原始值
        :return: 归一化后的绑定ID
        """
        normalized = (value or '').strip()
        if not normalized.isdigit():
            raise ValueError('绑定ID格式不正确')
        return normalized

    @field_validator('password')
    @classmethod
    def validate_password(cls, value: str) -> str:
        """
        校验密码非空
        :param value: 密码原始值
        :return: 归一化后的密码
        """
        normalized = (value or '').strip()
        if not normalized:
            raise ValueError('请输入登录密码')
        return normalized


class OAuthWecomIdentityModel(BaseModel):
    """
    企业微信授权码换取的用户身份模型（服务端内部流转，不出接口）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 企业微信成员唯一标识 userid
    userid: Optional[str] = None
    # 成员姓名（可能为空）
    name: Optional[str] = None
    # 成员邮箱（可能为空；匹配与自动注册均依赖该字段）
    email: Optional[str] = None


class OAuthFeishuIdentityModel(BaseModel):
    """
    飞书授权码换取的用户身份模型（服务端内部流转，不出接口）
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    # 飞书用户 open_id（应用内唯一，作为 sys_user_auth.open_id 落库）
    open_id: Optional[str] = None
    # 飞书用户 union_id（开发者下唯一，落 sys_user_auth 预留列）
    union_id: Optional[str] = None
    # 用户姓名（可能为空）
    name: Optional[str] = None
    # 用户邮箱（可能为空或脱敏；匹配与自动注册均依赖该字段）
    email: Optional[str] = None
