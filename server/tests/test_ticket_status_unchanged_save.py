"""
工单状态流转"状态一致仅保存其余字段"守卫测试。

覆盖 change_ticket_status 在目标状态与当前状态一致时的三种分支：
1. 表单字段有实际变化 → 成功落库并写 TICKET_UPDATED 事件；
2. 全部字段无变化（全为 None 或与库内一致）→ 返回失败"目标状态与当前状态一致"；
3. 细分问题类型确认的特殊留痕字段（verified_by/verified_at/source）随字段变化联动写入。
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.entity.vo.ticket_vo import TicketStatusChangeModel
from modules.ticket.service.core.ticket_service import TicketService


def _ticket() -> SimpleNamespace:
    """构造库内工单桩：状态为 processing，非状态字段均有基线值。"""
    return SimpleNamespace(
        status="processing",
        root_cause="旧根因",
        solution="旧方案",
        is_problem=True,
        root_cause_type="code",
        solution_type="fix",
        resolution_code="R1",
        resolution_name="结果一",
        problem_pattern_code="P1",
        problem_pattern_name="模式一",
        problem_pattern_verified=False,
        planned_fix_version_id=11,
        fixed_version_id=22,
        released_version_id=33,
    )


def _status_object(**overrides) -> TicketStatusChangeModel:
    """构造请求模型桩：默认全部传 None（即不修改任何字段）。"""
    payload = {
        "to_status": "processing",
        "comment": "备注",
    }
    payload.update(overrides)
    return TicketStatusChangeModel(**payload)


def _user() -> SimpleNamespace:
    """构造当前用户桩。"""
    return SimpleNamespace(user=SimpleNamespace(user_name="tester", user_id=1))


class TestChangeTicketStatusSameStatus:
    """目标状态与当前状态一致时的字段保存守卫测试。"""

    def test_changed_fields_saved_with_event(self):
        """有字段变化时成功落库并写 TICKET_UPDATED 留痕事件。"""
        ticket = _ticket()
        status_object = _status_object(root_cause="新根因", solution="新方案")
        calls = {}

        def fake_update(db, ticket_id, data):
            calls["update_data"] = data

        def fake_event(db, event):
            calls["event"] = event

        with patch.object(
            TicketService, "_save_status_unchanged_fields", TicketService._save_status_unchanged_fields
        ), \
            patch("modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync", side_effect=fake_update), \
            patch("modules.ticket.dao.ticket_dao.TicketDao.add_event_sync", side_effect=fake_event):
            result = TicketService._save_status_unchanged_fields(MagicMock(), ticket, 100, status_object, _user())

        assert result.is_success is True
        assert result.message == "修改成功"
        assert calls["update_data"]["root_cause"] == "新根因"
        assert calls["update_data"]["solution"] == "新方案"
        # 未传的字段不得写入 update_data
        assert "is_problem" not in calls["update_data"]
        assert calls["event"].event_type == "TICKET_UPDATED"
        assert sorted(calls["event"].event_data["changed_fields"]) == ["root_cause", "solution"]

    def test_no_change_rejected(self):
        """全为 None 或与库内值一致时不落库，返回失败口径。"""
        ticket = _ticket()
        status_object = _status_object(root_cause="旧根因", solution=None)
        with patch("modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync") as fake_update, \
            patch("modules.ticket.dao.ticket_dao.TicketDao.add_event_sync") as fake_event:
            result = TicketService._save_status_unchanged_fields(MagicMock(), ticket, 100, status_object, _user())

        assert result.is_success is False
        assert result.message == "目标状态与当前状态一致"
        fake_update.assert_not_called()
        fake_event.assert_not_called()

    def test_problem_pattern_verified_annotation(self):
        """细分问题类型确认时联动写入 verified_by/verified_at 与 manual 来源。"""
        ticket = _ticket()
        status_object = _status_object(problem_pattern_code="P2", problem_pattern_verified=True)
        calls = {}

        def fake_update(db, ticket_id, data):
            calls["update_data"] = data

        with patch("modules.ticket.dao.ticket_dao.TicketDao.update_ticket_sync", side_effect=fake_update), \
            patch("modules.ticket.dao.ticket_dao.TicketDao.add_event_sync"):
            result = TicketService._save_status_unchanged_fields(MagicMock(), ticket, 100, status_object, _user())

        assert result.is_success is True
        assert calls["update_data"]["problem_pattern_code"] == "P2"
        assert calls["update_data"]["problem_pattern_source"] == "manual"
        assert calls["update_data"]["problem_pattern_verified_by"] == "tester"
        assert calls["update_data"]["problem_pattern_verified_at"] is not None
