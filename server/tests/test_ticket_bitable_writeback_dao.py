"""多维表格留痕 DAO 的轻量 SQLite 持久化测试。"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_bitable_writeback_dao import TicketBitableWritebackDao
from modules.ticket.entity.do.ticket_do import Ticket


def _session_with_ticket():
    """创建只包含工单表的内存 SQLite 会话。"""
    engine = create_engine("sqlite:///:memory:")
    Ticket.__table__.create(engine)
    session = Session(engine)
    ticket = Ticket(
        ticket_id=918273645,
        ticket_no="INC000001",
        title="SQLite DAO test",
        extra_data={
            "other_domain": {"keep": True},
            "snow_bitable_writeback": {"recordId": "rec_old", "recordUrl": "https://old"},
        },
    )
    session.add(ticket)
    session.commit()
    return engine, session, ticket


def test_save_state_merges_latest_json_and_preserves_other_domains():
    """并发先提交的新域和回写域其他键都保留，只覆盖本次状态。"""
    engine, session_a, ticket = _session_with_ticket()
    session_b = Session(engine)
    latest = session_b.get(Ticket, ticket.ticket_id)
    latest.extra_data = {
        "other_domain": {"keep": True, "new": 7},
        "snow_bitable_writeback": {"recordId": "rec_old", "recordUrl": "https://new", "feishuLinkReplied": True},
    }
    session_b.commit()

    saved = TicketBitableWritebackDao.save_state(
        session_a,
        ticket_id=ticket.ticket_id,
        expected_ticket_no="INC000001",
        state={"recordId": "rec_confirmed", "updated": True},
    )

    assert saved.extra_data == {
        "other_domain": {"keep": True, "new": 7},
        "snow_bitable_writeback": {
            "recordId": "rec_confirmed",
            "recordUrl": "https://new",
            "feishuLinkReplied": True,
            "updated": True,
        },
    }
    session_a.close()
    session_b.close()
    engine.dispose()


def test_save_state_rejects_changed_ticket_number_without_mutating_json():
    """ticketNo 在定位后变化时不把旧记录 ID 写到新编号工单。"""
    engine, session, ticket = _session_with_ticket()
    ticket.ticket_no = "INC000002"
    session.commit()

    saved = TicketBitableWritebackDao.save_state(
        session,
        ticket_id=ticket.ticket_id,
        expected_ticket_no="INC000001",
        state={"recordId": "rec_wrong"},
    )

    assert saved is None
    persisted = session.get(Ticket, ticket.ticket_id)
    assert persisted.extra_data["snow_bitable_writeback"]["recordId"] == "rec_old"
    assert persisted.extra_data["other_domain"] == {"keep": True}
    session.close()
    engine.dispose()


def test_save_state_rolls_back_commit_error():
    """提交失败时 DAO 回滚短事务并向服务层报告错误。"""
    engine, session, ticket = _session_with_ticket()
    original_commit = session.commit

    def fail_commit():
        raise RuntimeError("commit failed")

    session.commit = fail_commit
    try:
        try:
            TicketBitableWritebackDao.save_state(
                session,
                ticket_id=ticket.ticket_id,
                expected_ticket_no="INC000001",
                state={"updated": True},
            )
        except RuntimeError as exc:
            assert str(exc) == "commit failed"
        else:
            raise AssertionError("commit failure must propagate")
        session.commit = original_commit
        persisted = session.get(Ticket, ticket.ticket_id)
        assert "updated" not in persisted.extra_data["snow_bitable_writeback"]
    finally:
        session.close()
        engine.dispose()
