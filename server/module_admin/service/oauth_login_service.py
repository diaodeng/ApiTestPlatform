import json
import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from config.env import JwtConfig, RedisInitKeyConfig
from module_admin.dao.user_auth_dao import UserAuthDao, build_user_auth_entity
from module_admin.dao.user_dao import UserDao
from module_admin.entity.vo.user_auth_vo import (
    OAUTH_CONFIG_KEY,
    OAUTH_ERROR_ALREADY_BOUND,
    OAUTH_ERROR_AUTO_REGISTER_DISABLED,
    OAUTH_ERROR_CODE_EXCHANGE_FAILED,
    OAUTH_ERROR_EMAIL_EXISTS,
    OAUTH_ERROR_NOT_BOUND,
    OAUTH_ERROR_PROVIDER_DISABLED,
    OAUTH_ERROR_STATE_INVALID,
    OAUTH_ERROR_USER_DISABLED,
    OAUTH_PROVIDER_FEISHU,
    OAUTH_PROVIDER_LABELS,
    OAUTH_PROVIDER_WECOM,
    OAUTH_SUPPORTED_PROVIDERS,
    OAuthAuthUrlModel,
    OAuthBindingListModel,
    OAuthBindModel,
    OAuthConfigModel,
    OAuthFeishuConfigModel,
    OAuthProviderModel,
    OAuthUnbindModel,
    OAuthWecomConfigModel,
    SysUserAuthModel,
)
from module_admin.entity.vo.user_vo import AddUserModel, EditUserModel
from module_admin.service.global_config_service import GlobalConfigService
from module_admin.service.login_service import LoginService
from module_admin.service.oauth_feishu_service import OAuthFeishuService
from module_admin.service.oauth_wecom_service import OAuthWecomService
from module_admin.service.user_service import UserService
from utils.log_util import logger
from utils.pwd_util import PwdUtil

# state 的 Redis 键前缀与有效期（秒）：一次性防CSRF/重放，用后即删
OAUTH_STATE_KEY_PREFIX = 'oauth_state'
OAUTH_STATE_TTL_SECONDS = 300

# 自动注册账号名追加随机后缀的重试次数上限
AUTO_REGISTER_MAX_NAME_RETRY = 5


class OAuthLoginError(Exception):
    """
    三方登录业务异常：携带机器可读错误码与用户可读文案，控制器据此返回响应
    """

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class OAuthLoginService:
    """
    三方登录编排服务
    承载：sys.login.oauth 配置读取、state 一次性管理、授权链接构造、
    扫码登录编排（绑定命中→签发token；未绑定→email匹配→自动注册）、
    个人中心绑定/解绑、绑定列表查询。
    """

    # ==================== 配置读取与参数补齐 ====================

    @classmethod
    async def get_oauth_config(cls, redis) -> OAuthConfigModel:
        """
        读取三方登录配置（sys_config 缓存优先，解析失败按默认值返回）
        :param redis: redis对象
        :return: 配置模型对象
        """
        raw = await redis.get(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{OAUTH_CONFIG_KEY}")
        if raw is None:
            return OAuthConfigModel()
        if isinstance(raw, bytes):
            raw = raw.decode('utf-8')
        try:
            data = json.loads(raw)
            return OAuthConfigModel.model_validate(data)
        except (TypeError, ValueError):
            logger.warning('三方登录配置解析失败，按默认值处理')
            return OAuthConfigModel()

    @classmethod
    def ensure_param_config_rows(cls, db) -> None:
        """
        启动时自动补齐三方登录配置默认值（幂等：按 config_key 判重）
        参照二次认证 ensure_param_config_rows 模式；插入不指定 config_id，由自增主键分配。
        :param db: 同步数据库会话（由 lifespan 在 Redis 缓存初始化前调用）
        """
        from module_admin.entity.do.config_do import SysConfig

        default_value = json.dumps(
            {
                'wecom': {'enabled': False, 'corpId': '', 'agentId': '', 'appSecret': '', 'redirectUri': ''},
                'feishu': {'enabled': False, 'appId': '', 'appSecret': '', 'redirectUri': ''},
                'autoRegister': False,
            },
            ensure_ascii=False,
        )
        existing = db.query(SysConfig).filter(SysConfig.config_key == OAUTH_CONFIG_KEY).first()
        if existing:
            return
        db.add(SysConfig(
            config_name='三方登录配置',
            config_key=OAUTH_CONFIG_KEY,
            config_value=default_value,
            config_type='Y',
            create_by='system',
            update_by='system',
            create_time=datetime.now(),
            update_time=datetime.now(),
            remark='三方登录配置 JSON（wecom企微扫码配置段/feishu飞书扫码配置段/'
                   'autoRegister首次登录自动注册开关，渠道段内含 enabled 开关与凭证字段）',
        ))
        db.flush()
        logger.info('三方登录配置默认值已自动补齐')

    # ==================== state 管理 ====================

    @classmethod
    def _state_key(cls, state: str) -> str:
        """
        构造 state 的 Redis 键名
        :param state: 状态码
        :return: Redis键名字符串
        """
        return f'{OAUTH_STATE_KEY_PREFIX}:{state}'

    @classmethod
    def sanitize_redirect_target(cls, target) -> str:
        """
        清洗回跳目标：仅放行站内路径（/ 开头且非 // 开头），防止开放跳转到外部站点
        :param target: 原始回跳目标（可能为 None/空/外部URL）
        :return: 合法站内路径或空串
        """
        normalized = str(target or '').strip()
        if normalized.startswith('/') and not normalized.startswith('//'):
            return normalized
        return ''

    @classmethod
    def extract_redirect_from_url(cls, from_url: str) -> str:
        """
        从回调页发来的原始完整地址中解析站内回跳目标（兜底：state 内无 redirect 时使用）
        :param from_url: 原始完整地址（如 https://host/#/login?redirect=/ticket/detail/1）
        :return: 站内路径（如 /ticket/detail/1）或空串
        """
        raw = str(from_url or '').strip()
        if not raw:
            return ''
        # 站内地址可能是 hash 形式（#/login?redirect=xxx）或 query 直传形式（?redirect=xxx），取最后一个 redirect 参数
        match = re.findall(r'[?&]redirect=([^&]+)', raw)
        if not match:
            return ''
        from urllib.parse import unquote

        return cls.sanitize_redirect_target(unquote(match[-1]))

    @classmethod
    async def create_auth_state(cls, redis, provider: str, redirect: str = '') -> str:
        """
        生成一次性 state 并写入 Redis（5分钟有效）
        值为 JSON：{"provider": 渠道, "redirect": 站内回跳目标}；
        redirect 非法（外部地址）时存空串，登录后自然退化为进首页。
        :param redis: redis对象
        :param provider: 渠道类型
        :param redirect: 登录成功后的站内回跳目标（如 /ticket/detail/123）
        :return: state字符串
        """
        state = uuid.uuid4().hex
        payload = json.dumps({
            'provider': provider,
            'redirect': cls.sanitize_redirect_target(redirect),
        })
        await redis.set(cls._state_key(state), payload, ex=OAUTH_STATE_TTL_SECONDS)
        return state

    @classmethod
    async def consume_auth_state(cls, redis, state: str, provider: str) -> tuple[bool, str]:
        """
        消费一次性 state：存在且渠道匹配才有效，读后即删（防重放/CSRF）
        兼容两代 state 值格式：旧版为纯渠道字符串，新版为 JSON（provider+redirect）。
        :param redis: redis对象
        :param state: 状态码
        :param provider: 渠道类型
        :return: (校验是否通过, 站内回跳目标)；校验不通过时 redirect 恒为空串
        """
        key = cls._state_key(state)
        cached = await redis.get(key)
        if cached is None:
            return False, ''
        if isinstance(cached, bytes):
            cached = cached.decode('utf-8')
        # 先删后比：无论渠道是否匹配均一次性作废
        await redis.delete(key)
        cached_provider = cached
        redirect = ''
        # 新版 JSON 格式：解析出渠道与回跳目标；解析失败按旧版纯渠道字符串处理
        try:
            payload = json.loads(cached)
            if isinstance(payload, dict):
                cached_provider = str(payload.get('provider') or '')
                redirect = cls.sanitize_redirect_target(payload.get('redirect'))
        except (TypeError, ValueError):
            pass
        if cached_provider != provider:
            return False, ''
        return True, redirect

    # ==================== 渠道展示与授权链接 ====================

    @classmethod
    async def get_enabled_providers(cls, redis) -> list[OAuthProviderModel]:
        """
        获取登录页可展示的渠道列表（免鉴权下发，仅开关与展示名，不含任何凭证）
        :param redis: redis对象
        :return: 渠道模型列表
        """
        config = await cls.get_oauth_config(redis)
        wecom = config.wecom or OAuthWecomConfigModel()
        feishu = config.feishu or OAuthFeishuConfigModel()
        return [
            OAuthProviderModel(
                provider=OAUTH_PROVIDER_WECOM,
                name=OAUTH_PROVIDER_LABELS.get(OAUTH_PROVIDER_WECOM, OAUTH_PROVIDER_WECOM),
                enabled=bool(wecom.enabled) and cls._is_wecom_config_complete(wecom),
            ),
            OAuthProviderModel(
                provider=OAUTH_PROVIDER_FEISHU,
                name=OAUTH_PROVIDER_LABELS.get(OAUTH_PROVIDER_FEISHU, OAUTH_PROVIDER_FEISHU),
                enabled=bool(feishu.enabled) and cls._is_feishu_config_complete(feishu),
            ),
        ]

    @classmethod
    def _is_wecom_config_complete(cls, wecom: OAuthWecomConfigModel) -> bool:
        """
        判断企业微信渠道配置是否完整（开关开启且四项凭证齐备才可登录）
        :param wecom: 企微渠道配置模型
        :return: 配置完整返回True
        """
        return all(
            [
                str(wecom.corp_id or '').strip(),
                str(wecom.agent_id or '').strip(),
                str(wecom.app_secret or '').strip(),
                str(wecom.redirect_uri or '').strip(),
            ]
        )

    @classmethod
    def _is_feishu_config_complete(cls, feishu) -> bool:
        """
        判断飞书渠道配置是否完整（开关开启且三项凭证齐备才可登录）
        :param feishu: 飞书渠道配置模型
        :return: 配置完整返回True
        """
        return all(
            [
                str(feishu.app_id or '').strip(),
                str(feishu.app_secret or '').strip(),
                str(feishu.redirect_uri or '').strip(),
            ]
        )

    @classmethod
    async def build_auth_url(cls, redis, provider: str, redirect: str = '') -> OAuthAuthUrlModel:
        """
        构造渠道授权跳转地址（生成一次性 state，state 内携带站内回跳目标）
        :param redis: redis对象
        :param provider: 渠道类型
        :param redirect: 登录成功后的站内回跳目标（前端 /login?redirect= 透传，非法值清洗为空串）
        :return: 授权地址模型（含 authUrl/state/redirect）
        :raise OAuthLoginError: 渠道未启用或配置不完整
        """
        config = await cls.get_oauth_config(redis)
        # 按渠道分发：校验开关与配置完整性，再委托对应渠道客户端构造授权地址
        if provider == OAUTH_PROVIDER_WECOM:
            wecom = config.wecom or OAuthWecomConfigModel()
            if not wecom.enabled:
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')
            if not cls._is_wecom_config_complete(wecom):
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '企业微信登录配置不完整，请联系管理员')
            state = await cls.create_auth_state(redis, provider, redirect)
            return OAuthWecomService.build_auth_url(config, state)
        if provider == OAUTH_PROVIDER_FEISHU:
            feishu = config.feishu or OAuthFeishuConfigModel()
            if not feishu.enabled:
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')
            if not cls._is_feishu_config_complete(feishu):
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '飞书登录配置不完整，请联系管理员')
            state = await cls.create_auth_state(redis, provider, redirect)
            return OAuthFeishuService.build_auth_url(config, state)
        raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')

    # ==================== 扫码登录编排 ====================

    # ==================== 渠道分发辅助 ====================

    @classmethod
    def _check_provider_enabled(cls, config: OAuthConfigModel, provider: str) -> None:
        """
        校验渠道已启用且配置完整，不满足时抛业务异常
        :param config: 三方登录配置模型
        :param provider: 渠道类型
        :raise OAuthLoginError: 渠道未启用或配置不完整
        """
        if provider == OAUTH_PROVIDER_WECOM:
            wecom = config.wecom or OAuthWecomConfigModel()
            if not wecom.enabled:
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')
            if not cls._is_wecom_config_complete(wecom):
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '企业微信登录配置不完整，请联系管理员')
            return
        if provider == OAUTH_PROVIDER_FEISHU:
            feishu = config.feishu or OAuthFeishuConfigModel()
            if not feishu.enabled:
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')
            if not cls._is_feishu_config_complete(feishu):
                raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '飞书登录配置不完整，请联系管理员')
            return
        raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')

    @classmethod
    async def _get_identity(cls, redis, config: OAuthConfigModel, provider: str, code: str):
        """
        按渠道委托对应客户端用授权码换取三方身份
        :param redis: redis对象
        :param config: 三方登录配置模型
        :param provider: 渠道类型
        :param code: 授权码/免登码（一次性）
        :return: 渠道对应身份模型（OAuthWecomIdentityModel/OAuthFeishuIdentityModel）
        :raise OAuthLoginError: 授权码无效或渠道不支持
        """
        if provider == OAUTH_PROVIDER_WECOM:
            return await OAuthWecomService.get_identity_by_code(redis, config, code)
        if provider == OAUTH_PROVIDER_FEISHU:
            return await OAuthFeishuService.get_identity_by_code(redis, config, code)
        raise OAuthLoginError(OAUTH_ERROR_PROVIDER_DISABLED, '该三方登录渠道未启用')

    @classmethod
    def _get_identity_open_id(cls, provider: str, identity) -> str:
        """
        归一化取三方身份的唯一标识（企微为userid、飞书为open_id），供绑定查询与落库使用
        :param provider: 渠道类型
        :param identity: 渠道身份模型
        :return: 三方唯一标识字符串
        """
        if provider == OAUTH_PROVIDER_FEISHU:
            return str(getattr(identity, 'open_id', None) or '').strip()
        return str(getattr(identity, 'userid', None) or '').strip()

    @classmethod
    def _get_identity_union_id(cls, provider: str, identity) -> str:
        """
        归一化取三方身份的union标识（飞书union_id，企微无），供落库到预留列使用
        :param provider: 渠道类型
        :param identity: 渠道身份模型
        :return: union标识字符串（无则空串）
        """
        if provider == OAUTH_PROVIDER_FEISHU:
            return str(getattr(identity, 'union_id', None) or '').strip()
        return ''

    @classmethod
    async def login_by_oauth(
        cls, request, query_db: AsyncSession, provider: str, code: str, state: str,
        skip_state_check: bool = False, from_url: str = '',
    ) -> tuple[str, str]:
        """
        三方扫码登录编排：
        校验state（免登链路跳过）→ 授权码换身份 → 绑定命中直接签发token；
        未绑定时按 email 匹配：命中已有账号提示登录后绑定（不自动绑定），
        无命中且开启自动注册时创建新账号并登录。
        :param request: Request对象（读Redis与全局配置）
        :param query_db: 异步orm对象
        :param provider: 渠道类型
        :param code: 授权码
        :param state: 状态码（免登链路可空）
        :param skip_state_check: 是否跳过state校验（仅飞书客户端内免登链路为True）
        :param from_url: 回调页发来的原始完整地址（含query），state无redirect时兜底解析回跳目标
        :return: (正式JWT字符串, 站内回跳目标)；回跳目标取 state 内值优先、from_url 解析兜底，均无则空串
        :raise OAuthLoginError: 各类业务失败（state无效/渠道关闭/邮箱已存在/未开启自动注册等）
        """
        redis = request.app.state.redis
        stashed_redirect = ''
        if not skip_state_check:
            state_valid, stashed_redirect = await cls.consume_auth_state(redis, state, provider)
            if not state_valid:
                logger.warning(f'三方登录state校验失败，provider={provider}')
                raise OAuthLoginError(OAUTH_ERROR_STATE_INVALID, '登录状态码无效或已过期，请重新扫码')
        # state 内无回跳目标时（旧版state/自动发起链路），从回调页原始地址兜底解析
        if not stashed_redirect:
            stashed_redirect = cls.extract_redirect_from_url(from_url)
        config = await cls.get_oauth_config(redis)
        cls._check_provider_enabled(config, provider)
        try:
            identity = await cls._get_identity(redis, config, provider, code)
        except RuntimeError as e:
            raise OAuthLoginError(OAUTH_ERROR_CODE_EXCHANGE_FAILED, str(e)) from e
        open_id = cls._get_identity_open_id(provider, identity)
        logger.info(f'三方扫码身份获取成功，provider={provider}，open_id={open_id}')

        # 绑定命中：直接签发正式token
        binding = await UserAuthDao.get_auth_by_openid(query_db, provider, open_id)
        if binding:
            return await cls._issue_token_for_user(request, query_db, binding.user_id), stashed_redirect

        # 未绑定：email 匹配分支
        email = str(identity.email or '').strip()
        if not email:
            logger.info(f'三方账号未提供邮箱，无法匹配或自动注册，provider={provider}，open_id={open_id}')
            raise OAuthLoginError(
                OAUTH_ERROR_NOT_BOUND,
                '三方账号未提供邮箱，无法自动识别账号，请先使用账号登录后在个人中心-账号绑定中完成绑定',
            )
        matched_user = await UserAuthDao.get_active_user_by_email(query_db, email)
        if matched_user:
            # 用户确认口径：匹配到已有账号不自动绑定，提示先登录后绑定
            logger.info(f'邮箱匹配到已有账号，不自动绑定，email={email}')
            raise OAuthLoginError(
                OAUTH_ERROR_EMAIL_EXISTS,
                f'邮箱 {email} 已存在系统账号，请先使用账号登录后在个人中心-账号绑定中完成绑定',
            )
        # 无匹配：按自动注册开关决定是否创建新账号
        if not config.auto_register:
            raise OAuthLoginError(
                OAUTH_ERROR_AUTO_REGISTER_DISABLED,
                '未找到匹配的系统账号，且管理员未开启自动注册，请先使用账号登录后在个人中心-账号绑定中完成绑定',
            )
        user_id = await cls._auto_register_user(request, query_db, config, identity)
        await UserAuthDao.add_user_auth_dao(
            query_db,
            build_user_auth_entity(
                user_id=user_id,
                auth_type=provider,
                open_id=open_id,
                nick_name=identity.name or '',
                union_id=cls._get_identity_union_id(provider, identity),
                remark='首次扫码登录自动注册并绑定',
            ),
        )
        return await cls._issue_token_for_user(request, query_db, user_id), stashed_redirect

    @classmethod
    async def _auto_register_user(
        cls, request, query_db: AsyncSession, config: OAuthConfigModel, identity
    ) -> int:
        """
        三方登录自动注册新账号（部门/角色/岗位沿用注册默认值键）
        用户名取邮箱前缀（冲突追加随机后缀重试），密码为随机值（不可密码登录）
        :param request: Request对象
        :param query_db: 异步orm对象
        :param config: 三方登录配置模型
        :param identity: 企业微信身份模型
        :return: 新用户ID
        :raise OAuthLoginError: 注册失败（默认配置无效等）
        """
        from module_admin.entity.vo.user_vo import UserModel

        email = str(identity.email or '').strip()
        base_name = email.split('@')[0] if '@' in email else (identity.userid or '')
        base_name = ''.join(ch for ch in base_name if ch.isalnum() or ch in ('_', '-', '.'))
        if not base_name:
            base_name = identity.userid or 'oauth_user'
        user_name = base_name
        for _ in range(AUTO_REGISTER_MAX_NAME_RETRY):
            exists = await UserDao.get_user_by_info(query_db, UserModel(userName=user_name))
            if not exists:
                break
            user_name = f'{base_name}_{uuid.uuid4().hex[:4]}'
        else:
            raise OAuthLoginError(OAUTH_ERROR_AUTO_REGISTER_DISABLED, '自动注册失败：用户名生成冲突，请稍后重试')

        # 部门/角色/岗位沿用注册默认值配置（与自助注册同源，私有方法已转公开）
        default_assignments = await LoginService.get_register_default_assignments(request, query_db)
        add_user = AddUserModel(
            userName=user_name,
            nickName=identity.name or user_name,
            password=PwdUtil.get_password_hash(uuid.uuid4().hex),
            deptId=default_assignments.get('dept_id'),
            roleIds=default_assignments.get('role_ids'),
            postIds=default_assignments.get('post_ids'),
            email=email or None,
        )
        result = await UserService.add_user_services(query_db, add_user)
        if not result.is_success:
            logger.error(f'三方登录自动注册失败，user_name={user_name}，原因：{result.message}')
            raise OAuthLoginError(OAUTH_ERROR_AUTO_REGISTER_DISABLED, f'自动注册失败：{result.message}')
        created = await UserDao.get_user_by_info(query_db, UserModel(userName=user_name))
        logger.info(f'三方登录自动注册成功，user_id={created.user_id}，user_name={user_name}')
        return created.user_id

    @classmethod
    async def _issue_token_for_user(cls, request, query_db: AsyncSession, user_id: int) -> str:
        """
        为指定用户签发正式token（复用账号登录的签发与Redis会话写入口径）
        :param request: Request对象
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 正式JWT字符串
        :raise OAuthLoginError: 用户不存在或已停用
        """
        query_user = await UserDao.get_user_by_id(query_db, user_id=user_id)
        basic_info = query_user.get('user_basic_info')
        if basic_info is None:
            raise OAuthLoginError(OAUTH_ERROR_USER_DISABLED, '系统账号不存在')
        if str(getattr(basic_info, 'status', '0')) == '1':
            logger.warning(f'三方登录命中已停用账号，user_id={user_id}')
            raise OAuthLoginError(OAUTH_ERROR_USER_DISABLED, '系统账号已停用，请联系管理员')
        redis = request.app.state.redis
        session_id = uuid.uuid4().hex
        access_token = LoginService.create_access_token(
            data={
                'user_id': str(basic_info.user_id),
                'user_name': basic_info.user_name,
                'dept_name': query_user.get('user_dept_info').dept_name if query_user.get('user_dept_info') else None,
                'session_id': session_id,
            },
            expires_delta=timedelta(minutes=JwtConfig.jwt_expire_minutes),
        )
        # 会话键口径与账号登录一致：同时登录开关决定按 session_id 还是 user_id 存取
        if await GlobalConfigService.is_same_time_login_enabled(redis):
            await redis.set(
                f"{RedisInitKeyConfig.ACCESS_TOKEN.get('key')}:{session_id}",
                access_token,
                ex=timedelta(minutes=JwtConfig.jwt_redis_expire_minutes),
            )
        else:
            await redis.set(
                f"{RedisInitKeyConfig.ACCESS_TOKEN.get('key')}:{basic_info.user_id}",
                access_token,
                ex=timedelta(minutes=JwtConfig.jwt_redis_expire_minutes),
            )
        # 与账号登录对齐：刷新最后登录时间
        await UserService.edit_user_services(
            query_db, EditUserModel(userId=basic_info.user_id, loginDate=datetime.now(), type='status')
        )
        return access_token

    # ==================== 个人中心绑定/解绑 ====================

    @classmethod
    async def bind_oauth(cls, redis, query_db: AsyncSession, user_id: int, bind_data: OAuthBindModel) -> str:
        """
        登录态绑定三方账号：授权码换身份 → 查重 → 落绑定
        :param redis: redis对象
        :param query_db: 异步orm对象
        :param user_id: 当前用户ID
        :param bind_data: 绑定请求模型
        :return: 三方侧展示名
        :raise OAuthLoginError: state无效/渠道关闭/已绑定他人/重复绑定
        """
        provider = bind_data.provider
        state_valid, _ = await cls.consume_auth_state(redis, bind_data.state, provider)
        if not state_valid:
            raise OAuthLoginError(OAUTH_ERROR_STATE_INVALID, '绑定状态码无效或已过期，请重新发起绑定')
        config = await cls.get_oauth_config(redis)
        cls._check_provider_enabled(config, provider)
        try:
            identity = await cls._get_identity(redis, config, provider, bind_data.code)
        except RuntimeError as e:
            raise OAuthLoginError(OAUTH_ERROR_CODE_EXCHANGE_FAILED, str(e)) from e
        open_id = cls._get_identity_open_id(provider, identity)

        existing = await UserAuthDao.get_auth_by_openid(query_db, provider, open_id)
        if existing:
            if existing.user_id == user_id:
                raise OAuthLoginError(OAUTH_ERROR_ALREADY_BOUND, '当前账号已绑定该三方身份，无需重复绑定')
            raise OAuthLoginError(OAUTH_ERROR_ALREADY_BOUND, '该三方身份已绑定其他系统账号，无法重复绑定')
        # 一个账号在一个渠道下仅保留一条绑定，避免多身份歧义
        user_bindings = await UserAuthDao.get_auth_list_by_user_id(query_db, user_id)
        if any(b.auth_type == provider for b in user_bindings):
            raise OAuthLoginError(OAUTH_ERROR_ALREADY_BOUND, '当前账号已绑定过该渠道，请先解绑后再重新绑定')
        await UserAuthDao.add_user_auth_dao(
            query_db,
            build_user_auth_entity(
                user_id=user_id,
                auth_type=provider,
                open_id=open_id,
                nick_name=identity.name or '',
                union_id=cls._get_identity_union_id(provider, identity),
                remark='个人中心手动绑定',
            ),
        )
        logger.info(f'三方绑定成功，user_id={user_id}，provider={provider}，openid={open_id}')
        return identity.name or open_id or ''

    @classmethod
    async def unbind_oauth(cls, query_db: AsyncSession, current_user, unbind_data: OAuthUnbindModel) -> None:
        """
        解除三方绑定：校验登录密码后删除本人绑定记录
        :param query_db: 异步orm对象
        :param current_user: 当前登录用户模型
        :param unbind_data: 解绑请求模型
        :raise OAuthLoginError: 密码错误/绑定不存在
        """
        sys_user = await UserDao.get_user_by_name(query_db, current_user.user.user_name)
        if not sys_user or not PwdUtil.verify_password(unbind_data.password, sys_user.password):
            logger.warning(f'解绑三方绑定密码校验失败，user_id={current_user.user.user_id}')
            raise OAuthLoginError(OAUTH_ERROR_STATE_INVALID, '登录密码不正确，解绑失败')
        auth_id = int(unbind_data.auth_id)
        binding = await UserAuthDao.get_auth_by_id(query_db, auth_id)
        if not binding or binding.user_id != current_user.user.user_id:
            raise OAuthLoginError(OAUTH_ERROR_NOT_BOUND, '绑定记录不存在')
        await UserAuthDao.delete_user_auth_dao(query_db, binding)
        logger.info(f'三方绑定已解除，user_id={current_user.user.user_id}，auth_id={auth_id}')

    @classmethod
    async def get_binding_list(cls, query_db: AsyncSession, user_id: int, redis) -> OAuthBindingListModel:
        """
        查询当前用户三方绑定列表与可用渠道（个人中心渲染）
        :param query_db: 异步orm对象
        :param user_id: 当前用户ID
        :param redis: redis对象
        :return: 绑定列表响应模型
        """
        bindings = await UserAuthDao.get_auth_list_by_user_id(query_db, user_id)
        binding_models = [
            SysUserAuthModel(
                id=str(item.id),
                user_id=str(item.user_id),
                auth_type=item.auth_type,
                open_id=item.open_id,
                nick_name=item.nick_name,
                create_time=item.create_time,
            )
            for item in bindings
        ]
        providers = await cls.get_enabled_providers(redis)
        return OAuthBindingListModel(bindings=binding_models, providers=providers)


# 渠道常量别名导出：控制器引用统一从这里取，避免散落
OAUTH_PROVIDERS = OAUTH_SUPPORTED_PROVIDERS
