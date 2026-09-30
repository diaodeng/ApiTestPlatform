import sqlite3
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent, TicketVersion
from modules.ticket.entity.vo.ticket_vo import (
    TicketReleaseBatchUpdateModel,
    TicketVersionStatisticsQueryModel,
)
from modules.ticket.enums.ticket_enums import TicketEventType, TicketStatus
from modules.ticket.service.core.ticket_release_service import TicketReleaseService


@pytest.fixture()
async def db_session():
    """创建内存异步数据库会话，用于验证版本治理服务的数据库写入。"""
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

    tables = [Ticket.__table__, TicketEvent.__table__, TicketVersion.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=tables))
    session = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


def _current_user():
    """构造最小当前用户对象。"""
    return SimpleNamespace(user=SimpleNamespace(user_id=10, user_name="tester", nick_name="测试员"))


def _ticket(ticket_id: int, ticket_no: str, **overrides):
    """构造测试工单。"""
    data = {
        "ticket_id": ticket_id,
        "ticket_no": ticket_no,
        "title": f"工单 {ticket_no}",
        "status": TicketStatus.WAIT_VERIFY.value,
        "is_problem": True,
        "project_id": 1,
        "merchant_name": "测试项目",
        "module_id": 2,
        "module_name": "支付模块",
        "issue_type_id": "bug",
        "issue_type_name": "缺陷",
        "root_cause_type": "配置错误",
        "solution_type": "代码修复",
        "resolution_code": "fixed",
        "resolution_name": "已修复",
        "problem_pattern_code": "timeout",
        "problem_pattern_name": "接口超时",
        "create_time": datetime(2026, 7, 10, 10, 0, 0),
        "update_time": datetime(2026, 7, 10, 10, 0, 0),
        "processed_at": datetime(2026, 7, 10, 11, 0, 0),
        "issue_id": ticket_id + 100,
        "del_flag": "0",
    }
    data.update(overrides)
    return Ticket(**data)


def _version(version_id: int, version_key: str) -> TicketVersion:
    """构造项目版本中心记录。"""
    return TicketVersion(
        version_id=version_id,
        project_id=1,
        project_name="测试项目",
        version_key=version_key,
        version_name=version_key,
        lifecycle_status="confirmed",
        source="test",
        enabled=True,
    )


async def test_batch_update_release_fields_writes_versions_and_events(db_session):
    """批量维护应写版本字段、发版/验证时间和对应事件。"""
    db_session.add_all([_version(101, "1.0.1"), _ticket(1, "T-1"), _ticket(2, "T-2")])
    await db_session.commit()
    released_at = datetime(2026, 7, 11, 9, 30, 0)
    payload = TicketReleaseBatchUpdateModel(
        ticketIds=[1, 2, 999],
        plannedFixVersionId=101,
        fixedVersionId=101,
        releasedVersionId=101,
        releasedAt=released_at,
        markVerified=True,
        comment="周末发版",
    )

    result = await TicketReleaseService.batch_update_release_fields(db_session, payload, _current_user())

    assert result.is_success is True
    assert result.result["updatedCount"] == 2
    assert result.result["missingTicketIds"] == [999]
    ticket = (await db_session.execute(select(Ticket).where(Ticket.ticket_id == 1))).scalars().first()
    assert ticket.planned_fix_version_id == 101
    assert ticket.fixed_version_id == 101
    assert ticket.released_version_id == 101
    assert ticket.released_at == released_at
    assert ticket.verified_at is not None
    events = (await db_session.execute(select(TicketEvent).where(TicketEvent.ticket_id == 1))).scalars().all()
    assert {item.event_type for item in events} == {
        TicketEventType.DEPLOYED.value,
        TicketEventType.VERIFIED.value,
    }


async def test_version_statistics_groups_affected_and_fix_versions(db_session):
    """版本统计应分别输出发生版本和修复/发版版本聚合行。"""
    db_session.add_all([
        _version(100, "1.0.0"),
        _version(101, "1.0.1"),
        _version(102, "1.0.2"),
        _ticket(
            1,
            "T-1",
            affected_version_id=100,
            planned_fix_version_id=101,
            fixed_version_id=101,
            released_version_id=101,
            released_at=datetime(2026, 7, 11, 9, 0, 0),
            verified_at=datetime(2026, 7, 11, 10, 0, 0),
        ),
        _ticket(
            2,
            "T-2",
            affected_version_id=100,
            planned_fix_version_id=102,
            fixed_version_id=102,
            processed_at=None,
            issue_id=101,
            status=TicketStatus.PROCESSING.value,
        ),
    ])
    await db_session.commit()
    query = TicketVersionStatisticsQueryModel(projectIds="1", topLimit=3, versionLimit=20)

    result = await TicketReleaseService.get_version_statistics(db_session, query)

    affected = result["affectedVersionRows"][0]
    assert affected["version"] == "1.0.0"
    assert affected["ticketCount"] == 2
    assert affected["problemCount"] == 2
    assert affected["issueCount"] == 1
    assert affected["unprocessedCount"] == 1
    fix_rows = {row["version"]: row for row in result["fixVersionRows"]}
    assert fix_rows["1.0.1"]["releasedCount"] == 1
    assert fix_rows["1.0.1"]["verifiedCount"] == 1
    assert fix_rows["1.0.2"]["ticketCount"] == 1
    assert fix_rows["未填写"]["ticketCount"] == 1
