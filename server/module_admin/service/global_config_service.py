import json
import re
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from config.env import AppConfig, RedisInitKeyConfig
from module_admin.dao.config_dao import ConfigDao
from module_admin.entity.do.config_do import SysConfig
from module_admin.entity.vo.common_vo import CrudResponseModel
from module_admin.entity.vo.global_config_vo import GlobalConfigKey, GlobalConfigModel, SiteFooterModel
from module_admin.service.config_service import ConfigService
from utils.log_util import logger


def _sys_config_cache_prefix() -> str:
    """sys_config 统一缓存键前缀（与参数管理缓存同一命名空间）。"""
    return f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:"


class GlobalConfigService:
    """
    全局系统配置服务：可视化维护跨域、验证码、同时登录等全局开关。

    数据链路：sys_config 表（持久化）→ Redis 缓存（sys_config 统一前缀）→
    各读取点（CORS 中间件、登录链路、日志装饰器）按键读取，未配置回退 env。
    保存后全量刷新 sys_config 缓存，CORS 中间件按进程内 30 秒缓存自动收敛生效。
    """

    @classmethod
    async def _get_cached_value(cls, redis: Redis, config_key: str):
        """
        从 Redis 读取 sys_config 缓存值。
        :param redis: redis 对象
        :param config_key: 参数键名
        :return: 值（字符串或 None，None 表示缓存中未配置该键）
        """
        try:
            raw = await redis.get(_sys_config_cache_prefix() + config_key)
        except Exception as e:
            # Redis 异常时按"未配置"处理，读取点各自回退环境变量（不阻断主流程）
            logger.warning(f'读取全局配置缓存失败 key={config_key}：{e}')
            return None
        if raw is None:
            return None
        text = str(raw)
        return text.strip() if text else None

    @classmethod
    async def _resolve_value(cls, redis: Redis, config_key: str, env_value):
        """
        解析某配置项的当前生效值：sys_config 缓存优先，未配置回退环境变量值。
        :param redis: redis 对象
        :param config_key: 参数键名
        :param env_value: 环境变量回退值（来自 AppConfig）
        :return: (生效值字符串, 是否来自数据库配置)
        """
        cached = await cls._get_cached_value(redis, config_key)
        if cached is not None:
            return cached, True
        return (str(env_value) if env_value is not None else ''), False

    @classmethod
    def _parse_bool(cls, value: str, default: bool) -> bool:
        """
        解析布尔配置值（true/1/y 视为真，其余视为假，空值取默认）。
        """
        text = str(value or '').strip().lower()
        if not text:
            return default
        return text in ('true', '1', 'y', 'yes')

    @classmethod
    async def get_global_config_services(cls, redis: Redis) -> GlobalConfigModel:
        """
        组装「系统配置」页面数据：返回各配置项当前生效值（含 env 回退）。
        :param redis: redis 对象
        :return: GlobalConfigModel（全字段有值）
        """
        cors_origins_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.CORS_ORIGINS, AppConfig.app_origins)
        try:
            parsed_origins = json.loads(cors_origins_raw)
            cors_origins = [str(item) for item in parsed_origins] if isinstance(parsed_origins, list) else []
        except Exception:
            cors_origins = []

        same_time_login_raw, _ = await cls._resolve_value(
            redis, GlobalConfigKey.SAME_TIME_LOGIN, AppConfig.app_same_time_login
        )
        ip_location_raw, _ = await cls._resolve_value(
            redis, GlobalConfigKey.IP_LOCATION_QUERY, AppConfig.app_ip_location_query
        )
        captcha_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.CAPTCHA_ENABLED, 'true')
        register_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.REGISTER_USER, 'false')
        cors_regex, _ = await cls._resolve_value(redis, GlobalConfigKey.CORS_ORIGIN_REGEX, AppConfig.app_origin_regex)

        # 注册默认值与黑名单/初始密码：无 env 对应项，未配置回退种子口径（空/'123456'）
        register_dept_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.REGISTER_DEFAULT_DEPT_ID, '')
        register_roles_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.REGISTER_DEFAULT_ROLE_IDS, '')
        register_posts_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.REGISTER_DEFAULT_POST_IDS, '')
        black_ip_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.LOGIN_BLACK_IP_LIST, '')
        init_password_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.USER_INIT_PASSWORD, '123456')

        # 站点备案展示类配置：公开展示信息，无 env 对应项，未配置回退空串/False（即不展示）
        icp_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.ICP_NUMBER, '')
        copyright_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.COPYRIGHT_TEXT, '')
        layout_icp_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.LAYOUT_ICP_VISIBLE, 'false')

        # 站点品牌展示类配置：公开展示信息，无 env 对应项，未配置回退空串（前端回退内置默认资源）
        brand_login_logo_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_LOGO, '')
        brand_login_title_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_TITLE, '')
        brand_login_background_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_BACKGROUND, '')
        brand_sidebar_logo_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_SIDEBAR_LOGO, '')
        brand_sidebar_logo_collapsed_raw, _ = await cls._resolve_value(
            redis, GlobalConfigKey.BRAND_SIDEBAR_LOGO_COLLAPSED, '')
        brand_page_title_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_PAGE_TITLE, '')
        brand_favicon_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_FAVICON, '')
        brand_loading_text_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOADING_TEXT, '')

        return GlobalConfigModel(
            captchaEnabled=cls._parse_bool(captcha_raw, True),
            registerUser=cls._parse_bool(register_raw, False),
            sameTimeLogin=cls._parse_bool(same_time_login_raw, True),
            ipLocationQuery=cls._parse_bool(ip_location_raw, True),
            corsOrigins=cors_origins,
            corsOriginRegex=cors_regex,
            registerDefaultDeptId=register_dept_raw,
            registerDefaultRoleIds=register_roles_raw,
            registerDefaultPostIds=register_posts_raw,
            loginBlackIpList=black_ip_raw,
            userInitPassword=init_password_raw,
            icpNumber=icp_raw,
            copyrightText=copyright_raw,
            layoutIcpVisible=cls._parse_bool(layout_icp_raw, False),
            brandLoginLogo=brand_login_logo_raw,
            brandLoginTitle=brand_login_title_raw,
            brandLoginBackground=brand_login_background_raw,
            brandSidebarLogo=brand_sidebar_logo_raw,
            brandSidebarLogoCollapsed=brand_sidebar_logo_collapsed_raw,
            brandPageTitle=brand_page_title_raw,
            brandFavicon=brand_favicon_raw,
            brandLoadingText=brand_loading_text_raw,
        )

    # ===== 启动种子（幂等补齐，无需手动执行 SQL） =====

    @classmethod
    def ensure_param_config_rows(cls, db) -> None:
        """
        启动时自动补齐全局系统配置的参数种子行（幂等：按 config_key 判重）。
        参照二次认证域 ensure_param_config_rows 模式：插入不指定 config_id，
        由自增主键分配，避免与既有业务库中已占用的主键段冲突；
        种子值取当前环境变量口径，保证「参数设置」页可见且行为与升级前一致。
        仅补 sys.global.* 新键；captchaEnabled/registerUser 沿用 apitest.sql 既有种子。
        :param db: 同步数据库会话（由 lifespan 在 Redis 缓存初始化前调用）
        """
        defaults = [
            (
                GlobalConfigKey.CORS_ORIGINS,
                '全局系统配置-跨域来源白名单',
                AppConfig.app_origins if AppConfig.app_origins else '[]',
                '跨域来源白名单 JSON 数组（http/https 完整来源）；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.CORS_ORIGIN_REGEX,
                '全局系统配置-跨域来源正则',
                AppConfig.app_origin_regex or '',
                '跨域来源正则（可选，正则命中的来源同样放行）；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.SAME_TIME_LOGIN,
                '全局系统配置-允许账号同时登录',
                'true' if AppConfig.app_same_time_login else 'false',
                'true=同一账号多端同时在线；false=后登录挤掉先登录；系统配置页可视化维护',
            ),
            (
                GlobalConfigKey.IP_LOCATION_QUERY,
                '全局系统配置-操作日志IP归属地查询',
                'true' if AppConfig.app_ip_location_query else 'false',
                '操作/登录日志是否查询并记录 IP 归属地；系统配置页可视化维护',
            ),
            # 以下 5 键仅在 apitest.sql 全量初始化时落库，此前 dev 库启动不补齐；
            # 纳入启动种子后保证全新库也有默认行（注册默认值/黑名单空串、初始密码 123456）
            (
                GlobalConfigKey.REGISTER_DEFAULT_DEPT_ID,
                '账号自助-注册默认部门ID',
                '',
                '注册时默认部门ID，留空则不设置，示例：103',
            ),
            (
                GlobalConfigKey.REGISTER_DEFAULT_ROLE_IDS,
                '账号自助-注册默认角色ID列表',
                '',
                '注册时默认角色ID列表，逗号分隔，留空则不设置，示例：2,3',
            ),
            (
                GlobalConfigKey.REGISTER_DEFAULT_POST_IDS,
                '账号自助-注册默认岗位ID列表',
                '',
                '注册时默认岗位ID列表，逗号分隔，留空则不设置，示例：1,4',
            ),
            (
                GlobalConfigKey.LOGIN_BLACK_IP_LIST,
                '用户登录-黑名单列表',
                '',
                '登录 IP 黑名单，逗号分隔，精确匹配 X-Forwarded-For（代码实际口径）',
            ),
            (
                GlobalConfigKey.USER_INIT_PASSWORD,
                '用户管理-账号初始密码',
                '123456',
                '新建用户的初始密码',
            ),
            # 站点备案展示类配置：申请到备案号后在本页配置即可展示，未配置（空串）不展示
            (
                GlobalConfigKey.ICP_NUMBER,
                '全局系统配置-ICP备案号',
                '',
                '登录页底部展示的 ICP 备案号（如：京ICP备2025xxxxxx号-1），留空不展示；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.COPYRIGHT_TEXT,
                '全局系统配置-版权文案',
                '',
                '登录页底部展示的版权文案（如：Copyright © 2026 T-Runner），留空不展示；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.LAYOUT_ICP_VISIBLE,
                '全局系统配置-登录后页脚展示备案信息',
                'false',
                'true=登录后系统内页底部展示版权与备案号；false=仅登录页展示；系统配置页可视化维护',
            ),
            # 站点品牌展示类配置：图片项存上传后的访问地址，未配置（空串）时前端回退内置默认资源
            (
                GlobalConfigKey.BRAND_LOGIN_LOGO,
                '全局系统配置-登录页logo图片',
                '',
                '登录页/注册页 logo 图片地址（上传后形如 /profile/upload/...），留空用内置默认；可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_LOGIN_TITLE,
                '全局系统配置-登录页标题文案',
                '',
                '登录页/注册页标题文案（如：T-Runner 自动化测试平台），留空使用内置默认；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_LOGIN_BACKGROUND,
                '全局系统配置-登录页背景图',
                '',
                '登录页背景图地址（上传后形如 /profile/upload/...），留空使用内置默认；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_SIDEBAR_LOGO,
                '全局系统配置-侧边栏logo展开图',
                '',
                '侧边栏展开状态 logo 图片地址，留空使用内置默认；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_SIDEBAR_LOGO_COLLAPSED,
                '全局系统配置-侧边栏logo折叠图',
                '',
                '侧边栏折叠状态 logo 图片地址，留空使用内置默认；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_PAGE_TITLE,
                '全局系统配置-浏览器标签页标题',
                '',
                '浏览器标签页标题，留空使用前端构建默认标题；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_FAVICON,
                '全局系统配置-标签页favicon图标',
                '',
                '浏览器标签页 favicon 图标地址（ico/png），留空使用内置默认；系统配置页可视化维护，热生效',
            ),
            (
                GlobalConfigKey.BRAND_LOADING_TEXT,
                '全局系统配置-加载页提示文案',
                '',
                '应用加载页提示文案，留空使用内置默认；本地有缓存后下次访问生效；系统配置页可视化维护',
            ),
        ]
        now = datetime.now()
        created = 0
        for config_key, config_name, config_value, remark in defaults:
            if ConfigDao.get_config_detail_by_key_sync(db, config_key):
                continue
            db.add(
                SysConfig(
                    config_name=config_name,
                    config_key=config_key,
                    config_value=config_value,
                    config_type='Y',
                    create_by='permission_sync',
                    create_time=now,
                    remark=remark,
                )
            )
            created += 1
        if created:
            logger.info(f'全局系统配置参数种子已补齐 {created} 条')

    # ===== 供各读取点使用的布尔快捷方法（登录链路/日志装饰器/中间件） =====

    @classmethod
    async def is_same_time_login_enabled(cls, redis: Redis) -> bool:
        """是否允许账号多端同时登录（未配置回退 env APP_SAME_TIME_LOGIN）。"""
        value, _ = await cls._resolve_value(redis, GlobalConfigKey.SAME_TIME_LOGIN, AppConfig.app_same_time_login)
        return cls._parse_bool(value, True)

    @classmethod
    async def is_ip_location_query_enabled(cls, redis: Redis) -> bool:
        """是否开启操作日志 IP 归属地查询（未配置回退 env APP_IP_LOCATION_QUERY）。"""
        value, _ = await cls._resolve_value(redis, GlobalConfigKey.IP_LOCATION_QUERY, AppConfig.app_ip_location_query)
        return cls._parse_bool(value, True)

    # ===== 站点备案展示信息（免登录下发：登录页 / getInfo → 布局页脚） =====

    @classmethod
    async def get_site_footer_services(cls, redis: Redis) -> SiteFooterModel:
        """
        组装站点展示信息（仅公开展示字段）：
        - icpNumber / copyrightText：空串表示对应内容不展示；
        - layoutIcpVisible：登录后系统内页底部是否展示版权与备案号；
        - brand* 品牌字段：空串表示未配置，前端回退内置默认资源。
        供 /captchaImage（登录页）与 /getInfo（布局页脚/侧边栏）两个下发点共用。
        :param redis: redis 对象
        :return: SiteFooterModel（全字段有值）
        """
        icp_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.ICP_NUMBER, '')
        copyright_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.COPYRIGHT_TEXT, '')
        layout_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.LAYOUT_ICP_VISIBLE, 'false')
        brand_login_logo_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_LOGO, '')
        brand_login_title_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_TITLE, '')
        brand_login_background_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOGIN_BACKGROUND, '')
        brand_sidebar_logo_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_SIDEBAR_LOGO, '')
        brand_sidebar_logo_collapsed_raw, _ = await cls._resolve_value(
            redis, GlobalConfigKey.BRAND_SIDEBAR_LOGO_COLLAPSED, '')
        brand_page_title_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_PAGE_TITLE, '')
        brand_favicon_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_FAVICON, '')
        brand_loading_text_raw, _ = await cls._resolve_value(redis, GlobalConfigKey.BRAND_LOADING_TEXT, '')
        return SiteFooterModel(
            icpNumber=icp_raw,
            copyrightText=copyright_raw,
            layoutIcpVisible=cls._parse_bool(layout_raw, False),
            brandLoginLogo=brand_login_logo_raw,
            brandLoginTitle=brand_login_title_raw,
            brandLoginBackground=brand_login_background_raw,
            brandSidebarLogo=brand_sidebar_logo_raw,
            brandSidebarLogoCollapsed=brand_sidebar_logo_collapsed_raw,
            brandPageTitle=brand_page_title_raw,
            brandFavicon=brand_favicon_raw,
            brandLoadingText=brand_loading_text_raw,
        )

    # ===== 保存 =====

    @classmethod
    def _validate_config_model(cls, page_object: GlobalConfigModel):
        """
        保存前校验：跨域来源格式与来源正则可编译性。
        :raises ValueError: 校验失败时给出用户可读原因
        """
        if page_object.cors_origins is not None:
            for origin in page_object.cors_origins:
                text = str(origin or '').strip()
                if not text:
                    continue
                if not text.startswith(('http://', 'https://')):
                    raise ValueError(f'跨域来源必须以 http:// 或 https:// 开头：{text}')
        if page_object.cors_origin_regex is not None:
            text = str(page_object.cors_origin_regex or '').strip()
            if text:
                try:
                    re.compile(text)
                except re.error as e:
                    raise ValueError(f'跨域来源正则无法编译：{e}') from e
        # 站点品牌图片地址校验：空串（恢复默认）或站内绝对路径/http(s) 外链
        for field_label, field_value in (
            ('登录页 logo 图片地址', page_object.brand_login_logo),
            ('登录页背景图地址', page_object.brand_login_background),
            ('侧边栏展开 logo 地址', page_object.brand_sidebar_logo),
            ('侧边栏折叠 logo 地址', page_object.brand_sidebar_logo_collapsed),
            ('标签页 favicon 地址', page_object.brand_favicon),
        ):
            if field_value is None:
                continue
            text = str(field_value or '').strip()
            if text and not text.startswith(('/', 'http://', 'https://')):
                raise ValueError(f'{field_label}必须为站内绝对路径（/ 开头）或 http(s) 外链：{text}')

    @classmethod
    def _build_upsert_dict(cls, config_key: str, config_name: str, config_value: str, update_by: str) -> dict:
        """
        构造 sys_config 落库字段（新增用 ConfigModel 语义，编辑用 dict 语义）。
        """
        return {
            'config_name': config_name,
            'config_key': config_key,
            'config_value': config_value,
            'config_type': 'Y',
            'update_by': update_by,
            'update_time': datetime.now(),
        }

    @classmethod
    async def _upsert_config(cls, query_db: AsyncSession, config_key: str, config_name: str,
                             config_value: str, update_by: str):
        """
        按键 upsert 单条 sys_config：存在则更新值与审计字段，不存在则新增。
        :param query_db: 异步 orm 会话
        :param config_key: 参数键名
        :param config_name: 参数名称（新增时的展示名）
        :param config_value: 参数值（序列化后的字符串）
        :param update_by: 操作人
        """
        existing = await ConfigDao.get_config_detail_by_key(query_db, config_key)
        fields = cls._build_upsert_dict(config_key, config_name, config_value, update_by)
        if existing:
            await ConfigDao.edit_config_dao(query_db, {**fields, 'config_id': existing.config_id})
        else:
            db_config = SysConfig(
                config_name=config_name,
                config_key=config_key,
                config_value=config_value,
                config_type='Y',
                create_by=update_by,
                create_time=datetime.now(),
                remark='系统配置页面维护',
            )
            query_db.add(db_config)
            await query_db.flush()

    @classmethod
    async def save_global_config_services(cls, query_db: AsyncSession, redis: Redis,
                                          page_object: GlobalConfigModel, update_by: str):
        """
        保存全局系统配置：逐项 upsert sys_config 后全量刷新缓存。
        :param query_db: 异步 orm 会话
        :param redis: redis 对象
        :param page_object: 待保存配置（None 字段不修改）
        :param update_by: 操作人
        :return: CrudResponseModel 校验结果
        """
        cls._validate_config_model(page_object)

        try:
            if page_object.captcha_enabled is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.CAPTCHA_ENABLED, '账号自助-验证码开关',
                    'true' if page_object.captcha_enabled else 'false', update_by,
                )
            if page_object.register_user is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.REGISTER_USER, '账号自助-是否开启用户注册功能',
                    'true' if page_object.register_user else 'false', update_by,
                )
            if page_object.same_time_login is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.SAME_TIME_LOGIN, '全局系统配置-允许账号同时登录',
                    'true' if page_object.same_time_login else 'false', update_by,
                )
            if page_object.ip_location_query is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.IP_LOCATION_QUERY, '全局系统配置-操作日志IP归属地查询',
                    'true' if page_object.ip_location_query else 'false', update_by,
                )
            if page_object.cors_origins is not None:
                cleaned = [str(item or '').strip() for item in page_object.cors_origins]
                cleaned = [item for item in cleaned if item]
                await cls._upsert_config(
                    query_db, GlobalConfigKey.CORS_ORIGINS, '全局系统配置-跨域来源白名单',
                    json.dumps(cleaned, ensure_ascii=False), update_by,
                )
            if page_object.cors_origin_regex is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.CORS_ORIGIN_REGEX, '全局系统配置-跨域来源正则',
                    str(page_object.cors_origin_regex or '').strip(), update_by,
                )
            if page_object.register_default_dept_id is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.REGISTER_DEFAULT_DEPT_ID, '账号自助-注册默认部门ID',
                    str(page_object.register_default_dept_id or '').strip(), update_by,
                )
            if page_object.register_default_role_ids is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.REGISTER_DEFAULT_ROLE_IDS, '账号自助-注册默认角色ID列表',
                    str(page_object.register_default_role_ids or '').strip(), update_by,
                )
            if page_object.register_default_post_ids is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.REGISTER_DEFAULT_POST_IDS, '账号自助-注册默认岗位ID列表',
                    str(page_object.register_default_post_ids or '').strip(), update_by,
                )
            if page_object.login_black_ip_list is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.LOGIN_BLACK_IP_LIST, '用户登录-黑名单列表',
                    str(page_object.login_black_ip_list or '').strip(), update_by,
                )
            if page_object.user_init_password is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.USER_INIT_PASSWORD, '用户管理-账号初始密码',
                    str(page_object.user_init_password or ''), update_by,
                )
            if page_object.icp_number is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.ICP_NUMBER, '全局系统配置-ICP备案号',
                    str(page_object.icp_number or '').strip(), update_by,
                )
            if page_object.copyright_text is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.COPYRIGHT_TEXT, '全局系统配置-版权文案',
                    str(page_object.copyright_text or '').strip(), update_by,
                )
            if page_object.layout_icp_visible is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.LAYOUT_ICP_VISIBLE, '全局系统配置-登录后页脚展示备案信息',
                    'true' if page_object.layout_icp_visible else 'false', update_by,
                )
            # 站点品牌展示类配置：文案项原样去首尾空白，图片项保存访问地址（空串=恢复内置默认）
            if page_object.brand_login_logo is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_LOGIN_LOGO, '全局系统配置-登录页logo图片',
                    str(page_object.brand_login_logo or '').strip(), update_by,
                )
            if page_object.brand_login_title is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_LOGIN_TITLE, '全局系统配置-登录页标题文案',
                    str(page_object.brand_login_title or '').strip(), update_by,
                )
            if page_object.brand_login_background is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_LOGIN_BACKGROUND, '全局系统配置-登录页背景图',
                    str(page_object.brand_login_background or '').strip(), update_by,
                )
            if page_object.brand_sidebar_logo is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_SIDEBAR_LOGO, '全局系统配置-侧边栏logo展开图',
                    str(page_object.brand_sidebar_logo or '').strip(), update_by,
                )
            if page_object.brand_sidebar_logo_collapsed is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_SIDEBAR_LOGO_COLLAPSED, '全局系统配置-侧边栏logo折叠图',
                    str(page_object.brand_sidebar_logo_collapsed or '').strip(), update_by,
                )
            if page_object.brand_page_title is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_PAGE_TITLE, '全局系统配置-浏览器标签页标题',
                    str(page_object.brand_page_title or '').strip(), update_by,
                )
            if page_object.brand_favicon is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_FAVICON, '全局系统配置-标签页favicon图标',
                    str(page_object.brand_favicon or '').strip(), update_by,
                )
            if page_object.brand_loading_text is not None:
                await cls._upsert_config(
                    query_db, GlobalConfigKey.BRAND_LOADING_TEXT, '全局系统配置-加载页提示文案',
                    str(page_object.brand_loading_text or '').strip(), update_by,
                )
            await query_db.commit()
            # 全量刷新 sys_config 缓存：与参数管理页编辑后的刷新方式一致
            await ConfigService.init_cache_sys_config_services(query_db, redis)
            logger.info(f'全局系统配置已保存（操作人：{update_by}）')
            return CrudResponseModel(is_success=True, message='保存成功')
        except ValueError as e:
            await query_db.rollback()
            return CrudResponseModel(is_success=False, message=str(e))
        except Exception as e:
            await query_db.rollback()
            logger.exception(f'全局系统配置保存失败：{e}')
            raise e
