"""AI Provider 运行时配置解析工具。

从 Provider 的 connection_config 与模型目录的 capability_overrides 中解析
Worker 运行时参数（wire 协议、上下文窗口、思考档位等），供工单 AI 分析
任务下发到 Agent 客户端。本模块只做纯解析与合并，不做数据库访问。
"""

from typing import Any

# connection_config / capability_overrides 支持的运行时键与取值约束。
# reasoning_effort 取值沿用主流约定：off 表示关闭思考（不支持时由执行器忽略），
# max 在 codex 侧映射为 xhigh，claude 侧映射为大思考预算。
REASONING_EFFORT_VALUES = ("off", "low", "medium", "high", "max")

# wire 协议可选项：与 AiProviderCapabilityService.PROTOCOL_OPTIONS 的执行器相关子集。
WIRE_PROTOCOL_VALUES = (
    "openai_chat_completions",
    "openai_responses",
    "anthropic_messages",
)

RUNTIME_CONFIG_KEYS = ("wire_protocol", "context_window", "max_output_tokens", "reasoning_effort")


def _clean_source(source: Any) -> dict[str, Any]:
    """
    将来源配置归一化为字典，忽略非 dict 输入。
    :param source: 原始配置（dict/None/其他）
    :return: 归一化后的字典
    """
    return dict(source) if isinstance(source, dict) else {}


def _normalize_wire_protocol(value: Any) -> str:
    """
    归一化 wire 协议取值，非法值返回空字符串（交由上层回退 api_protocol）。
    :param value: 原始取值
    :return: 合法协议编码或空字符串
    """
    normalized = str(value or "").strip()
    return normalized if normalized in WIRE_PROTOCOL_VALUES else ""


def _normalize_reasoning_effort(value: Any) -> str:
    """
    归一化思考档位取值，非法值返回空字符串。
    :param value: 原始取值
    :return: 合法档位或空字符串
    """
    normalized = str(value or "").strip().lower()
    return normalized if normalized in REASONING_EFFORT_VALUES else ""


def _normalize_positive_int(value: Any) -> int | None:
    """
    归一化正整数配置（上下文窗口/最大输出），非法或非正值返回 None。
    :param value: 原始取值（int/数字字符串）
    :return: 正整数或 None
    """
    try:
        normalized = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return normalized if normalized > 0 else None


def build_worker_runtime_config(
    connection_config: Any,
    model_capability_overrides: Any = None,
    api_protocol: str = "",
) -> dict[str, Any]:
    """
    合并 Provider 级与模型级运行时配置，生成下发到 Agent 的运行时参数。

    合并优先级：模型级 capability_overrides > Provider 级 connection_config
    > 按 api_protocol 推导的 wire_protocol 默认值。未配置的键不出现在结果中，
    客户端按缺省行为执行（与历史任务兼容）。
    :param connection_config: Provider 的 connection_config（JSON 列，可为 None）
    :param model_capability_overrides: 选中模型的 capability_overrides（可为 None）
    :param api_protocol: Provider 的对外 API 协议编码（wire_protocol 回退值）
    :return: 运行时配置字典，无任何有效配置时返回空字典
    """
    provider_level = _clean_source(connection_config)
    model_level = _clean_source(model_capability_overrides)
    result: dict[str, Any] = {}

    # wire_protocol：模型级 > Provider 级 > api_protocol 推导。
    wire_protocol = _normalize_wire_protocol(model_level.get("wire_protocol"))
    if not wire_protocol:
        wire_protocol = _normalize_wire_protocol(provider_level.get("wire_protocol"))
    if not wire_protocol:
        wire_protocol = _normalize_wire_protocol(api_protocol)
    if wire_protocol:
        result["wire_protocol"] = wire_protocol

    # 思考档位：模型级 > Provider 级。
    reasoning_effort = _normalize_reasoning_effort(model_level.get("reasoning_effort"))
    if not reasoning_effort:
        reasoning_effort = _normalize_reasoning_effort(provider_level.get("reasoning_effort"))
    if reasoning_effort:
        result["reasoning_effort"] = reasoning_effort

    # 数值型配置：模型级 > Provider 级。
    for int_key in ("context_window", "max_output_tokens"):
        int_value = _normalize_positive_int(model_level.get(int_key))
        if int_value is None:
            int_value = _normalize_positive_int(provider_level.get(int_key))
        if int_value is not None:
            result[int_key] = int_value

    # 透传执行器可识别的扩展开关（当前仅 thinking_required，glm 类
    # "始终思考"渠道用于提示执行器必须显式带思考参数）。
    thinking_required = model_level.get("thinking_required")
    if thinking_required is None:
        thinking_required = provider_level.get("thinking_required")
    if isinstance(thinking_required, bool):
        result["thinking_required"] = thinking_required

    return result
