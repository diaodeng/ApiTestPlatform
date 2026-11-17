import sqlite3
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.dao.ticket_issue_dao import TicketIssueDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketEvent, TicketIssue, TicketRelation
from modules.ticket.entity.vo.ticket_issue_vo import (
    TicketIssueBatchBindModel,
    TicketIssueBindByTicketNoModel,
    TicketIssueBindModel,
    TicketIssueCreateAndBindModel,
    TicketIssueCreateModel,
    TicketIssueSimilarBindModel,
    TicketIssueTicketOptionQueryModel,
    TicketRelationCreateModel,
)
from modules.ticket.service.issue.ticket_issue_service import TicketIssueService
from modules.ticket.service.issue.ticket_relation_service import TicketRelationService


@pytest.fixture()
async def db_session():
    """创建隔离的内存异步数据库会话；先在原始连接注册 MySQL 排序规则别名再建引擎复用。"""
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

    tables = [Ticket.__table__, TicketIssue.__table__, TicketRelation.__table__, TicketEvent.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=tables))
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def add_ticket(db_session, ticket_no: str, title: str, *, del_flag: str = "0") -> Ticket:
    """写入测试工单。"""
    ticket = Ticket(
        ticket_no=ticket_no,
        title=title,
        description=f"{title} 描述",
        project_id=1,
        merchant_name="项目A",
        module_id=2,
        module_name="模块B",
        root_cause_type="config",
        problem_pattern_code="pattern_a",
        problem_pattern_name="模式A",
        internal_owner_id=10,
        internal_owner_name="负责人",
        del_flag=del_flag,
    )
    db_session.add(ticket)
    await db_session.commit()
    return ticket


def current_user():
    """构造服务层需要的当前用户对象。"""
    return SimpleNamespace(user=SimpleNamespace(user_id=1, user_name="tester", nick_name="测试员"))




async def test_issue_create_normalizes_blank_optional_integer_fields(db_session):
    """问题实例新增表单的空整数值应归一化为空值。"""
    model = TicketIssueCreateModel(title="测试问题", ownerId="", projectId="", moduleId="")

    assert model.owner_id is None
    assert model.project_id is None
    assert model.module_id is None

    """创建 Issue 后绑定当前工单，应写入主归因字段并刷新影响数量。"""
    ticket = await add_ticket(db_session, "T-1", "支付失败")

    result = await TicketIssueService.create_issue_and_bind(
        db_session,
        ticket.ticket_id,
        TicketIssueCreateAndBindModel(title="支付失败真实问题"),
        current_user(),
    )

    await db_session.refresh(ticket)
    assert result.is_success is True
    assert ticket.issue_id is not None
    assert ticket.issue_relation_type == "manual"
    assert ticket.issue_confirmed is True
    assert result.result["issue"]["affectedTicketCount"] == 1


async def test_bind_from_similar_reuses_existing_issue(db_session):
    """相似工单已有 Issue 时，当前工单应复用该 Issue。"""
    source = await add_ticket(db_session, "T-2", "会员支付超时")
    similar = await add_ticket(db_session, "T-3", "同类支付超时")
    create_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        similar.ticket_id,
        TicketIssueCreateAndBindModel(title="支付超时问题"),
        current_user(),
    )
    issue_id = create_result.result["issue"]["issueId"]

    bind_result = await TicketIssueService.bind_from_similar(
        db_session,
        source.ticket_id,
        TicketIssueSimilarBindModel(similarTicketId=similar.ticket_id, confidence=0.88),
        current_user(),
    )

    await db_session.refresh(source)
    assert bind_result.is_success is True
    assert source.issue_id == issue_id
    assert bind_result.result["issue"]["affectedTicketCount"] == 2


async def test_bind_from_similar_uses_current_ticket_issue_first(db_session):
    """当前工单已绑 Issue 时，相似工单应归入当前工单的 Issue（当前工单优先）。"""
    source = await add_ticket(db_session, "T-4", "券核销失败")
    similar = await add_ticket(db_session, "T-5", "券核销报错")
    create_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        source.ticket_id,
        TicketIssueCreateAndBindModel(title="券核销问题"),
        current_user(),
    )
    issue_id = create_result.result["issue"]["issueId"]

    bind_result = await TicketIssueService.bind_from_similar(
        db_session,
        source.ticket_id,
        TicketIssueSimilarBindModel(similarTicketId=similar.ticket_id, confidence=0.9),
        current_user(),
    )

    await db_session.refresh(source)
    await db_session.refresh(similar)
    assert bind_result.is_success is True
    assert source.issue_id == issue_id
    assert similar.issue_id == issue_id
    assert similar.issue_relation_type == "similar"
    assert result_issue_count(bind_result) == 2


async def test_bind_from_similar_without_issue_returns_need_create(db_session):
    """双方均未绑定 Issue 时不再自动创建，返回 needCreate 标记由前端引导创建。"""
    source = await add_ticket(db_session, "T-10", "订单导出失败")
    similar = await add_ticket(db_session, "T-11", "订单导出报错")

    result = await TicketIssueService.bind_from_similar(
        db_session,
        source.ticket_id,
        TicketIssueSimilarBindModel(similarTicketId=similar.ticket_id, confidence=0.9),
        current_user(),
    )

    await db_session.refresh(source)
    await db_session.refresh(similar)
    assert result.is_success is False
    assert result.result["needCreate"] is True
    assert source.issue_id is None
    assert similar.issue_id is None


def result_issue_count(bind_result) -> int:
    """读取绑定结果中的影响工单数。"""
    return bind_result.result["issue"]["affectedTicketCount"]


async def test_delete_issue_soft_deletes_and_unbinds_tickets(db_session):
    """删除问题实例应软删除实例，并解除已绑定工单的归因（工单不删除）。"""
    ticket_a = await add_ticket(db_session, "T-12", "误建问题工单一")
    ticket_b = await add_ticket(db_session, "T-13", "误建问题工单二")
    bind_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        ticket_a.ticket_id,
        TicketIssueCreateAndBindModel(title="误建的问题实例"),
        current_user(),
    )
    issue_id = bind_result.result["issue"]["issueId"]
    # 绑第二张工单到同一实例
    await TicketIssueService.bind_ticket_to_issue(
        db_session, ticket_b.ticket_id, TicketIssueBindModel(issueId=issue_id), current_user()
    )

    delete_result = await TicketIssueService.delete_issue(db_session, issue_id, current_user())

    await db_session.refresh(ticket_a)
    await db_session.refresh(ticket_b)
    assert delete_result.is_success is True
    assert ticket_a.issue_id is None
    assert ticket_b.issue_id is None
    # 软删除后 get_issue_by_id 查不到（del_flag 过滤）
    assert await TicketIssueDao.get_issue_by_id(db_session, issue_id) is None


async def test_delete_issue_without_binding_succeeds(db_session):
    """删除未绑定工单的问题实例直接成功。"""
    ticket = await add_ticket(db_session, "T-14", "无绑定工单")
    create_result = await TicketIssueService.create_issue(
        db_session, TicketIssueCreateModel(title="空问题实例"), current_user()
    )
    issue_id = create_result.result["issueId"]

    delete_result = await TicketIssueService.delete_issue(db_session, issue_id, current_user())

    await db_session.refresh(ticket)
    assert delete_result.is_success is True
    assert await TicketIssueDao.get_issue_by_id(db_session, issue_id) is None


async def test_unbind_refreshes_count_and_does_not_delete_issue(db_session):
    """解绑工单只刷新数量，不删除 Issue。"""
    ticket = await add_ticket(db_session, "T-6", "库存同步异常")
    bind_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        ticket.ticket_id,
        TicketIssueCreateAndBindModel(title="库存同步问题"),
        current_user(),
    )
    issue_id = bind_result.result["issue"]["issueId"]

    unbind_result = await TicketIssueService.unbind_ticket_issue(db_session, ticket.ticket_id, current_user())
    issue_detail = await TicketIssueService.get_issue_detail_services(db_session, issue_id)
    await db_session.refresh(ticket)

    assert unbind_result.is_success is True
    assert ticket.issue_id is None
    assert issue_detail["issueId"] == issue_id
    assert issue_detail["affectedTicketCount"] == 0


async def test_repeated_bind_same_issue_is_idempotent(db_session):
    """同一工单重复绑定同一 Issue 应幂等成功，不重复计数。"""
    ticket = await add_ticket(db_session, "T-7", "打印失败")
    bind_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        ticket.ticket_id,
        TicketIssueCreateAndBindModel(title="打印问题"),
        current_user(),
    )
    issue_id = bind_result.result["issue"]["issueId"]

    second_result = await TicketIssueService.bind_ticket_to_issue(
        db_session,
        ticket.ticket_id,
        TicketIssueBindModel(issueId=issue_id),
        current_user(),
    )

    assert second_result.is_success is True
    assert second_result.result["issue"]["affectedTicketCount"] == 1


async def test_relation_does_not_change_primary_issue(db_session):
    """补充关系创建、确认、删除不影响工单主归因。"""
    source = await add_ticket(db_session, "T-8", "登录异常")
    target = await add_ticket(db_session, "T-9", "登录失败")
    relation_result = await TicketRelationService.create_relation(
        db_session,
        TicketRelationCreateModel(sourceTicketId=source.ticket_id, targetTicketId=target.ticket_id),
        current_user(),
    )

    await TicketRelationService.confirm_relation(db_session, relation_result.result["relationId"], current_user())
    await TicketRelationService.delete_relation(db_session, relation_result.result["relationId"], current_user())
    await db_session.refresh(source)
    await db_session.refresh(target)

    assert source.issue_id is None
    assert target.issue_id is None




async def test_search_and_bind_ticket_by_no_returns_business_numbers(db_session):
    """问题详情应支持按工单号搜索并绑定，首张工单返回业务工单号。"""
    first = await add_ticket(db_session, "T-12", "支付失败")
    second = await add_ticket(db_session, "T-13", "支付超时")
    create_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        first.ticket_id,
        TicketIssueCreateAndBindModel(title="支付链路问题"),
        current_user(),
    )
    issue_id = create_result.result["issue"]["issueId"]

    options = await TicketIssueService.search_tickets_for_issue(
        db_session,
        TicketIssueTicketOptionQueryModel(keyword="T-13"),
    )
    assert [row["ticketNo"] for row in options] == ["T-13"]

    bind_result = await TicketIssueService.bind_ticket_by_no(
        db_session,
        issue_id,
        TicketIssueBindByTicketNoModel(ticketNo="T-13"),
        current_user(),
    )
    detail = await TicketIssueService.get_issue_detail_services(db_session, issue_id)

    assert bind_result.is_success is True
    assert detail["firstTicketNo"] == "T-12"
    assert {row["ticketNo"] for row in detail["tickets"]} == {"T-12", "T-13"}
    await db_session.refresh(second)
    assert second.issue_id == issue_id


async def test_batch_bind_tickets_to_existing_issue(db_session):
    """批量关联多个未归因工单应一次成功并刷新影响工单数。"""
    target = await add_ticket(db_session, "T-14", "目标问题")
    ticket_a = await add_ticket(db_session, "T-15", "同类问题A")
    ticket_b = await add_ticket(db_session, "T-16", "同类问题B")
    create_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        target.ticket_id,
        TicketIssueCreateAndBindModel(title="目标 Issue"),
        current_user(),
    )
    issue_id = create_result.result["issue"]["issueId"]

    result = await TicketIssueService.batch_bind_tickets_to_issue(
        db_session,
        TicketIssueBatchBindModel(ticketNos=[ticket_a.ticket_no, ticket_b.ticket_no], issueId=issue_id),
        current_user(),
    )

    assert result.is_success is True
    assert result.result["successCount"] == 2
    assert result.result["issue"]["affectedTicketCount"] == 3
    await db_session.refresh(ticket_a)
    await db_session.refresh(ticket_b)
    assert ticket_a.issue_id == issue_id
    assert ticket_b.issue_id == issue_id


async def test_batch_bind_rejects_existing_issue_conflict_without_partial_update(db_session):
    """批量关联遇到其他 Issue 时默认整体拒绝，不得留下部分绑定。"""
    source = await add_ticket(db_session, "T-17", "已有问题")
    pending = await add_ticket(db_session, "T-18", "待关联问题")
    target = await add_ticket(db_session, "T-19", "目标问题")
    source_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        source.ticket_id,
        TicketIssueCreateAndBindModel(title="旧 Issue"),
        current_user(),
    )
    target_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        target.ticket_id,
        TicketIssueCreateAndBindModel(title="新 Issue"),
        current_user(),
    )
    old_issue_id = source_result.result["issue"]["issueId"]
    target_issue_id = target_result.result["issue"]["issueId"]

    result = await TicketIssueService.batch_bind_tickets_to_issue(
        db_session,
        TicketIssueBatchBindModel(ticketNos=[source.ticket_no, pending.ticket_no], issueId=target_issue_id),
        current_user(),
    )

    assert result.is_success is False
    assert result.result["successCount"] == 0
    assert source.ticket_no in {row["ticketNo"] for row in result.result["conflicts"]}
    await db_session.refresh(source)
    await db_session.refresh(pending)
    assert source.issue_id == old_issue_id
    assert pending.issue_id is None


async def test_batch_bind_allow_reassign_refreshes_old_issue(db_session):
    """显式允许重新归因时应转移工单并刷新旧、新 Issue 数量。"""
    source = await add_ticket(db_session, "T-20", "待转移问题")
    target = await add_ticket(db_session, "T-21", "目标问题")
    old_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        source.ticket_id,
        TicketIssueCreateAndBindModel(title="旧问题"),
        current_user(),
    )
    target_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        target.ticket_id,
        TicketIssueCreateAndBindModel(title="目标问题"),
        current_user(),
    )
    old_issue_id = old_result.result["issue"]["issueId"]
    target_issue_id = target_result.result["issue"]["issueId"]

    result = await TicketIssueService.batch_bind_tickets_to_issue(
        db_session,
        TicketIssueBatchBindModel(
            ticketNos=[source.ticket_no],
            issueId=target_issue_id,
            allowReassign=True,
        ),
        current_user(),
    )

    assert result.is_success is True
    await db_session.refresh(source)
    assert source.issue_id == target_issue_id
    old_detail = await TicketIssueService.get_issue_detail_services(db_session, old_issue_id)
    new_detail = await TicketIssueService.get_issue_detail_services(db_session, target_issue_id)
    assert old_detail["affectedTicketCount"] == 0
    assert new_detail["affectedTicketCount"] == 2


async def test_batch_bind_rejects_cross_project_ticket(db_session):
    """批量关联默认拒绝工单和 Issue 项目不一致。"""
    ticket = await add_ticket(db_session, "T-22", "跨项目问题")
    target = await add_ticket(db_session, "T-23", "目标问题")
    target_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        target.ticket_id,
        TicketIssueCreateAndBindModel(title="项目A问题"),
        current_user(),
    )
    issue_id = target_result.result["issue"]["issueId"]
    ticket.project_id = 2
    await db_session.commit()

    result = await TicketIssueService.batch_bind_tickets_to_issue(
        db_session,
        TicketIssueBatchBindModel(ticketNos=[ticket.ticket_no], issueId=issue_id),
        current_user(),
    )

    assert result.is_success is False
    assert result.result["projectConflicts"][0]["ticketNo"] == "T-22"
    await db_session.refresh(ticket)
    assert ticket.issue_id is None


async def test_soft_deleted_ticket_not_counted(db_session):
    """软删除工单不计入 Issue 影响数量。"""
    active = await add_ticket(db_session, "T-10", "活动工单")
    deleted = await add_ticket(db_session, "T-11", "删除工单")
    bind_result = await TicketIssueService.create_issue_and_bind(
        db_session,
        active.ticket_id,
        TicketIssueCreateAndBindModel(title="计数问题"),
        current_user(),
    )
    issue_id = bind_result.result["issue"]["issueId"]
    await TicketIssueService.bind_ticket_to_issue(
        db_session,
        deleted.ticket_id,
        TicketIssueBindModel(issueId=issue_id),
        current_user(),
    )
    deleted.del_flag = "2"
    await db_session.commit()

    count = await TicketIssueService.refresh_affected_ticket_count(db_session, issue_id, current_user())

    assert count == 1
