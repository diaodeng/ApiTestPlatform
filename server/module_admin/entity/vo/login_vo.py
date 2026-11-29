from typing import Optional

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class UserLogin(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)

    user_name: str
    password: str
    code: Optional[str] = None
    uuid: Optional[str] = None
    login_info: Optional[dict] = None
    captcha_enabled: Optional[bool] = None


class UserRegister(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)

    username: str
    password: str
    confirm_password: str
    code: Optional[str] = None
    uuid: Optional[str] = None


class Token(BaseModel):
    access_token: str
    token_type: str


class CaptchaCode(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel)

    captcha_enabled: bool
    register_enabled: bool
    img: str
    uuid: str
    # 站点备案展示信息（公开展示字段，空串表示不渲染，供登录页底部展示）
    icp_number: Optional[str] = None
    copyright_text: Optional[str] = None
    # 站点品牌展示信息（公开展示字段，空串表示未配置，前端回退内置默认资源）
    brand_login_logo: Optional[str] = None
    brand_login_title: Optional[str] = None
    brand_login_background: Optional[str] = None
    brand_page_title: Optional[str] = None
    brand_favicon: Optional[str] = None
    brand_loading_text: Optional[str] = None


class SmsCode(BaseModel):
    is_success: Optional[bool] = None
    sms_code: str
    session_id: str
    message: Optional[str] = None