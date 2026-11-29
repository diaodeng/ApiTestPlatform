"""工单 AI 分析结果按 schema 清洗的回归测试。

背景：工单 INC00001920244（task_2046322511408128，prod 环境）AI 分析中，
deepseek-v4-flash（经 ai-router 中转，Provider shuidi）未被 codex
--output-schema 真实约束，输出了 schema 外字段（ticket_no、merchant_name、
version、root_cause_type），并把 evidence 写成 {source, content} 对象数组，
导致结果被丢弃（AI_WORKER_RESULT_INVALID）。同时该失败分支存在
invalid_result_token_usage 先使用后赋值的 UnboundLocalError，掩盖了真实失败原因。
"""

import json

from services.ticket_ai_result_schema_service import TicketAiResultSchemaService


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


def test_sanitize_removes_extra_fields():
    """schema 外的额外字段应被剔除并记录清洗动作。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [],
        "ticket_no": "INC00001920244",
        "merchant_name": "MN(万宁)",
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert "ticket_no" not in cleaned
    assert "merchant_name" not in cleaned
    assert cleaned["root_cause"] == "r"
    assert any("ticket_no" in action for action in actions)


def test_sanitize_flattens_evidence_object_entries():
    """evidence 元素为 {source, content} 对象时应拼接为字符串。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [
            {"source": "logs/app.log:100", "content": "出现 NullPointerException"},
            {"source": "", "content": "只有内容的证据"},
            {"source": "只有来源"},
            "正常的字符串证据",
        ],
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["evidence"][0] == "logs/app.log:100: 出现 NullPointerException"
    assert cleaned["evidence"][1] == "只有内容的证据"
    assert cleaned["evidence"][2] == "只有来源"
    assert cleaned["evidence"][3] == "正常的字符串证据"
    # 只有三条非字符串元素产生清洗动作
    assert len(actions) == 3


def test_sanitize_serializes_other_type_evidence_entries():
    """evidence 元素为数字/None 等其他类型时应 JSON 序列化保留信息。"""
    schema = _build_schema()
    payload = {"ticket_id": "1", "root_cause": "r", "evidence": [123, None]}

    cleaned, _actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["evidence"][0] == "123"
    assert cleaned["evidence"][1] == "null"


def test_sanitize_keeps_valid_result_untouched():
    """已符合 schema 的结果不应产生任何清洗动作。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": ["a", "b"],
        "needs_human_review": False,
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert actions == []
    assert cleaned == payload


def test_sanitize_ignores_evidence_rules_when_schema_requires_objects():
    """schema 自身要求 evidence 为对象时不应做归一化（清洗只服务当前字符串约定）。"""
    schema = _build_schema()
    schema["properties"]["evidence"] = {"type": "array", "items": {"type": "object"}}
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [{"source": "s", "content": "c"}],
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["evidence"] == [{"source": "s", "content": "c"}]
    assert actions == []


def test_real_invalid_result_from_inc00001920244_passes_after_sanitize():
    """用真实失败任务的 result.json 结构验证清洗后可整体通过 schema 校验。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "2046301603089408",
        "ticket_no": "INC00001920244",
        "project_id": "2015502723587072",
        "merchant_name": "MN(万宁)",
        "version_key": "wemn_vender_master_1.4.0.x",
        "version": "1.4.0.5",
        "repo_url": "git@gitlab.dmall.com:cpos-group/cpos-df.git",
        "branch_name": "wemn_vender_master_1.4.0.x",
        "root_cause_type": "code_defect",
        "root_cause": "POS 客户端 VMS 礼券核销缓存存在竞态缺陷。",
        "analysis_summary": "摘要",
        "related_files": ["interface/vms_voucher_interface.py"],
        "related_functions": ["redeem_params_cache"],
        "fix_suggestion": "修复建议",
        "confidence": 0.88,
        "evidence": [
            {"source": "原始日志:source_logs/2026-09-02_pos.log.23:9621-9629", "content": "核销返回 REDEEMED"},
            {"source": "原始日志:source_logs/2026-09-02_pos.log.24:1020-1040", "content": "创建 dataType=14 回滚任务"},
        ],
        "risk_items": ["偶发"],
        "next_steps": ["与 VMS 团队核实"],
    }

    cleaned, _actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert "ticket_no" not in cleaned
    assert "root_cause_type" not in cleaned
    assert all(isinstance(item, str) for item in cleaned["evidence"])
    # required 字段在清洗后仍然齐全
    for field in schema["required"]:
        assert field in cleaned
    # 结果可被序列化回传
    json.dumps(cleaned, ensure_ascii=False)


def test_sanitize_splits_numbered_string_into_array_for_inc00002281389():
    """工单 INC00002281389（task_2072861612686336，prod）回归：qwen3.8-flash-ali
    把 risk_items/next_steps 写成一整段编号 Markdown 字符串，schema 校验失败
    导致 36 分钟分析结果被丢弃。清洗后应按编号切分为字符串数组并通过校验。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "2072847544220672",
        "root_cause": "## 根因\n\n主因：门店确认日结时段配置与实际交班时间错配。",
        "evidence": ["source_logs/2026-11-16_pos.log.1:9787: eodStoreTime 配置"],
        # 真实失败现场形态：多条要点挤在一个字符串，条目间以换行+编号分隔
        "risk_items": (
            "1. **营业日数据风险**：22:03 以记账日 `2026-11-17` 提交了 `Confirm EOD`，可能与 11-17 正常日结冲突。\n"
            "2. **前后端记账日不一致**：心跳响应服务端 `businessDay=2026-11-16`，本地已翻到 `2026-11-17`。\n"
            "3. **收银现场影响**：强制日结弹窗在 `SaleScreen:销售页面` 反复弹出，存在交易中断与漏收风险。"
        ),
        "next_steps": (
            "1. 请运营/实施导出门店 3969 当前 `eodStoreTime` 全量配置。\n"
            "2. 拉取 POS1（`orgNo=577854`、`posId=1`）日志检索确认。"
        ),
        # prevention_actions 是双类型字段，string 应保持原样不折腾
        "prevention_actions": "1. 新门店实施时增加一致性检查项。2. 统一催办弹窗状态机规范。",
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    # 编号文本被切分为数组，编号前缀保留
    assert isinstance(cleaned["risk_items"], list) and len(cleaned["risk_items"]) == 3
    assert cleaned["risk_items"][0].startswith("1. **营业日数据风险**")
    assert cleaned["risk_items"][2].startswith("3. **收银现场影响**")
    assert isinstance(cleaned["next_steps"], list) and len(cleaned["next_steps"]) == 2
    # 双类型字段的 string 保持原样
    assert isinstance(cleaned["prevention_actions"], str)
    # 产生清洗动作说明
    assert any("risk_items" in action and "string" in action for action in actions)
    json.dumps(cleaned, ensure_ascii=False)


def test_sanitize_wraps_unsplittable_string_into_single_item_array():
    """无法按编号/换行切分的字符串应整体包成单元素数组，不丢内容。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [],
        "risk_items": "存在记账日冲突风险",
    }

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["risk_items"] == ["存在记账日冲突风险"]
    assert any("risk_items" in action for action in actions)


def test_sanitize_numbered_split_requires_sequential_numbers():
    """编号不连续时不应按编号切分（防止正文中数字+句点误切），退化为换行切分。"""
    schema = _build_schema()
    payload = {
        "ticket_id": "1",
        "root_cause": "r",
        "evidence": [],
        # "1." 之后是 "3."，不是连续编号；且中间有换行
        "risk_items": "1. 第一条\n正文里说 1.20 元\n3. 第三条",
    }

    cleaned, _actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    # 不按编号切（编号不连续），但内容不丢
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

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["evidence"] == ["a.log:1: 证据内容"]
    assert cleaned["risk_items"][0] == "123"
    assert cleaned["risk_items"][1] == '{"detail": "对象风险"}'
    assert len(actions) == 3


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

    cleaned, actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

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

    cleaned, _actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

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

    cleaned, _actions = TicketAiResultSchemaService.sanitize_result_payload(payload, schema)

    assert cleaned["opaque_plan"] == ["纯文本条目"]
