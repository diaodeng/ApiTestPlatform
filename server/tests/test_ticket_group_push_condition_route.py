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


class TicketConditionExternalFactsTest(unittest.TestCase):
    """外部事实键注入测试：推送条件/路由条件/圈人规则应可按外部工单状态求值。

    背景（2026-12-23 定案）：取消（Canceled）等外部终态只存在于外部状态快照，
    不在内部 status 里；条件字段不注入外部事实键时，推送条件无法拦截外部已取消
    但内部仍是活跃状态（如 wait_user）的工单，导致位表整表批量触碰后老取消单
    被批量发话题。
    """

    def _build_external_ticket(self, external_status="Canceled", source="snow_pull", table="incident"):
        """构造带外部状态快照的最小工单桩（复刻 INC00001421377 场景）。"""
        return SimpleNamespace(
            ticket_no="INC00001421377",
            status="wait_user",
            module_id=12,
            module_name="POS-客户端",
            extra_data={
                "external_field_mapping": {"ticketStatus": external_status, "snowTable": table},
                "external_sync": {"system": source},
            },
        )

    def test_external_status_text_injected(self):
        """外部状态原文应注入字段字典，推送条件可直接引用。"""
        fields = ticket_to_condition_fields(self._build_external_ticket())
        self.assertEqual(fields["external_status_text"], "Canceled")
        self.assertEqual(fields["source_table"], "incident")
        self.assertEqual(fields["source_system"], "snow_pull")

    def test_external_terminal_flag_injected(self):
        """外部终态标记应注入：Canceled 属 incident 终态。"""
        fields = ticket_to_condition_fields(self._build_external_ticket())
        self.assertTrue(fields["external_state_is_terminal"])

    def test_external_terminal_sc_task_semantics(self):
        """sc_task 表终态按服务单口径判定（Complete/Closed Complete 等）。"""
        fields = ticket_to_condition_fields(self._build_external_ticket(external_status="Complete", table="sc_task"))
        self.assertTrue(fields["external_state_is_terminal"])
        # Canceled 不是 sc_task 终态，但 external_status_text 仍可精确比较
        fields2 = ticket_to_condition_fields(self._build_external_ticket(table="sc_task"))
        self.assertEqual(fields2["external_status_text"], "Canceled")
        self.assertFalse(fields2["external_state_is_terminal"])

    def test_push_condition_blocks_cancelled_external(self):
        """推送条件表达式应能用外部状态拦截内部仍活跃的取消单。"""
        fields = ticket_to_condition_fields(self._build_external_ticket())
        # 组合条件：模块非空 + 内部状态白名单 + 外部状态非 Canceled
        condition = (
            "has(module_id) and status in ['pending','processing','wait_user'] "
            "and external_status_text != 'Canceled'"
        )
        self.assertFalse(evaluate_ticket_condition(condition, fields))
        # 外部终态守卫式条件同样应拦截
        self.assertFalse(evaluate_ticket_condition("not external_state_is_terminal", fields))

    def test_push_condition_allows_active_external(self):
        """外部状态活跃的工单应正常通过外部状态条件。"""
        fields = ticket_to_condition_fields(self._build_external_ticket(external_status="In Progress"))
        self.assertFalse(fields["external_state_is_terminal"])
        self.assertTrue(
            evaluate_ticket_condition(
                "has(module_id) and external_status_text != 'Canceled' and not external_state_is_terminal",
                fields,
            )
        )

    def test_no_external_snapshot_no_keys(self):
        """无外部快照（手动创建等场景）不注入外部事实键。

        字段缺失时 FieldNode 求值为 None，`!= 'Canceled'` 按 None != 'Canceled' 判为 True
        （引擎原生语义，无值不等于已知值），因此排除式条件（!=）对手动单恒放行；
        要对手动单也拦截须用 has()/终态守卫式正向条件。
        """
        ticket = _build_route_ticket()
        fields = ticket_to_condition_fields(ticket)
        self.assertNotIn("external_status_text", fields)
        # 正向守卫条件（not terminal）对缺失键同样放行（None 取反为 True），
        # 排除外状态靠条件另一侧的内部状态白名单兜底
        self.assertTrue(evaluate_ticket_condition("external_status_text != 'Canceled'", fields))
        self.assertTrue(evaluate_ticket_condition("not external_state_is_terminal", fields))

    def test_extra_data_without_mapping(self):
        """extra_data 存在但无 external_field_mapping 时同样不注入键。"""
        ticket = SimpleNamespace(ticket_no="T1", status="pending", extra_data={"other": 1})
        fields = ticket_to_condition_fields(ticket)
        self.assertNotIn("external_status_text", fields)


if __name__ == "__main__":
    unittest.main()
