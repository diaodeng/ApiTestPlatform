"""人工编辑人员接管（人员所有权守卫）辅助函数测试。

覆盖：_collect_manual_person_changes 变更识别（ID 变更/重复保存/显式清空/仅姓名）、
_apply_manual_person_ownership 接管行为（清规则留痕/重建身份快照/邮箱沿用/无变化不动）。
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.core.ticket_service import (
    _apply_manual_person_ownership,
    _collect_manual_person_changes,
)


def _ticket(**overrides) -> SimpleNamespace:
    """库内存量工单桩：含规则留痕与三槽位现值。"""
    fields = {
        "current_assignee_id": 3,
        "current_assignee_name": "规则人",
        "first_line_assignee_id": None,
        "first_line_assignee_name": "",
        "internal_owner_id": None,
        "internal_owner_name": "",
        "extra_data": {
            "assignment_rule_mark": {"rule": "规则A", "semanticKey": "hash1"},
            "assignment_identity": {
                "currentAssignee": {"userId": 3, "name": "规则人", "email": "rule@x.com"},
                "internalOwner": {"userId": 9, "name": "内部负责人", "email": "owner@x.com"},
            },
        },
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


class TestCollectManualPersonChanges:
    """变更识别测试。"""

    def test_id_change_detected(self):
        """ID 变化识别为接管（仅传 ID 时名称沿用库内现值；真实链路 dump 后成对携带）。"""
        changed = _collect_manual_person_changes(_ticket(), {"current_assignee_id": 5})
        assert list(changed) == ["current_assignee"]
        assert changed["current_assignee"] == (5, "规则人")

    def test_same_person_not_changed(self):
        """重复保存同一人不接管（保护池粘性不被误清）。"""
        assert _collect_manual_person_changes(_ticket(), {"current_assignee_id": 3}) == {}

    def test_explicit_clear_detected(self):
        """显式清空（null）识别为变更（名称未携带沿用现值，真实链路 dump 会补空名）。"""
        changed = _collect_manual_person_changes(_ticket(), {"current_assignee_id": None})
        assert changed["current_assignee"] == (None, "规则人")

    def test_name_only_change_detected(self):
        """仅传姓名（外部人写法）识别为变更。"""
        changed = _collect_manual_person_changes(_ticket(), {"first_line_assignee_name": "外部人"})
        assert changed["first_line_assignee"] == (None, "外部人")

    def test_absent_fields_ignored(self):
        """未携带人员字段不参与变更判定。"""
        assert _collect_manual_person_changes(_ticket(), {"title": "新标题"}) == {}


class TestApplyManualPersonOwnership:
    """接管行为测试。"""

    def test_clears_mark_and_rebuilds_identity(self):
        """接管清规则留痕并按新人重建身份快照，未变更槽位身份保留。"""
        ticket = _ticket()
        extra_data = dict(ticket.extra_data)

        def _fake_user(_db, user_id):
            return SimpleNamespace(user_id=user_id, user_name="u5", nick_name="新人五", email="new5@x.com")

        with patch("modules.ticket.dao.ticket_dao.TicketDao.get_user_by_id_sync", side_effect=_fake_user):
            applied = _apply_manual_person_ownership(
                ticket, {"current_assignee_id": 5, "current_assignee_name": "新人五"}, MagicMock(), extra_data
            )
        assert applied is True
        assert "assignment_rule_mark" not in extra_data
        assert extra_data["assignment_identity"]["currentAssignee"] == {
            "userId": 5, "name": "新人五", "email": "new5@x.com",
        }
        # 未变更槽位身份保留
        assert extra_data["assignment_identity"]["internalOwner"]["userId"] == 9

    def test_no_change_keeps_mark(self):
        """值无变化不接管：留痕保留（池粘性不受影响）。"""
        ticket = _ticket()
        extra_data = dict(ticket.extra_data)
        applied = _apply_manual_person_ownership(ticket, {"current_assignee_id": 3}, MagicMock(), extra_data)
        assert applied is False
        assert extra_data["assignment_rule_mark"]["rule"] == "规则A"

    def test_external_name_same_keeps_old_email(self):
        """ID 清空但姓名未变（id→外部人写法转换）：沿用旧身份邮箱。"""
        ticket = _ticket()
        extra_data = dict(ticket.extra_data)
        applied = _apply_manual_person_ownership(
            ticket, {"current_assignee_id": None, "current_assignee_name": "规则人"}, MagicMock(), extra_data
        )
        assert applied is True
        identity = extra_data["assignment_identity"]["currentAssignee"]
        assert identity == {"userId": None, "name": "规则人", "email": "rule@x.com"}

    def test_external_name_changed_drops_email(self):
        """纯外部人换名：旧邮箱不再可信，置空。"""
        ticket = _ticket()
        extra_data = dict(ticket.extra_data)
        applied = _apply_manual_person_ownership(
            ticket, {"first_line_assignee_name": "新外部人"}, MagicMock(), extra_data
        )
        assert applied is True
        identity = extra_data["assignment_identity"]["firstLine"]
        assert identity == {"userId": None, "name": "新外部人", "email": ""}
