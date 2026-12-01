from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from services.ticket_ai_analysis_service import TicketAiAnalysisService
from services.ticket_ai_codex_config_service import TicketAiCodexConfigService


class TicketAiCodexConfigServiceTests(unittest.TestCase):
    """验证任务级 Codex Home 的配置文件复制规则。"""

    def test_copy_task_home_files_copies_relative_model_catalog(self) -> None:
        """配置模型目录为相对路径时，应同步复制到任务级 Codex Home。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_home = root / "source"
            target_home = root / "target"
            source_home.mkdir()
            (source_home / "config.toml").write_text(
                'model_catalog_json = "catalogs/models.json"\n',
                encoding="utf-8",
            )
            catalog_file = source_home / "catalogs" / "models.json"
            catalog_file.parent.mkdir()
            catalog_file.write_text('{"models": []}\n', encoding="utf-8")

            TicketAiCodexConfigService.copy_task_home_files(source_home, target_home)

            self.assertEqual(
                (target_home / "catalogs" / "models.json").read_text(encoding="utf-8"),
                '{"models": []}\n',
            )

    def test_copy_task_home_files_raises_for_missing_model_catalog(self) -> None:
        """配置引用的模型目录缺失时，应在启动 Worker 前返回明确错误。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_home = root / "source"
            target_home = root / "target"
            source_home.mkdir()
            (source_home / "config.toml").write_text(
                'model_catalog_json = "missing.json"\n',
                encoding="utf-8",
            )

            with self.assertRaisesRegex(FileNotFoundError, "model_catalog_json 文件不存在"):
                TicketAiCodexConfigService.copy_task_home_files(source_home, target_home)

    def test_copy_task_home_files_skips_unconfigured_model_catalog(self) -> None:
        """未配置模型目录时，应只复制基础文件并正常完成。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_home = root / "source"
            target_home = root / "target"
            source_home.mkdir()
            (source_home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")

            TicketAiCodexConfigService.copy_task_home_files(source_home, target_home)

            self.assertTrue((target_home / "config.toml").is_file())
            self.assertEqual(list(target_home.glob("*.json")), [])

    def test_copy_model_catalog_keeps_existing_task_catalog(self) -> None:
        """任务模型目录已存在时，即使源文件被清理也应保留重试现场。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_home = root / "source"
            target_home = root / "target"
            source_home.mkdir()
            target_home.mkdir()
            (target_home / "config.toml").write_text(
                'model_catalog_json = "models.json"\n',
                encoding="utf-8",
            )
            (target_home / "models.json").write_text('{"task": true}\n', encoding="utf-8")

            TicketAiCodexConfigService.copy_model_catalog(source_home, target_home)

            self.assertEqual(
                (target_home / "models.json").read_text(encoding="utf-8"),
                '{"task": true}\n',
            )

    def test_remove_otel_config_strips_legacy_managed_block(self) -> None:
        """历史 [otel] 托管块应被整体清除，其余配置保持不变。"""
        import tomllib

        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            (codex_home / "config.toml").write_text(
                'model = "gpt-test"\n'
                + "# --- ticket-ai otel begin (managed) ---\n"
                + "[otel]\n"
                + 'trace_exporter = { otlp-http = { endpoint = "https://old.example/observe/v1/traces" } }\n'
                + "# --- ticket-ai otel end (managed) ---\n",
                encoding="utf-8",
            )

            TicketAiCodexConfigService.remove_otel_config(codex_home)

            data = tomllib.loads((codex_home / "config.toml").read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "gpt-test")
            self.assertNotIn("otel", data)

    def test_remove_otel_config_skips_without_block(self) -> None:
        """config.toml 不存在或无托管块时不应改动文件。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            # config.toml 不存在：不创建、不报错
            TicketAiCodexConfigService.remove_otel_config(codex_home)
            self.assertFalse((codex_home / "config.toml").exists())

            # 无托管块：内容原样保留
            (codex_home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")
            before = (codex_home / "config.toml").read_text(encoding="utf-8")
            TicketAiCodexConfigService.remove_otel_config(codex_home)
            self.assertEqual((codex_home / "config.toml").read_text(encoding="utf-8"), before)

    # --- ticket_diag 段清理（自愈历史孤儿段/重复段头）---

    def test_remove_ticket_diag_sections_strips_orphan_and_managed_blocks(self) -> None:
        """无标记孤儿段与带标记托管块都应被整段清除，其余配置保持不变。"""
        import tomllib

        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            # 复刻历史受损现场：信任段正则吞掉 begin 标记后，孤儿段与托管块并存
            (codex_home / "config.toml").write_text(
                'model = "gpt-test"\n'
                + "[mcp_servers.node_repl]\n"
                + 'command = "node.exe"\n'
                + "[mcp_servers.ticket_diag]\n"
                + 'command = "agent.exe"\n'
                + 'env = { DIAG_TASK_TOKEN = "old-token" }\n'
                + "# --- ticket-diag mcp end (managed) ---\n"
                + "\n"
                + "# --- ticket-diag mcp begin (managed) ---\n"
                + "[mcp_servers.ticket_diag]\n"
                + 'command = "agent.exe"\n'
                + 'env = { DIAG_TASK_TOKEN = "new-token" }\n'
                + "# --- ticket-diag mcp end (managed) ---\n",
                encoding="utf-8",
            )

            changed = TicketAiCodexConfigService.remove_ticket_diag_sections(codex_home)

            self.assertTrue(changed)
            data = tomllib.loads((codex_home / "config.toml").read_text(encoding="utf-8"))
            self.assertEqual(data["model"], "gpt-test")
            # 无关 mcp_servers 段不应被误删
            self.assertIn("node_repl", data.get("mcp_servers", {}))
            self.assertNotIn("ticket_diag", data.get("mcp_servers", {}))

    def test_remove_ticket_diag_sections_keeps_clean_config_untouched(self) -> None:
        """无 ticket_diag 段时不应改动文件。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            # config.toml 不存在：不创建、不报错
            TicketAiCodexConfigService.remove_ticket_diag_sections(codex_home)
            self.assertFalse((codex_home / "config.toml").exists())

            # 无 ticket_diag 段：内容原样保留
            (codex_home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")
            before = (codex_home / "config.toml").read_text(encoding="utf-8")
            changed = TicketAiCodexConfigService.remove_ticket_diag_sections(codex_home)
            self.assertFalse(changed)
            self.assertEqual((codex_home / "config.toml").read_text(encoding="utf-8"), before)

    def test_copy_task_home_files_self_heals_duplicate_diag_headers(self) -> None:
        """重试现场存在重复 ticket_diag 段头时，应在解析模型目录前完成清理。"""
        import tomllib

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source_home = root / "source"
            target_home = root / "target"
            source_home.mkdir()
            (source_home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")
            # 受损的任务级现场：孤儿段与托管块并存（重复表头）
            target_home.mkdir()
            (target_home / "config.toml").write_text(
                "[mcp_servers.ticket_diag]\n"
                + 'command = "agent.exe"\n'
                + "# --- ticket-diag mcp end (managed) ---\n"
                + "# --- ticket-diag mcp begin (managed) ---\n"
                + "[mcp_servers.ticket_diag]\n"
                + 'command = "agent.exe"\n',
                encoding="utf-8",
            )

            # 修复前此调用会抛 tomllib.TOMLDecodeError
            TicketAiCodexConfigService.copy_task_home_files(source_home, target_home)

            data = tomllib.loads((target_home / "config.toml").read_text(encoding="utf-8"))
            self.assertNotIn("ticket_diag", data.get("mcp_servers", {}))

    # --- guardian 审查模型覆盖（模型目录补 worker 条目）---

    _CATALOG_TEMPLATE = {
        "models": [
            {
                "slug": "default-model",
                "display_name": "default-model",
                "context_window": 262144,
                "priority": 1000,
                "visibility": "list",
            }
        ]
    }

    def _write_task_home(self, codex_home: Path, catalog: dict | None = None) -> None:
        """构造带 model_catalog_json 的任务级 Codex Home。"""
        (codex_home / "config.toml").write_text(
            'model_catalog_json = "models.json"\n',
            encoding="utf-8",
        )
        if catalog is not None:
            (codex_home / "models.json").write_text(
                json.dumps(catalog, ensure_ascii=False),
                encoding="utf-8",
            )

    def test_patch_catalog_appends_worker_entry_with_override(self) -> None:
        """worker 模型不在目录时应补条目并设置审查模型覆盖为同款模型。"""
        import json

        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            self._write_task_home(codex_home, json.loads(json.dumps(self._CATALOG_TEMPLATE)))

            TicketAiAnalysisService._patch_codex_model_catalog_for_worker(codex_home, "qwen3.8-flash-ali")

            data = json.loads((codex_home / "models.json").read_text(encoding="utf-8"))
            slugs = [m["slug"] for m in data["models"]]
            self.assertIn("qwen3.8-flash-ali", slugs)
            worker_entry = next(m for m in data["models"] if m["slug"] == "qwen3.8-flash-ali")
            self.assertEqual(worker_entry["auto_review_model_override"], "qwen3.8-flash-ali")
            # 原有条目不受影响
            self.assertEqual(data["models"][0]["slug"], "default-model")

    def test_patch_catalog_sets_override_for_existing_entry(self) -> None:
        """目录已有 worker 条目时应仅补审查模型覆盖，不重复追加条目。"""
        import json

        catalog = {"models": [dict(self._CATALOG_TEMPLATE["models"][0], slug="qwen3.8-flash-ali")]}
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            self._write_task_home(codex_home, catalog)

            TicketAiAnalysisService._patch_codex_model_catalog_for_worker(codex_home, "qwen3.8-flash-ali")

            data = json.loads((codex_home / "models.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data["models"]), 1)
            self.assertEqual(data["models"][0]["auto_review_model_override"], "qwen3.8-flash-ali")

    def test_patch_catalog_is_idempotent(self) -> None:
        """覆盖值已一致时不应重复改写（保留重试现场）。"""
        catalog = {
            "models": [
                dict(
                    self._CATALOG_TEMPLATE["models"][0],
                    slug="qwen3.8-flash-ali",
                    auto_review_model_override="qwen3.8-flash-ali",
                )
            ]
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            self._write_task_home(codex_home, catalog)
            before = (codex_home / "models.json").read_text(encoding="utf-8")

            TicketAiAnalysisService._patch_codex_model_catalog_for_worker(codex_home, "qwen3.8-flash-ali")

            self.assertEqual((codex_home / "models.json").read_text(encoding="utf-8"), before)

    def test_patch_catalog_skips_without_catalog_config(self) -> None:
        """未配置 model_catalog_json 时应跳过且不报错。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            (codex_home / "config.toml").write_text('model = "gpt-test"\n', encoding="utf-8")

            # 不抛异常即通过
            TicketAiAnalysisService._patch_codex_model_catalog_for_worker(codex_home, "qwen3.8-flash-ali")

    def test_patch_catalog_skips_on_missing_catalog_file(self) -> None:
        """目录文件缺失时应告警跳过，不阻断启动。"""
        with tempfile.TemporaryDirectory() as temp_dir:
            codex_home = Path(temp_dir)
            self._write_task_home(codex_home, catalog=None)

            # 不抛异常即通过
            TicketAiAnalysisService._patch_codex_model_catalog_for_worker(codex_home, "qwen3.8-flash-ali")


if __name__ == "__main__":
    unittest.main()
