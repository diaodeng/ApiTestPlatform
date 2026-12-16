"""最终人员身份消费者回归：全程 mock 查询，不调用外部通知接口。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService as Mention
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService as Notify
from modules.ticket.util.ticket_assignment_identity_util import read_final_assignment_identity

ROLES = [
    ("assignee", "currentAssignee", "current_assignee"),
    ("first_line", "firstLine", "first_line_assignee"),
    ("internal_owner", "internalOwner", "internal_owner"),
]


def ticket_for(role_key="currentAssignee", column="current_assignee", **identity_overrides):
    """为当前内部人员构造最终身份，并放入不同邮箱的旧来源快照制造串人条件。"""
    ticket = SimpleNamespace(
        ticket_no="INC-TEST",
        reporter_name="报告人",
        current_assignee_id=None,
        current_assignee_name="",
        first_line_assignee_id=None,
        first_line_assignee_name="",
        internal_owner_id=None,
        internal_owner_name="",
    )
    setattr(ticket, f"{column}_id", 7)
    setattr(ticket, f"{column}_name", "当前人员")
    ticket.extra_data = {
        "assignment_identity": {
            role_key: {"userId": "7", "name": "当前人员", "email": "CURRENT@example.com", **identity_overrides}
        },
        "raw_payload": {
            "reporterEmail": "reporter@example.com",
            "currentAssigneeEmail": "old@example.com",
            "firstLineAssigneeEmail": "old@example.com",
            "internalOwnerEmail": "old@example.com",
            "fields": {"旧来源人员": [{"name": "当前人员", "email": "old@example.com"}]},
        },
        "external_field_mapping": {
            "currentAssigneeEmail": "old@example.com",
            "firstLineAssigneeEmail": "old@example.com",
            "internalOwnerEmail": "old@example.com",
        },
    }
    return ticket


def resolve_notify(ticket, role, asynchronous, db=None):
    """在统一测试入口运行同步或异步邮箱解析。"""
    kwargs = {"ticket": ticket, "person_role": role, "person_name": "当前人员"}
    if db is None:
        db = MagicMock()
    if asynchronous:
        return asyncio.run(Notify._resolve_ticket_person_email_async(db, **kwargs))
    return Notify._resolve_ticket_person_email(db, **kwargs)


@pytest.mark.parametrize("role,key,column", ROLES)
@pytest.mark.parametrize("asynchronous", [False, True])
def test_notify_prefers_matching_final_identity(role, key, column, asynchronous):
    """三角色两条链路必须使用一致的最终身份邮箱，优先于旧原始载荷。"""
    ticket = ticket_for(key, column)
    db = MagicMock()
    assert resolve_notify(ticket, role, asynchronous, db) == "current@example.com"
    assert db.mock_calls == []


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("overrides", [{"userId": 8}, {"name": "旧名称"}, {"email": ""}])
def test_notify_mismatch_or_missing_email_only_uses_current_id(asynchronous, overrides):
    """ID 或名称失配、邮箱为空时，按当前 ORM ID 查用户，禁止按旧姓名查找。"""
    ticket = ticket_for(**overrides)
    if asynchronous:
        lookup = AsyncMock(return_value=SimpleNamespace(email="by-id@example.com"))
        target, by_name = "_resolve_target_user_async", "_resolve_sys_user_by_name_async"
    else:
        lookup = MagicMock(return_value=SimpleNamespace(email="by-id@example.com"))
        target, by_name = "_resolve_target_user", "_resolve_sys_user_by_name"
    with patch.object(Notify, target, lookup), patch.object(Notify, by_name) as name_lookup:
        assert resolve_notify(ticket, "assignee", asynchronous) == "by-id@example.com"
    assert lookup.call_args.args[1:] == (7, None)
    name_lookup.assert_not_called()


@pytest.mark.parametrize("asynchronous", [False, True])
def test_notify_missing_identity_no_current_id_never_uses_external_email(asynchronous):
    """旧来源保留同名人员和邮箱时，没有内部身份也不得将来源人员认作内部人员。"""
    ticket = ticket_for()
    ticket.current_assignee_id = None
    ticket.extra_data.pop("assignment_identity")
    db = MagicMock()
    assert resolve_notify(ticket, "assignee", asynchronous, db) == ""
    assert db.mock_calls == []


@pytest.mark.parametrize("asynchronous", [False, True])
def test_first_line_and_reporter_are_independent(asynchronous):
    """报告人邮箱保留原始报告人语义，一线使用最终内部身份。"""
    ticket = ticket_for("firstLine", "first_line_assignee")
    assert resolve_notify(ticket, "reporter", asynchronous) == "reporter@example.com"
    assert resolve_notify(ticket, "first_line", asynchronous) == "current@example.com"
    ticket.extra_data["raw_payload"].pop("reporterEmail")
    ticket.extra_data["raw_payload"].pop("fields")
    # 报告人查不到邮箱时，不能借用 firstLineAssigneeEmail。
    target = "_resolve_sys_user_by_name_async" if asynchronous else "_resolve_sys_user_by_name"
    lookup = AsyncMock(return_value=None) if asynchronous else MagicMock(return_value=None)
    with patch.object(Notify, target, lookup):
        assert resolve_notify(ticket, "reporter", asynchronous) == ""


def test_pure_email_identity_and_stale_cleared_slot():
    """纯邮箱人以空 ID 和当前名称匹配，清空槽位后快照立即失效。"""
    ticket = ticket_for(userId=None)
    ticket.current_assignee_id = None
    assert read_final_assignment_identity(ticket, "assignee").email == "current@example.com"
    ticket.current_assignee_name = ""
    assert read_final_assignment_identity(ticket, "assignee").email == ""
    assert not read_final_assignment_identity(ticket, "assignee").snapshot_matches


def test_invalid_snapshot_user_id_does_not_match_empty_orm_id():
    """当前槽位无系统 ID 时，非法快照 ID 不能伪装成纯邮箱身份。"""
    ticket = ticket_for(userId="not-an-id")
    ticket.current_assignee_id = None
    identity = read_final_assignment_identity(ticket, "assignee")
    assert identity is not None
    assert identity.email == ""
    assert not identity.snapshot_matches


@pytest.mark.parametrize("asynchronous", [False, True])
def test_group_mentions_reporter_and_first_line_with_same_name(asynchronous):
    """同名报告人和一线人员可能有不同邮箱，必须分别解析再按 open_id 去重。"""
    ticket = ticket_for("firstLine", "first_line_assignee")
    ticket.reporter_name = ticket.first_line_assignee_name

    def result_for_email(**kwargs):
        """为两个不同邮箱返回不同 open_id，模拟同名的不同真实人员。"""
        return {"openId": kwargs["email"].split("@")[0], "name": "当前人员"}

    if asynchronous:
        lookup = AsyncMock(side_effect=result_for_email)
        with patch.object(Notify, "query_feishu_user_by_email_async", lookup):
            open_ids, details = asyncio.run(
                Notify._resolve_group_mention_open_ids_async(
                    MagicMock(), ticket=ticket, app_id="test", app_secret="test"
                )
            )
    else:
        with patch.object(Notify, "query_feishu_user_by_email", side_effect=result_for_email):
            open_ids, details = Notify._resolve_group_mention_open_ids(
                MagicMock(), ticket=ticket, app_id="test", app_secret="test"
            )
    assert set(open_ids) == {"reporter", "current"}
    assert {row["role"] for row in details} == {"reporter", "first_line"}


@pytest.mark.parametrize("role,key,column", ROLES)
@pytest.mark.parametrize("asynchronous", [False, True])
def test_mention_field_consumes_final_role_identity(role, key, column, asynchronous):
    """规则按内部人员字段圈人时使用同一最终身份，绝不按旧表格姓名匹配。"""
    ticket = ticket_for(key, column)
    targets = [{"type": "field", "value": [f"{column}_name"]}]
    db = MagicMock()
    kwargs = {
        "ticket": ticket,
        "targets": targets,
        "email_extractor": Notify._extract_email_from_value,
        "sys_user_by_name": MagicMock(side_effect=AssertionError("unexpected name lookup")),
    }
    if asynchronous:
        emails, names, _ = asyncio.run(Mention._resolve_targets_async(db, **kwargs))
    else:
        emails, names, _ = Mention._resolve_targets(db, feishu_resolver=None, **kwargs)
    assert emails == ["current@example.com"] and names == []
    assert db.mock_calls == []


@pytest.mark.parametrize("asynchronous", [False, True])
def test_mention_missing_email_only_queries_current_id(asynchronous):
    """规则内部人员缺邮箱时只补查当前 ID，不使用任何 raw/efm 人员快照。"""
    ticket = ticket_for(email="")
    kwargs = {
        "ticket": ticket,
        "targets": [{"type": "field", "value": ["current_assignee_name"]}],
        "email_extractor": Notify._extract_email_from_value,
        "sys_user_by_name": MagicMock(side_effect=AssertionError("unexpected name lookup")),
    }
    db = MagicMock()
    user = SimpleNamespace(email="current-id@example.com")
    if asynchronous:
        result = MagicMock()
        result.scalars.return_value.first.return_value = user
        db.execute = AsyncMock(return_value=result)
        emails, _, _ = asyncio.run(Mention._resolve_targets_async(db, **kwargs))
        assert db.execute.await_count == 1
        assert db.execute.call_args.args[0].compile().params["user_id_1"] == 7
    else:
        db.query.return_value.filter.return_value.first.return_value = user
        emails, _, _ = Mention._resolve_targets(db, feishu_resolver=None, **kwargs)
        condition = db.query.return_value.filter.call_args.args[0]
        assert condition.right.value == 7
    assert emails == ["current-id@example.com"]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_mention_empty_orm_slot_never_revives_old_efm_person(asynchronous):
    """显式清空内部角色后，旧快照不能复活该角色。"""
    ticket = ticket_for()
    ticket.current_assignee_id = None
    ticket.current_assignee_name = ""
    ticket.extra_data["external_field_mapping"]["current_assignee_name"] = "old@example.com"
    db = MagicMock()
    kwargs = {
        "ticket": ticket,
        "targets": [{"type": "field", "value": ["current_assignee_name"]}],
        "email_extractor": Notify._extract_email_from_value,
        "sys_user_by_name": MagicMock(),
    }
    if asynchronous:
        emails, names, _ = asyncio.run(Mention._resolve_targets_async(db, **kwargs))
    else:
        emails, names, _ = Mention._resolve_targets(db, feishu_resolver=None, **kwargs)
    assert emails == [] and names == []
    assert db.mock_calls == []
