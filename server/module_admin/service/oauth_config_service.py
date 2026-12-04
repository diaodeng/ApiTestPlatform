import json
from datetime import datetime

from common.security.crypto_util import CryptoUtil
from config.env import RedisInitKeyConfig
from module_admin.entity.vo.user_auth_vo import (
    OAUTH_CONFIG_KEY,
    OAuthConfigModel,
    OAuthFeishuConfigModel,
    OAuthWecomConfigModel,
)
from utils.log_util import logger

# 脱敏掩码标记：保存时检测到掩码即保留数据库原值
MASK_MARK = '****'


class OAuthConfigService:
    """
    三方登录管理员配置服务
    承载 sys.login.oauth 配置的管理端读取（appSecret脱敏）与保存（掩码保留原值、落库并刷缓存）。
    """

    @classmethod
    async def get_admin_config(cls, redis) -> OAuthConfigModel:
        """
        读取三方登录配置（appSecret回显为掩码）
        :param redis: redis对象
        :return: 脱敏后的配置模型对象
        """
        config = await _load_config(redis)
        wecom = config.wecom or OAuthWecomConfigModel()
        if str(wecom.app_secret or '').strip():
            wecom.app_secret = CryptoUtil.mask_secret(wecom.app_secret)
        feishu = config.feishu or OAuthFeishuConfigModel()
        if str(feishu.app_secret or '').strip():
            feishu.app_secret = CryptoUtil.mask_secret(feishu.app_secret)
        return config

    @classmethod
    async def save_admin_config(cls, redis, config: OAuthConfigModel) -> None:
        """
        保存三方登录配置：掩码 Secret 保留数据库原值，明文直接落库；
        以 config_key 为唯一标识更新或插入，并覆盖 Redis 缓存键（与启动灌缓存语义一致）
        :param redis: redis对象
        :param config: 配置模型对象（appSecret 为明文或掩码）
        """
        wecom = config.wecom or OAuthWecomConfigModel()
        secret_raw = str(wecom.app_secret or '').strip()
        feishu = config.feishu or OAuthFeishuConfigModel()
        feishu_secret_raw = str(feishu.app_secret or '').strip()
        # 两个渠道存在掩码或空 Secret 时统一回读数据库原值（一次加载复用）
        if (not secret_raw or MASK_MARK in secret_raw) or (not feishu_secret_raw or MASK_MARK in feishu_secret_raw):
            existing = await _load_config(redis)
            existing_wecom = existing.wecom or OAuthWecomConfigModel()
            existing_feishu = existing.feishu or OAuthFeishuConfigModel()
            if not secret_raw or MASK_MARK in secret_raw:
                wecom.app_secret = existing_wecom.app_secret or ''
            if not feishu_secret_raw or MASK_MARK in feishu_secret_raw:
                feishu.app_secret = existing_feishu.app_secret or ''
        if not secret_raw:
            wecom.app_secret = ''
        if not feishu_secret_raw:
            feishu.app_secret = ''

        payload = json.dumps(config.model_dump(by_alias=True, exclude_none=True), ensure_ascii=False)
        from config.get_db import SessionLocal
        from module_admin.entity.do.config_do import SysConfig

        now = datetime.now()
        with SessionLocal() as sync_db:
            row = sync_db.query(SysConfig).filter(SysConfig.config_key == OAUTH_CONFIG_KEY).first()
            if row:
                row.config_value = payload
                row.update_time = now
            else:
                sync_db.add(SysConfig(
                    config_name='三方登录配置',
                    config_key=OAUTH_CONFIG_KEY,
                    config_value=payload,
                    config_type='Y',
                    create_by='admin',
                    create_time=now,
                    remark='三方登录配置 JSON（企微扫码开关/凭证/回调地址/自动注册开关）',
                ))
            sync_db.commit()
        # 直接覆盖 Redis 缓存键（读路径仅查缓存；写值对多 worker 部署即时生效）
        await redis.set(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{OAUTH_CONFIG_KEY}", payload)
        # 配置变更后清掉企微 access_token 缓存，避免旧凭证继续使用
        corp_id = str(wecom.corp_id or '').strip()
        if corp_id:
            from module_admin.service.oauth_wecom_service import OAuthWecomService
            await OAuthWecomService.clear_corp_access_token(redis, corp_id)
        # 飞书 app_access_token 缓存同理清除
        feishu_app_id = str(feishu.app_id or '').strip()
        if feishu_app_id:
            from module_admin.service.oauth_feishu_service import OAuthFeishuService
            await OAuthFeishuService.clear_app_access_token(redis, feishu_app_id)
        logger.info('三方登录配置已更新')


async def _load_config(redis) -> OAuthConfigModel:
    """
    读取原始三方登录配置（不脱敏，服务端内部使用）
    :param redis: redis对象
    :return: 配置模型对象
    """
    raw = await redis.get(f"{RedisInitKeyConfig.SYS_CONFIG.get('key')}:{OAUTH_CONFIG_KEY}")
    if raw is None:
        return OAuthConfigModel()
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8')
    try:
        return OAuthConfigModel.model_validate(json.loads(raw))
    except (TypeError, ValueError):
        logger.warning('三方登录配置解析失败，按默认值处理')
        return OAuthConfigModel()
