from __future__ import annotations

import json
from typing import Any


def _type_name(value: Any) -> str:
    """
    返回值的 JSON 类型名，用于清洗动作描述。
    :param value: 任意值
    :return: JSON 类型名称（string/number/object 等）
    """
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


class TicketAiResultSchemaService:
    """工单 AI 分析结果清洗服务 — 供 Agent 结果解析与缓存复用前共用的纯函数集合。

    背景：部分模型（如 deepseek-v4-flash 经 ai-router 中转）即使被 Codex
    --output-schema 约束，仍会输出 schema 之外的字段（如 ticket_no、
    merchant_name、version、root_cause_type）或把 evidence 写成
    {source, content} 对象数组。这里在 schema 校验前做一次保守清洗：
    只处理"模型真实意图明确"的偏差，避免大范围兜底掩盖真实问题。
    """

    @classmethod
    def sanitize_result_payload(
        cls,
        payload: dict[str, Any],
        schema: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str]]:
        """
        按 schema 清洗模型输出，返回 (清洗后结果, 清洗动作说明列表)。
        清洗范围：
        1. 剔除 additionalProperties=False 时 schema 之外的额外字段（如 ticket_no）；
        2. evidence 数组元素为对象时，提取 source/content 拼接为字符串；
        3. evidence 数组元素为其他非字符串类型时序列化为 JSON 字符串；
        4. array 字段元素应为 object 却是 string 时，把字符串包进元素对象的
           第一个纯 string 属性（如 suspected_systems → {system: 文本}），
           仅当元素 schema 存在纯 string 属性时处理，意图不明的不动。
        :param payload: 模型输出的原始结果
        :param schema: 本次任务的输出 JSON Schema
        :return: (清洗后的结果, 清洗动作描述列表，如 ["$.ticket_no: 已剔除 schema 外额外字段"])
        """
        cleaned = dict(payload or {})
        actions: list[str] = []

        # 1. 剔除 schema 不允许的额外字段（模型自行附加的工单号、商家名等）。
        if schema.get("additionalProperties") is False:
            properties = schema.get("properties") or {}
            extra_keys = [key for key in cleaned if key not in properties]
            for key in extra_keys:
                cleaned.pop(key)
                actions.append(f"$.{key}: 已剔除 schema 外额外字段")

        # 2. 通用 string→array 归一化：schema 要求 array 而模型输出 string 时，
        #    按编号列表/换行模式切分为字符串数组（如 risk_items、next_steps 被模型
        #    写成 "1. xxx 2. xxx" 一整段编号文本）。切不开则整体包成单元素数组，
        #    保证下游 join/遍历消费方拿到的一定是数组。仅处理"模型真实意图明确"
        #    的场景，符合本服务保守清洗的定位。
        properties = schema.get("properties") or {}
        for key, value in list(cleaned.items()):
            field_schema = properties.get(key) or {}
            # 仅在字段类型严格为 array（不含 ["array","string"] 双类型）时归一化：
            # 双类型字段本身已兼容 string，保持原样不折腾。
            if field_schema.get("type") != "array":
                continue
            if not isinstance(value, str):
                continue
            split_items = cls._split_markdown_numbered_text(value)
            if len(split_items) > 1:
                cleaned[key] = split_items
                actions.append(f"$.{key}: 已从 string 按编号列表切分为 {len(split_items)} 项数组")
            else:
                cleaned[key] = [value.strip()] if value.strip() else []
                actions.append(f"$.{key}: 已从 string 包裹为单元素数组")

        # 3. array 字段元素类型归一化：元素应为 string 却是对象/数字等其他类型时，
        #    统一转为字符串（evidence 的 {source, content} 结构走专用拼接，其余
        #    直接 JSON 序列化，保留完整信息）。
        for key, value in list(cleaned.items()):
            field_schema = properties.get(key) or {}
            items_schema = field_schema.get("items") or {}
            if field_schema.get("type") != "array" or items_schema.get("type") != "string":
                continue
            if not isinstance(value, list):
                continue
            normalized_items: list[str] = []
            for index, item in enumerate(value):
                if isinstance(item, str):
                    normalized_items.append(item)
                    continue
                if key == "evidence":
                    normalized_items.append(cls._coerce_evidence_entry(item))
                else:
                    normalized_items.append(json.dumps(item, ensure_ascii=False))
                actions.append(
                    f"$.{key}[{index}]: 已从 {_type_name(item)} 归一化为 string"
                )
            cleaned[key] = normalized_items

        # 4. 元素应为 object 的数组字段收到 string 元素时（INC00002334448 实锤：
        #    suspected_systems 被写成 5 条长字符串、diagnostic_plan 包裹后仍为
        #    string 元素），把字符串包进元素对象的第一个纯 string 属性。
        #    仅当元素 schema 存在纯 string 属性时处理——找不到承载属性说明意图
        #    不明，保持原样交由校验层报错，不做无依据猜测。
        for key, value in list(cleaned.items()):
            field_schema = properties.get(key) or {}
            items_schema = field_schema.get("items") or {}
            if field_schema.get("type") != "array" or items_schema.get("type") != "object":
                continue
            if not isinstance(value, list):
                continue
            carrier_key = cls._first_pure_string_property(items_schema)
            if not carrier_key:
                continue
            normalized_objects: list[Any] = []
            changed = False
            for index, item in enumerate(value):
                if isinstance(item, str):
                    # 元素为字符串时包成 {承载属性: 文本} 对象；空串保持原样
                    # 交由校验层处理意图。
                    if item.strip():
                        normalized_objects.append({carrier_key: item.strip()})
                        changed = True
                        actions.append(
                            f"$.{key}[{index}]: 已从 string 包裹为对象 {{\"{carrier_key}\": ...}}"
                        )
                    else:
                        normalized_objects.append(item)
                else:
                    normalized_objects.append(item)
            if changed:
                cleaned[key] = normalized_objects
        return cleaned, actions

    @staticmethod
    def build_object_array_contract_text(schema: dict[str, Any]) -> str:
        """
        从结果 Schema 动态生成"元素为对象的数组字段"结构约定文本，供 prompt 注入。
        与服务端 TicketAiResultSchemaUtil.build_object_array_contract_text 保持
        同构镜像，修改任一侧必须同步另一侧。
        :param schema: 本次任务的输出 JSON Schema
        :return: 结构约定文本；schema 中无对象元素数组时返回空字符串
        """
        properties = (schema or {}).get("properties") or {}
        lines: list[str] = []
        for key, field_schema in properties.items():
            if not isinstance(field_schema, dict) or field_schema.get("type") != "array":
                continue
            items_schema = field_schema.get("items") or {}
            if items_schema.get("type") != "object":
                continue
            item_props = items_schema.get("properties") or {}
            if not item_props:
                continue
            example_parts = []
            for prop_name, prop_schema in item_props.items():
                desc = ""
                if isinstance(prop_schema, dict):
                    desc = str(prop_schema.get("description") or "").strip()
                example_parts.append(
                    f'"{prop_name}": <{desc}>' if desc else f'"{prop_name}": <{prop_name}>'
                )
            lines.append(
                f"- {key}：元素必须是 JSON 对象 {{{', '.join(example_parts)}}}，"
                "禁止直接写字符串或把多条要点挤在一个字符串里"
            )
        return "\n".join(lines)

    @staticmethod
    def _first_pure_string_property(items_schema: dict[str, Any]) -> str | None:
        """
        取元素对象 schema 中第一个类型恰为 string 的属性名。
        双类型属性（如 ["integer","string"] 的 priority/step）不作为承载属性，
        避免把整段说明文本塞进语义为序号的字段。
        :param items_schema: 数组元素的 JSON Schema
        :return: 属性名；无纯 string 属性时返回 None
        """
        for prop_name, prop_schema in (items_schema.get("properties") or {}).items():
            if isinstance(prop_schema, dict) and prop_schema.get("type") == "string":
                return prop_name
        return None

    @staticmethod
    def _split_markdown_numbered_text(text: str) -> list[str]:
        """
        把模型挤成一段的 Markdown 编号文本切分为条目列表。
        典型场景：schema 要求 array，模型把 6 条要点写成
        "1. **xxx**：... 2. **yyy**：..." 一整个字符串。
        切分规则（按优先级）：
        1. "1." / "1、" 等编号模式：以条目起始编号为界分段，编号必须从 1 开始
           且连续递增才认为是真编号列表（防止正文里出现 "1." 误切）；
        2. 编号不成体系时退化为按换行切分（过滤空行/纯符号行）。
        :param text: 原始字符串
        :return: 切分后的条目列表（至少返回原文本单元素列表）
        """
        import re

        stripped = (text or "").strip()
        if not stripped:
            return []

        # 规则1：按编号切分。匹配行首或文本中 "数字." / "数字、" 的条目边界。
        # 要求编号从1开始且严格递增，避免根因正文里的 "确认EOD 1.20" 这类
        # 数字+句点被误认为编号。
        matches = list(re.finditer(r"(?:(?<=\n)|^)\s*(\d{1,2})[.、]\s*", stripped))
        numbers = [int(m.group(1)) for m in matches]
        if numbers and numbers[0] == 1 and all(b == a + 1 for a, b in zip(numbers, numbers[1:])):
            items: list[str] = []
            for idx, match in enumerate(matches):
                start = match.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(stripped)
                segment = stripped[start:end].strip()
                # 保留编号前缀，便于前端/卡片渲染时保持条目序号可读
                items.append(f"{match.group(1)}. {segment}" if segment else "")
            return [item for item in items if item]

        # 规则2：按换行切分，过滤空行；至少保留一个非空行。
        lines = [line.strip() for line in stripped.splitlines() if line.strip()]
        return lines if lines else [stripped]

    @staticmethod
    def _coerce_evidence_entry(item: Any) -> str:
        """
        把单条 evidence 归一化为字符串。
        优先识别 {source, content} 结构（模型最常见的对象化证据写法），
        拼接为 "source: content"；其余类型直接 JSON 序列化，保留完整信息。
        :param item: 原始 evidence 元素
        :return: 字符串形式的证据
        """
        if isinstance(item, dict):
            source = str(item.get("source") or "").strip()
            content = str(item.get("content") or "").strip()
            if source and content:
                return f"{source}: {content}"
            return content or source
        return json.dumps(item, ensure_ascii=False)
