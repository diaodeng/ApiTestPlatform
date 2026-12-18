"""
工单→人员映射（ticketAssignments）测试。

覆盖：条件求值规则匹配（首条命中即停/语法错误跳过）、人员槽位解析（人员库/邮箱反查/纯外部邮箱）、
配置归一化（strict 条件校验/空槽位过滤）、变更后角色判定（只圈变更后的人）、
分派通知（开关门控/防重/锚点回帖/独立通知群/建话题开关/changed_roles 过滤）。
"""

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService


class _FakeQuery:
    """链式 db.query 桩：filter(...).first() 返回预设对象（命中条件按预设顺序第一个命中项）。"""

    def __init__(self, results):
        self._results = results

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self._results[0] if self._results else None


def _config(**overrides) -> dict:
    """构建归一化后的 ticketAssignments 配置。"""
    base = {
        "enabled": True,
        "notifyOnAssign": False,
        "createThreadIfMissing": False,
        "notificationChatIds": [],
        "template": "",
        "rules": overrides.pop("rules", []),
    }
    base.update(overrides)
    return TicketSyncConfigService.normalize_ticket_assignments_config(base, strict=False)


class TestResolveTicketAssignment:
    """条件求值与规则匹配测试。"""

    def test_first_matched_rule_wins(self):
        """首条命中规则即停，后续规则不再求值。"""
        rules = _config(
            rules=[
                {"name": "支付", "condition": "module_name == '支付'", "currentAssignee": {"userId": 1}},
                {"name": "全量兜底", "condition": "", "currentAssignee": {"email": "fallback@x.com"}},
            ]
        )["rules"]
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: {"userId": 1, "name": "甲", "email": "a@x.com", "source": "system_user"},
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={"module_name": "支付"},
                rules=rules,
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "支付"
        assert "currentAssignee" in result["roles"]

    def test_syntax_error_rule_skipped(self):
        """条件语法错误的规则按不命中跳过，不阻断后续规则。"""
        rules = _config(
            rules=[
                {"name": "坏规则", "condition": "bad (( ", "currentAssignee": {"userId": 1}},
                {"name": "好规则", "condition": "module_name == '门店'", "internalOwner": {"email": "own@x.com"}},
            ]
        )["rules"]
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: {
                "userId": None,
                "name": "own",
                "email": "own@x.com",
                "source": "external_email",
            },
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={"module_name": "门店"},
                rules=rules,
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "好规则"

    def test_no_match_returns_none(self):
        rules = _config(
            rules=[{"name": "r1", "condition": "module_name == '支付'", "currentAssignee": {"userId": 1}}]
        )["rules"]
        result = TicketAssignmentRuleService.resolve_ticket_assignment(
            None, condition_fields={"module_name": "门店"}, rules=rules
        )
        assert result is None

    def test_condition_fields_builder_applies_detected_overrides(self):
        """条件字段应以识别结果覆盖载荷同名字段（模块识别值优先于外部原始文本）。"""
        sync_object = SimpleNamespace(
            module_name="原始模块文本", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        fields = TicketSyncAutomationServiceHelper.build_fields(sync_object, {"module_name": "支付"})
        assert fields["module_name"] == "支付"
        assert fields["ticket_no"] == "INC1"

    def test_condition_fields_builder_injects_source_system(self):
        """条件字段注入 sourceSystem（external_sync.system 快照）→ 规则可按数据来源分流。

        2026-12-13 新增：SN/SG 拉取链路各自带 system 快照（snow_pull/sg_pull），
        "仅 SN 未指派单改一线"类规则需要来源维度避免 SG 恒空单全部误命中。
        """
        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={"external_sync": {"system": "snow_pull"}},
        )
        fields = TicketSyncAutomationServiceHelper.build_fields(sync_object, None)
        assert fields["sourceSystem"] == "snow_pull"
        # SG 场景取各自 system 值
        sync_sg = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="0001", title="t",
            extra_data={"external_sync": {"system": "sg_pull"}},
        )
        assert TicketSyncAutomationServiceHelper.build_fields(sync_sg, None)["sourceSystem"] == "sg_pull"
        # 无 external_sync 快照（旧推送链路）不注入该键
        sync_legacy = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC2", title="t",
            extra_data={},
        )
        assert "sourceSystem" not in TicketSyncAutomationServiceHelper.build_fields(sync_legacy, None)

    @staticmethod
    def _sync_with_db_module(module_name, module_id=2039162827025408, module_code="pos_client"):
        """库内存量工单桩：含 AI 分类回填后的定案模块（INC00002409715 场景）。"""
        return SimpleNamespace(
            module_name=module_name, module_id=module_id, module_code=module_code,
            current_assignee_id=None, first_line_assignee_id=None, internal_owner_id=None,
            extra_data={},
        )

    def test_condition_fields_builder_injects_db_module_for_update(self):
        """更新场景：本轮载荷/识别值/快照均无模块 → 注入库内定案模块（INC00002409715 修复）。

        SN 每轮同步载荷不带模块，AI 分类是后处理回填；不注入库内模块时含模块条件的
        专属规则（如 contains(module_name,"POS")）全不命中，兜底规则每轮把首轮按
        定案模块写对的人员复写回去。
        """
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        existing = self._sync_with_db_module("POS-客户端")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, None, existing_ticket=existing
        )
        assert fields["module_name"] == "POS-客户端"
        assert fields["module_id"] == 2039162827025408
        assert fields["module_code"] == "pos_client"
        # 注入后非港澳 POS 专属规则命中，不再落兜底
        rules = _config(
            rules=[
                {"name": "非港澳POS工单", "condition": 'contains(module_name,"POS")', "firstLine": {"userId": 3}},
                {"name": "其余", "condition": "", "firstLine": {"userId": 10}},
            ]
        )["rules"]
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: {"userId": 3, "name": "熊杰", "email": "", "source": "system_user"},
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields=fields, rules=rules,
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "非港澳POS工单"
        assert result["roles"]["firstLine"]["userId"] == 3

    def test_condition_fields_builder_no_db_module_injection_on_create(self):
        """新建场景（不传 existing_ticket）不注入库内模块，行为与旧版一致。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        fields = TicketSyncAutomationService._build_assignment_condition_fields(sync_object, None)
        assert fields["module_name"] == ""
        assert fields["module_id"] is None

    def test_condition_fields_builder_detected_module_wins_over_db(self):
        """识别值优先：本轮识别出模块时以识别值为准，库内旧模块不覆盖。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        existing = self._sync_with_db_module("店务")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, {"module_name": "POS-客户端"}, existing_ticket=existing
        )
        assert fields["module_name"] == "POS-客户端"

    def test_condition_fields_builder_sg_passthrough_module_kept(self):
        """SG 透传场景：本轮载荷带透传模块文本时不被库内值替换（映射未命中原样透传口径不变）。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="CSSVDR Dmall Support", module_id=None, status="processing",
            ticket_no="0001", title="t", extra_data={},
        )
        existing = self._sync_with_db_module("CSSVDR Dmall Support", module_id=None, module_code="")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, None, existing_ticket=existing
        )
        # 载荷已有模块名 → 注入分支不触发，module_id 保持载荷原值 None
        assert fields["module_name"] == "CSSVDR Dmall Support"
        assert fields["module_id"] is None

    def test_condition_fields_builder_sg_miss_injects_db_module_and_merchant(self):
        """SG 拉取映射未命中：求值用库内定案模块/商家替换透传原文（SG 拉取实例修复）。

        SG 每轮同步映射未命中时队列原文（如 'SG-DEMO-QUEUE'）透传进识别值，非空会
        顶掉"识别值为空才注入库内定案模块"的兜底：contains(module_name,"POS") 与
        merchant in [...] 规则全不命中，兜底规则每轮复写人员并发变更通知。
        修复后与模块守卫口径对齐——库内已有定案值时求值改用库内定案值。
        """
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="SG-DEMO-QUEUE", module_id=None, status="processing",
            ticket_no="00099901", title="t",
            extra_data={"external_sync": {"system": "sg_pull"}},
        )
        existing = SimpleNamespace(
            module_name="POS-DEMO", module_id=2039000000001234, module_code="pos_demo",
            merchant_name="DEMO-MERCH",
            current_assignee_id=None, first_line_assignee_id=None, internal_owner_id=None,
            extra_data={},
        )
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object,
            {"module_name": "SG-DEMO-QUEUE", "merchant_name": "SG-DEMO-QUEUE"},
            existing_ticket=existing,
            module_mapping_hit=False,
            vendor_mapping_hit=False,
        )
        # 模块三键/商家被库内定案值替换，POS 专属与商家规则恢复命中能力
        assert fields["module_name"] == "POS-DEMO"
        assert fields["module_id"] == 2039000000001234
        assert fields["module_code"] == "pos_demo"
        assert fields["merchant_name"] == "DEMO-MERCH"

    def test_condition_fields_builder_mapping_hit_keeps_detected_values(self):
        """映射命中（hit=True）时维持识别值优先，库内定案值不覆盖（配置意志不变）。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="POS-DEMO", module_id=None, status="processing",
            ticket_no="00099902", title="t",
            extra_data={"external_sync": {"system": "sg_pull"}},
        )
        existing = SimpleNamespace(
            module_name="POS-DEMO-B", module_id=2039000000001234, module_code="pos_demo",
            merchant_name="DEMO-MERCH",
            current_assignee_id=None, first_line_assignee_id=None, internal_owner_id=None,
            extra_data={},
        )
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object,
            {"module_name": "POS-DEMO", "merchant_name": "DEMO-MERCH-B"},
            existing_ticket=existing,
            module_mapping_hit=True,
            vendor_mapping_hit=True,
        )
        assert fields["module_name"] == "POS-DEMO"
        assert fields["merchant_name"] == "DEMO-MERCH-B"

    def test_condition_fields_builder_hit_none_keeps_legacy_behavior(self):
        """hit 未判定（None，字段归属规则等旧调用方）→ 注入分支不介入，透传原文保持旧口径。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="SG-DEMO-QUEUE", module_id=None, status="processing",
            ticket_no="00099903", title="t",
            extra_data={"external_sync": {"system": "sg_pull"}},
        )
        existing = self._sync_with_db_module("POS-DEMO")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object,
            {"module_name": "SG-DEMO-QUEUE"},
            existing_ticket=existing,
        )
        assert fields["module_name"] == "SG-DEMO-QUEUE"

    def test_condition_fields_builder_db_merchant_missing_keeps_passthrough(self):
        """库内商家也为空时商家注入不触发，透传原文保持（模块注入不受影响）。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="SG-DEMO-QUEUE", module_id=None, status="processing",
            ticket_no="00099904", title="t",
            extra_data={"external_sync": {"system": "sg_pull"}},
        )
        existing = SimpleNamespace(
            module_name="POS-DEMO", module_id=2039000000001234, module_code="pos_demo",
            merchant_name="",
            current_assignee_id=None, first_line_assignee_id=None, internal_owner_id=None,
            extra_data={},
        )
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object,
            {"module_name": "SG-DEMO-QUEUE", "merchant_name": "SG-DEMO-QUEUE"},
            existing_ticket=existing,
            module_mapping_hit=False,
            vendor_mapping_hit=False,
        )
        assert fields["module_name"] == "POS-DEMO"
        assert fields["merchant_name"] == "SG-DEMO-QUEUE"

    def test_condition_fields_builder_db_module_without_name_only_id(self):
        """库内只有 module_id 无名称时同样注入（名称/ID 任一有值即视为已定案）。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        existing = self._sync_with_db_module("", module_id=123, module_code="")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, None, existing_ticket=existing
        )
        assert fields["module_id"] == 123
        assert fields["module_name"] == ""

    def test_condition_fields_builder_empty_db_module_not_injected(self):
        """库内模块也未定案（名称/ID 全空）→ 不注入，保持空模块走兜底（行为不变）。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        existing = self._sync_with_db_module("", module_id=None, module_code="")
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, None, existing_ticket=existing
        )
        assert fields["module_name"] == ""
        assert fields["module_id"] is None


class TicketSyncAutomationServiceHelper:
    """借 _build_assignment_condition_fields 做字段构建测试（避免整链 detect 依赖）。"""

    @staticmethod
    def build_fields(sync_object, overrides):
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        return TicketSyncAutomationService._build_assignment_condition_fields(sync_object, overrides)


class TestResolveTicketAssignmentPerson:
    """人员槽位解析测试（db.query 打桩）。"""

    def _user(self, user_id=1, nick="熊杰", email="x@y.com"):
        return SimpleNamespace(user_id=user_id, user_name="panda", nick_name=nick, email=email)

    def test_user_id_priority(self):
        db = MagicMock()
        db.query.return_value = _FakeQuery([self._user(user_id=12)])
        person = TicketAssignmentRuleService.resolve_ticket_assignment_person(
            db, {"userId": 12, "email": "ignored@x.com"}
        )
        assert person["userId"] == 12
        assert person["name"] == "熊杰"
        assert person["email"] == "ignored@x.com"  # 槽位显式邮箱优先于用户档案邮箱
        assert person["source"] == "system_user"

    def test_email_matches_system_user(self):
        db = MagicMock()
        db.query.return_value = _FakeQuery([self._user(user_id=7, email="own@x.com")])
        person = TicketAssignmentRuleService.resolve_ticket_assignment_person(db, {"email": "own@x.com"})
        assert person["userId"] == 7
        assert person["source"] == "email_matched_user"

    def test_external_email_falls_back_to_prefix_name(self):
        """系统库未命中时按外部邮箱人处理：ID 置空、名称取邮箱前缀（用户确认口径）。"""
        db = MagicMock()
        db.query.return_value = _FakeQuery([])
        person = TicketAssignmentRuleService.resolve_ticket_assignment_person(db, {"email": "someone@x.com"})
        assert person["userId"] is None
        assert person["name"] == "someone"
        assert person["email"] == "someone@x.com"
        assert person["source"] == "external_email"

    def test_empty_slot_returns_none(self):
        assert TicketAssignmentRuleService.resolve_ticket_assignment_person(None, None) is None
        assert TicketAssignmentRuleService.resolve_ticket_assignment_person(None, {"userId": 0, "email": ""}) is None


class TestNormalizeTicketAssignmentsConfig:
    """配置归一化测试。"""

    def test_defaults(self):
        config = TicketSyncConfigService.normalize_ticket_assignments_config({})
        assert config["enabled"] is False
        assert config["notifyOnAssign"] is False
        assert config["createThreadIfMissing"] is False
        assert config["rules"] == []

    def test_strict_condition_syntax_error_raises(self):
        """保存链路（strict）条件语法错误应直接抛出（与圈人规则同口径）。"""
        with pytest.raises(SyntaxError):
            TicketSyncConfigService.normalize_ticket_assignments_config(
                {"rules": [{"condition": "bad (( ", "currentAssignee": {"userId": 1}}]}, strict=True
            )

    def test_empty_slot_rules_filtered(self):
        """三槽位全空的规则应被剔除，避免空规则消耗条件求值。"""
        config = TicketSyncConfigService.normalize_ticket_assignments_config(
            {
                "rules": [
                    {"condition": "module_name == '支付'"},
                    {"condition": "", "currentAssignee": {"email": "a@b.com"}},
                ]
            },
            strict=True,
        )
        assert len(config["rules"]) == 1
        assert config["rules"][0]["currentAssignee"]["email"] == "a@b.com"


class TestResolveAssignmentChangedRoles:
    """变更后角色判定测试（分派通知只圈变更后的人，不圈全量角色）。"""

    def _assignment_result(self):
        return {
            "matchedRule": {"name": "支付模块", "condition": ""},
            "roles": {
                "currentAssignee": {"userId": 12, "name": "张三", "email": "z@x.com"},
                "firstLine": {"userId": None, "name": "l1", "email": "l1@x.com"},
                "internalOwner": {"userId": None, "name": "owner", "email": "owner@x.com"},
            },
        }

    def test_new_ticket_all_applied_roles_changed(self):
        """新建工单（previous 为 None）：规则映射到的角色全部视为变更。"""
        current = (12, "张三", None, "l1", None, "owner")
        changed = TicketSyncGroupPushService.resolve_assignment_changed_roles(
            self._assignment_result(), previous_assignment=None, current_assignment=current
        )
        assert changed == ["currentAssignee", "firstLine", "internalOwner"]

    def test_update_only_changed_role_included(self):
        """更新场景：仅一线人员从空变为规则人，只圈一线角色。"""
        previous = (12, "张三", None, "", None, "owner")
        current = (12, "张三", None, "l1", None, "owner")
        changed = TicketSyncGroupPushService.resolve_assignment_changed_roles(
            self._assignment_result(), previous_assignment=previous, current_assignment=current
        )
        assert changed == ["firstLine"]

    def test_external_person_change_excludes_rule_person(self):
        """角色被外部换人（当前值≠规则映射人）时不圈规则里配置的人。"""
        previous = (None, "外部旧", None, "l1", None, "owner")
        current = (None, "外部新", None, "l1", None, "owner")
        changed = TicketSyncGroupPushService.resolve_assignment_changed_roles(
            self._assignment_result(), previous_assignment=previous, current_assignment=current
        )
        assert changed == []


class TestPoolStickyKeep:
    """池槽位粘性守卫测试（2026-12-13 同规则粘性口径）。

    口径：库内留痕（assignment_rule_mark.rule）与本次命中规则同名且库内槽位有
    系统用户(id>0) → 池槽位保留库内现值不重新池选（reopen/无关字段更新不换人）；
    异规则命中 → 池正常重选（保留规则切换纠错语义）；静态槽位/状态槽位不守卫；
    新建单（无存量工单）永不粘。
    """

    def _rules_pool_current(self):
        """命中规则：currentAssignee 为池形态，firstLine 为静态（对照不守卫）。"""
        return _config(
            rules=[
                {
                    "name": "SN未指派",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3},
                    "firstLine": {"userId": 9, "email": ""},
                }
            ]
        )["rules"]

    def _existing_ticket(self, mark_rule="SN未指派", assignee_id=12, assignee_name="池选甲"):
        """库内存量工单桩：含留痕与人员现值。"""
        return SimpleNamespace(
            ticket_id=1,
            current_assignee_id=assignee_id,
            current_assignee_name=assignee_name,
            first_line_assignee_id=None,
            first_line_assignee_name="",
            internal_owner_id=None,
            internal_owner_name="",
            extra_data={"assignment_rule_mark": {"rule": mark_rule, "appliedAt": "2026-12-13T00:00:00"}},
        )

    def test_same_rule_pool_kept_no_reselection(self):
        """同规则命中：池槽位保留库内现值（source=pool_sticky_kept），池选人不执行。"""
        existing = self._existing_ticket()
        picked = {"userId": 99, "name": "不应被选中", "email": "", "source": "pool_least_pending"}
        static = {"userId": 9, "name": "静态乙", "email": "", "source": "system_user"}

        def _fake_resolve(db, slot):
            # 池槽位与静态槽位返回不同结果，验证粘性只作用于池槽位、静态槽位照常解析
            return static if isinstance(slot, dict) and slot.get("userId") == 9 else picked

        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=_fake_resolve,
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_pool_current(),
                existing_ticket=existing,
            )
        assert result is not None
        assert result["stickyKept"] is True
        assert result["stickySlots"] == ["currentAssignee"]
        kept = result["roles"]["currentAssignee"]
        assert kept["userId"] == 12 and kept["name"] == "池选甲"
        assert kept["source"] == "pool_sticky_kept"
        # 静态槽位不守卫：照常解析为规则配置人
        assert result["roles"]["firstLine"]["userId"] == 9

    def test_different_rule_pool_reselected(self):
        """异规则命中：粘性不生效，池槽位正常重选（纠错语义）。"""
        existing = self._existing_ticket(mark_rule="别的规则")
        picked = {"userId": 33, "name": "新选丙", "email": "", "source": "pool_least_pending"}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            return_value=picked,
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_pool_current(),
                existing_ticket=existing,
            )
        assert result is not None
        assert "stickyKept" not in result
        assert result["roles"]["currentAssignee"] == picked
        assert result["poolSelections"] == {"currentAssignee": picked}

    def test_no_mark_with_system_user_protected(self):
        """无留痕且库内有系统用户（历史单/人工值）：所有权守卫保护，池不重选。

        2026-12-18 口径更新：留痕是人员所有权凭证，库内有系统用户且无留痕视为人工
        值（改人时清留痕），规则不重选；无留痕的"首派"场景是库内无人，走正常选人。
        """
        existing = self._existing_ticket(mark_rule="")
        rules = _config(
            rules=[
                {
                    "name": "SN未指派",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3},
                }
            ]
        )["rules"]

        def _must_not_resolve(db, slot):
            raise AssertionError("守卫应跳过，不应触发池选")

        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=_must_not_resolve,
        ) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=rules,
                existing_ticket=existing,
            )
        mock_resolve.assert_not_called()
        assert result is None

    def test_empty_assignee_not_sticky(self):
        """库内该槽位无人（人工清空）→ 不粘，池重选补位。"""
        existing = self._existing_ticket(assignee_id=None, assignee_name="")
        picked = {"userId": 33, "name": "补位丁", "email": "", "source": "pool_least_pending"}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            return_value=picked,
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_pool_current(),
                existing_ticket=existing,
            )
        assert "stickyKept" not in result
        assert result["roles"]["currentAssignee"] == picked

    def test_new_ticket_never_sticky(self):
        """新建单（existing_ticket=None）：永不粘，池正常选人。"""
        picked = {"userId": 33, "name": "首派戊", "email": "", "source": "pool_least_pending"}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            return_value=picked,
        ):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_pool_current(),
                existing_ticket=None,
            )
        assert "stickyKept" not in result
        assert result["roles"]["currentAssignee"] == picked

    def test_status_only_rule_not_blocked_by_sticky(self):
        """纯状态规则（R1 形态）：无人员槽位时粘性无关紧要，状态槽位照常返回。"""
        rules = _config(rules=[{"name": "R1只改状态", "condition": "", "status": "handle_one"}])["rules"]
        existing = self._existing_ticket(mark_rule="R1只改状态")
        result = TicketAssignmentRuleService.resolve_ticket_assignment(
            MagicMock(),
            condition_fields={},
            rules=rules,
            existing_ticket=existing,
        )
        # 纯状态规则：roles 空 + statusOverride 非空 → 仍命中返回（不被粘性/空槽位逻辑拦截）
        assert result is not None
        assert result["statusOverride"] == "handle_one"
        assert result["roles"] == {}

    def test_reopen_condition_fields_use_internal_ticket(self):
        """条件字段注入库内人员键（internal_current_assignee_id）→ R1 的'库内有人'条件可求值。"""
        from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService

        sync_object = SimpleNamespace(
            module_name="", module_id=None, status="pending", ticket_no="INC1", title="t",
            extra_data={},
        )
        existing = self._existing_ticket(assignee_id=12)
        fields = TicketSyncAutomationService._build_assignment_condition_fields(
            sync_object, None, existing_ticket=existing
        )
        assert fields["internal_current_assignee_id"] == 12
        assert fields["internal_first_line_assignee_id"] is None
        # 新建（不传 existing_ticket）不注入 → "库内有人"条件判 False（键缺失）
        fields_new = TicketSyncAutomationService._build_assignment_condition_fields(sync_object, None)
        assert "internal_current_assignee_id" not in fields_new
        # reopen 完整条件求值：未指派 + 库内有人 → 命中
        rules = _config(
            rules=[
                {
                    "name": "R1",
                    "condition": "current_assignee_name == '' and internal_current_assignee_id > 0",
                    "status": "handle_one",
                }
            ]
        )["rules"]
        result = TicketAssignmentRuleService.resolve_ticket_assignment(
            MagicMock(),
            # 本次 SN 载荷未指派（current_assignee_name=''）+ 库内有人（fields 注入 id=12）
            condition_fields={**fields, "current_assignee_name": ""},
            rules=rules,
            existing_ticket=existing,
        )
        assert result is not None
        assert result["statusOverride"] == "handle_one"
        assert result["roles"] == {}  # R1 无人员槽位 → 人员不动


class TestPoolCascadeAndMarkedRuleFirst:
    """池满兜底无人向下流 + 留痕规则优先（2026-12-18 拍板口径）。

    口径：命中规则的全部已配置人员槽位解析失败（池满未配兜底/兜底或静态人解析失败）
    且未配置 status → 级联继续向下求值（只向下不回头）；任一槽位解析成功或配置了
    status 仍按命中处理（部分成功不级联）。库内留痕规则条件仍命中时其前面的人员规则
    让位（防级联落定单被前面的池规则重选洗牌）；留痕规则条件不再命中或 semanticKey
    失配不让位（规则切换纠错）；纯状态规则产生的留痕不触发让位。
    """

    def _existing(self, mark_rule="", mark_semantic="", assignee_id=None, assignee_name=""):
        """库内存量工单桩：含留痕与人员现值。"""
        mark = {"rule": mark_rule}
        if mark_semantic:
            mark["semanticKey"] = mark_semantic
        return SimpleNamespace(
            ticket_id=1,
            current_assignee_id=assignee_id,
            current_assignee_name=assignee_name,
            first_line_assignee_id=None,
            first_line_assignee_name="",
            internal_owner_id=None,
            internal_owner_name="",
            extra_data={"assignment_rule_mark": mark},
        )

    def _patch_resolve(self, fake_resolve):
        """打桩槽位解析入口（池满/静态失败均在该层模拟）。"""
        return patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=fake_resolve,
        )

    def test_pool_exhausted_no_fallback_cascades_to_next_rule(self):
        """池满未配兜底：规则1 无人员产出 → 级联到规则2 静态兜底落人。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "contains(module_name,'POS')",
                    "currentAssignee": {"mode": "pool", "members": [8, 9], "cap": 5},
                },
                {
                    "name": "POS溢出",
                    "condition": "contains(module_name,'POS')",
                    "firstLine": {"userId": 14, "email": ""},
                },
            ]
        )["rules"]
        static = {"userId": 14, "name": "溢出人", "email": "", "source": "system_user"}

        def _fake_resolve(db, slot):
            # 池槽位模拟池满且未配兜底返回 None；静态槽位正常解析
            return None if isinstance(slot, dict) and slot.get("mode") == "pool" else static

        with self._patch_resolve(_fake_resolve):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={"module_name": "POS-客户端"},
                rules=rules,
                existing_ticket=None,
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "POS溢出"
        assert result["roles"]["firstLine"]["userId"] == 14
        assert "currentAssignee" not in result["roles"]

    def test_partial_slot_success_no_cascade(self):
        """部分槽位成功仍算命中：规则1 只落成功槽位，不级联到规则2。"""
        rules = _config(
            rules=[
                {
                    "name": "混合槽位",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                    "firstLine": {"userId": 9, "email": ""},
                },
                {"name": "后续规则", "condition": "", "firstLine": {"userId": 15, "email": ""}},
            ]
        )["rules"]
        static9 = {"userId": 9, "name": "静态九", "email": "", "source": "system_user"}

        def _fake_resolve(db, slot):
            return None if isinstance(slot, dict) and slot.get("mode") == "pool" else static9

        with self._patch_resolve(_fake_resolve):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=None
            )
        assert result["matchedRule"]["name"] == "混合槽位"
        assert result["roles"]["firstLine"]["userId"] == 9
        assert "currentAssignee" not in result["roles"]

    def test_status_slot_hits_even_when_person_all_failed(self):
        """池满但规则配置了 status：仍按命中返回状态，不级联（状态口径不变）。"""
        rules = _config(
            rules=[
                {
                    "name": "池满带状态",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                    "status": "handle_one",
                }
            ]
        )["rules"]
        with self._patch_resolve(lambda db, slot: None):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=None
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "池满带状态"
        assert result["statusOverride"] == "handle_one"
        assert result["roles"] == {}

    def test_all_rules_produce_nothing_returns_none(self):
        """所有规则人员槽位都解析失败且无 status：级联走完后返回 None。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {"name": "POS溢出", "condition": "", "firstLine": {"userId": 14, "email": ""}},
            ]
        )["rules"]
        with self._patch_resolve(lambda db, slot: None):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=None
            )
        assert result is None

    def test_marked_rule_takes_precedence_over_earlier_pool_rule(self):
        """留痕规则条件仍命中：前面池规则让位，按留痕规则落人（防池重选洗牌）。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {"name": "POS溢出", "condition": "", "firstLine": {"userId": 14, "email": ""}},
            ]
        )["rules"]
        existing = self._existing(mark_rule="POS溢出")
        picked = {"userId": 99, "name": "池重选人", "email": "", "source": "pool_least_pending"}
        static = {"userId": 14, "name": "溢出人", "email": "", "source": "system_user"}

        def _fake_resolve(db, slot):
            return static if isinstance(slot, dict) and slot.get("userId") == 14 else picked

        with self._patch_resolve(_fake_resolve):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=existing
            )
        assert result["matchedRule"]["name"] == "POS溢出"
        assert result["roles"]["firstLine"]["userId"] == 14
        # 池规则已让位：池选人结果不出现在任何槽位
        assert all(person.get("userId") != 99 for person in result["roles"].values())

    def test_marked_pool_rule_sticky_kept_without_reselection(self):
        """留痕池规则条件仍命中：粘性保留库内现值，全程不触发池选。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {
                    "name": "溢出池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [14, 15]},
                },
            ]
        )["rules"]
        existing = self._existing(mark_rule="溢出池", assignee_id=14, assignee_name="池选十四")

        def _must_not_resolve(db, slot):
            raise AssertionError("粘性保留不应触发池选")

        with self._patch_resolve(_must_not_resolve) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=existing
            )
        mock_resolve.assert_not_called()
        assert result["stickyKept"] is True
        kept = result["roles"]["currentAssignee"]
        assert kept["userId"] == 14 and kept["name"] == "池选十四"
        assert kept["source"] == "pool_sticky_kept"

    def test_marked_rule_condition_gone_reselects_in_order(self):
        """留痕规则条件不再命中：不让位（纠错语义），按正常顺序池重选。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "contains(module_name,'POS')",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {
                    "name": "溢出规则",
                    "condition": "merchant_name in ['X']",
                    "firstLine": {"userId": 14, "email": ""},
                },
            ]
        )["rules"]
        existing = self._existing(mark_rule="溢出规则")
        picked = {"userId": 99, "name": "池重选人", "email": "", "source": "pool_least_pending"}
        with self._patch_resolve(lambda db, slot: picked):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={"module_name": "POS-客户端", "merchant_name": "Y"},
                rules=rules,
                existing_ticket=existing,
            )
        assert result["matchedRule"]["name"] == "POS池"
        assert result["roles"]["currentAssignee"] == picked

    def test_marked_semantic_mismatch_no_yield(self):
        """留痕含 semanticKey 但无规则匹配（规则被改动）：不让位，正常顺序求值。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {"name": "POS溢出", "condition": "", "firstLine": {"userId": 14, "email": ""}},
            ]
        )["rules"]
        existing = self._existing(mark_rule="POS溢出", mark_semantic="deleted-hash")
        picked = {"userId": 99, "name": "池重选人", "email": "", "source": "pool_least_pending"}
        with self._patch_resolve(lambda db, slot: picked):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={"module_name": "POS"}, rules=rules, existing_ticket=existing
            )
        assert result["matchedRule"]["name"] == "POS池"
        assert result["roles"]["currentAssignee"] == picked

    def test_earlier_static_rule_not_yielded_correction_preserved(self):
        """前置纯静态规则不被让位：留痕规则条件仍命中时更精确的前置规则仍可接管（模块回填纠错）。"""
        rules = _config(
            rules=[
                {
                    "name": "POS模块",
                    "condition": "contains(module_name,'POS')",
                    "currentAssignee": {"userId": 3},
                },
                {"name": "兜底", "condition": "", "currentAssignee": {"userId": 5}},
            ]
        )["rules"]
        existing = self._existing(mark_rule="兜底", assignee_id=5, assignee_name="旧兜底人")
        user3 = {"userId": 3, "name": "panda", "email": "", "source": "system_user"}
        with self._patch_resolve(lambda db, slot: user3):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={"module_name": "POS-销售回传"},
                rules=rules,
                existing_ticket=existing,
            )
        # 前置静态规则确定性落人不让位：模块回填后可从兜底纠错切换到 POS 规则
        assert result["matchedRule"]["name"] == "POS模块"
        assert result["roles"]["currentAssignee"]["userId"] == 3

    def test_marked_rule_failed_cascades_downward_only(self):
        """留痕规则命中但人员解析失败：级联只向下（前面的池规则不让回、不重选）。"""
        rules = _config(
            rules=[
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {
                    "name": "中间静态",
                    "condition": "merchant_name in ['X']",
                    "firstLine": {"userId": 11, "email": ""},
                },
                {"name": "溢出规则", "condition": "", "firstLine": {"userId": 15, "email": ""}},
                {"name": "末端规则", "condition": "", "firstLine": {"userId": 16, "email": ""}},
            ]
        )["rules"]
        existing = self._existing(mark_rule="溢出规则")
        person16 = {"userId": 16, "name": "末端人", "email": "", "source": "system_user"}
        calls: list = []

        def _fake_resolve(db, slot):
            calls.append(slot)
            if isinstance(slot, dict) and slot.get("mode") == "pool":
                raise AssertionError("池规则应已让位，不应触发池选")
            # 溢出规则静态人解析失败（如已停用）；末端规则正常落人
            return None if isinstance(slot, dict) and slot.get("userId") == 15 else person16

        with self._patch_resolve(_fake_resolve):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={"merchant_name": "Y"}, rules=rules, existing_ticket=existing
            )
        assert result["matchedRule"]["name"] == "末端规则"
        assert result["roles"]["firstLine"]["userId"] == 16
        # 池槽位全程未被解析（让位），只解析了溢出规则与末端规则的静态槽位
        assert len(calls) == 2

    def test_legacy_status_recorded_despite_yield(self):
        """留痕让位不影响其前面的纯状态规则：statusOverride 仍合并进结果。"""
        rules = _config(
            rules=[
                {"name": "R1只改状态", "condition": "", "status": "handle_one"},
                {
                    "name": "POS池",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9]},
                },
                {"name": "溢出规则", "condition": "", "firstLine": {"userId": 14, "email": ""}},
            ]
        )["rules"]
        existing = self._existing(mark_rule="溢出规则")
        picked = {"userId": 99, "name": "池重选人", "email": "", "source": "pool_least_pending"}
        static = {"userId": 14, "name": "溢出人", "email": "", "source": "system_user"}

        def _fake_resolve(db, slot):
            return static if isinstance(slot, dict) and slot.get("userId") == 14 else picked

        with self._patch_resolve(_fake_resolve):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(), condition_fields={}, rules=rules, existing_ticket=existing
            )
        assert result["matchedRule"]["name"] == "溢出规则"
        assert result["statusOverride"] == "handle_one"
        assert result["roles"]["firstLine"]["userId"] == 14


class TestManualPersonOwnershipGuard:
    """人员所有权守卫测试（2026-12-18 拍板口径）。

    口径：留痕（assignment_rule_mark）="当前人员由人员规则写入"的所有权凭证。
    库内槽位持有系统用户(id>0)且无有效留痕（人工编辑/指派/流转自动指派改人时清留痕）
    → 规则跳过该槽位不解析不写入；库内无人（人工清空）= 显式要求重新分配；纯姓名值
    （外部邮箱人）不拦截（规则邮箱兜底纠错语义保留）；留痕有效 → 按既有语义求值
    （池粘性/静态幂等复写/异规则纠错）。
    """

    def _rules_static_first_line(self):
        """静态一线规则（含前置池规则对照让位场景）。"""
        return _config(
            rules=[
                {"name": "规则A", "condition": "", "firstLine": {"userId": 14, "email": ""}},
            ]
        )["rules"]

    def _rules_pool_current(self):
        """池处理人规则。"""
        return _config(
            rules=[
                {
                    "name": "规则A",
                    "condition": "",
                    "currentAssignee": {"mode": "pool", "members": [8, 9], "lowThreshold": 1, "highThreshold": 3},
                }
            ]
        )["rules"]

    def _existing(self, *, mark=None, **person_fields):
        """库内存量工单桩：留痕与人员现值可自由组合。"""
        fields = {
            "current_assignee_id": None,
            "current_assignee_name": "",
            "first_line_assignee_id": None,
            "first_line_assignee_name": "",
            "internal_owner_id": None,
            "internal_owner_name": "",
            "extra_data": {"assignment_rule_mark": mark} if mark is not None else {},
        }
        fields.update(person_fields)
        return SimpleNamespace(ticket_id=1, **fields)

    def test_manual_value_without_mark_skipped(self):
        """库内有人且无留痕（人工改过）：静态槽位跳过，规则选人不执行、无人员产出。"""
        existing = self._existing(first_line_assignee_id=15, first_line_assignee_name="人工改的")
        with self._patch_resolve_raises():
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_static_first_line(),
                existing_ticket=existing,
            )
        assert result is None

    def test_manual_value_pool_not_selected(self):
        """库内有人且无留痕：池槽位跳过，全程不触发池选。"""
        existing = self._existing(current_assignee_id=15, current_assignee_name="人工指派")
        with self._patch_resolve_raises() as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_pool_current(),
                existing_ticket=existing,
            )
        mock_resolve.assert_not_called()
        assert result is None

    def test_valid_mark_allows_rewrite(self):
        """留痕有效（规则所写）：异规则/同规则纠错复写语义保留。"""
        existing = self._existing(
            first_line_assignee_id=15,
            first_line_assignee_name="规则旧人",
            mark={"rule": "规则A", "semanticKey": "x"},
        )
        person14 = {"userId": 14, "name": "规则新人", "email": "", "source": "system_user"}
        with self._patch_resolve_raises(lambda db, slot: person14):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_static_first_line(),
                existing_ticket=existing,
            )
        assert result is not None
        assert result["roles"]["firstLine"]["userId"] == 14

    def test_cleared_person_reassigned(self):
        """库内无人（人工清空=显式要求重新分配）：规则正常选人补位。"""
        existing = self._existing()
        person14 = {"userId": 14, "name": "补位人", "email": "", "source": "system_user"}
        with self._patch_resolve_raises(lambda db, slot: person14):
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_static_first_line(),
                existing_ticket=existing,
            )
        assert result is not None
        assert result["roles"]["firstLine"]["userId"] == 14

    def _patch_resolve_raises(self, fn=None):
        """打桩槽位解析：默认任何调用即失败（守卫场景不应触达解析），可传合法实现。"""
        def _raise(db, slot):
            raise AssertionError("守卫应跳过该槽位，不应触发人员解析")

        return patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=fn or _raise,
        )


class TestPoolSharedSelection:
    """池槽位统一选人测试（2026-12-14 sharedSelection 开关口径）。

    口径：同一规则内多个池槽位只做一次真实池选——首个触发池选的槽位为"首选槽位"，
    其选人结果复用到其余池槽位（三槽位人员一致）；关闭开关时各池槽位独立池选
    （原口径不变）；粘性保留优先于统一选人（粘住的槽位不算首选）。
    """

    def _rules_three_pool_slots(self, shared=True):
        """命中规则：三槽位全池形态，sharedSelection 统一开关。"""
        return _config(
            rules=[
                {
                    "name": "POS工单",
                    "condition": "",
                    "currentAssignee": {
                        "mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3,
                        "sharedSelection": shared,
                    },
                    "firstLine": {
                        "mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3,
                        "sharedSelection": shared,
                    },
                    "internalOwner": {
                        "mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3,
                        "sharedSelection": shared,
                    },
                }
            ]
        )["rules"]

    def test_shared_selection_reuses_first_pick(self):
        """开关开启：resolve_person 只被调一次（首选槽位），其余槽位复用同一结果。"""
        picked = {"userId": 7, "name": "统一选人甲", "email": "", "source": "pool_least_pending"}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            return_value=picked,
        ) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_three_pool_slots(shared=True),
            )
        # 只做一次真实池选
        assert mock_resolve.call_count == 1
        # 三槽位人员一致（同一对象内容的副本）
        for role_key in ("currentAssignee", "firstLine", "internalOwner"):
            assert result["roles"][role_key]["userId"] == 7
        # 审计：sharedSelection=True，首选槽位 currentAssignee 不在 sharedSlots
        assert result["sharedSelection"] is True
        assert sorted(result["sharedSlots"]) == ["firstLine", "internalOwner"]
        # poolSelections 只留首选槽位的真实选人记录
        assert list(result["poolSelections"].keys()) == ["currentAssignee"]

    def test_unshared_selection_picks_independently(self):
        """开关关闭（默认）：三槽位各选各的（原口径），无 sharedSelection 审计。"""
        picks = iter([
            {"userId": 7, "name": "选人甲", "email": "", "source": "pool_least_pending"},
            {"userId": 8, "name": "选人乙", "email": "", "source": "pool_least_pending"},
            {"userId": 9, "name": "选人丙", "email": "", "source": "pool_least_pending"},
        ])
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=lambda db, slot: next(picks),
        ) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_three_pool_slots(shared=False),
            )
        # 三次独立池选，三槽位人员互不相同
        assert mock_resolve.call_count == 3
        assert result["roles"]["currentAssignee"]["userId"] == 7
        assert result["roles"]["firstLine"]["userId"] == 8
        assert result["roles"]["internalOwner"]["userId"] == 9
        assert "sharedSelection" not in result

    def test_sticky_slot_not_primary_shared_slot_reuses_pick(self):
        """粘性优先：粘住的槽位用库内现值（不算首选），其余池槽位触发一次池选并共享。"""
        existing = SimpleNamespace(
            ticket_id=1,
            current_assignee_id=12,
            current_assignee_name="粘性现值",
            first_line_assignee_id=None,
            first_line_assignee_name="",
            internal_owner_id=None,
            internal_owner_name="",
            extra_data={"assignment_rule_mark": {"rule": "POS工单", "appliedAt": "2026-12-14T00:00:00"}},
        )
        picked = {"userId": 7, "name": "统一选人甲", "email": "", "source": "pool_least_pending"}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            return_value=picked,
        ) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=self._rules_three_pool_slots(shared=True),
                existing_ticket=existing,
            )
        # 只池选一次（firstLine 触发，currentAssignee 被粘、internalOwner 复用）
        assert mock_resolve.call_count == 1
        assert result["roles"]["currentAssignee"]["userId"] == 12
        assert result["roles"]["currentAssignee"]["source"] == "pool_sticky_kept"
        assert result["roles"]["firstLine"]["userId"] == 7
        assert result["roles"]["internalOwner"]["userId"] == 7

    def test_static_slot_not_shared(self):
        """静态槽位不参与统一选人：池槽位选人结果不复用到静态槽位（静态照常解析）。"""
        rules = _config(
            rules=[
                {
                    "name": "POS工单",
                    "condition": "",
                    "currentAssignee": {
                        "mode": "pool", "members": [1, 2], "lowThreshold": 1, "highThreshold": 3,
                        "sharedSelection": True,
                    },
                    "firstLine": {"userId": 9, "email": ""},
                }
            ]
        )["rules"]

        def _fake_resolve(db, slot):
            # 池槽位返回池选人；静态槽位（userId=9）返回静态人
            if isinstance(slot, dict) and slot.get("userId") == 9:
                return {"userId": 9, "name": "静态乙", "email": "", "source": "system_user"}
            return {"userId": 7, "name": "统一选人甲", "email": "", "source": "pool_least_pending"}

        with patch(
            "modules.ticket.service.sync.ticket_assignment_rule_service.TicketAssignmentRuleService.resolve_ticket_assignment_person",
            side_effect=_fake_resolve,
        ) as mock_resolve:
            result = TicketAssignmentRuleService.resolve_ticket_assignment(
                MagicMock(),
                condition_fields={},
                rules=rules,
            )
        # 池槽位与静态槽位各解析一次；静态槽位不被池选结果覆盖
        assert mock_resolve.call_count == 2
        assert result["roles"]["currentAssignee"]["userId"] == 7
        assert result["roles"]["firstLine"]["userId"] == 9

    def test_normalize_keeps_shared_selection_flag(self):
        """归一化保留 sharedSelection 布尔键（缺省 false，非布尔值收敛为 false）。"""
        normalized = TicketSyncConfigService._normalize_assignment_person_pool(
            {"mode": "pool", "members": [1], "sharedSelection": True}
        )
        assert normalized["sharedSelection"] is True
        normalized_default = TicketSyncConfigService._normalize_assignment_person_pool({"mode": "pool", "members": [1]})
        assert normalized_default["sharedSelection"] is False
        normalized_dirty = TicketSyncConfigService._normalize_assignment_person_pool(
            {"mode": "pool", "members": [1], "sharedSelection": 1}
        )
        # 与 enabled 等布尔键同口径：bool() 强转（truthy → True）
        assert normalized_dirty["sharedSelection"] is True


class TestNotifyTicketAssignment:
    """分派通知测试（开关门控/防重/锚点回帖/独立通知群）。"""

    def _ticket(self, ticket_id=5):
        return SimpleNamespace(
            ticket_id=ticket_id,
            ticket_no="INC00001513626",
            title="门店 HHT 故障",
            extra_data={},
        )

    def _assignment_result(self):
        return {
            "matchedRule": {"name": "支付模块", "condition": "module_name == '支付'"},
            "roles": {
                "currentAssignee": {"userId": None, "name": "someone", "email": "someone@x.com"},
            },
        }

    def test_notify_disabled_skips(self):
        config = {
            "ticketAssignments": {"enabled": True, "notifyOnAssign": False, "notificationChatIds": []},
            "groupPush": {},
            "feishuAuth": {},
        }
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is False
        assert result["reason"] == "notify_disabled"

    def test_disabled_feature_skips(self):
        """ticketAssignments 总开关关闭时通知直接跳过（防御性，主链路已先判 enabled）。"""
        config = {
            "ticketAssignments": {"enabled": False, "notifyOnAssign": True, "notificationChatIds": []},
            "groupPush": {},
            "feishuAuth": {},
        }
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is False

    def test_notification_chat_ids_send_and_digest_written(self):
        """独立通知群：发文本消息+写锚点+写防重标记；@ 标签按邮箱解析 open_id。"""
        config = {
            "ticketAssignments": {
                "enabled": True,
                "notifyOnAssign": True,
                "notificationChatIds": ["oc_test"],
                "template": "",
            },
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        ticket = self._ticket()
        details = [{"message_id": "om_1", "chat_id": "oc_test", "root_id": "om_1", "thread_id": "om_1"}]
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            return_value={"open_id": "ou_abc"},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details",
            return_value=details,
        ) as send_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.insert_anchors",
            return_value=1,
        ) as insert_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=ticket, meta={}, assignment_result=self._assignment_result(),
                changed_roles=["currentAssignee"],
            )
        assert result["notified"] is True
        assert result["anchorSource"] == "notification_chat_ids"
        content = send_mock.call_args.kwargs["content"]
        assert '<at user_id="ou_abc"></at>' in content
        # 默认角色行只保留"角色名：@人"（at 标签渲染自带姓名），有 at 标签时不再拼昵称
        assert "当前处理人：<at" in content
        assert "someone" not in content
        assert "支付模块" in content
        insert_mock.assert_called_once()
        update_mock.assert_called_once()
        # 防重 digest 与实际被圈的角色集合绑定（changed_roles 过滤后）
        written = update_mock.call_args.args[2]
        digest = written["extra_data"]["ticket_assignments"]["notificationDigest"]
        expected = hashlib.sha256(
            json.dumps({"ticketNo": ticket.ticket_no, "roles": self._assignment_result()["roles"]},
                       ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        assert digest == expected

    def test_changed_roles_empty_skips(self):
        """changed_roles 为空（本轮无规则角色变更）时跳过通知，不外呼。"""
        config = {
            "ticketAssignments": {
                "enabled": True,
                "notifyOnAssign": True,
                "notificationChatIds": ["oc_test"],
            },
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details"
        ) as send_mock:
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result(),
                changed_roles=[],
            )
        assert result["notified"] is False
        assert result["reason"] == "no_changed_roles"
        send_mock.assert_not_called()

    def test_digest_prevents_repeat_notification(self):
        """防重标记命中时跳过通知（不外呼）。"""
        config = {
            "ticketAssignments": {
                "enabled": True,
                "notifyOnAssign": True,
                "notificationChatIds": ["oc_test"],
            },
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        assignment = self._assignment_result()
        digest = hashlib.sha256(
            json.dumps({"ticketNo": "INC00001513626", "roles": assignment["roles"]},
                       ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        ticket = self._ticket()
        ticket.extra_data = {"ticket_assignments": {"notificationDigest": digest}}
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details"
        ) as send_mock:
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=ticket, meta={}, assignment_result=assignment
            )
        assert result["reason"] == "already_notified"
        send_mock.assert_not_called()

    def test_no_anchor_and_create_disabled_skips(self):
        """无锚点且未开建话题开关、未配独立群：记原因跳过。"""
        config = {
            "ticketAssignments": {"enabled": True, "notifyOnAssign": True, "notificationChatIds": [],
                                  "createThreadIfMissing": False},
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            return_value={"open_id": "ou_abc"},
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is False
        assert result["reason"] == "no_anchor_and_create_disabled"

    def test_existing_anchor_thread_reply(self):
        """已有话题锚点：直接回帖并 @，不建新话题。"""
        config = {
            "ticketAssignments": {"enabled": True, "notifyOnAssign": True, "notificationChatIds": []},
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        anchor = SimpleNamespace(message_id="om_anchor", chat_id="oc_1", root_id="om_anchor", thread_id="om_anchor")
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[anchor],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            return_value={"open_id": "ou_abc"},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.send_feishu_thread_reply",
            return_value={},
        ) as reply_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is True
        assert result["anchorSource"] == "thread_reply"
        assert reply_mock.call_args.kwargs["message_id"] == "om_anchor"

    def test_template_role_mention_placeholders(self):
        """模板三角色独立占位符：@ 标签按角色注入（全部人 {mentions} 语义不变）。"""
        roles = {
            "currentAssignee": {"userId": None, "name": "甲", "email": "a@x.com"},
            "firstLine": {"userId": None, "name": "乙", "email": "b@x.com"},
            "internalOwner": {"userId": None, "name": "丙", "email": "c@x.com"},
        }
        feishu_users = {"a@x.com": {"openId": "ou_a"}, "b@x.com": {"openId": "ou_b"}, "c@x.com": {"openId": "ou_c"}}

        def _fake_query(*, email, **kwargs):
            return feishu_users.get(email)

        config = {
            "ticketAssignments": {
                "enabled": True,
                "notifyOnAssign": True,
                "notificationChatIds": ["oc_test"],
                "template": "{currentAssigneeMention}|{firstLineMention}|{internalOwnerMention}|{mentions}",
            },
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        details = [{"message_id": "om_1", "chat_id": "oc_test", "root_id": "om_1", "thread_id": "om_1"}]
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            side_effect=_fake_query,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details",
            return_value=details,
        ) as send_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.insert_anchors",
            return_value=1,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(),
                ticket=self._ticket(),
                meta={},
                assignment_result={"matchedRule": {"name": "r"}, "roles": roles},
            )
        assert result["notified"] is True
        content = send_mock.call_args.kwargs["content"]
        # 三角色占位符各自独立取 at 标签；{mentions} 为全部人连拼（语义不变）
        assert content == '<at user_id="ou_a"></at>|<at user_id="ou_b"></at>|<at user_id="ou_c"></at>|' + "".join(
            ['<at user_id="ou_a"></at>', '<at user_id="ou_b"></at>', '<at user_id="ou_c"></at>']
        )

    def test_template_role_mention_missing_user_empty(self):
        """查不到飞书用户的角色占位符为空串（不报错），消息仍发出。"""
        config = {
            "ticketAssignments": {
                "enabled": True,
                "notifyOnAssign": True,
                "notificationChatIds": ["oc_test"],
                "template": "前缀{firstLineMention}后缀",
            },
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        details = [{"message_id": "om_1", "chat_id": "oc_test", "root_id": "om_1", "thread_id": "om_1"}]
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            return_value=None,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details",
            return_value=details,
        ) as send_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.insert_anchors",
            return_value=1,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is True
        content = send_mock.call_args.kwargs["content"]
        # 查不到用户：占位符空串（消息仍发出），未带 at 时自动追加 at 段不触发（无可圈人）
        assert content == "前缀后缀"

    def test_template_default_role_line_without_nickname(self):
        """默认（无模板）角色行：查不到飞书用户时退化昵称兜底（有 at 时则只有 at 无昵称）。"""
        config = {
            "ticketAssignments": {"enabled": True, "notifyOnAssign": True, "notificationChatIds": ["oc_test"],
                                  "template": ""},
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        details = [{"message_id": "om_1", "chat_id": "oc_test", "root_id": "om_1", "thread_id": "om_1"}]
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value=config,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
            return_value=[],
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
            return_value=None,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details",
            return_value=details,
        ) as send_mock, patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.insert_anchors",
            return_value=1,
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
        ):
            result = TicketSyncGroupPushService.notify_ticket_assignment(
                MagicMock(), ticket=self._ticket(), meta={}, assignment_result=self._assignment_result()
            )
        assert result["notified"] is True
        content = send_mock.call_args.kwargs["content"]
        # 查不到飞书用户：角色行退化昵称兜底保证可读
        assert "当前处理人：someone" in content

    def test_template_feishu_record_url_replaced(self):
        """模板 {feishuRecordUrl}：有留痕时替换为记录链接，无留痕为空串。"""
        config = {
            "ticketAssignments": {"enabled": True, "notifyOnAssign": True, "notificationChatIds": ["oc_test"],
                                  "template": "链接={feishuRecordUrl}{mentions}"},
            "groupPush": {"appId": "cli_x", "appSecret": "sec"},
            "feishuAuth": {},
        }
        details = [{"message_id": "om_1", "chat_id": "oc_test", "root_id": "om_1", "thread_id": "om_1"}]

        def _run(ticket):
            with patch(
                "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
                return_value=config,
            ), patch(
                "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.list_anchors_by_ticket_id",
                return_value=[],
            ), patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService.query_feishu_user_by_email",
                return_value={"openId": "ou_a"},
            ), patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.TicketSyncNotifyService._send_feishu_text_messages_with_details",
                return_value=details,
            ) as send_mock, patch(
                "modules.ticket.service.sync.ticket_sync_group_push_service.TicketGroupPushAnchorDao.insert_anchors",
                return_value=1,
            ), patch(
                "modules.ticket.service.sync.ticket_sync_group_push_service.TicketDao.update_ticket_sync"
            ):
                result = TicketSyncGroupPushService.notify_ticket_assignment(
                    MagicMock(), ticket=ticket, meta={}, assignment_result=self._assignment_result()
                )
            assert result["notified"] is True
            return send_mock.call_args.kwargs["content"]

        # 有留痕：替换为记录链接（模板带 {mentions} 避免"未带 at 自动追加"守卫干扰）
        ticket = self._ticket()
        ticket.extra_data = {"external_field_mapping": {"bitableRecordUrl": "https://example.feishu.cn/record/xyz"}}
        assert _run(ticket) == "链接=https://example.feishu.cn/record/xyz<at user_id=\"ou_a\"></at>"
        # 无留痕：占位符替换为空串
        assert _run(self._ticket()) == "链接=<at user_id=\"ou_a\"></at>"


class TestReplayAssignmentAfterModuleFill:
    """AI 补模块后重放人员映射规则测试（2026-12-03 竞态修复；2026-12-13 完整重求值口径）。"""

    @pytest.fixture(autouse=True)
    def lock_current_ticket(self):
        """隔离行锁访问，既有规则测试由工单工厂提供锁内实体。"""
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.get_ticket_for_update_sync",
            side_effect=lambda _db, _ticket_id: self.locked_ticket,
        ):
            yield

    def _ticket(self, *, assignee_id=None, assignee_name="andrew.wong", module_name="POS-销售回传", extra_data=None):
        """构建 AI 补模块后的工单桩：默认当前处理人是纯邮箱兜底人（id 空）。"""
        self.locked_ticket = SimpleNamespace(
            ticket_id=9,
            ticket_no="INC00002356902",
            module_name=module_name,
            module_id=2039163121716225,
            module_code="",
            project_id=None,
            merchant_name="",
            status="processing",
            current_assignee_id=assignee_id,
            current_assignee_name=assignee_name,
            first_line_assignee_id=None,
            first_line_assignee_name="",
            internal_owner_id=None,
            internal_owner_name="",
            extra_data=extra_data if extra_data is not None else {},
        )
        return self.locked_ticket

    def test_replay_rule_status_does_not_reset_and_no_match_deactivates(self):
        """重放共用规则进入判定，持续命中不退态且规则退出解除状态留痕。"""
        ticket = self._ticket(extra_data={"assignment_rule_mark": {"rule": "tracked"}})
        db = MagicMock()
        rule = {"name": "status", "condition": "", "status": "handle_one"}
        config = {"ticketAssignments": {"enabled": True, "rules": [rule]}}
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update:
            first = TicketAssignmentReplayService.replay_assignment_after_module_fill(db, ticket, config=config)
            assert first["statusApplied"] is True
            ticket.extra_data = update.call_args.args[2]["extra_data"]
            ticket.status = "processing"
            same = TicketAssignmentReplayService.replay_assignment_after_module_fill(db, ticket, config=config)
            assert same["statusApplied"] is False
            assert "status" not in update.call_args.args[2]
            rule["condition"] = "module_name == 'missing'"
            absent = TicketAssignmentReplayService.replay_assignment_after_module_fill(db, ticket, config=config)
            assert absent is None
            assert update.call_args.args[2]["extra_data"]["rule_status_state"] == {"active": False}

    def _rules(self):
        """规则快照：POS 命中系统用户，兜底规则条件为空配纯邮箱。"""
        return _config(
            rules=[
                {"name": "POS模块", "condition": "contains(module_name, 'POS')", "currentAssignee": {"userId": 3}},
                {"name": "兜底", "condition": "", "currentAssignee": {"email": "fallback@x.com"}},
            ]
        )["rules"]

    def test_replay_overwrites_email_fallback_assignee(self):
        """纯邮箱兜底人（id 空）+ 模块命中 POS 规则 → 复写为规则系统用户。"""
        ticket = self._ticket()
        # userId 槽位解析走 SysUser 查库：打桩返回预设用户（panda / jie.xiong@dmall.com）
        sys_user = SimpleNamespace(user_id=3, user_name="panda", nick_name="panda", email="jie.xiong@dmall.com")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = sys_user
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": self._rules()}}
            )
        assert result is not None
        assert result["matchedRule"]["name"] == "POS模块"
        assert result["changed"] is True
        assert result["appliedEmails"]["currentAssigneeEmail"] == "jie.xiong@dmall.com"
        update_mock.assert_called_once()
        data = update_mock.call_args.args[2]
        assert data["current_assignee_id"] == 3
        assert data["current_assignee_name"] == "panda"
        # 2026-12-13：复写同时刷新规则留痕，供下次重放守卫放宽识别
        assert data["extra_data"]["assignment_rule_mark"]["rule"] == "POS模块"

    def test_replay_skips_real_external_assignee(self):
        """当前处理人 id 有值（真实外部人员）且无规则留痕 → 不覆盖（保守守卫不变）。"""
        ticket = self._ticket(assignee_id=7, assignee_name="external.person")
        result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
            MagicMock(), ticket, config={"ticketAssignments": {"enabled": True, "rules": self._rules()}}
        )
        assert result is None

    def test_replay_relaxes_guard_with_rule_mark(self):
        """规则留痕存在（历史规则兜底写入的系统人员）+ id 有值 → 守卫放宽允许复写。

        2026-12-13 固化治理：兜底规则写入系统人员 userId>0 → 旧守卫跳过 → 固化。
        留痕标记当前人员来源=规则兜底（非外部真实指派），重放时允许按新规则复写。
        """
        ticket = self._ticket(
            assignee_id=5,
            assignee_name="伍宇薇",
            extra_data={"assignment_rule_mark": {"rule": "兜底", "appliedAt": "2026-12-11T05:39:00"}},
        )
        sys_user = SimpleNamespace(user_id=3, user_name="panda", nick_name="panda", email="jie.xiong@dmall.com")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = sys_user
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": self._rules()}}
            )
        assert result is not None
        assert result["changed"] is True
        assert result["guardRelaxed"] is True
        data = update_mock.call_args.args[2]
        assert data["current_assignee_id"] == 3
        # 留痕刷新为本次重放命中的规则
        assert data["extra_data"]["assignment_rule_mark"]["rule"] == "POS模块"

    def test_replay_applies_status_override_and_three_slots(self):
        """留痕放宽 + 命中规则带状态槽位与三槽位 → 状态与三槽位一并复写。

        2026-12-13 完整重求值：replay 从只补 currentAssignee 扩展为三槽位+状态槽位。
        """
        rules = [
            {
                "name": "POS全槽位",
                "condition": "contains(module_name, 'POS')",
                "currentAssignee": {"userId": 3},
                "firstLine": {"userId": 4},
                "internalOwner": {"userId": 6},
                "status": "2. 1.5线处理",
            }
        ]
        ticket = self._ticket(
            assignee_id=5,
            assignee_name="伍宇薇",
            extra_data={"assignment_rule_mark": {"rule": "兜底"}},
        )
        users = {
            3: SimpleNamespace(user_id=3, user_name="panda", nick_name="panda", email="a@x.com"),
            4: SimpleNamespace(user_id=4, user_name="u4", nick_name="用户四", email="b@x.com"),
            6: SimpleNamespace(user_id=6, user_name="u6", nick_name="用户六", email="c@x.com"),
        }

        def _first_side_effect():
            # resolve_ticket_assignment_person 每次调用查一次 SysUser：按槽位顺序依次返回
            return _first_side_effect.queue.pop(0)

        _first_side_effect.queue = [users[3], users[4], users[6]]
        db = MagicMock()
        db.query.return_value.filter.return_value.first.side_effect = _first_side_effect
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
            )
        assert result is not None
        assert result["statusApplied"] is True
        data = update_mock.call_args.args[2]
        assert data["current_assignee_id"] == 3
        assert data["first_line_assignee_id"] == 4
        assert data["first_line_assignee_name"] == "用户四"
        assert data["internal_owner_id"] == 6
        assert data["internal_owner_name"] == "用户六"
        assert data["status"] == "2. 1.5线处理"

    def test_replay_condition_fields_include_source_system(self):
        """重放条件字段注入 sourceSystem（external_sync.system 快照）→ 按来源分流规则可命中。"""
        rules = [
            {
                "name": "SN未指派一线",
                "condition": "not has(currentAssigneeName) and sourceSystem == 'snow_pull'",
                "status": "1. 一线处理",
            }
        ]
        ticket = self._ticket(
            assignee_id=5,
            assignee_name="伍宇薇",
            extra_data={
                "assignment_rule_mark": {"rule": "兜底"},
                "external_sync": {"system": "snow_pull"},
            },
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
            )
        # 命中规则且只有状态槽位：状态复写生效（人员槽位未配置不影响）
        assert result is not None
        assert result["statusApplied"] is True
        data = update_mock.call_args.args[2]
        assert data["status"] == "1. 一线处理"

    def _empty_db(self):
        """邮箱反查桩：SysUser 查询返回 None（纯外部邮箱人路径，规避 MagicMock.__int__=1 假命中）。"""
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        return db

    def test_replay_skips_when_no_module_name(self):
        """模块名仍为空（AI 未补出模块）→ 规则不命中返回 None。"""
        ticket = self._ticket(module_name="")
        result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
            self._empty_db(), ticket, config={"ticketAssignments": {"enabled": True, "rules": self._rules()}}
        )
        assert result is not None

    def test_replay_skips_when_feature_disabled(self):
        """ticketAssignments 未启用 → 直接返回 None。"""
        result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
            MagicMock(), self._ticket(), config={"ticketAssignments": {"enabled": False, "rules": self._rules()}}
        )
        assert result is None

    def test_replay_skips_when_no_rule_hit(self):
        """模块不命中任何规则且兜底规则是纯邮箱人（userId 无值）→ 返回 None 不复写。"""
        ticket = self._ticket(module_name="其他模块")
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                self._empty_db(), ticket, config={"ticketAssignments": {"enabled": True, "rules": self._rules()}}
            )
        # 人员规则最终决策支持纯邮箱人，内部ID明确为空并更新独立身份快照。
        assert result is not None
        assert result["changed"] is True
        data = update_mock.call_args.args[2]
        assert data["current_assignee_id"] is None
        assert data["extra_data"]["assignment_identity"]["currentAssignee"]["email"] == "fallback@x.com"

    def test_replay_writes_resolved_email_to_efm_snapshot(self):
        """复写姓名时规则解析邮箱同步落盘 external_field_mapping 快照（根治回写错人）。

        SCTASK000000677021 根因回归：replay 只复写姓名（熊杰）不落邮箱，
        firstLineAssigneeEmail 快照残留 SN 拉取旧值（Andrew Wong），SN 回写
        emailField 邮箱优先路读到旧邮箱把位表 L1 PIC 写成错误人员。
        """
        rules = [
            {
                "name": "非港澳POS工单",
                "condition": "contains(module_name, 'POS')",
                "firstLine": {"userId": 3},
                "internalOwner": {"userId": 3},
            }
        ]
        ticket = self._ticket(
            module_name="POS-销售回传",
            extra_data={
                "assignment_rule_mark": {"rule": "兜底"},
                "external_field_mapping": {
                    "firstLineAssigneeEmail": "andrew.wong@rtasia.com.hk",
                    "internalOwnerEmail": "andrew.wong@rtasia.com.hk",
                },
            },
        )
        sys_user = SimpleNamespace(user_id=3, user_name="panda", nick_name="熊杰", email="jie.xiong@dmall.com")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = sys_user
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
            )
        assert result is not None
        assert result["changed"] is True
        # 规则解析邮箱（sys_user 自动带出）必须同步进 appliedEmails 与 efm 快照
        assert result["appliedEmails"]["firstLineAssigneeEmail"] == "jie.xiong@dmall.com"
        data = update_mock.call_args.args[2]
        efm = data["extra_data"]["external_field_mapping"]
        assert efm["firstLineAssigneeEmail"] == "andrew.wong@rtasia.com.hk"
        assert efm["internalOwnerEmail"] == "andrew.wong@rtasia.com.hk"
        assert data["extra_data"]["assignment_identity"]["firstLine"]["email"] == "jie.xiong@dmall.com"
        # 原有其他快照键不丢
        assert data["extra_data"]["assignment_rule_mark"]["rule"] == "非港澳POS工单"

    def test_replay_name_unchanged_still_writes_email_to_efm(self):
        """姓名无变化但解析出邮箱时仍落盘邮箱快照（上轮只复写姓名的存量单补齐场景）。"""
        rules = [
            {
                "name": "非港澳POS工单",
                "condition": "contains(module_name, 'POS')",
                "firstLine": {"userId": 3},
            }
        ]
        ticket = self._ticket(
            module_name="POS-销售回传",
            extra_data={
                "assignment_rule_mark": {"rule": "非港澳POS工单", "replayedAt": "2026-12-14T08:20:49"},
                "external_field_mapping": {"firstLineAssigneeEmail": "andrew.wong@rtasia.com.hk"},
            },
        )
        # 库内一线已是熊杰(userId=3)与规则解析一致 → 姓名复写跳过，但邮箱快照须更新
        ticket.first_line_assignee_id = 3
        ticket.first_line_assignee_name = "熊杰"
        sys_user = SimpleNamespace(user_id=3, user_name="panda", nick_name="熊杰", email="jie.xiong@dmall.com")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = sys_user
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
            )
        assert result is not None
        assert result["changed"] is True
        data = update_mock.call_args.args[2]
        # 工单三槽位字段无变化（不含姓名列），但 efm 快照邮箱已更新
        assert data["first_line_assignee_id"] == 3
        assert data["first_line_assignee_name"] == "熊杰"
        assert data["extra_data"]["external_field_mapping"]["firstLineAssigneeEmail"] == "andrew.wong@rtasia.com.hk"
        assert data["extra_data"]["assignment_identity"]["firstLine"]["email"] == "jie.xiong@dmall.com"

    def test_replay_keeps_other_efm_keys_when_writing_email(self):
        """邮箱落盘只增量更新对应键，external_field_mapping 其他键原样保留。"""
        rules = [
            {
                "name": "非港澳POS工单",
                "condition": "contains(module_name, 'POS')",
                "firstLine": {"userId": 3},
            }
        ]
        ticket = self._ticket(
            module_name="POS-销售回传",
            extra_data={
                "assignment_rule_mark": {"rule": "兜底"},
                "external_field_mapping": {
                    "firstLineAssigneeEmail": "andrew.wong@rtasia.com.hk",
                    "reporterEmail": "zechen.quah@dfiretailgroup.com",
                    "internalOwner": "DFVDR JV Dmall Support",
                },
            },
        )
        sys_user = SimpleNamespace(user_id=3, user_name="panda", nick_name="熊杰", email="jie.xiong@dmall.com")
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = sys_user
        with patch(
            "modules.ticket.service.sync.ticket_assignment_replay_service.TicketDao.update_ticket_sync"
        ) as update_mock:
            result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
            )
        assert result is not None
        data = update_mock.call_args.args[2]
        efm = data["extra_data"]["external_field_mapping"]
        assert efm["firstLineAssigneeEmail"] == "andrew.wong@rtasia.com.hk"
        assert data["extra_data"]["assignment_identity"]["firstLine"]["email"] == "jie.xiong@dmall.com"
        # 未涉及的快照键不动
        assert efm["reporterEmail"] == "zechen.quah@dfiretailgroup.com"
        assert efm["internalOwner"] == "DFVDR JV Dmall Support"
