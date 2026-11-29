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


def _build_object_array_schema() -> dict:
    """构造含"元素为对象的数组字段"的最小 schema（对齐 INC00002334448 漂移形态）。"""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "ticket_id": {"type": ["integer", "string"]},
            "root_cause": {"type": "string"},
            "suspected_systems": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "system": {"type": "string", "description": "系统/应用编码"},
                        "priority": {"type": ["integer", "string"], "description": "排查优先级"},
                        "reason": {"type": "string", "description": "为什么排查该系统"},
                    },
                },
                "default": [],
            },
            "diagnostic_plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step": {"type": ["integer", "string"], "description": "步骤序号"},
                        "objective": {"type": "string", "description": "该步诊断目标"},
                    },
                },
                "default": [],
            },
            # 元素对象没有纯 string 属性：意图不明，清洗层不得猜测
            "opaque_plan": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"count": {"type": "integer"}},
                },
                "default": [],
            },
        },
        "required": ["ticket_id", "root_cause"],
    }


def test_sanitize_wraps_string_items_into_object_with_first_string_property():
    """元素应为 object 的数组收到 string 时，应包进第一个纯 string 属性。"""
    schema = _build_object_array_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "suspected_systems": ["cpos-df 价格上浮逻辑空转", "rta-promotion-core 渠道促销范围"],
        "diagnostic_plan": ["第一步查 extend_info 是否缺字段"],
    }

    cleaned, actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    # suspected_systems 的承载属性是 system（首个纯 string 属性）
    assert cleaned["suspected_systems"][0] == {"system": "cpos-df 价格上浮逻辑空转"}
    assert cleaned["suspected_systems"][1] == {"system": "rta-promotion-core 渠道促销范围"}
    # diagnostic_plan 首个纯 string 属性是 objective（step 是双类型不承载长文本）
    assert cleaned["diagnostic_plan"] == [{"objective": "第一步查 extend_info 是否缺字段"}]
    assert any("suspected_systems[0]" in action for action in actions)


def test_sanitize_combined_string_field_and_object_items():
    """diagnostic_plan 整体为 string 时先包裹数组，再逐元素包对象（INC00002334448 全链路）。"""
    schema = _build_object_array_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "final_summary": "模型自创的总结字段",
        "diagnostic_plan": "1. 查商品主数据 2. 查促销命中",
    }

    cleaned, _actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert "final_summary" not in cleaned
    assert cleaned["diagnostic_plan"] == [{"objective": "1. 查商品主数据 2. 查促销命中"}]


def test_sanitize_keeps_object_items_without_string_property_untouched():
    """元素对象没有纯 string 属性时应保持原样，交由校验层报错。"""
    schema = _build_object_array_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "opaque_plan": ["纯文本条目"],
    }

    cleaned, _actions = TicketAiResultSchemaUtil.sanitize_result_payload(payload, schema)

    assert cleaned["opaque_plan"] == ["纯文本条目"]


def test_build_object_array_contract_text_lists_object_arrays():
    """结构约定文本应覆盖全部对象元素数组字段并带子字段说明。"""
    schema = _build_object_array_schema()

    text = TicketAiResultSchemaUtil.build_object_array_contract_text(schema)

    assert "suspected_systems" in text
    assert '"system": <系统/应用编码>' in text
    assert "diagnostic_plan" in text
    assert '"objective": <该步诊断目标>' in text
    # 无对象元素数组的 schema 应返回空串
    assert TicketAiResultSchemaUtil.build_object_array_contract_text(_build_schema()) == ""
