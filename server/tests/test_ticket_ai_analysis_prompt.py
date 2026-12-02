import unittest
from types import SimpleNamespace

from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService


class TicketAiAnalysisPromptTests(unittest.TestCase):
    """验证工单 AI 分析提示词对日志模式的约束。"""

    def test_hybrid_prompt_requires_source_log_search(self):
        """hybrid 模式下应强制 Agent 检索完整日志目录，避免只依赖摘要。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="hybrid",
        )

        self.assertIn("摘要只作为定位索引", prompt)
        self.assertIn("source_logs_manifest.json", prompt)
        self.assertIn("至少对 D:/workspace/task/source_logs/ 执行一次", prompt)
        self.assertIn("不要只引用 logs_ai_digest.txt", prompt)

    def test_prompt_forbids_shell_file_write_for_final_json(self):
        """提示词应明确要求直接输出最终 JSON，避免 Worker 自行用 shell/heredoc 写结果文件。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="digest",
        )

        self.assertIn("不要调用 shell、python 或 PowerShell", prompt)
        self.assertIn("去创建、写入、拼接任何结果文件", prompt)
        self.assertIn("不要使用 heredoc", prompt)
        self.assertIn("系统会自动保存结果文件", prompt)

    def test_prompt_supports_agent_log_cache_path(self):
        """Agent 复用日志缓存时，提示词应指向缓存目录而不是任务临时目录。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="hybrid",
            source_logs_path="D:/workspace/log_cache/ticket_1/log_pull_2/source_logs",
        )

        self.assertIn("D:/workspace/log_cache/ticket_1/log_pull_2/source_logs/", prompt)
        self.assertNotIn("D:/workspace/task/source_logs/ 执行一次", prompt)

    def test_result_schema_accepts_serialized_ids_and_analysis_extensions(self):
        """结果 Schema 应兼容 BIGINT 字符串和提示词约定的扩展分析字段。"""
        mapping = SimpleNamespace(
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
        )
        ticket = SimpleNamespace(ticket_id=2044099516136448, project_id=2011261968542720)
        schema = TicketAiAnalysisService._build_result_schema(ticket, mapping, "1.3.9.5")
        payload = {
            "ticket_id": str(ticket.ticket_id),
            "project_id": "WE-惠康",
            "version_key": "wemn_vender_master_1.3.9.5",
            "repo_url": mapping.repo_url,
            "branch_name": mapping.branch_name,
            "root_cause": "root cause",
            "analysis_summary": "summary",
            "related_files": [],
            "related_functions": [],
            "fix_suggestion": "fix",
            "confidence": "high",
            "evidence": [],
            "risk_items": [],
            "next_steps": [],
            "similar_cases": [],
            "sop_suggestion": "sop",
            "owner_suggestion": "owner",
            "monitoring_suggestion": "monitoring",
            "needs_human_review": False,
        }

        self.assertTrue(TicketAiAnalysisService._validate_analysis_result_schema(payload, schema))

    def test_normalized_result_uses_authoritative_ticket_ids(self):
        """归一化结果不应保留 Agent 误填的工单号或项目名称。"""
        mapping = SimpleNamespace(repo_url="repo", branch_name="main")
        ticket = SimpleNamespace(ticket_id=1001, project_id=2002)

        result = TicketAiAnalysisService._normalize_analysis_result(
            result_payload={"ticket_id": "wrong", "project_id": "项目名称"},
            ticket=ticket,
            mapping=mapping,
            version_key="v1",
        )

        self.assertEqual(result["ticket_id"], 1001)
        self.assertEqual(result["project_id"], 2002)

    def test_prompt_injects_object_array_contract_from_schema(self):
        """传入结果 schema 时，提示词应注入对象元素数组的结构约定与 final_summary 禁令。

        背景：INC00002334448 复盘——prompt 从未把 schema 的对象数组结构告诉模型，
        追问链路又漏带提示词模板，qwen 把 suspected_systems 写成字符串数组并
        自创 final_summary 字段，两轮输出同型违规导致任务失败。
        """
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            project_id=2002,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )
        schema = TicketAiAnalysisService._build_result_schema(ticket, mapping, "v1")

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="digest",
            result_schema=schema,
        )

        # 对象元素数组契约：从 schema 动态生成，含子字段说明
        self.assertIn("【结果结构约定（元素为对象的数组字段）】", prompt)
        self.assertIn("- suspected_systems：元素必须是 JSON 对象", prompt)
        self.assertIn('"system": <系统/应用编码，如 cpos-df>', prompt)
        self.assertIn("- diagnostic_plan：元素必须是 JSON 对象", prompt)
        self.assertIn("- evidence_chain：元素必须是 JSON 对象", prompt)
        # final_summary 禁令与 result.schema.json 指引
        self.assertIn("schema 中不存在 final_summary", prompt)
        self.assertIn("result.schema.json", prompt)

    def test_prompt_contract_absent_without_schema(self):
        """未传 schema 时（旧调用方），提示词不应出现空契约段占位异常。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="digest",
        )

        self.assertNotIn("【结果结构约定（元素为对象的数组字段）】", prompt)
        # final_summary 禁令是静态文案，始终保留
        self.assertIn("schema 中不存在 final_summary", prompt)

    def test_prompt_comment_timeline_block_rendered(self):
        """评论时间线非空时应渲染【工单评论时间线】段（评论此前从未进深度分析prompt）。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="digest",
            comment_timeline_text="2026-12-01 10:23:45 张三：已确认为券码问题",
        )

        self.assertIn("【工单评论时间线】", prompt)
        self.assertIn("2026-12-01 10:23:45 张三：已确认为券码问题", prompt)
        # 时间线段在图片识别段之后（图片平铺在前，评论脉络在后）
        self.assertGreater(prompt.find("【工单评论时间线】"), prompt.find("【工单附件图片信息（AI识别）】"))

    def test_prompt_comment_timeline_absent_when_empty(self):
        """时间线为空串时不产生该段（历史 prompt 指纹不变）。"""
        mapping = SimpleNamespace(
            project_name="门店系统",
            version_key="v1",
            repo_url="https://example.invalid/repo.git",
            branch_name="main",
            local_repo_path="D:/repo",
        )
        ticket = SimpleNamespace(
            ticket_id=1,
            ticket_no="INC001",
            title="支付失败",
            description="用户反馈支付失败",
        )

        prompt = TicketAiAnalysisService._build_prompt(
            "D:/workspace/task",
            mapping,
            ticket,
            log_analysis_mode="digest",
        )

        self.assertNotIn("【工单评论时间线】", prompt)


if __name__ == "__main__":
    unittest.main()
