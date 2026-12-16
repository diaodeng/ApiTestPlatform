"""圈人规则子服务单测：规则归一化、条件求值、目标解析、兜底与回退语义。"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from modules.ticket.service.sync.ticket_group_mention_rule_service import (
    HIT_STRATEGY_FIRST,
    TicketGroupMentionRuleService,
)


def _make_ticket(**overrides):
    """构造规则求值可用的工单对象：未显式指定的 Ticket 业务字段默认返回空值。"""

    class _TicketStub:
        """模拟 Ticket ORM：getattr 未命中业务字段时返回空值，保证全字段条件求值可用。"""

        def __init__(self, values: dict):
            self._values = values

        def __getattr__(self, item):
            # 只对业务字段兜底空值，双下划线魔法属性不拦截。
            if item.startswith("_") or item.startswith("__"):
                raise AttributeError(item)
            values = self.__dict__.get("_values", {})
            return values.get(item, "")

    values = {
        "ticket_id": 1,
        "ticket_no": "INC00000001",
        "ticket_url": "https://example.com/ticket/1",
        "title": "测试工单",
        "description": "描述",
        "merchant_name": "商户A",
        "module_id": 10,
        "module_name": "POS",
        "status": "2",
        "internal_priority": "P1",
        "severity": "S2",
        "source": "external_sync",
        "reporter_name": "张三",
        "extra_data": {"external_field_mapping": {}},
    }
    values.update(overrides)
    return _TicketStub(values)


def _db_without_users():
    """构造姓名查不到用户的 db mock（query 返回 first=None）。"""
    db = MagicMock()
    db.query.return_value.filter.return_value.order_by.return_value.first.return_value = None
    db.query.return_value.filter.return_value.first.return_value = None
    return db


class MentionRuleNormalizeTests(unittest.TestCase):
    """规则归一化测试。"""

    def test_normalize_rules_basic(self):
        """合法规则应保留，targets/fallbacks 归一化为结构化列表。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                {
                    "name": "P0圈A",
                    "condition": "internal_priority in ['P0','P1']",
                    "targets": [{"type": "fixed", "value": ["a@x.com"]}],
                    "fallbacks": [{"type": "field", "value": ["internal_owner_name"]}],
                }
            ]
        )
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["targets"][0]["value"], ["a@x.com"])
        self.assertEqual(rules[0]["fallbacks"][0]["value"], ["internal_owner_name"])

    def test_normalize_rules_drops_bad_condition(self):
        """条件语法错误的规则应被剔除（保存期拦截）。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                {"name": "坏规则", "condition": "status in [", "targets": [{"type": "fixed", "value": ["a@x.com"]}]},
                {"name": "好规则", "condition": "", "targets": [{"type": "fixed", "value": ["b@x.com"]}]},
            ]
        )
        self.assertEqual([r["name"] for r in rules], ["好规则"])

    def test_normalize_rules_strict_raises_on_bad_condition(self):
        """strict 模式下条件语法错误应抛 ValueError，并指明规则序号/名称与错误详情。"""
        with self.assertRaises(ValueError) as ctx:
            TicketGroupMentionRuleService.normalize_rules(
                [
                    {"name": "好规则", "condition": "", "targets": [{"type": "fixed", "value": ["a@x.com"]}]},
                    {
                        "name": "熊杰",
                        "condition": "merchant_name = 'Wellcome'",
                        "targets": [{"type": "fixed", "value": ["b@x.com"]}],
                    },
                ],
                strict=True,
            )
        message = str(ctx.exception)
        self.assertIn("第 2 条", message)
        self.assertIn("熊杰", message)
        self.assertIn("==", message)

    def test_normalize_rules_strict_keeps_valid_and_empty_condition(self):
        """strict 模式下合法条件与空条件都应正常保留。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                {
                    "name": "合法",
                    "condition": "internal_priority == 'P1'",
                    "targets": [{"type": "fixed", "value": ["a@x.com"]}],
                },
                {"name": "兜底", "condition": "", "targets": [{"type": "field", "value": ["internal_owner_name"]}]},
            ],
            strict=True,
        )
        self.assertEqual([r["name"] for r in rules], ["合法", "兜底"])

    def test_normalize_rules_strict_allows_non_syntax_eval_errors(self):
        """strict 模式下非语法类异常（如未知字段求值）应放行，运行期再兜底。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"name": "t", "condition": "not_a_real_field == 'x'",
              "targets": [{"type": "fixed", "value": ["a@x.com"]}]}],
            strict=True,
        )
        self.assertEqual(len(rules), 1)

    def test_normalize_rules_drops_empty_rule(self):
        """targets 与 fallbacks 都为空的规则没有意义，应剔除。"""
        rules = TicketGroupMentionRuleService.normalize_rules([{"name": "空规则", "condition": ""}])
        self.assertEqual(rules, [])

    def test_normalize_rules_accepts_string_targets(self):
        """字符串形式的目标应自动推断类型：含 @ 为 fixed，否则 field。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": ["a@x.com"], "fallbacks": ["internal_owner_name"]}]
        )
        self.assertEqual(rules[0]["targets"][0]["type"], "fixed")
        self.assertEqual(rules[0]["fallbacks"][0]["type"], "field")

    def test_normalize_rules_empty_targets_allowed(self):
        """targets 为空、fallbacks 有值的规则合法（没配推送人时直接用兜底）。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [], "fallbacks": [{"type": "fixed", "value": ["c@x.com"]}]}]
        )
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["targets"], [])

    def test_normalize_receivers(self):
        """收件人支持列表与逗号分隔字符串，去重去空。"""
        self.assertEqual(
            TicketGroupMentionRuleService.normalize_receivers(["a@x.com", " b@x.com ", "a@x.com"]),
            ["a@x.com", "b@x.com"],
        )
        self.assertEqual(
            TicketGroupMentionRuleService.normalize_receivers("a@x.com,b@x.com"),
            ["a@x.com", "b@x.com"],
        )

    def test_normalize_hit_strategy(self):
        """非法命中策略回退 first。"""
        self.assertEqual(TicketGroupMentionRuleService.normalize_hit_strategy("all"), "all")
        self.assertEqual(TicketGroupMentionRuleService.normalize_hit_strategy("xxx"), "first")
        self.assertEqual(TicketGroupMentionRuleService.normalize_hit_strategy(None), "first")


def _fixed_rule(name: str, condition: str, email: str):
    """构造 fixed 单目标规则，避免测试用例中出现超长字典字面量行。"""
    return {"name": name, "condition": condition, "targets": [{"type": "fixed", "value": [email]}]}


class MentionRuleMatchTests(unittest.TestCase):
    """规则命中测试。"""

    def test_match_first_rule(self):
        """first 策略只返回第一条命中的规则。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                _fixed_rule("R1", "internal_priority == 'P0'", "a@x.com"),
                _fixed_rule("R2", "", "b@x.com"),
            ]
        )
        ticket = _make_ticket(internal_priority="P0")
        matched, details = TicketGroupMentionRuleService.match_rules(rules, ticket=ticket)
        # match_rules 返回全部命中规则；first/all 截取在 resolve 层完成。
        self.assertEqual(len(matched), 2)

    def test_match_fallback_rule_with_empty_condition(self):
        """空条件规则匹配所有工单（兜底规则放最后）。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                _fixed_rule("R1", "internal_priority == 'P0'", "a@x.com"),
                _fixed_rule("兜底", "", "b@x.com"),
            ]
        )
        ticket = _make_ticket(internal_priority="P2")
        matched, _ = TicketGroupMentionRuleService.match_rules(rules, ticket=ticket)
        self.assertEqual([r["name"] for r in matched], ["兜底"])

    def test_match_all_strategy(self):
        """all 策略返回全部命中规则。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                _fixed_rule("R1", "module_name == 'POS'", "a@x.com"),
                _fixed_rule("R2", "severity == 'S2'", "b@x.com"),
            ]
        )
        ticket = _make_ticket()
        matched, _ = TicketGroupMentionRuleService.match_rules(rules, ticket=ticket)
        self.assertEqual(len(matched), 2)


class MentionRuleResolveTests(unittest.TestCase):
    """目标解析与兜底测试（同步链）。"""

    def test_fixed_email_target(self):
        """fixed 目标直接取邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "fixed", "value": ["a@x.com"]}]}]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(), rules=rules
        )
        self.assertTrue(result["hit"])
        self.assertEqual(result["emails"], ["a@x.com"])

    def test_field_target_reads_ticket_attribute(self):
        """field 目标从工单属性取值并解析邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "field", "value": ["internal_owner_name"]}]}]
        )
        db = MagicMock()
        user = SimpleNamespace(email="Owner@X.com ")
        db.query.return_value.filter.return_value.first.return_value = user
        ticket = _make_ticket(
            internal_owner_id=7,
            internal_owner_name="王五",
            extra_data={"assignment_identity": {"internalOwner": {
                "userId": 7, "name": "王五", "email": "Owner@X.com "
            }}},
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(db, ticket=ticket, rules=rules)
        self.assertTrue(result["hit"])
        self.assertEqual(result["emails"], ["owner@x.com"])

    def test_field_empty_falls_back(self):
        """字段无值时走 fallbacks（兜底人员）。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                {
                    "condition": "",
                    "targets": [{"type": "field", "value": ["internal_owner_name"]}],
                    "fallbacks": [{"type": "fixed", "value": ["boss@x.com"]}],
                }
            ]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(internal_owner_name=""), rules=rules
        )
        self.assertTrue(result["hit"])
        self.assertEqual(result["emails"], ["boss@x.com"])

    def test_empty_targets_direct_fallback(self):
        """targets 为空（没配推送人）时直接走 fallbacks。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [], "fallbacks": [{"type": "fixed", "value": ["boss@x.com"]}]}]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(), rules=rules
        )
        self.assertTrue(result["hit"])
        self.assertEqual(result["emails"], ["boss@x.com"])

    def test_field_value_does_not_fall_back_to_old_external_mapping(self):
        """内部槽位为空时不得从 external_field_mapping 使用历史人员姓名或邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "field", "value": ["internal_owner_name"]}]}]
        )
        db = MagicMock()
        user = SimpleNamespace(email="owner@x.com")
        db.query.return_value.filter.return_value.first.return_value = user
        ticket = _make_ticket(
            internal_owner_name="",
            extra_data={"external_field_mapping": {"internal_owner_name": "王五"}},
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(db, ticket=ticket, rules=rules)
        self.assertEqual(result["emails"], [])
        db.query.assert_not_called()

    def test_name_value_resolves_via_sys_user(self):
        """fixed 写姓名时经系统用户表解析邮箱；查不到时保留姓名。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "fixed", "value": ["李四"]}]}]
        )
        # 查得到用户：邮箱返回。
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(email="lisi@x.com")
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            db, ticket=_make_ticket(), rules=rules
        )
        self.assertEqual(result["emails"], ["lisi@x.com"])
        # 查不到用户：姓名保留在 names。
        result2 = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(), rules=rules
        )
        self.assertEqual(result2["emails"], [])
        self.assertEqual(result2["names"], ["李四"])

    def test_no_match_returns_hit_false(self):
        """所有规则都不命中时 hit=False，调用方回退现状行为。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [_fixed_rule("R1", "internal_priority == 'P0'", "a@x.com")]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(internal_priority="P1"), rules=rules
        )
        self.assertFalse(result["hit"])
        self.assertEqual(result["emails"], [])

    def test_first_strategy_single_rule_name(self):
        """first 策略解析结果带命中规则名。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [
                _fixed_rule("P0规则", "internal_priority == 'P0'", "a@x.com"),
                _fixed_rule("兜底规则", "", "b@x.com"),
            ]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(internal_priority="P0"), rules=rules
        )
        self.assertEqual(result["ruleName"], "P0规则")
        self.assertEqual(result["emails"], ["a@x.com"])

    def test_field_value_is_email_direct(self):
        """纯邮箱人员使用与 ORM 名称一致的最终身份邮箱，不查用户表。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "field", "value": ["internal_owner_name"]}]}]
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=_make_ticket(internal_owner_name="direct@x.com", extra_data={
                "assignment_identity": {"internalOwner": {
                    "userId": None, "name": "direct@x.com", "email": "direct@x.com"
                }}
            }), rules=rules
        )
        self.assertEqual(result["emails"], ["direct@x.com"])

    def test_build_preview_flags_fallback_to_legacy(self):
        """预览：未命中任何规则时应标记回退现状。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [_fixed_rule("R1", "internal_priority == 'P0'", "a@x.com")]
        )
        preview = TicketGroupMentionRuleService.build_preview(
            _db_without_users(), ticket=_make_ticket(internal_priority="P3"), rules=rules,
            hit_strategy=HIT_STRATEGY_FIRST,
        )
        self.assertFalse(preview["hit"])
        self.assertTrue(preview["fallbackToLegacy"])

    def test_internal_field_does_not_fall_back_to_raw_payload_person_object(self):
        """内部人员字段在无有效最终身份时不读取原始来源人员邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "field", "value": ["current_assignee_name"]}]}]
        )
        ticket = _make_ticket(
            current_assignee_name="龚浪",
            extra_data={
                "external_field_mapping": {},
                "raw_payload": {
                    "fields": {
                        "当前负责人": [{"id": "ou_x", "name": "龚浪", "email": "lang.gong@dmall.com"}],
                    }
                },
            },
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=ticket, rules=rules
        )
        self.assertEqual(result["emails"], [])
        self.assertEqual(result["names"], ["龚浪"])

    def test_fixed_name_resolves_via_raw_payload_person_object(self):
        """fixed 写姓名且 sys_user 查不到时，同样应从表格 raw_payload 人员对象提取邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "fixed", "value": ["龚浪"]}]}]
        )
        ticket = _make_ticket(
            extra_data={
                "external_field_mapping": {},
                "raw_payload": {
                    "fields": {
                        "1.5 当前负责人": [{"name": "龚浪", "email": "Lang.Gong@dmall.com"}],
                    }
                },
            },
        )
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            _db_without_users(), ticket=ticket, rules=rules
        )
        # 邮箱归一化为小写。
        self.assertEqual(result["emails"], ["lang.gong@dmall.com"])

    def test_internal_identity_prefers_current_user_id_over_raw_payload(self):
        """无有效最终身份时按 ORM 当前 ID 查用户，不读取同名来源邮箱。"""
        rules = TicketGroupMentionRuleService.normalize_rules(
            [{"condition": "", "targets": [{"type": "field", "value": ["current_assignee_name"]}]}]
        )
        ticket = _make_ticket(
            current_assignee_id=7,
            current_assignee_name="龚浪",
            extra_data={
                "external_field_mapping": {},
                "raw_payload": {
                    "fields": {"当前负责人": [{"name": "龚浪", "email": "from.bitable@x.com"}]},
                },
            },
        )
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = SimpleNamespace(email="from.sysuser@x.com")
        result = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
            db, ticket=ticket, rules=rules
        )
        self.assertEqual(result["emails"], ["from.sysuser@x.com"])
        self.assertEqual(result["names"], [])


class MentionVariableSplitTests(unittest.TestCase):
    """群推送 @ 变量双源口径：单角色变量恒取四角色，mention 系列取规则结果。"""

    def test_single_role_variables_from_legacy_when_rule_hit(self):
        """规则命中时 report_at/assignee_at 从 legacy 四角色取，mention_at 从规则结果取。"""
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        rule_targets = [{"role": "rule:其他", "name": "龚浪", "email": "lang.gong@dmall.com",
                         "openId": "ou_gonglang"}]
        legacy_targets = [
            {"role": "reporter", "name": "Andrew Wong", "email": "a@x.com", "openId": "ou_andrew"},
            {"role": "assignee", "name": "龚浪", "email": "lang.gong@dmall.com", "openId": "ou_gonglang"},
            {"role": "internal_owner", "name": "panda", "email": "j@x.com", "openId": "ou_panda"},
        ]
        variables = TicketSyncNotifyService._build_group_mention_template_variables(
            rule_targets, legacy_targets=legacy_targets
        )
        # mention_at 只含规则圈的 1 人。
        self.assertEqual(variables["mention_at"], '<at user_id="ou_gonglang"></at>')
        # 单角色变量来自四角色，不受规则影响。
        self.assertEqual(variables["report_at"], '<at user_id="ou_andrew"></at>')
        self.assertEqual(variables["first_line_at"], "")
        self.assertEqual(variables["assignee_at"], '<at user_id="ou_gonglang"></at>')
        self.assertEqual(variables["internal_owner_at"], '<at user_id="ou_panda"></at>')
        self.assertEqual(variables["mention_rule_name"], "其他")

    def test_variables_without_legacy_same_as_before(self):
        """不传 legacy_targets 时保持旧口径（单角色与 mention 同源），兼容既有调用。"""
        from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService

        targets = [
            {"role": "reporter", "name": "张三", "email": "a@x.com", "openId": "ou_a"},
            {"role": "assignee", "name": "李四", "email": "b@x.com", "openId": "ou_b"},
        ]
        variables = TicketSyncNotifyService._build_group_mention_template_variables(targets)
        self.assertEqual(variables["report_at"], '<at user_id="ou_a"></at>')
        self.assertEqual(variables["assignee_at"], '<at user_id="ou_b"></at>')
        self.assertIn('<at user_id="ou_a"></at>', variables["mention_at"])
        self.assertIn('<at user_id="ou_b"></at>', variables["mention_at"])


if __name__ == "__main__":
    unittest.main()
