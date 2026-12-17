"""任务级 Codex Responses 输出代理的配置与生命周期编排。"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any

from services.ticket_ai_output_proxy_service import TicketAiOutputProxyError, TicketAiOutputProxyService


class TicketAiCodexOutputRuntime:
    """仅临时修改活动 Provider 的端点，结束时恢复配置，不持久化代理地址。"""

    def __init__(self, codex_home: Path, runtime_config: dict[str, Any]):
        """保存任务配置路径，未启用代理时不修改任何配置。"""
        self.config_file = codex_home / "config.toml"
        self.runtime_config = runtime_config
        self.proxy: TicketAiOutputProxyService | None = None
        self.original_config: str | None = None

    def start(self) -> None:
        """按实际活动 Provider 协议启用代理，配置错误明确失败。"""
        limit = self.runtime_config.get("max_output_tokens")
        if type(limit) is not int or limit <= 0:
            return
        try:
            original = self.config_file.read_text(encoding="utf-8")
            config = tomllib.loads(original)
            provider_name = config.get("model_provider", "")
            provider = config.get("model_providers", {}).get(provider_name, {})
            requested_wire = self.runtime_config.get("wire_protocol")
            fallback_wire = {"openai_responses": "responses", "openai_chat_completions": "chat"}.get(
                requested_wire, requested_wire
            ) or "responses"
            # 活动 Provider 的协议优先于顶层配置；不能把实际 chat 请求误判为 responses。
            wire = provider.get("wire_api", config.get("wire_api", fallback_wire))
            if not TicketAiOutputProxyService.should_enable("codex", wire, limit):
                return
            upstream = provider.get("base_url", "")
            if not provider_name or not upstream:
                raise TicketAiOutputProxyError("输出上限代理需要明确的活动 Provider base_url 配置")
            # 只替换实际活动 Provider；不能改其他 Provider 或 MCP 的 URL。
            section_pattern = (
                rf'(?ms)^\[model_providers\.(?:{re.escape(provider_name)}|"{re.escape(provider_name)}")\]'
                r'[^\n]*\n.*?(?=^\[|\Z)'
            )
            match = re.search(section_pattern, original)
            if match is None:
                raise TicketAiOutputProxyError("无法定位输出上限代理的活动 Provider 配置段")
            self.proxy = TicketAiOutputProxyService(str(upstream), limit)
            self.proxy.start()
            section, changed = re.subn(
                r'(?m)^([ \t]*base_url[ \t]*=[ \t]*)(?:"[^"\n]*"|\x27[^\x27\n]*\x27)',
                lambda item: item.group(1) + json.dumps(self.proxy.base_url),
                match.group(0), count=1,
            )
            if changed != 1:
                raise TicketAiOutputProxyError("无法替换输出上限代理的活动 Provider 地址")
            patched = original[:match.start()] + section + original[match.end():]
            patched_config = tomllib.loads(patched)
            actual = patched_config["model_providers"][provider_name]["base_url"]
            if actual != self.proxy.base_url:
                raise TicketAiOutputProxyError("输出上限代理端点校验失败")
            self.original_config = original
            self.config_file.write_text(patched, encoding="utf-8")
        except TicketAiOutputProxyError:
            self.close()
            raise
        except (OSError, ValueError, KeyError, TypeError):
            self.close()
            raise TicketAiOutputProxyError("输出上限代理任务配置失败") from None

    def raise_if_failed(self) -> None:
        """仅启用时检测后台传输异常，不静默绕过已要求的输出限制。"""
        if self.proxy is not None:
            self.proxy.raise_if_failed()

    def close(self) -> None:
        """先恢复持久化端点，再关闭本次任务的监听与上游连接。"""
        try:
            if self.original_config is not None:
                self.config_file.write_text(self.original_config, encoding="utf-8")
                self.original_config = None
        except OSError:
            raise TicketAiOutputProxyError("输出上限代理结束后恢复任务配置失败") from None
        finally:
            if self.proxy is not None:
                self.proxy.close()
                self.proxy = None
