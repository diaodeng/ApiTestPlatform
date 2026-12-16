"""工单人工编辑 payload 的字段存在性契约。"""

from modules.ticket.entity.vo.ticket_vo import TicketUpdateModel
from modules.ticket.service.core.ticket_service import _dump_ticket_update_fields


def test_title_only_update_does_not_include_status_or_assignees():
    """只改标题时，不应把模型默认 status=pending 或空人员槽位写回。"""
    data = _dump_ticket_update_fields(TicketUpdateModel(ticket_id=11, title="新标题"))

    assert data == {"ticket_id": 11, "title": "新标题"}
    assert "status" not in data
    assert "current_assignee_id" not in data
    assert "current_assignee_name" not in data
    assert "first_line_assignee_id" not in data
    assert "internal_owner_id" not in data


def test_explicit_status_update_is_preserved():
    """请求明确携带状态时，保留该状态交由既有更新/指标流程处理。"""
    data = _dump_ticket_update_fields(TicketUpdateModel(ticket_id=11, status="processing"))

    assert data["status"] == "processing"
    assert "title" not in data


def test_explicit_assignee_clear_clears_id_and_name_pair():
    """显式清空人员 ID 时同时清空显示名，避免旧名称残留。"""
    data = _dump_ticket_update_fields(
        TicketUpdateModel(ticket_id=11, current_assignee_id=None, current_assignee_name=None)
    )

    assert data["current_assignee_id"] is None
    assert data["current_assignee_name"] == ""
    assert "first_line_assignee_id" not in data
    assert "internal_owner_id" not in data
