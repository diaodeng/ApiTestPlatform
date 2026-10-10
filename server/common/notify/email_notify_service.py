import json
from email.mime.text import MIMEText
from email.utils import formataddr

import aiosmtplib

from common.security.crypto_util import CryptoUtil
from config.env import RedisInitKeyConfig
from utils.log_util import logger


class EmailNotifyService:
    """
    邮箱验证码发信子服务（异步）
    从 sys_config 读取 SMTP 发信配置（sys.security.2faEmailSender），
    通过 aiosmtplib 发送验证码邮件；仅做发送，不做业务校验。
    """

    EMAIL_SENDER_CONFIG_KEY = 'sys.security.2faEmailSender'
    # 验证码在 Redis 中的有效期（秒）
    CODE_EXPIRE_SECONDS = 300
    # 重发节流时间（秒）
    RESEND_INTERVAL_SECONDS = 60

    @classmethod
    async def get_sender_config_from_cache(cls, redis) -> dict | None:
        """
        从 Redis 系统参数缓存读取 SMTP 发信配置
        :param redis: redis对象
        :return: 配置字典（password 已解密为明文），未配置或解析失败时返回None
        """
        raw_value = await redis.get(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{cls.EMAIL_SENDER_CONFIG_KEY}")
        if not raw_value:
            return None
        if isinstance(raw_value, bytes):
            raw_value = raw_value.decode('utf-8')
        try:
            config = json.loads(raw_value)
        except (TypeError, ValueError):
            logger.warning(f'邮箱发信配置解析失败，配置值非法：{cls.EMAIL_SENDER_CONFIG_KEY}')
            return None
        if not isinstance(config, dict) or not config.get('host'):
            return None
        # 密文密码解密为明文供发送使用；历史明文兼容（解密失败时按明文处理）
        password = str(config.get('password') or '')
        if password:
            try:
                config['password'] = CryptoUtil.decrypt_text(password)
            except ValueError:
                logger.warning('邮箱发信配置密码解密失败，按明文兼容处理')
        return config

    @classmethod
    async def send_verify_code_email(cls, redis, receiver: str, code: str, purpose: str = 'login') -> bool:
        """
        发送验证码邮件
        :param redis: redis对象
        :param receiver: 收件人邮箱地址
        :param code: 验证码明文
        :param purpose: 用途标识（login登录验证 bind绑定验证 disable关闭验证）
        :return: 发送成功返回True，配置缺失或发送失败返回False
        """
        config = await cls.get_sender_config_from_cache(redis)
        if not config:
            logger.warning('邮箱验证码发送失败：管理员未配置 SMTP 发信信息')
            return False
        username = str(config.get('username') or '')
        sender = str(config.get('sender') or '') or username
        if not sender:
            logger.warning('邮箱验证码发送失败：SMTP 配置缺少发件人信息')
            return False
        purpose_label = {
            'login': '登录验证',
            'bind': '绑定二次认证',
            'disable': '关闭二次认证',
        }.get(purpose, '身份验证')
        body = f'您的验证码是 {code}，5分钟内有效。用途：{purpose_label}。如非本人操作请忽略本邮件。'
        message = MIMEText(body, 'plain', 'utf-8')
        message['From'] = formataddr(('QTR 平台', sender))
        message['To'] = formataddr(('用户', receiver))
        message['Subject'] = f'【QTR 平台】{purpose_label}验证码'
        try:
            await aiosmtplib.send(
                message,
                hostname=str(config.get('host')),
                port=int(config.get('port') or 465),
                username=username or None,
                password=str(config.get('password') or '') or None,
                use_tls=bool(config.get('ssl', True)),
                timeout=15,
            )
            logger.info(f'邮箱验证码发送成功，收件人：{receiver}，用途：{purpose_label}')
            return True
        except Exception as exc:
            logger.error(f'邮箱验证码发送失败，收件人：{receiver}，错误：{exc}')
            return False
