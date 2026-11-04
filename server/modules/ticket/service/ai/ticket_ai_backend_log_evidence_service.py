"""AI 分析任务的后端日志取证准备服务（二期：evidence 预置）。

职责：
- 读取 sys_config `ticket.logPull.backendLog`，判断本任务是否启用后端日志取证；
- 从工单上下文提取 tid（三段式 trace 标识），组 LOG_PROBE_RUNTIME JSON
  （配置透传 + 凭证解析出的 Cookie，仅内存，随 payload 下发即弃）；
- 为提示词生成"后端日志证据说明"段（evidence 目录索引文件引导）。

编排边界：本服务只做"取证准备"（配置解析 + tid 提取 + 运行时组装），
不直接下发探查请求（下发在 Agent 端 worker 启动前执行，见
client_new/services/ticket_ai_analysis_service.py 的预拉取段）。

开源合规：本服务零公司内容，端点/应用/tid 正则全部来自 sys_config 配置。
"""

from __future__ import annotations

import json
import re
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.service.log_pull.ticket_backend_log_probe_service import (
    BACKEND_LOG_CONFIG_KEY,
    TicketBackendLogProbeService,
)

# workspace 内证据目录（与 Agent 端预拉取落盘路径约定一致）
EVIDENCE_DIR_NAME = "evidence"

# 后端日志证据索引文件名（Agent 预拉取后写入，提示词引导 AI 首先阅读）
EVIDENCE_INDEX_FILE = "evidence/backend_logs/INDEX.md"


class TicketAiBackendLogEvidenceService:
    """AI 分析任务的后端日志取证准备（服务端侧）。"""

    # tid 默认提取正则（三段式：十六进制.数字.13~14位毫秒）；可被配置
    # tidPatterns 覆盖——配置优先，正则全部来自配置，代码零公司内容。
    DEFAULT_TID_PATTERNS = [
        r"\b([0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14})\b",
        r'"traceId"\s*:\s*"([0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14})"',
    ]

    @classmethod
    def get_probe_config(cls, db: Session) -> dict[str, Any]:
        """读取后端日志探查配置（未配置/非法时返回空 dict）。"""
        try:
            config_row = TicketLogPullDao.get_config_row(db, BACKEND_LOG_CONFIG_KEY)
        except Exception as exc:
            logger.warning(f"读取后端日志探查配置失败（跳过取证准备）: {exc}")
            return {}
        raw = getattr(config_row, "config_value", None)
        try:
            config = json.loads(raw) if raw else {}
        except (TypeError, json.JSONDecodeError):
            config = {}
        return config if isinstance(config, dict) else {}

    @classmethod
    def extract_tid(cls, ticket: Any, config: dict[str, Any]) -> str:
        """从工单字段提取 tid（title/description 优先级从高到低，取第一个三段式命中）。

        :param ticket: 工单 ORM 对象（读 title/description/extraData）
        :param config: 后端日志探查配置（tidPatterns 可覆盖默认正则）
        :return: 三段式 tid 字符串；未命中返回空串
        """
        patterns = [str(p) for p in (config.get("tidPatterns") or []) if str(p).strip()]
        if not patterns:
            patterns = cls.DEFAULT_TID_PATTERNS
        # 提取文本源：标题/描述 + 评论线索键（extraData 中常见 tid 线索可后续扩展）
        sources = [
            str(getattr(ticket, "title", None) or ""),
            str(getattr(ticket, "description", None) or ""),
        ]
        extra_data = getattr(ticket, "extra_data", None)
        if isinstance(extra_data, dict):
            hints = extra_data.get("log_pull_hints")
            if isinstance(hints, dict):
                sources.append(str(hints.get("traceId") or hints.get("tid") or ""))
        for text in sources:
            if not text:
                continue
            for pattern in patterns:
                try:
                    match = re.search(pattern, text)
                except re.error as exc:
                    logger.warning(f"tid 提取正则非法（跳过该模式）: {pattern} -> {exc}")
                    continue
                if match:
                    return match.group(1).strip()
        return ""

    @classmethod
    def build_evidence_runtime(cls, db: Session, config: dict[str, Any]) -> dict[str, Any]:
        """组装 LOG_PROBE_RUNTIME（复用一期 build_agent_runtime：配置透传+Cookie 仅内存）。"""
        return TicketBackendLogProbeService.build_agent_runtime(db, config)

    @classmethod
    def prepare_evidence_context(
        cls, db: Session, ticket: Any
    ) -> dict[str, Any] | None:
        """任务执行前的取证准备总入口：返回需并入 providerEnv 的取证上下文。

        返回 None 表示本任务不启用后端日志取证（功能未开/未提取到 tid/凭证缺失），
        调用方按无该能力处理，不阻断分析任务。

        :return: {"logProbeRuntime": <LOG_PROBE_RUNTIME JSON dict>, "tid": <tid>}
        """
        config = cls.get_probe_config(db)
        if not config or not config.get("enabled", True):
            logger.info("后端日志取证未启用（配置缺失或 enabled=false），跳过")
            return None
        tid = cls.extract_tid(ticket, config)
        if not tid:
            logger.info("工单未提取到三段式 tid，跳过后端日志取证准备")
            return None
        try:
            runtime = cls.build_evidence_runtime(db, config)
        except Exception as exc:
            # 凭证缺失/过期不阻断分析任务：跳过该数据源并留痕
            logger.warning(f"后端日志取证运行时组装失败（跳过该数据源）: {exc}")
            return None
        logger.info(f"后端日志取证准备完成 | tid={tid} | apps={len(runtime.get('apps') or [])}")
        return {"logProbeRuntime": runtime, "tid": tid}

    @classmethod
    def build_prompt_block(cls, evidence_enabled: bool, workspace_placeholder: str = "{workspace_path}") -> str:
        """生成提示词的"后端日志证据"段（未启用返回空串）。

        :param evidence_enabled: 是否启用（Agent 端会按 INDEX.md 是否存在自行判断实际内容）
        :param workspace_placeholder: workspace 占位符（服务端组 prompt 时未解析路径）
        """
        if not evidence_enabled:
            return ""
        return (
            f"\n后端日志证据（可选数据源）:\n"
            f"- 若 {workspace_placeholder}/evidence/backend_logs/INDEX.md 存在，请先阅读它：\n"
            f"  其中列出了已预取的后端应用日志（按 tid 检索的命中行，含源文件与行号）。\n"
            f"- 证据不足时可直接阅读 INDEX.md 中列出的日志文件（位于 evidence/backend_logs/ 下）。\n"
            f"- evidence 目录为只读取证产物，不要修改或删除其中的文件。\n"
        )
