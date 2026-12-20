"""模块未命中守卫（TicketSyncModuleGuardService）单元测试。

覆盖：主链路判定（snow_pull/sg_pull 拦截、新单放行、其他场景放行）、payload 级回归
（拦截时模块三字段保留 + 审计写 external_sync.moduleGuard + 源原文仍进 meta.source.moduleName）、
映射命中轮守卫不介入、keepRawOnMiss=false 保留分支不受影响。
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.service.sync.ticket_sync_module_guard_service import (
    ModuleGuardDecision,
    TicketSyncModuleGuardService,
)
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService


class TestMainFlowGuard:
    """主同步链路守卫判定测试。"""

    def test_keeps_when_module_resolved_snow(self):
        """snow_pull 场景库内 module_id 非空 → 拦截，保留定案模块。"""
        decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=SimpleNamespace(ticket_no="INC0001", module_id=2039163140041731, module_name="POS - 促销"),
            sync_scene="snow_pull",
        )
        assert isinstance(decision, ModuleGuardDecision)
        assert decision.keep_internal is True
        assert decision.reason == "resolved_module_keep_on_miss"
        assert decision.audit["kept"] is True
        assert decision.audit["internalModuleId"] == 2039163140041731
        assert decision.audit["internalModuleName"] == "POS - 促销"

    def test_keeps_when_module_resolved_sg(self):
        """sg_pull 场景同样适用（00012148 同族场景）。"""
        decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=SimpleNamespace(ticket_no="00012148", module_id=12345, module_name="POS - 促销"),
            sync_scene="sg_pull",
        )
        assert decision.keep_internal is True

    def test_allows_new_ticket(self):
        """新建工单（无存量实体）→ 放行，维持写源原文现状。"""
        decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=None,
            sync_scene="sg_pull",
        )
        assert decision.keep_internal is False
        assert decision.audit["kept"] is False

    def test_allows_empty_module_id(self):
        """库内 module_id 为空（历史未命中原文单）→ 放行。"""
        decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=SimpleNamespace(ticket_no="00012000", module_id=None, module_name="CSSVDR Dmall Support"),
            sync_scene="sg_pull",
        )
        assert decision.keep_internal is False

    def test_ignores_non_pull_scene(self):
        """非拉取场景（external_sync/bitable_pull/remote_pull）不受守卫影响。"""
        for scene in ("external_sync", "bitable_pull", "remote_pull"):
            decision = TicketSyncModuleGuardService.evaluate_main_flow(
                ticket=SimpleNamespace(ticket_no="INC0001", module_id=12345, module_name="POS - 促销"),
                sync_scene=scene,
            )
            assert decision.keep_internal is False
            assert decision.audit.get("scope") == scene

    def test_audit_context_builder(self):
        """审计上下文补全：叠加本轮入参信息，基础判定字段保留。"""
        decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=SimpleNamespace(ticket_no="INC0001", module_id=12345, module_name="POS - 促销"),
            sync_scene="snow_pull",
        )
        audit = TicketSyncModuleGuardService.build_audit_with_context(
            decision=decision,
            incoming_module_name="Sales Management-POS Scanning - Item Barcode",
            keep_raw_on_miss=True,
            mapping_matched=False,
        )
        assert audit["kept"] is True
        assert audit["incomingModuleName"] == "Sales Management-POS Scanning - Item Barcode"
        assert audit["keepRawOnMiss"] is True
        assert audit["mappingMatched"] is False


class _EmptyQuery:
    """提供最小查询链，避免 payload 级测试依赖真实数据库。"""

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return None


def _build_full_sync_object(module_name: str = "CSSVDR Dmall Support", ticket_no: str = "00012148"):
    """构造可直接喂给 build_upsert_payload 的完整同步入参桩（SG 队列原文形态）。"""
    return SimpleNamespace(
        source=SimpleNamespace(system="sg_pull", record_id="SG-1", record_url="", pushed_at=None),
        extra_data={"external_field_mapping": {"ticketStatus": "In Progress"}},
        raw_payload={"ticketStatus": "In Progress"},
        ticket_no=ticket_no,
        ticket_url=None,
        title="SG 工单标题",
        description="SG 工单描述",
        customer_priority="P3",
        internal_priority="P2",
        severity="",
        reporter_id=None,
        reporter_name="SG 报告人",
        current_assignee_id=None,
        current_assignee_name="",
        first_line_assignee_id=None,
        first_line_assignee_name="",
        internal_owner_id=None,
        internal_owner_name="",
        status="processing",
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
        project_name="SG OTRS",
        merchant_name="",
        module_id=None,
        module_name=module_name,
        version_key="",
        detected_version_key="",
        log_pull_config={},
        create_time=None,
    )


def _existing_ticket_with_module(
    module_id: int | None = 2039163140041731,
    module_code: str = "pos_promotion",
    module_name: str = "POS - 促销",
):
    """构造带定案模块的存量工单桩（模拟 AI 分类/回填/人工编辑后的库内状态）。"""
    return SimpleNamespace(
        ticket_id=1001,
        ticket_no="00012148",
        status="processing",
        title="旧标题",
        description="旧描述",
        customer_priority="P3",
        internal_priority="P2",
        severity="",
        reporter_id=None,
        reporter_name="SG 报告人",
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
        module_id=module_id,
        module_code=module_code,
        module_name=module_name,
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
        create_time=datetime(2026, 12, 13),
        classification_source="",
        extra_data={"external_field_mapping": {"ticketStatus": "In Progress"}},
    )


class TestPayloadLevelGuard:
    """payload 级守卫回归：拦截时模块三字段保留、其他字段照常更新、审计写入 external_sync.moduleGuard。"""

    def _build_payload(self, *, ticket, sync_object, sync_scene="sg_pull", detected=None, sync_config=None):
        current_user = CurrentUserModel.model_validate(
            {"permissions": [], "roles": [], "user": {"userId": 0, "userName": "system", "nickName": "system"}}
        )
        detected = detected or {"status": "processing"}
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
                sync_config=sync_config,
            )
        return payload, meta

    def test_module_kept_on_miss_sg(self):
        """SG 更新轮：库内有定案模块 + 队列原文未命中 → 三字段保留，审计标记拦截。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object)
        # 模块三字段保留库内定案值，未被队列原文覆写
        assert payload["module_id"] == 2039163140041731
        assert payload["module_code"] == "pos_promotion"
        assert payload["module_name"] == "POS - 促销"
        # 审计写入 external_sync.moduleGuard 且标记拦截，记录未命中的源原文
        assert meta["moduleGuard"]["kept"] is True
        assert meta["moduleGuard"]["reason"] == "resolved_module_keep_on_miss"
        assert meta["moduleGuard"]["incomingModuleName"] == "CSSVDR Dmall Support"
        assert meta["moduleGuard"]["keepRawOnMiss"] is True
        # 源原文仍进 meta.source.moduleName 审计链路（排查依据不丢）
        assert meta["source"]["moduleName"] == "CSSVDR Dmall Support"

    def test_module_overwritten_when_no_resolved_module(self):
        """库内 module_id 为空（历史原文单）：维持现状写源原文，不拦截。"""
        ticket = _existing_ticket_with_module(module_id=None, module_code="", module_name="历史原文")
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object)
        assert payload["module_id"] is None
        assert payload["module_name"] == "CSSVDR Dmall Support"
        assert meta["moduleGuard"]["kept"] is False

    def test_module_kept_on_miss_snow(self):
        """SN 场景同样拦截：库内定案模块保留。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="Data Management-Stock - Unknown")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object, sync_scene="snow_pull")
        assert payload["module_id"] == 2039163140041731
        assert meta["moduleGuard"]["kept"] is True

    def test_other_scene_unaffected(self):
        """external_sync 场景不受守卫影响：未命中仍清空写原文（现状行为）。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object, sync_scene="external_sync")
        assert payload["module_id"] is None
        assert payload["module_name"] == "CSSVDR Dmall Support"
        assert meta["moduleGuard"]["kept"] is False

    def test_mapping_hit_bypasses_guard(self):
        """映射命中轮守卫不介入：映射值正常写入，审计如实记录 mappingMatched=True。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        from modules.ticket.service.sync.ticket_sync_field_mapping_service import ModuleMappingResult

        detected = {
            "status": "processing",
            "moduleMappingResult": ModuleMappingResult(
                mapping_matched=True,
                mapped_module_id=999,
                mapped_module_code="mapped_code",
                mapped_module_name="映射模块",
            ),
        }
        payload, meta = self._build_payload(ticket=ticket, sync_object=sync_object, detected=detected)
        assert payload["module_id"] == 999
        assert payload["module_name"] == "映射模块"
        assert meta["moduleGuard"]["mappingMatched"] is True

    def test_keep_raw_false_uses_keep_branch(self):
        """keepRawOnMiss=false：未命中走保留分支（既有语义），模块保留库内值。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        payload, meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            sync_config={"moduleNameKeepRawOnMiss": False},
        )
        assert payload["module_id"] == 2039163140041731
        assert payload["module_name"] == "POS - 促销"
        # 审计如实记录当轮开关取值
        assert meta["moduleGuard"]["keepRawOnMiss"] is False

    def test_other_fields_still_updated_when_kept(self):
        """模块、人员分别受保护，外部未命中的姓名不能直接写成内部人员。"""
        ticket = _existing_ticket_with_module()
        sync_object = _build_full_sync_object(module_name="CSSVDR Dmall Support")
        payload, meta = self._build_payload(
            ticket=ticket,
            sync_object=sync_object,
            detected={"status": "resolved", "assigneeName": "新处理人"},
        )
        assert payload["module_name"] == "POS - 促销"
        assert payload["current_assignee_name"] == ticket.current_assignee_name
