"""工单 AI 分析结果 schema 清洗工具（服务端镜像）回归测试。

背景：工单 INC00002281389（task_2072861612686336，prod）AI 分析中，
qwen3.8-flash-ali 把 risk_items/next_steps 写成一整段编号 Markdown 字符串，
schema 严格要求 array 导致结果被丢弃（AI_WORKER_RESULT_INVALID）。
服务端缓存复用路径的 sanitize 与 Agent 端 ticket_ai_result_schema_service
为同构镜像实现，本测试保证两侧口径一致。
"""

from modules.ticket.util.ticket_ai_result_schema_util import TicketAiResultSchemaUtil


def _build_schema() -> dict:
    """构造与服务端 _build_result_schema 一致的最小 schema。"""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ticket_id": {"type": ["integer", "string"]},
            "root_cause": {"type": "string"},
            "confidence": {"type": ["number", "string"]},
            "evidence": {"type": "array", "items": {"type": "string"}, "default": []},
            "risk_items": {"type": "array", "items": {"type": "string"}, "default": []},
            "next_steps": {"type": "array", "items": {"type": "string"}, "default": []},
            "prevention_actions": {"type": ["array", "string"], "default": []},
            "needs_human_review": {"type": "boolean"},
        },
        "required": ["ticket_id", "root_cause", "evidence"],
    }


def test_sanitize_splits_numbered_string_into_array():
    """编号 Markdown 字符串应按编号切分为字符串数组，编号前缀保留。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "2072847544220672",
        "root_cause": "主因：门店确认日结时段配置与实际交班时间错配。",
        "evidence": ["source_logs/2026-11-16_pos.log.1:9787: eodStoreTime 配置"],
        "risk_items": (
            "1. **营业日数据风险**：22:03 以记账日 `2026-11-17` 提交了 `Confirm EOD`。\n"
            "2. **前后端记账日不一致**：心跳响应服务端 `businessDay=2026-11-16`。\n"
            "3. **收银现场影响**：强制日结弹窗反复弹出。"
        ),
        "next_steps": (
            "1. 请运营/实施导出门店 3969 当前 `eodStoreTime` 全量配置。\n"
            "2. 拉取 POS1 日志检索确认。"
        ),
        # 双类型字段的 string 保持原样
        "prevention_actions": "1. 新门店实施时增加一致性检查项。2. 统一催办弹窗状态机规范。",
    }

    cleaned, actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert isinstance(cleaned["risk_items"], list) and len(cleaned["risk_items"]) == 3
    assert cleaned["risk_items"][0].startswith("1. **营业日数据风险**")
    assert cleaned["risk_items"][2].startswith("3. **收银现场影响**")
    assert isinstance(cleaned["next_steps"], list) and len(cleaned["next_steps"]) == 2
    assert isinstance(cleaned["prevention_actions"], str)
    assert any("risk_items" in action and "string" in action for action in actions)


def test_sanitize_wraps_unsplittable_string_into_single_item_array():
    """无法按编号/换行切分的字符串应整体包成单元素数组，不丢内容。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [],
        "risk_items": "存在记账日冲突风险",
    }

    cleaned, _actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert cleaned["risk_items"] == ["存在记账日冲突风险"]


def test_sanitize_numbered_split_requires_sequential_numbers():
    """编号不连续时不应按编号切分（防止正文数字误切），但内容不丢。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [],
        # "1." 之后是 "3."，不是连续编号
        "risk_items": "1. 第一条\n正文里说 1.20 元\n3. 第三条",
    }

    cleaned, _actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert isinstance(cleaned["risk_items"], list)
    joined = "".join(cleaned["risk_items"])
    assert "第一条" in joined and "1.20 元" in joined and "第三条" in joined


def test_sanitize_array_items_coerced_to_string():
    """array 元素为对象/数字时应归一化为字符串（evidence 走专用拼接）。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [{"source": "a.log:1", "content": "证据内容"}],
        "risk_items": [123, {"detail": "对象风险"}],
    }

    cleaned, actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert cleaned["evidence"] == ["a.log:1: 证据内容"]
    assert cleaned["risk_items"][0] == "123"
    assert cleaned["risk_items"][1] == '{"detail": "对象风险"}'
    assert len(actions) == 3


def test_sanitize_keeps_valid_result_untouched():
    """已符合 schema 的结果不应产生任何清洗动作。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": ["a", "b"],
        "risk_items": ["风险一"],
        "next_steps": ["步骤一"],
        "needs_human_review": False,
    }

    cleaned, actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert actions == []
    assert cleaned == payload
