"""
工单字段归属规则（ticketFieldRules）测试。

覆盖：规则解析（首条命中/语法错误跳过/assignments 校验）、配置归一化（strict/空规则剔除）、
条件字段集快照键并入（映射后外部字段可作条件且不覆盖识别结果）、snowPull 新增字段。
"""

from types import SimpleNamespace

import pytest

from modules.ticket.service.sync.ticket_service_now_pull_service import TicketServiceNowPullService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService


def _config(**overrides) -> dict:
    """构建归一化后的 ticketFieldRules 配置（strict=False，供规则解析测试）。"""
    base = {
        "enabled": True,
        "rules": overrides.pop("rules", []),
    }
    base.update(overrides)
    return TicketSyncConfigService.normalize_ticket_field_rules_config(base, strict=False)


class TestResolveTicketFieldRules:
    """归属规则解析测试。"""

    def test_first_matched_rule_wins(self):
        """首条命中规则即停，返回其归属 assignments。"""
        rules = _config(
            rules=[
                {
                    "name": "香港711",
                    "condition": "contains(ticketVender, '7-Eleven')",
                    "assignments": {"projectId": 3, "ticketStore": "SEHK-1434F"},
                },
                {"name": "兜底", "condition": "", "assignments": {"moduleId": 9}},
            ]
        )["rules"]
        result = TicketSyncFieldMappingService.resolve_ticket_field_rules(
            None,
            condition_fields={"ticketVender": "Hong Kong - 7-Eleven", "reporter_name": "SEHK Store 1434*2"},
            rules=rules,
        )
        assert result is not None
        assert result["matchedRule"]["name"] == "香港711"
        assert result["assignments"]["projectId"] == 3
        assert result["assignments"]["ticketStore"] == "SEHK-1434F"
        assert result["assignments"]["moduleId"] == 0

    def test_condition_fields_combine_snapshot_and_model(self):
        """多字段组合判断：快照键与模型字段可在同一条件中 and 组合。"""
        rules = _config(
            rules=[
                {
                    "name": "组合",
                    "condition": "contains(ticketVender, '7-Eleven') and contains(reporter_name, 'SEHK')",
                    "assignments": {"projectId": 3},
                }
            ]
        )["rules"]
        result = TicketSyncFieldMappingService.resolve_ticket_field_rules(
            None,
            condition_fields={
                "ticketVender": "Hong Kong - 7-Eleven",
                "reporter_name": "SEHK Store 1434*2",
            },
            rules=rules,
        )
        assert result is not None
        assert result["assignments"]["projectId"] == 3

    def test_syntax_error_rule_skipped(self):
        """条件语法错误的规则按不命中跳过，不阻断后续规则。"""
        rules = _config(
            rules=[
                {"name": "坏规则", "condition": "bad (( ", "assignments": {"projectId": 1}},
                {"name": "好规则", "condition": "ticketStore == 'SEHK-1434F'", "assignments": {"projectId": 2}},
            ]
        )["rules"]
        result = TicketSyncFieldMappingService.resolve_ticket_field_rules(
            None, condition_fields={"ticketStore": "SEHK-1434F"}, rules=rules
        )
        assert result is not None
        assert result["matchedRule"]["name"] == "好规则"

    def test_no_match_returns_none(self):
        rules = _config(rules=[{"name": "r1", "condition": "module_name == '支付'", "assignments": {"projectId": 1}}])[
            "rules"
        ]
        result = TicketSyncFieldMappingService.resolve_ticket_field_rules(
            None, condition_fields={"module_name": "门店"}, rules=rules
        )
        assert result is None


class TestNormalizeTicketFieldRulesConfig:
    """配置归一化测试。"""

    def test_defaults(self):
        config = TicketSyncConfigService.normalize_ticket_field_rules_config({})
        assert config["enabled"] is False
        assert config["rules"] == []

    def test_strict_condition_syntax_error_raises(self):
        """保存链路（strict）条件语法错误应直接抛出（与圈人规则同口径）。"""
        with pytest.raises(SyntaxError):
            TicketSyncConfigService.normalize_ticket_field_rules_config(
                {"rules": [{"condition": "bad (( ", "assignments": {"projectId": 1}}]}, strict=True
            )

    def test_empty_assignments_rules_filtered(self):
        """assignments 全空的规则应被剔除，避免空规则消耗条件求值。"""
        config = TicketSyncConfigService.normalize_ticket_field_rules_config(
            {
                "rules": [
                    {"condition": "module_name == '支付'"},
                    {"condition": "", "assignments": {"ticketStore": "SEHK-1434F"}},
                ]
            },
            strict=True,
        )
        assert len(config["rules"]) == 1
        assert config["rules"][0]["assignments"]["ticketStore"] == "SEHK-1434F"


class TestConditionFieldsSnapshotKeys:
    """条件字段集并入快照键测试。"""

    def test_snapshot_keys_merged_without_overriding_model_fields(self):
        """快照键补充模型没有的键（ticketStore 等），不覆盖已有模型字段（识别结果优先）。"""
        # extra_data：builder 需读 external_sync.system 快照（12-13 sourceSystem 注入起必需）
        sync_object = SimpleNamespace(
            module_name="识别后的模块", status="pending", ticket_no="INC1", title="t", extra_data={},
        )
        fields = TicketSyncAutomationServiceHelper.build_fields(
            sync_object,
            overrides={"module_name": "识别覆盖值"},
            snapshot_keys={"ticketStore": "SEHK-1434F", "module_name": "快照旧值", "ticketVender": "7-Eleven"},
        )
        assert fields["ticketStore"] == "SEHK-1434F"
        assert fields["ticketVender"] == "7-Eleven"
        # 识别覆盖优先于快照旧值
        assert fields["module_name"] == "识别覆盖值"
        assert fields["ticket_no"] == "INC1"

    def test_fields_whitelist_includes_new_fields(self):
        """snowPull 拉取字段白名单应包含 requested_for/u_site/location（门店与申请人来源）。"""
        # 默认映射断言：requested_for（incident）/ request_item.requested_for（sc_task 走父单 dot-walk）
        # 默认映射为成对 list，支持同一 sourceField 映射多个 targetField（如 caller_id 同时落
        # reporterName 与 firstLineAssigneeName）。
        mappings = TicketServiceNowPullService.DEFAULT_FIELD_MAPPINGS
        pairs = {(source, target) for source, target in mappings}
        assert ("requested_for", "reporterName") in pairs
        assert ("request_item.requested_for", "reporterName") in pairs
        assert ("request_item.requested_for.email", "reporterEmail") in pairs
        assert ("caller_id", "reporterName") in pairs
        # 一线默认映射：caller_id/requested_for 同时落 firstLineAssigneeName（规则命中时复写覆盖）
        assert ("caller_id", "firstLineAssigneeName") in pairs
        assert ("requested_for", "firstLineAssigneeName") in pairs
        assert ("request_item.requested_for", "firstLineAssigneeName") in pairs


class TicketSyncAutomationServiceHelper:
    """借 _build_assignment_condition_fields 做字段构建测试（避免整链 detect 依赖）。"""

    @staticmethod
    def build_fields(sync_object, overrides=None, snapshot_keys=None):
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        return TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, overrides, snapshot_keys=snapshot_keys
        )


class TestDeriveSnowRequiredFields:
    """模型"SN必填"开关派生测试。"""

    def test_derives_from_snow_required_flag(self):
        """snowRequired=true 的字段应派生为 SN 必填清单。"""
        model = {"fields": [
            {"fieldName": "ticketNo", "required": True, "snowRequired": True},
            {"fieldName": "ticketModle", "required": True, "snowRequired": False},
            {"fieldName": "reporterName", "required": False, "snowRequired": True},
        ]}
        result = TicketSyncConfigService.derive_snow_required_fields_from_external_field_model(model)
        assert result == ["ticketNo", "reporterName"]

    def test_empty_when_no_snow_flags(self):
        """未配置任何 SN 必填开关时应回落内置默认清单（SN 拉取的必填校验不放松）。"""
        model = {"fields": [{"fieldName": "ticketNo", "required": True}]}
        result = TicketSyncConfigService.derive_snow_required_fields_from_external_field_model(model)
        assert sorted(result) == sorted(TicketSyncConfigService.DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS)

    def test_normalize_preserves_snow_required(self):
        """归一化应保留 snowRequired 开关（默认 False）。"""
        model = TicketSyncConfigService.normalize_external_field_model_config(
            {"fields": [
                {"fieldName": "ticketNo", "snowRequired": True},
                {"fieldName": "ticketModle"},
            ]}
        )
        fields = {f["fieldName"]: f for f in model["fields"]}
        assert fields["ticketNo"]["snowRequired"] is True
        assert fields["ticketModle"]["snowRequired"] is False
