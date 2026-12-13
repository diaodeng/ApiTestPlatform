"""AI 分类模块回填置信度闸门与识别步模块覆盖守卫单测。

2026-12-13 改造背景（SG 工单 00012145/00012172 错入 POS 池实例）：
1. AI 分类模块回填置信度闸门：aiClassification.moduleConfidenceThreshold（默认 0.8），
   AI 整体置信度低于阈值时 moduleName 不回填（统计字段照常），防止低置信度模块误判
   驱动 replay 错位派单；
2. 识别步（run_sync_automation identify）模块覆盖守卫：模块优先级
   字典命中 > AI 归类 > 透传文本，识别兜底文本不得倒退覆盖 AI/字典已归类现值。
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.ai.ticket_auto_classification_service import TicketAutoClassificationService
from modules.ticket.service.sync.ticket_sync_automation_service import TicketSyncAutomationService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import ModuleMappingResult


def _make_ticket(**overrides) -> SimpleNamespace:
    """构造分类/识别单测用的最小工单对象。"""
    base = {
        "ticket_id": 1,
        "ticket_no": "00012145",
        "title": "REPORT CS & GIANT UNABLE TO ORDER",
        "description": "Store cannot place order",
        "category_name": "",
        "issue_type_id": "",
        "issue_type_name": "",
        "root_cause": "",
        "solution": "",
        "root_cause_type": "",
        "solution_type": "",
        "resolution_code": "",
        "resolution_name": "",
        "problem_pattern_code": "",
        "problem_pattern_name": "",
        "is_problem": None,
        "classification_source": "",
        "classification_updated_at": None,
        "severity": "",
        "problem_pattern_verified": None,
        "problem_pattern_confidence": None,
        "module_id": None,
        "module_code": "",
        "module_name": "CSSVDR Dmall Support",
        "project_id": None,
        "status": "processing",
        "extra_data": {
            "external_field_mapping": {"ticketModle": "CSSVDR Dmall Support"},
        },
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_db() -> MagicMock:
    """构造最小数据库会话桩（hrm_module 查询返回空）。"""
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = []
    db.query.return_value.filter.return_value.first.return_value = None
    return db


def _classification_result_payload(module_name: str, confidence) -> dict:
    """构造轻量 AI 分类成功返回的最小 payload。"""
    return {
        "categoryName": "",
        "issueTypeId": "data_error",
        "issueTypeName": "数据错误",
        "moduleName": module_name,
        "severity": "中",
        "isProblem": True,
        "confidence": confidence,
        "reason": "test",
        "problemPatternConfidence": None,
        "problemPatternCode": "",
        "needRnd": False,
        "needMonitor": False,
        "needKb": False,
        "rawPayload": {"moduleName": module_name, "confidence": confidence},
    }


class ModuleConfidenceThresholdTests(unittest.TestCase):
    """AI 分类模块回填置信度闸门行为测试。"""

    def _run_execute(self, ticket, ai_config, result_payload):
        """以最小依赖桩直接调用 _execute_classification。"""
        db = _make_db()
        with patch.object(
            TicketAutoClassificationService, "build_module_options", return_value=[]
        ), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketLightAiService"
            ".classify_ticket_statistics",
            return_value=(result_payload, {"provider_code": "test", "prompt_code": "test"}),
        ), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketDao"
            ".update_ticket_sync"
        ) as mock_update, patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketDao"
            ".get_ticket_by_id_sync",
            return_value=ticket,
        ), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service"
            ".TicketSyncFieldMappingService"
        ) as mock_field_mapping, patch(
            "modules.ticket.service.ai.ticket_image_recognition_service"
            ".TicketImageRecognitionService.resolve_ticket_image_info_sync",
            return_value="",
        ):
            mock_field_mapping.replay_assignment_after_module_fill.return_value = None
            _, summary = TicketAutoClassificationService._execute_classification(
                db,
                ticket=ticket,
                config={},
                ai_config=ai_config,
                title_text=ticket.title,
                description_text=ticket.description,
                comment_context=[],
                source_type="sg_pull_auto_category",
                source_ref=ticket.ticket_no,
                force_reclassify=False,
                ai_prompt_code=None,
                current_user_name="tester",
            )
        update_calls = mock_update.call_args_list
        return summary, update_calls

    def _extract_update_data(self, call):
        """从 mock 调用中提取 update_ticket_sync 的 data 参数（第 3 个位置参数）。"""
        return (call.args[2] if len(call.args) >= 3 else call.kwargs.get("data")) or {}

    def test_low_confidence_module_skipped_with_default_threshold(self):
        """默认阈值 0.8：AI 置信度 0.6 时 moduleName 不回填，统计字段照常。"""
        ticket = _make_ticket()
        payload = _classification_result_payload("POS-客户端", 0.6)
        summary, update_calls = self._run_execute(ticket, {}, payload)
        self.assertFalse(summary.get("skipped"), summary)
        # 存在更新调用（统计字段回填）
        self.assertTrue(update_calls)
        # 任何一次 update 都不得写模块三字段
        for call in update_calls:
            update_data = self._extract_update_data(call)
            self.assertNotIn("module_name", update_data, update_data)
            self.assertNotIn("module_id", update_data, update_data)
        # 留痕记录闸门拦截（写库走 mock，需从 update_data 的 extra_data 中断言）
        skipped_marks = []
        for call in update_calls:
            update_data = self._extract_update_data(call)
            mark = ((update_data.get("extra_data") or {}).get("ai_classification") or {}).get(
                "moduleSkippedByConfidence"
            )
            if mark:
                skipped_marks.append(mark)
        self.assertTrue(skipped_marks, "闸门拦截留痕未写入")
        self.assertEqual(skipped_marks[0].get("threshold"), 0.8)
        self.assertEqual(skipped_marks[0].get("confidence"), 0.6)

    def test_high_confidence_module_backfilled(self):
        """置信度 0.9 达阈值时模块照常回填。"""
        ticket = _make_ticket()
        payload = _classification_result_payload("POS-客户端", 0.9)
        summary, update_calls = self._run_execute(ticket, {}, payload)
        self.assertFalse(summary.get("skipped"), summary)
        module_names = []
        for call in update_calls:
            update_data = self._extract_update_data(call)
            if "module_name" in update_data:
                module_names.append(update_data["module_name"])
        self.assertEqual(module_names, ["POS-客户端"])
        # 未被拦截：无 moduleSkippedByConfidence 留痕
        for call in update_calls:
            update_data = self._extract_update_data(call)
            self.assertIsNone(
                ((update_data.get("extra_data") or {}).get("ai_classification") or {}).get(
                    "moduleSkippedByConfidence"
                )
            )

    def test_threshold_zero_disables_gate(self):
        """阈值配置为 0 时不限制：低置信度也回填。"""
        ticket = _make_ticket()
        payload = _classification_result_payload("POS-客户端", 0.3)
        _, update_calls = self._run_execute(
            ticket, {"moduleConfidenceThreshold": 0}, payload
        )
        module_names = []
        for call in update_calls:
            update_data = self._extract_update_data(call)
            if "module_name" in update_data:
                module_names.append(update_data["module_name"])
        self.assertEqual(module_names, ["POS-客户端"])

    def test_custom_threshold_respected(self):
        """自定义阈值 0.9：置信度 0.85 被拦截。"""
        ticket = _make_ticket()
        payload = _classification_result_payload("POS-管理端", 0.85)
        _, update_calls = self._run_execute(
            ticket, {"moduleConfidenceThreshold": 0.9}, payload
        )
        for call in update_calls:
            update_data = self._extract_update_data(call)
            self.assertNotIn("module_name", update_data, update_data)

    def test_missing_confidence_treated_as_below_threshold(self):
        """AI 未返回置信度时按低于阈值处理（保守拦截）。"""
        ticket = _make_ticket()
        payload = _classification_result_payload("POS-客户端", None)
        _, update_calls = self._run_execute(ticket, {}, payload)
        for call in update_calls:
            update_data = self._extract_update_data(call)
            self.assertNotIn("module_name", update_data, update_data)

class IdentifyModuleGuardTests(unittest.TestCase):
    """识别步模块覆盖守卫行为测试（直接测 _apply_module_update_with_guard 纯判定）。"""

    def _apply(self, ticket, detected_module_id=None, detected_module_code="", detected_module_name="",
               mapping_result=None):
        """调用守卫方法返回写库 dict。"""
        return TicketSyncAutomationService._apply_module_update_with_guard(
            ticket,
            detected_module_id=detected_module_id,
            detected_module_code=detected_module_code,
            detected_module_name=detected_module_name,
            module_mapping_result=mapping_result,
        )

    def test_identify_does_not_overwrite_ai_module_with_passthrough_text(self):
        """现值为 AI 归类、detected 为透传文本时不得覆盖（核心回归 00012145/00012172）。"""
        ticket = _make_ticket(module_name="POS-管理端", module_id=None, classification_source="ai")
        result = self._apply(ticket, detected_module_name="CSSVDR Dmall Support")
        self.assertEqual(result, {}, result)

    def test_identify_does_not_overwrite_dict_hit_with_passthrough_text(self):
        """现值为字典命中（module_id 有值）时透传文本不得覆盖。"""
        ticket = _make_ticket(
            module_name="POS-客户端", module_id=1000181, module_code="POS_CLIENT",
            classification_source="ai",
        )
        result = self._apply(
            ticket,
            detected_module_code="",
            detected_module_name="CSSVDR Dmall Support",
        )
        self.assertEqual(result, {}, result)

    def test_identify_ai_name_snapshot_also_protected(self):
        """AI 白名单扩展名快照（module_id 空但有名 + classification_source=ai）同样受保护。"""
        ticket = _make_ticket(module_name="价签 ESL", module_id=None, classification_source="ai")
        result = self._apply(ticket, detected_module_name="CSSVDR Dmall Support")
        self.assertEqual(result, {}, result)

    def test_identify_dict_hit_still_overwrites(self):
        """本次 detected 为字典精确命中时允许覆盖 AI 值（映射纠错语义保留）。"""
        ticket = _make_ticket(module_name="CSSVDR Dmall Support", module_id=None, classification_source="ai")
        result = self._apply(
            ticket,
            detected_module_id=1000181,
            detected_module_code="POS_CLIENT",
            detected_module_name="POS-客户端",
            mapping_result=ModuleMappingResult(
                resolved_module_id=1000181,
                resolved_module_code="POS_CLIENT",
                resolved_module_name="POS-客户端",
                matched_by="mapping_moduleName",
            ),
        )
        self.assertEqual(result.get("module_name"), "POS-客户端", result)
        self.assertEqual(result.get("module_id"), 1000181, result)

    def test_identify_passthrough_overwrites_plain_value(self):
        """现值为普通透传文本（无 AI 归类）时照常覆盖（旧口径不变）。"""
        ticket = _make_ticket(module_name="CSSVDR Dmall Support", module_id=None, classification_source="")
        result = self._apply(ticket, detected_module_name="Other Raw Text")
        self.assertEqual(result.get("module_name"), "Other Raw Text", result)

    def test_identify_no_change_returns_empty(self):
        """detected 与现值一致时返回空 dict（无写库）。"""
        ticket = _make_ticket(module_name="CSSVDR Dmall Support", module_id=None, classification_source="")
        result = self._apply(ticket, detected_module_name="CSSVDR Dmall Support")
        self.assertEqual(result, {}, result)

    def test_identify_mapped_module_id_counts_as_dict_hit(self):
        """mapping_matched 但只配了 mapped_moduleId（未解析记录）也算字典命中，可覆盖 AI 值。"""
        ticket = _make_ticket(module_name="POS-管理端", module_id=None, classification_source="ai")
        result = self._apply(
            ticket,
            detected_module_id=2000001,
            detected_module_name=" mapped ",
            mapping_result=ModuleMappingResult(
                mapping_matched=True,
                mapped_module_id=2000001,
                mapped_module_name="mapped",
                matched_by="mapping_moduleId",
            ),
        )
        self.assertEqual(result.get("module_id"), 2000001, result)


if __name__ == "__main__":
    unittest.main()
