from __future__ import annotations

import asyncio
import bz2
import gzip
import hashlib
import json
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import threading
import zipfile
import time
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

import py7zr
from dotenv import dotenv_values
from loguru import logger
import httpx

from server.config import AgentConfig
from services.backend_log_evidence_prefetch import BackendLogEvidencePrefetchService
from services.ticket_ai_codex_config_service import TicketAiCodexConfigService
from services.ticket_ai_codex_output_runtime import TicketAiCodexOutputRuntime
from services.ticket_ai_output_proxy_service import TicketAiOutputProxyError
from services.ticket_ai_forensic_result_service import TicketAiForensicResultService
from services.ticket_ai_observability_service import TicketAiObservabilityService
from services.ticket_ai_result_schema_service import TicketAiResultSchemaService
from services.ticket_ai_repos.branch_resolver import RefResolution, resolve_ref_for_version
from services.ticket_ai_repos.candidate_repo_service import CandidateRepoService
from utils.common import get_client_root_dir
from utils.json_repair import repair_json_text
from utils.subprocess_util import build_hidden_subprocess_kwargs

EventSender = Callable[[dict[str, Any]], Awaitable[None]]


class TicketAiAnalysisService:
    """
    client_new 侧工单 AI 分析执行服务，支持多种 AI Provider（Codex、Claude Code 等）。
    """

    DEFAULT_TIMEOUT_SEC = 3600
    DEFAULT_WORKER_COMMAND = "codex exec"
    DEFAULT_WORKER_SANDBOX = "workspace-write"
    DEFAULT_LOG_DIGEST_MAX_CHARS = 300000
    DEFAULT_LOG_DIGEST_MAX_MATCHES_PER_FILE = 80
    # 回传 raw_output 的摘要长度（字符）：完整 stdout 可达数 MB，整包回传会造成
    # WebSocket 分片传输与服务端 JSON 解析的百 MB 级内存峰值（历史 OOM 诱因）。
    # 头部摘要足以诊断失败原因；完整内容留在本地 worker.stdout.txt。
    RAW_OUTPUT_SUMMARY_CHARS = 8000
    # 失败/超时路径 token 用量兜底提取的文本长度上限：正常 usage 载荷在 KB 量级，
    # 超过该长度的 stdout/stderr 不再做通用 JSON 修复扫描（命中率极低且重型）。
    MAX_TOKEN_USAGE_TEXT_LENGTH = 200_000

    # --- 整包日志下载重试（2026-12-15 实锤：_ssl.c:1059 握手超时一票否决整个任务）---
    # 下载失败异常会冒泡到任务主 try 按 AI_WORKER_EXECUTION_ERROR 置败，而 CDN
    # （cpos.rtacdn-os.com 等）的瞬时握手超时重试即可恢复，故对齐服务端日志拉取
    # 下载链路（ticket_log_pull_service._DOWNLOAD_MAX_RETRIES=3）的可重试口径：
    # 连接/超时/传输层错误 + HTTP 5xx 重试，4xx 不重试；退避 2/5/10 秒。
    DOWNLOAD_MAX_RETRIES = 3
    DOWNLOAD_RETRY_BACKOFF_SECONDS = (2.0, 5.0, 10.0)

    # --- Provider 运行时配置映射 ---
    # 每种 provider_type 对应一组 CLI 行为，新增 AI 工具时只需在此追加条目。
    PROVIDER_WORKER_MAP: dict[str, dict[str, Any]] = {
        "codex": {
            "command": "codex exec",
            "sandbox": "workspace-write",
            "code_arg_flag": "-C",            # 代码目录参数
            "output_mode": "file",             # 结果从文件读取
            "output_schema_flag": "--output-schema",
            "output_file_flag": "--output-last-message",
            # stdout 输出 JSONL 事件流，其中 turn.completed 事件携带 Token 用量；
            # 结果本体仍从 --output-last-message 文件读取，不受事件流影响。
            "json_output_flag": "--json",
            # resume 方式：codex 0.149+ 为子命令形态 `codex exec resume <SESSION_ID>`
            # （旧版 --resume 旗标已不被支持，会报 unexpected argument 秒退）；
            # resume_command_mode 控制参数拼接位置：subcommand=插到 exec 之后，
            # flag=作为旗标追加到命令尾部（claude 用）。
            "resume_flag": "resume",
            "resume_command_mode": "subcommand",
            "model_flag": "-m",
            "skip_git_check_flag": "--skip-git-repo-check",
        },
        "claude": {
            "command": "claude -p",
            "sandbox": None,                   # Claude Code 无沙箱参数
            "code_arg_flag": "--add-dir",      # 代码目录参数
            "output_mode": "stdout",            # 结果从 stdout 解析
            "output_schema_flag": "--json-schema",  # 结构化输出 schema（传 JSON 字符串，非文件）
            "output_file_flag": None,           # 不支持输出到文件
            "resume_flag": "--resume",
            "resume_command_mode": "flag",
            "model_flag": "--model",
            "skip_git_check_flag": None,
            "output_format_flag": "--output-format",  # 非交互输出的格式参数
            "output_format": "json",                   # 输出为单行 JSON，便于解析 structured_output
            "permission_mode_flag": "--permission-mode",
            "permission_mode": "plan",                 # 只分析不改代码的只读权限模式
            "allowed_tools_flag": "--allowedTools",
            "allowed_tools": "Read,Grep,Glob,Bash(rg *)",
            "stdin_placeholder": "-",                  # prompt 从 stdin 读取的占位符
        },
    }
    DEFAULT_LOG_DIGEST_CONTEXT_LINES = 3
    DEFAULT_LOG_DIGEST_MAX_LINE_CHARS = 1200
    TIMESTAMP_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})")

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        """
        将值转换为可 JSON 序列化内容。
        :param value: 原始值
        :return: 可序列化值
        """
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, dict):
            return {key: TicketAiAnalysisService._json_safe_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [TicketAiAnalysisService._json_safe_value(item) for item in value]
        if isinstance(value, tuple):
            return [TicketAiAnalysisService._json_safe_value(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    @classmethod
    def _dumps(cls, value: Any, *, indent: int | None = 2) -> str:
        """
        序列化 JSON。
        :param value: 原始值
        :param indent: 缩进
        :return: JSON 文本
        """
        return json.dumps(cls._json_safe_value(value), ensure_ascii=False, indent=indent)

    @classmethod
    def _load_codex_env(cls, codex_home: Path) -> dict[str, str]:
        """
        读取 Codex 配置目录中的 .env，并回退到当前进程环境变量。
        :param codex_home: Codex home 目录
        :return: 环境变量字典
        """
        env_values: dict[str, str] = {}
        env_file = codex_home / ".env"
        if env_file.exists():
            try:
                parsed = dotenv_values(env_file)
                for key, value in parsed.items():
                    if key and value is not None:
                        env_values[str(key)] = str(value)
            except Exception as exc:
                logger.warning(f"读取 Codex .env 失败: {exc}")
        for key, value in os.environ.items():
            env_values.setdefault(key, value)
        return env_values

    @staticmethod
    def _apply_env_overrides(env_values: dict[str, str], overrides: dict[str, Any] | None) -> dict[str, str]:
        """
        将请求下发的环境变量覆盖到 Worker 运行环境。
        :param env_values: 原始环境变量
        :param overrides: 覆盖项
        :return: 合并后的环境变量
        """
        merged_env = dict(env_values)
        if not isinstance(overrides, dict):
            return merged_env
        for key, value in overrides.items():
            if key in (None, "") or value in (None, ""):
                continue
            merged_env[str(key)] = str(value)
        return merged_env

    @staticmethod
    def _resolve_worker_api_key(
        provider_type: str,
        ai_home: Path | None,
        env_values: dict[str, str],
    ) -> tuple[str, str]:
        """
        解析 Worker 实际用于鉴权的 API Key，但不记录明文。
        Codex 的 model_providers 配置可能通过 experimental_bearer_token 覆盖
        auth.json，必须按 CLI 的实际优先级读取；其他 Provider 使用其约定的环境变量。
        :param provider_type: 当前 Provider 类型
        :param ai_home: 任务级配置目录
        :param env_values: 已合并的 Worker 环境变量
        :return: (API Key, 脱敏诊断中的来源标识)
        """
        if provider_type == "codex" and ai_home:
            config_file = ai_home / "config.toml"
            if config_file.exists():
                try:
                    config_text = config_file.read_text(encoding="utf-8")
                    bearer_match = re.search(
                        r'^\s*experimental_bearer_token\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s#]+))',
                        config_text,
                        flags=re.MULTILINE,
                    )
                    if bearer_match:
                        bearer_token = next(
                            (group for group in bearer_match.groups() if group is not None),
                            "",
                        ).strip()
                        if bearer_token:
                            return bearer_token, "config.toml.experimental_bearer_token"
                except OSError as exc:
                    logger.warning(f"读取任务级 Codex config.toml 鉴权配置失败，将回退 auth.json: {exc}")
            auth_file = ai_home / "auth.json"
            if auth_file.exists():
                try:
                    auth_data = json.loads(auth_file.read_text(encoding="utf-8"))
                    auth_key = str((auth_data or {}).get("OPENAI_API_KEY") or "").strip()
                    if auth_key:
                        return auth_key, "auth.json.OPENAI_API_KEY"
                except (OSError, json.JSONDecodeError, TypeError, AttributeError) as exc:
                    logger.warning(f"读取任务级 Codex auth.json 失败，将回退环境变量: {exc}")
            return str(env_values.get("OPENAI_API_KEY") or "").strip(), "OPENAI_API_KEY"
        if provider_type == "claude":
            return (
                str(env_values.get("ANTHROPIC_API_KEY") or env_values.get("OPENAI_API_KEY") or "").strip(),
                "ANTHROPIC_API_KEY/OPENAI_API_KEY",
            )
        return str(env_values.get("OPENAI_API_KEY") or "").strip(), "OPENAI_API_KEY"

    @staticmethod
    def _resolve_worker_base_url(
        provider_type: str,
        ai_home: Path | None,
        env_values: dict[str, str],
    ) -> str:
        """
        解析 Worker 实际请求的基础地址。
        Codex 优先使用任务级 config.toml 中的 base_url，与 CLI 的配置优先级保持一致；
        文件未配置或读取失败时才回退到环境变量。
        :param provider_type: 当前 Provider 类型
        :param ai_home: 任务级配置目录
        :param env_values: 已合并的 Worker 环境变量
        :return: 去除末尾斜杠后的基础地址，未配置时返回空字符串
        """
        if provider_type == "codex" and ai_home:
            config_file = ai_home / "config.toml"
            if config_file.exists():
                try:
                    config_text = config_file.read_text(encoding="utf-8")
                    match = re.search(r'^[ \t]*base_url\s*=\s*(["\'])(.*?)\1', config_text, flags=re.MULTILINE)
                    if match:
                        return match.group(2).strip().rstrip("/")
                except OSError as exc:
                    logger.warning(f"读取任务级 Codex config.toml 失败，将回退环境变量: {exc}")
        env_key = "ANTHROPIC_BASE_URL" if provider_type == "claude" else "OPENAI_BASE_URL"
        return str(env_values.get(env_key) or "").strip().rstrip("/")

    @staticmethod
    def _build_api_key_fingerprint(api_key: str) -> dict[str, Any]:
        """
        构造不包含明文 API Key 的鉴权指纹，用于关联问题日志。
        :param api_key: 原始 API Key
        :return: 是否存在、长度与 SHA-256 前 16 位组成的脱敏信息
        """
        normalized_key = str(api_key or "").strip()
        return {
            "api_key_present": bool(normalized_key),
            "api_key_length": len(normalized_key),
            "api_key_sha256_16": hashlib.sha256(normalized_key.encode("utf-8")).hexdigest()[:16]
            if normalized_key
            else "",
        }

    @classmethod
    def _build_worker_auth_diagnostic(
        cls,
        *,
        provider_type: str,
        provider_code: str,
        worker_model: str,
        ai_home: Path | None,
        env_values: dict[str, str],
    ) -> tuple[dict[str, Any], str]:
        """
        生成 Worker 鉴权故障诊断上下文，不暴露任何密钥明文。
        :param provider_type: 当前 Provider 类型
        :param provider_code: 当前 Provider 编码
        :param worker_model: 实际下发的模型名
        :param ai_home: 任务级配置目录
        :param env_values: 已合并的 Worker 环境变量
        :return: (诊断信息, 实际用于探测的 API Key)
        """
        api_key, api_key_source = cls._resolve_worker_api_key(provider_type, ai_home, env_values)
        diagnostic = {
            "provider_type": provider_type,
            "provider_code": provider_code or "<none>",
            "worker_model": worker_model or "<default>",
            "base_url": cls._resolve_worker_base_url(provider_type, ai_home, env_values) or "<none>",
            "api_key_source": api_key_source,
            **cls._build_api_key_fingerprint(api_key),
        }
        return diagnostic, api_key

    @staticmethod
    def _is_unauthorized_worker_failure(raw_stdout: str, raw_stderr: str) -> bool:
        """
        判断 Worker 输出是否包含需要进行鉴权探测的 401 错误。
        :param raw_stdout: Worker 标准输出
        :param raw_stderr: Worker 标准错误
        :return: 是否命中 401、Unauthorized 或 Invalid token 特征
        """
        output_text = f"{raw_stderr}\n{raw_stdout}".lower()
        return bool(
            re.search(
                r"\b401\b|\bunauthorized\b|\binvalid\s+token\b",
                output_text,
            )
        )

    @staticmethod
    async def _probe_codex_authentication(base_url: str, api_key: str) -> dict[str, Any]:
        """
        使用 GET /models 对 Codex 兼容 Provider 执行轻量鉴权探测，不调用模型推理。
        :param base_url: Provider OpenAI 兼容基础地址
        :param api_key: 实际请求使用的 API Key，仅用于请求头，不记录日志
        :return: 探测状态、请求 ID 或跳过/异常原因组成的脱敏结果
        """
        normalized_base_url = str(base_url or "").strip().rstrip("/")
        normalized_api_key = str(api_key or "").strip()
        if not normalized_base_url:
            return {"auth_probe": "skipped", "auth_probe_reason": "base_url_missing"}
        if not normalized_api_key:
            return {"auth_probe": "skipped", "auth_probe_reason": "api_key_missing"}
        if not normalized_base_url.lower().startswith(("http://", "https://")):
            return {"auth_probe": "skipped", "auth_probe_reason": "base_url_invalid"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
                response = await client.get(
                    f"{normalized_base_url}/models",
                    headers={"Authorization": f"Bearer {normalized_api_key}"},
                )
            return {
                "auth_probe": "completed",
                "auth_probe_http_status": response.status_code,
                "auth_probe_request_id": response.headers.get("x-request-id")
                or response.headers.get("request-id")
                or "",
            }
        except httpx.HTTPError as exc:
            return {
                "auth_probe": "failed",
                "auth_probe_error": f"{type(exc).__name__}: {str(exc)[:300]}",
            }

    @staticmethod
    def _inject_worker_model(command: list[str], model_name: str | None) -> list[str]:
        """
        将 Provider 选择的模型注入 Worker 命令参数。
        :param command: 原始 Worker 命令
        :param model_name: 模型名称
        :return: 注入后的 Worker 命令
        """
        normalized_model = str(model_name or "").strip()
        if not normalized_model:
            return list(command)
        command_parts = [str(part) for part in command]
        if "-m" in command_parts or "--model" in command_parts:
            return command_parts
        return [*command_parts, "-m", normalized_model]

    @classmethod
    def _prepare_codex_home(
        cls,
        workspace_dir: Path,
        provider_env_overrides: dict[str, str] | None = None,
        runtime_config: dict[str, Any] | None = None,
        mcp_config: dict[str, Any] | None = None,
        worker_model: str | None = None,
    ) -> Path:
        """
        准备独立的 Codex home 目录。
        :param workspace_dir: 当前任务工作区
        :param provider_env_overrides: Provider 环境变量覆盖项
        :param runtime_config: 服务端下发的运行时配置（wire协议/上下文/思考档位），
            存在时 patch 到任务级 config.toml，覆盖本机模板的对应值
        :param mcp_config: MCP 自助取证配置（context.diagMcp），存在时追加
            [mcp_servers.ticket_diag] 托管块与子进程环境变量
        :param worker_model: 本次 Worker 实际使用的模型名（-m 下发值），存在时
            patch 任务级模型目录：补 worker 模型条目并设置审查模型覆盖
        :return: Codex home 目录
        """
        source_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
        codex_home = workspace_dir / ".codex_home"
        overrides = provider_env_overrides or {}
        has_provider_keys = bool(overrides.get("OPENAI_BASE_URL") or overrides.get("OPENAI_API_KEY"))
        TicketAiCodexConfigService.copy_task_home_files(source_home, codex_home)
        # CLI 原生遥测已下线：清除历史工作区遗留的 [otel] 托管块，
        # 避免旧任务重试时凭残留 OTLP 配置继续向平台上报
        TicketAiCodexConfigService.remove_otel_config(codex_home)
        cls._trust_codex_workspace(codex_home, workspace_dir)
        if has_provider_keys:
            cls._patch_codex_config_for_provider(codex_home, overrides)
        # 运行时三件套（wire_api/model_context_window/model_reasoning_effort）
        # 最后 patch：在 provider 地址/密钥之后应用，保证服务端配置优先于本地模板。
        if runtime_config:
            cls._patch_codex_runtime_config(codex_home, runtime_config)
        # 模型目录补 worker 模型条目：guardian 自动审批审查器（--approve-for-me）
        # 只认模型目录内的模型，worker 模型不在目录时审查请求回落到目录默认
        # 审查模型——Provider token 无该模型权限时 403 fail-closed 拒绝工具调用
        #（MCP 工具、部分高危命令均受影响）。补条目并设置审查模型覆盖为
        # worker 同款模型，保证审查请求与 Worker 用同一 token 可调用的模型。
        if worker_model:
            cls._patch_codex_model_catalog_for_worker(codex_home, worker_model)
        # MCP 自助取证：最后追加（幂等托管块），codex 启动时按此拉起 stdio 子进程
        if mcp_config:
            cls._patch_codex_config_for_diag_mcp(codex_home, mcp_config)
        return codex_home

    # 运行时配置到 Codex config.toml 顶层键的映射；Responses 输出 token 不支持 CLI 配置键，
    # 由 TicketAiCodexOutputRuntime 代理写入真实请求体，不在此处映射。
    CODEX_WIRE_API_MAP: dict[str, str] = {
        "openai_responses": "responses",
        "openai_chat_completions": "chat",
        # 已是执行器原生取值时原样保留。
        "responses": "responses",
        "chat": "chat",
    }
    # reasoning_effort 的 max 在 Codex 侧取值域为 xhigh，此处做映射。
    CODEX_RUNTIME_KEY_MAP: dict[str, str] = {
        "context_window": "model_context_window",
    }
    CODEX_REASONING_EFFORT_MAP: dict[str, str] = {
        "off": "minimal",
        "low": "low",
        "medium": "medium",
        "high": "high",
        "max": "xhigh",
    }

    @staticmethod
    def _patch_codex_runtime_config(codex_home: Path, runtime_config: dict[str, Any]) -> None:
        """
        将服务端下发的运行时配置写入任务级 config.toml 顶层键。

        Codex 从 ~/.codex 复制的模板带有本机模型的 context window 与 reasoning
        档位，网关渠道（如 glm"始终思考"渠道）需要显式配置；这里仅覆盖下发了
        的键，未下发的保持模板原值。
        :param codex_home: 任务级 Codex 配置目录
        :param runtime_config: 运行时配置字典
        """
        config_file = codex_home / "config.toml"
        if not config_file.exists():
            return
        try:
            original_text = config_file.read_text(encoding="utf-8")
            # 历史写入的未知键不会控制 Responses 上限，删除后改由任务代理注入。
            config_text = re.sub(r"(?m)^[ \t]*model_max_output_tokens[ \t]*=.*\n?", "", original_text)
            updates: dict[str, Any] = {}
            wire_protocol = str(runtime_config.get("wire_protocol") or "").strip()
            if wire_protocol:
                mapped_wire = TicketAiAnalysisService.CODEX_WIRE_API_MAP.get(wire_protocol)
                if mapped_wire:
                    updates["wire_api"] = mapped_wire
                # 无映射规则的协议编码（如 anthropic_messages）不写入 wire_api，
                # 保留 config.toml 模板原值，避免写入非法变体导致启动失败。
            reasoning_effort = str(runtime_config.get("reasoning_effort") or "").strip().lower()
            if reasoning_effort:
                mapped_effort = TicketAiAnalysisService.CODEX_REASONING_EFFORT_MAP.get(reasoning_effort)
                if mapped_effort:
                    updates["model_reasoning_effort"] = mapped_effort
            for config_key, toml_key in TicketAiAnalysisService.CODEX_RUNTIME_KEY_MAP.items():
                int_value = runtime_config.get(config_key)
                if int_value not in (None, ""):
                    try:
                        updates[toml_key] = int(str(int_value).strip())
                    except (TypeError, ValueError):
                        continue
            if not updates:
                if config_text != original_text:
                    config_file.write_text(config_text, encoding="utf-8")
                return
            new_text = config_text
            for toml_key, toml_value in updates.items():
                value_text = json.dumps(toml_value, ensure_ascii=False)
                if isinstance(toml_value, str):
                    # 字符串值：替换带引号的旧值（保留键与缩进）。
                    line_pattern = re.compile(
                        rf'(?m)^(\s*{re.escape(toml_key)}\s*=\s*)(["\'])(.*?)(\2)[ \t]*$'
                    )
                    new_text, replaced = line_pattern.subn(rf"\g<1>{value_text}", new_text, count=1)
                else:
                    # 数值/布尔值：替换到行尾（保留行尾空白）。
                    line_pattern = re.compile(
                        rf"(?m)^(\s*{re.escape(toml_key)}\s*=\s*)[^#\n]+([ \t]*)$"
                    )
                    replacement = f"\\g<1>{value_text}\\g<2>"
                    new_text, replaced = line_pattern.subn(replacement, new_text, count=1)
                if not replaced:
                    separator = "" if new_text.endswith("\n") or not new_text else "\n"
                    new_text = f"{new_text}{separator}{toml_key} = {value_text}\n"
            if new_text != original_text:
                config_file.write_text(new_text, encoding="utf-8")
                logger.info(f"已按服务端运行时配置修改 Codex config.toml: {list(updates)}")
        except Exception as exc:
            logger.warning(f"按运行时配置修改 Codex config.toml 失败: {exc}")

    @classmethod
    def _patch_codex_model_catalog_for_worker(cls, codex_home: Path, worker_model: str) -> None:
        """
        将 worker 模型补进任务级模型目录，并设置 guardian 审查模型覆盖。

        背景：codex ``--approve-for-me`` 的自动审批审查器（guardian）只认模型
        目录内的模型——worker 模型不在目录时，审查请求回落到目录内默认审查
        模型；当 Provider token 无该模型权限时审查请求 403，fail-closed 把
        MCP 工具调用（及部分需评审的高危命令）按"不可接受风险"拒绝。
        codex.exe 的模型目录条目支持 ``auto_review_model_override`` 字段，
        这里给 worker 模型补条目并把审查模型覆盖为 worker 同款模型，保证
        审查请求与 Worker 走同一 token 可调用的模型。

        幂等性：条目已存在且覆盖值一致时不改写，保留重试现场。
        :param codex_home: 任务级 Codex 配置目录
        :param worker_model: Worker 实际使用的模型名（-m 下发值）
        :return: 无
        """
        config_file = codex_home / "config.toml"
        if not config_file.exists():
            return
        try:
            catalog_value = str(tomllib.loads(config_file.read_text(encoding="utf-8")).get("model_catalog_json") or "").strip()
            if not catalog_value:
                # 未配置模型目录时 codex 使用内置目录，guardian 走内置审查模型，
                # 无法在此覆盖；保持与 copy_model_catalog 的跳过口径一致。
                logger.info("Codex config.toml 未配置 model_catalog_json，跳过审查模型覆盖")
                return
            catalog_path = Path(catalog_value)
            catalog_file = catalog_path if catalog_path.is_absolute() else codex_home / catalog_path
            if not catalog_file.is_file():
                logger.warning(f"Codex 模型目录文件不存在，跳过审查模型覆盖: {catalog_file}")
                return
            catalog_data = json.loads(catalog_file.read_text(encoding="utf-8"))
            models = catalog_data.get("models")
            if not isinstance(models, list):
                logger.warning(f"Codex 模型目录结构异常（缺 models 数组），跳过审查模型覆盖: {catalog_file}")
                return
            for entry in models:
                if isinstance(entry, dict) and str(entry.get("slug") or "").strip() == worker_model:
                    # 目录已有 worker 模型条目：只需保证审查模型覆盖指向自身
                    if entry.get("auto_review_model_override") == worker_model:
                        return
                    entry["auto_review_model_override"] = worker_model
                    cls._write_codex_model_catalog(catalog_file, catalog_data, worker_model, existed=True)
                    return
            # 目录没有 worker 模型条目：以首个条目为模板补一个（上下文窗口等
            # 取 Worker 侧保守值），审查模型覆盖为 worker 同款模型
            template = next((e for e in models if isinstance(e, dict)), None)
            if template is None:
                logger.warning("Codex 模型目录为空，无法生成 worker 模型条目，跳过审查模型覆盖")
                return
            entry = json.loads(json.dumps(template, ensure_ascii=False))
            entry["slug"] = worker_model
            entry["display_name"] = worker_model
            entry["description"] = worker_model
            entry["auto_review_model_override"] = worker_model
            models.append(entry)
            cls._write_codex_model_catalog(catalog_file, catalog_data, worker_model, existed=False)
        except Exception as exc:
            # 审查模型覆盖是增强能力：patch 失败不阻断 Worker 启动，
            # 最坏退化为本次验证实锤的行为（受限 Provider 下 MCP 工具被拒）。
            logger.warning(f"补齐 Codex 模型目录 worker 条目失败: {exc}")

    @staticmethod
    def _write_codex_model_catalog(catalog_file: Path, catalog_data: dict[str, Any], worker_model: str, *, existed: bool) -> None:
        """
        写回任务级模型目录文件并记录日志。
        :param catalog_file: 模型目录文件路径
        :param catalog_data: 目录数据
        :param worker_model: Worker 模型名（日志用）
        :param existed: 条目是否原本已存在（日志口径区分）
        :return: 无
        """
        catalog_file.write_text(json.dumps(catalog_data, ensure_ascii=False, indent=2), encoding="utf-8")
        action = "已设置" if existed else "已补齐"
        logger.info(
            f"Codex 模型目录{action} worker 条目并设置审查模型覆盖: model={worker_model}, file={catalog_file.name}"
        )

    @staticmethod
    def _trust_codex_workspace(codex_home: Path, workspace_dir: Path) -> None:
        """
        将当前任务工作区加入任务级 Codex 配置的可信项目列表。

        只信任任务工作区，不信任用户目录、磁盘根目录或代码仓库父目录；代码仓库的
        可写范围由命令行的 ``--add-dir`` 单独控制。任务级配置位于工作区内，重试时
        会保留，因此同一任务不会反复触发项目授权提示。
        :param codex_home: 任务级 Codex 配置目录
        :param workspace_dir: 当前任务工作区
        :return: 无
        """
        workspace_path = workspace_dir.resolve()
        if not workspace_path.is_absolute() or workspace_path == Path(workspace_path.anchor):
            raise ValueError(f"拒绝将不安全路径加入 Codex trusted: {workspace_path}")
        if "'" in str(workspace_path):
            raise ValueError(f"Codex 工作区路径包含不支持的单引号: {workspace_path}")

        config_file = codex_home / "config.toml"
        config_text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
        project_header = f"[projects.'{workspace_path}']"
        # 段落边界必须同时止于顶层段头（[ 开头）与注释行（# 开头）：
        # 托管块（如 ticket_diag）以注释标记开头，若只按段头截断，重试替换信任段
        # 时会连带吞掉紧随其后的 begin 标记行，导致后续幂等删除匹配不到完整块、
        # 重复追加段头令 config.toml 解析失败。
        section_pattern = re.compile(
            rf"(?ms)^{re.escape(project_header)}\s*$.*?(?=^\[|^\s*#|\Z)"
        )
        trusted_section = f"{project_header}\ntrust_level = \"trusted\"\n"
        if section_pattern.search(config_text):
            # Windows 路径包含反斜杠，不能直接作为 re.sub 的 replacement，
            # 否则重试更新已有 trusted 段落时会把 ``\x`` 解析成非法转义。
            new_config = section_pattern.sub(lambda _: trusted_section, config_text, count=1)
        else:
            separator = "\n" if config_text and not config_text.endswith("\n") else ""
            new_config = f"{config_text}{separator}\n{trusted_section}"
        if new_config != config_text:
            config_file.parent.mkdir(parents=True, exist_ok=True)
            config_file.write_text(new_config, encoding="utf-8")
            logger.info(f"已将当前 AI 任务工作区加入 Codex trusted: {workspace_path}")

    @staticmethod
    def _patch_codex_config_for_provider(codex_home: Path, overrides: dict[str, str]) -> None:
        """
        修改副本 config.toml 和 .env，使 Provider 下发的 base_url 和 api_key 生效。
        Codex CLI 读 config.toml 中 model_providers 的 base_url 和
        experimental_bearer_token 优先级高于环境变量/auth.json，因此需要直接修改副本文件。
        :param codex_home: Codex home 目录
        :param overrides: Provider 环境变量覆盖项
        :return: 无
        """
        base_url = str(overrides.get("OPENAI_BASE_URL") or "").strip()
        api_key = str(overrides.get("OPENAI_API_KEY") or "").strip()
        # 修改 config.toml 中的 base_url
        if base_url:
            config_file = codex_home / "config.toml"
            if config_file.exists():
                try:
                    config_text = config_file.read_text(encoding="utf-8")
                    # base_url 通常位于 [model_providers.<name>] 节中，前面带缩进，
                    # 旧正则只匹配行首无缩进配置，导致下发 Provider 地址没有覆盖实际模型 Provider。
                    new_config = re.sub(
                        r'^([ \t]*base_url\s*=\s*)(["\'])(.*?)(\2)',
                        lambda match: f'{match.group(1)}{match.group(2)}{base_url}{match.group(4)}',
                        config_text,
                        flags=re.MULTILINE,
                    )
                    if new_config != config_text:
                        config_file.write_text(new_config, encoding="utf-8")
                        logger.info(f"已修改 Codex config.toml base_url: {base_url}")
                except Exception as exc:
                    logger.warning(f"修改 Codex config.toml 失败: {exc}")
        # 修改当前 model provider 的 experimental_bearer_token，避免复制用户本地配置中的旧代理令牌。
        if api_key:
            config_file = codex_home / "config.toml"
            try:
                if config_file.exists():
                    config_text = config_file.read_text(encoding="utf-8")
                    provider_match = re.search(
                        r'^\s*model_provider\s*=\s*["\']([^"\']+)["\']',
                        config_text,
                        flags=re.MULTILINE,
                    )
                    provider_name = provider_match.group(1) if provider_match else ""
                    section_pattern = (
                        rf'(?ms)(^\[model_providers\.{re.escape(provider_name)}\]\s*$.*?)(?=^\[|\Z)'
                        if provider_name
                        else ""
                    )
                    section_match = re.search(section_pattern, config_text) if section_pattern else None
                    if section_match:
                        provider_section = section_match.group(1)
                        token_pattern = (
                            r'(?m)^(\s*experimental_bearer_token\s*=\s*)'
                            r'("[^"]*"|\'[^\']*\'|[^\s#]+)'
                        )
                        token_value = json.dumps(api_key, ensure_ascii=False)
                        patched_section, replaced_count = re.subn(
                            token_pattern,
                            lambda match: f"{match.group(1)}{token_value}",
                            provider_section,
                            count=1,
                        )
                        if replaced_count == 0:
                            patched_section = provider_section.rstrip() + (
                                f"\nexperimental_bearer_token = {token_value}\n"
                            )
                        if patched_section != provider_section:
                            config_file.write_text(
                                config_text[: section_match.start(1)]
                                + patched_section
                                + config_text[section_match.end(1) :],
                                encoding="utf-8",
                            )
                            logger.info("已修改 Codex config.toml experimental_bearer_token")
            except Exception as exc:
                logger.warning(f"修改 Codex config.toml experimental_bearer_token 失败: {exc}")
        # 修改 .env 中的 OPENAI_API_KEY 和 OPENAI_BASE_URL
        if base_url or api_key:
            env_file = codex_home / ".env"
            try:
                lines: list[str] = []
                if env_file.exists():
                    lines = env_file.read_text(encoding="utf-8").splitlines()
                updated_keys: set[str] = set()
                new_lines: list[str] = []
                for line in lines:
                    stripped = line.strip()
                    if stripped.startswith("OPENAI_API_KEY=") and api_key:
                        new_lines.append(f"OPENAI_API_KEY={api_key}")
                        updated_keys.add("OPENAI_API_KEY")
                    elif stripped.startswith("OPENAI_BASE_URL=") and base_url:
                        new_lines.append(f"OPENAI_BASE_URL={base_url}")
                        updated_keys.add("OPENAI_BASE_URL")
                    else:
                        new_lines.append(line)
                if "OPENAI_API_KEY" not in updated_keys and api_key:
                    new_lines.append(f"OPENAI_API_KEY={api_key}")
                if "OPENAI_BASE_URL" not in updated_keys and base_url:
                    new_lines.append(f"OPENAI_BASE_URL={base_url}")
                env_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
                logger.info(f"已修改 Codex .env: api_key={'***' if api_key else ''}, base_url={base_url}")
            except Exception as exc:
                logger.warning(f"修改 Codex .env 失败: {exc}")
        # 同步修改 auth.json 中的 OPENAI_API_KEY，兼容 Codex 的认证回退路径。
        if api_key:
            auth_file = codex_home / "auth.json"
            try:
                auth_data: dict[str, Any] = {}
                if auth_file.exists():
                    auth_data = json.loads(auth_file.read_text(encoding="utf-8"))
                    if not isinstance(auth_data, dict):
                        auth_data = {}
                auth_data["OPENAI_API_KEY"] = api_key
                auth_file.write_text(json.dumps(auth_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                logger.info("已修改 Codex auth.json 中的 OPENAI_API_KEY")
            except Exception as exc:
                logger.warning(f"修改 Codex auth.json 失败: {exc}")

    # MCP 自助取证（ticket_diag）托管块标记：幂等 patch 用
    DIAG_MCP_BLOCK_BEGIN = "# --- ticket-diag mcp begin (managed) ---"
    DIAG_MCP_BLOCK_END = "# --- ticket-diag mcp end (managed) ---"

    @staticmethod
    def _diag_mcp_server_base_url() -> str:
        """
        从 Agent 连接配置推导服务端 HTTP 基址（ws→http / wss→https）。

        MCP 子进程回调 /ticket/ai-diagnosis/mcp/* 接口时使用；与 Host 恢复
        （host_manage_service._http_base_from_ws_uri）同口径。
        :return: HTTP 基址；无法推导时返回空串
        """
        try:
            from server.config import AgentConfig as _AgentConfig

            current_server = (_AgentConfig.read_config().current_server or "").strip()
        except Exception as exc:
            logger.warning(f"读取 Agent 连接配置失败，MCP 回调基址留空: {exc}")
            return ""
        match = re.match(r"^(wss?)://([^/]+)", current_server)
        if not match:
            return ""
        scheme = "https" if match.group(1) == "wss" else "http"
        return f"{scheme}://{match.group(2)}"

    @staticmethod
    def _resolve_ticket_diag_mcp_command() -> list[str] | None:
        """
        解析 ticket_diag MCP Server 子进程启动命令。
        打包态直接用主 exe 加 --ticket-diag-mcp 参数；源码态用 python -m 方式
        指向 main.py（与 mitm helper 的解析逻辑同思路）。
        :return: 命令参数列表；无法解析时 None
        """
        if getattr(sys, "frozen", False):
            return [str(sys.executable), "--ticket-diag-mcp"]
        main_py = Path(__file__).resolve().parents[1] / "main.py"
        if not main_py.exists():
            return None
        return [str(Path(sys.executable)), "-Xfrozen_modules=off", str(main_py), "--ticket-diag-mcp"]

    @classmethod
    def _patch_codex_config_for_diag_mcp(cls, codex_home: Path, mcp_config: dict[str, Any]) -> None:
        """
        在任务级 config.toml 追加 [mcp_servers.ticket_diag] 托管块（幂等），
        并把任务 token/服务端基址/工单ID 写入 mcp_servers.env，供 MCP 子进程
        启动时读取。patch 失败只记日志，不阻断分析（MCP 属旁路增强能力）。
        :param codex_home: 任务级 Codex 配置目录
        :param mcp_config: 服务端下发的 diagMcp 配置（taskToken/callbackBase/maxPosPulls）
        """
        try:
            command = cls._resolve_ticket_diag_mcp_command()
            if not command:
                logger.warning("ticket_diag MCP 启动命令解析失败，跳过 codex config patch")
                return
            task_token = str(mcp_config.get("taskToken") or "").strip()
            callback_base = str(mcp_config.get("callbackBase") or "").strip() or cls._diag_mcp_server_base_url()
            max_pulls = int(mcp_config.get("maxPosPulls") or 5)
            if not task_token:
                logger.warning("diagMcp.taskToken 为空，跳过 codex config patch")
                return
            # 托管块内容：codex [mcp_servers.<name>] 标准段 + env 四键
            env_inline = (
                "{ DIAG_SERVER_BASE_URL = "
                + json.dumps(callback_base, ensure_ascii=False)
                + ", DIAG_TASK_TOKEN = "
                + json.dumps(task_token, ensure_ascii=False)
                + ", DIAG_TICKET_ID = "
                + json.dumps(str(mcp_config.get("ticketId") or ""), ensure_ascii=False)
                + ", DIAG_MAX_POS_PULLS = "
                + json.dumps(str(max_pulls))
                + " }"
            )
            block_lines = [
                cls.DIAG_MCP_BLOCK_BEGIN,
                "[mcp_servers.ticket_diag]",
                f"command = {json.dumps(command[0], ensure_ascii=False)}",
                "args = ["
                + ", ".join(json.dumps(arg, ensure_ascii=False) for arg in command[1:])
                + "]",
                f"env = {env_inline}",
                cls.DIAG_MCP_BLOCK_END,
            ]
            block_text = "\n".join(block_lines)
            config_file = codex_home / "config.toml"
            # 幂等清理：无条件移除全部旧 ticket_diag 段与托管标记后追加最新内容
            # （重试时 token 可能已重新签发；同时可自愈历史版本遗留的无标记孤儿段，
            # 避免重复表头导致 config.toml 解析失败）。标记常量仅用于构造新块，
            # 不再作为清理依据。
            TicketAiCodexConfigService.remove_ticket_diag_sections(codex_home)
            config_text = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
            separator = "\n" if config_text and not config_text.endswith("\n") else ""
            new_text = f"{config_text}{separator}\n{block_text}\n"
            config_file.parent.mkdir(parents=True, exist_ok=True)
            config_file.write_text(new_text, encoding="utf-8")
            logger.info(
                f"已写入 Codex [mcp_servers.ticket_diag] 托管块: callback_base={callback_base}, "
                f"ticket_id={mcp_config.get('ticketId', '')}"
            )
        except Exception as exc:
            logger.warning(f"patch Codex config.toml MCP 配置失败（不影响分析执行）: {exc}")

    # claude 执行器的 MCP 配置文件名（写在任务工作区，随 --mcp-config 下发）
    CLAUDE_MCP_CONFIG_FILE = ".mcp_diag.json"

    # ticket_diag MCP 工具清单（allowedTools 预批准用，与 MCP Server 注册一致）
    DIAG_MCP_TOOL_NAMES = (
        "pull_pos_logs",
        "get_pos_log_result",
        "get_module_info",
        "search_knowledge",
        "get_database_schema",
        "pull_backend_logs",
        "list_datastore_sources",
        "query_datastore",
    )

    # 补救重试轮（resume 纠错）失败时的 stderr 尾部摘要：_retry_worker_after_unparseable_result
    # 失败只返回 None，外层失败分支拿不到补救轮死因（生产曾因 resume 子命令不接受 -C
    # 秒退而全程只报笼统文案，死因只在工作区 stderr 文件里）。这里用类属性暂存
    # 最近一次补救轮失败摘要，外层组装 diagnostics 时消费后清空；并发安全可接受——
    # Agent 侧任务由本机并发信号量串行化，单机同时只有一个补救轮在跑。
    _last_repair_failure_diag: dict[str, Any] | None = None

    @classmethod
    def _write_claude_mcp_config(cls, workspace_dir: Path, mcp_config: dict[str, Any]) -> None:
        """
        为 Claude Code 写 MCP 配置文件（--mcp-config 消费的 JSON 格式）。

        同时把 DIAG_* 回调环境变量写入工作区 .env（Claude Code 子进程继承）。
        写失败只记日志不阻断分析（MCP 属旁路增强能力）。
        :param workspace_dir: 任务工作区
        :param mcp_config: 服务端下发的 diagMcp 配置（taskToken/callbackBase/ticketId/maxPosPulls）
        """
        try:
            command = cls._resolve_ticket_diag_mcp_command()
            if not command:
                logger.warning("ticket_diag MCP 启动命令解析失败，跳过 claude mcp-config 写入")
                return
            task_token = str(mcp_config.get("taskToken") or "").strip()
            if not task_token:
                logger.warning("diagMcp.taskToken 为空，跳过 claude mcp-config 写入")
                return
            callback_base = str(mcp_config.get("callbackBase") or "").strip() or cls._diag_mcp_server_base_url()
            max_pulls = int(mcp_config.get("maxPosPulls") or 5)
            mcp_json = {
                "mcpServers": {
                    "ticket_diag": {
                        "type": "stdio",
                        "command": command[0],
                        "args": command[1:],
                        "env": {
                            "DIAG_SERVER_BASE_URL": callback_base,
                            "DIAG_TASK_TOKEN": task_token,
                            "DIAG_TICKET_ID": str(mcp_config.get("ticketId") or ""),
                            "DIAG_MAX_POS_PULLS": str(max_pulls),
                        },
                    }
                }
            }
            config_file = workspace_dir / cls.CLAUDE_MCP_CONFIG_FILE
            config_file.write_text(json.dumps(mcp_json, ensure_ascii=False, indent=2), encoding="utf-8")
            # DIAG_* 回调环境变量写入 .env：Claude Code 启动的 MCP 子进程继承进程环境，
            # 但 claude 本身不透传宿主未声明的变量，经 .env（_load_worker_env 已加载）兜底
            env_file = workspace_dir / ".env"
            env_lines: list[str] = []
            if env_file.exists():
                env_lines = [
                    line
                    for line in env_file.read_text(encoding="utf-8").splitlines()
                    if not line.startswith("DIAG_")
                ]
            env_lines.extend(
                [
                    f"DIAG_SERVER_BASE_URL={callback_base}",
                    f"DIAG_TASK_TOKEN={task_token}",
                    f"DIAG_TICKET_ID={mcp_config.get('ticketId') or ''}",
                    f"DIAG_MAX_POS_PULLS={max_pulls}",
                ]
            )
            env_file.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
            logger.info(
                f"已写入 Claude mcp-config 与 DIAG 环境变量: callback_base={callback_base}, "
                f"ticket_id={mcp_config.get('ticketId', '')}"
            )
        except Exception as exc:
            logger.warning(f"写 Claude MCP 配置失败（不影响分析执行）: {exc}")

    @classmethod
    def _resolve_provider_type(cls, context_payload: dict[str, Any] | None) -> str:
        """
        从上下文解析当前请求的 Provider 类型。
        优先读取 selectedExecutor（服务端下发的执行器编码），
        兼容历史 selectedAiProviderType 字段，均回退为 "codex"。
        :param context_payload: 上下文快照
        :return: provider_type 字符串，默认 "codex"
        """
        executor = str((context_payload or {}).get("selectedExecutor") or "").strip().lower()
        # 服务端执行器编码 claude_code 映射到本地运行时类型 claude
        if executor == "claude_code":
            executor = "claude"
        if executor in cls.PROVIDER_WORKER_MAP:
            return executor
        raw = str((context_payload or {}).get("selectedAiProviderType") or "").strip().lower()
        return raw if raw in cls.PROVIDER_WORKER_MAP else "codex"

    @classmethod
    def _get_provider_worker_config(cls, provider_type: str) -> dict[str, Any]:
        """
        获取指定 Provider 的 Worker 运行时配置。
        :param provider_type: Provider 类型
        :return: Worker 配置字典
        """
        return cls.PROVIDER_WORKER_MAP.get(provider_type, cls.PROVIDER_WORKER_MAP["codex"])

    @classmethod
    def _resolve_worker_command_parts(cls, command_parts: list[str]) -> list[str]:
        """
        解析 Worker 命令为可直接执行的进程参数，并避免误用 Codex 桌面应用。
        :param command_parts: 原始命令参数
        :return: 可执行的命令参数
        """
        parts = [str(part).strip() for part in command_parts if str(part).strip()]
        if not parts:
            parts = ["codex", "exec"]
        executable = parts[0]
        if Path(executable).suffix and cls._is_codex_cli_executable(executable):
            return parts
        config = AgentConfig.read_config()
        configured_cli = str(getattr(config, "ticket_ai_codex_cli_path", "") or "").strip()
        resolved_executable = cls._resolve_codex_cli_executable(executable, configured_cli)
        if not resolved_executable:
            raise FileNotFoundError(
                "未找到可执行的 Codex CLI。"
                "请安装 Codex CLI，或在 Agent 配置 ticket_ai_codex_cli_path 中填写 CLI 路径"
            )
        if resolved_executable.lower().endswith((".cmd", ".bat")):
            return ["cmd", "/c", resolved_executable, *parts[1:]]
        return [resolved_executable, *parts[1:]]

    @staticmethod
    def _is_codex_desktop_app_path(executable: str | Path | None) -> bool:
        """
        判断可执行文件是否来自 OpenAI Codex 安装目录。
        :param executable: 可执行文件路径
        :return: 是否为 OpenAI Codex 安装目录路径
        """
        if not executable:
            return False
        normalized = str(executable).replace("/", "\\").lower()
        return "\\appdata\\local\\programs\\openai\\codex\\" in normalized

    @staticmethod
    def _is_codex_cli_executable(executable: str | Path | None) -> bool:
        """
        通过 --version 判断可执行文件是否为可用的 Codex CLI。
        :param executable: 可执行文件路径
        :return: 是否为可执行 Codex CLI
        """
        if not executable:
            return False
        try:
            popen_kwargs: dict[str, Any] = build_hidden_subprocess_kwargs()
            if str(executable).lower().endswith((".cmd", ".bat")):
                command = ["cmd", "/c", str(executable), "--version"]
            else:
                command = [str(executable), "--version"]
            result = subprocess.run(
                command,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=10,
                **popen_kwargs,
            )
            version_text = f"{result.stdout}\n{result.stderr}".strip().lower()
            return result.returncode == 0 and "codex-cli" in version_text
        except Exception:
            return False

    @classmethod
    def _resolve_codex_cli_executable(cls, executable: str, configured_cli: str | None = None) -> str | None:
        """
        解析 Codex CLI 可执行文件，优先使用本地配置和 Node/npm CLI，并用 --version 校验 CLI 身份。
        :param executable: 命令名或配置的可执行文件
        :param configured_cli: Agent 本地显式配置的 Codex CLI 路径
        :return: Codex CLI 可执行文件路径
        """
        candidates: list[str | None] = [
            configured_cli,
            str(Path(r"C:\nvm4w\nodejs\codex.cmd")),
            str(Path(r"C:\nvm4w\nodejs\codex.exe")),
            str(Path(r"C:\nvm4w\nodejs\codex")),
            str(Path.home() / "AppData" / "Roaming" / "npm" / "codex.cmd"),
            str(Path.home() / "AppData" / "Roaming" / "npm" / "codex.exe"),
            str(Path.home() / "AppData" / "Roaming" / "npm" / "codex"),
            shutil.which(executable),
        ]
        if Path(executable).suffix:
            candidates.insert(0, executable)
        for candidate in candidates:
            if not candidate:
                continue
            candidate_path = Path(candidate)
            if candidate_path.exists() and cls._is_codex_cli_executable(candidate_path):
                return str(candidate_path)
        return None

    @classmethod
    def _resolve_claude_cli_executable(cls) -> str | None:
        """
        解析 Claude Code CLI 可执行文件。
        :return: claude 可执行文件路径，未找到返回 None
        """
        config = AgentConfig.read_config()
        configured_cli = str(getattr(config, "ticket_ai_claude_cli_path", "") or "").strip()
        candidates: list[str | None] = [
            configured_cli,
            shutil.which("claude"),
        ]
        for candidate in candidates:
            if not candidate:
                continue
            candidate_path = Path(candidate)
            if candidate_path.exists():
                return str(candidate_path)
        return None

    @classmethod
    def _resolve_provider_executable(cls, provider_type: str, command_parts: list[str]) -> list[str]:
        """
        按 provider_type 解析可执行文件并返回完整的命令行参数。
        :param provider_type: Provider 类型
        :param command_parts: 原始命令参数列表
        :return: 可执行命令参数列表
        """
        if provider_type == "codex":
            return cls._resolve_worker_command_parts(command_parts)
        if provider_type == "claude":
            parts = [str(p).strip() for p in command_parts if str(p).strip()]
            if not parts:
                parts = ["claude", "-p"]
            executable = parts[0]
            if Path(executable).suffix:
                # 已有完整路径，直接使用
                pass
            else:
                resolved = cls._resolve_claude_cli_executable()
                if not resolved:
                    raise FileNotFoundError(
                        "未找到可执行的 Claude Code CLI。"
                        "请安装 Claude Code，或在 Agent 配置 ticket_ai_claude_cli_path 中填写 CLI 路径"
                    )
                if resolved.lower().endswith((".cmd", ".bat")):
                    return ["cmd", "/c", resolved, *parts[1:]]
                parts[0] = resolved
            return parts
        # 兜底走 codex 逻辑
        return cls._resolve_worker_command_parts(command_parts)

    @classmethod
    def _prepare_ai_home(
        cls,
        workspace_dir: Path,
        provider_type: str,
        provider_env_overrides: dict[str, str] | None = None,
        runtime_config: dict[str, Any] | None = None,
        mcp_config: dict[str, Any] | None = None,
        worker_model: str | None = None,
    ) -> Path | None:
        """
        为指定 Provider 准备独立的配置目录。
        - codex: 复制 CODEX_HOME 到 .codex_home/
        - claude: 创建任务级 .claude_home/ 并通过 CLAUDE_CONFIG_DIR 指向它，
          隔离用户级 ~/.claude/settings.json。该文件若由桌面代理类工具托管，
          会强制注入 ANTHROPIC_BASE_URL 指向本机代理端口，其优先级高于任务
          工作区 .env 与进程环境变量，导致 Worker 连接被拒（Connection refused）。
          鉴权与端点改由 .env（_prepare_claude_env 写入）+ 进程环境变量下发。
        :param workspace_dir: 任务工作区
        :param provider_type: Provider 类型
        :param provider_env_overrides: 环境变量覆盖项
        :param runtime_config: 运行时配置（codex patch config.toml；claude 暂经
          命令行 --settings 消费，此处仅透传 codex 分支）
        :param mcp_config: MCP 自助取证配置（context.diagMcp：taskToken/callbackBase/
          maxPosPulls）；存在时 codex 分支会 patch [mcp_servers.ticket_diag] 托管块
        :param worker_model: 本次 Worker 模型名；codex 分支用于补齐任务级模型目录
          条目并设置 guardian 审查模型覆盖（claude 无此机制，忽略）
        :return: 配置目录路径（claude 为任务级 .claude_home/，codex 为 .codex_home/）
        """
        if provider_type == "claude":
            cls._prepare_claude_env(workspace_dir, provider_env_overrides)
            claude_home = workspace_dir / ".claude_home"
            claude_home.mkdir(parents=True, exist_ok=True)
            # MCP 自助取证（claude 执行器）：diagMcp 存在时写 .mcp_diag.json，
            # 供 _build_worker_command 追加 --mcp-config；DIAG_* 环境变量经 .env 注入
            if mcp_config:
                cls._write_claude_mcp_config(workspace_dir, mcp_config)
            return claude_home
        return cls._prepare_codex_home(
            workspace_dir, provider_env_overrides, runtime_config, mcp_config, worker_model
        )

    @classmethod
    def _prepare_claude_env(
        cls,
        workspace_dir: Path,
        provider_env_overrides: dict[str, str] | None = None,
    ) -> None:
        """
        为 Claude Code 准备环境：在 workspace_dir 下写入 .env 文件。
        Claude Code 在 cwd（即 workspace_dir）下自动管理 .claude/ 会话目录。
        :param workspace_dir: 任务工作区
        :param provider_env_overrides: 环境变量覆盖项
        """
        overrides = provider_env_overrides or {}
        env_lines: list[str] = []
        api_key = str(overrides.get("ANTHROPIC_API_KEY") or overrides.get("OPENAI_API_KEY") or "").strip()
        base_url = str(overrides.get("ANTHROPIC_BASE_URL") or overrides.get("OPENAI_BASE_URL") or "").strip()
        # Claude Code 会在 BASE_URL 后自行追加 /v1/messages；服务端下发的地址是
        # OpenAI 风格（带 /v1 后缀），直接使用会拼出 /v1/v1/messages 返回 404，
        # 并被 Claude Code 伪装成"模型不存在"。这里统一归一化为根地址。
        normalized_base_url = base_url.rstrip("/")
        if normalized_base_url.endswith("/v1"):
            normalized_base_url = normalized_base_url[: -len("/v1")]
        if api_key:
            env_lines.append(f"ANTHROPIC_API_KEY={api_key}")
        if normalized_base_url:
            env_lines.append(f"ANTHROPIC_BASE_URL={normalized_base_url}")
        # CLI 原生遥测已下线：OTEL_*/TRACEPARENT 等变量不再写入 Claude Code 进程
        # 环境（.env 只保留 API 连接信息）；任务级上报由 Agent 任务span直连平台。
        if env_lines:
            env_file = workspace_dir / ".env"
            try:
                existing_lines: list[str] = []
                if env_file.exists():
                    existing_lines = env_file.read_text(encoding="utf-8").splitlines()
                # CLI 原生遥测已下线：清除历史任务遗留的遥测变量，
                # 避免旧工作区凭残留 CLAUDE_CODE_ENABLE_TELEMETRY/OTEL_* 继续上报
                legacy_telemetry_keys = {
                    "OTEL_EXPORTER_OTLP_ENDPOINT",
                    "OTEL_EXPORTER_OTLP_PROTOCOL",
                    "OTEL_EXPORTER_OTLP_HEADERS",
                    "OTEL_SERVICE_NAME",
                    "OTEL_TRACES_EXPORTER",
                    "OTEL_METRICS_EXPORTER",
                    "OTEL_LOGS_EXPORTER",
                    "OTEL_SESSION_ID",
                    "OTEL_USER_ID",
                    "OTEL_TRACE_ID",
                    "OTEL_SPAN_ID",
                    "CLAUDE_CODE_ENABLE_TELEMETRY",
                    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA",
                    "TRACEPARENT",
                }
                existing_lines = [
                    line
                    for line in existing_lines
                    if line.split("=", 1)[0].strip() not in legacy_telemetry_keys
                ]
                # 同一工作区重试或切换 Provider 时必须覆盖旧值，不能只追加缺失键。
                # 否则 Claude Code 会继续读取上一次任务的 API 地址和密钥。
                override_map = {
                    line.split("=", 1)[0]: line
                    for line in env_lines
                    if "=" in line
                }
                updated_lines: list[str] = []
                written_keys: set[str] = set()
                for existing_line in existing_lines:
                    key = existing_line.split("=", 1)[0] if "=" in existing_line else ""
                    if key in override_map:
                        updated_lines.append(override_map[key])
                        written_keys.add(key)
                    else:
                        updated_lines.append(existing_line)
                updated_lines.extend(
                    line for key, line in override_map.items() if key not in written_keys
                )
                env_file.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
                logger.info(f"已为 Claude Code 写入 .env: api_key={'***' if api_key else ''}")
            except Exception as exc:
                logger.warning(f"写入 Claude Code .env 失败: {exc}")

    @classmethod
    def _load_worker_env(
        cls,
        ai_home: Path | None,
        provider_type: str,
        provider_env_overrides: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """
        加载 Worker 执行环境变量。
        :param ai_home: 任务级配置目录（codex 为 .codex_home/，claude 为 .claude_home/）
        :param provider_type: Provider 类型
        :param provider_env_overrides: Provider 环境变量覆盖项（claude 时需并入进程环境）
        :return: 环境变量字典
        """
        if provider_type == "claude":
            # Claude Code: 进程环境变量 + 服务端下发的 Provider 覆盖项
            # （OTEL_* 覆盖项供 Agent 任务span上报读取，进入进程环境无副作用）
            env_values = dict(os.environ)
            for key, value in (provider_env_overrides or {}).items():
                if key and value not in (None, ""):
                    env_values[str(key)] = str(value)
            # 端点兜底：服务端只在 anthropic_messages 协议才下发 ANTHROPIC_BASE_URL，
            # openai_* 协议 Provider（如 shuidi）走 claude 执行器时快照里只有
            # OPENAI_BASE_URL。Claude Code 不读工作区 .env（那是 dotenv 约定），
            # 只认进程环境与 settings.json，缺这个变量会直连 api.anthropic.com，
            # 被官方地区封锁伪装成 HTTP 403（unsupported region）。这里与
            # _prepare_claude_env 保持同一兜底口径，把 OPENAI_BASE_URL 映射过去。
            if not str(env_values.get("ANTHROPIC_BASE_URL") or "").strip():
                fallback_base_url = str(env_values.get("OPENAI_BASE_URL") or "").strip().rstrip("/")
                if fallback_base_url:
                    env_values["ANTHROPIC_BASE_URL"] = fallback_base_url
            # BASE_URL 归一化：Claude Code 自行追加 /v1/messages，服务端下发的
            # OpenAI 风格地址（带 /v1）会拼出 /v1/v1/messages 而 404。
            claude_base_url = str(env_values.get("ANTHROPIC_BASE_URL") or "").strip().rstrip("/")
            if claude_base_url.endswith("/v1"):
                env_values["ANTHROPIC_BASE_URL"] = claude_base_url[: -len("/v1")]
            # 指向任务级配置目录，隔离用户级 ~/.claude/settings.json 中可能
            # 托管的 env 强制项（如 ANTHROPIC_BASE_URL 指向本机代理端口）。
            # Claude Code 对 settings.json env 的取值优先级高于外部环境变量，
            # 只有把配置目录整个换掉才能避免被覆盖。
            if ai_home is not None:
                env_values["CLAUDE_CONFIG_DIR"] = str(ai_home)
            return env_values
        # Codex: 读取隔离配置目录
        env_values = cls._load_codex_env(ai_home) if ai_home else {}
        if ai_home:
            env_values["CODEX_HOME"] = str(ai_home)
        return env_values

    # Claude Code 思考档位到思考 token 预算的映射：CLI 无 effort 参数，
    # 通过 --settings.maxThinkingTokens 近似；off 传 0 表示禁用思考。
    CLAUDE_THINKING_BUDGET_MAP: dict[str, int] = {
        "off": 0,
        "low": 4096,
        "medium": 10240,
        "high": 24576,
        "max": 61440,
    }

    @classmethod
    def _resolve_claude_thinking_budget(cls, runtime_config: dict[str, Any] | None) -> int | None:
        """
        从运行时配置解析 Claude Code 的思考 token 预算。
        :param runtime_config: 服务端下发的运行时配置
        :return: 思考预算 token 数；未配置思考档位时返回 None（保持 CLI 默认）
        """
        if not isinstance(runtime_config, dict):
            return None
        effort = str(runtime_config.get("reasoning_effort") or "").strip().lower()
        if not effort:
            return None
        return cls.CLAUDE_THINKING_BUDGET_MAP.get(effort)

    @classmethod
    def _build_worker_command(
        cls,
        *,
        provider_type: str,
        worker_config: dict[str, Any],
        repo_path: Path,
        workspace_dir: Path | None = None,
        schema_file: Path | None,
        result_file: Path | None,
        selected_worker_model: str | None,
        runtime_config: dict[str, Any] | None = None,
        candidate_repo_paths: tuple[Path, ...] = (),
    ) -> list[str]:
        """
        按 Provider 类型构建完整的 Worker 命令行。
        :param provider_type: Provider 类型
        :param worker_config: Worker 运行时配置
        :param repo_path: 代码仓库路径
        :param workspace_dir: 当前任务工作区路径
        :param schema_file: JSON Schema 文件路径
        :param result_file: 结果输出文件路径
        :param selected_worker_model: 选择的模型名称
        :param runtime_config: 服务端下发的运行时配置（wire协议/思考档位等），
            claude 执行器在此消费；codex 执行器经 config.toml patch 消费
        :param candidate_repo_paths: 实际准备成功的候选隔离代码目录（失败项不传给 Worker）。
        :return: 命令行参数列表
        """
        command_parts = [str(p).strip() for p in str(worker_config["command"]).split() if str(p).strip()]
        command = cls._resolve_provider_executable(provider_type, command_parts)

        # 代码目录参数
        code_flag = worker_config.get("code_arg_flag")
        if code_flag:
            if provider_type == "codex" and workspace_dir:
                # Codex 的主项目是任务工作区；指定的 worktree 作为额外可写目录提供。
                command.extend([str(code_flag), str(workspace_dir), "--add-dir", str(repo_path)])
            else:
                command.extend([str(code_flag), str(repo_path)])
        # 仅隔离快照可追加为代码目录；原仓路径绝不出现在候选参数中。
        if provider_type in {"codex", "claude"}:
            for candidate_path in candidate_repo_paths:
                command.extend(["--add-dir", str(candidate_path)])

        # --approve-for-me 本身会使用 workspace-write，不能再同时传 --sandbox。
        # 这样既避免 CLI 参数冲突，也不会使用 dangerously-bypass 全盘绕过沙箱。
        if provider_type == "codex" and "--approve-for-me" not in command:
            command.append("--approve-for-me")

        # 未启用自动审批时才传显式沙箱参数；当前 Codex 后台执行默认启用自动审批。
        sandbox = worker_config.get("sandbox")
        if sandbox and "--approve-for-me" not in command:
            command.extend(["-s", str(sandbox)])

        # git 检查跳过（仅 codex）
        skip_flag = worker_config.get("skip_git_check_flag")
        if skip_flag:
            command.append(str(skip_flag))

        # 输出 schema（codex 传文件路径，claude 传 JSON 字符串）
        schema_flag = worker_config.get("output_schema_flag")
        if schema_flag and schema_file:
            if provider_type == "claude" and schema_file.exists():
                schema_text = schema_file.read_text(encoding="utf-8").strip()
                # 压缩为单行 JSON，避免多行文本通过 cmd /c 传递时被 shell 截断
                minified = json.dumps(json.loads(schema_text), ensure_ascii=False)
                command.extend([str(schema_flag), minified])
            else:
                command.extend([str(schema_flag), str(schema_file)])

        # 输出结果文件（仅 codex）
        output_flag = worker_config.get("output_file_flag")
        if output_flag and result_file:
            command.extend([str(output_flag), str(result_file)])

        # JSONL 事件流输出（仅 codex）：stdout 会输出事件流，
        # turn.completed 事件携带每次回合的 Token 用量，用于统计累计消耗。
        json_output_flag = worker_config.get("json_output_flag")
        if json_output_flag:
            command.append(str(json_output_flag))

        # 输出格式（仅 claude：--output-format json）
        output_format_flag = worker_config.get("output_format_flag")
        output_format = worker_config.get("output_format")
        if output_format_flag and output_format:
            command.extend([str(output_format_flag), str(output_format)])

        # 权限模式（仅 claude）
        permission_flag = worker_config.get("permission_mode_flag")
        permission_mode = worker_config.get("permission_mode")
        if permission_flag and permission_mode:
            command.extend([str(permission_flag), str(permission_mode)])

        # 工具白名单（仅 claude）
        allowed_tools_flag = worker_config.get("allowed_tools_flag")
        allowed_tools = worker_config.get("allowed_tools")
        if allowed_tools_flag and allowed_tools:
            command.extend([str(allowed_tools_flag), str(allowed_tools)])

        # MCP 自助取证（仅 claude）：工作区存在 .mcp_diag.json 时追加 --mcp-config，
        # 并把 6 个 ticket_diag 工具追加进 allowedTools（--permission-mode plan 下
        # MCP 工具默认需逐个批准，不预批准 AI 无法实际调用）。
        # strict-mcp-config 不使用：保留用户级其他 MCP 配置。
        if provider_type == "claude" and workspace_dir:
            mcp_config_file = workspace_dir / cls.CLAUDE_MCP_CONFIG_FILE
            if mcp_config_file.exists():
                command.extend(["--mcp-config", str(mcp_config_file)])
                # allowedTools 逗号分隔合并（claude CLI 单参数内工具名以逗号分隔，
                # 不能混用空格——Bash(rg *) 含空格但作为独立白名单项没问题）
                existing_allowed = str(allowed_tools or "")
                mcp_tools = ",".join(f"mcp__ticket_diag__{name}" for name in cls.DIAG_MCP_TOOL_NAMES)
                merged_allowed = f"{existing_allowed},{mcp_tools}" if existing_allowed else mcp_tools
                # 替换已加入命令行的白名单参数为合并后的值
                if allowed_tools_flag and str(allowed_tools) in command:
                    idx = command.index(str(allowed_tools))
                    command[idx] = merged_allowed
                else:
                    command.extend([str(allowed_tools_flag), merged_allowed])

        # 思考档位（仅 claude）：Claude Code 无 effort 参数，用思考 token 预算
        # 近似表达（off=0 禁用；max 给大预算）。标准取值到预算值的映射见
        # CLAUDE_THINKING_BUDGET_MAP；未下发该配置时不传，保持 CLI 默认行为。
        if provider_type == "claude":
            thinking_budget = cls._resolve_claude_thinking_budget(runtime_config)
            if thinking_budget is not None:
                command.extend(["--settings", json.dumps({"maxThinkingTokens": thinking_budget})])

        # 模型参数
        if selected_worker_model:
            model_flag = worker_config.get("model_flag")
            if model_flag and model_flag not in command:
                command.extend([str(model_flag), str(selected_worker_model)])

        # stdin 占位符（claude 使用 "-" 从 stdin 读取 prompt）
        stdin_placeholder = worker_config.get("stdin_placeholder")
        if stdin_placeholder and stdin_placeholder not in command:
            command.append(str(stdin_placeholder))

        return command

    @classmethod
    def _resolve_worker_result_text(
        cls,
        *,
        provider_type: str,
        worker_config: dict[str, Any],
        result_file: Path | None,
        raw_stdout: str,
        raw_stderr: str,
    ) -> str:
        """
        按 Provider 输出模式解析出待解析的原始结果文本。
        :param provider_type: Provider 类型
        :param worker_config: Worker 运行时配置
        :param result_file: Codex 结果文件
        :param raw_stdout: Worker 标准输出
        :param raw_stderr: Worker 标准错误
        :return: 原始结果文本，可能为空字符串
        """
        result_text = ""
        if worker_config.get("output_mode") == "file" and result_file and result_file.exists():
            result_text = result_file.read_text(encoding="utf-8")
        elif raw_stdout.strip():
            result_text = raw_stdout.strip()
        elif raw_stderr.strip():
            result_text = raw_stderr.strip()
        return result_text

    @classmethod
    def _build_worker_repair_prompt(cls, first_result_text: str, schema_payload: dict[str, Any] | None) -> str:
        """
        按首次结果的实际失败诊断生成 resume 纠错指令。
        两类病给出不同处方：
        1. Schema 违规（JSON 能解析但字段类型/必填不符）：把违规字段清单写进
           指令，让模型按清单逐项修正（如 risk_items 期望 array 实际 string）；
        2. 解析层失败（JSON 语法坏）：沿用转义约束文案（双引号/反斜杠/裸换行）。
        :param first_result_text: 首次 Worker 结果原始文本
        :param schema_payload: 任务 JSON Schema
        :return: 纠错指令文本
        """
        # 先尝试按 schema 收集违规清单（能解析出 dict 才有可能有 schema 违规）。
        # 关键口径：先做与正式解析链一致的保守清洗，再收集违规——否则会把清洗层
        # 本可自动修复的偏差（额外字段、string→array）也列进纠错指令，误导模型
        # 以为这些是必须修正的项（INC00002334448 复盘教训）。
        violations: list[str] = []
        contract_text = ""
        is_free_text_result = False
        if schema_payload and first_result_text.strip():
            candidate: Any = None
            try:
                candidate = json.loads(first_result_text)
            except Exception:
                candidate = cls._extract_json_from_text(first_result_text)
            if isinstance(candidate, dict):
                candidate, _sanitize_actions = TicketAiResultSchemaService.sanitize_result_payload(
                    candidate, schema_payload
                )
                violations = cls._collect_json_schema_violations(candidate, schema_payload)[:10]
                contract_text = TicketAiResultSchemaService.build_object_array_contract_text(schema_payload)
            else:
                # 首结果既不是合法 JSON、也提取不出 JSON 对象：典型的"模型把过程
                # 叙述当终稿输出"（生产 INC-2082697938332672：agent_message 里说
                # "现在核实 XX"，把中间结论直接写成最终输出）。这种病与引号转义
                # 无关，纠错指令必须要求模型继续完成分析并按 schema 输出 JSON，
                # 而不是教它转义引号（文本里根本没有 JSON 值可转义）。
                is_free_text_result = True

        if violations:
            violation_lines = "\n".join(f"- {item}" for item in violations)
            contract_block = ""
            if contract_text:
                contract_block = f"\n正确结构示例（以 result.schema.json 为准）：\n{contract_text}\n"
            return (
                "你上一轮的最终输出 JSON 解析成功，但未通过 result.schema.json 校验，"
                f"具体违规如下：\n{violation_lines}\n"
                f"{contract_block}"
                "请重新输出完整分析结果，逐项修正上述违规：类型要求 array（字符串数组）的字段，"
                "必须把每条要点作为数组的独立字符串元素输出，禁止把多条要点挤在一个字符串值里；"
                "元素要求是 JSON 对象的数组字段（如 suspected_systems、diagnostic_plan、evidence_chain），"
                "每条必须是含全部子字段的对象，禁止写成字符串；"
                "result.schema.json 中不存在的字段（如 final_summary 等自创总结字段）必须整体删除，"
                "若有需要补充的总结内容请并入 analysis_summary；"
                "其余字段保持原有内容不变。输出内容必须是符合 result.schema.json 的单一 JSON 对象，"
                "先阅读当前任务目录下的 result.schema.json 逐字段核对类型，"
                "字符串值内部的英文双引号必须写成反斜杠转义（\\\"）或改用中文引号；"
                "不要输出任何其他说明文本。"
            )
        if is_free_text_result:
            # 首结果是完全的自由文本（非 JSON）：不能按引号转义开处方（无 JSON 可转义），
            # 必须要求模型收尾输出合法 JSON。你上一轮把"过程叙述/中间结论"直接当成了
            # 最终输出（如"关键点已明确……现在核实 XX"），任务因此被判失败。
            return (
                "你上一轮的最终输出不是 JSON，而是一段过程叙述文字（例如\"关键点已明确……现在"
                "核实 XX\"），这类中间结论不会被视为任务结果。请继续完成你上一轮尚未完成的核实"
                "与推理，得出最终结论后，把完整分析结果整理为符合 result.schema.json 的单一 "
                "JSON 对象输出：先阅读当前任务目录下的 result.schema.json 逐字段核对名称与类型，"
                "所有必填字段必须齐全；字符串值内部的英文双引号必须写成反斜杠转义（\\\"）或改用"
                "中文引号；不要输出任何 JSON 以外的说明文本。"
            )
        return (
            "你上一轮的最终输出 JSON 无法解析（通常是字符串值内部出现了未转义的英文双引号）。"
            "请重新输出完整分析结果：输出内容必须是符合 result.schema.json "
            "的单一 JSON 对象，字符串值内部的英文双引号必须写成反斜杠转义（\\\"），"
            "或改用中文引号/单引号；不要输出任何其他说明文本。"
        )

    @classmethod
    async def _retry_worker_after_unparseable_result(
        cls,
        *,
        event_sender: EventSender | None,
        req_data: dict[str, Any],
        context_payload: dict[str, Any],
        provider_type: str,
        provider_env_overrides: dict[str, Any],
        provider_code: str,
        worker_model: str,
        workspace_dir: Path,
        result_file: Path,
        schema_payload: dict[str, Any] | None,
        timeout_sec: int,
        task_started_ns: int,
        submitted_by_name: str | None,
        selected_worker_model: str,
        ticket_id: int,
        candidate_repo_paths: tuple[Path, ...] = (),
        slice_role: str = "",
        prepared_env: dict[str, str] | None = None,
        output_runtime: TicketAiCodexOutputRuntime | None = None,
    ) -> dict[str, Any] | None:
        """
        结果不可解析时的 Agent 端自动补救重试。

        实现过程：
        1. 保留首次执行产物：把首次 result.json/stdout/stderr 转存为
           result.attempt1.json 等文件，避免被重试覆盖后丢失现场；
        2. resume 同一会话（codex 复制 .codex_home / claude 复制 .claude_home），
           以纠错指令（要求重新输出合法 JSON、转义字符串内双引号）为 prompt
           再执行一轮 Worker（仅一轮，不递归）；
        3. 重新解析重试结果：成功则合并两轮 token 用量后返回成功响应，
           走正常成功链路；仍失败则返回 None，由调用方按原有失败分支处理
           （失败信息与诊断基于两轮合并的现场）。

        :param event_sender: 事件发送器
        :param req_data: 原始请求数据
        :param context_payload: 任务上下文
        :param provider_type: Provider 类型
        :param provider_env_overrides: Provider 环境变量覆盖项
        :param provider_code: Provider 编码
        :param worker_model: Worker 模型
        :param workspace_dir: 任务工作区
        :param result_file: 结果文件路径
        :param schema_payload: 任务 JSON Schema
        :param timeout_sec: 单轮执行超时秒数
        :param task_started_ns: 任务开始时间（观测上报用）
        :param submitted_by_name: 提交人
        :param selected_worker_model: 模型名（观测上报用）
        :param ticket_id: 工单ID
        :param candidate_repo_paths: 首轮准备成功的候选隔离目录，重试沿用相同快照。
        :return: 重试成功时返回成功响应 dict；重试失败或未执行时返回 None
        """
        try:
            # 进入补救轮先清空上一次的失败摘要，避免把无关任务的旧诊断带进本次失败信息
            cls._last_repair_failure_diag = None
            first_result_text = cls._resolve_worker_result_text(
                provider_type=provider_type,
                worker_config=cls._get_provider_worker_config(provider_type),
                result_file=result_file,
                raw_stdout="",
                raw_stderr="",
            )
            if not first_result_text.strip() and slice_role != "forensic":
                # 首次连结果文本都没有（如空文件），重试大概率同样无果，直接放弃
                return None
            # 1. 转存首次执行现场
            for src, dst in (
                (result_file, workspace_dir / "result.attempt1.json"),
                (workspace_dir / "worker.stdout.txt", workspace_dir / "worker.attempt1.stdout.txt"),
                (workspace_dir / "worker.stderr.txt", workspace_dir / "worker.attempt1.stderr.txt"),
            ):
                try:
                    if src.exists():
                        shutil.copy2(src, dst)
                except Exception as exc:
                    logger.warning(f"AI分析任务[{req_data.get('taskId')}] 转存首次结果失败: {exc}")
            # 2. resume 会话执行纠错轮
            _, resume_flags = cls._copy_session_for_resume(
                workspace_dir,
                provider_type,
                str(workspace_dir),
            )
            if not resume_flags:
                logger.info(
                    f"AI分析任务[{req_data.get('taskId')}] Provider {provider_type} 不支持 resume，跳过补救重试"
                )
                return None
            worker_config = cls._get_provider_worker_config(provider_type)
            repo_path = Path(str((req_data.get("mapping") or {}).get("resolvedLocalRepoPath") or workspace_dir))
            repair_command = cls._build_worker_command(
                provider_type=provider_type,
                worker_config=worker_config,
                repo_path=repo_path,
                workspace_dir=workspace_dir,
                schema_file=workspace_dir / "result.schema.json",
                result_file=result_file,
                selected_worker_model=worker_model,
                runtime_config=context_payload.get("workerRuntimeConfig")
                if isinstance(context_payload, dict)
                else None,
                candidate_repo_paths=candidate_repo_paths,
            )
            # resume 参数拼接位置按 Provider 区分：codex 0.149+ 的 resume 是
            # `codex exec resume` 子命令，只接受自己的 OPTIONS 子集（-m/-o/
            # --output-schema/--json/--skip-git-repo-check 等），不接受 -C、
            # --add-dir 等 exec 层旗标（codex-cli 0.173.0 实测：resume 后跟
            # -C 报 unexpected argument '-C' 秒退）。因此 exec 层旗标必须保持
            # 在 resume 之前，resume <id> 追加到命令末尾；prompt 经 stdin 传入
            # （resume 不带 PROMPT 位置参数时自动从 stdin 读取，实测确认）。
            # claude 的 --resume 是旗标形态，追加尾部。
            resume_mode = str(worker_config.get("resume_command_mode") or "flag")
            if resume_mode == "subcommand":
                repair_command.extend(resume_flags)
            else:
                repair_command.extend(resume_flags)
            # 结果文件已存在（首次的非法结果），resume 轮次会覆盖写出新结果。
            # 纠错指令按实际失败诊断动态生成：解析层失败（JSON 语法坏）与
            # Schema 违规（类型/缺字段）是不同的病，笼统文案会让模型改错方向
            # （如 INC00002281389：字段类型不符但指令只提双引号转义）。
            repair_prompt = (
                TicketAiForensicResultService.repair_prompt()
                if slice_role == "forensic"
                else cls._build_worker_repair_prompt(first_result_text, schema_payload)
            )
            await cls._emit_event(
                event_sender,
                "ai_analysis_step",
                req_data.get("taskId"),
                "结果解析失败，自动补救重试（resume 会话纠错）",
                attempt=2,
                provider_type=provider_type,
            )
            retry_started = time.monotonic()
            retry_env = prepared_env
            if retry_env is None:
                retry_env = cls._load_worker_env(
                    cls._prepare_ai_home(
                        workspace_dir,
                        provider_type,
                        provider_env_overrides,
                        context_payload.get("workerRuntimeConfig")
                        if isinstance(context_payload, dict) else None,
                        worker_model=worker_model or None,
                    ),
                    provider_type,
                    provider_env_overrides,
                )
            # 复用已启动代理的配置与环境；重新 prepare 会将端点覆写回直连地址。
            process = await cls._run_worker_process(
                repair_command, repair_prompt, workspace_dir, retry_env, timeout_sec,
            )
            retry_elapsed = round(time.monotonic() - retry_started, 3)
            retry_stdout = process.stdout or ""
            retry_stderr = process.stderr or ""
            cls._persist_worker_streams(workspace_dir, retry_stdout, retry_stderr)
            if output_runtime is not None:
                output_runtime.raise_if_failed()
            await cls._emit_event(
                event_sender,
                "ai_analysis_step",
                req_data.get("taskId"),
                "补救重试执行结束",
                attempt=2,
                return_code=process.returncode,
                elapsed_sec=retry_elapsed,
                stdout_len=len(retry_stdout),
                stderr_len=len(retry_stderr),
            )
            if await cls._check_task_canceled(event_sender, int(req_data.get("taskId") or 0)):
                return {
                    "request_type": req_data.get("requestType"),
                    "command": req_data.get("command"),
                    "success": False,
                    "status": "canceled",
                    "message": "任务在补救重试期间被取消，结果已放弃",
                    "error_code": "AI_TASK_CANCELED",
                    "error_message": "任务在补救重试期间被取消，结果已放弃",
                }
            if slice_role == "forensic":
                parsed_retry = TicketAiForensicResultService.read_findings(workspace_dir).payload
            else:
                parsed_retry = cls._parse_worker_output(
                    provider_type=provider_type,
                    worker_config=worker_config,
                    result_file=result_file,
                    raw_stdout=retry_stdout,
                    raw_stderr=retry_stderr,
                    schema_payload=schema_payload,
                )
            if process.returncode != 0 or parsed_retry is None:
                logger.warning(
                    f"AI分析任务[{req_data.get('taskId')}] 补救重试仍未获得有效结果: "
                    f"returncode={process.returncode}, parsed={'成功' if parsed_retry else '失败'}"
                )
                # 补救轮失败原因暂存到类属性，外层失败分支组装 diagnostics 时并入回传：
                # 补救轮自身的命令行错误（如 codex exec resume 不接受 -C 秒退）只在本轮
                # stderr 里，不透出则用户/服务端只看到笼统的"结果无法解析"文案。
                repair_stderr_tail = cls._extract_stderr_tail(retry_stderr)
                if process.returncode != 0 or repair_stderr_tail:
                    cls._last_repair_failure_diag = {
                        "code": "AI_WORKER_REPAIR_RETRY_FAILED",
                        "severity": "warning",
                        "message": (
                            f"补救重试轮退出码 {process.returncode}"
                            + (f"，stderr: {repair_stderr_tail}" if repair_stderr_tail else "")
                        ),
                    }
                return None
            # 3. 重试成功：合并两轮 token 用量（两轮模型调用都真实发生）
            total_token_usage = cls._parse_failure_token_usage(
                provider_type=provider_type,
                raw_stdout=retry_stdout,
                raw_stderr=retry_stderr,
                result_file=result_file,
            )
            # 补救重试轮的逐轮明细：resume 后 stdout 仍是 JSONL（仅 Codex）；
            # 重试前的轮次已在失败路径回传，这里只带重试轮自身，服务端按序落库
            retry_llm_turns = cls._collect_codex_llm_turns(retry_stdout) if provider_type == "codex" else []
            await cls._emit_event(
                event_sender,
                "ai_analysis_finished",
                req_data.get("taskId"),
                "补救重试成功，已获得有效分析结果",
                attempt=2,
                elapsed_sec=retry_elapsed,
            )
            TicketAiObservabilityService.report_task_span(
                provider_env_overrides,
                task_id=int(req_data.get("taskId") or 0),
                ticket_id=ticket_id,
                model_name=selected_worker_model or None,
                system_name=provider_type,
                prompt_text=repair_prompt,
                result_text=cls._dumps(parsed_retry),
                token_usage=total_token_usage,
                user_id=submitted_by_name,
                start_ns=task_started_ns,
                latency_ms=retry_elapsed * 1000,
                success=True,
            )
            return {
                "request_type": req_data.get("requestType"),
                "command": req_data.get("command"),
                "success": True,
                "status": "success",
                "message": "AI 分析完成（结果解析失败后经自动补救重试成功）",
                "token_usage": total_token_usage,
                "repaired_retry": True,
                **({"llm_turns": retry_llm_turns} if retry_llm_turns else {}),
                "result": {
                    "analysis_result": parsed_retry,
                    "raw_output": (retry_stdout or retry_stderr or "")[:cls.RAW_OUTPUT_SUMMARY_CHARS],
                    "workspace_path": str(workspace_dir),
                    "result_path": str(workspace_dir / "findings.json" if slice_role == "forensic" else result_file),
                    "command_line": " ".join(repair_command),
                    "stdout_path": str(workspace_dir / "worker.stdout.txt"),
                    "stderr_path": str(workspace_dir / "worker.stderr.txt"),
                    "token_usage": total_token_usage,
                },
            }
        except TicketAiOutputProxyError:
            # 代理失效不能被当成普通解析失败吞掉，更不能重试后回到直连。
            raise
        except Exception as exc:
            logger.warning(f"AI分析任务补救重试执行失败: task={req_data.get('taskId')}, error={exc}")
            return None

    @classmethod
    def _parse_worker_output(
        cls,
        *,
        provider_type: str,
        worker_config: dict[str, Any],
        result_file: Path | None,
        raw_stdout: str,
        raw_stderr: str,
        schema_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """
        按 Provider 类型解析 Worker 输出结果。
        :param provider_type: Provider 类型
        :param worker_config: Worker 运行时配置
        :param result_file: Codex 结果文件
        :param raw_stdout: Worker 标准输出
        :param raw_stderr: Worker 标准错误
        :param schema_payload: 本次任务要求的 JSON Schema
        :return: 解析后的结果字典，解析失败返回 None
        """
        result_text = cls._resolve_worker_result_text(
            provider_type=provider_type,
            worker_config=worker_config,
            result_file=result_file,
            raw_stdout=raw_stdout,
            raw_stderr=raw_stderr,
        )

        if not result_text.strip():
            return None

        # Claude Code 使用 --output-format json 时，stdout 是单行 JSON，
        # 其中 structured_output 是已解析好的 dict，result 是模型最终文本。
        def accept_candidate(candidate: Any) -> dict[str, Any] | None:
            if not isinstance(candidate, dict):
                return None
            # 先按 schema 做保守清洗（剔除额外字段、evidence 对象转字符串），
            # 再校验；部分模型（deepseek-v4-flash 等）未被 --output-schema 真实约束。
            if schema_payload:
                candidate, sanitize_actions = TicketAiResultSchemaService.sanitize_result_payload(
                    candidate, schema_payload
                )
                if sanitize_actions:
                    logger.info(f"AI Worker 结果已按 schema 清洗: {sanitize_actions}")
                if not cls._validate_json_schema(candidate, schema_payload):
                    return None
            return candidate

        if provider_type == "claude":
            claude_payload = cls._extract_json_from_text(result_text)
            if isinstance(claude_payload, dict):
                structured = claude_payload.get("structured_output")
                if isinstance(structured, dict):
                    accepted = accept_candidate(structured)
                    if accepted is not None:
                        return accepted
                raw_result = claude_payload.get("result")
                if isinstance(raw_result, str):
                    parsed = cls._extract_json_from_text(raw_result)
                    accepted = accept_candidate(parsed)
                    if accepted is not None:
                        return accepted
                if claude_payload.get("is_error"):
                    return None
                accepted = accept_candidate(claude_payload)
                if accepted is not None:
                    return accepted

        # 尝试直接解析 JSON
        try:
            accepted = accept_candidate(json.loads(result_text))
            if accepted is not None:
                return accepted
        except Exception:
            pass

        # Codex 结果文件和 Claude 最终文本都可能带 markdown JSON 围栏，统一尝试提取。
        extracted_result = accept_candidate(cls._extract_json_from_text(result_text))
        if extracted_result is not None:
            return extracted_result

        # 尝试取最后一行 JSON
        try:
            return accept_candidate(json.loads(raw_stdout.strip().splitlines()[-1]))
        except Exception:
            return None

    @classmethod
    def _validate_json_schema(cls, payload: Any, schema: dict[str, Any]) -> bool:
        """
        校验 Worker 结果是否满足当前任务下发的 JSON Schema。
        当前工单分析 schema 使用 object、array、string、number、integer、null 和 required，
        这里仅实现这些无副作用的基础规则，避免 Agent 客户端增加额外运行时依赖。
        :param payload: 待校验结果
        :param schema: JSON Schema
        :return: 是否通过校验
        """
        return not cls._collect_json_schema_violations(payload, schema)

    @classmethod
    def _collect_json_schema_violations(cls, payload: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
        """
        收集 Worker 结果相对任务下发 JSON Schema 的违规路径，用于失败诊断上报。
        判定规则与 _validate_json_schema 完全一致，但以
        `字段路径: 期望类型/实际类型` 形式返回，便于随 ai_analysis_error 事件
        直接写入服务端日志、任务记录和前端失败提示。
        :param payload: 待校验结果
        :param schema: JSON Schema
        :param path: 当前校验的 JSON 路径
        :return: 违规描述列表，空列表表示通过校验
        """
        expected_type = schema.get("type")

        def _type_name(value: Any) -> str:
            if value is None:
                return "null"
            if isinstance(value, bool):
                return "boolean"
            if isinstance(value, (int, float)):
                return "number"
            if isinstance(value, str):
                return "string"
            if isinstance(value, list):
                return "array"
            if isinstance(value, dict):
                return "object"
            return type(value).__name__

        if isinstance(expected_type, list):
            # 联合类型：任一分支通过即通过，全部分支失败才报告违规。
            branch_violations = [
                cls._collect_json_schema_violations(payload, {**schema, "type": item}, path)
                for item in expected_type
            ]
            if all(branch_violations):
                expected_desc = "/".join(expected_type)
                return [f"{path}: 期望 {expected_desc}，实际 {_type_name(payload)}"]
            return []
        if expected_type == "object":
            if not isinstance(payload, dict):
                return [f"{path}: 期望 object，实际 {_type_name(payload)}"]
            violations: list[str] = []
            required = schema.get("required") or []
            properties = schema.get("properties") or {}
            for field in required:
                if field not in payload:
                    violations.append(f"{path}.{field}: required 字段缺失")
            if schema.get("additionalProperties") is False:
                for key in payload:
                    if key not in properties:
                        violations.append(f"{path}.{key}: additionalProperties 不允许的额外字段")
            for key, child_schema in properties.items():
                if key in payload:
                    violations.extend(cls._collect_json_schema_violations(payload[key], child_schema, f"{path}.{key}"))
            return violations
        if expected_type == "array":
            if not isinstance(payload, list):
                return [f"{path}: 期望 array，实际 {_type_name(payload)}"]
            violations = []
            items_schema = schema.get("items") or {}
            for index, item in enumerate(payload):
                violations.extend(cls._collect_json_schema_violations(item, items_schema, f"{path}[{index}]"))
            return violations
        if expected_type == "string":
            if not isinstance(payload, str):
                return [f"{path}: 期望 string，实际 {_type_name(payload)}"]
            return []
        if expected_type == "number":
            if not (isinstance(payload, (int, float)) and not isinstance(payload, bool)):
                return [f"{path}: 期望 number，实际 {_type_name(payload)}"]
            return []
        if expected_type == "integer":
            if not (isinstance(payload, int) and not isinstance(payload, bool)):
                return [f"{path}: 期望 integer，实际 {_type_name(payload)}"]
            return []
        if expected_type == "null":
            if payload is not None:
                return [f"{path}: 期望 null，实际 {_type_name(payload)}"]
            return []
        if expected_type == "boolean":
            if not isinstance(payload, bool):
                return [f"{path}: 期望 boolean，实际 {_type_name(payload)}"]
            return []
        return []

    @classmethod
    def _find_token_usage_payload(cls, candidate: Any) -> dict[str, Any] | None:
        """
        递归查找结果结构中的 Token 用量对象。
        :param candidate: 待查找对象
        :return: Token 用量字典
        """
        if isinstance(candidate, dict):
            direct_keys = {
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "input_tokens",
                "output_tokens",
                "inputTokens",
                "outputTokens",
                "totalTokens",
            }
            if any(key in candidate for key in direct_keys):
                return candidate
            for key in ("usage", "token_usage", "tokenUsage"):
                payload = candidate.get(key)
                if isinstance(payload, dict):
                    return payload
            for value in candidate.values():
                payload = cls._find_token_usage_payload(value)
                if payload is not None:
                    return payload
            return None
        if isinstance(candidate, (list, tuple)):
            for item in candidate:
                payload = cls._find_token_usage_payload(item)
                if payload is not None:
                    return payload
        return None

    @classmethod
    def _extract_token_usage_payload(cls, *candidates: Any) -> dict[str, Any] | None:
        """
        从多个候选对象中提取 Token 用量。
        :param candidates: 候选对象列表
        :return: Token 用量字典
        """
        for candidate in candidates:
            payload = cls._find_token_usage_payload(candidate)
            if payload is not None:
                return payload
        return None

    @staticmethod
    def _to_optional_int(value: Any) -> int | None:
        """
        将 Token 计数字段安全转换为整数。
        :param value: 原始值
        :return: 整数值，无法转换时返回 None
        """
        if value in (None, ""):
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return int(value)
        try:
            text_value = str(value).strip().replace(",", "")
        except Exception:
            return None
        if not text_value:
            return None
        try:
            return int(text_value)
        except Exception:
            try:
                return int(float(text_value))
            except Exception:
                return None

    @classmethod
    def _recover_token_usage_from_workspace(
        cls,
        workspace_dir: Path | None,
        *,
        provider_type: str,
    ) -> dict[str, Any] | None:
        """
        从工作区已落盘的文件中恢复 Token 用量（用于超时/异常等拿不到进程输出的分支）。
        :param workspace_dir: 任务工作区，可能尚未创建
        :param provider_type: Provider 类型
        :return: Token 用量字典，无法恢复时返回 None
        """
        if not workspace_dir:
            return None
        try:
            return cls._parse_failure_token_usage(
                provider_type=provider_type,
                raw_stdout=(workspace_dir / "worker.stdout.txt").read_text(encoding="utf-8")
                if (workspace_dir / "worker.stdout.txt").exists()
                else None,
                raw_stderr=(workspace_dir / "worker.stderr.txt").read_text(encoding="utf-8")
                if (workspace_dir / "worker.stderr.txt").exists()
                else None,
                result_file=workspace_dir / "result.json",
            )
        except Exception as exc:
            logger.warning(f"从工作区恢复 Token 用量失败: {exc}")
            return None

    @classmethod
    def _parse_failure_token_usage(
        cls,
        *,
        provider_type: str,
        raw_stdout: str | None,
        raw_stderr: str | None,
        result_file: Path | None = None,
    ) -> dict[str, Any] | None:
        """
        从失败/超时执行路径中尽力提取已消耗的 Token 用量。

        Worker 失败、结果无效或超时时，模型调用可能已经发生并产生真实消耗：
        Codex 事件流中已完成的 turn、Claude modelUsage、结果文件内嵌 usage 都可能存在。
        失败不影响已产生 token 的真实性，失败路径同样解析，供服务端如实入审计。
        :param provider_type: Provider 类型（codex/claude）
        :param raw_stdout: Worker 标准输出
        :param raw_stderr: Worker 标准错误
        :param result_file: 结果文件路径（可能残留部分结果）
        :return: 已消耗的 Token 用量字典，无法提取时返回 None
        """
        token_usage_payload: dict[str, Any] | None = None
        if provider_type == "codex":
            token_usage_payload = cls._parse_codex_jsonl_token_usage(raw_stdout)
        elif provider_type == "claude":
            token_usage_payload = cls._parse_claude_token_usage(raw_stdout, accept_error_result=True)
        if token_usage_payload is None:
            # 回退通用候选提取：结果文件内容、stdout/stderr 中可能内嵌 usage。
            # 超长文本（失败场景的 stdout 可能是数 MB 事件流）跳过通用修复扫描：
            # 正常 usage 载荷在 KB 量级，数 MB 文本里挖 usage 命中率极低，却会
            # 触发 JSON 修复器的重型扫描（INC00002098632 场景），不值得。
            file_payload = cls._read_json_file(result_file) if result_file else None
            token_usage_payload = cls._extract_token_usage_payload(
                file_payload,
                cls._extract_json_from_text(raw_stdout)
                if raw_stdout and len(raw_stdout) <= cls.MAX_TOKEN_USAGE_TEXT_LENGTH
                else None,
                cls._extract_json_from_text(raw_stderr)
                if raw_stderr and len(raw_stderr) <= cls.MAX_TOKEN_USAGE_TEXT_LENGTH
                else None,
            )
        if token_usage_payload is not None:
            logger.info(f"失败路径提取到已消耗 Token 用量: {token_usage_payload}")
        return token_usage_payload

    @classmethod
    def _parse_codex_jsonl_token_usage(cls, raw_stdout: str | None) -> dict[str, Any] | None:
        """
        从 Codex --json 的 JSONL 事件流中解析并累加 Token 用量。

        Codex 以 --json 运行时，stdout 每行输出一个 JSON 事件，回合结束事件
        turn.completed 携带 usage 字段（input_tokens / cached_input_tokens /
        output_tokens 等）。一次执行可能包含多个 turn（如 resume、多阶段执行），
        这里逐行累加所有事件的用量，得到整个过程的总消耗，而不是只取最后一次。

        注意：必须限定为多行事件流结构（type + usage 双特征）才解析，
        避免 Claude 单行 JSON 输出（顶层 usage 语义为最后一次 API 调用）被误判。
        :param raw_stdout: Worker 标准输出（JSONL 事件流文本）
        :return: 累加后的 Token 用量字典，无有效事件时返回 None
        """
        if not raw_stdout or not raw_stdout.strip():
            return None
        total_input = 0
        total_output = 0
        total_cached = 0
        total_all = 0
        found = False
        for line in raw_stdout.splitlines():
            line_text = line.strip()
            if not line_text:
                continue
            try:
                event = json.loads(line_text)
            except Exception:
                # 事件流中混入非 JSON 行时跳过，不中断整体解析。
                continue
            if not isinstance(event, dict):
                continue
            usage = event.get("usage")
            # 仅识别 codex 事件流形态：回合结束事件（turn.completed，兼容后续版本
            # 可能的 thread.completed 等变体）中的 usage 为该轮增量累计。
            # Claude 输出 type 固定为 result 且无 turn/thread 事件，不会进入此分支。
            event_type = event.get("type")
            if not isinstance(usage, dict) or not isinstance(event_type, str):
                continue
            if event_type not in ("turn.completed", "thread.completed"):
                continue
            input_count = cls._to_optional_int(usage.get("input_tokens")) or 0
            output_count = cls._to_optional_int(usage.get("output_tokens")) or 0
            cached_count = cls._to_optional_int(usage.get("cached_input_tokens")) or 0
            found = True
            total_input += input_count
            total_output += output_count
            total_cached += cached_count
            # input_tokens 为包含缓存命中的总输入；若某版本仅输出不含缓存的口径，
            # cached_input_tokens 大于 input 时按两者之和兜底，避免总量小于分量。
            turn_total = input_count + output_count
            if cached_count > input_count:
                turn_total = cached_count + output_count
            total_all += turn_total
        if not found:
            return None
        return {
            "input_tokens": total_input,
            "output_tokens": total_output,
            "cached_input_tokens": total_cached if total_cached else None,
            "total_tokens": total_all,
        }

    @classmethod
    def _collect_codex_llm_turns(cls, raw_stdout: str | None) -> list[dict[str, Any]]:
        """
        从 Codex JSONL 事件流中收集逐轮（turn.completed）LLM 请求明细。

        与 _parse_codex_jsonl_token_usage 同一事件循环语义：每遇到一个
        turn.completed 产出一条逐轮记录（input/cached/output tokens）。
        已知能力边界（2026-11 实测事件结构）：
        - turn.completed 无 model 字段，模型名由调用方用任务级模型回填；
        - 事件无时间戳，逐轮耗时拿不到精确值，duration 留空由服务端按序展示。
        解析失败/无事件时返回空列表，不影响主链路。
        :param raw_stdout: Worker 标准输出（JSONL 事件流文本）
        :return: 逐轮明细列表 [{turnIndex, inputTokens, cachedInputTokens, outputTokens}]
        """
        turns: list[dict[str, Any]] = []
        if not raw_stdout or not raw_stdout.strip():
            return turns
        for line in raw_stdout.splitlines():
            line_text = line.strip()
            if not line_text:
                continue
            try:
                event = json.loads(line_text)
            except Exception:
                continue
            if not isinstance(event, dict):
                continue
            # 只取逐轮事件 turn.completed；thread.completed 是全任务累计，不算一轮
            if event.get("type") != "turn.completed":
                continue
            usage = event.get("usage")
            if not isinstance(usage, dict):
                continue
            input_count = cls._to_optional_int(usage.get("input_tokens")) or 0
            output_count = cls._to_optional_int(usage.get("output_tokens")) or 0
            cached_count = cls._to_optional_int(usage.get("cached_input_tokens")) or 0
            turns.append(
                {
                    "turnIndex": len(turns) + 1,
                    "inputTokens": input_count,
                    "cachedInputTokens": cached_count,
                    "outputTokens": output_count,
                }
            )
        return turns

    @classmethod
    def _parse_claude_token_usage(
        cls,
        raw_stdout: str | None,
        accept_error_result: bool = False,
    ) -> dict[str, Any] | None:
        """
        从 Claude Code --output-format json 的单行 JSON 输出中解析 Token 用量。

        Claude 顶层 usage 是主模型最后一次 API 调用的值（非整个任务累计）；
        modelUsage 按模型给出本次执行的累计用量（inputTokens / outputTokens /
        cacheReadInputTokens / cacheCreationInputTokens），这里按模型累加得到总量。
        :param raw_stdout: Worker 标准输出（单行 JSON）
        :param accept_error_result: 是否接受 is_error=True 的失败结果报文；
            失败提取路径传 True，模型调用可能已发生且消耗真实
        :return: 累加后的 Token 用量字典，无有效数据时返回 None
        """
        if not raw_stdout or not raw_stdout.strip():
            return None
        try:
            payload = json.loads(raw_stdout.strip().splitlines()[-1])
        except Exception:
            return None
        # 仅识别 Claude result 报文：type=result 且顶层有 result/num_turns 等特征；
        # Codex 事件流最后一行是 turn.completed，不会被误解析。
        if not isinstance(payload, dict) or payload.get("type") != "result":
            return None
        if not accept_error_result and payload.get("is_error"):
            # 成功路径拒绝错误报文（历史语义，避免误读半截输出）；
            # 失败提取（accept_error_result=True）接受：调用可能已发生且消耗真实。
            return None
        model_usage = payload.get("modelUsage")
        total_input = 0
        total_output = 0
        total_cached = 0
        found = False
        if isinstance(model_usage, dict) and model_usage:
            # modelUsage 覆盖任务中实际使用的全部模型（含轻量分类等辅助模型），
            # 逐模型累加得到整个任务的消耗。
            for model_stat in model_usage.values():
                if not isinstance(model_stat, dict):
                    continue
                input_count = cls._to_optional_int(model_stat.get("inputTokens")) or 0
                output_count = cls._to_optional_int(model_stat.get("outputTokens")) or 0
                cached_count = (
                    cls._to_optional_int(model_stat.get("cacheReadInputTokens")) or 0
                ) + (cls._to_optional_int(model_stat.get("cacheCreationInputTokens")) or 0)
                if not input_count and not output_count and not cached_count:
                    continue
                found = True
                total_input += input_count
                total_output += output_count
                total_cached += cached_count
        if not found:
            # 旧版本无 modelUsage 时回退顶层 usage：虽只是主模型最后一次调用的近似值，
            # 也好于完全无数据；total 按 input + output 计算，避免缓存重复计入。
            usage = payload.get("usage")
            if not isinstance(usage, dict):
                return None
            input_count = cls._to_optional_int(usage.get("input_tokens")) or 0
            output_count = cls._to_optional_int(usage.get("output_tokens")) or 0
            if not input_count and not output_count:
                return None
            return {
                "input_tokens": input_count,
                "output_tokens": output_count,
                "cached_input_tokens": None,
                "total_tokens": input_count + output_count,
            }
        return {
            "input_tokens": total_input,
            "output_tokens": total_output,
            "cached_input_tokens": total_cached if total_cached else None,
            "total_tokens": total_input + total_output,
        }

    @staticmethod
    def _repair_unescaped_quotes(text: str) -> str | None:
        """
        尝试修复 JSON 字符串值内部未转义的英文双引号。

        部分模型（如 deepseek-v4-flash）即使通过 --output-schema 约束，
        仍可能在字符串值中输出未转义双引号（例如：停留在"恢复中"（Pending）状态），
        导致 JSON 本身非法。这里做一次结构化扫描：
        - 在字符串内部遇到未转义引号时，按"引号后紧跟 , } ] : 或文本结束"判断
          它是否为键/值的真实结束符；不是则补反斜杠转义为值内部字符。
        - 修复结果必须能通过 json.loads 且为 dict，否则放弃修复返回 None，
          保持与修复前一致的行为（解析失败）。
        :param text: 原始文本（应已剥离 Markdown 代码块围栏）
        :return: 修复后的 JSON 文本；无法修复时返回 None
        """
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return None
        candidate = text[start : end + 1]

        in_string = False
        repaired_chars: list[str] = []
        index = 0
        length = len(candidate)
        while index < length:
            ch = candidate[index]
            if not in_string:
                # 字符串外：引号视为字符串开始，其余字符原样保留
                if ch == '"':
                    in_string = True
                repaired_chars.append(ch)
                index += 1
                continue
            if ch == "\\" and index + 1 < length:
                # 已转义序列原样保留（如 \" \\ \n）
                repaired_chars.append(candidate[index : index + 2])
                index += 2
                continue
            if ch == '"':
                # 字符串内的引号：后紧跟结构符（, } ] :)或文本结束时视为真实结束符，
                # 否则视为值内部未转义引号，转义后继续
                after = candidate[index + 1 :].lstrip()
                if after.startswith((",", "}", "]", ":")) or after == "":
                    in_string = False
                    repaired_chars.append(ch)
                else:
                    repaired_chars.append('\\"')
                index += 1
                continue
            repaired_chars.append(ch)
            index += 1

        repaired = "".join(repaired_chars)
        try:
            payload = json.loads(repaired)
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        return repaired

    @classmethod
    def _extract_json_from_text(cls, text: str) -> dict[str, Any] | None:
        """
        从 Claude Code 输出文本中提取 JSON 结果块。
        Claude Code 的 stdout 可能在 markdown 代码块中包含 JSON。
        :param text: 原始输出文本
        :return: 解析后的字典
        """
        # 尝试匹配 ```json ... ``` 代码块
        import re as _re
        json_block_match = _re.search(r'```(?:json)?\s*\n([\s\S]*?)\n```', text)
        if json_block_match:
            try:
                return json.loads(json_block_match.group(1))
            except Exception:
                pass
        # 尝试匹配纯 JSON 对象（从第一个 { 到最后一个 }）
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except Exception:
                pass
        # 常规解析失败后，兜底修复字符串值内部未转义的双引号
        # （例如 deepseek-v4-flash 输出：停留在"恢复中"（Pending）状态）。
        for source in (
            json_block_match.group(1) if json_block_match else None,
            text[start:end + 1] if start >= 0 and end > start else None,
        ):
            if not source:
                continue
            repaired = cls._repair_unescaped_quotes(source)
            if repaired is not None:
                try:
                    payload = json.loads(repaired)
                except Exception:
                    continue
                if isinstance(payload, dict):
                    return payload
        # 最终兜底：回溯式 json-repair。旧的启发式扫描按"引号后紧跟结构符
        # 即为结束符"单遍判定，无法处理字符串值内嵌套的 JSON 示例
        # （如 请求体{"yuuId": "934..."}，其 "键": 形态与真实结构无法区分，
        # 生产场景 INC00002000624N）。repair_json_text 按值/键字符串上下文
        # + 嵌入花括号剪枝做二叉回溯，可挽救此类形态；无法挽救时返回 None，
        # 保持失败语义交由上层补救重试。
        return repair_json_text(text)

    @classmethod
    def _copy_session_for_resume(
        cls,
        workspace_dir: Path,
        provider_type: str,
        resume_from_workspace: str | None,
    ) -> tuple[bool, str | list[str]]:
        """
        Resume 时将上一次任务的会话数据复制到当前工作区。
        - codex: 复制 .codex_home/ 目录
        - claude: 复制 .claude_home/ 目录（CLAUDE_CONFIG_DIR，含 projects/ 会话历史），
          并把 projects/<旧工作区slug> 重命名为当前工作区 slug（Claude Code 按
          cwd 路径 slug 归档会话，目录名不变则新工作区下找不到会话）；
          最后返回显式 --resume <session-id>（-p 模式下 --resume 必须带会话 ID）。
        :param workspace_dir: 当前任务工作区
        :param provider_type: Provider 类型
        :param resume_from_workspace: 上次任务的 workspace 路径
        :return: (是否成功复制, resume 命令行参数列表)
        """
        if not resume_from_workspace:
            return False, []
        source_ws = Path(resume_from_workspace)
        if not source_ws.exists():
            logger.warning(f"Resume 源工作区不存在: {resume_from_workspace}")
            return False, []

        worker_config = cls._get_provider_worker_config(provider_type)
        resume_flag = worker_config.get("resume_flag")
        if not resume_flag:
            return False, []

        try:
            if provider_type == "claude":
                # Claude 会话历史保存在 CLAUDE_CONFIG_DIR 的 projects/<cwd-slug>/ 下
                # （cwd 为任务工作区，slug 由路径转换而来），而非工作区下的 .claude/。
                src_home = source_ws / ".claude_home"
                dst_home = workspace_dir / ".claude_home"
                if not src_home.exists():
                    logger.warning(f"Resume 源工作区无 Claude 会话配置目录: {src_home}")
                    return False, []
                if not dst_home.exists():
                    shutil.copytree(src_home, dst_home)
                    logger.info(f"已复制 Claude 会话配置目录: {src_home} → {dst_home}")
                # 把源工作区 slug 目录改名为当前工作区 slug，Claude Code 才能在
                # 新 cwd 下检索到该会话；会话内容无需改写。
                src_slug = cls._claude_project_slug(source_ws)
                dst_slug = cls._claude_project_slug(workspace_dir)
                src_project_dir = dst_home / "projects" / src_slug
                dst_project_dir = dst_home / "projects" / dst_slug
                if src_project_dir.exists() and src_slug != dst_slug:
                    if dst_project_dir.exists():
                        shutil.rmtree(src_project_dir, ignore_errors=True)
                    else:
                        src_project_dir.rename(dst_project_dir)
                        logger.info(f"已重命名 Claude 会话 slug 目录: {src_slug} → {dst_slug}")
                # -p 模式下 --resume 必须显式携带会话 ID；取该项目下最近的会话文件。
                session_id = cls._find_latest_claude_session_id(dst_project_dir)
                if not session_id:
                    logger.warning(f"未在 {dst_project_dir} 找到可 resume 的 Claude 会话")
                    return False, []
                return True, [str(resume_flag), session_id]
            else:
                # codex: 复制 .codex_home/ 目录，并从 rollout 会话文件提取会话 ID。
                # codex 0.149+ resume 为子命令形态 `codex exec resume <SESSION_ID>`，
                # 必须显式携带会话 ID（--last 需要在原 cwd 的会话索引下解析，
                # 复制出来的 .codex_home 不带索引文件，用 ID 最稳）。
                src_home = source_ws / ".codex_home"
                dst_home = workspace_dir / ".codex_home"
                if src_home.exists() and not dst_home.exists():
                    shutil.copytree(src_home, dst_home)
                    logger.info(f"已复制 Codex 会话: {src_home} → {dst_home}")
                session_id = cls._find_latest_codex_session_id(dst_home)
                if not session_id:
                    logger.warning(f"未在 {dst_home} 找到可 resume 的 Codex 会话 rollout 文件")
                    return False, []
                return True, [str(resume_flag), session_id]
        except Exception as exc:
            logger.warning(f"复制 Resume 会话失败: provider={provider_type}, error={exc}")
            return False, []

    @staticmethod
    def _claude_project_slug(workspace_path: Path) -> str:
        """
        将工作区绝对路径转换为 Claude Code 的 projects 归档目录 slug。
        规则与 Claude Code 一致：路径分隔符与冒号统一替换为 -。
        :param workspace_path: 工作区绝对路径
        :return: slug 目录名
        """
        normalized = str(workspace_path.resolve())
        return re.sub(r"[^A-Za-z0-9]", "-", normalized)

    @staticmethod
    def _find_latest_claude_session_id(project_dir: Path) -> str | None:
        """
        在 Claude projects 归档目录中查找最近修改的会话文件对应的会话 ID。
        :param project_dir: .claude_home/projects/<slug>/ 目录
        :return: 会话 ID（文件名去掉 .jsonl），找不到时返回 None
        """
        if not project_dir.exists():
            return None
        session_files = sorted(
            (f for f in project_dir.glob("*.jsonl") if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        if not session_files:
            return None
        return session_files[0].stem

    @staticmethod
    def _find_latest_codex_session_id(codex_home: Path) -> str | None:
        """
        在 Codex 配置目录中查找最近修改的 rollout 会话文件对应的会话 ID。
        rollout 文件位于 <codex_home>/sessions/<年>/<月>/<日>/rollout-<时间>-<UUID>.jsonl。
        提取优先级：文件首行 session_meta.payload.session_id（与 CLI resume 语义
        完全一致）→ 文件名尾部 5 段拼合（UUID 形如 8-4-4-4-12，占文件名最后 5 段；
        单取最后一段会截断 UUID）。
        :param codex_home: .codex_home/ 目录
        :return: 会话 ID（UUID），找不到时返回 None
        """
        sessions_root = codex_home / "sessions"
        if not sessions_root.exists():
            return None
        rollout_files = sorted(
            (f for f in sessions_root.rglob("rollout-*.jsonl") if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        for rollout_file in rollout_files:
            # 优先读首行 session_meta；损坏文件跳过尝试下一个
            try:
                with rollout_file.open(encoding="utf-8") as fh:
                    first_line = fh.readline()
                meta = json.loads(first_line)
                payload = meta.get("payload") if isinstance(meta, dict) else None
                if isinstance(payload, dict) and payload.get("session_id"):
                    return str(payload["session_id"])
            except Exception:
                pass
            # 兜底：文件名尾部 5 段拼合为 UUID
            name_parts = rollout_file.stem.split("-")
            if len(name_parts) >= 5:
                return "-".join(name_parts[-5:])
        return None

    @staticmethod
    def _sanitize_path_segment(value: str, fallback: str = "repo") -> str:
        """
        将文本转换为可作为目录名的安全片段。
        :param value: 原始文本。
        :param fallback: 文本为空时的默认片段。
        :return: 安全目录名片段。
        """
        normalized = re.sub(r"[^0-9A-Za-z._-]+", "_", str(value or "").strip())
        normalized = normalized.strip("._-")
        return normalized[:120] or fallback

    @staticmethod
    def _normalize_branch_name(branch_name: str | None) -> str:
        """
        归一化分支名，兼容 refs/heads 与 origin 前缀。
        :param branch_name: 原始分支名。
        :return: 本地分支名。
        """
        normalized = str(branch_name or "").strip().replace("\\", "/")
        for prefix in ("refs/heads/", "remotes/origin/", "origin/"):
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix):]
        return normalized.strip("/")

    @classmethod
    def _extract_repo_name(cls, repo_url: str) -> str:
        """
        从远端仓库地址提取仓库名（末段，去 .git 后缀），用于在 Agent 本地仓库根目录中匹配同名目录。
        兼容 SSH 形式（git@host:group/repo.git）与 HTTP(S) 形式（http(s)://host/group/repo.git）。
        :param repo_url: 远端仓库地址。
        :return: 仓库名；无法提取时返回空串。
        """
        text = str(repo_url or "").strip().rstrip("/")
        if not text:
            return ""
        # SSH 形式冒号后是路径部分，HTTP 形式取最后一个斜杠后的末段
        tail = text.split(":")[-1].split("/")[-1]
        if tail.endswith(".git"):
            tail = tail[: -len(".git")]
        return tail.strip()

    @classmethod
    def _normalize_git_http_url(cls, repo_url: str) -> str:
        """
        将仓库地址归一为 HTTP(S) 形式，供 git clone/fetch 使用。

        背景：本机各仓库 remote 与 Windows 凭据管理器中的凭证均为 HTTP 域账号
        （git:http://gitlab.dmall.com 等），SSH key 未在 GitLab 侧登记，SSH 形式的
        地址克隆必然 publickey 失败。归一只影响 git 操作本身，不回写映射表。
        :param repo_url: 原始仓库地址。
        :return: HTTP(S) 形式的仓库地址；无法归一时原样返回。
        """
        text = str(repo_url or "").strip()
        if not text:
            return ""
        # scp-like SSH 形式：git@host:group/repo.git（不含 scheme）
        scp_match = re.match(r"^git@([^:/]+):(.+)$", text)
        if scp_match:
            host, path = scp_match.group(1), scp_match.group(2)
            normalized = f"http://{host}/{path}"
            logger.info(f"仓库地址 SSH 形式已归一为 HTTP: source={text}, target={normalized}")
            return normalized
        # ssh:// 显式前缀
        if text.startswith("ssh://"):
            normalized = text.replace("ssh://", "http://", 1)
            logger.info(f"仓库地址 ssh:// 前缀已归一为 http://: source={text}, target={normalized}")
            return normalized
        return text

    @classmethod
    def _run_git_command(
        cls,
        args: list[str],
        *,
        cwd: Path | None = None,
        timeout_sec: int = 120,
        check: bool = True,
    ) -> subprocess.CompletedProcess:
        """
        执行 git 命令，并在失败时返回面向 Agent 的明确错误。
        :param args: git 子命令参数。
        :param cwd: 执行目录。
        :param timeout_sec: 超时时间。
        :param check: 是否校验退出码。
        :return: git 执行结果。

        实现过程：
        - 显式指定 UTF-8 编码：text=True 在 Windows 上默认跟随系统 ANSI 代码页
          （简体中文环境为 GBK），git 的进度/警告/远端输出含非 GBK 字节时，
          subprocess 内部 reader 线程解码抛 UnicodeDecodeError（线程未捕获异常
          仅记 CRITICAL 不拦截任务，但 stdout/stderr 内容被截断丢失）；
        - errors="replace" 兜底：非法字节替换为占位符，保证读侧永不中断。
        """
        command = ["git", *args]
        try:
            result = subprocess.run(
                command,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                cwd=str(cwd) if cwd else None,
                timeout=max(timeout_sec, 10),
                **build_hidden_subprocess_kwargs(),
            )
        except FileNotFoundError as exc:
            raise RuntimeError("未找到 git 命令，请先安装 Git 并确认 git 已加入 PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"执行 git 命令超时: {' '.join(command)}") from exc
        if check and result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(f"执行 git 命令失败: {' '.join(command)}; {detail}")
        return result

    @classmethod
    def _get_repo_current_branch(cls, repo_path: Path) -> str:
        """
        读取本地仓库当前分支。
        :param repo_path: 本地仓库或 worktree 目录。
        :return: 当前分支名。
        """
        result = cls._run_git_command(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_path)
        branch_name = result.stdout.strip()
        if not branch_name or branch_name == "HEAD":
            raise RuntimeError(f"本地仓库处于 detached HEAD，无法校验分支: {repo_path}")
        return branch_name

    @classmethod
    def _ensure_repo_branch_matches(cls, repo_path: Path, expected_branch: str) -> str:
        """
        校验本地仓库分支必须与工单映射分支一致。
        :param repo_path: 本地仓库或 worktree 目录。
        :param expected_branch: 工单映射要求的分支。
        :return: 当前分支名。
        """
        expected = cls._normalize_branch_name(expected_branch)
        if not expected:
            raise RuntimeError("仓库映射 branchName 为空，无法校验 AI 分析代码分支")
        if not repo_path.exists():
            raise FileNotFoundError(f"本地仓库路径不存在: {repo_path}")
        current = cls._get_repo_current_branch(repo_path)
        if cls._normalize_branch_name(current) != expected:
            raise RuntimeError(
                "本地仓库分支与工单映射不一致，已停止 AI 分析。"
                f"期望分支: {expected}; 当前分支: {current}; localRepoPath: {repo_path}"
            )
        return current

    @classmethod
    def _ensure_repo_tag_matches(cls, repo_path: Path, expected_tag: str) -> str:
        """
        校验 tag worktree 的 HEAD 提交与目标 tag 指向一致（tag worktree 必然 detached HEAD，
        不能走 _ensure_repo_branch_matches 的分支名校验）。
        :param repo_path: worktree 目录。
        :param expected_tag: 期望 tag 名。
        :return: 审计用 ref 标识（tag:<name>）。
        """
        expected = str(expected_tag or "").strip()
        if not expected:
            raise RuntimeError("仓库映射 tag 名称为空，无法校验 AI 分析代码版本")
        if not repo_path.exists():
            raise FileNotFoundError(f"本地仓库路径不存在: {repo_path}")
        head_commit = cls._run_git_command(["rev-parse", "HEAD"], cwd=repo_path).stdout.strip().lower()
        tag_commit = cls._run_git_command(
            ["rev-parse", f"refs/tags/{expected}^{{commit}}"], cwd=repo_path
        ).stdout.strip().lower()
        if not head_commit or not tag_commit or head_commit != tag_commit:
            raise RuntimeError(
                "本地仓库 HEAD 与工单映射 tag 不一致，已停止 AI 分析。"
                f"期望 tag: {expected}; HEAD: {head_commit[:12]}; tag提交: {tag_commit[:12]}; localRepoPath: {repo_path}"
            )
        return f"tag:{expected}"

    @classmethod
    def _ensure_local_tag_worktree(cls, *, workspace_root: Path, source_repo_path: Path, tag_name: str) -> Path:
        """
        基于本地仓库创建 tag 固定的 detached HEAD worktree。

        与分支 worktree 的差异：tag 不能 checkout 为分支，只能 `worktree add --detach`；
        本地无该 tag 时先 `fetch origin tag <name>` 再派生。目录与分支 worktree 分离
        （tag_<name> 前缀），避免分支/tag 同名时复用错目录。
        :param workspace_root: AI 工作区根目录。
        :param source_repo_path: 本地源仓库目录。
        :param tag_name: tag 名称。
        :return: worktree 目录。
        """
        expected_tag = cls._normalize_branch_name(tag_name)
        if not expected_tag:
            raise RuntimeError("仓库映射 tag 名称为空，无法基于本地仓库创建 worktree")
        if not source_repo_path.exists():
            raise FileNotFoundError(f"本地仓库路径不存在: {source_repo_path}")
        worktree_path = cls._local_tag_worktree_path(workspace_root, source_repo_path, expected_tag)
        if worktree_path.exists():
            cls._ensure_repo_tag_matches(worktree_path, expected_tag)
            return worktree_path
        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        # 本地仓库无该 tag 时先有界 fetch（tag 指向不变，重复 fetch 幂等）
        local_tag_check = cls._run_git_command(
            ["show-ref", "--verify", f"refs/tags/{expected_tag}"],
            cwd=source_repo_path,
            check=False,
        )
        if local_tag_check.returncode != 0:
            fetch_result = cls._run_git_command(
                ["fetch", "origin", "tag", expected_tag],
                cwd=source_repo_path,
                timeout_sec=600,
                check=False,
            )
            if fetch_result.returncode != 0:
                detail = (fetch_result.stderr or fetch_result.stdout or "").strip()
                raise RuntimeError(
                    f"基于本地仓库创建 tag worktree 前拉取远端 tag 失败: "
                    f"tag={expected_tag}, source_repo_path={source_repo_path}, detail={detail}"
                )
        logger.info(f"基于映射本地仓库创建 AI 分析 tag worktree: tag={expected_tag}, path={worktree_path}")
        cls._run_git_command(
            ["worktree", "add", "--detach", str(worktree_path), f"refs/tags/{expected_tag}"],
            cwd=source_repo_path,
            timeout_sec=900,
        )
        cls._ensure_repo_tag_matches(worktree_path, expected_tag)
        return worktree_path

    @classmethod
    def _local_tag_worktree_path(cls, workspace_root: Path, source_repo_path: Path, tag_name: str) -> Path:
        """
        tag worktree 目录：与分支 worktree（_local_worktree_path）同根但独立子目录，
        路径段加 tag_ 前缀，防止分支/tag 同名时复用错目录。
        :param workspace_root: AI 工作区根目录。
        :param source_repo_path: 本地源仓库目录。
        :param tag_name: tag 名称。
        :return: worktree 目录。
        """
        safe_repo = cls._sanitize_path_segment(str(source_repo_path.resolve()).replace(":", "_").replace("\\", "_"), "repo")
        safe_tag = cls._sanitize_path_segment(cls._normalize_branch_name(tag_name).replace("/", "_"), "tag")
        return workspace_root / "repo_worktrees" / "local" / safe_repo / f"tag_{safe_tag}"

    @classmethod
    def _find_registered_worktree_by_branch(cls, repo_path: Path, expected_branch: str) -> Path | None:
        """
        从当前 Git 仓库已登记的 worktree 中查找指定分支目录。
        :param repo_path: Git 仓库、bare 仓库或任意 worktree 目录。
        :param expected_branch: 需要复用的分支名。
        :return: 已登记且分支匹配的 worktree 路径，不存在时返回 None。
        """
        expected = cls._normalize_branch_name(expected_branch)
        if not expected or not repo_path.exists():
            return None

        result = cls._run_git_command(["worktree", "list", "--porcelain"], cwd=repo_path, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip()
            logger.warning(f"读取 Git worktree 列表失败，跳过已登记目录复用: repo_path={repo_path}, detail={detail}")
            return None

        current_path: Path | None = None
        current_branch = ""
        for raw_line in (result.stdout or "").splitlines():
            line = raw_line.strip()
            if not line:
                if current_path and cls._normalize_branch_name(current_branch) == expected and current_path.exists():
                    cls._ensure_repo_branch_matches(current_path, expected)
                    return current_path
                current_path = None
                current_branch = ""
                continue
            if line.startswith("worktree "):
                current_path = Path(line[len("worktree "):].strip())
                current_branch = ""
            elif line.startswith("branch "):
                current_branch = line[len("branch "):].strip()

        if current_path and cls._normalize_branch_name(current_branch) == expected and current_path.exists():
            cls._ensure_repo_branch_matches(current_path, expected)
            return current_path
        return None

    @classmethod
    def _repo_cache_dir(cls, workspace_root: Path, repo_url: str) -> Path:
        """
        根据远端仓库地址生成 bare 仓库缓存目录。
        :param workspace_root: AI 工作区根目录。
        :param repo_url: 远端仓库地址。
        :return: bare 仓库缓存目录。
        """
        safe_repo = cls._sanitize_path_segment(repo_url.replace(":", "_").replace("/", "_"), "repo")
        return workspace_root / "_repo_cache" / f"{safe_repo}.git"

    @classmethod
    def _worktree_path(cls, workspace_root: Path, repo_url: str, branch_name: str) -> Path:
        """
        根据远端仓库地址和分支生成固定 worktree 目录。
        :param workspace_root: AI 工作区根目录。
        :param repo_url: 远端仓库地址。
        :param branch_name: 分支名称。
        :return: worktree 目录。
        """
        safe_repo = cls._sanitize_path_segment(repo_url.replace(":", "_").replace("/", "_"), "repo")
        safe_branch = cls._sanitize_path_segment(cls._normalize_branch_name(branch_name).replace("/", "_"), "branch")
        return workspace_root / "repo_worktrees" / safe_repo / safe_branch

    @classmethod
    def _local_worktree_path(cls, workspace_root: Path, source_repo_path: Path, branch_name: str) -> Path:
        """
        根据本地仓库路径和分支生成固定 worktree 目录。
        :param workspace_root: AI 工作区根目录。
        :param source_repo_path: 仓库映射配置的本地仓库目录。
        :param branch_name: 分支名称。
        :return: 本地仓库派生的 worktree 目录。
        """
        safe_repo = cls._sanitize_path_segment(str(source_repo_path.resolve()).replace(":", "_").replace("\\", "_"), "repo")
        safe_branch = cls._sanitize_path_segment(cls._normalize_branch_name(branch_name).replace("/", "_"), "branch")
        return workspace_root / "repo_worktrees" / "local" / safe_repo / safe_branch

    @classmethod
    def _ensure_local_worktree_repo(
        cls,
        *,
        workspace_root: Path,
        source_repo_path: Path,
        branch_name: str,
    ) -> Path:
        """
        基于仓库映射中的本地仓库创建分支固定 worktree，复用原仓库 Git 配置和凭据。
        :param workspace_root: AI 工作区根目录。
        :param source_repo_path: 仓库映射配置的本地仓库目录。
        :param branch_name: 分支名称。
        :return: 可用于 Codex 分析的 worktree 目录。
        """
        expected_branch = cls._normalize_branch_name(branch_name)
        if not expected_branch:
            raise RuntimeError("仓库映射 branchName 为空，无法基于本地仓库创建 worktree")
        if not source_repo_path.exists():
            raise FileNotFoundError(f"本地仓库路径不存在: {source_repo_path}")

        worktree_path = cls._local_worktree_path(workspace_root, source_repo_path, expected_branch)
        if worktree_path.exists():
            cls._ensure_repo_branch_matches(worktree_path, expected_branch)
            return worktree_path

        registered_worktree = cls._find_registered_worktree_by_branch(source_repo_path, expected_branch)
        if registered_worktree:
            logger.info(
                f"复用 Git 已登记的本地派生 worktree: "
                f"source_repo_path={source_repo_path}, branch={expected_branch}, path={registered_worktree}"
            )
            return registered_worktree

        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info(
            f"基于映射本地仓库创建 AI 分析固定 worktree: "
            f"source_repo_path={source_repo_path}, branch={expected_branch}, path={worktree_path}"
        )
        local_branch_check = cls._run_git_command(
            ["show-ref", "--verify", f"refs/heads/{expected_branch}"],
            cwd=source_repo_path,
            check=False,
        )
        if local_branch_check.returncode == 0:
            cls._run_git_command(
                ["worktree", "add", str(worktree_path), expected_branch],
                cwd=source_repo_path,
                timeout_sec=900,
            )
        else:
            fetch_result = cls._run_git_command(
                ["fetch", "origin", expected_branch],
                cwd=source_repo_path,
                timeout_sec=600,
                check=False,
            )
            if fetch_result.returncode != 0:
                detail = (fetch_result.stderr or fetch_result.stdout or "").strip()
                raise RuntimeError(
                    f"基于本地仓库创建 worktree 前拉取远端分支失败: "
                    f"branch={expected_branch}, source_repo_path={source_repo_path}, detail={detail}"
                )
            cls._run_git_command(
                ["worktree", "add", "-b", expected_branch, str(worktree_path), f"origin/{expected_branch}"],
                cwd=source_repo_path,
                timeout_sec=900,
            )
        cls._ensure_repo_branch_matches(worktree_path, expected_branch)
        return worktree_path

    @classmethod
    def _ensure_worktree_repo(
        cls,
        *,
        workspace_root: Path,
        repo_url: str,
        branch_name: str,
        mapping: dict[str, Any] | None = None,
    ) -> Path:
        """
        准备分支固定 worktree；已有目录只校验分支，不自动 checkout。

        映射分支为空时按远端默认分支（origin/HEAD → master → main）派生，
        供后端仓库统一 master 的场景使用。
        :param workspace_root: AI 工作区根目录。
        :param repo_url: 远端仓库地址（调用方已归一为 HTTP 形式）。
        :param branch_name: 分支名称，允许为空。
        :param mapping: 仓库映射 dict，用于回写 resolvedBranchName；可为 None。
        :return: 可用于 Codex 分析的 worktree 目录。
        """
        expected_branch = cls._normalize_branch_name(branch_name)
        if not repo_url:
            raise RuntimeError("仓库映射 localRepoPath 为空、Agent 仓库根目录未命中，且 repoUrl 为空，无法自动创建 worktree")
        if not expected_branch:
            # 后端仓库场景：分支留空按远端默认分支处理；先克隆 bare 仓库再探测默认分支
            cache_dir_probe = cls._repo_cache_dir(workspace_root, repo_url)
            if cache_dir_probe.exists():
                default_branch = cls._detect_repo_default_branch(cache_dir_probe)
            else:
                cache_dir_probe.parent.mkdir(parents=True, exist_ok=True)
                logger.info(f"AI 分析分支为空，先克隆 bare 仓库以探测默认分支: repo_url={repo_url}")
                try:
                    cls._run_git_command(["clone", "--bare", repo_url, str(cache_dir_probe)], timeout_sec=1800)
                except Exception as clone_exc:
                    raise RuntimeError(
                        f"自动克隆仓库失败: repo_url={repo_url}。"
                        f"请在 Agent 本地仓库根目录预先 clone 该仓库（如 git clone {repo_url}），"
                        f"并在 Agent 配置中将仓库根目录指向其父目录；"
                        f"或检查本机凭据管理器中该 GitLab 域（{repo_url.split('//')[-1].split('/')[0]}）的凭证是否有效。"
                        f"原始错误: {clone_exc}"
                    ) from clone_exc
                default_branch = cls._detect_repo_default_branch(cache_dir_probe)
            if not default_branch:
                raise RuntimeError(
                    f"仓库映射 branchName 为空且远端仓库无法确定默认分支（origin/HEAD 缺失且无 master/main），"
                    f"请在仓库映射中显式配置 branchName: repo_url={repo_url}"
                )
            logger.info(f"AI 分析映射分支为空，按远端默认分支继续: repo_url={repo_url}, default_branch={default_branch}")
            expected_branch = default_branch

        worktree_path = cls._worktree_path(workspace_root, repo_url, expected_branch)
        if worktree_path.exists():
            cls._ensure_repo_branch_matches(worktree_path, expected_branch)
            return worktree_path

        cache_dir = cls._repo_cache_dir(workspace_root, repo_url)
        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        if not cache_dir.exists():
            logger.info(f"AI 分析 worktree 缺失，开始克隆 bare 仓库: repo_url={repo_url}, cache_dir={cache_dir}")
            try:
                cls._run_git_command(["clone", "--bare", repo_url, str(cache_dir)], timeout_sec=1800)
            except Exception as clone_exc:
                # 克隆失败给出可行动的指引而非裸抛 git 错误：
                # 常见根因是本机没有该 GitLab 域的有效凭证（HTTP 401/凭证过期）或网络不可达。
                raise RuntimeError(
                    f"自动克隆仓库失败: repo_url={repo_url}。"
                    f"请在 Agent 本地仓库根目录预先 clone 该仓库（如 git clone {repo_url}），"
                    f"并在 Agent 配置中将仓库根目录指向其父目录；"
                    f"或检查本机凭据管理器中该 GitLab 域（{repo_url.split('//')[-1].split('/')[0]}）的凭证是否有效。"
                    f"原始错误: {clone_exc}"
                ) from clone_exc
        else:
            logger.info(f"AI 分析 worktree 缺失，刷新 bare 仓库引用: cache_dir={cache_dir}, branch={expected_branch}")
            cls._run_git_command(["fetch", "origin", expected_branch], cwd=cache_dir, timeout_sec=600, check=False)

        registered_worktree = cls._find_registered_worktree_by_branch(cache_dir, expected_branch)
        if registered_worktree:
            logger.info(
                f"复用 Git 已登记的远端仓库 worktree: "
                f"repo_url={repo_url}, branch={expected_branch}, path={registered_worktree}"
            )
            return registered_worktree

        local_branch_check = cls._run_git_command(
            ["show-ref", "--verify", f"refs/heads/{expected_branch}"],
            cwd=cache_dir,
            check=False,
        )
        logger.info(f"创建 AI 分析固定 worktree: branch={expected_branch}, path={worktree_path}")
        if local_branch_check.returncode == 0:
            cls._run_git_command(
                ["worktree", "add", str(worktree_path), expected_branch],
                cwd=cache_dir,
                timeout_sec=900,
            )
        else:
            cls._run_git_command(
                ["worktree", "add", "-b", expected_branch, str(worktree_path), f"origin/{expected_branch}"],
                cwd=cache_dir,
                timeout_sec=900,
            )
        cls._ensure_repo_branch_matches(worktree_path, expected_branch)
        # 回写实际使用的分支：分支为空按默认分支派生时，调用方从 resolvedBranchName 取真实分支
        if mapping is not None:
            mapping.setdefault("resolvedBranchName", expected_branch)
        return worktree_path

    @staticmethod
    def _persist_worker_streams(workspace_dir: Path, stdout_text: str | None, stderr_text: str | None) -> None:
        """
        将 Worker 的 stdout 和 stderr 记录到任务工作区。
        :param workspace_dir: 任务工作区
        :param stdout_text: 标准输出
        :param stderr_text: 标准错误
        :return: 无
        """
        try:
            workspace_dir.mkdir(parents=True, exist_ok=True)
            (workspace_dir / "worker.stdout.txt").write_text(stdout_text or "", encoding="utf-8")
            (workspace_dir / "worker.stderr.txt").write_text(stderr_text or "", encoding="utf-8")
        except Exception as exc:
            logger.warning(f"写入 Worker 流文件失败: {exc}")

    @staticmethod
    async def _run_worker_process(
        command: list[str],
        resolved_prompt: str,
        cwd: Path,
        env_values: dict[str, str],
        timeout_sec: int,
    ) -> subprocess.CompletedProcess:
        """
        在后台线程中执行 Worker 进程，避免阻塞 Agent 事件循环。
        cwd 统一为 workspace_dir，各工具通过自身参数定位代码目录
        （Codex 用 -C，Claude Code 用 --add-dir）。
        :param command: Worker 命令
        :param resolved_prompt: 发送给 Worker 的提示词
        :param cwd: 工作目录（workspace_dir）
        :param env_values: 执行环境变量
        :param timeout_sec: 超时时间
        :return: 进程执行结果

        实现过程：
        - stdin/stdout/stderr 编码显式指定 UTF-8：text=True 在 Windows 上默认跟随
          系统 ANSI 代码页（简体中文环境为 GBK），提示词中的特殊字符（如不间断
          空格 \xa0）GBK 无法编码会直接 UnicodeEncodeError 崩溃；
        - errors="replace" 兜底：Worker 输出中出现非法字节时不中断，替换为占位符。
        """
        return await asyncio.to_thread(
            subprocess.run,
            command,
            input=resolved_prompt,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            cwd=str(cwd),
            env=env_values,
            timeout=max(timeout_sec, 60),
            **build_hidden_subprocess_kwargs(),
        )

    @staticmethod
    def _read_json_file(path: Path) -> dict[str, Any] | None:
        """
        读取 JSON 文件并转换为字典。
        :param path: JSON 文件路径
        :return: 解析后的字典，失败返回 None
        """
        try:
            if not path.exists():
                return None
            text = path.read_text(encoding="utf-8")
            try:
                payload = json.loads(text)
            except Exception:
                # Codex 的最后消息可能带 ```json 围栏，缓存读取与 Worker 输出解析保持一致。
                payload = TicketAiAnalysisService._extract_json_from_text(text)
            return payload if isinstance(payload, dict) else None
        except Exception:
            return None

    @staticmethod
    def _is_valid_cached_result(payload: dict[str, Any] | None) -> bool:
        """
        判断本地结果是否可作为缓存直接返回。
        :param payload: 结果内容
        :return: 是否可直接复用
        """
        if not isinstance(payload, dict):
            return False
        return any(
            key in payload
            for key in (
                "analysis_result",
                "analysisResult",
                "root_cause",
                "rootCause",
                "analysis_summary",
                "analysisSummary",
            )
        )

    @staticmethod
    def _build_candidate_repo_summary(candidate_report) -> list[dict[str, Any]] | None:
        """
        构建候选仓刷新摘要（回传服务端落执行审计）。
        实现过程：从本次尝试报告逐仓提取 appCode/标题/分支/提交/状态/刷新状态等
        关键字段；单字段截断防超长（reason/notes 最多 200 字符），不回传本地路径，
        服务端始终不需要知道 Agent 文件系统布局。无记录时返回 None。
        :param candidate_report: CandidateRepoService.prepare 的报告对象
        :return: 摘要列表或 None
        """
        records = getattr(candidate_report, "records", None) or ()
        if not records:
            return None
        summary = []
        for item in records:
            summary.append({
                "appCode": str(item.appCode or "")[:100],
                "title": str(item.title or "")[:100],
                "repoUrl": str(item.repoUrl or "")[:300],
                "branch": str(item.branch or "")[:128],
                "commit": str(item.commit or "")[:64],
                "status": str(item.status or "")[:20],
                "fetchStatus": str(item.fetchStatus or "")[:10],
                "fetchedAt": str(item.fetchedAt or "")[:32],
                "fetchNote": str(item.fetchNote or "")[:200],
                "reason": str(item.reason or "")[:200],
            })
        return summary

    @staticmethod
    def _build_repo_resolution_payload(mapping: dict[str, Any]) -> dict[str, Any] | None:
        """
        构建 POS 主仓 ref 解析摘要（回传服务端落任务表与审计）。

        数据源是本任务解析链路回写进 mapping 的 resolved 审计键（与
        request.snapshot.json 落盘同源同口径）；实际分支为空说明解析链路
        未执行到回写点（如极早期失败），返回 None 不带键。
        :param mapping: 仓库映射 dict（含运行时回写的 resolved* 字段）
        :return: 解析摘要 dict 或 None
        """
        resolved_branch = str(mapping.get("resolvedBranchName") or "").strip()
        if not resolved_branch:
            return None
        return {
            # 实际使用的分支名或 tag:<名>，服务端落任务表 resolved_branch_name 展示
            "resolvedBranchName": resolved_branch[:200],
            "resolvedRefType": str(mapping.get("resolvedRefType") or "")[:20],
            "resolvedRefSource": str(mapping.get("resolvedRefSource") or "")[:40],
            "resolvedRefNote": str(mapping.get("resolvedRefNote") or "")[:200],
        }

    @classmethod
    def _load_cached_result(
        cls,
        result_file: Path,
        schema_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """
        读取已完成的分析结果缓存。
        :param result_file: 结果文件路径
        :param schema_payload: 本次任务要求的 JSON Schema
        :return: 缓存结果，失败返回 None
        """
        payload = cls._read_json_file(result_file)
        if not cls._is_valid_cached_result(payload):
            return None
        # 缓存命中前同样先清洗再校验：历史结果可能来自未遵守 schema 的模型输出，
        # 清洗后可通过校验的结果应继续可复用，避免重复消耗模型调用。
        if schema_payload:
            payload, sanitize_actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema_payload)
            if sanitize_actions:
                logger.info(f"AI 分析缓存结果已按 schema 清洗: {sanitize_actions}")
            if not cls._validate_json_schema(payload, schema_payload):
                return None
        return payload

    @staticmethod
    def _acquire_task_lock(lock_file: Path, payload: dict[str, Any]) -> bool:
        """
        尝试获取任务运行锁。
        :param lock_file: 锁文件路径
        :param payload: 锁文件内容
        :return: 是否获取成功
        """
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            with lock_file.open("x", encoding="utf-8") as file_obj:
                file_obj.write(json.dumps(payload, ensure_ascii=False, indent=2))
            return True
        except FileExistsError:
            return False
        except Exception as exc:
            logger.warning(f"创建 AI 分析任务锁失败: {exc}")
            return False

    @staticmethod
    def _refresh_task_lock_heartbeat(lock_file: Path) -> None:
        """
        刷新任务锁心跳时间戳（Worker 存活证明，纯本地文件写）。
        :param lock_file: 锁文件路径
        :return: 无
        """
        try:
            if not lock_file.exists():
                return
            payload = json.loads(lock_file.read_text(encoding="utf-8") or "{}")
            if not isinstance(payload, dict):
                return
            payload["lastHeartbeatAt"] = datetime.now().isoformat()
            lock_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning(f"刷新 AI 分析任务锁心跳失败: {exc}")

    @classmethod
    async def _run_lock_heartbeat(cls, lock_file: Path, interval_sec: float = 15.0) -> None:
        """
        Worker 执行期间周期刷新锁心跳，直到被取消（finally 中随执行结束取消）。
        :param lock_file: 锁文件路径
        :param interval_sec: 心跳间隔秒数
        :return: 无
        """
        try:
            while True:
                await asyncio.sleep(interval_sec)
                await asyncio.to_thread(cls._refresh_task_lock_heartbeat, lock_file)
        except asyncio.CancelledError:
            # 正常取消：Worker 已结束，锁即将释放。
            raise

    @staticmethod
    def _release_task_lock(lock_file: Path) -> None:
        """
        释放任务运行锁。
        :param lock_file: 锁文件路径
        :return: 无
        """
        try:
            if lock_file.exists():
                lock_file.unlink()
        except Exception as exc:
            logger.warning(f"释放 AI 分析任务锁失败: {exc}")

    @staticmethod
    def _parse_iso_datetime(value: Any) -> datetime | None:
        """
        解析 ISO 格式时间字符串。
        :param value: 时间值
        :return: 解析后的时间对象
        """
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value))
        except Exception:
            return None

    @classmethod
    def _is_stale_lock(cls, lock_payload: dict[str, Any] | None, timeout_sec: int) -> bool:
        """
        判断锁文件是否已经过期（可被安全接管）。

        心跳续租优先：锁内有 lastHeartbeatAt 时按心跳判活——Worker 存活期间持续刷新，
        心跳停止超过 max(间隔×4, 60) 秒视为 Worker 已死，锁过期可接管。
        无心跳字段的旧版本锁回退到"启动时间 + 超时×2"的时间窗判定，保持兼容。
        :param lock_payload: 锁文件内容
        :param timeout_sec: 当前任务超时时间
        :return: 是否过期
        """
        if not isinstance(lock_payload, dict):
            return True
        # 新版心跳锁：以最近心跳时间为存活依据。
        heartbeat_at = cls._parse_iso_datetime(lock_payload.get("lastHeartbeatAt"))
        if heartbeat_at:
            # 心跳间隔 15 秒，4 倍窗口容忍单次刷新抖动；下限 60 秒防止过激接管。
            stale_after = max(60.0, 15.0 * 4)
            return (datetime.now() - heartbeat_at).total_seconds() > stale_after
        started_at = cls._parse_iso_datetime(lock_payload.get("startedAt") or lock_payload.get("started_at"))
        if not started_at:
            return True
        stale_after = max(int(timeout_sec or cls.DEFAULT_TIMEOUT_SEC), 60) * 2
        return (datetime.now() - started_at).total_seconds() > stale_after

    @classmethod
    def _is_retryable_download_error(cls, exc: BaseException) -> bool:
        """
        判断整包日志下载异常是否可重试（与服务端日志拉取下载链路同口径）。
        可重试：连接类错误（含 TLS 握手超时）、超时类、传输层错误、HTTP 5xx。
        不重试：HTTP 4xx（地址/权限类问题重试无意义）及其他未知异常。
        :param exc: 下载过程中捕获的异常
        :return: 可重试返回 True
        """
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = getattr(getattr(exc, "response", None), "status_code", 0)
            return 500 <= status_code < 600
        if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException, httpx.TransportError)):
            return True
        return False

    @classmethod
    def _download_archive_sync(cls, url: str, target_path: Path) -> Path | None:
        """
        同步下载日志压缩包到本地工作区（实现体，由 _download_archive 在线程池中调用），
        网络类瞬时故障自动重试。

        实现过程：
        - 最多尝试 1 + DOWNLOAD_MAX_RETRIES 次，仅连接/超时/传输层错误与 HTTP 5xx
          触发重试（TLS 握手超时即属此类，2026-12-15 任务 2082841035029504 实锤）；
        - 每次重试前按退避序列休眠，最后一次失败抛出带 URL 与尝试次数的异常，
          供上层置败消息透出真实失败环节（此前报错只有 _ssl.c:1059 无法定位）；
        - 重试前删除上次尝试的半成品文件，避免残留损坏包被误当作完整归档。
        :param url: 压缩包下载地址
        :param target_path: 本地保存路径
        :return: 保存后的路径，URL 为空返回 None
        """
        if not url.strip():
            return None
        target_path.parent.mkdir(parents=True, exist_ok=True)
        # 按 URL 后缀校正落盘扩展名：日志包真实格式可能是 7z 等，统一 .zip 命名
        # 会误导人工排查；解压分派按魔数识别，不依赖该扩展名。
        url_suffix = Path(url.split("?")[0]).suffix.lower()
        if url_suffix and url_suffix != target_path.suffix.lower():
            target_path = target_path.with_suffix(url_suffix)

        attempts = cls.DOWNLOAD_MAX_RETRIES + 1
        last_exc: BaseException | None = None
        for attempt in range(1, attempts + 1):
            try:
                with httpx.stream("GET", url, timeout=httpx.Timeout(300.0, connect=10.0)) as response:
                    response.raise_for_status()
                    with target_path.open("wb") as file_obj:
                        for chunk in response.iter_bytes():
                            if chunk:
                                file_obj.write(chunk)
                return target_path
            except Exception as exc:
                last_exc = exc
                attempt_left = attempts - attempt
                if attempt_left <= 0 or not cls._is_retryable_download_error(exc):
                    # 非可重试错误或重试耗尽：抛出带上下文的异常，消息注明失败环节与尝试次数
                    raise RuntimeError(
                        f"日志压缩包下载失败（第 {attempt}/{attempts} 次尝试，URL: {url}）：{exc}"
                    ) from exc
                # 清理本次半成品，防止下次尝试前残留损坏文件
                try:
                    target_path.unlink(missing_ok=True)
                except OSError:
                    pass
                backoff = cls.DOWNLOAD_RETRY_BACKOFF_SECONDS[
                    min(attempt - 1, len(cls.DOWNLOAD_RETRY_BACKOFF_SECONDS) - 1)
                ]
                logger.warning(
                    f"整包日志下载失败将重试: attempt={attempt}/{attempts}, backoff={backoff}s, "
                    f"url={url}, error={exc}"
                )
                time.sleep(backoff)
        # 循环正常退出不可能到达（最后一次失败必 raise），兜底防逻辑漏洞
        raise RuntimeError(f"日志压缩包下载失败（重试耗尽，URL: {url}）：{last_exc}")

    @staticmethod
    async def _download_archive(url: str, target_path: Path) -> Path | None:
        """
        下载日志压缩包到本地工作区（异步门面），内部含网络瞬时故障自动重试。

        同步 HTTP 流式下载最长可达 300 秒（重试可再叠加退避耗时），必须放入
        线程池执行，否则会阻塞 Agent 事件循环导致心跳停发、被服务端误判离线。
        :param url: 压缩包下载地址
        :param target_path: 本地保存路径
        :return: 保存后的路径，URL 为空返回 None；下载失败抛 RuntimeError（由任务主 try 捕获置败）
        """
        return await asyncio.to_thread(TicketAiAnalysisService._download_archive_sync, url, target_path)

    @staticmethod
    def _resolve_log_cache_paths(
        workspace_root: Path,
        ticket_id: int,
        log_record_id: int,
        source_key: str,
    ) -> tuple[Path, Path, Path]:
        """
        根据工单、日志记录和日志来源生成 Agent 本地固定缓存路径。

        :param workspace_root: AI 工作区根目录
        :param ticket_id: 工单ID
        :param log_record_id: 日志拉取记录ID
        :param source_key: 日志来源标识（本地归档路径或下载地址）
        :return: 压缩包缓存路径、解压目录、缓存元数据路径
        """
        source_hash = hashlib.sha256(source_key.encode("utf-8")).hexdigest()[:16]
        cache_dir = (
            workspace_root
            / "log_cache"
            / f"ticket_{ticket_id}"
            / f"log_pull_{log_record_id}"
            / source_hash
        )
        return cache_dir / "source_logs.zip", cache_dir / "source_logs", cache_dir / "cache_manifest.json"

    @classmethod
    def _load_log_archive_cache(
        cls,
        cache_manifest_path: Path,
        source_key: str,
        archive_path: Path,
        extract_dir: Path,
    ) -> list[str]:
        """
        校验并读取已完成的日志缓存。

        :param cache_manifest_path: 缓存元数据文件路径
        :param source_key: 本次日志来源标识
        :param archive_path: 本次可用压缩包路径
        :param extract_dir: 缓存解压目录
        :return: 已缓存的解压文件相对路径；无可用缓存时返回空列表
        """
        manifest = cls._read_json_file(cache_manifest_path)
        if not manifest or str(manifest.get("sourceKey") or "") != source_key:
            return []
        if not archive_path.is_file() or archive_path.stat().st_size <= 0 or not extract_dir.is_dir():
            return []
        extracted_files = [
            str(path.relative_to(extract_dir))
            for path in extract_dir.rglob("*")
            if path.is_file()
        ]
        return extracted_files

    @staticmethod
    def _resolve_existing_local_archive(storage_path: str) -> Path | None:
        """
        解析 Agent 当前机器可直接访问的日志归档文件。

        :param storage_path: 服务端记录的归档路径
        :return: 存在且非空的本地归档文件；当前机器不可访问时返回 None
        """
        if not storage_path:
            return None
        try:
            archive_path = Path(storage_path).expanduser()
            if archive_path.is_file() and archive_path.stat().st_size > 0:
                return archive_path
        except OSError:
            return None
        return None

    # 常见压缩格式的文件头魔数（zip 系列含空包 EOCD 头）
    MAGIC_ZIP = (b"PK\x03\x04", b"PK\x05\x06")
    MAGIC_7Z = b"7z\xbc\xaf\x27\x1c"
    MAGIC_RAR = b"Rar!"
    MAGIC_GZ = b"\x1f\x8b"
    MAGIC_BZ2 = b"BZh"
    MAGIC_XZ = b"\xfd7zXZ\x00"

    @staticmethod
    def _detect_archive_kind(archive_path: Path) -> str:
        """
        按文件头魔数识别压缩包真实格式。

        日志包下载落盘统一命名为 source_logs.zip，真实格式可能与后缀不一致
        （如 POC 端产出 7z 包），仅按后缀分派会误用 zipfile 解压 7z 报
        File is not a zip file，因此解压前先读文件头识别真实格式。
        :param archive_path: 压缩包路径
        :return: 格式标识（zip/7z/rar/tar/gz/bz2/xz），无法识别返回空字符串
        """
        try:
            with archive_path.open("rb") as file_obj:
                header = file_obj.read(8)
        except OSError:
            return ""
        if header.startswith(TicketAiAnalysisService.MAGIC_ZIP):
            return "zip"
        if header.startswith(TicketAiAnalysisService.MAGIC_7Z):
            return "7z"
        if header.startswith(TicketAiAnalysisService.MAGIC_RAR):
            return "rar"
        if header.startswith(TicketAiAnalysisService.MAGIC_GZ):
            return "gz"
        if header.startswith(TicketAiAnalysisService.MAGIC_BZ2):
            return "bz2"
        if header.startswith(TicketAiAnalysisService.MAGIC_XZ):
            return "xz"
        # tar 无文件头魔数：ustar 标识位于偏移 257，单独校验
        try:
            with archive_path.open("rb") as file_obj:
                file_obj.seek(257)
                if file_obj.read(5) == b"ustar":
                    return "tar"
        except OSError:
            pass
        return ""

    @staticmethod
    def _extract_with_7z_fallback(archive_path: Path, extract_dir: Path) -> list[str]:
        """
        7z 兜底解压：先尝试 py7zr（不依赖后缀），失败后走系统 7z 命令（支持 rar 等格式）。
        :param archive_path: 压缩包路径
        :param extract_dir: 解压目录
        :return: 解压后的文件相对路径列表
        """
        try:
            return TicketAiAnalysisService._extract_7z(archive_path, extract_dir)
        except Exception as exc:
            logger.warning(f"py7zr 解压失败，fallback 到系统 7z，archive={archive_path}，reason={exc}")
            return TicketAiAnalysisService._extract_by_system_7z(archive_path, extract_dir)

    @staticmethod
    def _extract_archive_sync(archive_path: Path, extract_dir: Path) -> list[str]:
        """
        同步解压日志压缩包到工作区目录（实现体，由 _extract_archive 在线程池中调用）。
        支持 zip / 7z / rar / tar / tar.gz / tgz / bz2 / xz / gz 等常见格式。

        落盘文件名固定为 source_logs.zip，真实格式可能与后缀不一致，
        因此解压分派以魔数识别结果优先，识别失败再按后缀兜底。
        :param archive_path: 压缩包路径
        :param extract_dir: 解压目录
        :return: 解压后的文件相对路径列表
        """
        extract_dir.mkdir(parents=True, exist_ok=True)
        kind = TicketAiAnalysisService._detect_archive_kind(archive_path)
        if kind == "zip":
            # zip 分支保留 7z 兜底：防止魔数边界误判导致 zipfile 报错后任务直接失败
            try:
                return TicketAiAnalysisService._extract_zip(archive_path, extract_dir)
            except Exception as exc:
                logger.warning(f"zip 解压失败，兜底 7z 解压，archive={archive_path}，reason={exc}")
                return TicketAiAnalysisService._extract_with_7z_fallback(archive_path, extract_dir)
        if kind == "7z":
            return TicketAiAnalysisService._extract_7z(archive_path, extract_dir)
        if kind == "rar":
            # py7zr 不支持 rar，直接走系统 7z 命令
            return TicketAiAnalysisService._extract_by_system_7z(archive_path, extract_dir)
        if kind == "tar":
            return TicketAiAnalysisService._extract_tar(archive_path, extract_dir)
        if kind == "gz":
            # gz 可能是 tar.gz：优先按 tar 解压，失败退回单文件 gzip 解压
            if tarfile.is_tarfile(archive_path):
                return TicketAiAnalysisService._extract_tar(archive_path, extract_dir)
            return TicketAiAnalysisService._extract_gz(archive_path, extract_dir)
        if kind == "bz2":
            return TicketAiAnalysisService._extract_bz2(archive_path, extract_dir)
        if kind == "xz":
            return TicketAiAnalysisService._extract_xz(archive_path, extract_dir)
        # 魔数未识别（如空文件、罕见格式头）时退回按后缀分派，保持旧行为
        name = archive_path.name.lower()
        if name.endswith(".zip"):
            return TicketAiAnalysisService._extract_zip(archive_path, extract_dir)
        if tarfile.is_tarfile(archive_path):
            return TicketAiAnalysisService._extract_tar(archive_path, extract_dir)
        if name.endswith(".gz"):
            return TicketAiAnalysisService._extract_gz(archive_path, extract_dir)
        if name.endswith(".bz2"):
            return TicketAiAnalysisService._extract_bz2(archive_path, extract_dir)
        if name.endswith(".xz"):
            return TicketAiAnalysisService._extract_xz(archive_path, extract_dir)
        return TicketAiAnalysisService._extract_with_7z_fallback(archive_path, extract_dir)

    @staticmethod
    async def _extract_archive(archive_path: Path, extract_dir: Path) -> list[str]:
        """
        解压日志压缩包到工作区目录（异步门面）。

        解压属于 CPU/磁盘密集操作，大包可达分钟级，必须放入线程池执行，
        否则会阻塞 Agent 事件循环导致心跳停发、被服务端误判离线。
        :param archive_path: 压缩包路径
        :param extract_dir: 解压目录
        :return: 解压后的文件相对路径列表
        """
        return await asyncio.to_thread(TicketAiAnalysisService._extract_archive_sync, archive_path, extract_dir)

    @staticmethod
    def _extract_zip(archive_path: Path, extract_dir: Path) -> list[str]:
        extracted_files: list[str] = []
        with zipfile.ZipFile(archive_path, "r") as zip_ref:
            for member in zip_ref.namelist():
                if member.endswith("/"):
                    continue
                zip_ref.extract(member, extract_dir)
                extracted_files.append(member)
        return extracted_files

    @staticmethod
    def _extract_7z(archive_path: Path, extract_dir: Path) -> list[str]:
        extracted_files: list[str] = []
        with py7zr.SevenZipFile(archive_path, "r") as archive:
            archive.extractall(path=extract_dir)
            extracted_files = archive.getnames()
        return [f for f in extracted_files if not f.endswith("/")]

    @staticmethod
    def _extract_tar(archive_path: Path, extract_dir: Path) -> list[str]:
        extracted_files: list[str] = []
        with tarfile.open(archive_path) as archive:
            for member in archive.getmembers():
                if member.isdir() or member.issym():
                    continue
                archive.extract(member, extract_dir)
                extracted_files.append(member.name)
        return extracted_files

    @staticmethod
    def _extract_gz(archive_path: Path, extract_dir: Path) -> list[str]:
        output_name = archive_path.with_suffix("").name
        output_path = extract_dir / output_name
        with gzip.open(archive_path, "rb") as source, output_path.open("wb") as target:
            shutil.copyfileobj(source, target)
        return [output_name]

    @staticmethod
    def _extract_bz2(archive_path: Path, extract_dir: Path) -> list[str]:
        output_name = archive_path.with_suffix("").name
        output_path = extract_dir / output_name
        with bz2.open(archive_path, "rb") as source, output_path.open("wb") as target:
            shutil.copyfileobj(source, target)
        return [output_name]

    @staticmethod
    def _extract_xz(archive_path: Path, extract_dir: Path) -> list[str]:
        output_name = archive_path.with_suffix("").name
        output_path = extract_dir / output_name
        with lzma.open(archive_path, "rb") as source, output_path.open("wb") as target:
            shutil.copyfileobj(source, target)
        return [output_name]

    @staticmethod
    def _extract_by_system_7z(archive_path: Path, extract_dir: Path) -> list[str]:
        """使用系统 7z 命令解压（兜底方案，支持 rar 等 py7zr 不支持的格式）。"""
        executable = shutil.which("7z") or shutil.which("7z.exe")
        if not executable:
            raise RuntimeError("当前环境未找到 7z 命令行工具，无法解压该格式压缩包")
        process = subprocess.run(
            [executable, "x", "-y", f"-o{extract_dir}", str(archive_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            **build_hidden_subprocess_kwargs(),
        )
        if process.returncode != 0:
            raise RuntimeError(process.stderr.strip() or process.stdout.strip() or "7z 解压失败")
        # 扫描解压后的非目录文件列表
        extracted: list[str] = []
        for root, _dirs, files in os.walk(extract_dir):
            for file in files:
                abs_path = os.path.join(root, file)
                extracted.append(os.path.relpath(abs_path, extract_dir))
        return extracted

    @classmethod
    def _build_log_digest_keywords(cls, ticket: dict[str, Any], context_payload: dict[str, Any]) -> list[str]:
        """
        从工单和日志提示中提取日志预筛选关键词。
        :param ticket: 工单信息
        :param context_payload: AI 上下文
        :return: 去重后的关键词列表
        """
        source_log_pull = context_payload.get("sourceLogPull") if isinstance(context_payload, dict) else {}
        log_hints = (
            ticket.get("extraData", {}).get("log_pull_hints")
            if isinstance(ticket.get("extraData"), dict)
            else {}
        ) or {}
        text_sources = [
            ticket.get("ticketNo"),
            ticket.get("ticket_no"),
            ticket.get("title"),
            ticket.get("description"),
            context_payload.get("extraInstruction") if isinstance(context_payload, dict) else "",
            source_log_pull.get("contentSummary") if isinstance(source_log_pull, dict) else "",
            log_hints.get("storeId") if isinstance(log_hints, dict) else "",
            log_hints.get("posNo") if isinstance(log_hints, dict) else "",
            log_hints.get("modifyTime") if isinstance(log_hints, dict) else "",
        ]
        default_keywords = [
            "error",
            "exception",
            "fail",
            "failed",
            "timeout",
            "payment",
            "pay",
            "nets",
            "cash",
            "withdrawal",
            "duplicate",
            "reversal",
            "refund",
            "receipt",
            "terminal",
            "ref.no",
            "transaction",
            "offline",
        ]
        candidates: list[str] = []
        for value in text_sources:
            text = str(value or "")
            candidates.extend(re.findall(r"[A-Za-z0-9][A-Za-z0-9._:-]{2,}", text))
        candidates.extend(default_keywords)
        seen: set[str] = set()
        keywords: list[str] = []
        for item in candidates:
            normalized = str(item or "").strip().lower()
            if len(normalized) < 3 or normalized in seen:
                continue
            seen.add(normalized)
            keywords.append(normalized)
        return keywords[:80]

    @classmethod
    def _read_log_lines(cls, file_path: Path) -> list[str]:
        """
        读取日志文件行，兼容常见编码并忽略坏字符。
        :param file_path: 日志文件路径
        :return: 日志行列表
        """
        for encoding in ("utf-8", "gbk", "latin-1"):
            try:
                return file_path.read_text(encoding=encoding, errors="ignore").splitlines()
            except Exception:
                continue
        return []

    @staticmethod
    def _parse_context_datetime(value: Any) -> datetime | None:
        """
        解析上下文中的日志时间。
        :param value: 时间值
        :return: datetime，无法解析时返回 None
        """
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if not text:
            return None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(text[: len(fmt)], fmt)
            except Exception:
                continue
        try:
            return datetime.fromisoformat(text)
        except Exception:
            return None

    @classmethod
    def _extract_window_logs_sync(
        cls,
        *,
        extract_dir: Path,
        extracted_files: list[str],
        begin_time: datetime | None,
        end_time: datetime | None,
        max_chars: int = 800000,
    ) -> dict[str, Any]:
        """
        同步从解压目录中按时间窗口截取日志正文（实现体，由 _extract_window_logs 在线程池中调用）。
        :param extract_dir: 解压目录
        :param extracted_files: 解压文件相对路径
        :param begin_time: 开始时间
        :param end_time: 结束时间
        :param max_chars: 最大字符数
        :return: 截取结果
        """
        content_parts: list[str] = []
        matched_entries = 0
        current_chars = 0
        for relative_name in extracted_files:
            lowered_name = str(relative_name or "").lower()
            if ".log" not in lowered_name:
                continue
            file_path = extract_dir / relative_name
            lines = cls._read_log_lines(file_path)
            if not lines:
                continue
            current_lines: list[str] = []
            current_timestamp: datetime | None = None

            def flush_entry() -> None:
                nonlocal matched_entries, current_chars
                if not current_lines or current_timestamp is None:
                    return
                if begin_time and current_timestamp < begin_time:
                    return
                if end_time and current_timestamp > end_time:
                    return
                entry_text = "\n".join(current_lines)
                if not entry_text.strip():
                    return
                separator_length = 2 if content_parts else 0
                projected_length = current_chars + len(entry_text) + separator_length
                if projected_length > max_chars:
                    return
                content_parts.append(entry_text)
                matched_entries += 1
                current_chars = projected_length

            for line in lines:
                match = cls.TIMESTAMP_PATTERN.match(line)
                if match:
                    flush_entry()
                    try:
                        current_timestamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S,%f")
                    except Exception:
                        current_timestamp = None
                    current_lines = [f"[{Path(relative_name).name}]{line}"] if current_timestamp else []
                    continue
                if current_lines:
                    current_lines.append(line)
            flush_entry()
        full_text = "\n\n".join(content_parts)
        return {
            "text": full_text,
            "matchedEntries": matched_entries,
            "charCount": len(full_text),
            "truncated": bool(current_chars >= max_chars),
            "beginTime": begin_time.isoformat() if begin_time else "",
            "endTime": end_time.isoformat() if end_time else "",
            "maxChars": max_chars,
        }

    @classmethod
    async def _extract_window_logs(
        cls,
        *,
        extract_dir: Path,
        extracted_files: list[str],
        begin_time: datetime | None,
        end_time: datetime | None,
        max_chars: int = 800000,
    ) -> dict[str, Any]:
        """
        从解压目录中按时间窗口截取日志正文（异步门面）。

        全量逐文件读取 + 逐行正则扫描属于 CPU/磁盘密集操作，日志包大时可达
        秒级到分钟级，必须放入线程池执行，否则会阻塞 Agent 事件循环导致
        心跳停发、被服务端误判离线。
        """
        return await asyncio.to_thread(
            cls._extract_window_logs_sync,
            extract_dir=extract_dir,
            extracted_files=extracted_files,
            begin_time=begin_time,
            end_time=end_time,
            max_chars=max_chars,
        )

    @classmethod
    def _build_log_digest_sync(
        cls,
        *,
        extract_dir: Path,
        extracted_files: list[str],
        ticket: dict[str, Any],
        context_payload: dict[str, Any],
        digest_path: Path,
    ) -> dict[str, Any]:
        """
        同步从整包日志中生成受控大小的 AI 摘要（实现体，由 _build_log_digest 在线程池中调用）。
        :param extract_dir: 解压目录
        :param extracted_files: 解压出的相对文件列表
        :param ticket: 工单信息
        :param context_payload: AI 上下文
        :param digest_path: 摘要文件路径
        :return: 摘要元数据
        """
        keywords = cls._build_log_digest_keywords(ticket, context_payload)
        keyword_tuple = tuple(keywords)
        digest_parts: list[str] = [
            "# AI 日志预筛选摘要",
            "",
            "说明：本文件由 Agent 从完整日志包中按工单关键词、错误关键词和支付关键词预筛选生成。",
            "digest 模式可优先基于本摘要分析；hybrid 模式下本摘要只作为定位索引，仍必须检索 source_logs 原始日志。",
            "",
            f"关键词：{', '.join(keywords[:60])}",
            "",
            "## 文件清单",
        ]
        total_size = 0
        matched_files = 0
        matched_lines = 0
        for relative_name in extracted_files:
            file_path = extract_dir / relative_name
            if not file_path.exists() or not file_path.is_file():
                continue
            try:
                total_size += file_path.stat().st_size
                digest_parts.append(f"- {relative_name} ({file_path.stat().st_size} bytes)")
            except Exception:
                digest_parts.append(f"- {relative_name}")
        digest_parts.append("")
        digest_parts.append("## 命中片段")

        for relative_name in extracted_files:
            file_path = extract_dir / relative_name
            if not file_path.exists() or not file_path.is_file():
                continue
            lowered_name = relative_name.lower()
            if not any(marker in lowered_name for marker in (".log", "fault", "error", "request")):
                continue
            lines = cls._read_log_lines(file_path)
            if not lines:
                continue
            file_matches = 0
            used_line_indexes: set[int] = set()
            file_blocks: list[str] = []
            for index, line in enumerate(lines):
                lowered_line = line.lower()
                if not any(keyword in lowered_line for keyword in keyword_tuple):
                    continue
                start = max(0, index - cls.DEFAULT_LOG_DIGEST_CONTEXT_LINES)
                end = min(len(lines), index + cls.DEFAULT_LOG_DIGEST_CONTEXT_LINES + 1)
                block_lines: list[str] = []
                for line_index in range(start, end):
                    if line_index in used_line_indexes:
                        continue
                    used_line_indexes.add(line_index)
                    line_text = lines[line_index]
                    if len(line_text) > cls.DEFAULT_LOG_DIGEST_MAX_LINE_CHARS:
                        line_text = f"{line_text[:cls.DEFAULT_LOG_DIGEST_MAX_LINE_CHARS]} ...<line truncated>"
                    block_lines.append(f"{line_index + 1}: {line_text}")
                if block_lines:
                    file_matches += 1
                    matched_lines += len(block_lines)
                    file_blocks.append("\n".join(block_lines))
                if file_matches >= cls.DEFAULT_LOG_DIGEST_MAX_MATCHES_PER_FILE:
                    break
            if not file_blocks:
                continue
            matched_files += 1
            digest_parts.append("")
            digest_parts.append(f"### {relative_name}")
            digest_parts.extend(file_blocks)
            digest_text = "\n".join(digest_parts)
            if len(digest_text) >= cls.DEFAULT_LOG_DIGEST_MAX_CHARS:
                digest_parts.append(
                    f"\n... 摘要已达到 {cls.DEFAULT_LOG_DIGEST_MAX_CHARS} 字符上限，后续日志未继续写入 ...\n"
                )
                break

        digest_text = "\n".join(digest_parts)
        if len(digest_text) > cls.DEFAULT_LOG_DIGEST_MAX_CHARS:
            digest_text = digest_text[: cls.DEFAULT_LOG_DIGEST_MAX_CHARS] + "\n... 摘要已截断 ...\n"
        digest_path.write_text(digest_text, encoding="utf-8")
        return {
            "digestPath": str(digest_path),
            "digestCharCount": len(digest_text),
            "maxDigestChars": cls.DEFAULT_LOG_DIGEST_MAX_CHARS,
            "keywordCount": len(keywords),
            "matchedFiles": matched_files,
            "matchedLines": matched_lines,
            "sourceTotalBytes": total_size,
        }

    @classmethod
    async def _build_log_digest(
        cls,
        *,
        extract_dir: Path,
        extracted_files: list[str],
        ticket: dict[str, Any],
        context_payload: dict[str, Any],
        digest_path: Path,
    ) -> dict[str, Any]:
        """
        从整包日志中生成受控大小的 AI 摘要（异步门面）。

        全量逐文件读取 + 关键词扫描属于 CPU/磁盘密集操作，日志包大时可达
        秒级到分钟级，必须放入线程池执行，否则会阻塞 Agent 事件循环导致
        心跳停发、被服务端误判离线。
        """
        return await asyncio.to_thread(
            cls._build_log_digest_sync,
            extract_dir=extract_dir,
            extracted_files=extracted_files,
            ticket=ticket,
            context_payload=context_payload,
            digest_path=digest_path,
        )

    @staticmethod
    def _extract_stderr_context(
        stderr_text: str | None,
        keywords: tuple[str, ...] = (
            "openai_error",
            "bad_response_status_code",
            "invalid_request_error",
            "stream disconnected",
            "error sending request",
            "concurrency limit exceeded",
        ),
    ) -> str:
        """
        从 stderr 中提取更长上下文。
        :param stderr_text: 标准错误
        :param keywords: 关键词列表
        :return: 摘要文本
        """
        if not stderr_text:
            return ""
        lines = [line.rstrip() for line in str(stderr_text).splitlines() if line.strip()]
        if not lines:
            return ""
        lowered_keywords = tuple(keyword.lower() for keyword in keywords)
        matched_windows: list[str] = []
        for idx, line in enumerate(lines):
            lower_line = line.strip().lower()
            if any(keyword in lower_line for keyword in lowered_keywords):
                start = max(0, idx - 2)
                end = min(len(lines), idx + 11)
                window = [
                    re.sub(r"\s+", " ", item.strip())
                    for item in lines[start:end]
                    if item.strip() not in {"{", "}", "[", "]"}
                ]
                if window:
                    matched_windows.extend(window)
        if matched_windows:
            # Codex 会把检索到的业务日志也写入 stderr，这里只返回命中的错误窗口，避免污染工单错误摘要。
            return " | ".join(dict.fromkeys(matched_windows))[:4000]
        tail_lines = [
            re.sub(r"\s+", " ", item.strip())
            for item in lines[-20:]
            if item.strip() not in {"{", "}", "[", "]"}
        ]
        return " | ".join(tail_lines)[:4000] if tail_lines else ""

    @staticmethod
    def _summarize_worker_error(stderr_text: str | None, stdout_text: str | None, default_message: str) -> str:
        """
        提取 Worker 失败摘要。
        :param stderr_text: 标准错误
        :param stdout_text: 标准输出
        :param default_message: 默认消息
        :return: 失败摘要
        """
        for raw_text in (stderr_text, stdout_text):
            if not raw_text:
                continue
            lines = [line.rstrip() for line in str(raw_text).splitlines() if line.strip()]
            if not lines:
                continue
            error_context = TicketAiAnalysisService._extract_stderr_context(str(raw_text))
            if error_context:
                return error_context
            tail_lines = [
                re.sub(r"\s+", " ", item.strip())
                for item in lines[-20:]
                if item.strip() not in {"{", "}", "[", "]"}
            ]
            if tail_lines:
                return " | ".join(tail_lines)[:4000]
        return default_message

    @staticmethod
    def _find_worker_error_line(text: str | None, markers: tuple[str, ...]) -> str:
        """
        从 Worker 输出中提取明确的系统错误行，不将工单正文中的普通 Error 文本当作异常。
        :param text: Worker 标准输出或标准错误
        :param markers: 允许识别的系统错误标记
        :return: 错误行，未找到时返回空字符串
        """
        if not text:
            return ""
        lowered_markers = tuple(marker.lower() for marker in markers)
        for line in reversed(str(text).splitlines()):
            normalized_line = re.sub(r"\s+", " ", line.strip())
            lowered_line = normalized_line.lower()
            if normalized_line and any(marker in lowered_line for marker in lowered_markers):
                return normalized_line[:4000]
        return ""

    # Claude Code --output-format json 失败结果中 api_error_status 到平台错误码的映射。
    # 网关 403（模型无权限）与 404（模型不存在/伪装）是两类不同问题，需要分开报告。
    CLAUDE_API_ERROR_CODE_MAP: dict[Any, str] = {
        401: "AI_PROVIDER_AUTH_FAILED",
        403: "AI_PROVIDER_ACCESS_DENIED",
        404: "AI_PROVIDER_MODEL_NOT_FOUND",
        429: "AI_PROVIDER_QUOTA_EXCEEDED",
    }

    # Codex turn.failed 错误文本到平台错误码的识别规则（子串匹配，小写比较）。
    # 与 claude 侧 api_error_status 映射对齐：上游限流（429）应报告为配额问题，
    # 而不是笼统的"接口返回异常"（生产场景 INC00002098632）。
    CODEX_TURN_FAILED_QUOTA_MARKERS: tuple[str, ...] = (
        "429",
        "too many requests",
        "rate limit",
        "quota exceeded",
    )

    @classmethod
    def _extract_claude_error_payload(
        cls,
        stdout_text: str | None,
        return_code: int | None,
    ) -> dict[str, Any] | None:
        """
        解析 Claude Code --output-format json 的失败结果报文。

        Claude 执行器退出码非零时，stdout 是单行 JSON，其中 result 字段是面向
        用户的错误描述（如 "There's an issue with the selected model (xxx)"）、
        api_error_status 是网关 HTTP 状态码、terminal_reason 是 CLI 侧终止原因。
        这些结构化信息此前未被利用，失败只报告"非零退出码: 1"。这里优先解析
        该报文产出具体错误；解析不出或不是错误结果时返回 None，交由原关键词
        分类逻辑兜底。
        :param stdout_text: Worker 标准输出
        :param return_code: Worker 进程退出码
        :return: 错误码、错误信息、退出码和诊断信息，非失败报文返回 None
        """
        if not stdout_text or not stdout_text.strip():
            return None
        claude_payload = cls._extract_json_from_text(stdout_text)
        if not isinstance(claude_payload, dict) or not claude_payload.get("is_error"):
            return None
        error_message = str(claude_payload.get("result") or "").strip()
        api_error_status = claude_payload.get("api_error_status")
        terminal_reason = str(claude_payload.get("terminal_reason") or "").strip()
        if not error_message:
            # 无 result 文本时退化为带状态码的短描述，保证信息不为空。
            error_message = f"Claude Worker 报告执行错误(api_error_status={api_error_status or 'unknown'})"
        # api_error_status 可能是 int 或数字字符串，统一按值映射。
        mapped_code = cls.CLAUDE_API_ERROR_CODE_MAP.get(api_error_status)
        if not mapped_code and isinstance(api_error_status, str) and api_error_status.isdigit():
            mapped_code = cls.CLAUDE_API_ERROR_CODE_MAP.get(int(api_error_status))
        error_code = mapped_code or "AI_PROVIDER_REQUEST_FAILED"
        diagnostics: list[dict[str, Any]] = [
            {
                "code": "AI_WORKER_API_ERROR",
                "severity": "error",
                "message": (
                    f"api_error_status={api_error_status if api_error_status is not None else 'none'}, "
                    f"terminal_reason={terminal_reason or 'none'}"
                ),
            }
        ]
        return {
            "error_code": error_code,
            "error_message": error_message[:4000],
            "worker_exit_code": return_code,
            "diagnostics": diagnostics,
        }

    @classmethod
    def _extract_codex_turn_failed_error(
        cls,
        stdout_text: str | None,
        return_code: int | None,
    ) -> dict[str, Any] | None:
        """
        扫描 Codex --json 事件流中的 turn.failed 事件，提取其错误描述。

        Codex 事件流每行一个 JSON 事件，turn.failed 携带结构化 error.message
        （如 "该模型始终思考，不支持关闭思考；请使用 low、high 或 max"）。
        此前靠 "stream disconnected" 关键词碰巧命中，不稳定；这里直接解析事件，
        命中即返回具体错误。未找到 turn.failed 时返回 None 交由原分类兜底。
        :param stdout_text: Worker 标准输出（JSONL 事件流文本）
        :param return_code: Worker 进程退出码
        :return: 错误码、错误信息、退出码，无 turn.failed 事件返回 None
        """
        if not stdout_text or not stdout_text.strip():
            return None
        # 从后往前找最后一条 turn.failed（多次失败以最后一次为准）。
        for line in reversed(stdout_text.splitlines()):
            line_text = line.strip()
            if not line_text or '"turn.failed"' not in line_text:
                continue
            try:
                event = json.loads(line_text)
            except Exception:
                continue
            if not isinstance(event, dict) or event.get("type") != "turn.failed":
                continue
            error_field = event.get("error")
            if not isinstance(error_field, (dict, str)):
                continue
            error_message = ""
            if isinstance(error_field, dict):
                error_message = str(error_field.get("message") or "").strip()
            elif isinstance(error_field, str):
                error_message = error_field.strip()
            if not error_message:
                continue
            # 上游限流（429/ Too Many Requests）映射为配额错误码，与 claude 侧
            # api_error_status=429 的归类对齐，避免笼统的"接口返回异常"。
            lowered_error = error_message.lower()
            error_code = (
                "AI_PROVIDER_QUOTA_EXCEEDED"
                if any(marker in lowered_error for marker in cls.CODEX_TURN_FAILED_QUOTA_MARKERS)
                else "AI_PROVIDER_REQUEST_FAILED"
            )
            return {
                "error_code": error_code,
                "error_message": error_message[:4000],
                "worker_exit_code": return_code,
                "diagnostics": [],
            }
        return None

    @staticmethod
    def _extract_stderr_tail(stderr_text: str | None, max_chars: int = 800) -> str:
        """
        提取 Worker 标准错误尾部的非空行摘要。

        CLI 的真实告警（schema strict mode、unrecognized_model 等）通常出现在
        stderr 尾部；失败诊断只回传头部或单行会丢信息。按行从后往前收集非空
        内容，超出长度上限时保留靠后（更新）的内容。
        :param stderr_text: Worker 标准错误全文
        :param max_chars: 摘要最大字符数
        :return: 归一化后的 stderr 尾部摘要，无有效内容时返回空字符串
        """
        if not stderr_text or not stderr_text.strip():
            return ""
        collected: list[str] = []
        used = 0
        for raw_line in reversed(stderr_text.splitlines()):
            normalized_line = re.sub(r"\s+", " ", raw_line.strip())
            if not normalized_line or normalized_line in {"{", "}", "[", "]"}:
                continue
            collected.append(normalized_line)
            used += len(normalized_line) + 1
            if used >= max_chars:
                break
        if not collected:
            return ""
        collected.reverse()
        summary = " | ".join(collected)
        # 超长时从头部截断，保留靠后的内容（越靠后越接近终止现场）。
        return summary[-max_chars:]

    @classmethod
    def _classify_worker_failure(
        cls,
        stderr_text: str | None,
        stdout_text: str | None,
        return_code: int | None,
        provider_type: str | None = None,
    ) -> dict[str, Any]:
        """
        将 Worker 的明确系统错误转换为稳定错误码和错误信息。
        优先解析结构化错误报文（claude 单行 JSON / codex turn.failed 事件），
        解析不出时回退到原关键词匹配分类。
        :param stderr_text: Worker 标准错误
        :param stdout_text: Worker 标准输出
        :param return_code: Worker 进程退出码
        :param provider_type: Provider 类型（claude/codex），用于选择结构化解析器
        :return: 错误码、错误信息、退出码和诊断信息
        """
        # 结构化解析最优先：claude 的失败报文带 api_error_status/result 描述，
        # codex 的事件流带 turn.failed.error.message，都比关键词匹配更准确。
        if provider_type == "claude":
            claude_failure = cls._extract_claude_error_payload(stdout_text, return_code)
            if claude_failure:
                return claude_failure
        elif provider_type == "codex":
            codex_failure = cls._extract_codex_turn_failed_error(stdout_text, return_code)
            if codex_failure:
                return codex_failure

        combined_text = "\n".join(item for item in (stderr_text, stdout_text) if item)
        diagnostics: list[dict[str, Any]] = []
        permission_line = cls._find_worker_error_line(
            combined_text,
            ("permissiondenied", "permission denied", "access is denied", "拒绝访问"),
        )
        if permission_line:
            diagnostics.append(
                {
                    "code": "AI_WORKER_PERMISSION_DENIED",
                    "severity": "warning",
                    "message": permission_line,
                }
            )

        # 配额错误优先级高于本地日志告警，避免 PermissionDenied 覆盖真正的终止原因。
        quota_line = cls._find_worker_error_line(
            combined_text,
            ("allocated quota exceeded", "quota exceeded", "token limit"),
        )
        if quota_line:
            return {
                "error_code": "AI_PROVIDER_QUOTA_EXCEEDED",
                "error_message": quota_line,
                "worker_exit_code": return_code,
                "diagnostics": diagnostics,
            }

        auth_line = cls._find_worker_error_line(
            combined_text,
            ("401 unauthorized", "unauthorized", "authentication failed", "invalid api key"),
        )
        if auth_line:
            return {
                "error_code": "AI_PROVIDER_AUTH_FAILED",
                "error_message": auth_line,
                "worker_exit_code": return_code,
                "diagnostics": diagnostics,
            }

        if permission_line:
            return {
                "error_code": "AI_WORKER_PERMISSION_DENIED",
                "error_message": permission_line,
                "worker_exit_code": return_code,
                "diagnostics": diagnostics,
            }

        provider_line = cls._find_worker_error_line(
            combined_text,
            (
                "bad_response_status_code",
                "invalid_request_error",
                "error sending request",
                "stream disconnected",
            ),
        )
        if provider_line:
            return {
                "error_code": "AI_PROVIDER_REQUEST_FAILED",
                "error_message": provider_line,
                "worker_exit_code": return_code,
                "diagnostics": diagnostics,
            }

        return {
            "error_code": "AI_WORKER_EXIT_NONZERO",
            "error_message": f"AI Worker 返回非零退出码: {return_code}",
            "worker_exit_code": return_code,
            "diagnostics": diagnostics,
        }

    @staticmethod
    def _normalize_worker_failure_message(message: str) -> str:
        """
        将 Codex/模型侧错误归一为面向业务的失败说明。
        :param message: 原始失败摘要
        :return: 归一化后的失败说明
        """
        normalized = str(message or "").strip() or "AI Worker 未返回可解析的 JSON 结果"
        lower_message = normalized.lower()
        if "concurrency limit exceeded" in lower_message:
            return f"Codex 账号并发限制，请稍后重试或更换可用账号/Provider：{normalized}"
        if "openai_error" in lower_message or "bad_response_status_code" in lower_message:
            return f"AI模型接口返回异常，请检查模型配置、请求上下文大小或上游服务状态：{normalized}"
        return normalized

    @staticmethod
    async def _check_task_canceled(event_sender: EventSender | None, task_id: int) -> bool:
        """
        取消检查点：查询 Agent 消息层的取消标记表。

        标记存在时发送状态事件、清理标记并返回 True；查询失败按未取消处理，
        保证取消机制异常不影响正常执行链路。
        :param event_sender: 事件发送器
        :param task_id: 任务ID
        :return: 是否已取消
        """
        try:
            from server.agent_server import WebSocketClient

            if not await WebSocketClient.is_task_canceled(task_id):
                return False
        except Exception as exc:
            logger.warning(f"查询任务取消标记失败，按未取消处理: task_id={task_id}, error={exc}")
            return False
        await TicketAiAnalysisService._emit_event(event_sender, "ai_analysis_status", task_id, "任务已被取消")
        try:
            from server.agent_server import WebSocketClient

            await WebSocketClient.clear_task_cancel_flag(task_id)
        except Exception:
            pass
        return True

    @staticmethod
    async def _emit_event(event_sender: EventSender | None, event_type: str, task_id: int, message: str, **extra: Any) -> None:
        """
        向服务端发送执行阶段事件（尽力而为的旁路通道）。

        实现过程：
        1. 事件只承载进度/状态展示，不承载业务结果；发送失败（如断连期间
           "WebSocket 未连接"）只记日志留痕，不向上抛——此前的异常会穿透到
           handle_request 外层，把已经成功执行的业务响应整体污染成失败契约，
           导致补交机制投递失败信封、服务端恢复扫描永远拒绝消费
           （2026-12-07 任务 2079748338658304 重启打断后恢复死循环根因）；
        2. 业务结果的真实性由 _send_response_with_recovery 的先落盘后补交机制保证，
           与事件通道完全解耦。

        :param event_sender: 事件发送器
        :param event_type: 事件类型
        :param task_id: 任务ID
        :param message: 事件消息
        :param extra: 额外信息
        :return: 无
        """
        logger.info(f"AI分析Agent任务[{task_id}] {event_type}: {message} | {extra if extra else ''}".rstrip())
        if not event_sender:
            return
        payload = {"type": event_type, "task_id": task_id, "message": message, **extra}
        try:
            await event_sender(payload)
        except Exception as exc:
            # 事件发送失败不阻断业务结果回传：进度事件丢失只影响展示，留痕即可。
            logger.warning(
                f"AI分析Agent任务[{task_id}] 事件发送失败（不阻断结果回传）: "
                f"event_type={event_type}, error={exc}"
            )

    @staticmethod
    def _build_prompt(
        workspace_path: str,
        mapping: dict[str, Any],
        ticket: dict[str, Any],
        *,
        repo_path: str | None = None,
        workspace_root: str | None = None,
        log_analysis_mode: str = "digest",
        source_logs_path: str | None = None,
        result_schema: dict[str, Any] | None = None,
    ) -> str:
        """
        构建分析提示词。
        :param workspace_path: 本地工作区路径
        :param mapping: 仓库映射
        :param ticket: 工单信息
        :param repo_path: 实际使用的本地仓库路径。
        :param workspace_root: 实际使用的工作区根目录。
        :param log_analysis_mode: 日志分析模式（digest/full_directory/hybrid）。
        :param source_logs_path: 实际读取的原始日志目录。
        :param result_schema: 本次任务的输出 JSON Schema，用于生成对象元素数组的
            结构约定文本；与服务端 _build_prompt 的契约段同口径。
        :return: 提示词文本
        """
        resolved_repo_path = repo_path or mapping.get("resolvedLocalRepoPath") or mapping.get("resolved_local_repo_path")
        resolved_repo_path = resolved_repo_path or mapping.get("localRepoPath") or mapping.get("local_repo_path") or ""
        resolved_workspace_root = workspace_root or mapping.get("workspaceRoot") or mapping.get("workspace_root") or ""
        fallback_workspace_root = str(Path(workspace_path).parent.parent)
        resolved_source_logs_path = source_logs_path or str(Path(workspace_path) / "source_logs")
        # 分支行展示解析后的实际 ref（智能匹配/tag 场景与原始 branchName 不同）；
        # 分支来源透出审计信息，AI 与人工排障都能知道 ref 是怎么选出来的。
        resolved_ref_name = str(mapping.get("resolvedBranchName") or "").strip()
        display_ref = resolved_ref_name or mapping.get("branchName") or mapping.get("branch_name") or ""
        ref_source = str(mapping.get("resolvedRefSource") or "").strip()
        ref_source_label = {
            "explicit": "映射显式指定",
            "version_branch": "按版本号自动匹配分支",
            "version_tag": "按版本号自动匹配tag",
            "default": "未匹配到版本分支，使用默认分支",
        }.get(ref_source, "")
        # 结果结构约定文本：与服务端 _build_prompt 同口径，从任务 schema 动态生成
        # "元素为对象的数组字段"契约（仅服务端未下发 prompt 的兜底分支会走到这里）。
        result_contract_text = ""
        if result_schema:
            contract_lines = TicketAiResultSchemaService.build_object_array_contract_text(result_schema)
            if contract_lines:
                result_contract_text = (
                    "   【结果结构约定（元素为对象的数组字段）】\n"
                    + contract_lines.replace("\n", "\n   ")
                    + "\n"
                )
        return f"""你是工单自动分析 Worker，请基于当前工作区中的上下文进行根因分析。

当前任务目录:
{workspace_path}

仓库信息:
- 项目: {mapping.get("projectName") or mapping.get("project_name") or ""}
- 版本: {mapping.get("versionKey") or mapping.get("version_key") or ""}
- 仓库地址: {mapping.get("repoUrl") or mapping.get("repo_url") or ""}
- 分支/版本ref: {display_ref}{f"（{ref_source_label}）" if ref_source_label else ""}
- 本地仓库路径: {mapping.get("localRepoPath") or mapping.get("local_repo_path") or ""}
- 实际分析代码目录: {resolved_repo_path}
- 工作区根目录: {resolved_workspace_root or fallback_workspace_root}
- 说明: Agent 启动 Worker 前会校验实际分析代码目录的分支或 tag 与上面一致；如果映射未提供 localRepoPath，则会在工作区下创建固定 Git worktree 后再执行。

工单要求:
1. 只做分析，不修改代码、不提交代码。
2. 优先阅读 {workspace_path}/ticket.json、{workspace_path}/timeline.json、{workspace_path}/logs.txt。
3. **本次日志分析模式为 `{log_analysis_mode}`**（已写入 context.json 的 logAnalysisMode 字段）：
   - `digest`：优先阅读 {workspace_path}/logs_ai_digest.txt，证据不足时按摘要中的文件名和行号去
     {resolved_source_logs_path}/ 定点读取原始日志。
   - `full_directory`：不要依赖摘要，直接读取 {resolved_source_logs_path}/；先用 rg 搜索错误关键词、
     工单号、门店/POS、交易号和用户额外说明中的关键词，再打开命中文件上下文。
   - `hybrid`：摘要只作为定位索引。阅读摘要后，必须查看 {workspace_path}/source_logs_manifest.json
     或列出 {resolved_source_logs_path}/ 文件清单，并至少对 {resolved_source_logs_path}/ 执行一次
     rg 关键词检索；最终证据尽量引用原始日志文件路径和行号，不要只引用 logs_ai_digest.txt。
   **请严格按照上述模式执行，不要自行切换为其他模式。**
4. 如果 `sourceLogPull.agentShouldExtractWindow` 为 true，请按 `requestedBeginTime/requestedEndTime`
   在 {resolved_source_logs_path}/ 中筛选对应时间窗口；内存问题必须检索 MemoryError、OOM、
   OutOfMemory、out of memory、heap、GC overhead、内存不足等关键词。
4. 工单不是一次性分析，请结合 context.json 中的 messages、snapshots 和 similarTickets：
   - messages 是持续追问和协同排查上下文，必须优先参考最新用户追问。
   - snapshots 是历史 ACR 版本，新的结论需要说明相对上一版的变化。
   - similarTickets 是历史相似工单，若可复用经验，请写入 similar_cases、sop_suggestion、
     owner_suggestion、monitoring_suggestion。
5. 输出严格 JSON，不要输出多余说明文本。不要调用 shell、python 或 PowerShell
   去创建、写入、拼接任何结果文件；尤其不要使用 heredoc（如 `<<EOF`、`@'...'@`）
   写 JSON。直接把最终 JSON 作为最后一条回复输出，系统会自动保存结果文件。
   注意：JSON 字符串值内部的英文双引号必须写成 \\" 转义；描述中引用中文术语请使用
   中文引号（“”），不要直接输出未转义的英文双引号，否则结果无法通过解析校验。
6. 结果必须包含以下字段；如果某些扩展字段暂时无法确定，请用空字符串、空数组或 false 占位，不要省略：
   - ticket_id
   - project_id
   - version_key
   - repo_url
   - branch_name
   - root_cause
   - analysis_summary
   - related_files
   - related_functions
   - fix_suggestion
   - confidence
   - evidence
   - risk_items
   - next_steps
   - symptom
   - investigation_steps
   - prevention_actions
   - similar_cases
   - sop_suggestion
   - owner_suggestion
   - monitoring_suggestion
   - needs_human_review
   除上述字段外，**禁止输出任何其他字段**（如 ticket_no、merchant_name、version、
   root_cause_type 等 schema 外字段），多出的字段会导致结果校验失败。
   evidence 必须是字符串数组：每条证据是一个字符串，格式为"来源文件路径:行号: 证据内容摘要"，
   禁止把证据写成 {{source, content}} 之类的 JSON 对象。
{result_contract_text}
   schema 中不存在 final_summary 等任何额外总结字段；本次额外说明/用户追问的
   补充回答必须写进 analysis_summary、root_cause、fix_suggestion 等既有字段的
   对应小节，禁止新增字段承载。输出前请先阅读当前任务目录下的 result.schema.json，
   逐字段核对名称与类型。

工单基础信息:
- ticket_id: {ticket.get("ticketId") or ticket.get("ticket_id") or ""}
- ticket_no: {ticket.get("ticketNo") or ticket.get("ticket_no") or ""}
- title: {ticket.get("title") or ""}
- description: {ticket.get("description") or ""}
"""

    @classmethod
    def _resolve_ai_repo_runtime_settings_sync(
        cls,
        mapping: dict[str, Any],
    ) -> tuple[Path, Path, str]:
        """
        同步解析 Agent 本地 AI 仓库运行目录（实现体，由 _resolve_ai_repo_runtime_settings 在线程池中调用）。

        内部包含同步 git 子进程调用（分支校验、worktree 创建、首次场景 bare clone
        最长 1800 秒），必须放入线程池执行，否则会阻塞 Agent 事件循环导致心跳
        停发、被服务端误判离线。
        :param mapping: 仓库映射数据。
        :return: (工作区根目录, 实际仓库路径, 当前分支)
        """
        config = AgentConfig.read_config()
        workspace_root_text = str(
            getattr(config, "ticket_ai_workspace_root", "")
            or mapping.get("workspaceRoot")
            or mapping.get("workspace_root")
            or ""
        ).strip()
        if workspace_root_text:
            workspace_root = Path(workspace_root_text).expanduser()
            if not workspace_root.is_absolute():
                workspace_root = workspace_root.resolve()
        else:
            workspace_root = get_client_root_dir() / "storage" / "ticket_ai_analysis"

        workspace_root.mkdir(parents=True, exist_ok=True)
        repo_url_raw = str(mapping.get("repoUrl") or mapping.get("repo_url") or "").strip()
        # git 操作统一走 HTTP 形式地址：本机凭据管理器只存 HTTP 域凭证，SSH key 未在 GitLab 登记。
        # 归一结果只用于本次解析与 git 操作，不回写映射表。
        repo_url = cls._normalize_git_http_url(repo_url_raw)
        repo_path_text = str(mapping.get("localRepoPath") or mapping.get("local_repo_path") or "").strip()
        version_key = str(mapping.get("versionKey") or mapping.get("version_key") or "").strip()

        # Ref 解析前置（2026-12-03 方案A）：branchName 留空时按版本号智能匹配远端分支/tag，
        # 显式手填（含 tag: 前缀）原样使用，行为与历史完全一致。解析失败降级默认分支不判失败。
        ls_remote_target: Path | str = repo_url if repo_url else repo_path_text
        ref_resolution: RefResolution = resolve_ref_for_version(
            branch_name_raw=mapping.get("branchName") or mapping.get("branch_name"),
            version_key=version_key,
            ls_remote_target=ls_remote_target or None,
        )
        # 审计回写：resolvedRefType/resolvedRefSource 随 request.snapshot.json 落盘，
        # 分析日志可追溯"分支是怎么选出来的"。
        mapping["resolvedRefType"] = ref_resolution.ref_type
        mapping["resolvedRefSource"] = ref_resolution.source
        if ref_resolution.note:
            mapping["resolvedRefNote"] = ref_resolution.note
        if ref_resolution.ref_type == "tag":
            # tag 路径：worktree 必然 detached HEAD，走独立的 tag 目录/校验/fetch 逻辑。
            return cls._resolve_tag_runtime_settings(
                workspace_root=workspace_root,
                mapping=mapping,
                repo_url=repo_url,
                repo_path_text=repo_path_text,
                tag_name=ref_resolution.name,
            )
        branch_name = cls._normalize_branch_name(ref_resolution.name)

        # 优先级①：Agent 本地仓库根目录推导（ticket_ai_local_repo_path 配置的根目录下
        # 按 repoUrl 末段仓库名匹配同名目录，或根目录本身即为该仓库）。仓库路径属于
        # Agent 所在机器的本地事实，以 Agent 配置优先；命中即短路，服务端映射下发的
        # localRepoPath 不再参与。命中后走分支校验/worktree 派生，主工作目录不被
        # checkout 污染。
        root_repo_path = cls._resolve_local_repo_from_root(repo_url=repo_url_raw, branch_name=branch_name)
        if root_repo_path is not None:
            repo_path = root_repo_path
            if branch_name:
                try:
                    current_branch = cls._ensure_repo_branch_matches(repo_path, branch_name)
                    mapping["resolvedLocalRepoPath"] = str(repo_path)
                    mapping["resolvedBranchName"] = current_branch
                    return workspace_root, repo_path, current_branch
                except Exception as exc:
                    logger.warning(
                        f"AI 分析 Agent 配置根目录仓库分支不符，改用根目录仓库派生 worktree: "
                        f"local_repo_path={repo_path}, branch={branch_name}, reason={exc}"
                    )
                    repo_path = cls._ensure_local_worktree_repo(
                        workspace_root=workspace_root,
                        source_repo_path=repo_path,
                        branch_name=branch_name,
                    )
                    current_branch = cls._ensure_repo_branch_matches(repo_path, branch_name)
                    mapping["resolvedLocalRepoPath"] = str(repo_path)
                    mapping["resolvedBranchName"] = current_branch
                    return workspace_root, repo_path, current_branch
            # 期望分支为空（后端仓库场景）：取远端默认分支派生 worktree，
            # 不使用仓库当前碰巧所在的分支
            default_branch = cls._detect_repo_default_branch(repo_path)
            if not default_branch:
                raise RuntimeError(
                    f"本地仓库 {repo_path} 无法确定默认分支（origin/HEAD 缺失且无 master/main 远端分支），"
                    "请在仓库映射中显式配置 branchName"
                )
            repo_path = cls._ensure_local_worktree_repo(
                workspace_root=workspace_root,
                source_repo_path=repo_path,
                branch_name=default_branch,
            )
            current_branch = cls._ensure_repo_branch_matches(repo_path, default_branch)
            mapping["resolvedLocalRepoPath"] = str(repo_path)
            mapping["resolvedBranchName"] = current_branch
            return workspace_root, repo_path, current_branch

        # 优先级②：服务端映射 localRepoPath 兜底（Agent 根目录未命中时使用映射下发的
        # 本地仓库路径；该值通常是历史存量配置，仅在 Agent 未配置根目录或根目录里没有
        # 同名仓库时生效）。
        if repo_path_text:
            repo_path = Path(repo_path_text).expanduser()
            if not repo_path.is_absolute():
                repo_path = repo_path.resolve()
            try:
                current_branch = cls._ensure_repo_branch_matches(repo_path, branch_name)
                mapping["resolvedLocalRepoPath"] = str(repo_path)
                mapping["resolvedBranchName"] = current_branch
                return workspace_root, repo_path, current_branch
            except Exception as exc:
                if not branch_name:
                    raise
                logger.warning(
                    f"AI 分析服务端映射本地仓库不可直接使用，改用映射仓库派生 worktree: "
                    f"local_repo_path={repo_path}, branch={branch_name}, reason={exc}"
                )
                repo_path = cls._ensure_local_worktree_repo(
                    workspace_root=workspace_root,
                    source_repo_path=repo_path,
                    branch_name=branch_name,
                )
                current_branch = cls._ensure_repo_branch_matches(repo_path, branch_name)
                mapping["resolvedLocalRepoPath"] = str(repo_path)
                mapping["resolvedBranchName"] = current_branch
                return workspace_root, repo_path, current_branch

        # 优先级③：bare clone 兜底（repo_url 已归一为 HTTP 形式）。
        # _ensure_worktree_repo 内部在分支为空时按远端默认分支派生，实际分支从
        # mapping 回写的 resolvedBranchName 取，避免调用方用空 branch_name 重复校验报错。
        repo_path = cls._ensure_worktree_repo(
            workspace_root=workspace_root,
            repo_url=repo_url,
            branch_name=branch_name,
            mapping=mapping,
        )
        current_branch = str(mapping.get("resolvedBranchName") or "").strip()
        if not current_branch:
            # 兜底路径未回写分支时按 worktree 实际分支读取
            current_branch = cls._get_repo_current_branch(repo_path)
        mapping["localRepoPath"] = str(repo_path)
        mapping["resolvedLocalRepoPath"] = str(repo_path)
        mapping["resolvedBranchName"] = current_branch
        return workspace_root, repo_path, current_branch

    @classmethod
    def _resolve_tag_runtime_settings(
        cls,
        *,
        workspace_root: Path,
        mapping: dict[str, Any],
        repo_url: str,
        repo_path_text: str,
        tag_name: str,
    ) -> tuple[Path, Path, str]:
        """
        tag 场景的运行目录编排（与分支路径的三级优先级平行）。

        与分支路径的差异：
        - 校验用 _ensure_repo_tag_matches（HEAD 提交 == tag 提交），不走分支名校验；
        - worktree 目录带 tag_ 前缀独立存放，避免分支/tag 同名冲突；
        - 返回的 current_branch 实际为 `tag:<名称>`，prompt 与快照语义保持"分支/ref"。

        :param workspace_root: AI 工作区根目录。
        :param mapping: 仓库映射 dict（回写 resolvedLocalRepoPath/resolvedBranchName）。
        :param repo_url: 归一为 HTTP 的仓库地址。
        :param repo_path_text: 服务端映射下发的本地仓库路径（可为空）。
        :param tag_name: 已解析的 tag 名称（显式 tag: 前缀或按版本号匹配）。
        :return: (工作区根目录, 实际仓库路径, ref 标识 tag:<名称>)
        """
        current_ref = f"tag:{tag_name}"

        # 优先级①：Agent 本地仓库根目录推导（与分支路径同一匹配规则）。
        root_repo_path = cls._resolve_local_repo_from_root(repo_url=repo_url, branch_name=current_ref)
        if root_repo_path is not None:
            repo_path = cls._ensure_local_tag_worktree(
                workspace_root=workspace_root,
                source_repo_path=root_repo_path,
                tag_name=tag_name,
            )
            current_ref = cls._ensure_repo_tag_matches(repo_path, tag_name)
            mapping["resolvedLocalRepoPath"] = str(repo_path)
            mapping["resolvedBranchName"] = current_ref
            return workspace_root, repo_path, current_ref

        # 优先级②：服务端映射 localRepoPath 兜底。
        if repo_path_text:
            source_repo_path = Path(repo_path_text).expanduser()
            if not source_repo_path.is_absolute():
                source_repo_path = source_repo_path.resolve()
            repo_path = cls._ensure_local_tag_worktree(
                workspace_root=workspace_root,
                source_repo_path=source_repo_path,
                tag_name=tag_name,
            )
            current_ref = cls._ensure_repo_tag_matches(repo_path, tag_name)
            mapping["resolvedLocalRepoPath"] = str(repo_path)
            mapping["resolvedBranchName"] = current_ref
            return workspace_root, repo_path, current_ref

        # 优先级③：bare clone 兜底——clone bare 缓存后派生 tag worktree。
        if not repo_url:
            raise RuntimeError("tag 场景缺少仓库地址与本地仓库路径，无法准备代码目录")
        cache_dir = cls._repo_cache_dir(workspace_root, repo_url)
        cache_dir.parent.mkdir(parents=True, exist_ok=True)
        if not cache_dir.exists():
            logger.info(f"AI 分析 tag worktree 缺失，开始克隆 bare 仓库: repo_url={repo_url}, cache_dir={cache_dir}")
            try:
                cls._run_git_command(["clone", "--bare", repo_url, str(cache_dir)], timeout_sec=1800)
            except Exception as clone_exc:
                raise RuntimeError(
                    f"自动克隆仓库失败: repo_url={repo_url}。"
                    f"请在 Agent 本地仓库根目录预先 clone 该仓库（如 git clone {repo_url}），"
                    f"并在 Agent 配置中将仓库根目录指向其父目录；"
                    f"或检查本机凭据管理器中该 GitLab 域（{repo_url.split('//')[-1].split('/')[0]}）的凭证是否有效。"
                    f"原始错误: {clone_exc}"
                ) from clone_exc
        repo_path = cls._ensure_bare_tag_worktree(
            workspace_root=workspace_root,
            repo_url=repo_url,
            cache_dir=cache_dir,
            tag_name=tag_name,
        )
        current_ref = cls._ensure_repo_tag_matches(repo_path, tag_name)
        mapping["localRepoPath"] = str(repo_path)
        mapping["resolvedLocalRepoPath"] = str(repo_path)
        mapping["resolvedBranchName"] = current_ref
        return workspace_root, repo_path, current_ref

    @classmethod
    def _ensure_bare_tag_worktree(
        cls, *, workspace_root: Path, repo_url: str, cache_dir: Path, tag_name: str
    ) -> Path:
        """
        基于 bare 缓存仓库创建 tag 固定的 detached HEAD worktree。
        :param workspace_root: AI 工作区根目录。
        :param repo_url: 归一为 HTTP 的仓库地址（仅日志用）。
        :param cache_dir: bare 仓库缓存目录。
        :param tag_name: tag 名称。
        :return: worktree 目录。
        """
        expected_tag = cls._normalize_branch_name(tag_name)
        safe_repo = cls._sanitize_path_segment(repo_url.replace(":", "_").replace("/", "_"), "repo")
        safe_tag = cls._sanitize_path_segment(expected_tag.replace("/", "_"), "tag")
        worktree_path = workspace_root / "repo_worktrees" / safe_repo / f"tag_{safe_tag}"
        if worktree_path.exists():
            cls._ensure_repo_tag_matches(worktree_path, expected_tag)
            return worktree_path
        # bare 缓存无该 tag 时先有界 fetch（幂等，重复执行无害）
        local_tag_check = cls._run_git_command(
            ["show-ref", "--verify", f"refs/tags/{expected_tag}"],
            cwd=cache_dir,
            check=False,
        )
        if local_tag_check.returncode != 0:
            logger.info(f"AI 分析 bare 缓存缺少 tag，刷新远端引用: cache_dir={cache_dir}, tag={expected_tag}")
            cls._run_git_command(
                ["fetch", "origin", f"refs/tags/{expected_tag}:refs/tags/{expected_tag}"],
                cwd=cache_dir,
                timeout_sec=600,
                check=False,
            )
        worktree_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info(f"创建 AI 分析 tag 固定 worktree: tag={expected_tag}, path={worktree_path}")
        cls._run_git_command(
            ["worktree", "add", "--detach", str(worktree_path), f"refs/tags/{expected_tag}"],
            cwd=cache_dir,
            timeout_sec=900,
        )
        cls._ensure_repo_tag_matches(worktree_path, expected_tag)
        return worktree_path

    @classmethod
    def _resolve_local_repo_from_root(cls, *, repo_url: str, branch_name: str) -> Path | None:
        """
        按 Agent 本地仓库根目录推导仓库路径（优先级①实现体）。

        匹配规则：
        1. 根目录下存在与 repoUrl 末段同名（去 .git）的子目录，且该子目录是 git 仓库；
        2. 兼容历史存量：Agent 配置值本身是单个仓库路径时，其 remote 末段与目标仓库名一致即命中。

        未配置根目录或未命中时返回 None，由调用方落入服务端映射 localRepoPath 与 bare clone 兜底。
        :param repo_url: 映射下发的原始仓库地址（用于提取仓库名末段）。
        :param branch_name: 工单映射期望分支，仅用于日志说明当前解析场景。
        :return: 命中的本地仓库路径；未命中返回 None。
        """
        try:
            config = AgentConfig.read_config()
        except Exception as exc:
            logger.warning(f"读取 Agent 配置失败，跳过本地仓库根目录推导: {exc}")
            return None
        # 兼容历史存量：ticket_ai_local_repo_path 原语义为单个仓库路径，现在按根目录语义解释
        root_text = str(getattr(config, "ticket_ai_local_repo_path", "") or "").strip()
        if not root_text:
            return None
        root_dir = Path(root_text).expanduser()
        if not root_dir.is_absolute():
            root_dir = root_dir.resolve()
        if not root_dir.exists():
            logger.warning(f"Agent 本地仓库根目录不存在，跳过推导: root={root_dir}")
            return None

        return cls._match_repo_in_root(root_dir, repo_url=repo_url, branch_name=branch_name)

    @classmethod
    def _match_repo_in_root(cls, root_dir: Path, *, repo_url: str, branch_name: str) -> Path | None:
        """
        在根目录下按仓库名匹配目标仓库（由 _resolve_local_repo_from_root 与单测共用）。

        :param root_dir: Agent 本地仓库根目录。
        :param repo_url: 映射下发的原始仓库地址。
        :param branch_name: 期望分支（仅日志用）。
        :return: 命中的仓库路径；未命中返回 None。
        """
        repo_name = cls._extract_repo_name(repo_url)
        if not repo_name:
            logger.warning(
                f"Agent 本地仓库根目录已配置但仓库地址无法提取仓库名，跳过推导: root={root_dir}, branch={branch_name}"
            )
            return None

        # 规则1：根目录下的同名子目录
        candidate = root_dir / repo_name
        if candidate.is_dir() and (candidate / ".git").exists():
            logger.info(
                f"Agent 仓库根目录命中同名仓库: root={root_dir}, repo={repo_name}, path={candidate}, branch={branch_name}"
            )
            return candidate

        # 规则2：根目录本身是 git 仓库且 remote 末段与仓库名一致（兼容旧的单仓库路径配置）
        if (root_dir / ".git").exists():
            remote_tail = cls._read_repo_remote_tail(root_dir)
            if remote_tail == repo_name:
                logger.info(
                    f"Agent 仓库根目录本身即目标仓库（兼容旧单仓库配置）: root={root_dir}, repo={repo_name}, branch={branch_name}"
                )
                return root_dir

        logger.info(
            f"Agent 仓库根目录未命中目标仓库，回落 bare clone 兜底: root={root_dir}, repo={repo_name}, branch={branch_name}"
        )
        return None

    @classmethod
    def _read_repo_remote_tail(cls, repo_path: Path) -> str:
        """
        读取本地仓库 origin remote 地址的仓库名末段，用于根目录本体兼容匹配。
        :param repo_path: 本地仓库目录。
        :return: remote 末段仓库名；读取失败或无 remote 时返回空串。
        """
        try:
            result = cls._run_git_command(
                ["config", "--get", "remote.origin.url"],
                cwd=repo_path,
                check=False,
                timeout_sec=15,
            )
        except Exception:
            return ""
        if result.returncode != 0:
            return ""
        return cls._extract_repo_name(result.stdout.strip())

    @classmethod
    def _detect_repo_default_branch(cls, repo_path: Path) -> str:
        """
        探测本地仓库远端默认分支：优先 origin/HEAD 指向，缺失时按 master/main 顺序探测远端分支存在性。

        用于期望分支为空的后端仓库场景：不使用仓库当前碰巧所在的分支，
        而是按远端默认分支派生 worktree，保证同一仓库多次分析口径稳定。
        :param repo_path: 本地仓库目录。
        :return: 默认分支名；无法确定时返回空串。
        """
        head_result = cls._run_git_command(
            ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
            cwd=repo_path,
            check=False,
            timeout_sec=15,
        )
        if head_result.returncode == 0:
            head_ref = head_result.stdout.strip()
            # 形如 origin/master，去掉远端前缀
            default_branch = cls._normalize_branch_name(head_ref)
            if default_branch:
                logger.info(f"取远端默认分支（origin/HEAD）: repo={repo_path}, branch={default_branch}")
                return default_branch
        # bare 仓库没有 refs/remotes/origin/HEAD（clone --bare 后 HEAD 直接指向默认分支），
        # 退而读 bare 仓库自身的 HEAD 符号引用；--short 输出已去掉 refs/heads/ 前缀
        bare_head_result = cls._run_git_command(
            ["symbolic-ref", "--short", "HEAD"],
            cwd=repo_path,
            check=False,
            timeout_sec=15,
        )
        if bare_head_result.returncode == 0:
            bare_head = bare_head_result.stdout.strip()
            # --short 形如 master；非 short 形式兜底剥离 refs/heads/ 前缀
            if bare_head.startswith("refs/heads/"):
                bare_head = bare_head[len("refs/heads/"):]
            if bare_head and "/" not in bare_head:
                logger.info(f"取 bare 仓库 HEAD 默认分支: repo={repo_path}, branch={bare_head}")
                return bare_head
        for candidate in ("master", "main"):
            check = cls._run_git_command(
                ["show-ref", "--verify", f"refs/remotes/origin/{candidate}"],
                cwd=repo_path,
                check=False,
                timeout_sec=15,
            )
            if check.returncode == 0:
                logger.info(f"origin/HEAD 缺失，按远端分支存在性取默认分支: repo={repo_path}, branch={candidate}")
                return candidate
        return ""

    @classmethod
    async def _resolve_ai_repo_runtime_settings(
        cls,
        mapping: dict[str, Any],
    ) -> tuple[Path, Path, str]:
        """
        解析 Agent 本地 AI 仓库运行目录（异步门面）。

        实现体内含同步 git 子进程调用（分支校验/worktree 创建/首次 bare clone
        最长 1800 秒），必须放入线程池执行，否则会阻塞 Agent 事件循环导致
        心跳停发、被服务端误判离线。mapping 的解析结果回写在线程内完成，
        该 dict 为当前请求链路独享，无跨协程并发写。
        :param mapping: 仓库映射数据。
        :return: (工作区根目录, 实际仓库路径, 当前分支)
        """
        return await asyncio.to_thread(cls._resolve_ai_repo_runtime_settings_sync, mapping)

    # 本机 AI 分析并发门控状态：asyncio.Semaphore 必须在事件循环内惰性创建；
    # 交换锁用 threading.Lock（临界区内无 await），配置变更时在锁内重建信号量，
    # 只影响后续任务，已持有槽位的任务按旧上限走完。
    _local_gate_swap_lock = threading.Lock()
    _local_gate_semaphore: asyncio.Semaphore | None = None
    _local_gate_limit = 0
    _local_gate_active = 0
    # 排队等待的单次轮询间隔（秒）：小块等待以便及时响应取消检查
    LOCAL_GATE_WAIT_CHUNK_SECONDS = 5.0

    @classmethod
    async def _wait_local_concurrency_slot(
        cls,
        *,
        task_id: int,
        timeout_sec: int,
        event_sender: EventSender | None,
        req_data: dict[str, Any],
    ) -> dict[str, Any] | None:
        """
        等待本机 AI 分析并发槽位（排队语义，不拒绝）。

        实现说明：
        - 上限取 AgentConfig.ticket_ai_max_concurrent_tasks（非法值由模型校验器兜底）；
        - 排队期间按 LOCAL_GATE_WAIT_CHUNK_SECONDS 小块轮询取消检查点，
          任务被取消时立即让出并返回取消契约；
        - 总等待预算 = 任务超时秒数（与服务端 dispatch 的 remaining 剩余口径一致），
          超预算返回 AI_AGENT_BUSY 失败契约；正常获得槽位返回 None。
        :param task_id: 任务ID
        :param timeout_sec: 任务超时秒数（同时作为排队等待预算上限）
        :param event_sender: 事件发送器（取消检查用）
        :return: 失败/取消契约 dict；成功获得槽位返回 None
        """
        try:
            limit = int(getattr(AgentConfig.read_config(), "ticket_ai_max_concurrent_tasks", 1) or 1)
        except Exception as exc:
            logger.warning(f"AI分析Agent任务[{task_id}] 读取本机并发上限失败，使用默认值1: {exc}")
            limit = 1
        limit = max(limit, 1)
        with cls._local_gate_swap_lock:
            if cls._local_gate_limit != limit or cls._local_gate_semaphore is None:
                cls._local_gate_semaphore = asyncio.Semaphore(limit)
                cls._local_gate_limit = limit
                logger.info(f"AI分析本机并发上限生效: limit={limit}")
        semaphore = cls._local_gate_semaphore
        deadline = time.monotonic() + max(float(timeout_sec), 1.0)
        logged_wait = False
        while True:
            # 先尝试直接取槽位：空闲时零等待、不做额外取消查询
            try:
                await asyncio.wait_for(semaphore.acquire(), timeout=cls.LOCAL_GATE_WAIT_CHUNK_SECONDS)
                break
            except asyncio.TimeoutError:
                # 本机并发已满：排队等待，按小块轮询响应服务端取消
                if time.monotonic() >= deadline:
                    logger.warning(
                        f"AI分析Agent任务[{task_id}] 排队等待本机并发槽位超时: limit={limit}, budget_sec={timeout_sec}"
                    )
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "failed",
                        "message": "本机 AI 分析并发已满且排队等待超时，请稍后重试",
                        "error_code": "AI_AGENT_BUSY",
                        "error_message": "本机 AI 分析并发已满且排队等待超时，请稍后重试",
                    }
                if await cls._check_task_canceled(event_sender, task_id):
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "canceled",
                        "message": "任务在排队等待并发槽位期间被取消",
                        "error_code": "AI_TASK_CANCELED",
                        "error_message": "任务在排队等待并发槽位期间被取消",
                    }
                if not logged_wait:
                    logger.info(f"AI分析Agent任务[{task_id}] 本机并发已满(limit={limit})，排队等待槽位")
                    logged_wait = True
        with cls._local_gate_swap_lock:
            cls._local_gate_active += 1
            active = cls._local_gate_active
        logger.info(f"AI分析Agent任务[{task_id}] 已获得本机并发槽位: active={active}, limit={limit}")
        return None

    @classmethod
    def _release_local_concurrency_slot(cls) -> None:
        """释放本机 AI 分析并发槽位（与 _wait_local_concurrency_slot 成对调用）。"""
        with cls._local_gate_swap_lock:
            cls._local_gate_active = max(cls._local_gate_active - 1, 0)
            active = cls._local_gate_active
        if cls._local_gate_semaphore is not None:
            cls._local_gate_semaphore.release()
        logger.info(f"AI分析Agent任务本机并发槽位已释放: active={active}")

    @staticmethod
    def _summarize_source_logs_manifest(manifest_path: Path) -> dict[str, Any] | None:
        """
        汇总 source_logs_manifest.json 为拆分规划所需的轻量清单概要。
        :param manifest_path: manifest 文件路径
        :return: {"files": [{"name": 文件名, "bytes": 字节数}], "extractDir": 解压目录}；
            manifest 不存在返回 None
        """
        if not manifest_path.exists():
            return None
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning(f"规划轮读取 manifest 失败: {exc}")
            return None
        extract_dir = str(manifest.get("extractDir") or "")
        files: list[dict[str, Any]] = []
        extracted = manifest.get("extractedFiles") or []
        base = Path(extract_dir) if extract_dir else manifest_path.parent / "source_logs"
        for name in extracted:
            if not isinstance(name, str) or not name.strip():
                continue
            file_path = base / name
            try:
                size = file_path.stat().st_size if file_path.exists() else 0
            except OSError:
                size = 0
            files.append({"name": name, "bytes": size})
        if not files:
            return None
        return {"files": files, "extractDir": extract_dir}

    @classmethod
    async def handle_request(
        cls,
        req_data: dict[str, Any],
        event_sender: EventSender | None = None,
    ) -> dict[str, Any]:
        """
        处理工单 AI 分析请求。
        :param req_data: 服务端下发的请求体
        :param event_sender: 事件发送器
        :return: 处理结果
        """
        task_id = int(req_data.get("taskId") or req_data.get("task_id") or 0)
        ticket_id = int(req_data.get("ticketId") or req_data.get("ticket_id") or 0)
        ticket = req_data.get("ticket") or {}
        mapping = req_data.get("mapping") or {}
        context_payload = req_data.get("context") or {}
        timeline_payload = req_data.get("timeline") or {}
        prompt_template = str(req_data.get("promptTemplate") or req_data.get("prompt_template") or "").strip()
        schema_payload = req_data.get("resultSchema") or {}
        slice_plan_payload = req_data.get("slicePlan") if isinstance(req_data.get("slicePlan"), dict) else {}
        slice_role = str(slice_plan_payload.get("sliceRole") or context_payload.get("sliceRole") or "").strip()
        if slice_role == "forensic":
            # CLI 只约束取证回执，线索全文由 Agent 从 findings.json 读取。
            schema_payload = TicketAiForensicResultService.ack_schema()
        provider_env_overrides = req_data.get("providerEnv") or {}
        # 服务端合并后的 Provider/模型级运行时配置（wire协议/上下文/思考档位），
        # 未下发时为空 dict，执行器按各自缺省行为运行。
        runtime_config = context_payload.get("workerRuntimeConfig") if isinstance(context_payload, dict) else None
        if not isinstance(runtime_config, dict):
            runtime_config = {}
        selected_worker_model = str(context_payload.get("selectedWorkerModel") or "").strip()
        request_provider_code = str(context_payload.get("selectedAiProviderCode") or "").strip()
        try:
            timeout_sec = int(req_data.get("timeoutSec") or req_data.get("timeout_sec") or cls.DEFAULT_TIMEOUT_SEC)
        except Exception:
            timeout_sec = cls.DEFAULT_TIMEOUT_SEC
        # 缓存命中时也要返回统一的 token_usage 字段，避免引用尚未进入 Worker 分支的局部变量。
        token_usage_payload: dict[str, Any] | None = None
        codex_output_runtime: TicketAiCodexOutputRuntime | None = None
        # 可观测 span 的真实开始时间与提交人（"从根开始采集"，映射平台 user.id）
        task_started_ns = time.time_ns()
        submitted_by_name = str(req_data.get("submittedByName") or "").strip() or None
        if not task_id or not ticket_id:
            return {
                "request_type": req_data.get("requestType"),
                "command": req_data.get("command"),
                "success": False,
                "status": "failed",
                "message": "taskId 或 ticketId 不能为空",
                "error_code": "AI_REQUEST_INVALID",
                "error_message": "taskId 或 ticketId 不能为空",
            }
        # 本机并发门控：超出 ticket_ai_max_concurrent_tasks 的任务在此排队等待槽位，
        # 等待期间响应取消检查；排队超过任务剩余超时预算按 AI_AGENT_BUSY 失败返回。
        gate_error = await cls._wait_local_concurrency_slot(
            task_id=task_id,
            timeout_sec=timeout_sec,
            event_sender=event_sender,
            req_data=req_data,
        )
        if gate_error is not None:
            return gate_error
        try:
            workspace_root, repo_path, current_branch = await cls._resolve_ai_repo_runtime_settings(mapping)
            workspace_dir = workspace_root / f"ticket_{ticket_id}" / f"task_{task_id}"
            workspace_dir.mkdir(parents=True, exist_ok=True)
            schema_file = workspace_dir / "result.schema.json"
            result_file = workspace_dir / "result.json"
            prompt_file = workspace_dir / "prompt.txt"
            ticket_file = workspace_dir / "ticket.json"
            timeline_file = workspace_dir / "timeline.json"
            context_file = workspace_dir / "context.json"
            logs_file = workspace_dir / "logs.txt"
            log_digest_file = workspace_dir / "logs_ai_digest.txt"
            source_logs_dir = workspace_dir / "source_logs"
            source_logs_zip = workspace_dir / "source_logs.zip"
            source_logs_manifest = workspace_dir / "source_logs_manifest.json"
            task_lock_file = workspace_dir / "analysis.lock"
            request_snapshot_file = workspace_dir / "request.snapshot.json"

            await cls._emit_event(
                event_sender,
                "ai_analysis_status",
                task_id,
                "准备本地工作区",
                workspace_root=str(workspace_root),
                workspace_path=str(workspace_dir),
                repo_path=str(repo_path),
                branch_name=current_branch,
            )
            try:
                request_snapshot_file.write_text(
                cls._dumps(
                        {
                            "taskId": task_id,
                            "ticketId": ticket_id,
                            "requestType": req_data.get("requestType"),
                            "command": req_data.get("command"),
                            "payloadSize": len(cls._dumps(req_data, indent=None)),
                            "providerCode": request_provider_code,
                            "workerModel": selected_worker_model,
                            "resolvedLocalRepoPath": str(repo_path),
                            "resolvedBranchName": current_branch,
                            # ref 审计字段：分支/tag 是显式指定还是按版本号自动匹配
                            "resolvedRefType": str(mapping.get("resolvedRefType") or ""),
                            "resolvedRefSource": str(mapping.get("resolvedRefSource") or ""),
                            "resolvedRefNote": str(mapping.get("resolvedRefNote") or ""),
                            "createdAt": datetime.now().isoformat(),
                        }
                    ),
                    encoding="utf-8",
                )
            except Exception as exc:
                logger.warning(f"写入 AI 分析请求快照失败: {exc}")
            cached_result = None
            if slice_role == "forensic":
                # 同一任务的旧产物仅在有效 ack 与有效线索同时存在时复用，
                # 避免将普通分析骨架或尚在增量写入的 findings 当作完成缓存。
                cached_ack = cls._read_json_file(result_file)
                if (
                    not task_lock_file.exists()
                    and cached_ack
                    and cached_ack.get("status") == "ok"
                    and cached_ack.get("findingsFile") == "findings.json"
                ):
                    cached_result = TicketAiForensicResultService.read_findings(workspace_dir).payload
            elif slice_role != "planning":
                cached_result = cls._load_cached_result(result_file, schema_payload)
            if cached_result is not None:
                await cls._emit_event(
                    event_sender,
                    "ai_analysis_finished",
                    task_id,
                    "命中本地缓存结果，直接返回",
                    workspace_path=str(workspace_dir),
                )
                result_text = cls._dumps(cached_result)
                # 缓存命中也要尽力恢复 token：结果来自历史 Worker 执行，token 消耗真实存在。
                # 优先读取结果文件内嵌的 usage；否则按 Provider 从落盘的 stdout 事件流解析。
                cached_token_usage = cls._extract_token_usage_payload(cached_result)
                if cached_token_usage is None:
                    cached_stdout = ""
                    stdout_file = workspace_dir / "worker.stdout.txt"
                    if stdout_file.exists():
                        try:
                            cached_stdout = stdout_file.read_text(encoding="utf-8")
                        except Exception:
                            cached_stdout = ""
                    cached_token_usage = cls._parse_failure_token_usage(
                        provider_type=cls._resolve_provider_type(context_payload),
                        raw_stdout=cached_stdout,
                        raw_stderr=None,
                        result_file=result_file,
                    )
                if cached_token_usage is not None:
                    token_usage_payload = cached_token_usage
                    logger.info(f"缓存命中恢复 Token 用量: {token_usage_payload}")
                # 缓存命中同样上报任务级 span（真实历史执行，token 消耗已恢复）
                TicketAiObservabilityService.report_task_span(
                    provider_env_overrides,
                    task_id=task_id,
                    ticket_id=ticket_id,
                    model_name=selected_worker_model or None,
                    system_name=cls._resolve_provider_type(context_payload),
                    prompt_text=None,
                    user_id=submitted_by_name,
                    start_ns=task_started_ns,
                    result_text=result_text,
                    token_usage=token_usage_payload,
                    success=True,
                )
                return {
                    "request_type": req_data.get("requestType"),
                    "command": req_data.get("command"),
                    "success": True,
                    "status": "success",
                    "message": "AI 分析已完成，直接返回缓存结果",
                    # 结果来自本地工作区历史 result.json，并非本次真实模型调用；
                    # 服务端据此把审计记为复用缓存，不把恢复出的 token 计入本次统计。
                    "cache_hit": True,
                    "token_usage": token_usage_payload,
                    # ref 解析摘要：缓存命中也如实回传（解析属于本次任务执行的事实，
                    # 服务端落任务表 resolved_branch_name 供任务历史展示）。
                    **(
                        {"repoResolution": repo_resolution}
                        if (repo_resolution := cls._build_repo_resolution_payload(mapping)) is not None
                        else {}
                    ),
                    "result": {
                        "analysis_result": cached_result,
                        # 同真实执行链路：只回传摘要，完整内容留在本地工作区文件。
                        "raw_output": (result_text or "")[:cls.RAW_OUTPUT_SUMMARY_CHARS],
                        "workspace_path": str(workspace_dir),
                        "result_path": str(workspace_dir / "findings.json" if slice_role == "forensic" else result_file),
                        "command_line": "cached:findings.json" if slice_role == "forensic" else "cached:result.json",
                        "stdout_path": str(workspace_dir / "worker.stdout.txt"),
                        "stderr_path": str(workspace_dir / "worker.stderr.txt"),
                        "token_usage": token_usage_payload,
                    },
                }
            lock_payload = cls._read_json_file(task_lock_file)
            if task_lock_file.exists() and not cls._is_stale_lock(lock_payload, timeout_sec):
                failure_message = "当前任务正在分析中，请稍后重试"
                # 携带锁持有者任务ID：服务端可据此定位并接管/取消原任务，而不是只能盲等。
                lock_holder_task_id = (lock_payload or {}).get("taskId")
                await cls._emit_event(event_sender, "ai_analysis_status", task_id, failure_message)
                return {
                    "request_type": req_data.get("requestType"),
                    "command": req_data.get("command"),
                    "success": False,
                    "status": "running",
                    "message": failure_message,
                    "error_code": "AI_TASK_ALREADY_RUNNING",
                    "error_message": failure_message,
                    "running_task_id": int(lock_holder_task_id) if lock_holder_task_id else task_id,
                    "running_ticket_id": ticket_id,
                }
            cls._release_task_lock(task_lock_file)
            if not cls._acquire_task_lock(
                task_lock_file,
                {
                    "taskId": task_id,
                    "ticketId": ticket_id,
                    "status": "running",
                    "startedAt": datetime.now().isoformat(),
                    "lastHeartbeatAt": datetime.now().isoformat(),
                    "requestType": req_data.get("requestType"),
                    "command": req_data.get("command"),
                },
            ):
                failure_message = "当前任务正在分析中，请稍后重试"
                await cls._emit_event(event_sender, "ai_analysis_status", task_id, failure_message)
                return {
                    "request_type": req_data.get("requestType"),
                    "command": req_data.get("command"),
                    "success": False,
                    "status": "running",
                    "message": failure_message,
                    "error_code": "AI_TASK_ALREADY_RUNNING",
                    "error_message": failure_message,
                    "running_task_id": task_id,
                    "running_ticket_id": ticket_id,
                }
            # 锁心跳续租：Worker 执行期间周期刷新 lastHeartbeatAt，证明 Worker 存活；
            # 心跳停止（Worker 崩溃/被杀）后短窗口即可被安全接管，避免长任务锁假死。
            lock_heartbeat_task = asyncio.create_task(cls._run_lock_heartbeat(task_lock_file))
            try:
                # 附件识别信息注入：服务端视觉识别的图片信息段随 context 下发，
                # 提取到顶层 ticket.imageInfo 便于 Worker 直接阅读（无识别结果时不写该键）。
                image_info_text = ""
                _ctx = req_data.get("context") if isinstance(req_data.get("context"), dict) else {}
                image_info_text = str(_ctx.get("imageInfoText") or "").strip()
                if image_info_text and isinstance(ticket, dict):
                    ticket = dict(ticket)
                    ticket["imageInfo"] = image_info_text
                ticket_file.write_text(cls._dumps(ticket), encoding="utf-8")
                timeline_file.write_text(cls._dumps(timeline_payload), encoding="utf-8")
                context_file.write_text(cls._dumps(context_payload), encoding="utf-8")
                # --- 后端日志证据预拉取（旁路能力，方案②服务层预执行）---
                # 服务端按取证配置在 providerEnv 注入 LOG_PROBE_RUNTIME（含凭证 Cookie）+
                # 顶层 backendLogTid。此处（Agent 进程内、worker 沙箱外）预拉取落 evidence/
                # 目录，随后立即把 LOG_PROBE_RUNTIME 从 provider_env_overrides 中剥离：
                # Cookie 绝不进入 worker 进程环境（claude 分支会把 providerEnv 全量并入进程环境）。
                backend_log_prefetch_summary: dict[str, Any] | None = None
                prefetch_params = BackendLogEvidencePrefetchService.extract_runtime(req_data)
                if prefetch_params:
                    await cls._emit_event(
                        event_sender,
                        "ai_analysis_status",
                        task_id,
                        "预拉取后端应用日志证据",
                        tid=prefetch_params["tid"],
                    )
                    backend_log_prefetch_summary = await asyncio.to_thread(
                        BackendLogEvidencePrefetchService.run_prefetch,
                        str(workspace_dir),
                        prefetch_params["tid"],
                        prefetch_params["runtime"],
                    )
                    provider_env_overrides.pop("LOG_PROBE_RUNTIME", None)
                    await cls._emit_event(
                        event_sender,
                        "ai_analysis_status",
                        task_id,
                        "后端日志证据预拉取" + ("完成" if backend_log_prefetch_summary else "无命中/跳过"),
                        index_file=(backend_log_prefetch_summary or {}).get("indexFile"),
                        elapsed_ms=(backend_log_prefetch_summary or {}).get("elapsedMs"),
                    )
                source_log_pull = context_payload.get("sourceLogPull") or {}
                logs_text = str(source_log_pull.get("text") or "")
                command_result_url = str(source_log_pull.get("commandResultUrl") or "").strip()
                storage_path = str(source_log_pull.get("storagePath") or "").strip()
                try:
                    source_log_record_id = int(source_log_pull.get("recordId") or 0)
                except (TypeError, ValueError):
                    source_log_record_id = 0
                whole_archive_mode = bool(source_log_pull.get("wholeArchiveMode"))
                log_analysis_mode = str(
                    context_payload.get("logAnalysisMode")
                    or source_log_pull.get("analysisMode")
                    or "digest"
                ).strip().lower() or "digest"
                if log_analysis_mode not in {"digest", "full_directory", "hybrid"}:
                    log_analysis_mode = "digest"
                agent_should_extract_window = bool(source_log_pull.get("agentShouldExtractWindow"))
                requested_begin_time = cls._parse_context_datetime(
                    source_log_pull.get("requestedBeginTime") or context_payload.get("logRequestedBeginTime")
                )
                requested_end_time = cls._parse_context_datetime(
                    source_log_pull.get("requestedEndTime") or context_payload.get("logRequestedEndTime")
                )
                extracted_files: list[str] = []
                if logs_text:
                    logs_file.write_text(logs_text, encoding="utf-8")
                    archive_url = ""
                else:
                    archive_url = command_result_url or storage_path
                    if whole_archive_mode:
                        logs_file.write_text(
                            "\n".join(
                                [
                                    "日志内容未入库，已改为整包分析模式。",
                                    f"日志分析模式: {log_analysis_mode}",
                                    f"AI预筛选摘要: {log_digest_file if log_analysis_mode in {'digest', 'hybrid'} else '<disabled>'}",
                                    f"压缩包地址: {archive_url or '<none>'}",
                                    f"压缩包本地路径: {source_logs_zip}",
                                    f"解压目录: {source_logs_dir}",
                                    f"请求时间窗口: {requested_begin_time or '<none>'} ~ {requested_end_time or '<none>'}",
                                    "请按 context.json 中的 logAnalysisMode 决定读取摘要或完整目录。",
                                ]
                            ),
                            encoding="utf-8",
                        )
                    else:
                        logs_file.write_text(
                            "日志内容未入库，当前任务为时间范围模式或未配置整包分析。",
                            encoding="utf-8",
                        )
                    if whole_archive_mode:
                        local_archive = cls._resolve_existing_local_archive(storage_path)
                        source_key = ""
                        active_archive_path: Path | None = local_archive
                        cache_manifest_path: Path | None = None
                        cache_hit = False
                        if local_archive:
                            source_key = (
                                f"file:{local_archive.resolve()}:{local_archive.stat().st_size}:"
                                f"{local_archive.stat().st_mtime_ns}"
                            )
                        elif archive_url.lower().startswith(("http://", "https://")):
                            source_key = f"url:{archive_url}"

                        if source_key and source_log_record_id:
                            cache_archive_path, cache_extract_dir, cache_manifest_path = cls._resolve_log_cache_paths(
                                workspace_root,
                                ticket_id,
                                source_log_record_id,
                                source_key,
                            )
                            if not active_archive_path:
                                active_archive_path = cache_archive_path
                            cached_files = cls._load_log_archive_cache(
                                cache_manifest_path,
                                source_key,
                                active_archive_path,
                                cache_extract_dir,
                            )
                            if cached_files:
                                source_logs_zip = active_archive_path
                                source_logs_dir = cache_extract_dir
                                extracted_files = cached_files
                                cache_hit = True
                                await cls._emit_event(
                                    event_sender,
                                    "ai_analysis_status",
                                    task_id,
                                    "复用本地整包日志缓存",
                                    log_record_id=source_log_record_id,
                                    archive_path=str(source_logs_zip),
                                    extract_dir=str(source_logs_dir),
                                    extracted_file_count=len(extracted_files),
                                )

                        if not cache_hit and active_archive_path:
                            if local_archive:
                                source_logs_zip = local_archive
                                await cls._emit_event(
                                    event_sender,
                                    "ai_analysis_status",
                                    task_id,
                                    "使用本地归档并解压整包日志",
                                    log_record_id=source_log_record_id or None,
                                    archive_path=str(local_archive),
                                )
                            else:
                                source_logs_zip = active_archive_path
                                await cls._emit_event(
                                    event_sender,
                                    "ai_analysis_status",
                                    task_id,
                                    "下载并解压整包日志",
                                    archive_url=archive_url,
                                    archive_path=str(source_logs_zip),
                                    extract_dir=str(source_logs_dir),
                                )
                                active_archive_path = await cls._download_archive(archive_url, source_logs_zip)
                            if active_archive_path:
                                if cache_manifest_path:
                                    source_logs_dir = cache_manifest_path.parent / "source_logs"
                                extracted_files = await cls._extract_archive(active_archive_path, source_logs_dir)
                                if cache_manifest_path:
                                    cache_manifest_path.parent.mkdir(parents=True, exist_ok=True)
                                    cache_manifest_path.write_text(
                                        cls._dumps(
                                            {
                                                "sourceKey": source_key,
                                                "archivePath": str(active_archive_path),
                                                "extractDir": str(source_logs_dir),
                                                "extractedFiles": extracted_files,
                                                "cachedAt": datetime.now().isoformat(),
                                            }
                                        ),
                                        encoding="utf-8",
                                    )

                        digest_payload: dict[str, Any] = {}
                        window_payload: dict[str, Any] = {}
                        if extracted_files:
                            if agent_should_extract_window and (requested_begin_time or requested_end_time):
                                window_payload = await cls._extract_window_logs(
                                    extract_dir=source_logs_dir,
                                    extracted_files=extracted_files,
                                    begin_time=requested_begin_time,
                                    end_time=requested_end_time,
                                )
                                window_text = str(window_payload.get("text") or "")
                                logs_file.write_text(
                                    window_text
                                    or "\n".join(
                                        [
                                            "Agent 已按请求时间窗口截取日志，但未命中日志条目。",
                                            f"解压目录: {source_logs_dir}",
                                            f"请求时间窗口: {requested_begin_time or '<none>'} ~ {requested_end_time or '<none>'}",
                                        ]
                                    ),
                                    encoding="utf-8",
                                )
                            if log_analysis_mode in {"digest", "hybrid"}:
                                digest_payload = await cls._build_log_digest(
                                    extract_dir=source_logs_dir,
                                    extracted_files=extracted_files,
                                    ticket=ticket,
                                    context_payload=context_payload,
                                    digest_path=log_digest_file,
                                )
                        source_logs_manifest.write_text(
                            cls._dumps(
                                {
                                    "archiveUrl": archive_url or "",
                                    "archivePath": str(source_logs_zip),
                                    "extractDir": str(source_logs_dir),
                                    "extractedFiles": extracted_files,
                                    "cacheHit": cache_hit,
                                    "logAnalysisMode": log_analysis_mode,
                                    "aiDigest": digest_payload,
                                    "windowExtract": window_payload,
                                }
                            ),
                            encoding="utf-8",
                        )
                schema_file.write_text(cls._dumps(schema_payload), encoding="utf-8")

                # POS 主仓解析已完成；候选后端仓只从 Agent 自己配置的本地根目录
                # 读取 origin/分支提交，并在任务工作区生成隔离快照，不触碰 POS 原仓。
                # 强制刷新任务（context.forceRefresh=true）先对候选仓做有界 fetch 取
                # 远端最新提交；普通任务只用本地引用，零新增网络行为。
                raw_candidates = context_payload.get("candidateCodeRepos") if isinstance(context_payload, dict) else None
                candidate_refresh = bool(context_payload.get("forceRefresh")) if isinstance(context_payload, dict) else False
                local_repo_root = ""
                if raw_candidates:
                    try:
                        local_repo_root = str(getattr(AgentConfig.read_config(), "ticket_ai_local_repo_path", "") or "").strip()
                    except Exception as exc:
                        logger.warning(f"读取 Agent 候选仓根目录配置失败，候选仓将标记不可用: {exc}")
                try:
                    candidate_report = await asyncio.to_thread(
                        CandidateRepoService.prepare,
                        raw_candidates,
                        local_root=local_repo_root,
                        workspace=workspace_dir,
                        pos_repo_url=str(mapping.get("repoUrl") or mapping.get("repo_url") or ""),
                        refresh=candidate_refresh,
                    )
                except Exception as exc:
                    # 候选异常是旁路；不让候选仓故障改变 POS 主仓执行语义。
                    logger.warning(f"候选仓清单整体准备失败，跳过候选仓且不阻断 POS 分析: {exc}")
                    candidate_report = CandidateRepoService.unavailable_report(raw_candidates, str(exc))
                candidate_manifest = workspace_dir / "candidate_code_repos.json"
                # 本次尝试报告：每次派发重写，记录当次使用的分支/提交/刷新状态；
                # 不做跨尝试锚定（同一仓库被多工单并行使用），但清单损坏/是链接时
                # 仍撤销候选访问权，不让 Worker 把报告当授权来源。
                if candidate_report.records or candidate_report.overflow:
                    if candidate_manifest.exists() and candidate_manifest.is_symlink():
                        logger.warning("候选仓尝试报告是符号链接，撤销本次候选访问权")
                        candidate_report = candidate_report.without_readable_paths("候选仓报告路径不安全，不开放候选代码目录")
                    else:
                        try:
                            candidate_manifest.write_text(cls._dumps(candidate_report.to_payload()), encoding="utf-8")
                        except OSError as exc:
                            logger.warning(f"候选仓报告写入失败，撤销本次候选访问权，POS 分析继续: {exc}")
                            candidate_report = candidate_report.without_readable_paths("候选仓报告写入失败，不开放候选代码目录")
                if candidate_report.records or candidate_report.overflow:
                    candidate_fresh = sum(1 for item in candidate_report.records
                                          if item.status == "ready" and item.fetchStatus == "fresh")
                    await cls._emit_event(
                        event_sender, "ai_analysis_status", task_id, "候选仓库准备完成",
                        candidate_ready=len(candidate_report.readable_paths),
                        candidate_unavailable=len(candidate_report.records) - len(candidate_report.readable_paths),
                        candidate_overflow=candidate_report.overflow,
                        candidate_fresh=candidate_fresh,
                        candidate_refresh=str(candidate_refresh),
                        candidate_manifest=str(candidate_manifest),
                    )

                mapping["resolvedLocalRepoPath"] = str(repo_path)
                mapping["resolvedBranchName"] = current_branch
                resolved_prompt = (
                    prompt_template.replace("{workspace_path}", str(workspace_dir))
                    .replace("{source_logs_path}", str(source_logs_dir))
                )
                if not resolved_prompt:
                    resolved_prompt = cls._build_prompt(
                        str(workspace_dir),
                        mapping,
                        ticket,
                        repo_path=str(repo_path),
                        workspace_root=str(workspace_root),
                        log_analysis_mode=log_analysis_mode,
                        source_logs_path=str(source_logs_dir),
                        result_schema=schema_payload or None,
                    )
                resolved_prompt += candidate_report.prompt_section(candidate_manifest)
                prompt_file.write_text(resolved_prompt, encoding="utf-8")

                # 规划轮只回传清单；取证轮使用前置选择的独立 ack schema。
                if slice_role == "planning":
                    manifest_summary = cls._summarize_source_logs_manifest(source_logs_manifest)
                    if manifest_summary is None:
                        return {
                            "request_type": req_data.get("requestType"),
                            "command": req_data.get("command"),
                            "success": False,
                            "status": "failed",
                            "message": "规划轮未找到 source_logs_manifest.json（日志解压失败或非日志类任务）",
                            "error_code": "AI_SLICE_PLANNING_MANIFEST_MISSING",
                            "error_message": "规划轮未找到 source_logs_manifest.json（日志解压失败或非日志类任务）",
                        }
                    plan_result_file = workspace_dir / "slice_plan_result.json"
                    plan_result_file.write_text(cls._dumps(manifest_summary), encoding="utf-8")
                    await cls._emit_event(
                        event_sender,
                        "ai_analysis_finished",
                        task_id,
                        "规划轮完成（未消耗模型调用）",
                        file_count=len(manifest_summary.get("files") or []),
                    )
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": True,
                        "status": "success",
                        "message": "日志清单规划完成",
                        "token_usage": None,
                        "result": {
                            "analysis_result": manifest_summary,
                            "raw_output": "",
                            "workspace_path": str(workspace_dir),
                            "result_path": str(plan_result_file),
                            "command_line": "slice-planning(no worker)",
                        },
                    }

                # --- 按 Provider 类型构建命令和准备环境 ---
                provider_type = cls._resolve_provider_type(context_payload)
                worker_config = cls._get_provider_worker_config(provider_type)

                # Resume 支持：同工单同 Provider 时复制上次会话数据
                resume_flags: list[str] = []
                resume_from_workspace = str(req_data.get("resumeFromWorkspacePath") or "").strip()
                resume_requested = bool(req_data.get("resume"))
                if resume_requested and resume_from_workspace:
                    _, resume_flags = cls._copy_session_for_resume(
                        workspace_dir, provider_type, resume_from_workspace
                    )

                command = cls._build_worker_command(
                    provider_type=provider_type,
                    worker_config=worker_config,
                    repo_path=repo_path,
                    workspace_dir=workspace_dir,
                    schema_file=schema_file,
                    result_file=result_file,
                    selected_worker_model=selected_worker_model,
                    runtime_config=runtime_config,
                    candidate_repo_paths=candidate_report.readable_paths,
                )
                if resume_flags:
                    # resume 参数追加位置按 Provider 区分：codex 0.149+ 的 resume
                    # 是 `codex exec resume` 子命令，只接受自己的 OPTIONS 子集，
                    # 不接受 -C、--add-dir 等 exec 层旗标（codex-cli 0.173.0 实测：
                    # resume 后跟 -C 报 unexpected argument '-C' 秒退），因此
                    # exec 层旗标必须保持在 resume 之前，resume <id> 追加到命令
                    # 末尾；prompt 经 stdin 传入（不带 PROMPT 位置参数时自动读
                    # stdin，实测确认）。claude 的 --resume 是旗标，同样追加尾部。
                    command.extend(resume_flags)

                # MCP 自助取证配置：context.diagMcp 存在时 patch codex config.toml
                # （仅 codex 执行器；claude 执行器暂不支持 MCP 托管块）
                diag_mcp_config = context_payload.get("diagMcp") if isinstance(context_payload, dict) else None
                if isinstance(diag_mcp_config, dict) and diag_mcp_config.get("taskToken"):
                    diag_mcp_config = {**diag_mcp_config, "ticketId": ticket_id}
                else:
                    diag_mcp_config = None

                ai_home = cls._prepare_ai_home(
                    workspace_dir,
                    provider_type,
                    provider_env_overrides,
                    runtime_config,
                    diag_mcp_config,
                    worker_model=selected_worker_model or None,
                )
                env_values = cls._load_worker_env(ai_home, provider_type, provider_env_overrides)
                env_values = cls._apply_env_overrides(env_values, provider_env_overrides)
                worker_auth_diagnostic, worker_api_key = cls._build_worker_auth_diagnostic(
                    provider_type=provider_type,
                    provider_code=request_provider_code,
                    worker_model=selected_worker_model,
                    ai_home=ai_home,
                    env_values=env_values,
                )
                if provider_type == "codex" and ai_home is not None:
                    codex_output_runtime = TicketAiCodexOutputRuntime(ai_home, runtime_config)
                    await asyncio.to_thread(codex_output_runtime.start)

                await cls._emit_event(
                    event_sender,
                    "ai_analysis_step",
                    task_id,
                    "开始执行 Worker",
                    command_line=" ".join(command),
                    provider_type=provider_type,
                    repo_path=str(repo_path),
                    branch_name=current_branch,
                    workspace_root=str(workspace_root),
                    workspace_path=str(workspace_dir),
                    provider_code=request_provider_code or "<none>",
                    worker_model=selected_worker_model or "<default>",
                )
                # 执行前取消检查点：服务端已取消的任务直接放弃执行，避免白耗模型调用。
                if await cls._check_task_canceled(event_sender, task_id):
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "canceled",
                        "message": "任务已被取消，未执行分析",
                        "error_code": "AI_TASK_CANCELED",
                        "error_message": "任务已被取消，未执行分析",
                    }
                if slice_role == "forensic":
                    # 未命中完成缓存才启动新尝试；保存旧文件后移走，防止模型空转
                    # 时把上次残留线索误认成本轮成功。日志留档供人工排查。
                    old_findings = workspace_dir / "findings.json"
                    if old_findings.exists():
                        old_findings.replace(workspace_dir / "findings.previous.json")
                worker_started_at = time.monotonic()
                process = await cls._run_worker_process(command, resolved_prompt, workspace_dir, env_values, timeout_sec)
                worker_elapsed = round(time.monotonic() - worker_started_at, 3)
                raw_stdout = process.stdout or ""
                raw_stderr = process.stderr or ""
                cls._persist_worker_streams(workspace_dir, raw_stdout, raw_stderr)
                # 执行后取消检查点：Worker 执行期间收到取消通知时，结果不回传
                # （服务端已置取消态，迟到回传会被丢弃），尽力提取已消耗 token 供审计。
                if await cls._check_task_canceled(event_sender, task_id):
                    canceled_token_usage = cls._parse_failure_token_usage(
                        provider_type=provider_type,
                        raw_stdout=raw_stdout,
                        raw_stderr=raw_stderr,
                        result_file=result_file,
                    )
                    logger.info(
                        f"AI分析Agent任务[{task_id}] 执行期间被取消，丢弃结果并保留已消耗token: "
                        f"token_usage={canceled_token_usage}"
                    )
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "canceled",
                        "message": "任务在执行期间被取消，结果已放弃",
                        "error_code": "AI_TASK_CANCELED",
                        "error_message": "任务在执行期间被取消，结果已放弃",
                        "token_usage": canceled_token_usage,
                    }
                if codex_output_runtime is not None:
                    codex_output_runtime.raise_if_failed()
                worker_failure_payload = (
                    cls._classify_worker_failure(raw_stderr, raw_stdout, process.returncode, provider_type)
                    if process.returncode != 0
                    else None
                )
                await cls._emit_event(
                    event_sender,
                    "ai_analysis_step",
                    task_id,
                    "Worker 执行结束",
                    return_code=process.returncode,
                    elapsed_sec=worker_elapsed,
                    stdout_len=len(raw_stdout),
                    stderr_len=len(raw_stderr),
                    stderr_context=(worker_failure_payload or {}).get("error_message", ""),
                )

                # 仅在 Worker 正常退出时解析结果：rc≠0 的失败分支不使用解析结果
                # （失败原因由 _classify_worker_failure 给出），此时 result 文件通常
                # 不存在，解析会回退到对整段 stdout（可能数 MB 事件流）做修复扫描，
                # 纯属浪费且有触发回溯修复的风险（生产场景 INC00002098632：429 失败
                # 后解析 1.8MB stdout 爆栈，真实失败原因被覆盖）。
                if slice_role == "forensic":
                    # 取证先读取实际产物；ack 是否满足普通 schema 与取证成功无关。
                    parsed_result = (
                        TicketAiForensicResultService.read_findings(workspace_dir).payload
                        if process.returncode == 0 else None
                    )
                else:
                    parsed_result = (
                        cls._parse_worker_output(
                            provider_type=provider_type,
                            worker_config=worker_config,
                            result_file=result_file,
                            raw_stdout=raw_stdout,
                            raw_stderr=raw_stderr,
                            schema_payload=schema_payload,
                        )
                        if process.returncode == 0 else None
                    )

                # Agent 端自动补救重试：Worker 正常退出但结果不可解析（解析层失败，
                # 非 Schema 违规）时，resume 同一会话发送纠错指令让模型重新输出，
                # 通常一轮即可修复（如字符串值内未转义双引号）；仅重试一次，避免
                # 失败循环。重试后重新解析，成功则继续走正常成功链路。
                if parsed_result is None and process.returncode == 0:
                    repaired_outcome = await cls._retry_worker_after_unparseable_result(
                        event_sender=event_sender,
                        req_data=req_data,
                        context_payload=context_payload,
                        provider_type=provider_type,
                        provider_env_overrides=provider_env_overrides,
                        provider_code=request_provider_code,
                        worker_model=selected_worker_model,
                        workspace_dir=workspace_dir,
                        result_file=result_file,
                        schema_payload=schema_payload,
                        timeout_sec=timeout_sec,
                        task_started_ns=task_started_ns,
                        submitted_by_name=submitted_by_name,
                        selected_worker_model=selected_worker_model,
                        ticket_id=ticket_id,
                        candidate_repo_paths=candidate_report.readable_paths,
                        slice_role=slice_role,
                        prepared_env=env_values,
                        output_runtime=codex_output_runtime,
                    )
                    if repaired_outcome is not None:
                        return repaired_outcome

                if process.returncode != 0:
                    failure_payload = worker_failure_payload or cls._classify_worker_failure(
                        raw_stderr, raw_stdout, process.returncode, provider_type
                    )
                    # stderr 尾部摘要并入诊断：真实报错（如 strict mode 参数告警、
                    # unrecognized_model 警告）只在 stderr，原事件仅回传长度导致
                    # 服务端/用户看不到内容。摘要取尾部，保留最后发生的错误。
                    stderr_tail = cls._extract_stderr_tail(raw_stderr)
                    if stderr_tail:
                        failure_payload["diagnostics"] = list(failure_payload.get("diagnostics") or []) + [
                            {
                                "code": "AI_WORKER_STDERR_TAIL",
                                "severity": "warning",
                                "message": stderr_tail,
                            }
                        ]
                    failure_message = str(failure_payload["error_message"])
                    # 失败也要尽力提取已消耗 token：模型调用可能已发生，消耗真实存在。
                    failure_token_usage = cls._parse_failure_token_usage(
                        provider_type=provider_type,
                        raw_stdout=raw_stdout,
                        raw_stderr=raw_stderr,
                        result_file=result_file,
                    )
                    # 失败前已发生的逐轮 LLM 调用也回传（仅 Codex 事件流有逐轮数据）
                    failure_llm_turns = (
                        cls._collect_codex_llm_turns(raw_stdout) if provider_type == "codex" else []
                    )
                    await cls._emit_event(
                        event_sender,
                        "ai_analysis_error",
                        task_id,
                        failure_message,
                        error_code=failure_payload["error_code"],
                        worker_exit_code=failure_payload["worker_exit_code"],
                        diagnostics=failure_payload["diagnostics"],
                    )
                    # 失败任务同样上报（带错误与已消耗token），便于统计失败率与错误分布
                    TicketAiObservabilityService.report_task_span(
                        provider_env_overrides,
                        task_id=task_id,
                        ticket_id=ticket_id,
                        model_name=selected_worker_model or None,
                        system_name=provider_type,
                        prompt_text=resolved_prompt,
                        result_text=None,
                        token_usage=failure_token_usage,
                        user_id=submitted_by_name,
                        start_ns=task_started_ns,
                        latency_ms=worker_elapsed * 1000,
                        success=False,
                        error_code=failure_payload["error_code"],
                        error_message=failure_message,
                    )
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "failed",
                        "message": failure_message,
                        "error_code": failure_payload["error_code"],
                        "error_message": failure_message,
                        "worker_exit_code": failure_payload["worker_exit_code"],
                        "diagnostics": failure_payload["diagnostics"],
                        "token_usage": failure_token_usage,
                        **({"llm_turns": failure_llm_turns} if failure_llm_turns else {}),
                    }

                if parsed_result is None:
                    # Worker 正常退出但结果不可用时，尽量给出具体违规原因：
                    # 优先按 schema 校验收集违规字段；连 JSON 都解析不出时报告原始文本特征。
                    result_text = cls._resolve_worker_result_text(
                        provider_type=provider_type,
                        worker_config=worker_config,
                        result_file=result_file,
                        raw_stdout=raw_stdout,
                        raw_stderr=raw_stderr,
                    )
                    failure_diagnostics: list[dict[str, Any]] = []
                    invalid_result_message = "AI Worker 已正常退出，但结果无法解析或未通过 JSON Schema 校验"
                    invalid_result_code = "AI_WORKER_RESULT_INVALID"
                    if slice_role == "forensic":
                        findings_failure = TicketAiForensicResultService.read_findings(workspace_dir)
                        invalid_result_code = findings_failure.error_code
                        invalid_result_message = findings_failure.message
                        failure_diagnostics.append({
                            "code": invalid_result_code,
                            "severity": "error",
                            "message": invalid_result_message,
                        })
                    elif result_text.strip() and schema_payload:
                        candidate_payload: Any = None
                        try:
                            candidate_payload = json.loads(result_text)
                        except Exception:
                            candidate_payload = cls._extract_json_from_text(result_text)
                        if isinstance(candidate_payload, dict):
                            # 与正式解析链同口径：先清洗再收集违规，错误信息只反映
                            # 清洗后仍无法修复的真实阻塞点，便于定位根因。
                            candidate_payload, _sanitize_actions = (
                                TicketAiResultSchemaService.sanitize_result_payload(
                                    candidate_payload, schema_payload
                                )
                            )
                            schema_violations = cls._collect_json_schema_violations(candidate_payload, schema_payload)
                            if schema_violations:
                                violation_summary = "; ".join(schema_violations[:10])
                                invalid_result_message = (
                                    f"AI Worker 结果未通过 JSON Schema 校验: {violation_summary}"
                                )
                                failure_diagnostics.append(
                                    {
                                        "code": "AI_WORKER_SCHEMA_VIOLATION",
                                        "severity": "error",
                                        "message": violation_summary,
                                    }
                                )
                    if not failure_diagnostics and result_text.strip():
                        # JSON 解析失败或非对象结构：给出原始文本头部，便于判断是否为模型自由文本。
                        text_preview = re.sub(r"\s+", " ", result_text.strip())[:200]
                        failure_diagnostics.append(
                            {
                                "code": "AI_WORKER_RESULT_UNPARSEABLE",
                                "severity": "error",
                                "message": text_preview,
                            }
                        )
                    # 补救重试轮曾执行且失败时，把补救轮死因（如 resume 子命令参数
                    # 错误秒退的 stderr）并入诊断，避免只看到首轮病因而不知道补救轮
                    # 为何没有救回来；消费后即清空，防止污染下一个任务的失败信息。
                    repair_failure_diag = cls._last_repair_failure_diag
                    cls._last_repair_failure_diag = None
                    if repair_failure_diag:
                        failure_diagnostics.append(repair_failure_diag)
                    failure_payload = {
                        "error_code": invalid_result_code,
                        "error_message": invalid_result_message,
                        "worker_exit_code": process.returncode,
                        "diagnostics": failure_diagnostics,
                    }
                    if (
                        provider_type == "codex"
                        and process.returncode != 0
                        and cls._is_unauthorized_worker_failure(raw_stdout, raw_stderr)
                    ):
                        auth_probe = await cls._probe_codex_authentication(
                            str(worker_auth_diagnostic.get("base_url") or ""),
                            worker_api_key,
                        )
                        worker_auth_diagnostic.update(auth_probe)
                        logger.warning(
                            f"AI分析Agent任务[{task_id}] Worker 鉴权失败诊断: {worker_auth_diagnostic}"
                        )
                        await cls._emit_event(
                            event_sender,
                            "ai_analysis_step",
                            task_id,
                            "Worker 401 后鉴权探测完成",
                            auth_diagnostic=worker_auth_diagnostic,
                        )
                    else:
                        logger.warning(
                            f"AI分析Agent任务[{task_id}] Worker 执行失败诊断: {worker_auth_diagnostic}"
                        )
                    await cls._emit_event(
                        event_sender,
                        "ai_analysis_error",
                        task_id,
                        failure_payload["error_message"],
                        error_code=failure_payload["error_code"],
                        worker_exit_code=failure_payload["worker_exit_code"],
                        diagnostics=failure_payload["diagnostics"],
                        auth_diagnostic=worker_auth_diagnostic,
                    )
                    # 结果无效同样可能已产生模型消耗（如结果不符合 schema），先提取 token
                    # 再上报，避免先使用后赋值触发 UnboundLocalError（历史缺陷曾导致
                    # schema 违规分支被二次异常覆盖，失败原因只剩 UnboundLocalError）。
                    invalid_result_token_usage = cls._parse_failure_token_usage(
                        provider_type=provider_type,
                        raw_stdout=raw_stdout,
                        raw_stderr=raw_stderr,
                        result_file=result_file,
                    )
                    # 结果无效前已发生的逐轮 LLM 调用也回传（仅 Codex 事件流有逐轮数据）
                    invalid_result_llm_turns = (
                        cls._collect_codex_llm_turns(raw_stdout) if provider_type == "codex" else []
                    )
                    # 结果无效同样上报：模型调用已真实发生，token 尽力提取
                    TicketAiObservabilityService.report_task_span(
                        provider_env_overrides,
                        task_id=task_id,
                        ticket_id=ticket_id,
                        model_name=selected_worker_model or None,
                        system_name=provider_type,
                        prompt_text=resolved_prompt,
                        result_text=result_text,
                        token_usage=invalid_result_token_usage,
                        user_id=submitted_by_name,
                        start_ns=task_started_ns,
                        latency_ms=worker_elapsed * 1000,
                        success=False,
                        error_code=failure_payload["error_code"],
                        error_message=failure_payload["error_message"],
                    )
                    return {
                        "request_type": req_data.get("requestType"),
                        "command": req_data.get("command"),
                        "success": False,
                        "status": "failed",
                        "message": failure_payload["error_message"],
                        "error_code": invalid_result_code,
                        "error_message": failure_payload["error_message"],
                        "worker_exit_code": failure_payload["worker_exit_code"],
                        "diagnostics": failure_payload["diagnostics"],
                        "token_usage": invalid_result_token_usage,
                        **({"llm_turns": invalid_result_llm_turns} if invalid_result_llm_turns else {}),
                    }

                normalized_result = parsed_result
                # 候选仓刷新摘要：从本次尝试报告中提取每仓关键字段回传服务端审计；
                # 无候选记录时置 None（不回传），整体失败路径同理保持为 None。
                candidate_summary = cls._build_candidate_repo_summary(candidate_report)
                # Token 用量解析：Codex 从 --json 事件流累加；Claude 从单行 JSON 的
                # modelUsage 按模型累加；都没有时回退通用候选提取（结果文件内嵌 usage 等）。
                if provider_type == "codex":
                    token_usage_payload = cls._parse_codex_jsonl_token_usage(raw_stdout)
                    # 逐轮 LLM 请求明细（二期审计）：随回传 payload 批量带回，
                    # 服务端落 ticket_ai_call_record（call_type=llm_turn）
                    llm_turns_payload = cls._collect_codex_llm_turns(raw_stdout)
                elif provider_type == "claude":
                    token_usage_payload = cls._parse_claude_token_usage(raw_stdout)
                    # Claude 无逐轮事件（单行 result），暂不回传逐轮明细
                    llm_turns_payload = []
                else:
                    token_usage_payload = None
                    llm_turns_payload = []
                if token_usage_payload is None:
                    token_usage_payload = cls._extract_token_usage_payload(
                        normalized_result,
                        parsed_result,
                        cls._extract_json_from_text(raw_stdout) if raw_stdout.strip() else None,
                        cls._extract_json_from_text(raw_stderr) if raw_stderr.strip() else None,
                    )
                await cls._emit_event(
                    event_sender,
                    "ai_analysis_finished",
                    task_id,
                    "Worker 已完成分析",
                    workspace_path=str(workspace_dir),
                )
                # 任务级 LLM span 上报：Agent 侧直连可观测平台（服务端可能与平台网络隔离）
                TicketAiObservabilityService.report_task_span(
                    provider_env_overrides,
                    task_id=task_id,
                    ticket_id=ticket_id,
                    model_name=selected_worker_model or None,
                    system_name=provider_type,
                    prompt_text=resolved_prompt,
                    result_text=cls._dumps(normalized_result),
                    user_id=submitted_by_name,
                    start_ns=task_started_ns,
                    token_usage=token_usage_payload,
                    latency_ms=worker_elapsed * 1000,
                    success=True,
                )
                return {
                    "request_type": req_data.get("requestType"),
                    "command": req_data.get("command"),
                    "success": True,
                    "status": "success",
                    "message": "AI 分析完成",
                    "token_usage": token_usage_payload,
                    # ref 解析摘要：本次实际使用的分支/tag 与来源，服务端落任务表
                    # resolved_branch_name 等列供任务历史展示；解析未执行到回写点时不带键。
                    **(
                        {"repoResolution": repo_resolution}
                        if (repo_resolution := cls._build_repo_resolution_payload(mapping)) is not None
                        else {}
                    ),
                    # 候选仓刷新摘要：有界回传（每仓关键字段，脱敏截断），服务端据此
                    # 落执行审计；无候选记录时不带键，减少无效回传体积。
                    **({"candidateRepoSummary": candidate_summary} if candidate_summary else {}),
                    # 逐轮 LLM 请求明细：list 为空时不带键，减少无效回传体积
                    **({"llm_turns": llm_turns_payload} if llm_turns_payload else {}),
                    "result": {
                        "analysis_result": normalized_result,
                        # raw_output 只回传头部摘要：完整 stdout 可达数 MB（曾实测单次 8MB），
                        # 经 WebSocket 分片回传并在服务端 JSON 解析会造成百 MB 级内存峰值
                        # （2026-09-07/09-08 两次 OOM 的直接诱因）。完整内容已留在本地
                        # worker.stdout.txt（stdout_path 字段），服务端可按需获取。
                        "raw_output": (raw_stdout or raw_stderr or "")[:cls.RAW_OUTPUT_SUMMARY_CHARS],
                        "workspace_path": str(workspace_dir),
                        "result_path": str(workspace_dir / "findings.json" if slice_role == "forensic" else result_file),
                        "command_line": " ".join(command),
                        "stdout_path": str(workspace_dir / "worker.stdout.txt"),
                        "stderr_path": str(workspace_dir / "worker.stderr.txt"),
                        "token_usage": token_usage_payload,
                    },
                }
            finally:
                # 输出代理必须覆盖首轮与同一任务的 resume，最后再恢复原始 Provider 端点。
                try:
                    if codex_output_runtime is not None:
                        await asyncio.to_thread(codex_output_runtime.close)
                finally:
                    # 配置恢复失败也必须停心跳、释放任务锁，避免后续任务永久等待。
                    lock_heartbeat_task.cancel()
                    try:
                        await lock_heartbeat_task
                    except asyncio.CancelledError:
                        pass
                    cls._release_task_lock(task_lock_file)
                    # 任务已结束，清理取消标记避免标记表残留（迟到取消无意义）。
                    try:
                        from server.agent_server import WebSocketClient

                        await WebSocketClient.clear_task_cancel_flag(task_id)
                    except Exception:
                        pass
        except subprocess.TimeoutExpired as exc:
            failure_message = f"AI Worker 执行超时：{exc}"
            # 超时分支拿不到进程内 stdout，从工作区已落盘的流文件尽力提取已消耗 token。
            timeout_token_usage = cls._recover_token_usage_from_workspace(
                workspace_dir,
                provider_type=cls._resolve_provider_type(context_payload),
            )
            await cls._emit_event(
                event_sender,
                "ai_analysis_error",
                task_id,
                failure_message,
                error_code="AI_WORKER_TIMEOUT",
            )
            TicketAiObservabilityService.report_task_span(
                provider_env_overrides,
                task_id=task_id,
                ticket_id=ticket_id,
                model_name=selected_worker_model or None,
                system_name=cls._resolve_provider_type(context_payload),
                prompt_text=locals().get("resolved_prompt"),
                result_text=None,
                token_usage=timeout_token_usage,
                user_id=submitted_by_name,
                start_ns=task_started_ns,
                success=False,
                error_code="AI_WORKER_TIMEOUT",
                error_message=failure_message,
            )
            return {
                "request_type": req_data.get("requestType"),
                "command": req_data.get("command"),
                "success": False,
                "status": "timeout",
                "message": failure_message,
                "error_code": "AI_WORKER_TIMEOUT",
                "error_message": failure_message,
                "token_usage": timeout_token_usage,
            }
        except Exception as exc:
            logger.exception(f"AI分析Agent任务[{task_id}] 执行失败: {exc}")
            failure_message = str(exc)
            exception_code = exc.code if isinstance(exc, TicketAiOutputProxyError) else "AI_WORKER_EXECUTION_ERROR"
            # 异常分支同样尽力从工作区落盘文件恢复已消耗 token（可能为空目录则返回 None）。
            exception_token_usage = cls._recover_token_usage_from_workspace(
                workspace_dir if "workspace_dir" in locals() else None,
                provider_type=cls._resolve_provider_type(context_payload),
            )
            exception_llm_turns: list[dict[str, Any]] = []
            if cls._resolve_provider_type(context_payload) == "codex":
                stream_parts = [locals().get("raw_stdout") or ""]
                if "workspace_dir" in locals():
                    try:
                        latest_stdout = (workspace_dir / "worker.stdout.txt").read_text(encoding="utf-8")
                        if latest_stdout not in stream_parts:
                            stream_parts.append(latest_stdout)
                    except OSError:
                        pass
                combined_stdout = "\n".join(stream_parts)
                exception_llm_turns = cls._collect_codex_llm_turns(combined_stdout)
                exception_token_usage = cls._parse_codex_jsonl_token_usage(combined_stdout) or exception_token_usage
            await cls._emit_event(
                event_sender,
                "ai_analysis_error",
                task_id,
                failure_message,
                error_code=exception_code,
                error=str(exc),
            )
            TicketAiObservabilityService.report_task_span(
                provider_env_overrides,
                task_id=task_id,
                ticket_id=ticket_id,
                model_name=selected_worker_model or None,
                system_name=cls._resolve_provider_type(context_payload),
                prompt_text=locals().get("resolved_prompt"),
                result_text=None,
                token_usage=exception_token_usage,
                user_id=submitted_by_name,
                start_ns=task_started_ns,
                success=False,
                error_code=exception_code,
                error_message=failure_message,
            )
            return {
                "request_type": req_data.get("requestType"),
                "command": req_data.get("command"),
                "success": False,
                "status": "failed",
                "message": failure_message,
                "error_code": exception_code,
                "error_message": failure_message,
                "token_usage": exception_token_usage,
                **({"llm_turns": exception_llm_turns} if exception_llm_turns else {}),
            }
        finally:
            # 无论成功/失败/取消/缓存命中，都要释放本机并发槽位，避免槽位泄漏卡死后续任务
            cls._release_local_concurrency_slot()
