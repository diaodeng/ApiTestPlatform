import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService


class TicketAiRuntimeConfigSnapshotTests(unittest.TestCase):
    """验证 workerRuntimeConfig 随任务快照落库与执行阶段恢复的完整链路。

    背景：2026-10-13 glm-5.3-flash-zp"始终思考"渠道任务失败，Provider 级
    reasoning_effort=high 已配置但任务快照未保存 workerRuntimeConfig，执行阶段
    也无法从快照恢复，导致 Worker 使用本机 Codex 模板的 minimal 档位被网关拒绝。
    """

    def _build_context(self) -> dict:
        return {
            "selectedAiProviderCode": "shuidi",
            "selectedAiProviderName": "水滴-agent",
            "selectedAiProviderProtocol": "openai_responses",
            "selectedWorkerModel": "glm-5.3-flash-zp",
            "selectedExecutor": "codex",
            "workerRuntimeConfig": {
                "wire_protocol": "openai_responses",
                "reasoning_effort": "high",
                "thinking_required": True,
            },
        }

    def test_snapshot_keeps_worker_runtime_config(self):
        """任务快照必须保留 workerRuntimeConfig，重试才能按原配置执行。"""
        snapshot = TicketAiAnalysisService._build_task_context_snapshot(self._build_context(), None)
        self.assertEqual(
            snapshot.get("workerRuntimeConfig"),
            {"wire_protocol": "openai_responses", "reasoning_effort": "high", "thinking_required": True},
        )

    def test_snapshot_omits_empty_worker_runtime_config(self):
        """未配置运行时参数时快照不出现该键，保持与历史任务一致。"""
        context = self._build_context()
        context.pop("workerRuntimeConfig")
        snapshot = TicketAiAnalysisService._build_task_context_snapshot(context, None)
        self.assertNotIn("workerRuntimeConfig", snapshot)

    def test_workspace_context_reload_restores_runtime_config(self):
        """执行阶段重建上下文时，快照中的 workerRuntimeConfig 必须覆盖回 context。"""
        with TemporaryDirectory() as tmp_dir:
            workspace_dir = Path(tmp_dir)
            # 工作区 context.json 缺失时回退数据库重建路径：传不存在的文件即可。
            task = SimpleNamespace(
                analysis_context=self._build_context(), ticket_id=1, source_log_pull_record_id=None
            )
            ticket = SimpleNamespace(ticket_id=1)
            mapping = SimpleNamespace(mapping_id=1)
            with unittest.mock.patch.object(
                TicketAiAnalysisService, "_build_context_payload", return_value={"ticket": {}}
            ), unittest.mock.patch.object(
                TicketAiAnalysisService, "_resolve_log_pull_record", return_value=None
            ):
                payload = TicketAiAnalysisService._load_workspace_context_payload(
                    None, task, ticket, mapping, workspace_dir
                )
        self.assertEqual(
            payload.get("workerRuntimeConfig"),
            {"wire_protocol": "openai_responses", "reasoning_effort": "high", "thinking_required": True},
        )
