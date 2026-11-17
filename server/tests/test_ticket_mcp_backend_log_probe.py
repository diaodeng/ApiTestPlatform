"""MCP 后端日志探查回调接口回归测试（pull_backend_logs 服务端侧）。

背景（2026-11-17，P1b）：AI 诊断 Worker 通过 MCP 工具 pull_backend_logs 发起
后端日志探查。设计口径：
1. 复用 TicketBackendLogProbeService.probe 现有链路（派发回 Agent 执行+留痕）；
2. 动作白名单只放 locate/fetch（list-apps/list-files 属页面运维动作）；
3. tid/keywords 必须二选一；关键字数量/长度与执行器上限对齐；
4. 探查未配置/凭证缺失时返回可读错误（不暴露堆栈）。

接口层依赖探查配置与 Agent 网关，测试聚焦请求模型校验逻辑（纯 Pydantic，
无需 DB）；probe 编排行为由既有探查域测试覆盖。
运行环境：不依赖外部 MySQL 与 Agent。
"""

import pytest
from pydantic import ValidationError

from modules.ticket.controller.ticket_ai_mcp_controller import (
    MCP_BACKEND_LOG_KEYWORD_MAX_COUNT,
    McpBackendLogProbeRequestModel,
)


def _valid_payload(**overrides) -> dict:
    """构造最小合法请求体（tid 模式）。"""
    payload = {"action": "locate", "tid": "abc12345.1.1737000000000"}
    payload.update(overrides)
    return payload


def test_model_accepts_tid_mode():
    """tid 模式合法请求应通过并归一化字段。"""
    model = McpBackendLogProbeRequestModel(**_valid_payload(deep_scan=True, date_filter="2026-11-16"))
    assert model.action == "locate"
    assert model.tid == "abc12345.1.1737000000000"
    assert model.deep_scan is True
    assert model.date_filter == "2026-11-16"


def test_model_accepts_keywords_mode_with_camel_alias():
    """keywords 模式（camelCase 别名）应通过。"""
    model = McpBackendLogProbeRequestModel.model_validate(
        {"action": "fetch", "keywords": ["Dash QR", "amount"]}
    )
    assert model.action == "fetch"
    assert model.keywords == ["Dash QR", "amount"]
    assert model.tid is None


def test_model_rejects_invalid_action():
    """list-apps 等页面运维动作应被拒绝。"""
    with pytest.raises(ValidationError, match="action 仅支持"):
        McpBackendLogProbeRequestModel(**_valid_payload(action="list-apps"))


def test_model_rejects_missing_evidence_key():
    """tid 与 keywords 均缺失应拒绝。"""
    with pytest.raises(ValidationError, match="tid 或 keywords"):
        McpBackendLogProbeRequestModel(**{"action": "locate"})


def test_keyword_limit_constant_matches_executor():
    """关键字上限常量须与探查执行器（KEYWORD_MAX_COUNT=5）一致。"""
    assert MCP_BACKEND_LOG_KEYWORD_MAX_COUNT == 5
