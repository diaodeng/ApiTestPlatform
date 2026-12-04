from typing import Optional

import httpx

from module_admin.entity.vo.user_auth_vo import (
    OAuthAuthUrlModel,
    OAuthConfigModel,
    OAuthFeishuConfigModel,
    OAuthFeishuIdentityModel,
)
from utils.log_util import logger

# 飞书开放平台 API 基础地址
FEISHU_API_BASE = 'https://open.feishu.cn/open-apis'
# 飞书 OAuth 授权页地址（浏览器打开：PC 显示二维码、手机端显示授权按钮）
FEISHU_AUTHORIZE_URL = 'https://accounts.feishu.cn/open-apis/authen/v1/authorize'
# app_access_token 缓存提前失效秒数（避免边界期请求失败）
FEISHU_TOKEN_EXPIRE_MARGIN_SECONDS = 300
# 飞书 API 请求超时（秒）
FEISHU_API_TIMEOUT_SECONDS = 10


class OAuthFeishuService:
    """
    飞书扫码登录 API 客户端
    纯外部 API 封装：授权链接构造、app_access_token 获取与缓存、授权码（OAuth/免登）换身份；
    不做绑定关系、账号匹配等业务判断（那些在 OAuthLoginService 编排层）。
    """

    @classmethod
    def build_auth_url(cls, config: OAuthConfigModel, state: str) -> OAuthAuthUrlModel:
        """
        构造飞书 OAuth 授权跳转地址
        :param config: 三方登录配置模型
        :param state: 一次性状态码
        :return: 授权地址模型
        """
        feishu = config.feishu or OAuthFeishuConfigModel()
        # urlencode 由调用方保证 redirect_uri 已是合法完整 URL；此处按飞书授权参数规范拼接
        params = {
            'app_id': feishu.app_id or '',
            'redirect_uri': feishu.redirect_uri or '',
            'state': state,
        }
        query = '&'.join(f'{key}={value}' for key, value in params.items())
        return OAuthAuthUrlModel(auth_url=f'{FEISHU_AUTHORIZE_URL}?{query}', state=state)

    @classmethod
    def _app_token_cache_key(cls, app_id: str) -> str:
        """
        构造飞书 app_access_token 的 Redis 缓存键
        :param app_id: 飞书应用 App ID
        :return: Redis键名字符串
        """
        return f'oauth:feishu:app_access_token:{app_id}'

    @classmethod
    async def get_app_access_token(cls, redis, app_id: str, app_secret: str) -> str:
        """
        获取飞书应用 app_access_token（Redis 缓存，提前失效余量内直接复用）
        :param redis: redis对象
        :param app_id: 飞书应用 App ID
        :param app_secret: 飞书应用 App Secret
        :return: app_access_token 字符串
        :raise RuntimeError: 凭证无效或飞书接口异常
        """
        cache_key = cls._app_token_cache_key(app_id)
        cached = await redis.get(cache_key)
        if cached:
            return cached.decode('utf-8') if isinstance(cached, bytes) else str(cached)
        async with httpx.AsyncClient(timeout=FEISHU_API_TIMEOUT_SECONDS) as client:
            resp = await client.post(
                f'{FEISHU_API_BASE}/authen/v2/app_access_token',
                json={'app_id': app_id, 'app_secret': app_secret},
            )
        data = resp.json()
        token = str(data.get('app_access_token') or '').strip()
        if not token:
            logger.error(f'获取飞书app_access_token失败，code={data.get("code")}，msg={data.get("msg")}')
            raise RuntimeError('飞书应用凭证无效或接口异常，请联系管理员检查三方登录配置')
        expire = int(data.get('expire') or 7200)
        ttl = max(60, expire - FEISHU_TOKEN_EXPIRE_MARGIN_SECONDS)
        await redis.set(cache_key, token, ex=ttl)
        return token

    @classmethod
    async def clear_app_access_token(cls, redis, app_id: str) -> None:
        """
        清除飞书 app_access_token 缓存（配置变更后调用，避免旧凭证继续使用）
        :param redis: redis对象
        :param app_id: 飞书应用 App ID
        """
        if str(app_id or '').strip():
            await redis.delete(cls._app_token_cache_key(app_id))

    @classmethod
    async def get_identity_by_code(cls, redis, config: OAuthConfigModel, code: str) -> OAuthFeishuIdentityModel:
        """
        用授权码换取飞书用户身份（open_id + union_id + 姓名 + 邮箱）
        OAuth 授权码与飞书客户端内免登 code 均走同一接口，此处不做区分
        :param redis: redis对象
        :param config: 三方登录配置模型
        :param code: 授权码/免登码（一次性）
        :return: 身份模型
        :raise RuntimeError: 授权码无效或飞书接口异常
        """
        feishu = config.feishu or OAuthFeishuConfigModel()
        app_token = await cls.get_app_access_token(redis, feishu.app_id or '', feishu.app_secret or '')
        # 授权码换 user_access_token（grant_type=authorization_code）
        async with httpx.AsyncClient(timeout=FEISHU_API_TIMEOUT_SECONDS) as client:
            token_resp = await client.post(
                f'{FEISHU_API_BASE}/authen/v2/oauth/token',
                json={'grant_type': 'authorization_code', 'code': code},
                headers={'Authorization': f'Bearer {app_token}', 'Content-Type': 'application/json'},
            )
        token_data = token_resp.json()
        # 飞书 v2 token 接口业务码在 data.code，外层 code=0 表示 HTTP 层成功
        inner = token_data.get('data') or {}
        access_token = str(inner.get('access_token') or token_data.get('access_token') or '').strip()
        if not access_token:
            logger.error(
                f'飞书授权码换取user_access_token失败，code={token_data.get("code")}，'
                f'inner_code={inner.get("code")}，msg={inner.get("msg") or token_data.get("msg")}'
            )
            raise RuntimeError('飞书授权码无效或已过期，请重新登录')
        # user_access_token 拉取用户身份信息
        async with httpx.AsyncClient(timeout=FEISHU_API_TIMEOUT_SECONDS) as client:
            user_resp = await client.get(
                f'{FEISHU_API_BASE}/authen/v2/user_info',
                headers={'Authorization': f'Bearer {access_token}'},
            )
        user_data = user_resp.json().get('data') or {}
        open_id = str(user_data.get('open_id') or '').strip()
        if not open_id:
            logger.error(f'飞书用户身份获取失败，data={user_data}')
            raise RuntimeError('飞书用户身份获取失败，请重新登录')
        identity = OAuthFeishuIdentityModel(
            open_id=open_id,
            union_id=str(user_data.get('union_id') or '').strip() or None,
            name=user_data.get('name'),
            email=user_data.get('email') or user_data.get('biz_mail'),
        )
        # 邮箱可能因字段权限未开通而缺失/脱敏；缺失时由编排层走"登录后绑定"分支，此处不阻断
        if not str(identity.email or '').strip():
            logger.warning(f'飞书身份未返回邮箱，open_id={open_id}（可能未开通邮箱字段权限）')
        return identity

    @classmethod
    async def get_user_detail(cls, redis, config: OAuthConfigModel, open_id: str) -> Optional[dict]:
        """
        按 open_id 拉取飞书用户详情（预留：通讯录接口补充姓名/邮箱），异常静默返回None
        :param redis: redis对象
        :param config: 三方登录配置模型
        :param open_id: 飞书用户 open_id
        :return: 用户详情字典，失败时返回None
        """
        try:
            feishu = config.feishu or OAuthFeishuConfigModel()
            app_token = await cls.get_app_access_token(redis, feishu.app_id or '', feishu.app_secret or '')
            async with httpx.AsyncClient(timeout=FEISHU_API_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f'{FEISHU_API_BASE}/contact/v3/users/{open_id}',
                    params={'user_id_type': 'open_id'},
                    headers={'Authorization': f'Bearer {app_token}'},
                )
            data = resp.json()
            if int(data.get('code') or 0) != 0:
                logger.warning(f'拉取飞书用户详情失败，open_id={open_id}，code={data.get("code")}')
                return None
            return (data.get('data') or {}).get('user') or None
        except Exception as e:
            logger.warning(f'拉取飞书用户详情异常，open_id={open_id}，原因：{e}')
            return None
