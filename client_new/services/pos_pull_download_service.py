"""POS 日志拉取下载分流执行器（requestType=pos_pull_download，方案B）。

设计依据（wiki/features/ticket-ai-diag-config-and-mcp.md 方案B，2026-11-17）：
- 服务端 POS 日志拉取链路（提交/轮询/状态机/审计/凭证）原封不动，服务端照常
  下载；仅在 AI 自助场景（pull_source_scene=ai_self_service）拿到一次性下载
  地址（command_result_url）后，旁路派发本节点下载，产物落 AI 任务工作区
  evidence/pos/{recordId}/ 供 codex worker 在沙箱内直接检索。
- best-effort：本执行器失败不影响服务端自身下载与状态机，服务端侧 fire-and-forget。
- 凭证不下发：消息里只有一次性下载 URL 与任务定位信息，无任何凭证。

职责：
- 解析 AI 任务工作区（与服务端 prompt 占位符同源：AgentConfig.ticket_ai_workspace_root
  → mapping.workspaceRoot → get_client_root_dir()/storage/ticket_ai_analysis）；
- httpx 流式下载压缩包（带重试）→ 解压（zip/7z/tar/gz 等常见格式）落证据目录；
- 生成/追加 evidence/pos/{recordId}/INDEX.md 索引（AI 提示词约定首先阅读索引）；
- 返回结构化摘要（evidenceDir/文件清单/大小），服务端仅留痕不改状态机。

线程模型：同步实现体（网络/文件 IO，大包可达分钟级），handle_request 用
asyncio.to_thread 包装，不阻塞 Agent 事件循环导致心跳停发。
"""

from __future__ import annotations

import asyncio
import os
import tarfile
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
from loguru import logger
from server.config import AgentConfig
from utils.common import get_client_root_dir

# workspace 内证据根目录（与服务端 EVIDENCE_DIR_NAME、提示词段约定一致）
EVIDENCE_ROOT = "evidence"
# POS 拉取证据子目录（每个拉取记录一个独立子目录，避免多记录互相覆盖）
POS_SUBDIR = "pos"
INDEX_FILE_NAME = "INDEX.md"

# 下载重试次数与单次超时（压缩包可达百 MB 级，读超时放宽）
_DOWNLOAD_RETRIES = 2
_DOWNLOAD_TIMEOUT = httpx.Timeout(300.0, connect=10.0)


def _mask_url(url: str) -> str:
    """日志脱敏：一次性下载 URL 只保留路径段，去掉 query（可能含临时票据）。"""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"


class PosPullDownloadService:
    """POS 拉取下载分流执行入口（Agent server 路由调用）。"""

    @classmethod
    async def handle_request(cls, message_data: dict) -> dict:
        """处理服务端下发的下载分流请求，返回统一结构摘要。

        请求参数：recordId（拉取记录ID，必填）、resultUrl（一次性下载地址，必填）、
        taskId（AI 分析任务ID，必填）、ticketId（工单ID，可选，用于工作区定位）。

        返回（成功）：{success, evidenceDir（相对工作区）, files, fileCount,
        totalBytes, indexFile}；失败时 success=False + message。
        """
        record_id = str(message_data.get("recordId") or "").strip()
        result_url = str(message_data.get("resultUrl") or "").strip()
        task_id = str(message_data.get("taskId") or "").strip()
        ticket_id = str(message_data.get("ticketId") or "").strip()
        if not record_id or not result_url or not task_id:
            missing = [k for k, v in (("recordId", record_id), ("resultUrl", result_url), ("taskId", task_id)) if not v]
            return {"success": False, "message": f"缺少必要参数: {','.join(missing)}"}

        try:
            return await asyncio.to_thread(
                cls._run_sync, record_id, result_url, task_id, ticket_id
            )
        except Exception as exc:  # pragma: no cover - 兜底（_run_sync 内部已兜，双保险）
            logger.exception(f"POS拉取下载分流执行异常: record_id={record_id}, error={exc}")
            return {"success": False, "message": f"POS拉取下载执行异常：{exc}"}

    # ---------- 同步实现体（线程池中执行） ----------

    @classmethod
    def _run_sync(cls, record_id: str, result_url: str, task_id: str, ticket_id: str) -> dict:
        """下载+解压+索引（同步实现，调用方必须在线程池中调用）。"""
        workspace_dir = cls._resolve_workspace_dir(ticket_id, task_id)
        # 证据目录按拉取记录隔离：evidence/pos/{recordId}/
        evidence_dir = Path(workspace_dir) / EVIDENCE_ROOT / POS_SUBDIR / record_id
        evidence_dir.mkdir(parents=True, exist_ok=True)

        # 下载（带重试）：临时文件后缀保留原 URL 文件名后缀，供解压器识别格式
        archive_name = _derive_archive_name(result_url, record_id)
        archive_path = evidence_dir / f"__downloading_{archive_name}"
        final_path = evidence_dir / archive_name
        cls._download_with_retry(result_url, archive_path)
        size = archive_path.stat().st_size
        # 下载完成原子改名，避免中断留下的半个包被误解析
        archive_path.replace(final_path)

        # 解压到子目录（保持包内目录结构），失败保留压缩包本身仍可被 AI 检索
        extract_dir = evidence_dir / "extracted"
        files: list[str] = []
        extract_error = ""
        try:
            files = cls._extract_archive(final_path, extract_dir)
        except Exception as exc:
            extract_error = f"{type(exc).__name__}: {exc}"
            logger.warning(f"POS拉取下载分流解压失败（保留原始压缩包）: record_id={record_id}, "
                           f"error={extract_error}")

        index_path = cls._write_index(
            evidence_dir=evidence_dir,
            record_id=record_id,
            task_id=task_id,
            archive_name=final_path.name,
            archive_size=size,
            files=files,
            extract_error=extract_error,
        )
        summary = {
            "success": True,
            "evidenceDir": os.path.relpath(evidence_dir, workspace_dir).replace("\\", "/"),
            "indexFile": os.path.relpath(index_path, workspace_dir).replace("\\", "/"),
            "archiveName": final_path.name,
            "archiveBytes": size,
            "fileCount": len(files),
            "files": files[:50],
            "extractError": extract_error,
        }
        logger.info(
            f"POS拉取下载分流完成 | record_id={record_id}, task_id={task_id}, "
            f"archive={final_path.name}({size}B), files={len(files)}, "
            f"extract_error={extract_error or 'none'}"
        )
        return summary

    @classmethod
    def _resolve_workspace_dir(cls, ticket_id: str, task_id: str) -> Path:
        """解析 AI 任务工作区目录（与服务端 AI 分析链路同源口径）。

        优先级：AgentConfig.ticket_ai_workspace_root → get_client_root_dir()/
        storage/ticket_ai_analysis；目录结构 {root}/ticket_{ticketId}/task_{taskId}/。
        """
        config = AgentConfig.read_config()
        workspace_root_text = str(getattr(config, "ticket_ai_workspace_root", "") or "").strip()
        if workspace_root_text:
            workspace_root = Path(workspace_root_text).expanduser()
            if not workspace_root.is_absolute():
                workspace_root = workspace_root.resolve()
        else:
            workspace_root = get_client_root_dir() / "storage" / "ticket_ai_analysis"
        workspace_dir = workspace_root / f"ticket_{ticket_id or 'unknown'}" / f"task_{task_id}"
        workspace_dir.mkdir(parents=True, exist_ok=True)
        return workspace_dir

    @staticmethod
    def _download_with_retry(url: str, target_path: Path) -> None:
        """流式下载压缩包（带重试；失败时清理半包后抛出最后一个异常）。"""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        last_exc: Exception | None = None
        for attempt in range(1, _DOWNLOAD_RETRIES + 1):
            try:
                with httpx.stream("GET", url, timeout=_DOWNLOAD_TIMEOUT, follow_redirects=True) as response:
                    response.raise_for_status()
                    with target_path.open("wb") as file_obj:
                        for chunk in response.iter_bytes():
                            if chunk:
                                file_obj.write(chunk)
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    f"POS拉取下载第{attempt}次尝试失败 | url={_mask_url(url)}, "
                    f"error={type(exc).__name__}: {exc}"
                )
                target_path.unlink(missing_ok=True)
        raise RuntimeError(f"POS拉取下载失败（已重试{_DOWNLOAD_RETRIES}次）: {last_exc}") from last_exc

    @staticmethod
    def _extract_archive(archive_path: Path, extract_dir: Path) -> list[str]:
        """解压压缩包到证据目录（zip/tar 系内联支持；其他格式保留原包交 AI 检索）。

        说明：与 ticket_ai_analysis_service._extract_archive_sync 相比收窄了格式面
        （POS 拉取产物实测为 zip）；7z/rar 等格式不在本执行器引入额外依赖，
        解压失败时保留原压缩包，AI 仍可直接检索包内不可读时由服务端内容回传兜底。
        :param archive_path: 压缩包路径
        :param extract_dir: 解压目录
        :return: 解压出的文件相对路径列表
        """
        extract_dir.mkdir(parents=True, exist_ok=True)
        name = archive_path.name.lower()
        files: list[str] = []
        if name.endswith(".zip"):
            with zipfile.ZipFile(archive_path, "r") as zip_ref:
                for member in zip_ref.namelist():
                    if member.endswith("/"):
                        continue
                    zip_ref.extract(member, extract_dir)
                    files.append(member)
            return files
        if tarfile.is_tarfile(archive_path):
            with tarfile.open(archive_path) as archive:
                for member in archive.getmembers():
                    if member.isdir() or member.issym():
                        continue
                    archive.extract(member, extract_dir)
                    files.append(member.name)
            return files
        raise ValueError(f"不支持的压缩包格式（保留原始压缩包）: {archive_path.name}")

    @classmethod
    def _write_index(
        cls,
        evidence_dir: Path,
        record_id: str,
        task_id: str,
        archive_name: str,
        archive_size: int,
        files: list[str],
        extract_error: str,
    ) -> Path:
        """生成 INDEX.md 证据索引（AI 按此索引优先阅读）。"""
        lines = [
            "# POS 日志拉取证据索引",
            "",
            f"- 拉取记录ID: `{record_id}`",
            f"- AI 分析任务ID: `{task_id}`",
            f"- 生成时间: {datetime.now().isoformat(timespec='seconds')}",
            f"- 原始压缩包: `{archive_name}`（{archive_size} 字节）",
            "",
        ]
        if extract_error:
            lines.extend([
                f"> ⚠️ 解压失败（{extract_error}），仅保留原始压缩包；请直接检索压缩包或改用服务端内容回传。",
                "",
            ])
        else:
            lines.extend([
                "## 解压文件清单（相对本文件所在目录）",
                "",
            ])
            lines.extend(f"- `{name}`" for name in files[:50])
            if len(files) > 50:
                lines.append(f"- （其余 {len(files) - 50} 个文件略，可直接按文件名检索）")
        lines.append("")
        lines.append("> 本目录为只读取证产物：服务端拉取链路的同步副本，可直接作为 evidence 引用。")
        index_path = evidence_dir / INDEX_FILE_NAME
        with open(index_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        return index_path


def _derive_archive_name(result_url: str, record_id: str) -> str:
    """从一次性下载 URL 推导本地归档文件名（保留后缀供解压器识别格式）。

    URL 可能含临时票据 query，只取路径段文件名；无后缀时默认 .zip
    （POS 拉取产物实测格式）。
    """
    from urllib.parse import unquote, urlparse

    parsed = urlparse(result_url)
    raw_name = Path(unquote(parsed.path)).name or f"pos_pull_{record_id}"
    if "." not in raw_name:
        raw_name = f"{raw_name}.zip"
    return raw_name
