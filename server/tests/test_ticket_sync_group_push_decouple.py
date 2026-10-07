"""
工单基础信息自动群推送与 AI/日志状态解耦、日志拉取失败收敛的单元测试。

背景（INC00002088727 实证）：自动化创建日志拉取成功时把 ai_analysis 步骤标记为
queued（via=log_pull_auto_ai），自动 AI 只在拉取成功后才真正创建任务；拉取失败路径
此前不收敛，步骤永久 queued，发布状态卡 processing_ai，自动群推送被
"AI分析处理中，暂不推送"闸门无限期拦截。本次两项改造：
1. 群推送与 AI/日志状态解耦：AI 处理中（publish_ready=false）不再阻塞推送；
2. 日志拉取失败路径按四重前置条件收敛排队标记并恢复发布状态。
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.log_pull.ticket_log_pull_ai_convergence_service import (
    TicketLogPullAiConvergenceService,
)
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from modules.ticket.util.sync_state_util import SyncStateUtil


def _build_ticket(extra_data):
    """构造测试用最小工单对象。"""
    return SimpleNamespace(
        ticket_id=1001,
        ticket_no="INC00002088727",
        extra_data=extra_data,
        status="processing_two",
        internal_priority="P3",
    )


def _build_stuck_extra_data(step_status="queued", step_via="log_pull_auto_ai"):
    """构造卡在 processing_ai 且 ai_analysis 排队的工单扩展字段。"""
    return {
        "external_sync": {
            "revision": 2,
            "sync_scene": "bitable_pull",
            "sync_state": {
                "publish_ready": False,
                "publish_status": "processing_ai",
                "ai_task_status": "pending",
                "automation": {
                    "status": "running",
                    "current_step": "ai_analysis",
                    "steps": {
                        "log_pull": {"status": "submitted", "updated_at": "2026-10-07T10:25:53"},
                        "ai_analysis": {
                            "status": step_status,
                            "updated_at": "2026-10-07T10:25:53",
                            "detail": {"via": step_via, "agentCode": "e454e8b37ff9"},
                        },
                    },
                },
            },
        }
    }


def _build_record(record_id=9001, pull_source="automation", auto_ai_enabled=True, ticket_id=1001, status="failed"):
    """构造测试用日志拉取记录（command_content 为 JSON 列读取后的 dict）。"""
    command_content = {"_automation": {"autoAiEnabled": auto_ai_enabled, "autoCreated": True}}
    return SimpleNamespace(
        id=record_id,
        ticket_id=ticket_id,
        pull_source=pull_source,
        status=status,
        command_content=command_content,
    )


class TestGroupPushDecoupledFromAiState(unittest.TestCase):
    """改造一：群推送不再被 AI 处理中/publish_ready 拦截。"""

    def test_finalize_pushes_even_when_ai_pending(self):
        """AI 处理中时 finalize 不再提前返回，仍执行推送判定。"""
        ticket = _build_ticket(_build_stuck_extra_data())
        sent = {}

        def _fake_send(db, *, ticket, meta, group_config, scene, update_by):
            sent["called"] = True
            sent["publish_status"] = meta["sync_state"]["publish_status"]
            return {"skipped": False, "pushSuccessCount": 1, "chatSuccessCount": 0}, ticket, meta

        scope_decision = SimpleNamespace(eligible=True, reason="", module_id=1, module_name="POS-管理端")
        with patch.object(
            TicketSyncGroupPushService, "resolve_ai_pending_state", return_value=(True, "running")
        ), patch.object(
            TicketSyncGroupPushService, "persist_sync_meta", side_effect=lambda db, *, ticket, meta, update_by: ticket
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={"groupPush": {"sendAfterBitablePull": True}},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketAutomationScopeService.evaluate_ticket",
            return_value=scope_decision,
        ), patch.object(
            TicketSyncGroupPushService, "send_auto_group_message_once", side_effect=_fake_send
        ):
            _, meta, result = TicketSyncGroupPushService.finalize_publish_state_after_post_process(
                MagicMock(), ticket=ticket, sync_scene="bitable_pull", update_by="system"
            )
        self.assertTrue(sent.get("called"), "AI 处理中时仍应执行自动群推送")
        self.assertEqual(sent.get("publish_status"), "processing_ai", "发布状态仍应跟踪 AI 处理中")
        self.assertFalse(result.get("skipped"))

    def test_send_auto_group_message_ignores_publish_ready(self):
        """publish_ready=false 时 send_auto_group_message_once 正常发送。"""
        extra_data = _build_stuck_extra_data()
        ticket = _build_ticket(extra_data)
        meta = TicketSyncGroupPushService.build_meta(extra_data)
        mark_calls = []

        def _fake_persist(db, *, ticket_id, update_by, scene, acquire_lock=False, clear_lock=False,
                          mark_sent_once=False, message_refs=None):
            mark_calls.append({"acquire": acquire_lock, "mark_sent_once": mark_sent_once})
            return True, ticket, meta, "updated"

        with patch.object(
            TicketSyncGroupPushService, "should_skip_auto_group_push_by_condition", return_value=(False, None)
        ), patch.object(
            TicketSyncGroupPushService, "persist_group_push_meta_state", side_effect=_fake_persist
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncNotifyService.send_group_message_for_ticket",
            return_value={"skipped": False, "pushSuccessCount": 1, "chatSuccessCount": 0},
        ) as send_mock:
            result, _, _ = TicketSyncGroupPushService.send_auto_group_message_once(
                MagicMock(),
                ticket=ticket,
                meta=meta,
                group_config={"sendAfterBitablePull": True},
                scene="bitable_pull",
                update_by="system",
            )
        self.assertFalse(result.get("skipped"), "publish_ready=false 不应再拦截推送")
        send_mock.assert_called_once()
        self.assertEqual(mark_calls[0]["acquire"], True)
        self.assertEqual(mark_calls[1]["mark_sent_once"], True, "发送成功后应标记仅一次去重")

    def test_send_for_ai_reply_ignores_publish_ready(self):
        """AI 结果回帖补发路径同样不再检查 publish_ready。"""
        extra_data = _build_stuck_extra_data()
        ticket = _build_ticket(extra_data)
        meta = TicketSyncGroupPushService.build_meta(extra_data)
        scope_decision = SimpleNamespace(eligible=True, reason="", module_id=1, module_name="POS-管理端")
        with patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketSyncConfigService.load_sync_config_sync",
            return_value={"groupPush": {"sendAfterBitablePull": True}},
        ), patch(
            "modules.ticket.service.sync.ticket_sync_group_push_service.TicketAutomationScopeService.evaluate_ticket",
            return_value=scope_decision,
        ), patch.object(
            TicketSyncGroupPushService,
            "send_auto_group_message_once",
            return_value=({"skipped": False, "pushSuccessCount": 1, "chatSuccessCount": 1}, ticket, meta),
        ):
            sent, _, _, reason = TicketSyncGroupPushService.send_group_message_for_ai_reply(
                MagicMock(), ticket=ticket, meta=meta, sync_scene="bitable_pull"
            )
        self.assertTrue(sent, "publish_ready=false 不应拦截回帖补发")
        self.assertEqual(reason, "")


class TestLogPullFailureConvergence(unittest.TestCase):
    """改造二：日志拉取失败路径的收敛判定与动作。"""

    def setUp(self):
        self.record = _build_record()
        self.ticket = _build_ticket(_build_stuck_extra_data())
        self.persisted = {}

    def _run(self, record=None, latest_task=None, active_records=None):
        record = record or self.record
        with patch(
            "modules.ticket.service.log_pull.ticket_log_pull_ai_convergence_service.TicketDao.get_ticket_by_id_sync",
            return_value=self.ticket,
        ), patch(
            "modules.ticket.service.log_pull.ticket_log_pull_ai_convergence_service.TicketAiDao.get_latest_task_by_ticket_id_sync",
            return_value=latest_task,
        ), patch(
            "modules.ticket.service.log_pull.ticket_log_pull_ai_convergence_service.TicketLogPullDao.list_active_records_by_ticket_id",
            return_value=active_records or [],
        ), patch.object(
            TicketSyncGroupPushService,
            "persist_sync_meta",
            side_effect=lambda db, *, ticket, meta, update_by: self.persisted.update({"meta": meta}) or ticket,
        ):
            return TicketLogPullAiConvergenceService.converge_after_pull_failure(
                MagicMock(), record, failure_desc="轮询外部平台超时"
            )

    def test_manual_record_failure_never_converges(self):
        """手动拉取失败绝不收敛（不碰自动化流程）。"""
        self.assertFalse(self._run(record=_build_record(pull_source="manual")))
        self.assertEqual(self.persisted, {})

    def test_non_terminal_record_never_converges(self):
        """记录未到达失败/异常终态（如异常兜底被回滚仍在轮询）时不收敛。"""
        self.assertFalse(self._run(record=_build_record(status="polling")))
        self.assertEqual(self.persisted, {})

    def test_record_without_auto_ai_intent_not_converges(self):
        """自动化记录但未启用自动 AI 时不收敛。"""
        self.assertFalse(self._run(record=_build_record(auto_ai_enabled=False)))
        self.assertEqual(self.persisted, {})

    def test_non_queued_step_not_converges(self):
        """ai_analysis 步骤已提交/已终态时不收敛。"""
        self.assertFalse(self._run_with_extra(_build_stuck_extra_data(step_status="submitted")))
        self.assertEqual(self.persisted, {})

    def _run_with_extra(self, extra_data):
        self.ticket.extra_data = extra_data
        return self._run()

    def test_queued_without_log_pull_via_not_converges(self):
        """queued 标记不是 log_pull_auto_ai 来源时不收敛。"""
        self.assertFalse(self._run_with_extra(_build_stuck_extra_data(step_via="other")))

    def test_active_ai_task_blocks_convergence(self):
        """自动拉取已成功、AI 任务在跑时不收敛（保护并行自动化流程）。"""
        self.assertFalse(self._run(latest_task=SimpleNamespace(status="running")))
        self.assertEqual(self.persisted, {})

    def test_other_active_auto_record_blocks_convergence(self):
        """同工单还有其他进行中的自动化拉取记录时不收敛。"""
        other = _build_record(record_id=9002)
        self.assertFalse(self._run(active_records=[other]))
        self.assertEqual(self.persisted, {})

    def test_convergence_marks_steps_failed_and_publish_ready(self):
        """四重条件满足时：log_pull/ai_analysis 置 failed、发布状态恢复 ready。"""
        self.assertTrue(self._run())
        meta = self.persisted.get("meta") or {}
        sync_state = meta.get("sync_state", {})
        steps = sync_state.get("automation", {}).get("steps", {})
        self.assertEqual(steps.get("log_pull", {}).get("status"), "failed")
        self.assertEqual(steps.get("ai_analysis", {}).get("status"), "failed")
        self.assertIn("日志拉取失败，自动AI未触发", steps.get("ai_analysis", {}).get("error") or "")
        self.assertEqual(sync_state.get("publish_status"), "ready")
        self.assertTrue(sync_state.get("publish_ready"))
        self.assertEqual(sync_state.get("ai_task_status"), "", "过期的 ai_task_status=pending 应被清空")

    def test_convergence_skipped_when_publish_not_stuck(self):
        """发布状态不在 processing_ai 时，只收敛步骤状态、不改发布状态。"""
        extra_data = _build_stuck_extra_data()
        extra_data["external_sync"]["sync_state"]["publish_status"] = "ready"
        extra_data["external_sync"]["sync_state"]["publish_ready"] = True
        self.ticket.extra_data = extra_data
        self.assertTrue(self._run())
        sync_state = self.persisted["meta"]["sync_state"]
        self.assertEqual(sync_state["publish_status"], "ready")
        self.assertEqual(sync_state["automation"]["steps"]["ai_analysis"]["status"], "failed")

    def test_hook_swallows_convergence_exception(self):
        """收敛自身异常只记日志，不影响 _fail_record 主流程。"""
        with patch.object(
            TicketLogPullService, "_fail_record", lambda *a, **k: None
        ), patch(
            "modules.ticket.service.log_pull.ticket_log_pull_service.TicketLogPullDao.get_record_meta_by_id",
            return_value=_build_record(),
        ), patch.object(
            TicketLogPullAiConvergenceService,
            "converge_after_pull_failure",
            side_effect=RuntimeError("boom"),
        ):
            TicketLogPullService._maybe_converge_auto_ai_after_failure(MagicMock(), 9001, "轮询外部平台超时")


class TestSyncStateUtilMarkStep(unittest.TestCase):
    """下沉后的 mark_automation_step 语义保持不变。"""

    def test_mark_failed_sets_automation_failed(self):
        meta = {"sync_state": {"automation": {"status": "running", "steps": {}}}}
        SyncStateUtil.mark_automation_step(meta, step="ai_analysis", status="failed", error="x")
        automation = meta["sync_state"]["automation"]
        self.assertEqual(automation["steps"]["ai_analysis"]["status"], "failed")
        self.assertEqual(automation["status"], "failed")
        self.assertEqual(automation["current_step"], "ai_analysis")

    def test_mark_merges_previous_step_fields(self):
        """非冲突的既有字段保留，detail 参数按整体替换语义覆盖。"""
        meta = {
            "sync_state": {
                "automation": {
                    "steps": {"ai_analysis": {"detail": {"via": "log_pull_auto_ai"}, "custom": "keep-me"}}
                }
            }
        }
        SyncStateUtil.mark_automation_step(meta, step="ai_analysis", status="failed", detail={"reason": "x"})
        step = meta["sync_state"]["automation"]["steps"]["ai_analysis"]
        self.assertEqual(step["status"], "failed")
        self.assertEqual(step["custom"], "keep-me", "非冲突的既有字段应保留")
        self.assertEqual(step["detail"], {"reason": "x"}, "detail 参数整体替换")


if __name__ == "__main__":
    unittest.main()
