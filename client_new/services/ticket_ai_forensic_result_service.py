"""工单取证 Worker 的独立回执契约与落盘产物读取。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ForensicFindingsOutcome:
    """保存取证文件读取结果，明确区分缺失、不可读和契约错误。"""

    payload: dict[str, Any] | None = None
    error_code: str = ""
    message: str = ""


class TicketAiForensicResultService:
    """只负责取证文件契约，不承担 Worker 执行或标准分析结果清洗。"""

    @staticmethod
    def ack_schema() -> dict[str, Any]:
        """生成 CLI 最终回执 schema；实际线索始终从 findings.json 读取。"""
        return {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["ok"]},
                "findingsFile": {"type": "string", "enum": ["findings.json"]},
                "findingCount": {"type": "integer", "minimum": 0},
            },
            "required": ["status", "findingsFile", "findingCount"],
            "additionalProperties": False,
        }

    @staticmethod
    def read_findings(workspace_dir: Path) -> ForensicFindingsOutcome:
        """兼容 UTF-8 BOM 读取线索，并校验汇总实际需要的对象/数组结构。"""
        findings_file = workspace_dir / "findings.json"
        try:
            # PowerShell 的 UTF-8 输出可能带 BOM；这不属于模型生成坏 JSON。
            text = findings_file.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return ForensicFindingsOutcome(
                error_code="AI_SLICE_FINDINGS_MISSING",
                message="取证文件 findings.json 不存在，Worker 尚未完成线索落盘",
            )
        except (OSError, UnicodeError):
            return ForensicFindingsOutcome(
                error_code="AI_SLICE_FINDINGS_UNREADABLE",
                message="取证文件 findings.json 无法读取或不是有效的 UTF-8 编码",
            )
        try:
            payload = json.loads(text)
        except (ValueError, RecursionError):
            return ForensicFindingsOutcome(
                error_code="AI_SLICE_FINDINGS_JSON_INVALID",
                message="取证文件 findings.json 已存在，但 JSON 损坏或被截断",
            )
        if not TicketAiForensicResultService.is_valid_findings(payload):
            return ForensicFindingsOutcome(
                error_code="AI_SLICE_FINDINGS_INVALID",
                message="取证文件 findings.json 结构错误，需包含 slices 及对象形式的 findings",
            )
        return ForensicFindingsOutcome(payload=payload)

    @staticmethod
    def is_valid_findings(payload: Any) -> bool:
        """验证线索可被汇总读取，保留检索完成但零命中的合法结果。"""
        if (
            not isinstance(payload, dict)
            or not isinstance(payload.get("slices"), list)
            or not payload["slices"]
        ):
            return False
        for segment in payload["slices"]:
            if not isinstance(segment, dict) or not isinstance(segment.get("findings"), list):
                return False
            for finding in segment["findings"]:
                if not isinstance(finding, dict):
                    return False
                # 空对象或空摘要不能作为“非零线索”推进汇总。
                if not isinstance(finding.get("summary"), str) or not finding["summary"].strip():
                    return False
        return True

    @staticmethod
    def repair_prompt() -> str:
        """取证纠错只要求完成检索与文件写入，不索取普通分析结果。"""
        return (
            "上一轮取证尚未产出可读取的 findings.json。请继续当前取证任务，"
            "必须实际执行目标日志的检索并将线索写入工作区 findings.json；"
            "不得仅回复准备中或假称已写入。文件必须为 UTF-8 JSON，结构为 "
            '{"slices":[{"sliceNo":1,"target":"目标文件","findings":'
            '[{"summary":"线索摘要","file":"日志文件","lineStart":1,"lineEnd":1}]}]}。'
            "遵守原任务的目标文件与检索范围；实际检索后没有命中可写 findings:[]，"
            "不要编造线索。写入完成后只回复 "
            '{"status":"ok","findingsFile":"findings.json","findingCount":实际条数}，'
            "不要输出 root_cause 等最终分析字段。"
        )
