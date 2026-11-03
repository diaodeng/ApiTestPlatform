"""
群推送条件路由与 contains 条件函数的单元测试。

覆盖三块：
1. 条件引擎新增 contains(field, keyword) 函数（大小写不敏感子串匹配、空值语义、语法错误）；
2. 群推送优先级路由 condition 表达式匹配（表达式优先/首命中即停/回退 priorities/兜底/语法错误不阻断）；
3. 配置保存链路对路由 condition 的语法校验（错误抛错，条件路由允许无 priorities）。
"""
import unittest
from types import SimpleNamespace

from modules.ticket.service.sync.ticket_sync_condition_evaluator import (
    evaluate_ticket_condition,
    validate_ticket_condition_syntax,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_condition_fields_util import ticket_to_condition_fields


def _build_route_ticket(**overrides):
    """构造路由匹配测试用的最小工单对象。"""
    base = {
        "ticket_id": 1001,
        "ticket_no": "INC00002000001",
        "status": "processing",
        "internal_priority": "P1",
        "module_id": 12,
        "module_name": "POS收银",
        "merchant_name": "示例商家",
        "severity": "S1",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _resolve_routes(routes, *, ticket=None, ticket_priority="P1", status_name=""):
    """快捷调用路由解析，返回 (push_ids, chat_ids, route_info)。"""
    return TicketSyncNotifyService._resolve_group_route_targets(
        group_config={"priorityRoutes": routes},
        ticket_priority=ticket_priority,
        ticket=ticket,
        status_name=status_name,
    )


class ContainsFunctionTest(unittest.TestCase):
    """contains 函数求值语义测试。"""

    def test_contains_basic_match(self):
        """字段值包含关键字应命中，大小写不敏感。"""
        self.assertTrue(evaluate_ticket_condition("contains(module_name, 'POS')", {"module_name": "POS收银"}))
        self.assertTrue(evaluate_ticket_condition("contains(module_name, 'pos')", {"module_name": "POS收银"}))
        self.assertTrue(evaluate_ticket_condition("contains(merchant_name, '示例')", {"merchant_name": "某示例商家"}))

    def test_contains_no_match(self):
        """不包含关键字应返回 False。"""
        self.assertFalse(evaluate_ticket_condition("contains(module_name, 'SCO')", {"module_name": "POS收银"}))

    def test_contains_none_field(self):
        """字段无值时视为不包含（与 has() 空值语义一致）。"""
        self.assertFalse(evaluate_ticket_condition("contains(module_name, 'POS')", {"module_name": None}))
        self.assertFalse(evaluate_ticket_condition("contains(module_name, 'POS')", {}))

    def test_contains_non_string_field(self):
        """非字符串字段应转字符串后匹配。"""
        self.assertTrue(evaluate_ticket_condition("contains(ticket_no, '2088')", {"ticket_no": 120881}))
        self.assertTrue(evaluate_ticket_condition("contains(module_id, '12')", {"module_id": 123}))

    def test_contains_combined_with_logic(self):
        """contains 应支持 and/or/not 组合。"""
        fields = {"module_name": "POS收银", "internal_priority": "P1"}
        self.assertTrue(
            evaluate_ticket_condition("contains(module_name, 'POS') and internal_priority in ['P1']", fields)
        )
        self.assertFalse(
            evaluate_ticket_condition("contains(module_name, 'SCO') or internal_priority == 'P9'", fields)
        )

    def test_contains_syntax_errors(self):
        """参数缺失、非字段名、非字符串字面量都应报语法错误。"""
        for bad in (
            "contains()",
            "contains(module_name)",
            "contains('module_name', 'POS')",
            "contains(module_name, 123)",
            "contains(module_name, other_field)",
        ):
            with self.assertRaises(SyntaxError, msg=bad):
                validate_ticket_condition_syntax(bad)


class ConditionRouteResolutionTest(unittest.TestCase):
    """群推送条件路由匹配测试。"""

    def test_condition_route_matched(self):
        """condition 命中时应选中该路由的目标。"""
        ticket = _build_route_ticket()
        routes = [
            {"condition": "internal_priority in ['P0','P1']", "priorities": [], "pushIds": [7], "chatIds": ["oc_a"]},
        ]
        push_ids, chat_ids, info = _resolve_routes(routes, ticket=ticket, ticket_priority="P3")
        self.assertEqual(push_ids, [7])
        self.assertEqual(chat_ids, ["oc_a"])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "condition")
        self.assertEqual(info["matchedRoute"]["condition"], "internal_priority in ['P0','P1']")

    def test_condition_route_with_contains(self):
        """contains 表达式应能按模块名路由。"""
        ticket = _build_route_ticket()
        routes = [
            {"condition": "contains(module_name, 'POS')", "priorities": [], "pushIds": [9], "chatIds": []},
        ]
        push_ids, chat_ids, info = _resolve_routes(routes, ticket=ticket, ticket_priority="P4")
        self.assertEqual(push_ids, [9])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "condition")

    def test_first_hit_wins(self):
        """多条路由命中时按配置顺序取第一条（命中即停）。"""
        ticket = _build_route_ticket(module_name="POS收银", severity="S1")
        routes = [
            {"condition": "contains(module_name, 'POS')", "priorities": [], "pushIds": [1], "chatIds": []},
            {"condition": "severity == 'S1'", "priorities": [], "pushIds": [2], "chatIds": []},
        ]
        push_ids, _, info = _resolve_routes(routes, ticket=ticket, ticket_priority="P1")
        self.assertEqual(push_ids, [1])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "condition")

    def test_condition_mismatch_falls_through_to_priority_route(self):
        """条件不命中应继续匹配后续 priorities 型路由。"""
        ticket = _build_route_ticket(module_name="SCO")
        routes = [
            {"condition": "contains(module_name, 'POS')", "priorities": [], "pushIds": [1], "chatIds": []},
            {"condition": "", "priorities": ["P1"], "pushIds": [2], "chatIds": []},
        ]
        push_ids, _, info = _resolve_routes(routes, ticket=ticket, ticket_priority="P1")
        self.assertEqual(push_ids, [2])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "priority")

    def test_priority_route_backward_compatible(self):
        """存量 priorities 路由行为不变。"""
        routes = [
            {"condition": "", "priorities": ["P1", "P2"], "pushIds": [3], "chatIds": []},
        ]
        push_ids, _, info = _resolve_routes(routes, ticket_priority="P2")
        self.assertEqual(push_ids, [3])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "priority")
        # 优先级不匹配时不命中
        push_ids2, _, info2 = _resolve_routes(routes, ticket_priority="P4")
        self.assertEqual(push_ids2, [])
        self.assertIsNone(info2["matchedRoute"])

    def test_empty_condition_and_priorities_fallback(self):
        """condition 与 priorities 均空的存量路由保持既有兜底语义：仅工单优先级无法解析时命中。"""
        routes = [{"condition": "", "priorities": [], "pushIds": [5], "chatIds": []}]
        # 优先级可解析时不命中（保持存量行为）
        push_ids, _, info = _resolve_routes(routes, ticket_priority="P3")
        self.assertEqual(push_ids, [])
        self.assertIsNone(info["matchedRoute"])
        # 优先级无法解析时命中（存量兜底行为）
        push_ids2, _, info2 = _resolve_routes(routes, ticket_priority="")
        self.assertEqual(push_ids2, [5])
        self.assertEqual(info2["matchedRoute"]["matchedBy"], "fallback")

    def test_bad_syntax_condition_skipped_not_blocking(self):
        """语法错误的路由按不命中处理，不阻断后续路由匹配。"""
        ticket = _build_route_ticket()
        routes = [
            {"condition": "internal_priority === 'P1'", "priorities": [], "pushIds": [1], "chatIds": []},
            {"condition": "", "priorities": ["P1"], "pushIds": [2], "chatIds": []},
        ]
        push_ids, _, info = _resolve_routes(routes, ticket=ticket, ticket_priority="P1")
        self.assertEqual(push_ids, [2])
        self.assertEqual(info["matchedRoute"]["matchedBy"], "priority")

    def test_condition_without_ticket_skipped(self):
        """配置了条件路由但未传工单对象时按不命中处理（防御）。"""
        routes = [
            {"condition": "internal_priority in ['P1']", "priorities": [], "pushIds": [1], "chatIds": []},
        ]
        push_ids, _, info = _resolve_routes(routes, ticket=None, ticket_priority="P1")
        self.assertEqual(push_ids, [])
        self.assertIsNone(info["matchedRoute"])


class RouteConditionConfigNormalizeTest(unittest.TestCase):
    """配置保存链路对路由 condition 的归一化与校验测试。"""

    def _normalize_group_push(self, priority_routes):
        """构造最小 groupPush 配置并执行归一化。"""
        config = {
            "groupPush": {
                "priorityRoutes": priority_routes,
            }
        }
        merged = TicketSyncConfigService.normalize_sync_config(config)
        return merged["groupPush"]["priorityRoutes"]

    def test_condition_route_kept_without_priorities(self):
        """条件路由允许不配 priorities（条件表达式优先）。"""
        routes = self._normalize_group_push(
            [{"condition": "contains(module_name, 'POS')", "priorities": [], "pushIds": [1], "chatIds": []}]
        )
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["condition"], "contains(module_name, 'POS')")
        self.assertEqual(routes[0]["pushIds"], [1])

    def test_invalid_condition_rejected(self):
        """语法错误的 condition 应在保存时抛错而非静默丢弃。"""
        with self.assertRaises(SyntaxError):
            self._normalize_group_push(
                [{"condition": "internal_priority === 'P1'", "priorities": ["P1"], "pushIds": [], "chatIds": []}]
            )

    def test_legacy_route_without_condition_requires_priorities(self):
        """无 condition 的存量路由仍须有 priorities 才保留。"""
        routes = self._normalize_group_push(
            [
                {"condition": "", "priorities": [], "pushIds": [1], "chatIds": []},
                {"condition": "", "priorities": ["P1"], "pushIds": [2], "chatIds": []},
            ]
        )
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["priorities"], ["P1"])


class TicketConditionFieldsUtilTest(unittest.TestCase):
    """字段字典下沉 util 后的行为回归测试。"""

    def test_datetime_converted_to_iso(self):
        """datetime 字段应转为 ISO 字符串，保证表达式字符串比较正确。"""
        from datetime import datetime

        ticket = _build_route_ticket(submit_time=datetime(2026, 11, 3, 10, 0, 0))
        fields = ticket_to_condition_fields(ticket)
        self.assertEqual(fields["submit_time"], "2026-11-03T10:00:00")
        self.assertTrue(evaluate_ticket_condition('submit_time >= "2026-11-01"', fields))

    def test_status_name_injected(self):
        """status_name 参数应注入字段字典。"""
        fields = ticket_to_condition_fields(_build_route_ticket(), status_name="3. 待产研处理")
        self.assertEqual(fields["status_name"], "3. 待产研处理")


if __name__ == "__main__":
    unittest.main()
