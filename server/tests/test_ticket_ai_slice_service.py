"""工单 AI 分析拆分链路（阶段三）单元测试。

覆盖范围：
- 拆分规划 build_slice_plan：不拆边界 / 大文件独立成片 / 小文件合并 / 片数收敛
- 规划/取证/汇总 prompt 组装的关键约束（禁整读、findings 契约、schema 引用）
- slicePlan 契约段构建（三种角色的键位正确性）
- 配置聚合读写的键位与收敛口径
"""

import unittest
from unittest.mock import MagicMock, patch

from modules.ticket.enums.ticket_enums import TicketAiAnalysisStatus
from modules.ticket.service.ai.ticket_ai_slice_service import (
    CONFIG_SLICE_ENABLED,
    CONFIG_SLICE_MAX_SLICES,
    CONFIG_SLICE_MIN_BYTES_TO_SLICE,
    CONFIG_SLICE_SINGLE_FILE_MAX_BYTES,
    SlicePlanItem,
    TicketAiSliceService,
)


def _fake_db() -> MagicMock:
    return MagicMock()


class _FakeConfigRow:
    """模拟 sys_config 行对象（get_slice_config_async 读取用）。"""

    def __init__(self, value: str) -> None:
        self.config_value = value


class SlicePlanTests(unittest.TestCase):
    """拆分规划测试。"""

    def test_plan_none_when_manifest_missing(self):
        """manifest 缺失/非 dict 返回 None（走单任务）。"""
        self.assertIsNone(TicketAiSliceService.build_slice_plan(_fake_db(), None))
        self.assertIsNone(TicketAiSliceService.build_slice_plan(_fake_db(), "not-a-dict"))
        self.assertIsNone(TicketAiSliceService.build_slice_plan(_fake_db(), {"files": []}))

    def test_plan_none_below_min_bytes(self):
        """内容总量低于阈值不拆。"""
        with patch.object(TicketAiSliceService, "_get_min_bytes_to_slice", return_value=61440):
            manifest = {"files": [{"name": "a.log", "bytes": 10240}]}
            self.assertIsNone(TicketAiSliceService.build_slice_plan(_fake_db(), manifest))

    def test_big_files_independent_small_files_merged(self):
        """大文件独立成片、小文件相邻合并。"""
        with (
            patch.object(TicketAiSliceService, "_get_min_bytes_to_slice", return_value=0),
            patch.object(TicketAiSliceService, "_get_single_file_max_bytes", return_value=153600),
        ):
            manifest = {
                "files": [
                    {"name": "a_pos.log", "bytes": 200000},
                    {"name": "b_push.log", "bytes": 20000},
                    {"name": "c_ej.log", "bytes": 8000},
                    {"name": "d_ui.log", "bytes": 5000},
                    {"name": "e_net.log", "bytes": 15000},
                ]
            }
            plan = TicketAiSliceService.build_slice_plan(_fake_db(), manifest)
            self.assertIsNotNone(plan)
            self.assertEqual(len(plan), 3)
            self.assertEqual(plan[0].slice_target, "a_pos.log")
            self.assertEqual(plan[0].content_bytes, 200000)
            # 相邻合并组（30KB 组阈值）：b+c 合计 28KB 一组、d+e 合计 20KB 一组
            self.assertIn("b_push.log", plan[1].slice_target)
            self.assertIn("c_ej.log", plan[1].slice_target)
            self.assertIn("d_ui.log", plan[2].slice_target)
            self.assertIn("e_net.log", plan[2].slice_target)
            # 统一编号 1..N
            self.assertEqual([item.slice_no for item in plan], [1, 2, 3])

    def test_slices_converged_to_max(self):
        """片数超 maxSlices 时收敛为"其余文件"片。"""
        with (
            patch.object(TicketAiSliceService, "_get_min_bytes_to_slice", return_value=0),
            patch.object(TicketAiSliceService, "_get_max_slices", return_value=4),
            patch.object(TicketAiSliceService, "_get_single_file_max_bytes", return_value=153600),
        ):
            manifest = {"files": [{"name": f"f{i}.log", "bytes": 80000} for i in range(7)]}
            plan = TicketAiSliceService.build_slice_plan(_fake_db(), manifest)
            self.assertEqual(len(plan), 4)
            # 第 4 片是"其余文件"合并片
            self.assertIn("f3.log", plan[3].slice_target)
            self.assertIn("f6.log", plan[3].slice_target)


class SlicePromptTests(unittest.TestCase):
    """prompt 组装约束测试。"""

    def test_planning_prompt_forbids_forensic(self):
        """规划轮 prompt 明确禁止取证与读正文。"""
        prompt = TicketAiSliceService.build_planning_prompt()
        self.assertIn("slice_plan_result.json", prompt)
        self.assertIn("严禁启动 codex", prompt)

    def test_forensic_prompt_forbids_full_read(self):
        """取证 prompt 必须包含禁整读约束与 findings 契约。"""
        item = SlicePlanItem(
            slice_no=2, slice_target="a.log", slice_scope="file", content_bytes=200000, summary=""
        )
        prompt = TicketAiSliceService.build_forensic_prompt(item, 4)
        self.assertIn("Get-Content -Raw", prompt)
        self.assertIn("findings.json", prompt)
        self.assertIn("第 2/4 片", prompt)
        # 回复一行 JSON 的约定（服务端解析依赖）
        self.assertIn('"status":"ok"', prompt)

    def test_merge_prompt_includes_slice_summaries(self):
        """汇总 prompt 注入各片摘要并要求按标准 schema 输出。"""
        prompt = TicketAiSliceService.build_merge_prompt(
            123,
            [
                {"sliceNo": 1, "target": "a.log", "findingCount": 3, "topFindings": ["超时"]},
                {"sliceNo": 2, "target": "b.log", "findingCount": 0, "topFindings": []},
            ],
        )
        self.assertIn("第 1 片", prompt)
        self.assertIn("超时", prompt)
        self.assertIn("result schema", prompt)

    def test_merge_prompt_zero_clue_behavior(self):
        """汇总 prompt 必须包含 0 线索时的行为指令（不臆测、不敷衍终态）。"""
        prompt = TicketAiSliceService.build_merge_prompt(123, [])
        self.assertIn("（各片无有效发现）", prompt)
        self.assertIn("线索数均为 0", prompt)
        self.assertIn("needs_human_review", prompt)
        self.assertIn("禁止编造结论", prompt)


class SlicePayloadExtensionTests(unittest.TestCase):
    """slicePlan 契约段测试。"""

    def test_planning_extension(self):
        ext = TicketAiSliceService.build_slice_payload_extension("planning", 0, 0, 0, "日志清单规划")
        self.assertEqual(ext["sliceRole"], "planning")
        self.assertEqual(ext["sliceNo"], 0)
        self.assertEqual(ext["totalSlices"], 0)

    def test_forensic_extension(self):
        ext = TicketAiSliceService.build_slice_payload_extension("forensic", 999, 2, 4, "a.log")
        self.assertEqual(ext["sliceRole"], "forensic")
        self.assertEqual(ext["parentTaskId"], 999)
        self.assertEqual(ext["sliceNo"], 2)
        self.assertEqual(ext["totalSlices"], 4)
        self.assertEqual(ext["sliceTarget"], "a.log")

    def test_merge_extension(self):
        ext = TicketAiSliceService.build_slice_payload_extension("merge", 999, 0, 4, "汇总归因")
        self.assertEqual(ext["sliceRole"], "merge")
        self.assertEqual(ext["sliceNo"], 0)


class DbTextClipTests(unittest.TestCase):
    """数据库短字段截断守卫测试（1406 Data too long 复发防护）。"""

    def test_clip_short_text_unchanged(self):
        """短文本与 None 原样保留。"""
        self.assertIsNone(TicketAiSliceService._clip_db_text(None))
        self.assertEqual(TicketAiSliceService._clip_db_text("子任务1待执行"), "子任务1待执行")

    def test_clip_long_text_to_190(self):
        """超长文本截断到 190 并带省略标记。"""
        clipped = TicketAiSliceService._clip_db_text("x" * 500)
        self.assertEqual(len(clipped), 190)
        self.assertTrue(clipped.endswith("..."))

    def test_merged_slice_target_long_desc_clipped(self):
        """25 个同尺寸文件拆 4 片：合并片 status_desc（含 16 个文件名）落库前被截断。"""
        files = (
            [{"name": f"2026-12-08.log.{i}", "bytes": 5000000} for i in range(19)]
            + [{"name": f"other{i}.log", "bytes": 100000} for i in range(6)]
        )
        with (
            patch.object(TicketAiSliceService, "_get_min_bytes_to_slice", return_value=0),
            patch.object(TicketAiSliceService, "_get_max_slices", return_value=4),
            patch.object(TicketAiSliceService, "_get_single_file_max_bytes", return_value=153600),
        ):
            plan = TicketAiSliceService.build_slice_plan(_fake_db(), {"files": files})
        self.assertEqual(len(plan), 4)
        for item in plan:
            desc = f"子任务{item.slice_no}待执行：{item.slice_target}"
            self.assertLessEqual(
                len(TicketAiSliceService._clip_db_text(desc)), 190,
                f"slice{item.slice_no} 的 status_desc 截断后仍超 varchar(200) 安全长度",
            )


class SliceConfigTests(unittest.TestCase):
    """配置聚合读写测试（键位与收敛口径）。"""

    def test_config_defaults_keys(self):
        """默认配置键位完整。"""
        defaults = TicketAiSliceService.SLICE_CONFIG_DEFAULTS
        self.assertEqual(
            set(defaults.keys()), {"enabled", "maxSlices", "minBytesToSlice", "singleFileMaxBytes"}
        )
        self.assertFalse(defaults["enabled"])
        self.assertEqual(defaults["maxSlices"], 4)

    def test_config_key_constants(self):
        """sys_config 键名常量与文档口径一致。"""
        self.assertEqual(CONFIG_SLICE_ENABLED, "ticket.ai.slice.enabled")
        self.assertEqual(CONFIG_SLICE_MAX_SLICES, "ticket.ai.slice.maxSlices")
        self.assertEqual(CONFIG_SLICE_MIN_BYTES_TO_SLICE, "ticket.ai.slice.minBytesToSlice")
        self.assertEqual(CONFIG_SLICE_SINGLE_FILE_MAX_BYTES, "ticket.ai.slice.singleFileMaxBytes")

    def test_max_slices_bounds(self):
        """maxSlices 收敛 2~6。"""
        db = _fake_db()
        with patch.object(TicketAiSliceService, "_get_config_text", return_value="99"):
            self.assertEqual(TicketAiSliceService._get_max_slices(db), 6)
        with patch.object(TicketAiSliceService, "_get_config_text", return_value="1"):
            self.assertEqual(TicketAiSliceService._get_max_slices(db), 2)
        with patch.object(TicketAiSliceService, "_get_config_text", return_value="abc"):
            self.assertEqual(TicketAiSliceService._get_max_slices(db), 4)

    def test_inherit_context_strips_planning_keys(self):
        """层级上下文继承剥离规划轮专属键并保留配置快照。"""
        parent = MagicMock()
        parent.analysis_context = {
            "selectedAiProviderCode": "shuidi",
            "workerRuntimeConfig": {"max_output_tokens": 32768},
            "sliceRole": "planning",
            "sliceManifest": {"files": []},
        }
        inherited = TicketAiSliceService._inherit_parent_context(parent, {"sliceItem": {"sliceNo": 1}})
        self.assertEqual(inherited["selectedAiProviderCode"], "shuidi")
        self.assertIn("workerRuntimeConfig", inherited)
        self.assertIn("sliceItem", inherited)
        self.assertNotIn("sliceRole", inherited)
        self.assertNotIn("sliceManifest", inherited)


class AggregateFallbackTests(unittest.TestCase):
    """聚合回退测试：全部成功片 0 条线索时不创建汇总，回落单任务。"""

    def _make_row(self, task_id, slice_no, status, analysis_result=None):
        row = MagicMock()
        row.task_id = task_id
        row.slice_no = slice_no
        row.status = status
        row.analysis_result = analysis_result
        return row

    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiAnalysisService")
    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiDao")
    def test_zero_findings_fallback(self, mock_dao, mock_svc):
        """全部成功片 findings 均为空 → 主任务回落 CREATED 并重新排队。"""
        db = MagicMock()
        parent = MagicMock()
        parent.task_id = 100
        parent.analysis_context = {"sliceRole": "planning", "sliceManifest": {}}
        mock_dao.get_task_by_id_for_update.return_value = parent
        mock_dao.list_child_tasks.return_value = [
            self._make_row(201, 1, "success", {"slices": [{"sliceNo": 1, "findings": []}]}),
            self._make_row(202, 2, "success", {"slices": [{"sliceNo": 2, "findings": []}]}),
        ]
        result = TicketAiSliceService.aggregate_parent_status(db, 100)
        self.assertEqual(result["action"], "fallback")
        # 主任务状态经 DAO 回到 CREATED 待重新排队
        update_calls = mock_dao.update_task.call_args_list
        parent_updates = [c for c in update_calls if c.args[1] == 100]
        self.assertTrue(any(c.args[2].get("status") == TicketAiAnalysisStatus.CREATED.value for c in parent_updates))
        mock_svc.queue_task.assert_called_once_with(100)

    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiAnalysisService")
    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiDao")
    def test_zero_findings_fallback_without_slices_key(self, mock_dao, mock_svc):
        """旧版 ack 结构（无 slices 键）同样按 0 线索回落。"""
        db = MagicMock()
        parent = MagicMock()
        parent.task_id = 101
        parent.analysis_context = {}
        mock_dao.get_task_by_id_for_update.return_value = parent
        mock_dao.list_child_tasks.return_value = [
            self._make_row(211, 1, "success", {"status": "ok", "findingCount": 9}),
        ]
        result = TicketAiSliceService.aggregate_parent_status(db, 101)
        self.assertEqual(result["action"], "fallback")
        update_calls = mock_dao.update_task.call_args_list
        parent_updates = [c for c in update_calls if c.args[1] == 101]
        self.assertTrue(any(c.args[2].get("status") == TicketAiAnalysisStatus.CREATED.value for c in parent_updates))
        mock_svc.queue_task.assert_called_once_with(101)

    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiAnalysisService")
    @patch("modules.ticket.service.ai.ticket_ai_slice_service.TicketAiDao")
    def test_findings_present_creates_merge(self, mock_dao, mock_svc):
        """存在有效线索时不触发回退，走汇总创建分支。"""
        db = MagicMock()
        parent = MagicMock()
        parent.task_id = 102
        parent.analysis_context = {}
        mock_dao.get_task_by_id_for_update.return_value = parent
        mock_dao.list_child_tasks.return_value = [
            self._make_row(221, 1, "success", {"slices": [{"sliceNo": 1, "findings": [{"summary": "超时"}]}]}),
            self._make_row(222, 2, "failed", None),
        ]
        result = TicketAiSliceService.aggregate_parent_status(db, 102)
        self.assertEqual(result["action"], "merge_created")
        mock_svc.queue_task.assert_called()  # 汇总任务入队


if __name__ == "__main__":
    unittest.main()
