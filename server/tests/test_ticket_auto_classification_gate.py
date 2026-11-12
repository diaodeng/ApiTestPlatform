"""AI 分类闸门重排与投递去重单测。

2026-11-12 改造背景：categoryName 允许为空（提示词要求不确定时留空）导致
has_complete_ticket_classification_fields 永不通过，categoryName 恒空的工单
每次同步都会重跑分类（INC00002260329 实证三次）。本次改造：
1. 闸门以"成功记录"为准，字段完整性降级为诊断日志；
2. 哈希拆分双口径：静态哈希（不含评论）供同步场景，全量哈希（含评论）供状态变更场景；
3. 同步场景连续失败上限（默认 3 次）节流；
4. 执行占坑（Redis NX）拦截同工单并发分类；
5. 投递层短 TTL 去重 + Celery 入口并发执行标记。
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.ai.ticket_auto_classification_service import TicketAutoClassificationService
from modules.ticket.util.ticket_dispatch_dedup_util import (
    build_dispatch_dedup_key,
    extract_sync_payload_snapshot_hash,
)


def _make_ticket(**overrides) -> SimpleNamespace:
    """构造分类单测用的最小工单对象。"""
    base = {
        "ticket_id": 1,
        "ticket_no": "INC000001",
        "title": "POS Cannot scan item",
        "description": "扫描枪无法识别商品",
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
        "problem_pattern_verified": None,
        "problem_pattern_confidence": None,
        "module_name": "",
        "status": "processing",
        "extra_data": {},
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _make_db() -> MagicMock:
    """构造最小数据库会话桩。"""
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = []
    return db


class TicketAutoClassificationGateTests(unittest.TestCase):
    """分类闸门重排行为测试。"""

    def test_success_record_with_empty_category_skips_when_static_hash_unchanged(self):
        """成功记录存在且静态内容未变时跳过——即使 categoryName 为空（回归 INC00002260329）。"""
        ticket = _make_ticket()
        static_hash = TicketAutoClassificationService.build_ai_classification_static_source_hash(
            title=ticket.title,
            description=ticket.description,
            root_cause="",
            solution="",
        )
        ticket.extra_data = {
            "ai_classification": {
                "success": True,
                "sourceHash": static_hash + "-legacy-with-comments",
                "staticSourceHash": static_hash,
            }
        }
        db = _make_db()
        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(summary.get("skipped"), summary)
        self.assertIn("静态内容未变化", summary.get("skipReason") or "")

    def test_success_record_legacy_without_static_hash_falls_back_to_full_hash_no_comments(self):
        """存量成功记录无 staticSourceHash 时按全量哈希（评论为空口径）兜底比对。"""
        ticket = _make_ticket()
        legacy_hash = TicketAutoClassificationService.build_ai_classification_source_hash(
            title=ticket.title,
            description=ticket.description,
            comments=None,
            root_cause="",
            solution="",
        )
        ticket.extra_data = {"ai_classification": {"success": True, "sourceHash": legacy_hash}}
        db = _make_db()
        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(summary.get("skipped"), summary)

    def test_comment_change_does_not_trigger_resync_scene_reclassify(self):
        """同步场景评论变化不触发重分类（静态口径不含评论）。"""
        ticket = _make_ticket()
        static_hash = TicketAutoClassificationService.build_ai_classification_static_source_hash(
            title=ticket.title,
            description=ticket.description,
            root_cause="",
            solution="",
        )
        ticket.extra_data = {
            "ai_classification": {
                "success": True,
                "sourceHash": "old-full-hash",
                "staticSourceHash": static_hash,
            }
        }
        db = _make_db()
        with patch.object(
            TicketAutoClassificationService, "build_ticket_comment_context", return_value=["2026-11-12 张三：已排查"]
        ), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(summary.get("skipped"), summary)

    def test_comment_change_triggers_reclassify_on_status_change_scene(self):
        """状态变更场景评论变化触发重分类（全量口径含评论）。"""
        ticket = _make_ticket()
        static_hash = TicketAutoClassificationService.build_ai_classification_static_source_hash(
            title=ticket.title,
            description=ticket.description,
            root_cause="",
            solution="",
        )
        ticket.extra_data = {
            "ai_classification": {
                "success": True,
                "sourceHash": "old-full-hash",
                "staticSourceHash": static_hash,
            }
        }
        db = _make_db()
        executed = {}

        def _fake_execute(*_args, **kwargs):
            executed["called"] = True
            return kwargs.get("ticket"), {"skipped": False}

        with patch.object(
            TicketAutoClassificationService, "build_ticket_comment_context", return_value=["2026-11-12 张三：已排查"]
        ), patch.object(
            TicketAutoClassificationService,
            "_execute_classification",
            side_effect=_fake_execute,
        ), patch.object(
            TicketAutoClassificationService, "acquire_classification_run_lock", return_value=(True, None)
        ), patch.object(
            TicketAutoClassificationService, "release_classification_run_lock"
        ), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnStatusChange": True}},
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="ticket_status_change_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(executed.get("called"), summary)
        self.assertFalse(summary.get("skipped"), summary)

    def test_no_success_record_executes_even_with_empty_category(self):
        """无成功记录时执行分类——即使核心字段已完整。"""
        ticket = _make_ticket(
            category_name="POS客户端",
            issue_type_id="system_bug",
            issue_type_name="系统Bug",
            root_cause_type="code_defect",
            solution_type="code_fix",
            resolution_code="fixed",
            resolution_name="已修复",
            problem_pattern_code="barcode_scan_issue",
            problem_pattern_name="扫码/条码识别异常",
            is_problem=True,
        )
        db = _make_db()
        executed = {}

        def _fake_execute(*_args, **kwargs):
            executed["called"] = True
            return kwargs.get("ticket"), {"skipped": False}

        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), \
            patch.object(
                TicketAutoClassificationService, "_execute_classification", side_effect=_fake_execute
            ), patch.object(
                TicketAutoClassificationService, "acquire_classification_run_lock", return_value=(True, None)
            ), patch.object(
                TicketAutoClassificationService, "release_classification_run_lock"
            ), patch(
                "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
                ".load_sync_config_sync",
                return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
            ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(executed.get("called"), summary)

    def test_sync_scene_fail_limit_skips_reclassify(self):
        """同步场景连续失败达到上限后跳过，状态变更场景不受限。"""
        ticket = _make_ticket(extra_data={"ai_classification": {"success": False, "failCount": 3}})
        db = _make_db()
        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(summary.get("skipped"), summary)
        self.assertIn("连续失败", summary.get("skipReason") or "")

    def test_fail_limit_does_not_block_status_change_scene(self):
        """失败超限不阻塞状态变更场景。"""
        ticket = _make_ticket(extra_data={"ai_classification": {"success": False, "failCount": 5}})
        db = _make_db()
        executed = {}

        def _fake_execute(*_args, **kwargs):
            executed["called"] = True
            return kwargs.get("ticket"), {"skipped": False}

        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), \
            patch.object(
                TicketAutoClassificationService, "_execute_classification", side_effect=_fake_execute
            ), patch.object(
                TicketAutoClassificationService, "acquire_classification_run_lock", return_value=(True, None)
            ), patch.object(
                TicketAutoClassificationService, "release_classification_run_lock"
            ), patch(
                "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
                ".load_sync_config_sync",
                return_value={"aiClassification": {"enabled": True, "runOnStatusChange": True}},
            ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="ticket_status_change_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(executed.get("called"), summary)

    def test_concurrent_run_lock_blocks_second_execution(self):
        """执行占坑生效时第二个并发任务被跳过。"""
        ticket = _make_ticket()
        db = _make_db()
        with patch.object(TicketAutoClassificationService, "build_ticket_comment_context", return_value=[]), patch(
            "modules.ticket.service.ai.ticket_auto_classification_service.TicketSyncConfigService"
            ".load_sync_config_sync",
            return_value={"aiClassification": {"enabled": True, "runOnBitablePull": True}},
        ), patch.object(
            TicketAutoClassificationService, "acquire_classification_run_lock", return_value=(False, None)
        ):
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                db,
                ticket=ticket,
                title=ticket.title,
                description=ticket.description,
                current_user_name="tester",
                source_type="bitable_pull_auto_category",
                source_ref=ticket.ticket_no,
            )
        self.assertTrue(summary.get("skipped"), summary)
        self.assertIn("执行中", summary.get("skipReason") or "")


class DispatchDedupUtilTests(unittest.TestCase):
    """投递去重工具纯函数测试。"""

    def test_build_key_with_and_without_snapshot_hash(self):
        key_with = build_dispatch_dedup_key("INC001", "bitable_pull", "abc123")
        key_without = build_dispatch_dedup_key("INC001", "bitable_pull", None)
        self.assertIn("INC001", key_with)
        self.assertIn("abc123", key_with)
        self.assertNotIn("abc123", key_without)
        self.assertIn("bitable_pull", key_with)

    def test_extract_snapshot_hash_from_payload(self):
        payload = {"ticketNo": "INC001", "extraData": {"bitable_pull": {"snapshotHash": "hash-xyz"}}}
        self.assertEqual(extract_sync_payload_snapshot_hash(payload), "hash-xyz")
        self.assertEqual(extract_sync_payload_snapshot_hash({"ticketNo": "INC001"}), "")
        self.assertEqual(extract_sync_payload_snapshot_hash(None), "")

    def test_extract_snapshot_hash_supports_snake_case(self):
        payload = {"ticket_no": "INC001", "extra_data": {"bitable_pull": {"snapshotHash": "hash-abc"}}}
        self.assertEqual(extract_sync_payload_snapshot_hash(payload), "hash-abc")


if __name__ == "__main__":
    unittest.main()
