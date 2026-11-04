"""AI 分析任务的后端日志证据预拉取（worker 启动前执行，方案②：服务层预执行）。

设计依据（wiki/features/ticket-backend-log-pull.md §9.1）：
- Codex workspace-write 沙箱默认禁网，AI 在沙箱内无法自行调用探查 CLI；
  Claude 虽无沙箱但把含 Cookie 的 LOG_PROBE_RUNTIME 注入 worker 进程环境
  会造成凭证泄漏面扩大。因此采用"服务层预拉取"：worker 启动前由本模块
  （Agent 进程内，非沙箱）完成探查，产物落 workspace/evidence/，
  AI 在沙箱内只读 evidence 文件，凭证与 worker 进程完全隔离。

职责：
- 从服务端下发的请求中取 runtime（LOG_PROBE_RUNTIME JSON）与 backendLogTid；
- 调用一期执行器核心（BackendLogProbeService.fetch）拉取命中日志落盘；
- 生成 evidence/backend_logs/INDEX.md 索引（AI 提示词引导首先阅读）；
- 全程旁路：任何失败只记日志并返回 None，绝不阻断 AI 分析任务。

线程模型：同步实现体（socket/文件 IO），调用方用 asyncio.to_thread 包装。
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any

from loguru import logger

from services.backend_log_probe.probe_service import (
    BackendLogProbeService,
    _mask_secret,
)

# workspace 内证据根目录（与提示词段、服务端 EVIDENCE_DIR_NAME 约定一致）
EVIDENCE_ROOT = "evidence"

# 后端日志证据子目录与索引文件名（服务端提示词引用此相对路径）
BACKEND_LOG_SUBDIR = os.path.join("backend_logs")
INDEX_FILE_NAME = "INDEX.md"


class BackendLogEvidencePrefetchService:
    """后端日志证据预拉取（AI 分析 worker 启动前的旁路步骤）。"""

    @classmethod
    def extract_runtime(cls, req_data: dict[str, Any]) -> dict[str, Any] | None:
        """从请求中提取预拉取所需参数。

        优先级：payload 顶层 backendLogTid + providerEnv.LOG_PROBE_RUNTIME
        （服务端组任务时注入）。缺任一项返回 None（本任务无后端日志取证）。
        """
        tid = str(req_data.get("backendLogTid") or req_data.get("backend_log_tid") or "").strip()
        if not tid:
            return None
        runtime_raw = ""
        provider_env = req_data.get("providerEnv")
        if isinstance(provider_env, dict):
            runtime_raw = str(provider_env.get("LOG_PROBE_RUNTIME") or "")
        if not runtime_raw.strip():
            return None
        try:
            runtime = json.loads(runtime_raw)
        except json.JSONDecodeError as exc:
            logger.warning(f"LOG_PROBE_RUNTIME 不是合法 JSON，跳过后端日志预拉取: {exc}")
            return None
        if not isinstance(runtime, dict):
            return None
        return {"tid": tid, "runtime": runtime}

    @classmethod
    def run_prefetch(cls, workspace_dir: str | os.PathLike, tid: str, runtime: dict[str, Any]) -> dict[str, Any] | None:
        """执行预拉取并生成 INDEX.md（同步实现，调用方须在线程池中调用）。

        :param workspace_dir: AI 分析任务工作区目录
        :param tid: 三段式 trace 标识
        :param runtime: 运行时配置（含凭证 Cookie，仅本次内存使用）
        :return: 预拉取摘要（index 路径/命中统计）；无命中或失败返回 None
        """
        evidence_dir = os.path.join(str(workspace_dir), EVIDENCE_ROOT, BACKEND_LOG_SUBDIR)
        summary: dict[str, Any] | None = None
        try:
            service = BackendLogProbeService(runtime=runtime)
            fetch_result = service.fetch(tid, evidence_dir=evidence_dir)
            apps = [a.get("app") for a in fetch_result.pods if a.get("app")]
            skipped = [{"app": s.get("app"), "reason": s.get("reason")} for s in fetch_result.skippedApps]
            if not fetch_result.ok:
                logger.info(
                    f"后端日志预拉取无命中 | tid={tid} | elapsedMs={fetch_result.elapsedMs} | "
                    f"skipped={json.dumps(skipped, ensure_ascii=False)[:300]}"
                )
                return None
            index_path = cls._write_index(evidence_dir, tid, fetch_result)
            summary = {
                "tid": tid,
                "indexFile": os.path.relpath(index_path, str(workspace_dir)),
                "evidenceDir": os.path.relpath(evidence_dir, str(workspace_dir)),
                "apps": apps,
                "totalLines": fetch_result.totalLines,
                "totalBytes": fetch_result.totalBytes,
                "truncated": fetch_result.truncated,
                "elapsedMs": fetch_result.elapsedMs,
                "skippedApps": skipped,
            }
            logger.info(
                f"后端日志预拉取完成 | tid={tid} | apps={apps} | "
                f"lines={fetch_result.totalLines} | bytes={fetch_result.totalBytes} | "
                f"elapsedMs={fetch_result.elapsedMs}"
            )
            return summary
        except Exception as exc:
            # 旁路兜底：探查失败（配置/凭证/网络）不阻断 AI 分析，留痕即可
            logger.warning(f"后端日志预拉取失败（跳过该数据源）: {type(exc).__name__}: {exc}")
            return summary or None
        finally:
            # runtime 中含凭证 Cookie：用完即弃，不落任何日志/文件
            runtime.pop("credential", None)

    @classmethod
    def _write_index(cls, evidence_dir: str, tid: str, fetch_result: Any) -> str:
        """生成 INDEX.md：命中文件清单（相对路径+行数），AI 按此索引阅读证据。"""
        os.makedirs(evidence_dir, exist_ok=True)
        index_path = os.path.join(evidence_dir, INDEX_FILE_NAME)
        lines = [
            "# 后端应用日志证据索引",
            "",
            f"- tid: `{tid}`",
            f"- 生成时间: {datetime.now().isoformat(timespec='seconds')}",
            f"- 总命中行数: {fetch_result.totalLines}（总字节: {fetch_result.totalBytes}"
            f"{'，已截断' if fetch_result.truncated else ''}）",
            "",
            "## 命中文件清单（相对本文件所在目录）",
            "",
        ]
        for pod in fetch_result.pods:
            rel = str(pod.get("contentFile") or "").replace("\\", "/")
            if not rel:
                continue
            end_reason = str(pod.get("endReason") or "").strip()
            suffix = f"，结束原因: {end_reason}" if end_reason else ""
            lines.append(
                f"- `{rel}` — 应用 `{pod.get('app')}`，命中 {pod.get('lines')} 行{suffix}"
            )
        if fetch_result.skippedApps:
            lines.append("")
            lines.append("## 未覆盖应用（探查失败，结论中请勿臆断这些应用无异常）")
            lines.append("")
            lines.extend(f"- `{skipped.get('app')}`: {skipped.get('reason')}" for skipped in fetch_result.skippedApps)
        lines.append("")
        lines.append("> 本目录为只读取证产物：每行日志前缀带 源文件:行号，可直接作为 evidence 引用。")
        with open(index_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        return index_path

    @classmethod
    def mask_runtime_for_log(cls, runtime: dict[str, Any]) -> str:
        """调试用：输出脱敏后的 runtime 摘要（Cookie 只留前 8 位指纹）。"""
        masked = dict(runtime)
        credential = masked.get("credential")
        if isinstance(credential, dict):
            masked["credential"] = {
                "cookie": _mask_secret(str(credential.get("cookie") or "")),
            }
        return json.dumps(masked, ensure_ascii=False, default=str)[:500]
