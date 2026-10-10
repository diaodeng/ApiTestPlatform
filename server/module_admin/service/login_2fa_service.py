import json
import secrets
from datetime import datetime, timedelta

import pyotp

from common.notify.email_notify_service import EmailNotifyService
from common.security.crypto_util import CryptoUtil
from config.env import RedisInitKeyConfig
from exceptions.exception import LoginException
from module_admin.dao.user_2fa_dao import User2faDao
from module_admin.entity.do.user_2fa_do import SysUser2fa
from module_admin.entity.vo.user_2fa_vo import (
    TWO_FA_METHOD_EMAIL,
    TWO_FA_METHOD_TOTP,
    TWO_FA_SUPPORTED_METHODS,
    TwoFaConfigModel,
    TwoFaEmailSenderConfigModel,
)
from utils.log_util import logger
from utils.pwd_util import PwdUtil

# 管理员级二次认证配置键
TWO_FA_CONFIG_KEY_ENABLED = 'sys.security.2faEnabled'
TWO_FA_CONFIG_KEY_ENFORCED = 'sys.security.2faEnforced'
TWO_FA_CONFIG_KEY_ENFORCED_FOR_ADMIN = 'sys.security.2faEnforcedForAdmin'
TWO_FA_CONFIG_KEY_ALLOWED_METHODS = 'sys.security.2faAllowedMethods'
TWO_FA_CONFIG_KEY_GRACE_PERIOD_DAYS = 'sys.security.2faGracePeriodDays'
TWO_FA_CONFIG_KEY_ENFORCED_AT = 'sys.security.2faEnforcedAt'

# 每个用户验证码错误的 Redis 计数上限与锁定时长（与密码错误策略对齐）
VERIFY_ERROR_MAX_COUNT = 5
VERIFY_LOCK_MINUTES = 10

# 登录中间态 token 的有效期（分钟）
PENDING_TOKEN_EXPIRE_MINUTES = 5

# 恢复码数量与长度
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 8


def get_two_fa_error_count_key(user_id: int) -> str:
    """
    构造用户二次认证验证码错误计数的Redis键
    :param user_id: 用户ID
    :return: Redis键名字符串
    """
    return f"{RedisInitKeyConfig.PASSWORD_ERROR_COUNT.get('key')}:2fa:{user_id}"


def get_two_fa_lock_key(user_id: int) -> str:
    """
    构造用户二次认证验证锁定的Redis键
    :param user_id: 用户ID
    :return: Redis键名字符串
    """
    return f"{RedisInitKeyConfig.ACCOUNT_LOCK.get('key')}:2fa:{user_id}"


def get_two_fa_code_key(scene: str, user_id: int) -> str:
    """
    构造验证码存储的Redis键（scene区分登录/绑定/关闭场景）
    :param scene: 场景标识
    :param user_id: 用户ID
    :return: Redis键名字符串
    """
    return f"{RedisInitKeyConfig.SMS_CODE.get('key')}:2fa:{scene}:{user_id}"


def get_two_fa_resend_key(scene: str, user_id: int) -> str:
    """
    构造验证码重发节流的Redis键
    :param scene: 场景标识
    :param user_id: 用户ID
    :return: Redis键名字符串
    """
    return f"{RedisInitKeyConfig.SMS_CODE.get('key')}:2fa:{scene}:resend:{user_id}"


class Login2FAService:
    """
    二次认证核心服务
    承载：管理员配置读写、需求判定、验证码发送/校验、TOTP校验、绑定/解绑状态机、恢复码管理。
    """

    # ==================== 管理员配置读写 ====================

    @classmethod
    async def __get_config_value(cls, redis, config_key: str) -> str | None:
        """
        从Redis系统参数缓存读取配置原始值
        :param redis: redis对象
        :param config_key: 参数键名
        :return: 配置值字符串，不存在时返回None
        """
        value = await redis.get(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{config_key}")
        if value is None:
            return None
        if isinstance(value, bytes):
            return value.decode('utf-8')
        return str(value)

    @classmethod
    async def get_2fa_config(cls, redis) -> TwoFaConfigModel:
        """
        读取管理员二次认证配置（解密后的完整配置，仅服务端内部与管理员接口使用）
        :param redis: redis对象
        :return: 配置模型对象
        """
        def __to_bool(raw: str | None) -> bool:
            return (raw or '').strip().lower() == 'true'

        allowed_methods_raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ALLOWED_METHODS)
        allowed_methods = [m.strip() for m in (allowed_methods_raw or '').split(',') if m.strip()]
        grace_raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_GRACE_PERIOD_DAYS)
        try:
            grace_days = int(grace_raw) if grace_raw and str(grace_raw).strip() else 3
        except ValueError:
            grace_days = 3

        email_sender_raw = await cls.__get_config_value(redis, 'sys.security.2faEmailSender')
        email_sender: TwoFaEmailSenderConfigModel | None = None
        if email_sender_raw:
            try:
                sender_dict = json.loads(email_sender_raw)
                # 密码回显为掩码，不返回明文或密文
                decrypted_pwd = CryptoUtil.decrypt_text(sender_dict.get('password') or '')
                sender_dict['password'] = CryptoUtil.mask_secret(decrypted_pwd)
                email_sender = TwoFaEmailSenderConfigModel(**sender_dict)
            except (TypeError, ValueError):
                logger.warning('邮箱发信配置解析失败，按未配置返回')

        return TwoFaConfigModel(
            global_enabled=__to_bool(await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENABLED)),
            enforced=__to_bool(await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED)),
            enforced_for_admin=__to_bool(await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED_FOR_ADMIN)),
            allowed_methods=allowed_methods,
            grace_period_days=grace_days,
            email_sender=email_sender,
        )

    @classmethod
    async def save_2fa_config(cls, redis, config: TwoFaConfigModel) -> None:
        """
        保存管理员二次认证配置到sys_config表并刷新Redis缓存
        :param redis: redis对象
        :param config: 配置模型对象（email_sender.password 为明文或掩码）
        """
        from config.get_db import SessionLocal

        def __to_str(value: bool) -> str:
            return 'true' if value else 'false'

        # 掩码密码保持原密文不变，明文密码加密落库
        sender_payload = None
        if config.email_sender is not None and config.email_sender.host:
            sender_dict = config.email_sender.model_dump(exclude_none=True)
            password_raw = str(sender_dict.get('password') or '')
            if not password_raw or '****' in password_raw:
                # 掩码或空：保留数据库原值
                from module_admin.entity.do.config_do import SysConfig as SysConfigRow
                with SessionLocal() as sync_db:
                    existing = sync_db.query(SysConfigRow).filter(
                        SysConfigRow.config_key == 'sys.security.2faEmailSender'
                    ).first()
                    existing_value = existing.config_value if existing else ''
                try:
                    existing_dict = json.loads(existing_value) if existing_value else {}
                except (TypeError, ValueError):
                    existing_dict = {}
                sender_dict['password'] = existing_dict.get('password', '')
            else:
                sender_dict['password'] = CryptoUtil.encrypt_text(password_raw)
            sender_payload = json.dumps(sender_dict, ensure_ascii=False)

        enforced_before = (await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED) or '').strip() == 'true'
        enforce_turned_on = config.enforced and not enforced_before

        # 以 config_key 为唯一标识做更新或插入；插入不指定 config_id，
        # 由自增主键分配，避免与既有业务库中已占用的主键段冲突
        items = [
            (
                '安全二次认证-全局开关', TWO_FA_CONFIG_KEY_ENABLED,
                __to_str(config.global_enabled),
                '二次认证全局总开关（true开启，false关闭），关闭时所有用户不可使用二次认证',
            ),
            (
                '安全二次认证-强制所有用户', TWO_FA_CONFIG_KEY_ENFORCED,
                __to_str(config.enforced),
                '强制所有用户启用二次认证（true开启），需 2faEnabled 为 true 才生效',
            ),
            (
                '安全二次认证-强制管理员', TWO_FA_CONFIG_KEY_ENFORCED_FOR_ADMIN,
                __to_str(config.enforced_for_admin),
                '强制持有超级管理员角色的账号启用二次认证（true开启），不受宽限期限制',
            ),
            (
                '安全二次认证-允许渠道', TWO_FA_CONFIG_KEY_ALLOWED_METHODS,
                ','.join(config.allowed_methods or []),
                '允许用户选择的二次认证渠道，逗号分隔（totp动态口令、email邮箱验证码）',
            ),
            (
                '安全二次认证-绑定宽限期天数', TWO_FA_CONFIG_KEY_GRACE_PERIOD_DAYS,
                str(config.grace_period_days if config.grace_period_days is not None else 3),
                '强制模式生效后允许用户暂不绑定的宽限期天数',
            ),
            (
                '安全二次认证-强制生效时间', TWO_FA_CONFIG_KEY_ENFORCED_AT,
                datetime.now().isoformat() if enforce_turned_on else '',
                '强制开关最近一次开启的时间戳（ISO格式，由后端自动维护）',
            ),
            (
                '安全二次认证-邮件发信配置', 'sys.security.2faEmailSender',
                sender_payload or '',
                '邮箱验证码渠道 SMTP 发信配置 JSON，password 由后端加密存储',
            ),
        ]
        with SessionLocal() as sync_db:
            from module_admin.entity.do.config_do import SysConfig
            for config_name, config_key, config_value, remark in items:
                if config_value is None:
                    continue
                row = sync_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
                if row:
                    row.config_value = config_value
                    row.update_time = datetime.now()
                else:
                    sync_db.add(SysConfig(
                        config_name=config_name,
                        config_key=config_key,
                        config_value=config_value,
                        config_type='Y',
                        create_by='admin',
                        create_time=datetime.now(),
                        remark=remark,
                    ))
            sync_db.commit()
        # 以新值直接覆盖 Redis 缓存键（与启动时 init_cache_sys_config_services 的键值语义一致）。
        # 不能只删除键：读路径仅查缓存，删除后读取得到 None 会被当作默认关闭值，
        # 且直接写值对多 worker 部署也即时生效。
        for _, config_key, config_value, _ in items:
            await redis.set(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{config_key}", config_value)

    @classmethod
    def ensure_param_config_rows(cls, db) -> None:
        """
        启动时自动补齐二次认证的系统参数默认值（幂等：按 config_key 判重）
        参照工单域 ensure_param_config_rows 模式；插入不指定 config_id，由自增主键分配，
        避免与既有业务库中已占用的主键段冲突。
        :param db: 同步数据库会话（由 lifespan 在 Redis 缓存初始化前调用）
        """
        from module_admin.entity.do.config_do import SysConfig

        defaults = [
            (TWO_FA_CONFIG_KEY_ENABLED, '安全二次认证-全局开关', 'false',
             '二次认证全局总开关（true开启，false关闭），关闭时所有用户不可使用二次认证'),
            (TWO_FA_CONFIG_KEY_ENFORCED, '安全二次认证-强制所有用户', 'false',
             '强制所有用户启用二次认证（true开启），需 2faEnabled 为 true 才生效'),
            (TWO_FA_CONFIG_KEY_ENFORCED_FOR_ADMIN, '安全二次认证-强制管理员', 'false',
             '强制持有超级管理员角色的账号启用二次认证（true开启），不受宽限期限制'),
            (TWO_FA_CONFIG_KEY_ALLOWED_METHODS, '安全二次认证-允许渠道', 'totp',
             '允许用户选择的二次认证渠道，逗号分隔（totp动态口令、email邮箱验证码）'),
            (TWO_FA_CONFIG_KEY_GRACE_PERIOD_DAYS, '安全二次认证-绑定宽限期天数', '3',
             '强制模式生效后允许用户暂不绑定的宽限期天数'),
            (TWO_FA_CONFIG_KEY_ENFORCED_AT, '安全二次认证-强制生效时间', '',
             '强制开关最近一次开启的时间戳（ISO格式，由后端自动维护）'),
            ('sys.security.2faEmailSender', '安全二次认证-邮件发信配置', '',
             '邮箱验证码渠道 SMTP 发信配置 JSON，password 由后端加密存储'),
        ]
        now = datetime.now()
        inserted = 0
        for config_key, config_name, config_value, remark in defaults:
            existing = db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
            if existing:
                continue
            db.add(SysConfig(
                config_name=config_name,
                config_key=config_key,
                config_value=config_value,
                config_type='Y',
                create_by='system',
                update_by='system',
                create_time=now,
                update_time=now,
                remark=remark,
            ))
            inserted += 1
        db.flush()
        if inserted:
            logger.info(f'二次认证系统参数默认值已自动补齐，新增 {inserted} 条')

    @classmethod
    async def is_2fa_enabled(cls, redis) -> bool:
        """
        判断二次认证全局开关是否开启
        :param redis: redis对象
        :return: 开启返回True
        """
        return (await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENABLED) or '').strip().lower() == 'true'

    @classmethod
    async def get_allowed_methods(cls, redis) -> list[str]:
        """
        获取管理员允许的二次认证渠道列表
        :param redis: redis对象
        :return: 渠道列表（仅保留一期支持的渠道）
        """
        raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ALLOWED_METHODS)
        methods = [m.strip().lower() for m in (raw or '').split(',') if m.strip()]
        return [m for m in methods if m in TWO_FA_SUPPORTED_METHODS]

    @classmethod
    async def is_admin_role_user(cls, query_db, user_id: int) -> bool:
        """
        判断用户是否持有超级管理员角色（role_id=1）
        :param query_db: 异步orm对象（调用方决定同步或异步会话）
        :param user_id: 用户ID
        :return: 是超管角色返回True
        """
        from module_admin.dao.user_dao import UserDao
        query_user = await UserDao.get_user_by_id(query_db, user_id=user_id)
        role_id_list = [item.role_id for item in query_user.get('user_role_info') or []]
        return 1 in role_id_list

    @classmethod
    async def is_2fa_required(cls, redis, query_db, user_id: int) -> bool:
        """
        判定指定用户本次登录是否需要二次认证（不含宽限期豁免逻辑，宽限期仅影响强制拦截）
        :param redis: redis对象
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 需要二次认证返回True
        """
        if not await cls.is_2fa_enabled(redis):
            return False
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if user_2fa and user_2fa.status == '1':
            return True
        # 未绑定：检查强制策略（超管强制优先，其次全局强制）
        if await cls.__is_enforced_for_user(redis, query_db, user_id):
            return True
        return False

    @classmethod
    async def __is_enforced_for_user(cls, redis, query_db, user_id: int) -> bool:
        """
        判断用户是否命中强制二次认证策略
        :param redis: redis对象
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 命中返回True
        """
        if not await cls.is_2fa_enabled(redis):
            return False
        enforced_admin_raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED_FOR_ADMIN)
        enforced_for_admin = (enforced_admin_raw or '').strip().lower() == 'true'
        if enforced_for_admin and await cls.is_admin_role_user(query_db, user_id):
            return True
        enforced = (await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED) or '').strip().lower() == 'true'
        return enforced

    @classmethod
    async def is_grace_period_active(cls, redis) -> bool:
        """
        判断强制模式的绑定宽限期是否仍有效（强制对象可在宽限期内正常登录）
        :param redis: redis对象
        :return: 宽限期内返回True
        """
        enforced_at_raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_ENFORCED_AT)
        if not enforced_at_raw:
            # 未记录生效时间：视为宽限期未启动，直接拦截（保守策略）
            return False
        grace_raw = await cls.__get_config_value(redis, TWO_FA_CONFIG_KEY_GRACE_PERIOD_DAYS)
        try:
            grace_days = int(grace_raw) if grace_raw and str(grace_raw).strip() else 3
        except ValueError:
            grace_days = 3
        try:
            enforced_at = datetime.fromisoformat(enforced_at_raw)
        except ValueError:
            logger.warning(f'强制生效时间解析失败：{enforced_at_raw}')
            return False
        return datetime.now() < enforced_at + timedelta(days=grace_days)

    @classmethod
    async def check_login_2fa(cls, redis, query_db, user_id: int) -> str:
        """
        登录链路的二次认证判定入口
        :param redis: redis对象
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 'none'无需验证 / 'challenge'需要挑战 / 'blocked'宽限期已过被拦截
        """
        if not await cls.is_2fa_enabled(redis):
            return 'none'
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if user_2fa and user_2fa.status == '1':
            return 'challenge'
        if await cls.__is_enforced_for_user(redis, query_db, user_id):
            if await cls.is_grace_period_active(redis):
                return 'none'
            return 'blocked'
        return 'none'

    # ==================== 查询与展示辅助 ====================

    @classmethod
    async def get_bound_2fa(cls, query_db, user_id: int) -> SysUser2fa | None:
        """
        获取用户已启用的二次认证绑定记录
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 绑定记录对象（status=1），未绑定返回None
        """
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if user_2fa and user_2fa.status == '1':
            return user_2fa
        return None

    @classmethod
    def mask_target(cls, target: str | None) -> str:
        """
        邮箱等验证目标脱敏展示（保留首字符与域名）
        :param target: 邮箱地址
        :return: 脱敏文本，如 q***@example.com
        """
        normalized = (target or '').strip()
        if not normalized or '@' not in normalized:
            return normalized
        local, _, domain = normalized.partition('@')
        if not local:
            return normalized
        return f'{local[0]}***@{domain}'

    @classmethod
    async def get_user_2fa_page_list(cls, query_db, query_object, is_page: bool = True):
        """
        分页查询用户二次认证绑定列表（管理员端）
        DAO 联表分页返回的每行是 [用户字典, 绑定字典] 数组结构（未绑定时第二元素无有效字段），
        此处展平为单一对象并剔除敏感字段（secretEnc/recoveryCodesEnc 不出接口）。
        :param query_db: 异步orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否分页
        :return: 分页数据对象（rows 为扁平的用户绑定信息列表）
        """
        page_result = await User2faDao.get_user_2fa_page_list(query_db, query_object, is_page)
        if is_page and hasattr(page_result, 'rows'):
            flat_rows = []
            for row in page_result.rows:
                if isinstance(row, list) and len(row) == 2:
                    user_dict, fa = row[0] or {}, row[1]
                    merged = dict(user_dict)
                    if isinstance(fa, dict) and fa.get('method'):
                        # 仅合并展示所需字段，密钥密文与恢复码哈希不下发
                        for key in ('method', 'target', 'status', 'createTime'):
                            if key in fa:
                                merged[key] = fa[key]
                    flat_rows.append(merged)
                else:
                    flat_rows.append(row)
            page_result.rows = flat_rows
        return page_result

    @classmethod
    async def admin_reset_user_2fa(cls, user_id: int) -> None:
        """
        管理员重置指定用户二次认证绑定（删除绑定记录，用户可重新绑定）
        :param user_id: 用户ID
        """
        from config.get_db import SessionLocal
        with SessionLocal() as sync_db:
            sync_2fa = User2faDao.get_user_2fa_by_user_id_sync(sync_db, user_id)
            if sync_2fa:
                sync_db.delete(sync_2fa)
                sync_db.commit()
        logger.info(f'管理员重置用户二次认证完成，user_id={user_id}')

    # ==================== TOTP ====================

    @classmethod
    async def generate_totp_setup(cls, redis, user_name: str) -> tuple[str, str]:
        """
        生成TOTP绑定素材：随机密钥与otpauth URI
        :param redis: redis对象（未使用，保留参数以对齐其他setup方法签名）
        :param user_name: 用户账号，用于otpauth标识
        :return: (base32密钥, otpauth_uri) 元组
        """
        secret = pyotp.random_base32()
        totp = pyotp.TOTP(secret)
        issuer = 'QTR平台'
        otpauth_uri = totp.provisioning_uri(name=user_name, issuer_name=issuer)
        return secret, otpauth_uri

    @classmethod
    def verify_totp_code(cls, secret: str, code: str) -> bool:
        """
        校验TOTP动态口令（允许前后1个时间窗容忍时钟偏移）
        :param secret: base32密钥明文
        :param code: 用户输入的6位口令
        :return: 校验通过返回True
        """
        normalized_code = (code or '').strip()
        if not normalized_code or not normalized_code.isdigit():
            return False
        totp = pyotp.TOTP(secret)
        return totp.verify(normalized_code, valid_window=1)

    # ==================== 邮箱验证码 ====================

    @classmethod
    async def send_email_code(cls, redis, scene: str, user_id: int, receiver: str, purpose: str = 'login') -> None:
        """
        发送邮箱验证码并存入Redis（60秒重发节流）
        :param redis: redis对象
        :param scene: 场景标识（login/bind/disable）
        :param user_id: 用户ID
        :param receiver: 收件邮箱
        :param purpose: 邮件用途标识
        :raise LoginException: 节流期未到或发送失败时抛出
        """
        resend_key = get_two_fa_resend_key(scene, user_id)
        if await redis.exists(resend_key):
            raise LoginException(data='', message='验证码发送过于频繁，请60秒后再试')
        code = f'{secrets.randbelow(1000000):06d}'
        success = await EmailNotifyService.send_verify_code_email(redis, receiver, code, purpose)
        if not success:
            logger.warning(f'邮箱验证码发送失败，scene={scene}，user_id={user_id}')
            raise LoginException(data='', message='验证码发送失败，请检查管理员邮箱发信配置或稍后再试')
        await redis.set(get_two_fa_code_key(scene, user_id), code, ex=EmailNotifyService.CODE_EXPIRE_SECONDS)
        await redis.set(resend_key, '1', ex=EmailNotifyService.RESEND_INTERVAL_SECONDS)
        logger.info(f'邮箱验证码已发送，scene={scene}，user_id={user_id}')

    @classmethod
    async def verify_email_code(cls, redis, scene: str, user_id: int, code: str) -> bool:
        """
        校验邮箱验证码（一次性，用后即删）
        :param redis: redis对象
        :param scene: 场景标识
        :param user_id: 用户ID
        :param code: 用户输入的验证码
        :return: 校验通过返回True
        """
        code_key = get_two_fa_code_key(scene, user_id)
        stored_code = await redis.get(code_key)
        if not stored_code:
            return False
        if isinstance(stored_code, bytes):
            stored_code = stored_code.decode('utf-8')
        if (code or '').strip() != str(stored_code).strip():
            return False
        await redis.delete(code_key)
        return True

    # ==================== 防爆破 ====================

    @classmethod
    async def check_verify_lock(cls, redis, user_id: int) -> None:
        """
        检查用户是否处于验证锁定状态
        :param redis: redis对象
        :param user_id: 用户ID
        :raise LoginException: 锁定中抛出
        """
        if await redis.exists(get_two_fa_lock_key(user_id)):
            raise LoginException(data='', message='验证错误次数过多，账号已锁定，请10分钟后再试')

    @classmethod
    async def record_verify_error(cls, redis, user_id: int) -> None:
        """
        记录一次验证失败，达到上限后锁定
        :param redis: redis对象
        :param user_id: 用户ID
        """
        count_key = get_two_fa_error_count_key(user_id)
        count = await redis.incr(count_key)
        if count == 1:
            await redis.expire(count_key, VERIFY_LOCK_MINUTES * 60)
        if count >= VERIFY_ERROR_MAX_COUNT:
            await redis.set(get_two_fa_lock_key(user_id), '1', ex=VERIFY_LOCK_MINUTES * 60)
            await redis.delete(count_key)
            logger.warning(f'二次认证验证连续错误{VERIFY_ERROR_MAX_COUNT}次，用户已锁定，user_id={user_id}')

    @classmethod
    async def clear_verify_error(cls, redis, user_id: int) -> None:
        """
        校验通过后清除错误计数
        :param redis: redis对象（可为None，如测试场景）
        :param user_id: 用户ID
        """
        if redis is not None:
            await redis.delete(get_two_fa_error_count_key(user_id))

    # ==================== 绑定/解绑状态机 ====================

    @classmethod
    async def bind_user_2fa(
        cls,
        redis,
        query_db,
        user_id: int,
        method: str,
        secret_plain: str | None,
        target: str | None,
    ) -> list[str]:
        """
        完成二次认证绑定：落库启用并生成恢复码
        :param redis: redis对象
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :param method: 渠道
        :param secret_plain: TOTP密钥明文（TOTP渠道必填）
        :param target: 邮箱接收目标（邮箱渠道必填）
        :return: 明文恢复码列表（仅此刻返回一次）
        :raise LoginException: 参数不合法时抛出
        """
        if method not in TWO_FA_SUPPORTED_METHODS:
            raise LoginException(data='', message=f'不支持的二次认证渠道：{method}')
        if method == TWO_FA_METHOD_TOTP and not secret_plain:
            raise LoginException(data='', message='TOTP密钥缺失，请重新发起绑定')
        if method == TWO_FA_METHOD_EMAIL and not target:
            raise LoginException(data='', message='邮箱绑定目标缺失')
        recovery_codes = [secrets.token_hex(RECOVERY_CODE_LENGTH // 2).upper() for _ in range(RECOVERY_CODE_COUNT)]
        recovery_payload = json.dumps([
            {'code': code, 'hash': PwdUtil.get_password_hash(code)} for code in recovery_codes
        ], ensure_ascii=False)
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if user_2fa:
            await User2faDao.update_user_2fa_dao(query_db, user_id, {
                'method': method,
                'secret_enc': CryptoUtil.encrypt_text(secret_plain) if secret_plain else '',
                'target': target or '',
                'status': '1',
                'recovery_codes_enc': recovery_payload,
            })
        else:
            await User2faDao.add_user_2fa_dao(query_db, SysUser2fa(
                user_id=user_id,
                method=method,
                secret_enc=CryptoUtil.encrypt_text(secret_plain) if secret_plain else '',
                target=target or '',
                status='1',
                recovery_codes_enc=recovery_payload,
                create_time=datetime.now(),
                update_time=datetime.now(),
            ))
        await cls.clear_verify_error(redis, user_id)
        logger.info(f'用户二次认证绑定成功，user_id={user_id}，method={method}')
        return recovery_codes

    @classmethod
    async def disable_user_2fa(cls, query_db, user_id: int) -> None:
        """
        关闭（解绑）用户二次认证
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        """
        await User2faDao.delete_user_2fa_dao(query_db, user_id)
        logger.info(f'用户二次认证已关闭，user_id={user_id}')

    @classmethod
    async def verify_recovery_code(cls, query_db, user_id: int, code: str) -> bool:
        """
        校验并消费一个恢复码（一次性）
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :param code: 恢复码明文
        :return: 校验通过返回True
        """
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if not user_2fa or not user_2fa.recovery_codes_enc:
            return False
        try:
            code_list = json.loads(user_2fa.recovery_codes_enc)
        except (TypeError, ValueError):
            logger.warning(f'恢复码数据解析失败，user_id={user_id}')
            return False
        normalized_code = (code or '').strip().upper()
        remaining = []
        matched = False
        for item in code_list:
            if matched:
                remaining.append(item)
                continue
            if item.get('code') == normalized_code and PwdUtil.verify_password(normalized_code, item.get('hash', '')):
                # 命中即消费：不再保留该条目
                matched = True
                logger.info(f'恢复码已使用，user_id={user_id}')
            else:
                remaining.append(item)
        if matched:
            await User2faDao.update_user_2fa_dao(query_db, user_id, {
                'recovery_codes_enc': json.dumps(remaining, ensure_ascii=False)
            })
        return matched

    @classmethod
    async def regenerate_recovery_codes(cls, query_db, user_id: int) -> list[str]:
        """
        重新生成恢复码（旧的全部作废）
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 明文恢复码列表
        """
        recovery_codes = [secrets.token_hex(RECOVERY_CODE_LENGTH // 2).upper() for _ in range(RECOVERY_CODE_COUNT)]
        recovery_payload = json.dumps([
            {'code': code, 'hash': PwdUtil.get_password_hash(code)} for code in recovery_codes
        ], ensure_ascii=False)
        await User2faDao.update_user_2fa_dao(query_db, user_id, {'recovery_codes_enc': recovery_payload})
        logger.info(f'恢复码已重新生成，user_id={user_id}')
        return recovery_codes

    @classmethod
    async def get_remaining_recovery_count(cls, query_db, user_id: int) -> int:
        """
        获取剩余可用恢复码数量
        :param query_db: 异步orm对象
        :param user_id: 用户ID
        :return: 剩余数量
        """
        user_2fa = await User2faDao.get_user_2fa_by_user_id(query_db, user_id)
        if not user_2fa or not user_2fa.recovery_codes_enc:
            return 0
        try:
            return len(json.loads(user_2fa.recovery_codes_enc))
        except (TypeError, ValueError):
            return 0
