"""取证子任务 findings.json 读盘回传测试（INC00002380675 缺陷修复）。

覆盖 _load_forensic_findings_for_result：
- 正常 slices 契约结构 → 返回解析后的 dict；
- 文件缺失 / JSON 损坏 / 结构不符 → 返回 None（调用方按取证失败处理）。
"""

import json
import tempfile
import unittest
from pathlib import Path

from services.ticket_ai_analysis_service import TicketAiAnalysisService


class LoadForensicFindingsTests(unittest.TestCase):
    """Agent 端取证产物读盘组装测试。"""

    def _workspace(self, content: str | None) -> Path:
        """构造带 findings.json 的临时工作区，content=None 时不写文件。"""
        tmp = tempfile.mkdtemp()
        ws = Path(tmp)
        if content is not None:
            (ws / "findings.json").write_text(content, encoding="utf-8")
        return ws

    def test_valid_findings_returned(self):
        """标准 slices 契约结构 → 原样返回解析结果。"""
        payload = {
            "slices": [
                {
                    "sliceNo": 1,
                    "target": "a.log",
                    "findings": [
                        {"summary": "连接超时", "file": "a.log", "lineStart": 10, "lineEnd": 12}
                    ],
                }
            ]
        }
        ws = self._workspace(json.dumps(payload, ensure_ascii=False))
        result = TicketAiAnalysisService._load_forensic_findings_for_result(ws)
        self.assertIsNotNone(result)
        self.assertEqual(result["slices"][0]["findings"][0]["summary"], "连接超时")

    def test_missing_file_returns_none(self):
        """findings.json 未落盘（模型未执行取证）→ None。"""
        ws = self._workspace(None)
        self.assertIsNone(TicketAiAnalysisService._load_forensic_findings_for_result(ws))

    def test_corrupt_json_returns_none(self):
        """JSON 损坏（截断/非法字符）→ None 不装成功。"""
        ws = self._workspace('{"slices": [{"sliceNo": 1, ')
        self.assertIsNone(TicketAiAnalysisService._load_forensic_findings_for_result(ws))

    def test_wrong_structure_returns_none(self):
        """结构不符合 slices 契约（如误写 ack 或其他内容）→ None。"""
        ws = self._workspace(json.dumps({"status": "ok", "findingCount": 9}))
        self.assertIsNone(TicketAiAnalysisService._load_forensic_findings_for_result(ws))


if __name__ == "__main__":
    unittest.main()
