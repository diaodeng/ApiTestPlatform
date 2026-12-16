"""接单意图短事务与恢复范围测试，数据库仅使用本地内存 SQLite。"""

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_ack_write_dao import TicketServiceNowAckWriteDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    AckWriteCandidate,
)
from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    TicketServiceNowAckRecoveryService as Recovery,
)


@pytest.fixture
def db():
    """创建完全独立的内存工单表，禁止连接环境数据库。"""
    engine = create_engine("sqlite:///:memory:")
    Ticket.__table__.create(engine)
    with Session(engine) as session:
        session.add(
            Ticket(
                ticket_id=12,
                ticket_no="INC1",
                title="测试工单",
                extra_data={"service_now_pull": {"snapshotHash": "initial"}, "sla": {"remaining": "10"}},
            )
        )
        session.commit()
        yield session
    engine.dispose()


def config(**values):
    """构建接单测试配置，配置键由主配置服务统一归一化。"""
    return {
        "enabled": True,
        "dryRun": False,
        "assignTo": "a" * 32,
        "recoveryIntervalSeconds": 60,
        "recoveryMaxAttempts": 2,
        **values,
    }


def prepare(db, **values):
    """为已创建的内存工单保存首次接单意图。"""
    return Recovery.prepare_intent(
        db,
        candidate=AckWriteCandidate(12, "record", "INC1"),
        instance_url="https://sn.example",
        table="incident",
        ack_config=config(**values),
    )


def test_dry_run_and_disabled_do_not_save_intent(db):
    """演练与关闭配置不产生首次意图，之后启用也不扫历史空单。"""
    assert not prepare(db, dryRun=True)
    assert not prepare(db, enabled=False)
    assert (
        Recovery.list_candidates(
            db, instance_url="https://sn.example", table="incident", ack_config=config(), exclude_ids=[]
        )
        == []
    )


def test_intent_only_created_once_and_preserves_other_json(db):
    """首次意图持久化保留已有快照及 SLA JSON，并且不能再次初始化计数。"""
    assert prepare(db)
    assert not prepare(db)
    with Session(db.get_bind()) as verify:
        ticket = verify.get(Ticket, 12)
        assert ticket.extra_data["sla"] == {"remaining": "10"}
        assert ticket.extra_data["service_now_pull"]["snapshotHash"] == "initial"
        assert ticket.extra_data["service_now_pull"]["ackAttempts"] == 0
        assert ticket.extra_data["service_now_pull"]["ackState"] == "pending"


def test_recovery_filters_instance_table_excludes_new_and_enforces_attempt_budget(db):
    """只恢复当前实例和表的到期意图，且不重复领取本轮新单或耗尽预算的单。"""
    assert prepare(db)
    kwargs = {"instance_url": "https://sn.example", "table": "incident", "ack_config": config(), "exclude_ids": []}
    rows = Recovery.list_candidates(db, **kwargs)
    assert len(rows) == 1 and rows[0].recovery
    assert Recovery.list_candidates(db, **{**kwargs, "instance_url": "https://other.example"}) == []
    assert Recovery.list_candidates(db, **{**kwargs, "table": "sc_task"}) == []
    assert Recovery.list_candidates(db, **{**kwargs, "exclude_ids": [12]}) == []
    assert Recovery.list_candidates(db, **{**kwargs, "ack_config": config(dryRun=True)}) == []
    assert Recovery.list_candidates(db, **{**kwargs, "ack_config": config(recoveryEnabled=False)}) == []
    candidate = rows[0]
    assert Recovery.claim_attempt(
        db, candidate=candidate, instance_url=kwargs["instance_url"], table="incident", ack_config=config()
    ) == (True, "")
    assert Recovery.list_candidates(db, **kwargs) == []
    assert (
        Recovery.claim_attempt(
            db, candidate=candidate, instance_url=kwargs["instance_url"], table="incident", ack_config=config()
        )[1]
        == "recovery_not_due"
    )
    with patch.object(Recovery, "now", return_value="2999-01-01T00:00:00+00:00"):
        assert Recovery.claim_attempt(
            db, candidate=candidate, instance_url=kwargs["instance_url"], table="incident", ack_config=config()
        ) == (True, "")
        assert Recovery.list_candidates(db, **kwargs) == []
        assert (
            Recovery.claim_attempt(
                db, candidate=candidate, instance_url=kwargs["instance_url"], table="incident", ack_config=config()
            )[1]
            == "recovery_attempts_exhausted"
        )


def test_outcome_reloads_latest_json_preserving_concurrent_updates(db):
    """结果保存重新读取最新行，只改 ack 域，保留另一路刚更新的 JSON。"""
    assert prepare(db)
    with Session(db.get_bind()) as other:
        row = other.get(Ticket, 12)
        extra = dict(row.extra_data)
        extra["sla"] = {"remaining": "0"}
        extra["external_field_mapping"] = {"customerExternalStatus": "Resolved"}
        extra["service_now_pull"] = {**extra["service_now_pull"], "snapshotHash": "new"}
        row.extra_data = extra
        other.commit()
    Recovery.save_outcome(
        db, candidate=AckWriteCandidate(12, "record", "INC1"), state="written", reason="", target_sys_id="a" * 32
    )
    with Session(db.get_bind()) as verify:
        row = verify.get(Ticket, 12)
        assert row.extra_data["sla"]["remaining"] == "0"
        assert row.extra_data["external_field_mapping"]["customerExternalStatus"] == "Resolved"
        assert row.extra_data["service_now_pull"]["snapshotHash"] == "new"
        assert row.extra_data["service_now_pull"]["ackState"] == "written"


def test_target_change_stops_existing_intent(db):
    """配置目标发生改变后旧意图不能擅自转派给新账号。"""
    assert prepare(db)
    claimed, reason = Recovery.claim_attempt(
        db,
        candidate=AckWriteCandidate(12, "record", "INC1"),
        instance_url="https://sn.example",
        table="incident",
        ack_config=config(assignTo="b" * 32),
    )
    assert not claimed and reason == "target_config_changed"


def test_dao_has_bounded_limit_and_requires_versioned_pending(db):
    """DAO 不返回历史无意图工单，limit 在数据库查询层应用。"""
    assert (
        TicketServiceNowAckWriteDao.list_recovery_candidates(
            db,
            instance_url="https://sn.example",
            table="incident",
            due_at=Recovery.now(),
            max_attempts=2,
            exclude_ids=[],
            limit=1,
        )
        == []
    )
    assert prepare(db)
    assert (
        len(
            TicketServiceNowAckWriteDao.list_recovery_candidates(
                db,
                instance_url="https://sn.example",
                table="incident",
                due_at=Recovery.now(),
                max_attempts=2,
                exclude_ids=[],
                limit=1,
            )
        )
        == 1
    )
