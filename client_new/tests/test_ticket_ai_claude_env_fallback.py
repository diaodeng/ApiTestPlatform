"""验证 Claude 执行器进程环境变量的端点兜底逻辑。

背景：服务端只在 anthropic_messages 协议才下发 ANTHROPIC_BASE_URL，
openai_* 协议 Provider 走 claude 执行器时快照里只有 OPENAI_BASE_URL。
Claude Code 只认进程环境与 settings.json（不读工作区 .env），缺
ANTHROPIC_BASE_URL 会直连 api.anthropic.com 被官方地区封锁（HTTP 403）。
"""

from __future__ import annotations

import unittest
from pathlib import Path

from services.ticket_ai_analysis_service import TicketAiAnalysisService


class LoadWorkerEnvClaudeFallbackTests(unittest.TestCase):
    """_load_worker_env claude 分支的端点兜底与归一化测试。"""

    def _load(self, overrides: dict[str, str], ai_home: Path | None = None) -> dict[str, str]:
        """以给定覆盖项调用 _load_worker_env 并返回合并后的环境字典。"""
        return TicketAiAnalysisService._load_worker_env(ai_home, "claude", overrides)

    def test_openai_base_url_fallback_written_when_anthropic_missing(self):
        """快照只有 OPENAI_BASE_URL 时必须兜底映射为 ANTHROPIC_BASE_URL。"""
        env = self._load(
            {
                "OPENAI_BASE_URL": "https://ai-router.dmall.com/v1",
                "ANTHROPIC_API_KEY": "test-key",
            }
        )
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://ai-router.dmall.com")

    def test_anthropic_base_url_takes_precedence(self):
        """快照已含 ANTHROPIC_BASE_URL 时不得被 OPENAI_BASE_URL 覆盖。"""
        env = self._load(
            {
                "OPENAI_BASE_URL": "https://openai.example/v1",
                "ANTHROPIC_BASE_URL": "https://anthropic.example/v1",
            }
        )
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://anthropic.example")

    def test_v1_suffix_stripped_for_claude_code(self):
        """兜底得到的地址须剥离 /v1 后缀，避免拼出 /v1/v1/messages 404。"""
        env = self._load({"OPENAI_BASE_URL": "https://ai-router.dmall.com/v1"})
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://ai-router.dmall.com")
        self.assertFalse(env["ANTHROPIC_BASE_URL"].endswith("/v1"))

    def test_no_fallback_without_openai_base_url(self):
        """两个地址都缺失时不得凭空捏造 ANTHROPIC_BASE_URL。"""
        env = self._load({"ANTHROPIC_API_KEY": "test-key"})
        self.assertEqual(str(env.get("ANTHROPIC_BASE_URL") or ""), "")

    def test_claude_config_dir_still_set(self):
        """兜底不得影响任务级配置目录隔离（CLAUDE_CONFIG_DIR）。"""
        home = Path("/tmp/fake-claude-home")
        env = self._load({"OPENAI_BASE_URL": "https://ai-router.dmall.com/v1"}, ai_home=home)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(home))


if __name__ == "__main__":
    unittest.main()
