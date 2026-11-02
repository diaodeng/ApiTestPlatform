"""日志拉取记录列表环境过滤回归测试。

背景（2026-10-29）：日志拉取管理页选择环境后查询不到数据（页面显示暂无数据）。

根因：查询区「环境」下拉传的是环境分组 key（如 `UAT`），而 `ticket_log_pull_record.environment`
列实际存的是 `分组:子环境` 复合值（如 `UAT:UAT1`）；DAO 用等值匹配，选环境后必然 0 条。

本用例锁定 DAO 的过滤口径（`TicketLogPullDao.build_environment_filter`）：
1. 分组 key 本身（早期录入、未拼子环境的记录）命中；
2. `分组:子环境` 复合值命中；
3. 该分组下的历史子环境 key（环境分组改造前的旧记录，由调用方按配置展开）命中；
4. 不误伤相似前缀的其他分组，且 LIKE 通配符按字面处理。

运行环境：sqlite 内存库，不依赖外部 MySQL。
"""

import pytest
import pytest_asyncio
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullQueryModel
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService

# 列表查询带工单外连接，工单表必须一起建
TABLES = [TicketLogPullRecord.__table__, Ticket.__table__]


def _record(record_id: int, environment: str | None) -> TicketLogPullRecord:
    """构造一条最小可用的日志拉取记录。"""
    return TicketLogPullRecord(
        id=record_id,
        environment=environment,
        vendor_id=5,
        store_id="333",
        pos_no=1,
        command_type=1,
        command_data_type=1,
        command_content={"modifyTime": "2026-10-29"},
        status="success",
        status_desc="成功",
        storage_mode="local",
    )


def _seed_records() -> list[TicketLogPullRecord]:
    """构造覆盖全部环境存储口径的记录集合。"""
    return [
        _record(1, "UAT"),  # 早期只存分组 key
        _record(2, "UAT:UAT1"),  # 当前口径：分组:子环境
        _record(3, "UAT:UAT2"),
        _record(4, "PROD:prod"),  # 其他分组，不应命中 UAT
        _record(5, "uat2"),  # 历史口径：只存子环境 key
        _record(6, "UATX:uat1"),  # 相似前缀，不应命中 UAT
        _record(7, None),  # 空环境记录
        _record(8, "U_T:item"),  # 分组 key 含下划线，用于验证 LIKE 转义
    ]


@pytest.fixture()
def db_session():
    """sqlite 内存库会话（同步 DAO）。"""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine, tables=TABLES)
    session = sessionmaker(bind=engine)()
    try:
        session.add_all(_seed_records())
        session.commit()
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine, tables=list(reversed(TABLES)))


@pytest_asyncio.fixture
async def db_session_async():
    """sqlite 内存库异步会话（异步 DAO，页面实际走的链路）。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=TABLES)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        session.add_all(_seed_records())
        await session.commit()
        yield session
    finally:
        await session.close()
        await engine.dispose()


def _matched_environments(page) -> set[str | None]:
    """从分页结果中取出命中的环境值集合。"""
    return {row.get("environment") for row in page.rows}


def test_environment_filter_matches_group_and_composite_values(db_session):
    """选择分组 UAT 时，分组 key、UAT:x 复合值、历史子环境 key 都应命中。"""
    query = TicketLogPullQueryModel(environment="UAT")
    page = TicketLogPullDao.list_log_pull_records(
        db_session, query, environment_legacy_values=["uat2"]
    )

    assert _matched_environments(page) == {"UAT", "UAT:UAT1", "UAT:UAT2", "uat2"}
    assert page.total == 4


def test_environment_filter_without_legacy_values(db_session):
    """未展开历史子环境 key 时，仍应命中分组 key 与复合值（不依赖配置）。"""
    query = TicketLogPullQueryModel(environment="UAT")
    page = TicketLogPullDao.list_log_pull_records(db_session, query)

    assert _matched_environments(page) == {"UAT", "UAT:UAT1", "UAT:UAT2"}


def test_environment_filter_explicit_composite_value(db_session):
    """传 group:item 时按精确复合值过滤，不影响同分组其他子环境。"""
    query = TicketLogPullQueryModel(environment="UAT:UAT1")
    page = TicketLogPullDao.list_log_pull_records(db_session, query)

    assert _matched_environments(page) == {"UAT:UAT1"}


def test_environment_filter_absent_returns_all_records(db_session):
    """不选环境（全部环境）时不做任何环境过滤。"""
    page = TicketLogPullDao.list_log_pull_records(db_session, TicketLogPullQueryModel())

    assert page.total == len(_seed_records())


def test_environment_filter_escapes_like_wildcards(db_session):
    """分组 key 中的下划线按字面匹配，不能当 LIKE 通配符误命中 UAT。"""
    page = TicketLogPullDao.list_log_pull_records(
        db_session, TicketLogPullQueryModel(environment="U_T")
    )

    assert _matched_environments(page) == {"U_T:item"}


async def test_environment_filter_matches_group_and_composite_values_async(db_session_async):
    """异步链路（管理页实际调用）与同步版过滤口径一致。"""
    query = TicketLogPullQueryModel(environment="UAT")
    page = await TicketLogPullDao.list_log_pull_records_async(
        db_session_async, query, environment_legacy_values=["uat2"]
    )

    assert _matched_environments(page) == {"UAT", "UAT:UAT1", "UAT:UAT2", "uat2"}
    assert page.total == 4


def test_resolve_environment_legacy_values_expands_group_items(monkeypatch):
    """按分组展开历史子环境 key：只展开分组，复合值与空值不展开。"""
    monkeypatch.setattr(
        TicketLogPullService,
        "_load_normalized_external_config",
        lambda db: {
            "UAT": {"label": "UAT环境", "items": {"uat1": {"label": "UAT1"}, "uat2": {"label": "UAT2"}}}
        },
    )

    assert TicketLogPullService.resolve_environment_legacy_values(object(), "UAT") == ["uat1", "uat2"]
    assert TicketLogPullService.resolve_environment_legacy_values(object(), "UAT:UAT1") == []
    assert TicketLogPullService.resolve_environment_legacy_values(object(), "") == []
    # 分组不存在时退化为只按原值匹配，不抛错
    assert TicketLogPullService.resolve_environment_legacy_values(object(), "prod") == []


def test_management_list_passes_legacy_values_to_dao(monkeypatch):
    """管理列表服务把展开后的历史子环境 key 透传给 DAO，保证筛选口径统一。"""
    captured: dict = {}

    monkeypatch.setattr(
        TicketLogPullService,
        "resolve_environment_legacy_values",
        lambda db, environment: ["uat2"],
    )

    def fake_list_records(db, query, environment_legacy_values=None):
        captured["environment"] = query.environment
        captured["environment_legacy_values"] = environment_legacy_values
        return []

    monkeypatch.setattr(TicketLogPullDao, "list_log_pull_records", fake_list_records)

    result = TicketLogPullService.list_log_pull_management_records_services(
        object(), TicketLogPullQueryModel(environment="UAT", isPage=False)
    )

    assert result == []
    assert captured == {"environment": "UAT", "environment_legacy_values": ["uat2"]}