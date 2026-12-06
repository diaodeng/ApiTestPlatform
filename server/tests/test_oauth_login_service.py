"""三方登录（企业微信扫码）服务层集成测试。

覆盖：
1. state 一次性消费（防重放）与渠道匹配；
2. sys.login.oauth 配置解析（默认值/camelCase/参数种子幂等）；
3. 扫码登录编排：绑定命中签发token、未绑定email匹配提示、自动注册开/关、无邮箱提示；
4. 个人中心绑定/解绑（查重、唯一性、密码校验）；
5. 管理配置读写（appSecret脱敏、掩码保留原值）。

运行环境：sqlite 内存库，不依赖外部 MySQL；企业微信 API 与 token 签发均以 monkeypatch 隔离。
"""


import json
import sqlite3

import pytest
import pytest_asyncio
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from module_admin.entity.do.config_do import SysConfig
from module_admin.entity.do.user_auth_do import SysUserAuth
from module_admin.entity.do.user_do import SysUser
from module_admin.entity.vo.user_auth_vo import (
    OAUTH_CONFIG_KEY,
    OAUTH_ERROR_ALREADY_BOUND,
    OAUTH_ERROR_AUTO_REGISTER_DISABLED,
    OAUTH_ERROR_EMAIL_EXISTS,
    OAUTH_ERROR_NOT_BOUND,
    OAUTH_ERROR_PROVIDER_DISABLED,
    OAUTH_ERROR_STATE_INVALID,
    OAuthBindModel,
    OAuthConfigModel,
    OAuthFeishuIdentityModel,
    OAuthUnbindModel,
    OAuthWecomIdentityModel,
)
from module_admin.service.oauth_config_service import OAuthConfigService
from module_admin.service.oauth_feishu_service import OAuthFeishuService
from module_admin.service.oauth_login_service import OAuthLoginError, OAuthLoginService
from module_admin.service.oauth_wecom_service import OAuthWecomService
from utils.pwd_util import PwdUtil

# 其他测试模块引入的 DO 带 MySQL 排序规则（utf8_general_ci），
# 先注册排序规则别名，避免 sqlite 无法识别（与既有测试做法一致）。
_raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
_raw_conn.create_collation(
    "utf8_general_ci",
    lambda left, right: (left > right) - (left < right),
)

TEST_ENGINE = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    creator=lambda: _raw_conn,
)

TestSessionLocal = async_sessionmaker(bind=TEST_ENGINE, expire_on_commit=False, autoflush=False)


class FakeRedis:
    """最小化 fake redis：get/set(支持ex)/delete，覆盖本测试用到的接口面。"""

    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value

    async def delete(self, *keys):
        for key in keys:
            self.store.pop(key, None)


class _FakeAppState:
    def __init__(self, redis):
        self.redis = redis


class _FakeApp:
    def __init__(self, redis):
        self.state = _FakeAppState(redis)


class _FakeRequest:
    """替代 Request：登录链路仅使用 request.app.state.redis。"""

    def __init__(self, redis):
        self.app = _FakeApp(redis)


@pytest_asyncio.fixture
async def db_session():
    """每个测试用例独立建表/清表：只建 sys_user_auth 与 sys_user。"""
    async with TEST_ENGINE.begin() as conn:
        await conn.run_sync(SysUserAuth.__table__.create, checkfirst=True)
        await conn.run_sync(SysUser.__table__.create, checkfirst=True)
    async with TestSessionLocal() as session:
        yield session
    async with TEST_ENGINE.begin() as conn:
        await conn.run_sync(SysUserAuth.__table__.drop, checkfirst=True)
        await conn.run_sync(SysUser.__table__.drop, checkfirst=True)


def _config_json(enabled=True, auto_register=True, secret='secret-x', feishu=None) -> str:
    """构造 sys.login.oauth 配置 JSON（camelCase 键，与落库口径一致）。feishu 传 dict 时覆盖飞书段。"""
    payload = {
        'wecom': {
            'enabled': enabled,
            'corpId': 'corp-1',
            'agentId': '1000002',
            'appSecret': secret,
            'redirectUri': 'https://example.com/oauth/callback/wecom',
        },
        'feishu': {
            'enabled': False,
            'appId': '',
            'appSecret': '',
            'redirectUri': '',
        },
        'autoRegister': auto_register,
    }
    if feishu is not None:
        payload['feishu'].update(feishu)
    return json.dumps(payload, ensure_ascii=False)


def _mock_identity(monkeypatch, userid='openid-1', name='张三', email=None):
    """monkeypatch 企业微信授权码换身份调用。"""

    async def fake_get_identity(redis, config, code):
        return OAuthWecomIdentityModel(userid=userid, name=name, email=email)

    monkeypatch.setattr(OAuthWecomService, 'get_identity_by_code', fake_get_identity)


def _mock_feishu_identity(monkeypatch, open_id='ou-feishu-1', union_id='un-1', name='李四', email=None):
    """monkeypatch 飞书授权码换身份调用。"""

    async def fake_get_identity(redis, config, code):
        return OAuthFeishuIdentityModel(open_id=open_id, union_id=union_id, name=name, email=email)

    monkeypatch.setattr(OAuthFeishuService, 'get_identity_by_code', fake_get_identity)


def _mock_issue_token(monkeypatch):
    """monkeypatch token 签发，记录调用的 user_id（JWT 签发链路已有独立覆盖）。"""
    captured = {}

    async def fake_issue(request, query_db, user_id):
        captured['user_id'] = user_id
        return 'fake-token'

    monkeypatch.setattr(OAuthLoginService, '_issue_token_for_user', fake_issue)
    return captured


class TestOAuthState:
    """state 一次性消费测试。"""

    async def test_state_single_use(self):
        redis = FakeRedis()
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        valid, redirect = await OAuthLoginService.consume_auth_state(redis, state, 'wecom')
        assert valid is True
        assert redirect == ''
        # 二次消费必须失败（读后即删）
        assert await OAuthLoginService.consume_auth_state(redis, state, 'wecom') == (False, '')

    async def test_state_provider_mismatch(self):
        redis = FakeRedis()
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        # 渠道不匹配同样作废 state
        assert await OAuthLoginService.consume_auth_state(redis, state, 'wechat') == (False, '')
        assert await OAuthLoginService.consume_auth_state(redis, state, 'wecom') == (False, '')

    async def test_state_carries_redirect(self):
        redis = FakeRedis()
        # 合法站内路径：state 存入并在消费时原样返回
        state = await OAuthLoginService.create_auth_state(redis, 'feishu', '/ticket/detail/123')
        valid, redirect = await OAuthLoginService.consume_auth_state(redis, state, 'feishu')
        assert valid is True
        assert redirect == '/ticket/detail/123'

    async def test_state_rejects_external_redirect(self):
        redis = FakeRedis()
        # 外部地址被清洗为空串，防开放跳转
        state = await OAuthLoginService.create_auth_state(redis, 'feishu', 'https://evil.com/path')
        valid, redirect = await OAuthLoginService.consume_auth_state(redis, state, 'feishu')
        assert valid is True
        assert redirect == ''

    async def test_state_legacy_plain_provider_value(self):
        redis = FakeRedis()
        # 旧版 state 值为纯渠道字符串（历史遗留 session），消费需兼容
        redis.store['oauth_state:legacy-1'] = 'wecom'
        valid, redirect = await OAuthLoginService.consume_auth_state(redis, 'legacy-1', 'wecom')
        assert valid is True
        assert redirect == ''

    async def test_extract_redirect_from_url(self):
        # hash 形式完整地址：取 redirect 参数并解码
        assert OAuthLoginService.extract_redirect_from_url(
            'https://host/#/login?redirect=%2Fticket%2Fdetail%2F123'
        ) == '/ticket/detail/123'
        # query 直传形式
        assert OAuthLoginService.extract_redirect_from_url(
            'https://host/oauth/callback/feishu?redirect=/ticket/detail/9'
        ) == '/ticket/detail/9'
        # 多个 redirect 取最后一个
        assert OAuthLoginService.extract_redirect_from_url(
            'https://host/?redirect=/a&x=1&redirect=/ticket/detail/2'
        ) == '/ticket/detail/2'
        # 外部地址/无参数返回空串
        assert OAuthLoginService.extract_redirect_from_url('https://host/?redirect=//evil.com') == ''
        assert OAuthLoginService.extract_redirect_from_url('https://host/?code=abc') == ''
        assert OAuthLoginService.extract_redirect_from_url('') == ''


class TestOAuthConfig:
    """配置解析与参数种子测试。"""

    async def test_get_config_default_when_missing(self):
        config = await OAuthLoginService.get_oauth_config(FakeRedis())
        assert config.auto_register is False
        assert (config.wecom or OAuthConfigModel().wecom).enabled is False

    async def test_get_config_camel_case(self):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json()
        config = await OAuthLoginService.get_oauth_config(redis)
        assert config.wecom.enabled is True
        assert config.wecom.corp_id == 'corp-1'
        assert config.auto_register is True

    def test_ensure_param_config_rows_idempotent(self):
        # 独立 sync sqlite 引擎验证种子幂等
        raw = sqlite3.connect(":memory:", check_same_thread=False)
        raw.create_collation(
            "utf8_general_ci",
            lambda left, right: (left > right) - (left < right),
        )
        sync_engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            creator=lambda: raw,
        )
        SysConfig.__table__.create(sync_engine)
        with Session(sync_engine) as session:
            OAuthLoginService.ensure_param_config_rows(session)
            OAuthLoginService.ensure_param_config_rows(session)
            count = (
                session.query(SysConfig)
                .filter(SysConfig.config_key == OAUTH_CONFIG_KEY)
                .count()
            )
        assert count == 1


class TestWecomAuthUrl:
    """企微配置完整性与授权链接构造测试。"""

    def test_config_complete_check(self):
        from module_admin.entity.vo.user_auth_vo import OAuthWecomConfigModel

        incomplete = OAuthWecomConfigModel(enabled=True, corp_id='c', agent_id='', app_secret='', redirect_uri='')
        assert OAuthLoginService._is_wecom_config_complete(incomplete) is False
        complete = OAuthWecomConfigModel(
            enabled=True, corp_id='c', agent_id='a', app_secret='s', redirect_uri='https://r'
        )
        assert OAuthLoginService._is_wecom_config_complete(complete) is True

    def test_build_auth_url_contains_params(self):
        from module_admin.entity.vo.user_auth_vo import OAuthWecomConfigModel

        config = OAuthConfigModel(
            wecom=OAuthWecomConfigModel(
                enabled=True, corp_id='corp-1', agent_id='1000002', app_secret='s', redirect_uri='https://r/cb'
            )
        )
        model = OAuthWecomService.build_auth_url(config, 'state-x')
        assert 'login_type=CorpApp' in model.auth_url
        assert 'appid=corp-1' in model.auth_url
        assert 'agentid=1000002' in model.auth_url
        assert 'state=state-x' in model.auth_url


class TestLoginFlow:
    """扫码登录编排测试（token 签发与企微API均 mock）。"""

    async def _prepare_enabled_config(self, redis, enabled=True, auto_register=True):
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json(enabled=enabled, auto_register=auto_register)

    async def test_login_state_invalid(self, db_session):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis)
        request = _FakeRequest(redis)
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', 'bad-state')
        assert exc_info.value.code == OAUTH_ERROR_STATE_INVALID

    async def test_login_provider_disabled(self, db_session):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis, enabled=False)
        request = _FakeRequest(redis)
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert exc_info.value.code == OAUTH_ERROR_PROVIDER_DISABLED

    async def test_login_binding_hit(self, db_session, monkeypatch):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis)
        request = _FakeRequest(redis)
        db_session.add(SysUserAuth(user_id=7, auth_type='wecom', open_id='openid-1'))
        await db_session.commit()
        _mock_identity(monkeypatch)
        captured = _mock_issue_token(monkeypatch)
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        token, redirect = await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert token == 'fake-token'
        assert captured['user_id'] == 7

    async def test_login_email_exists_no_auto_bind(self, db_session, monkeypatch):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis, auto_register=True)
        request = _FakeRequest(redis)
        # 已存在同邮箱账号：不自动绑定，必须提示登录后绑定
        db_session.add(SysUser(user_name='old_user', nick_name='老用户', email='a@b.com', status='0', del_flag='0'))
        await db_session.commit()
        _mock_identity(monkeypatch, email='a@b.com')
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert exc_info.value.code == OAUTH_ERROR_EMAIL_EXISTS
        bindings = (await db_session.execute(select(SysUserAuth))).scalars().all()
        assert bindings == []

    async def test_login_auto_register_disabled(self, db_session, monkeypatch):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis, auto_register=False)
        request = _FakeRequest(redis)
        _mock_identity(monkeypatch, email='nobody@b.com')
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert exc_info.value.code == OAUTH_ERROR_AUTO_REGISTER_DISABLED

    async def test_login_auto_register_success(self, db_session, monkeypatch):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis, auto_register=True)
        request = _FakeRequest(redis)
        _mock_identity(monkeypatch, email='newuser@b.com', name='新用户')
        captured = _mock_issue_token(monkeypatch)
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        token, redirect = await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert token == 'fake-token'
        # 自动注册创建了系统账号并落了绑定
        created = (await db_session.execute(select(SysUser).where(SysUser.email == 'newuser@b.com'))).scalars().first()
        assert created is not None
        assert captured['user_id'] == created.user_id
        binding = (
            await db_session.execute(select(SysUserAuth).where(SysUserAuth.open_id == 'openid-1'))
        ).scalars().first()
        assert binding is not None
        assert binding.user_id == created.user_id

    async def test_login_not_bound_without_email(self, db_session, monkeypatch):
        redis = FakeRedis()
        await self._prepare_enabled_config(redis)
        request = _FakeRequest(redis)
        _mock_identity(monkeypatch, email=None)
        state = await OAuthLoginService.create_auth_state(redis, 'wecom')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'wecom', 'code-1', state)
        assert exc_info.value.code == OAUTH_ERROR_NOT_BOUND


class TestBindFlow:
    """个人中心绑定/解绑测试。"""

    def _make_current_user(self, user_id, user_name='u1'):
        class _User:
            pass

        user = _User()
        user.user_id = user_id
        user.user_name = user_name

        class _Wrapper:
            pass

        wrapper = _Wrapper()
        wrapper.user = user
        return wrapper

    async def test_bind_success(self, db_session, monkeypatch):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json()
        _mock_identity(monkeypatch)
        bind_data = OAuthBindModel(provider='wecom', code='code-1', state='state-1')
        redis.store['oauth_state:state-1'] = 'wecom'
        display_name = await OAuthLoginService.bind_oauth(redis, db_session, 7, bind_data)
        assert display_name == '张三'
        binding = (
            await db_session.execute(select(SysUserAuth).where(SysUserAuth.open_id == 'openid-1'))
        ).scalars().first()
        assert binding is not None and binding.user_id == 7

    async def test_bind_openid_taken_by_other(self, db_session, monkeypatch):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json()
        db_session.add(SysUserAuth(user_id=99, auth_type='wecom', open_id='openid-1'))
        await db_session.commit()
        _mock_identity(monkeypatch)
        redis.store['oauth_state:state-1'] = 'wecom'
        bind_data = OAuthBindModel(provider='wecom', code='code-1', state='state-1')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.bind_oauth(redis, db_session, 7, bind_data)
        assert exc_info.value.code == OAUTH_ERROR_ALREADY_BOUND

    async def test_bind_duplicate_provider(self, db_session, monkeypatch):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json()
        db_session.add(SysUserAuth(user_id=7, auth_type='wecom', open_id='openid-old'))
        await db_session.commit()
        _mock_identity(monkeypatch, userid='openid-1')
        redis.store['oauth_state:state-1'] = 'wecom'
        bind_data = OAuthBindModel(provider='wecom', code='code-1', state='state-1')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.bind_oauth(redis, db_session, 7, bind_data)
        assert exc_info.value.code == OAUTH_ERROR_ALREADY_BOUND

    async def test_bind_state_invalid(self, db_session, monkeypatch):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json()
        _mock_identity(monkeypatch)
        bind_data = OAuthBindModel(provider='wecom', code='code-1', state='bad-state')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.bind_oauth(redis, db_session, 7, bind_data)
        assert exc_info.value.code == OAUTH_ERROR_STATE_INVALID

    async def test_unbind_wrong_password(self, db_session):
        db_session.add(SysUser(
            user_name='u1', nick_name='u1', email='u1@b.com', status='0', del_flag='0',
            password=PwdUtil.get_password_hash('right-pw'),
        ))
        db_session.add(SysUserAuth(user_id=1, auth_type='wecom', open_id='openid-1'))
        await db_session.commit()
        sys_user = (
            await db_session.execute(select(SysUser).where(SysUser.user_name == 'u1'))
        ).scalars().first()
        current_user = self._make_current_user(sys_user.user_id, 'u1')
        unbind_data = OAuthUnbindModel(auth_id=str(1), password='wrong-pw')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.unbind_oauth(db_session, current_user, unbind_data)
        assert exc_info.value.code == OAUTH_ERROR_STATE_INVALID

    async def test_unbind_success(self, db_session):
        db_session.add(SysUser(
            user_name='u1', nick_name='u1', email='u1@b.com', status='0', del_flag='0',
            password=PwdUtil.get_password_hash('right-pw'),
        ))
        db_session.add(SysUserAuth(user_id=1, auth_type='wecom', open_id='openid-1'))
        await db_session.commit()
        sys_user = (
            await db_session.execute(select(SysUser).where(SysUser.user_name == 'u1'))
        ).scalars().first()
        current_user = self._make_current_user(sys_user.user_id, 'u1')
        unbind_data = OAuthUnbindModel(auth_id=str(1), password='right-pw')
        await OAuthLoginService.unbind_oauth(db_session, current_user, unbind_data)
        bindings = (await db_session.execute(select(SysUserAuth))).scalars().all()
        assert bindings == []

    async def test_unbind_other_user_binding_rejected(self, db_session):
        db_session.add(SysUser(
            user_name='u1', nick_name='u1', email='u1@b.com', status='0', del_flag='0',
            password=PwdUtil.get_password_hash('right-pw'),
        ))
        db_session.add(SysUserAuth(user_id=999, auth_type='wecom', open_id='openid-x'))
        await db_session.commit()
        sys_user = (
            await db_session.execute(select(SysUser).where(SysUser.user_name == 'u1'))
        ).scalars().first()
        current_user = self._make_current_user(sys_user.user_id, 'u1')
        unbind_data = OAuthUnbindModel(auth_id=str(1), password='right-pw')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.unbind_oauth(db_session, current_user, unbind_data)
        assert exc_info.value.code == OAUTH_ERROR_NOT_BOUND


class TestAdminConfig:
    """管理端配置读写测试（appSecret 脱敏/掩码保留原值）。"""

    def _build_sync_env(self):
        raw = sqlite3.connect(":memory:", check_same_thread=False)
        raw.create_collation(
            "utf8_general_ci",
            lambda left, right: (left > right) - (left < right),
        )
        sync_engine = create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            creator=lambda: raw,
        )
        SysConfig.__table__.create(sync_engine)
        return sync_engine

    async def test_get_admin_config_masks_secret(self):
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json(secret='real-secret')
        config = await OAuthConfigService.get_admin_config(redis)
        assert 'real-secret' not in str(config.wecom.app_secret)
        assert config.wecom.corp_id == 'corp-1'

    async def test_save_admin_config_keeps_masked_secret(self, monkeypatch):
        sync_engine = self._build_sync_env()
        original_value = _config_json(secret='real-secret')
        with Session(sync_engine) as session:
            session.add(SysConfig(
                config_name='三方登录配置',
                config_key=OAUTH_CONFIG_KEY,
                config_value=original_value,
                config_type='Y',
            ))
            session.commit()

        # patch 应用侧 SessionLocal：save 内部 `from config.get_db import SessionLocal` 按调用时模块属性取值
        monkeypatch.setattr('config.get_db.SessionLocal', sessionmaker(bind=sync_engine))
        redis = FakeRedis()
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = original_value
        config = OAuthConfigModel.model_validate(json.loads(original_value))
        # 提交掩码 Secret → 必须保留数据库原值
        config.wecom.app_secret = '****'
        config.wecom.corp_id = 'corp-2'
        await OAuthConfigService.save_admin_config(redis, config)
        with Session(sync_engine) as session:
            row = session.query(SysConfig).filter(SysConfig.config_key == OAUTH_CONFIG_KEY).first()
            saved = json.loads(row.config_value)
        assert saved['wecom']['appSecret'] == 'real-secret'
        assert saved['wecom']['corpId'] == 'corp-2'
        # Redis 缓存被覆盖为新值
        assert saved['wecom']['corpId'] in redis.store[f'sys_config:{OAUTH_CONFIG_KEY}']


class TestOAuthFeishu:
    """飞书渠道二期测试：providers 双渠道、authUrl、登录/绑定编排、免登（跳过state）、union_id 落库。"""

    FEISHU_CONFIG = {
        'enabled': True,
        'appId': 'cli-feishu-1',
        'appSecret': 'feishu-secret',
        'redirectUri': 'https://example.com/oauth/callback/feishu',
    }

    async def _prepare_feishu_config(self, redis, enabled=True, auto_register=True):
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = _config_json(
            enabled=True, auto_register=auto_register, feishu={**self.FEISHU_CONFIG, 'enabled': enabled}
        )

    async def test_providers_lists_both_channels(self):
        """providers 接口下发企微+飞书双渠道，各按自身开关与配置完整性判定 enabled。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, enabled=True)
        providers = await OAuthLoginService.get_enabled_providers(redis)
        by_provider = {p.provider: p for p in providers}
        assert set(by_provider.keys()) == {'wecom', 'feishu'}
        assert by_provider['wecom'].enabled is True
        assert by_provider['feishu'].enabled is True
        # 飞书关闭时仅飞书 disabled，企微不受影响
        await self._prepare_feishu_config(redis, enabled=False)
        providers = await OAuthLoginService.get_enabled_providers(redis)
        by_provider = {p.provider: p for p in providers}
        assert by_provider['feishu'].enabled is False
        assert by_provider['wecom'].enabled is True

    async def test_providers_feishu_incomplete_config(self):
        """飞书开关开启但凭证不全（缺 redirectUri）时不下发 enabled。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, enabled=True)
        payload = json.loads(redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'])
        payload['feishu']['redirectUri'] = ''
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = json.dumps(payload, ensure_ascii=False)
        providers = await OAuthLoginService.get_enabled_providers(redis)
        by_provider = {p.provider: p for p in providers}
        assert by_provider['feishu'].enabled is False

    async def test_feishu_build_auth_url(self):
        """飞书授权地址按 app_id/redirect_uri/state 拼接。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis)
        auth_url = await OAuthLoginService.build_auth_url(redis, 'feishu')
        assert 'accounts.feishu.cn' in auth_url.auth_url
        assert 'app_id=cli-feishu-1' in auth_url.auth_url
        assert f"state={auth_url.state}" in auth_url.auth_url
        # state 落了 Redis 且渠道为 feishu
        assert await OAuthLoginService.consume_auth_state(redis, auth_url.state, 'feishu') == (True, '')

    async def test_feishu_build_auth_url_disabled(self):
        """飞书关闭时 authUrl 接口直接拒绝。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, enabled=False)
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.build_auth_url(redis, 'feishu')
        assert exc_info.value.code == OAUTH_ERROR_PROVIDER_DISABLED

    async def test_feishu_login_binding_hit(self, db_session, monkeypatch):
        """飞书绑定命中：直接签发 token，不触碰 email 匹配。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis)
        request = _FakeRequest(redis)
        db_session.add(SysUserAuth(user_id=9, auth_type='feishu', open_id='ou-feishu-1'))
        await db_session.commit()
        _mock_feishu_identity(monkeypatch, email='a@b.com')
        captured = _mock_issue_token(monkeypatch)
        state = await OAuthLoginService.create_auth_state(redis, 'feishu')
        token, redirect = await OAuthLoginService.login_by_oauth(request, db_session, 'feishu', 'code-1', state)
        assert token == 'fake-token'
        assert captured['user_id'] == 9

    async def test_feishu_login_auto_register_success_with_union_id(self, db_session, monkeypatch):
        """飞书自动注册：创建账号并落绑定，union_id 写入预留列。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, auto_register=True)
        request = _FakeRequest(redis)
        _mock_feishu_identity(monkeypatch, email='feishu-new@b.com', name='飞书新用户')
        captured = _mock_issue_token(monkeypatch)
        state = await OAuthLoginService.create_auth_state(redis, 'feishu')
        token, redirect = await OAuthLoginService.login_by_oauth(request, db_session, 'feishu', 'code-1', state)
        assert token == 'fake-token'
        created = (
            await db_session.execute(select(SysUser).where(SysUser.email == 'feishu-new@b.com'))
        ).scalars().first()
        assert created is not None
        assert captured['user_id'] == created.user_id
        binding = (
            await db_session.execute(select(SysUserAuth).where(SysUserAuth.open_id == 'ou-feishu-1'))
        ).scalars().first()
        assert binding is not None
        assert binding.auth_type == 'feishu'
        assert binding.union_id == 'un-1'

    async def test_feishu_login_email_exists_no_auto_bind(self, db_session, monkeypatch):
        """飞书 email 匹配到已有账号：不自动绑定，提示先登录后绑定。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, auto_register=True)
        request = _FakeRequest(redis)
        db_session.add(SysUser(user_name='old_user', nick_name='老用户', email='a@b.com', status='0', del_flag='0'))
        await db_session.commit()
        _mock_feishu_identity(monkeypatch, email='a@b.com')
        state = await OAuthLoginService.create_auth_state(redis, 'feishu')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.login_by_oauth(request, db_session, 'feishu', 'code-1', state)
        assert exc_info.value.code == OAUTH_ERROR_EMAIL_EXISTS

    async def test_feishu_lark_login_skips_state(self, db_session, monkeypatch):
        """飞书客户端内免登：无 state，跳过 state 校验直接登录。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis)
        request = _FakeRequest(redis)
        db_session.add(SysUserAuth(user_id=11, auth_type='feishu', open_id='ou-feishu-1'))
        await db_session.commit()
        _mock_feishu_identity(monkeypatch, email='a@b.com')
        captured = _mock_issue_token(monkeypatch)
        # 传空 state 也不触发 STATE_INVALID
        token, redirect = await OAuthLoginService.login_by_oauth(
            request, db_session, 'feishu', 'lark-code-1', '', skip_state_check=True
        )
        assert token == 'fake-token'
        assert captured['user_id'] == 11

    async def test_feishu_bind_success(self, db_session, monkeypatch):
        """个人中心绑定飞书身份成功，union_id 落预留列。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis)
        db_session.add(SysUser(user_name='bind_user', nick_name='绑定用户', status='0', del_flag='0'))
        await db_session.commit()
        _mock_feishu_identity(monkeypatch)
        state = await OAuthLoginService.create_auth_state(redis, 'feishu')
        name = await OAuthLoginService.bind_oauth(
            redis, db_session, 1, OAuthBindModel(provider='feishu', code='code-1', state=state)
        )
        assert name == '李四'
        binding = (
            await db_session.execute(select(SysUserAuth).where(SysUserAuth.auth_type == 'feishu'))
        ).scalars().first()
        assert binding is not None
        assert binding.open_id == 'ou-feishu-1'
        assert binding.union_id == 'un-1'

    async def test_feishu_bind_provider_disabled(self, db_session):
        """飞书关闭时绑定请求直接拒绝。"""
        redis = FakeRedis()
        await self._prepare_feishu_config(redis, enabled=False)
        state = await OAuthLoginService.create_auth_state(redis, 'feishu')
        with pytest.raises(OAuthLoginError) as exc_info:
            await OAuthLoginService.bind_oauth(
                redis, db_session, 1, OAuthBindModel(provider='feishu', code='code-1', state=state)
            )
        assert exc_info.value.code == OAUTH_ERROR_PROVIDER_DISABLED

    async def test_feishu_config_secret_masked_and_kept(self, monkeypatch):
        """管理配置读取时飞书 Secret 脱敏；保存掩码时保留数据库原值。"""
        # 读取脱敏
        redis = FakeRedis()
        await self._prepare_feishu_config(redis)
        config = await OAuthConfigService.get_admin_config(redis)
        assert 'feishu-secret' not in str(config.feishu.app_secret)
        assert config.feishu.app_id == 'cli-feishu-1'

        # 保存掩码保留原值
        sync_engine = TestAdminConfig()._build_sync_env()
        original_value = _config_json(feishu={**self.FEISHU_CONFIG})
        with Session(sync_engine) as session:
            session.add(SysConfig(
                config_name='三方登录配置',
                config_key=OAUTH_CONFIG_KEY,
                config_value=original_value,
                config_type='Y',
            ))
            session.commit()
        monkeypatch.setattr('config.get_db.SessionLocal', sessionmaker(bind=sync_engine))
        redis.store[f'sys_config:{OAUTH_CONFIG_KEY}'] = original_value
        config = OAuthConfigModel.model_validate(json.loads(original_value))
        config.feishu.app_secret = '****'
        config.feishu.app_id = 'cli-feishu-2'
        await OAuthConfigService.save_admin_config(redis, config)
        with Session(sync_engine) as session:
            row = session.query(SysConfig).filter(SysConfig.config_key == OAUTH_CONFIG_KEY).first()
            saved = json.loads(row.config_value)
        assert saved['feishu']['appSecret'] == 'feishu-secret'
        assert saved['feishu']['appId'] == 'cli-feishu-2'

    def test_feishu_build_auth_url_client(self):
        """飞书客户端 build_auth_url 纯函数校验：URL 与 state 原样返回。"""
        config = OAuthConfigModel.model_validate({'feishu': {**TestOAuthFeishu.FEISHU_CONFIG}})
        result = OAuthFeishuService.build_auth_url(config, 'state-abc')
        assert result.state == 'state-abc'
        assert 'app_id=cli-feishu-1' in result.auth_url
        assert 'state=state-abc' in result.auth_url

