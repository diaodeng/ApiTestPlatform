"""
工单人员池负载均衡（ticketAssignments 槽位池形态）测试。

覆盖：槽位池配置归一化（成员去重/阈值夹取/兜底人）、选人算法分层随机
（low 层优先/high 层次之/全剩余兜底/cap 剔除/兜底人接管）、DAO 计数口径
（客户工单状态清单/空成员/未出现计 0）、规则保留判定（池空规则剔除）、
resolve_ticket_assignment_person 池分支接线（输出结构与静态形态一致）。
"""

from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config.database import Base
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_assignment_identity_service import TicketAssignmentIdentityService
from modules.ticket.service.sync.ticket_assignment_pool_service import TicketAssignmentPoolService
from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


def _pool(**overrides) -> dict:
    """构造归一化后的池配置（默认三成员 + 阈值 3/10 + 无 cap）。"""
    pool = TicketSyncConfigService._normalize_assignment_person_pool({
        "mode": "pool",
        "members": [1, 2, 3],
        "lowThreshold": 3,
        "highThreshold": 10,
        "cap": 0,
    })
    pool.update(overrides)
    return pool


def _person(user_id: int) -> dict:
    """构造选人结果替身（_load_user 的返回结构）。"""
    return {"userId": user_id, "name": f"user{user_id}", "email": f"u{user_id}@x.com", "source": "pool_least_pending"}


@pytest.fixture()
def sqlite_session():
    """内存 SQLite 会话（真实 ORM 建表，保证计数口径真实）。"""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[Ticket.__table__])
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    yield session
    session.close()


def _make_ticket(session, first_line_id, status, ticket_no, customer="New", *, current_id=None) -> Ticket:
    """独立设置一线人员与当前处理人，避免两个角色相同时掩盖统计错误。"""
    from datetime import datetime

    ticket = Ticket(
        ticket_no=ticket_no,
        title=f"工单{ticket_no}",
        status=status,
        extra_data={"external_field_mapping": {"customerExternalStatus": customer, "ticketStatus": "New"}},
        del_flag="0",
        first_line_assignee_id=first_line_id,
        first_line_assignee_name=f"user{first_line_id}" if first_line_id else "",
        current_assignee_id=current_id,
        current_assignee_name=f"user{current_id}" if current_id else "",
        create_time=datetime(2026, 12, 9, 10, 0, 0),
    )
    session.add(ticket)
    session.commit()
    return ticket


class TestPoolConfigNormalize:
    """池配置归一化测试。"""

    def test_defaults_and_member_dedup(self):
        """成员去重保序、纯数字写法兼容、非法值剔除。"""
        pool = TicketSyncConfigService._normalize_assignment_person_pool({
            "mode": "pool",
            "members": [{"userId": 5}, 3, 5, "x", 0, -1],
        })
        assert pool["members"] == [5, 3]
        assert pool["strategy"] == "least_pending"
        assert pool["lowThreshold"] == 0
        assert pool["cap"] == 0

    def test_thresholds_clamped(self):
        """阈值/上限负数归 0。"""
        pool = TicketSyncConfigService._normalize_assignment_person_pool({
            "lowThreshold": -2, "highThreshold": -1, "cap": -5,
        })
        assert pool["lowThreshold"] == 0
        assert pool["highThreshold"] == 0
        assert pool["cap"] == 0

    def test_strategy_invalid_fallback(self):
        """策略非法值回退 least_pending。"""
        pool = TicketSyncConfigService._normalize_assignment_person_pool({"strategy": "magic"})
        assert pool["strategy"] == "least_pending"

    def test_slot_shape_detection(self):
        """形态判定：mode=pool 才是池，静态槽位不受影响。"""
        assert TicketSyncConfigService._is_assignment_pool_slot({"mode": "pool"}) is True
        assert TicketSyncConfigService._is_assignment_pool_slot({"userId": 1}) is False
        assert TicketSyncConfigService._is_assignment_pool_slot(None) is False

    def test_rule_kept_only_when_pool_has_members(self):
        """规则保留判定：池形态成员为空的规则被剔除（防空规则消耗求值）。"""
        config = TicketSyncConfigService.normalize_ticket_assignments_config({
            "enabled": True,
            "rules": [
                {"name": "空池", "condition": "", "currentAssignee": {"mode": "pool", "members": []}},
                {"name": "有池", "condition": "", "currentAssignee": {"mode": "pool", "members": [1, 2]}},
            ],
        })
        names = [rule["name"] for rule in config["rules"]]
        assert names == ["有池"]
        assert config["rules"][0]["currentAssignee"]["members"] == [1, 2]

    def test_static_slot_unchanged(self):
        """静态槽位兼容：归一化输出不变（存量配置零影响）。"""
        config = TicketSyncConfigService.normalize_ticket_assignments_config({
            "enabled": True,
            "rules": [{"name": "静态", "condition": "", "currentAssignee": {"userId": 3, "email": "a@b.c"}}],
        })
        slot = config["rules"][0]["currentAssignee"]
        assert slot == {"userId": 3, "email": "a@b.c"}


class TestCountPendingByAssignees:
    """DAO 计数口径测试（真实 ORM）。"""

    def test_transfer_counts_only_first_line_member(self, sqlite_session):
        """转交后仍计入一线，缺少一线 ID、只有姓名或一线不在池内均不回退到当前处理人。"""
        _make_ticket(sqlite_session, 1, "processing", "TRANSFER", current_id=2)
        _make_ticket(sqlite_session, None, "processing", "EMPTY", current_id=2)
        named = _make_ticket(sqlite_session, None, "processing", "NAME", current_id=2)
        named.first_line_assignee_name = "user1"
        _make_ticket(sqlite_session, 3, "processing", "OUTSIDE", current_id=2)
        assert TicketDao.count_pending_by_assignees(
            sqlite_session, assignee_ids=[1, 2], customer_statuses=["New"],
        ) == {1: 1}

    @pytest.mark.parametrize("source", ["snow_pull", "sg_pull"])
    def test_pull_and_replay_respect_first_line_cap_and_fill_empty(self, sqlite_session, source):
        """新单选人和模块覆盖重放共用一线上限，重放仅补空角色，不改已转交的人员。"""
        ticket = _make_ticket(sqlite_session, 1, "processing", "EXISTING", current_id=2)
        ticket.extra_data = {**ticket.extra_data, "external_sync": {"sourceSystem": source}}
        sqlite_session.commit()
        pool = _pool(members=[1, 2], cap=1, sharedSelection=True)
        rule = {"name": "共享池", "condition": "", "currentAssignee": pool, "firstLine": pool, "internalOwner": pool}
        config = TicketSyncConfigService.normalize_ticket_assignments_config({"enabled": True, "rules": [rule]})
        with patch.object(TicketAssignmentPoolService, "_load_user", side_effect=lambda db, uid: _person(uid)):
            decision = TicketAssignmentDecisionService.decide(
                sqlite_session, assignment_config=config, condition_fields={}, direct_pull=True,
            )
            assert {role: person["userId"] for role, person in decision.assignment["roles"].items()} == {
                "currentAssignee": 2, "firstLine": 2, "internalOwner": 2,
            }
            replay = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                sqlite_session, ticket, config={"ticketAssignments": config}, full_recompute=True,
            )
        assert replay["changedRoles"] == ["internalOwner"]
        sqlite_session.refresh(ticket)
        assert (ticket.current_assignee_id, ticket.first_line_assignee_id, ticket.internal_owner_id) == (2, 1, 2)

    def test_counts_by_assignee(self, sqlite_session):
        """内部状态与客户状态冲突时只看客户状态，缺失或转出时不能回退到原文。"""
        for index, customer in enumerate(["Closed", "Resolved", "transfered", "", None, " In PROGRESS "]):
            _make_ticket(sqlite_session, 1, "processing", f"INC{index}", customer)
        _make_ticket(sqlite_session, 2, "closed", "INC9", "Open")
        counts = TicketDao.count_pending_by_assignees(
            sqlite_session, assignee_ids=[1, 2, 3],
            customer_statuses=list(TicketAssignmentPoolService.DEFAULT_CUSTOMER_STATUSES)
        )
        assert counts == {1: 1, 2: 1}

    def test_custom_statuses(self, sqlite_session):
        """旧内部状态清单不占名额配置，显式客户状态清单覆盖默认值。"""
        _make_ticket(sqlite_session, 1, "closed", "INC1", "New")
        raw = {"mode": "pool", "members": [1], "cap": 1, "nonTerminalStatuses": ["processing"]}
        pool = TicketSyncConfigService._normalize_assignment_person_pool(raw)
        assert "customerStatuses" not in pool
        assert TicketAssignmentPoolService.pick_from_pool(sqlite_session, pool=pool) is None
        raw["customerStatuses"] = [" Assigned ", "", "Assigned"]
        pool = TicketSyncConfigService._normalize_assignment_person_pool(raw)
        assert pool["customerStatuses"] == ["Assigned"]
        with patch.object(TicketAssignmentPoolService, "_load_user", return_value=_person(1)):
            assert TicketAssignmentPoolService.pick_from_pool(sqlite_session, pool=pool) == _person(1)

    def test_deleted_and_empty_filtered(self, sqlite_session):
        """已删除单不计；成员列表为空返回空结果。"""
        _make_ticket(sqlite_session, 1, "pending", "INC1")
        ticket = sqlite_session.query(Ticket).filter_by(ticket_no="INC1").one()
        ticket.del_flag = "1"
        sqlite_session.commit()
        assert TicketDao.count_pending_by_assignees(sqlite_session, assignee_ids=[1], customer_statuses=["New"]) == {}
        assert TicketDao.count_pending_by_assignees(sqlite_session, assignee_ids=[], customer_statuses=["New"]) == {}


class TestPickFromPool:
    """选人算法测试（patch 计数与人员加载）。"""

    def _patch_user_loader(self, user_id):
        """patch _load_user 返回替身人员。"""
        return patch.object(
            TicketAssignmentPoolService, "_load_user",
            side_effect=lambda db, uid: _person(uid),
        )

    def test_low_tier_first(self):
        """分层：低于低阈值的人优先。"""
        pool = _pool(lowThreshold=3, highThreshold=10)
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 1, 2: 5, 3: 15},
        ), self._patch_user_loader(1):
            for _ in range(5):
                person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
                # 只有成员 1 在 low 层（1<3），随机必中 1
                assert person["userId"] == 1

    def test_high_tier_when_low_empty(self):
        """分层：low 层空时看 high 层。"""
        pool = _pool(lowThreshold=3, highThreshold=10)
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 5, 2: 8, 3: 15},
        ), self._patch_user_loader(2):
            for _ in range(5):
                person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
                # 成员 1、2 在 high 层（5/8<10），15 排除
                assert person["userId"] in (1, 2)

    def test_all_remaining_when_tiers_full(self):
        """分层全满时全剩余随机（15 也在内）。"""
        pool = _pool(lowThreshold=3, highThreshold=10)
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 5, 2: 12, 3: 15},
        ), self._patch_user_loader(1):
            for _ in range(5):
                person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
                assert person["userId"] in (1, 2, 3)

    def test_cap_excludes_then_fallback(self):
        """cap：达上限者剔除；全员达上限走兜底人。"""
        pool = _pool(cap=3, fallback={"userId": 9, "email": ""})
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 3, 2: 3, 3: 3},
        ), patch.object(
            TicketAssignmentIdentityService, "resolve_person",
            return_value=_person(9),
        ):
            person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
            # 全员 count>=cap=3，走兜底人 9
            assert person["userId"] == 9

    def test_cap_partial_exclusion(self):
        """cap：部分达上限时剩余者按层随机。"""
        pool = _pool(lowThreshold=3, cap=3)
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 3, 2: 1, 3: 2},
        ), self._patch_user_loader(2):
            for _ in range(5):
                person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
                # 成员 1 达 cap 剔除；2、3 剩余且都在 low 层（1/2<3）
                assert person["userId"] in (2, 3)

    def test_no_fallback_and_cap_full_returns_none(self):
        """cap 剔除光且未配兜底人返回 None（选人跳过，不抛错）。"""
        pool = _pool(cap=3, fallback={"userId": 0, "email": ""})
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 3, 2: 3, 3: 3},
        ):
            person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
        assert person is None

    def test_empty_pool_returns_none(self):
        """池成员为空且无兜底返回 None。"""
        pool = _pool(members=[], fallback={"userId": 0, "email": ""})
        person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
        assert person is None

    def test_missing_member_counts_as_zero(self):
        """未出现在统计结果中的成员按 0 负载参与（新成员即时空闲优先）。"""
        pool = _pool(lowThreshold=3)
        with patch.object(
            TicketDao, "count_pending_by_assignees",
            return_value={1: 5},
        ), self._patch_user_loader(2):
            for _ in range(5):
                person = TicketAssignmentPoolService.pick_from_pool(None, pool=pool)
                # 成员 2/3 统计缺失计 0，在 low 层
                assert person["userId"] in (2, 3)


class TestResolvePersonPoolBranch:
    """resolve_ticket_assignment_person 池分支接线测试。"""

    def test_pool_slot_delegates_to_pool_service(self):
        """池形态槽位委托池服务（输出结构与静态形态一致）。"""
        pool = {"mode": "pool", "members": [7], "lowThreshold": 3, "highThreshold": 10,
                "cap": 0, "nonTerminalStatuses": [], "fallback": {"userId": 0, "email": ""}}
        with patch.object(
            TicketDao, "count_pending_by_assignees", return_value={7: 0},
        ), patch.object(
            TicketAssignmentPoolService, "_load_user", return_value=_person(7),
        ):
            person = TicketAssignmentRuleService.resolve_ticket_assignment_person(None, pool)
        assert person == _person(7)

    def test_static_slot_unchanged_path(self):
        """静态槽位走原路径不受池分支影响（userId 优先语义不回归）。"""

        slot = {"userId": 0, "email": ""}
        # 空 userId + 空邮箱 → None（原口径）
        assert TicketAssignmentRuleService.resolve_ticket_assignment_person(None, slot) is None
