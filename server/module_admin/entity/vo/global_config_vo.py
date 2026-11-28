from typing import Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class GlobalConfigKey:
    """
    全局系统配置使用的参数键名清单（放实体层供服务/中间件共同引用，避免依赖链）。

    其中 captchaEnabled / registerUser 沿用账号自助既有键（可视化页与登录链路同源），
    其余为 sys.global.* 新键：未配置（缓存中无值或空串）时回退对应环境变量，
    保证存量部署在执行增量 SQL 前行为不变。
    """

    CAPTCHA_ENABLED = 'sys.account.captchaEnabled'
    REGISTER_USER = 'sys.account.registerUser'
    REGISTER_DEFAULT_DEPT_ID = 'sys.account.registerDefaultDeptId'
    REGISTER_DEFAULT_ROLE_IDS = 'sys.account.registerDefaultRoleIds'
    REGISTER_DEFAULT_POST_IDS = 'sys.account.registerDefaultPostIds'
    LOGIN_BLACK_IP_LIST = 'sys.login.blackIPList'
    USER_INIT_PASSWORD = 'sys.user.initPassword'
    CORS_ORIGINS = 'sys.global.corsOrigins'
    CORS_ORIGIN_REGEX = 'sys.global.corsOriginRegex'
    SAME_TIME_LOGIN = 'sys.global.sameTimeLogin'
    IP_LOCATION_QUERY = 'sys.global.ipLocationQuery'
    # 站点备案展示类配置：公开展示信息，无敏感语义，未配置（空串）即不展示，不设环境变量回退
    ICP_NUMBER = 'sys.global.icpNumber'
    COPYRIGHT_TEXT = 'sys.global.copyrightText'
    LAYOUT_ICP_VISIBLE = 'sys.global.layoutIcpVisible'
    # 站点品牌展示类配置：公开展示信息（logo 地址/文案），未配置（空串）时前端回退内置默认资源，不设环境变量回退
    BRAND_LOGIN_LOGO = 'sys.global.brandLoginLogo'
    BRAND_LOGIN_TITLE = 'sys.global.brandLoginTitle'
    BRAND_LOGIN_BACKGROUND = 'sys.global.brandLoginBackground'
    BRAND_SIDEBAR_LOGO = 'sys.global.brandSidebarLogo'
    BRAND_SIDEBAR_LOGO_COLLAPSED = 'sys.global.brandSidebarLogoCollapsed'
    BRAND_PAGE_TITLE = 'sys.global.brandPageTitle'
    BRAND_FAVICON = 'sys.global.brandFavicon'
    BRAND_LOADING_TEXT = 'sys.global.brandLoadingText'


class GlobalConfigModel(BaseModel):
    """
    全局系统配置模型（对应 web 端「系统管理-系统配置」页面，JSON 传输用 camelCase 别名）。

    语义约定：
    - 读取（GET）：所有字段返回**当前生效值**（sys_config 缓存优先，未配置时回退
      环境变量/默认值），前端展示为表单初值；
    - 保存（PUT）：字段为 None 表示不修改该项；布尔字段统一 true/false；
      corsOrigins 为来源列表（逐项 http/https 开头），corsOriginRegex 为可选的
      来源正则（需可编译，保存时校验）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    captcha_enabled: Optional[bool] = Field(default=None, description='登录验证码开关（sys.account.captchaEnabled）')
    register_user: Optional[bool] = Field(default=None, description='用户注册开关（sys.account.registerUser）')
    same_time_login: Optional[bool] = Field(default=None, description='允许账号多端同时登录开关')
    ip_location_query: Optional[bool] = Field(default=None, description='操作日志 IP 归属地查询开关')
    cors_origins: Optional[list[str]] = Field(default=None, description='跨域来源白名单（http/https 列表）')
    cors_origin_regex: Optional[str] = Field(default=None, description='跨域来源正则（可选，空串表示不启用）')
    register_default_dept_id: Optional[str] = Field(default=None, description='注册默认部门 ID（空=不设置）')
    register_default_role_ids: Optional[str] = Field(default=None, description='注册默认角色 ID 列表（逗号分隔）')
    register_default_post_ids: Optional[str] = Field(default=None, description='注册默认岗位 ID 列表（逗号分隔）')
    login_black_ip_list: Optional[str] = Field(default=None, description='登录 IP 黑名单（逗号分隔，精确匹配）')
    user_init_password: Optional[str] = Field(default=None, description='新建用户初始密码')
    icp_number: Optional[str] = Field(default=None, description='ICP 备案号（空=登录页/页脚不展示）')
    copyright_text: Optional[str] = Field(default=None, description='版权文案（空=登录页/页脚不展示）')
    layout_icp_visible: Optional[bool] = Field(default=None, description='登录后系统内页底部是否展示版权与备案号')
    # 站点品牌展示类配置：图片项存上传后的访问地址（/profile/... 或 http(s)://），空串表示未配置（前端回退内置默认资源）
    brand_login_logo: Optional[str] = Field(default=None, description='登录页/注册页 logo 图片地址（空=内置默认）')
    brand_login_title: Optional[str] = Field(default=None, description='登录页/注册页标题文案（空=内置默认）')
    brand_login_background: Optional[str] = Field(default=None, description='登录页背景图地址（空=内置默认）')
    brand_sidebar_logo: Optional[str] = Field(default=None, description='侧边栏展开 logo 图片地址（空=内置默认）')
    brand_sidebar_logo_collapsed: Optional[str] = Field(default=None, description='侧边栏折叠 logo 地址（空=内置默认）')
    brand_page_title: Optional[str] = Field(default=None, description='浏览器标签页标题（空=前端构建默认标题）')
    brand_favicon: Optional[str] = Field(default=None, description='标签页 favicon 图标地址（空=内置默认）')
    brand_loading_text: Optional[str] = Field(default=None, description='应用加载页提示文案（空=内置默认）')


class SiteFooterModel(BaseModel):
    """
    站点展示信息模型（免登录下发给登录页 / getInfo 下发给布局页脚与侧边栏）。

    仅包含公开展示字段（备案信息 + 品牌信息），不携带任何敏感配置；
    空串表示对应内容未配置，前端按各自内置默认资源渲染。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    icp_number: str = Field(default='', description='ICP 备案号（空=不展示）')
    copyright_text: str = Field(default='', description='版权文案（空=不展示）')
    layout_icp_visible: bool = Field(default=False, description='登录后系统内页底部是否展示版权与备案号')
    # 站点品牌展示字段：空串表示未配置，前端回退内置默认资源
    brand_login_logo: str = Field(default='', description='登录页/注册页 logo 图片地址（空=内置默认）')
    brand_login_title: str = Field(default='', description='登录页/注册页标题文案（空=内置默认）')
    brand_login_background: str = Field(default='', description='登录页背景图地址（空=内置默认）')
    brand_sidebar_logo: str = Field(default='', description='侧边栏展开状态 logo 地址（空=内置默认）')
    brand_sidebar_logo_collapsed: str = Field(default='', description='侧边栏折叠状态 logo 地址（空=内置默认）')
    brand_page_title: str = Field(default='', description='浏览器标签页标题（空=前端默认标题）')
    brand_favicon: str = Field(default='', description='标签页 favicon 地址（空=内置默认 /favicon.ico）')
    brand_loading_text: str = Field(default='', description='应用加载页提示文案（空=内置默认文案）')
