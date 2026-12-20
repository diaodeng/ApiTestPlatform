"""SN 状态文本变更守卫（TicketSyncStatusGuardService）单元测试。

覆盖：主链路判定（snow_pull 拦截/放行/首次/其他场景）、对账链路判定（lastSnState 沉淀比较）、
审计补丁构造、payload 级拦截回归（状态保留 + 其他字段照常更新 + 审计落 extra_sync）。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService
from modules.ticket.service.sync.ticket_sync_status_guard_service import (
    StatusGuardDecision,
    TicketSyncStatusGuardService,
)


def _ticket_with_mapping(status: str = "processing", ticket_status_text: str = "In Progress"):
    """构造带 external_field_mapping 快照的存量工单桩。"""
    return SimpleNamespace(
        status=status,
        extra_data={"external_field_mapping": {"ticketStatus": ticket_status_text}},
    )


def _sync_object_with_mapping(ticket_status_text: str = "In Progress", ticket_no: str = "INC0001"):
    """构造携带 SN 状态文本的同步入参桩。"""
    return SimpleNamespace(
        ticket_no=ticket_no,
        extra_data={"external_field_mapping": {"ticketStatus": ticket_status_text}},
    )


class TestMainFlowGuard:
    """主同步链路守卫判定测试。"""

    def test_keeps_internal_when_text_unchanged(self):
        """SN 状态文本与上次一致 → 拦截，保留内部状态。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=_ticket_with_mapping(ticket_status_text="In Progress"),
            sync_object=_sync_object_with_mapping(ticket_status_text="In Progress"),
            incoming_mapped_status="processing",
            sync_scene="snow_pull",
        )
        assert isinstance(decision, StatusGuardDecision)
        assert decision.keep_internal is True
        assert decision.reason == "snow_status_text_unchanged"
        assert decision.audit["kept"] is True
        assert decision.audit["previousStatusText"] == "In Progress"
        assert decision.audit["incomingStatusText"] == "In Progress"
        assert decision.audit["internalStatus"] == "processing"

    def test_allows_when_text_changed(self):
        """SN 状态文本变化（如 Closed）→ 放行，映射结果正常覆盖。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=_ticket_with_mapping(ticket_status_text="In Progress"),
            sync_object=_sync_object_with_mapping(ticket_status_text="Closed"),
            incoming_mapped_status="resolved",
            sync_scene="snow_pull",
        )
        assert decision.keep_internal is False
        assert decision.audit["kept"] is False

    def test_allows_first_sync_without_previous_text(self):
        """首次同步（存量无 ticketStatus 快照，如老数据）→ 保守放行维持现状。"""
        existing = SimpleNamespace(status="pending", extra_data={"external_field_mapping": {}})
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=existing,
            sync_object=_sync_object_with_mapping(ticket_status_text="In Progress"),
            incoming_mapped_status="processing",
            sync_scene="snow_pull",
        )
        assert decision.keep_internal is False

    def test_allows_new_ticket(self):
        """新建工单（无存量实体）→ 放行。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=None,
            sync_object=_sync_object_with_mapping(ticket_status_text="In Progress"),
            incoming_mapped_status="pending",
            sync_scene="snow_pull",
        )
        assert decision.keep_internal is False

    def test_ignores_non_snow_scene(self):
        """非 snow_pull 场景（external_sync/bitable_pull/remote_pull）不受守卫影响。"""
        for scene in ("external_sync", "bitable_pull", "remote_pull"):
            decision = TicketSyncStatusGuardService.evaluate_main_flow(
                ticket=_ticket_with_mapping(ticket_status_text="In Progress"),
                sync_object=_sync_object_with_mapping(ticket_status_text="In Progress"),
                incoming_mapped_status="processing",
                sync_scene=scene,
            )
            assert decision.keep_internal is False
            assert decision.audit.get("scope") == scene

    def test_incoming_text_empty_allows(self):
        """本次未携带状态文本（配置移除 state 映射等）→ 放行。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=_ticket_with_mapping(ticket_status_text="In Progress"),
            sync_object=_sync_object_with_mapping(ticket_status_text=""),
            incoming_mapped_status="processing",
            sync_scene="snow_pull",
        )
        assert decision.keep_internal is False


class TestReconcileFlowGuard:
    """对账链路 legacy 终态回刷守卫测试。"""

    def test_keeps_internal_when_state_unchanged(self):
        """上次对账已沉淀相同 state（snowReconcile.lastSnState）→ 拦截复写。"""
        existing = SimpleNamespace(
            status="wait_verify",
            extra_data={"snowReconcile": {"lastSnState": "Closed"}},
        )
        keep, reason, previous = TicketSyncStatusGuardService.evaluate_reconcile_flow(
            ticket=existing,
            sn_state_text="Closed",
        )
        assert keep is True
        assert reason == "snow_status_text_unchanged"
        assert previous == "Closed"

    def test_allows_when_state_changed(self):
        """SN state 变化（如 Canceled）→ 放行回刷。"""
        existing = SimpleNamespace(
            status="wait_verify",
            extra_data={"snowReconcile": {"lastSnState": "Closed"}},
        )
        keep, _, previous = TicketSyncStatusGuardService.evaluate_reconcile_flow(
            ticket=existing,
            sn_state_text="Canceled",
        )
        assert keep is False
        assert previous == "Closed"

    def test_allows_first_reconcile(self):
        """首次对账（无 lastSnState 沉淀）→ 放行。"""
        existing = SimpleNamespace(status="processing", extra_data={})
        keep, _, _ = TicketSyncStatusGuardService.evaluate_reconcile_flow(
            ticket=existing,
            sn_state_text="Closed",
        )
        assert keep is False

    def test_allows_missing_ticket(self):
        """查不到存量实体（防御分支）→ 放行。"""
        keep, _, _ = TicketSyncStatusGuardService.evaluate_reconcile_flow(
            ticket=None,
            sn_state_text="Closed",
        )
        assert keep is False


class TestReconcileAuditPatch:
    """对账审计补丁测试。"""

    def test_patch_appends_last_state_and_kept_flag(self):
        base = {"fromStatus": "processing", "toStatus": "resolved"}
        patched = TicketSyncStatusGuardService.build_reconcile_audit_patch(
            base_audit=base,
            sn_state_text="Closed",
            kept_internal=False,
        )
        assert patched["lastSnState"] == "Closed"
        assert patched["statusGuardKept"] is False
        assert patched["fromStatus"] == "processing"

    def test_patch_keeps_state_even_when_kept(self):
        """拦截时同样沉淀 state 文本，保证口径连续。"""
        patched = TicketSyncStatusGuardService.build_reconcile_audit_patch(
            base_audit={},
            sn_state_text="Closed",
            kept_internal=True,
        )
        assert patched["lastSnState"] == "Closed"
        assert patched["statusGuardKept"] is True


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
        assert meta["statusGuard"]["reason"] == "snow_status_text_unchanged"

    def test_status_overwritten_when_text_changed(self):
        """SN 状态文本变化（Closed）：映射结果正常覆写，不拦截。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="resolved", ticket_status_text="Closed")
        payload, meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            detected={"status": "resolved"},
        )
        assert payload["status"] == "resolved"
        assert meta["statusGuard"]["kept"] is False

    def test_other_scene_unaffected(self):
        """external_sync 场景即使文本未变化也不拦截（守卫只作用于 snow_pull）。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="processing", ticket_status_text="In Progress")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object, sync_scene="external_sync")
        assert payload["status"] == "processing"
        assert meta["statusGuard"]["kept"] is False

    def test_new_status_event_overrides_unchanged_text_guard_before_metrics(self):
        """新进入事件覆盖旧文本守卫，并把最终状态交给指标服务。"""
        ticket = _existing_snow_ticket(status="wait_verify")
        sync_object = _build_full_sync_object(status="processing", ticket_status_text="In Progress")
        with patch(
            "modules.ticket.service.sync.ticket_sync_payload_service."
            "TicketProcessingMetricService.apply_status_time_fields"
        ) as metric:
            payload, _meta = self._build_payload(
                ticket=ticket,
                sync_object=sync_object,
                detected={
                    "status": "processing",
                    "statusEvent": {"fingerprint": "event-1", "status": "handle_one", "mode": "on_enter"},
                    "statusEventObserved": True,
                },
            )
        assert payload["status"] == "handle_one"
        assert payload["extra_data"]["statusEvent"]["active"] is True
        assert metric.call_args.kwargs["to_status"] == "handle_one"

    def test_continuous_event_keeps_internal_status_and_unknown_scope_keeps_active(self):
        """连续观察不重置状态，范围未知时也不清除上一轮事件活动态。"""
        ticket = _existing_snow_ticket(status="processing")
        ticket.extra_data["statusEvent"] = {"active": True, "fingerprint": "event-1"}
        sync_object = _build_full_sync_object(status="pending", ticket_status_text="In Progress")
        payload, _meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            detected={
                "status": "pending",
                "statusEvent": {"fingerprint": "event-1", "status": "handle_one", "mode": "on_enter"},
                "statusEventObserved": True,
            },
        )
        assert payload["status"] == "processing"
        assert payload["extra_data"]["statusEvent"]["entered"] is False
        unknown, _meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            detected={"status": "pending", "statusEvent": None, "statusEventObserved": False},
        )
        assert unknown["extra_data"]["statusEvent"]["active"] is True
        assert unknown["status"] == "processing"


    def test_rule_status_applies_first_entry_and_semantic_change_only(self):
        """规则状态首次进入和语义变化应用；持续命中不重置。"""
        first = {
            "matchedRule": {"name": "R1", "condition": "x", "semanticKey": "key-1"},
            "statusOverride": "handle_one",
        }
        first_decision = TicketAssignmentDecisionService.resolve_rule_status(first, None)
        assert first_decision.apply is True
        same = TicketAssignmentDecisionService.resolve_rule_status(first, first_decision.state)
        assert same.apply is False
        assert same.state == first_decision.state
        changed = {
            "matchedRule": {"name": "R1", "condition": "x", "semanticKey": "key-2"},
            "statusOverride": "handle_one",
        }
        assert TicketAssignmentDecisionService.resolve_rule_status(changed, first_decision.state).apply is True
        assert TicketAssignmentDecisionService.resolve_rule_status(first, {"active": False}).apply is True

    def test_persistent_rule_status_does_not_override_external_closed_mapping(self):
        """规则持续命中时外部状态变成 Closed，沿用外部 Closed 映射而不复用旧规则状态。"""
        ticket = _existing_snow_ticket(status="handle_one", ticket_status_text="In Progress")
        ticket.extra_data["rule_status_state"] = {
            "active": True, "semanticKey": "key-1", "status": "handle_one",
        }
        sync_object = _build_full_sync_object(status="closed", ticket_status_text="Closed")
        detected = {
            "status": "closed",
            "ticketAssignmentResult": {
                "matchedRule": {"name": "R1", "condition": "", "semanticKey": "key-1"},
                "roles": {}, "statusOverride": "handle_one",
            },
        }
        payload, _meta = self._build_payload(ticket=ticket, sync_object=sync_object, detected=detected)
        assert payload["status"] == "closed"
        assert payload["extra_data"]["rule_status_state"]["active"] is True

    def test_no_rule_match_releases_rule_status_state(self):
        """规则不再命中时独立状态留痕退出。"""
        ticket = _existing_snow_ticket(status="processing")
        ticket.extra_data["rule_status_state"] = {
            "active": True, "semanticKey": "key-1", "status": "handle_one",
        }
        payload, _meta = self._build_payload(
            ticket=ticket,
            sync_object=_build_full_sync_object(),
            detected={"status": "processing", "ticketAssignmentResult": None},
        )
        assert payload["extra_data"]["rule_status_state"] == {"active": False}
        assert payload["status"] == "processing"

    def test_rule_status_guard_override_is_applied_only_on_entry(self):
        """SN 原文字面未变的普通守卫不得阻止有效规则状态首次进入。"""
        ticket = _existing_snow_ticket(status="wait_verify", ticket_status_text="In Progress")
        sync_object = _build_full_sync_object(status="processing", ticket_status_text="In Progress")
        detected = {
            "status": "processing",
            "ticketAssignmentResult": {
                "matchedRule": {"name": "R1", "condition": "", "semanticKey": "key-1"},
                "roles": {}, "statusOverride": "handle_one",
            },
        }
        payload, _meta = self._build_payload(ticket=ticket, sync_object=sync_object, detected=detected)
        assert payload["status"] == "handle_one"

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
        assert extra["statusEvent"]["active"] is True

    def test_terminal_observation_then_reopen_enters_event_again(self):
        """明确终态观察退出事件，随后重新未指派才再次进入处理状态。"""
        ticket = _existing_snow_ticket(status="handle_one")
        ticket.extra_data["statusEvent"] = {"active": True, "fingerprint": "same-event"}
        closed = _build_full_sync_object(status="closed", ticket_status_text="Closed")
        payload, _meta = self._build_payload(
            ticket=ticket, sync_object=closed,
            detected={"status": "closed", "statusEvent": None, "statusEventObserved": True},
        )
        assert payload["status"] == "closed"
        assert payload["extra_data"]["statusEvent"]["active"] is False
        ticket.status = "closed"
        ticket.extra_data = payload["extra_data"]
        reopened = _build_full_sync_object(status="processing", ticket_status_text="New")
        again, _meta = self._build_payload(
            ticket=ticket, sync_object=reopened,
            detected={
                "status": "processing", "statusEventObserved": True,
                "statusEvent": {"fingerprint": "same-event", "status": "handle_one", "mode": "on_enter"},
            },
        )
        assert again["status"] == "handle_one"
        assert again["extra_data"]["statusEvent"]["entered"] is True


class TestForceStatusSync:
    """强制状态同步（任务参数 forceStatusSync）守卫放行测试（2026-12-18 订正场景）。"""

    def test_main_flow_force_allows_unchanged_text(self):
        """文本未变化但 force=true → 放行，审计记录 force 与 force_status_sync 原因。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=_ticket_with_mapping(ticket_status_text="Complete"),
            sync_object=_sync_object_with_mapping(ticket_status_text="Complete"),
            incoming_mapped_status="closed",
            sync_scene="snow_pull",
            force_status_sync=True,
        )
        assert decision.keep_internal is False
        assert decision.reason == "force_status_sync"
        assert decision.audit["kept"] is False
        assert decision.audit["force"] is True
        assert decision.audit["incomingStatusText"] == "Complete"
        assert decision.audit["previousStatusText"] == "Complete"

    def test_main_flow_force_off_keeps_unchanged(self):
        """force 缺省（false）→ 维持既有拦截口径。"""
        decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=_ticket_with_mapping(ticket_status_text="Complete"),
            sync_object=_sync_object_with_mapping(ticket_status_text="Complete"),
            incoming_mapped_status="closed",
            sync_scene="snow_pull",
        )
        assert decision.keep_internal is True
        assert decision.reason == "snow_status_text_unchanged"

    def test_reconcile_flow_force_allows_unchanged_state(self):
        """对账 legacy 链路 force=true → 放行（返回不拦截）。"""
        ticket = SimpleNamespace(
            status="wait_user",
            extra_data={"snowReconcile": {"lastSnState": "Complete"}},
        )
        keep, reason, previous_state = TicketSyncStatusGuardService.evaluate_reconcile_flow(
            ticket=ticket,
            sn_state_text="Complete",
            force_status_sync=True,
        )
        assert keep is False
        assert reason == "force_status_sync"
        assert previous_state == "Complete"
