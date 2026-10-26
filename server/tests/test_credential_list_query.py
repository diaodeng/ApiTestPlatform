"""凭证列表/绑定列表分页查询（page_credentials / page_bindings）单元测试。

覆盖：
- VO 分页查询参数别名（pageNum/pageSize/camelCase 筛选键）；
- DAO 筛选条件（keyword/类型/认证方式/刷新状态/业务类型等）与分页总数；
- Service 分页响应组装（rows 为 camelCase dump、total/has_next 正确）；
- 全量入口（list_credentials/list_bindings）兼容旧签名。

使用 SQLite 内存库 + 真实 ORM 实体，不依赖 MySQL 与外部服务。
"""


import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.do.credential_do import (
    AuthCredential,
    AuthCredentialAuthConfig,
    AuthCredentialBinding,
)
from modules.credential.entity.vo.credential_vo import (
    CredentialBindingPageQueryModel,
    CredentialPageQueryModel,
)
from modules.credential.service.credential_binding_service import CredentialBindingService
from modules.credential.service.credential_service import CredentialService


@pytest_asyncio.fixture
async def db_session():
    """创建凭证查询测试所需的 SQLite 内存库会话。

    凭证域 DO 带 MySQL 排序规则（utf8_general_ci），先在原始连接注册排序
    规则别名再建引擎复用，与回写测试/工单域测试的既有做法一致。
    """
    import sqlite3

    raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
    raw_conn.create_collation(
        "utf8_general_ci",
        lambda left, right: (left > right) - (left < right),
    )
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        future=True,
        poolclass=StaticPool,
        creator=lambda: raw_conn,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[AuthCredential.__table__, AuthCredentialAuthConfig.__table__, AuthCredentialBinding.__table__],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _credential_row(index: int, **overrides):
    """构造凭证 ORM 实体默认值。"""
    values = {
        "credential_id": 100 + index,
        "credential_name": f"凭证{index}",
        "credential_type": "password",
        "auth_mode": "http_login",
        "enabled": True,
        "auto_refresh_enabled": False,
        "refresh_interval_sec": 300,
        "sharing_mode": "shared_read",
        "secret_cipher_text": "{}",
        "secret_mask": "***",
        "revision": 1,
        "del_flag": "0",
        "last_refresh_status": "success",
        "last_refresh_message": "",
    }
    values.update(overrides)
    return AuthCredential(**values)


async def _seed_credentials(db):
    """写入 3 条凭证：名称各异、状态/类型/认证方式覆盖筛选场景。"""
    db.add_all(
        [
            _credential_row(
                1,
                credential_name="生产来客-HNB",
                last_refresh_status="failed",
                last_refresh_message="Agent 未返回有效浏览器状态",
            ),
            _credential_row(2, credential_name="UAT门户", auth_mode="browser_refresh", last_refresh_status="never"),
            _credential_row(
                3, credential_name="测试店", credential_type="token", enabled=False, last_refresh_status="success"
            ),
        ]
    )
    await db.flush()


async def _seed_bindings(db):
    """写入 2 条绑定，关联凭证 101。"""
    db.add_all(
        [
            AuthCredentialBinding(
                binding_id=201, binding_name="来客MY绑定", credential_id=101, business_type="ticket_remote_sync",
                projection_type="http_header", enabled=True, del_flag="0",
            ),
            AuthCredentialBinding(
                binding_id=202, binding_name="导出绑定", credential_id=101, business_type="web_case",
                projection_type="playwright_storage", enabled=False, del_flag="0",
            ),
        ]
    )
    await db.flush()


def test_page_query_model_aliases():
    """分页查询模型对外 query 键为 camelCase（pageNum/pageSize/筛选字段）。"""
    assert [f.alias for f in CredentialPageQueryModel.model_fields.values()] == [
        "keyword", "enabled", "credentialType", "authMode", "lastRefreshStatus", "pageNum", "pageSize",
    ]
    assert [f.alias for f in CredentialBindingPageQueryModel.model_fields.values()] == [
        "keyword", "businessType", "credentialId", "projectionType", "enabled", "pageNum", "pageSize",
    ]


@pytest.mark.asyncio
async def test_page_credentials_returns_page_response(db_session):
    """分页查询：rows 为 camelCase dump、total 正确、rows/total 顶层平铺形态。"""
    await _seed_credentials(db_session)
    query = CredentialPageQueryModel(pageNum=1, pageSize=2)
    result = await CredentialService.page_credentials(db_session, query)
    assert result.total == 3
    assert result.has_next is True
    assert len(result.rows) == 2
    first = result.rows[0]
    # id 倒序：第一页是 103/102（dump 后 credentialId 为 str，防 BIGINT 前端精度问题）
    assert first["credentialId"] == "103"
    assert "credentialName" in first
    assert "secretCipherText" not in first  # 不含任何明文/密文字段


@pytest.mark.asyncio
async def test_page_credentials_filters(db_session):
    """筛选条件：keyword、lastRefreshStatus、authMode、enabled 各自生效。"""
    await _seed_credentials(db_session)

    rows, total = await CredentialDao.page_credentials(
        db_session, CredentialPageQueryModel(keyword="来客")
    )
    assert total == 1 and rows[0].credential_name == "生产来客-HNB"

    rows, total = await CredentialDao.page_credentials(
        db_session, CredentialPageQueryModel(lastRefreshStatus="failed")
    )
    assert total == 1 and rows[0].credential_id == 101

    rows, total = await CredentialDao.page_credentials(
        db_session, CredentialPageQueryModel(authMode="browser_refresh")
    )
    assert total == 1 and rows[0].credential_id == 102

    rows, total = await CredentialDao.page_credentials(
        db_session, CredentialPageQueryModel(enabled=False)
    )
    assert total == 1 and rows[0].credential_id == 103


@pytest.mark.asyncio
async def test_list_credentials_full_entry_kept(db_session):
    """全量入口兼容旧签名：调度链路 CredentialDao.list_credentials(db) 不受分页改造影响。"""
    await _seed_credentials(db_session)
    rows = await CredentialDao.list_credentials(db_session)
    assert len(rows) == 3
    rows = await CredentialService.list_credentials(db_session, "UAT", None)
    assert len(rows) == 1 and rows[0].credential_name == "UAT门户"


@pytest.mark.asyncio
async def test_page_bindings_returns_page_response(db_session):
    """绑定分页：total、camelCase dump、凭证摘要字段在 rows 内。"""
    await _seed_credentials(db_session)
    await _seed_bindings(db_session)
    result = await CredentialBindingService.page_bindings(
        db_session, CredentialBindingPageQueryModel(pageNum=1, pageSize=1)
    )
    assert result.total == 2
    assert result.has_next is True
    assert len(result.rows) == 1
    first = result.rows[0]
    assert first["bindingId"] == "202"  # id 倒序
    assert first["credentialName"] == "生产来客-HNB"  # 凭证摘要已关联（两条绑定都指向101）


@pytest.mark.asyncio
async def test_page_bindings_filters(db_session):
    """绑定筛选：keyword/businessType/enabled 生效。"""
    await _seed_bindings(db_session)

    rows, total = await CredentialDao.page_bindings(
        db_session, CredentialBindingPageQueryModel(keyword="来客")
    )
    assert total == 1 and rows[0].binding_id == 201

    rows, total = await CredentialDao.page_bindings(
        db_session, CredentialBindingPageQueryModel(businessType="web_case")
    )
    assert total == 1 and rows[0].binding_id == 202

    rows, total = await CredentialDao.page_bindings(
        db_session, CredentialBindingPageQueryModel(enabled=True)
    )
    assert total == 1 and rows[0].binding_id == 201


@pytest.mark.asyncio
async def test_list_bindings_full_entry_kept(db_session):
    """全量入口兼容旧签名：binding-options 等内部链路不受分页改造影响。"""
    await _seed_bindings(db_session)
    rows = await CredentialDao.list_bindings(db_session)
    assert len(rows) == 2
    rows = await CredentialBindingService.list_bindings(db_session, "web_case")
    assert len(rows) == 1 and rows[0].binding_name == "导出绑定"
