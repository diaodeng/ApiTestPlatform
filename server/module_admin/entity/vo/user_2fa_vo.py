from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel

from module_admin.annotation.pydantic_annotation import as_query

# 二次认证渠道常量
TWO_FA_METHOD_TOTP = 'totp'
TWO_FA_METHOD_EMAIL = 'email'
# 一期支持的渠道集合（短信/飞书/微信为预留，二期实现）
TWO_FA_SUPPORTED_METHODS = [TWO_FA_METHOD_TOTP, TWO_FA_METHOD_EMAIL]
# 渠道展示名映射（接口返回给前端使用）
TWO_FA_METHOD_LABELS = {
    'totp': '动态口令（TOTP）',
    'email': '邮箱验证码',
    'sms': '短信验证码',
    'feishu': '飞书',
    'wechat': '微信',
}


class TwoFaStatusModel(BaseModel):
    """
    用户二次认证状态响应模型（个人中心-安全设置页使用）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    enabled: Optional[bool] = False
    method: Optional[str] = None
    target: Optional[str] = None
    create_time: Optional[datetime] = None
    # 全局开关：关闭时用户不可使用二次认证
    global_enabled: Optional[bool] = False
    # 管理员允许的渠道列表
    allowed_methods: Optional[list[str]] = []
    # 是否命中强制策略（含超管强制）
    enforced: Optional[bool] = False
    # 强制模式下剩余宽限期天数（未强制时为None）
    grace_remaining_days: Optional[int] = None


class TwoFaSetupModel(BaseModel):
    """
    开始绑定二次认证请求模型
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    method: str
    # 邮箱渠道且用户未补录邮箱时必填：用于绑定的邮箱地址
    target: Optional[str] = None

    @field_validator('method')
    @classmethod
    def validate_method(cls, value: str) -> str:
        """
        校验渠道取值合法性
        :param value: 渠道值
        :return: 校验后的渠道值
        """
        normalized = (value or '').strip().lower()
        if normalized not in TWO_FA_SUPPORTED_METHODS:
            raise ValueError(f'不支持的二次认证渠道：{value}')
        return normalized


class TwoFaSetupResultModel(BaseModel):
    """
    开始绑定二次认证响应模型
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    method: Optional[str] = None
    # TOTP渠道：otpauth:// URI，前端渲染二维码
    otpauth_uri: Optional[str] = None
    # TOTP渠道：密钥明文（base32），供手动输入
    secret: Optional[str] = None
    # 验证码类渠道：验证码发送目标（脱敏）
    target_masked: Optional[str] = None


class TwoFaConfirmModel(BaseModel):
    """
    确认绑定二次认证请求模型（提交验证码完成绑定）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    method: str
    code: str
    # 邮箱渠道绑定时的接收邮箱（必须与 setup 阶段一致）
    target: Optional[str] = None

    @field_validator('code')
    @classmethod
    def validate_code(cls, value: str) -> str:
        """
        校验验证码格式（6位以内字母数字，TOTP为6位数字）
        :param value: 验证码
        :return: 校验后的验证码
        """
        normalized = (value or '').strip()
        if not normalized or len(normalized) > 8:
            raise ValueError('验证码格式不正确')
        return normalized


class TwoFaConfirmResultModel(BaseModel):
    """
    确认绑定二次认证响应模型（恢复码只在此刻返回一次）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    method: Optional[str] = None
    recovery_codes: Optional[list[str]] = []


class TwoFaDisableModel(BaseModel):
    """
    关闭二次认证请求模型（必须携带当前渠道验证码）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    code: str

    @field_validator('code')
    @classmethod
    def validate_code(cls, value: str) -> str:
        """
        校验验证码非空
        :param value: 验证码
        :return: 校验后的验证码
        """
        normalized = (value or '').strip()
        if not normalized:
            raise ValueError('请输入当前二次认证验证码')
        return normalized


class TwoFaVerifyLoginModel(BaseModel):
    """
    登录二次验证请求模型（携带中间态token调用）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    method: str
    code: str
    # 为 true 时按恢复码校验（一次性消费）；恢复码与渠道验证码格式无法可靠区分，需显式标志
    recovery: Optional[bool] = False


class TwoFaLoginChallengeModel(BaseModel):
    """
    登录二次验证挑战信息模型（前端进入验证页时获取）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    # 用户已绑定的渠道（绑定后固定）
    bound_method: Optional[str] = None
    # 验证码类渠道的脱敏接收目标
    target_masked: Optional[str] = None
    # 允许的渠道列表（未绑定时从管理员允许渠道中选择）
    allowed_methods: Optional[list[str]] = []
    # 是否强制模式（决定未绑定用户能否使用恢复码/联系管理员）
    enforced: Optional[bool] = False


class TwoFaEmailSenderConfigModel(BaseModel):
    """
    邮箱验证码渠道 SMTP 发信配置模型
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    host: Optional[str] = None
    port: Optional[int] = 465
    # true 使用 SSL 直连（465），false 使用 STARTTLS（587）
    ssl: Optional[bool] = True
    username: Optional[str] = None
    # 传入明文时后端加密存储；回显时为掩码
    password: Optional[str] = None
    # 发件人地址，为空时使用 username
    sender: Optional[str] = None


class TwoFaConfigModel(BaseModel):
    """
    管理员二次认证配置读取/保存模型
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    global_enabled: Optional[bool] = False
    enforced: Optional[bool] = False
    enforced_for_admin: Optional[bool] = False
    allowed_methods: Optional[list[str]] = []
    grace_period_days: Optional[int] = 3
    email_sender: Optional[TwoFaEmailSenderConfigModel] = None

    @field_validator('grace_period_days')
    @classmethod
    def validate_grace_period_days(cls, value: Optional[int]) -> Optional[int]:
        """
        校验宽限期天数范围
        :param value: 宽限期天数
        :return: 校验后的宽限期天数
        """
        if value is None:
            return value
        if value < 0 or value > 365:
            raise ValueError('宽限期天数需在 0-365 之间')
        return value

    @field_validator('allowed_methods')
    @classmethod
    def validate_allowed_methods(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        """
        校验允许渠道均为一期支持的渠道并去重
        :param value: 渠道列表
        :return: 去重后的渠道列表
        """
        if not value:
            return value
        normalized = []
        for item in value:
            method = (item or '').strip().lower()
            if method and method not in normalized:
                normalized.append(method)
        return normalized


@as_query
class TwoFaUserPageQueryModel(BaseModel):
    """
    用户二次认证绑定列表查询模型（管理员端）
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    user_name: Optional[str] = None
    method: Optional[str] = None
    status: Optional[str] = None
    # 是否仅返回已绑定用户（True=只返回已选择认证渠道的用户）
    bound: Optional[bool] = None
    page_num: Optional[int] = 1
    page_size: Optional[int] = 10


class TwoFaResetModel(BaseModel):
    """
    管理员重置用户二次认证请求模型
    """

    model_config = ConfigDict(alias_generator=to_camel, from_attributes=True, populate_by_name=True)

    user_id: int
