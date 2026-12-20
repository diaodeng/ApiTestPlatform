"""主同步入口的内部状态策略和快照保护。"""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService


class _EmptyQuery:
    """提供最小查询链，避免 payload 级测试依赖真实数据库。"""

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return None


def _build_full_sync_object(status: str = "processing", ticket_status_text: str = "In Progress"):
    """构造可直接喂给 build_upsert_payload 的完整同步入参桩。"""
    return SimpleNamespace(
        source=SimpleNamespace(system="snow_pull", record_id="SN-1", record_url="", pushed_at=None),
        extra_data={"external_field_mapping": {"ticketStatus": ticket_status_text}},
        raw_payload={"ticketStatus": ticket_status_text},
        ticket_no="INC0001",
        ticket_url=None,
        title="SN 工单标题",
        description="SN 工单描述",
        customer_priority="P3",
        internal_priority="P2",
        severity="",
        reporter_id=None,
        reporter_name="SN 报告人",
        current_assignee_id=None,
        current_assignee_name="",
        first_line_assignee_id=None,
        first_line_assignee_name="",
        internal_owner_id=None,
        internal_owner_name="",
        status=status,
        submit_time=None,
        affected_version_id=None,
        planned_fix_version_id=None,
        fixed_version_id=None,
        released_version_id=None,
        processed_at=None,
        released_at=None,
        verified_at=None,
        root_cause=None,
        solution=None,
        tags=None,
        project_id=None,
        project_name="ServiceNow",
        merchant_name="",
        module_id=None,
        module_name="",
        version_key="",
        detected_version_key="",
        log_pull_config={},
        create_time=None,
    )


def _existing_snow_ticket(status: str = "wait_verify", ticket_status_text: str = "In Progress"):
    """构造 snow_pull 来源、带 external_field_mapping 快照的存量工单桩。"""
    return SimpleNamespace(
        ticket_id=1001,
        ticket_no="INC0001",
        status=status,
        title="旧标题",
        description="旧描述",
        customer_priority="P3",
        internal_priority="P2",
        severity="",
        reporter_id=None,
        reporter_name="SN 报告人",
        current_assignee_id=None,
        current_assignee_name="",
        first_line_assignee_id=None,
        first_line_assignee_name="",
        internal_owner_id=None,
        internal_owner_name="",
        issue_type_id=None,
        issue_type_name="",
        project_id=None,
        merchant_name="",
        module_id=None,
        module_code="",
        module_name="",
        is_problem=None,
        root_cause_type="",
        solution_type="",
        resolution_code="",
        resolution_name="",
        problem_pattern_code="",
        problem_pattern_name="",
        problem_pattern_confidence=None,
        problem_pattern_source="",
        problem_pattern_verified=None,
        root_cause=None,
        solution=None,
        tags=None,
        ticket_url=None,
        submit_time=None,
        affected_version_id=None,
        planned_fix_version_id=None,
        fixed_version_id=None,
        released_version_id=None,
        processed_at=None,
        released_at=None,
        verified_at=None,
        create_time=datetime(2026, 12, 1),
        classification_source="",
        extra_data={"external_field_mapping": {"ticketStatus": ticket_status_text}},
    )


class TestPayloadLevelGuard:
    """payload 级守卫回归：拦截时状态保留、其他字段照常更新、审计写入 external_sync.statusGuard。"""

    def _build_payload(self, *, ticket, sync_object, sync_scene="snow_pull", detected=None):
        current_user = CurrentUserModel.model_validate(
            {"permissions": [], "roles": [], "user": {"userId": 0, "userName": "system", "nickName": "system"}}
        )
        detected = detected or {"status": "processing", "assigneeName": "新处理人"}
        with patch(
            "modules.ticket.service.sync.ticket_sync_automation_service.TicketSyncAutomationService.detect_fields",
            return_value=detected,
        ):
            payload, meta, _revision = TicketSyncPayloadService.build_upsert_payload(
                db=SimpleNamespace(query=lambda *_args, **_kwargs: _EmptyQuery()),
                ticket=ticket,
                sync_object=sync_object,
                detected=detected,
                current_user=current_user,
                sync_scene=sync_scene,
            )
        return payload, meta

    def test_status_kept_but_other_fields_updated(self):
        """SN 状态文本未变化：状态保留库内值，其他字段（如处理人）照常更新。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="processing", ticket_status_text="In Progress")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object)
        # 状态保留库内值，未被 SN 映射值 processing 覆写
        assert payload["status"] == "wait_verify"
        # 其他字段照常更新
        assert payload["current_assignee_name"] == ""
        # 审计写入 external_sync.statusGuard 且标记拦截
        assert meta["statusGuard"]["kept"] is True
        assert meta["statusGuard"]["reason"] == "preserve"

    def test_status_preserved_when_text_changed(self):
        """外部关闭不改等待验证。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="resolved", ticket_status_text="Closed")
        payload, meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            detected={"status": "resolved"},
        )
        assert payload["status"] == "wait_verify"
        assert meta["statusGuard"]["kept"] is True

    def test_other_scene_unaffected(self):
        """external_sync 场景即使文本未变化也不拦截（守卫只作用于 snow_pull）。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="processing", ticket_status_text="In Progress")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object, sync_scene="external_sync")
        assert payload["status"] == "processing"
        assert "statusGuard" not in meta

    def test_sync_preserves_ack_sla_and_does_not_reuse_old_scope(self):
        """下一轮快照不得抹 ACK/SLA，旧范围与指派值不得充当本轮已知事实。"""
        ticket = _existing_snow_ticket()
        ticket.extra_data.update({
            "service_now_pull": {"snapshotHash": "old", "ackWriteStatus": "success", "ackWriteAttempts": 2},
            "external_field_mapping": {
                "snowTable": "incident", "ticketStatus": "In Progress",
                "externalGroupInScope": False, "externalAssignedTo": "",
                "customerExternalStatus": "transfered", "resolutionBusinessTimeLeft": None,
                "resolutionSlaDueAt": "2026-12-20 09:00:00", "resolutionSlaRemainingSeconds": 0,
                "slaDueAt": "2026-12-20T09:00:00+00:00", "slaRemainingSeconds": 0,
                "resolutionSlaFetchedAt": "recent",
            },
            "statusEvent": {"active": True, "fingerprint": "event-1"},
        })
        incoming = _build_full_sync_object()
        incoming.extra_data = {
            "service_now_pull": {"snapshotHash": "new", "recordId": "SN-1", "ackWriteStatus": "pending"},
            "external_field_mapping": {"snowTable": "incident", "ticketStatus": "In Progress"},
        }
        payload, _meta = self._build_payload(
            ticket=ticket, sync_object=incoming,
            detected={"status": "processing", "statusEventObserved": False},
        )
        extra = payload["extra_data"]
        assert extra["service_now_pull"]["snapshotHash"] == "new"
        assert extra["service_now_pull"]["ackWriteStatus"] == "success"
        assert extra["service_now_pull"]["ackWriteAttempts"] == 2
        mapping = extra["external_field_mapping"]
        assert mapping["resolutionBusinessTimeLeft"] is None
        assert mapping["resolutionSlaFetchedAt"] == "recent"
        assert mapping["resolutionSlaDueAt"] == "2026-12-20 09:00:00"
        assert mapping["resolutionSlaRemainingSeconds"] == mapping["slaRemainingSeconds"] == 0
        assert mapping["slaDueAt"] == "2026-12-20T09:00:00+00:00"
        assert mapping["customerExternalStatus"] == "transfered"
        assert "externalGroupInScope" not in mapping
        assert "externalAssignedTo" not in mapping
        assert "statusEvent" not in extra
