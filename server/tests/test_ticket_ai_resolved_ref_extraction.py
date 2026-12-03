"""一期回传：repoResolution 提取与落库的回归测试。

覆盖：
- _extract_repo_resolution 四路兼容（camelCase / 蛇形 / 内层 payload / 模型对象）
- 非 dict 形态拒绝（None 返回）
- _mark_task_status 的 resolved 三字段 None 跳过与有值写入
（写入断言在 test_ticket_ai_task_status.py，此处聚焦提取）。
"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

_RESOLUTION = {
    "resolvedBranchName": "release/2.1.3",
    "resolvedRefType": "branch",
    "resolvedRefSource": "version_branch",
    "resolvedRefNote": "按版本匹配",
}


class ExtractRepoResolutionTests(unittest.TestCase):
    """验证多路响应形态下的 ref 解析事实提取。"""

    def test_extract_from_dump_camel_case(self):
        """网关链路：dump 顶层 camelCase 键优先命中。"""
        result = TicketAiAnalysisService._extract_repo_resolution(
            {"repoResolution": _RESOLUTION}, {"other": 1}, None
        )
        self.assertEqual(result, _RESOLUTION)

    def test_extract_from_dump_snake_case(self):
        """蛇形键兜底（历史/异常序列化形态）。"""
        result = TicketAiAnalysisService._extract_repo_resolution(
            {"repo_resolution": _RESOLUTION}, None, None
        )
        self.assertEqual(result, _RESOLUTION)

    def test_extract_from_response_payload_dict(self):
        """同进程链路：内层 payload dict 的 camelCase 键。"""
        result = TicketAiAnalysisService._extract_repo_resolution(
            {}, {"repoResolution": _RESOLUTION}, None
        )
        self.assertEqual(result, _RESOLUTION)

    def test_extract_from_response_object_attr(self):
        """同进程链路：Pydantic 模型对象属性（getattr 四路兜底）。"""
        response_object = SimpleNamespace(repo_resolution=_RESOLUTION)
        result = TicketAiAnalysisService._extract_repo_resolution({}, {}, response_object)
        self.assertEqual(result, _RESOLUTION)

    def test_extract_priority_first_hit_wins(self):
        """多路同时存在时按 camelCase dump → snake dump → payload → object 顺序。"""
        response_object = SimpleNamespace(repo_resolution={"resolvedBranchName": "object-branch"})
        result = TicketAiAnalysisService._extract_repo_resolution(
            {"repoResolution": _RESOLUTION}, {"repoResolution": {"resolvedBranchName": "payload"}}, response_object
        )
        self.assertEqual(result["resolvedBranchName"], "release/2.1.3")

    def test_extract_rejects_non_dict(self):
        """非 dict 形态（字符串/列表/None）一律返回 None。"""
        for bad in ("text", ["list"], None):
            self.assertIsNone(
                TicketAiAnalysisService._extract_repo_resolution({"repoResolution": bad}, None, None)
            )

    def test_extract_returns_none_when_all_missing(self):
        """全部形态都缺失时返回 None（不抛异常）。"""
        self.assertIsNone(TicketAiAnalysisService._extract_repo_resolution(None, None, None))
        self.assertIsNone(TicketAiAnalysisService._extract_repo_resolution({}, SimpleNamespace(), None))

    @patch("modules.ticket.service.ai.ticket_ai_analysis_service.TicketAiDao.update_task")
    def test_mark_status_writes_tag_resolution(self, update_task: Mock):
        """tag 命中场景：tag: 前缀值与 tag 类型完整落列。"""
        TicketAiAnalysisService._mark_task_status(
            Mock(),
            2001,
            status="success",
            status_desc="分析成功",
            resolved_branch_name="tag:v2.1.3",
            resolved_ref_type="tag",
            resolved_ref_source="version_tag",
        )

        update_data = update_task.call_args.args[2]
        self.assertEqual(update_data["resolved_branch_name"], "tag:v2.1.3")
        self.assertEqual(update_data["resolved_ref_type"], "tag")
        self.assertEqual(update_data["resolved_ref_source"], "version_tag")


if __name__ == "__main__":
    unittest.main()
