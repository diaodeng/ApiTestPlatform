from typing import Optional

import httpx

from module_admin.entity.vo.user_auth_vo import (
    OAuthAuthUrlModel,
    OAuthConfigModel,
    OAuthWecomConfigModel,
    OAuthWecomIdentityModel,
)
from utils.log_util import logger

# 企业微信 API 基础地址
WECOM_API_BASE = 'https://qyapi.weixin.qq.com/cgi-bin'
# 企业微信 WW 登录（扫码）页面地址
WECOM_WW_LOGIN_URL = 'https://login.work.weixin.qq.com/wwlogin/sso/login'
# access_token 缓存提前失效秒数（避免边界期请求失败）
WECOM_TOKEN_EXPIRE_MARGIN_SECONDS = 300
# 企业微信 API 请求超时（秒）
WECOM_API_TIMEOUT_SECONDS = 10


class OAuthWecomService:
    """
    企业微信扫码登录 API 客户端
    纯外部 API 封装：授权链接构造、access_token 获取与缓存、授权码换身份、成员资料拉取；
    不做绑定关系、账号匹配等业务判断（那些在 OAuthLoginService 编排层）。
    """

    @classmethod
    def build_auth_url(cls, config: OAuthConfigModel, state: str) -> OAuthAuthUrlModel:
        """
        构造企业微信 WW 扫码登录授权跳转地址
        :param config: 三方登录配置模型
        :param state: 一次性状态码
        :return: 授权地址模型
        """
        wecom = config.wecom or OAuthWecomConfigModel()
        # urlencode 由调用方保证 redirect_uri 已是合法完整 URL；此处按 WW 登录参数规范拼接
        params = {
            'login_type': 'CorpApp',
            'appid': wecom.corp_id or '',
            'agentid': wecom.agent_id or '',
            'redirect_uri': wecom.redirect_uri or '',
            'state': state,
        }
        query = '&'.join(f'{key}={value}' for key, value in params.items())
        return OAuthAuthUrlModel(auth_url=f'{WECOM_WW_LOGIN_URL}?{query}', state=state)

    @classmethod
    def _token_cache_key(cls, corp_id: str) -> str:
        """
        构造企业微信 access_token 的 Redis 缓存键
        :param corp_id: 企业ID
        :return: Redis键名字符串
        """
        return f'oauth:wecom:access_token:{corp_id}'

    @classmethod
    async def get_corp_access_token(cls, redis, corp_id: str, app_secret: str) -> str:
        """
        获取企业微信应用 access_token（Redis 缓存优先，过期前提前失效）
        :param redis: redis对象
        :param corp_id: 企业ID
        :param app_secret: 应用 Secret
        :return: access_token 字符串
        :raise RuntimeError: 凭证配置无效或企业微信接口返回异常
        """
        cache_key = cls._token_cache_key(corp_id)
        cached = await redis.get(cache_key)
        if cached:
            return cached.decode('utf-8') if isinstance(cached, bytes) else str(cached)
        async with httpx.AsyncClient(timeout=WECOM_API_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f'{WECOM_API_BASE}/gettoken',
                params={'corpid': corp_id, 'corpsecret': app_secret},
            )
        data = resp.json()
        access_token = data.get('access_token')
        if not access_token:
            logger.error(f'获取企业微信access_token失败，errcode={data.get("errcode")}，errmsg={data.get("errmsg")}')
            raise RuntimeError('获取企业微信应用凭证失败，请检查三方登录配置')
        expires_in = int(data.get('expires_in') or 7200)
        ttl = max(60, expires_in - WECOM_TOKEN_EXPIRE_MARGIN_SECONDS)
        await redis.set(cache_key, access_token, ex=ttl)
        return access_token

    @classmethod
    async def clear_corp_access_token(cls, redis, corp_id: str) -> None:
        """
        清除企业微信 access_token 缓存（配置变更/失效兜底时调用）
        :param redis: redis对象
        :param corp_id: 企业ID
        """
        await redis.delete(cls._token_cache_key(corp_id))

    @classmethod
    async def get_identity_by_code(cls, redis, config: OAuthConfigModel, code: str) -> OAuthWecomIdentityModel:
        """
        用授权码换取企业微信成员身份（userid + 姓名 + 邮箱）
        :param redis: redis对象
        :param config: 三方登录配置模型
        :param code: 扫码登录授权码（一次性）
        :return: 身份模型
        :raise RuntimeError: 授权码无效或企业微信接口异常
        """
        wecom = config.wecom or OAuthWecomConfigModel()
        access_token = await cls.get_corp_access_token(redis, wecom.corp_id or '', wecom.app_secret or '')
        # WW 登录（新版扫码）授权码换 userid
        async with httpx.AsyncClient(timeout=WECOM_API_TIMEOUT_SECONDS) as client:
            resp = await client.get(
                f'{WECOM_API_BASE}/auth/getuserinfo',
                params={'access_token': access_token, 'code': code},
            )
        data = resp.json()
        userid = data.get('userid') or data.get('UserId')
        if not userid:
            logger.error(f'企业微信授权码换取身份失败，errcode={data.get("errcode")}，errmsg={data.get("errmsg")}')
            raise RuntimeError('企业微信授权码无效或已过期，请重新扫码')
        identity = OAuthWecomIdentityModel(userid=userid, name=None, email=None)
        # 成员资料（姓名/邮箱）需要通讯录读权限；接口失败不阻断登录，仅缺邮箱时走"登录后绑定"分支
        detail = await cls._fetch_user_detail(redis, config, access_token, userid)
        if detail:
            identity.name = detail.get('name')
            identity.email = detail.get('email') or detail.get('biz_mail')
        return identity

    @classmethod
    async def _fetch_user_detail(
        cls, redis, config: OAuthConfigModel, access_token: str, userid: str
    ) -> Optional[dict]:
        """
        拉取企业微信成员详情（姓名/邮箱），异常静默返回None
        :param redis: redis对象
        :param config: 三方登录配置模型
        :param access_token: 应用 access_token
        :param userid: 成员 userid
        :return: 成员详情字典，失败时返回None
        """
        try:
            async with httpx.AsyncClient(timeout=WECOM_API_TIMEOUT_SECONDS) as client:
                resp = await client.get(
                    f'{WECOM_API_BASE}/user/get',
                    params={'access_token': access_token, 'userid': userid},
                )
            data = resp.json()
            if data.get('errcode') not in (None, 0):
                logger.warning(f'拉取企业微信成员详情失败，userid={userid}，errcode={data.get("errcode")}')
                return None
            return data
        except Exception as e:
            logger.warning(f'拉取企业微信成员详情异常，userid={userid}，原因：{e}')
            return None
