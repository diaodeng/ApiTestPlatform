from __future__ import annotations

from collections.abc import Iterable


class AiProviderCapabilityService:
    """
    AI Provider 能力契约服务。

    统一维护平台、协议、业务用途和执行器之间的合法组合，供 Provider 配置、候选过滤
    与工单任务执行前校验复用。
    """

    PLATFORM_OPTIONS = (
        {"value": "openai", "label": "OpenAI"},
        {"value": "openai_compatible", "label": "OpenAI 兼容网关"},
        {"value": "azure_openai", "label": "Azure OpenAI"},
        {"value": "anthropic", "label": "Anthropic"},
        {"value": "ollama", "label": "Ollama"},
        {"value": "custom", "label": "自定义平台"},
    )
    PROTOCOL_OPTIONS = (
        {"value": "openai_chat_completions", "label": "OpenAI Chat Completions"},
        {"value": "openai_responses", "label": "OpenAI Responses"},
        {"value": "azure_openai_chat", "label": "Azure OpenAI Chat"},
        {"value": "anthropic_messages", "label": "Anthropic Messages"},
        {"value": "ollama_chat", "label": "Ollama Chat"},
        {"value": "custom", "label": "自定义协议"},
    )
    USAGE_OPTIONS = (
        {"value": "ticket_light_text", "label": "工单轻量AI"},
        {"value": "ticket_analysis_worker", "label": "工单AI分析"},
        {"value": "ticket_embedding", "label": "工单向量化"},
        {"value": "ticket_image_recognize", "label": "工单图片识别"},
        {"value": "provider_model_discovery", "label": "模型目录发现"},
    )
    EXECUTOR_OPTIONS = (
        {"value": "direct_http", "label": "服务端直连"},
        {"value": "codex", "label": "Codex Worker"},
        {"value": "claude_code", "label": "Claude Code Worker"},
    )
    DIRECT_HTTP_PROTOCOLS = {
        "openai_chat_completions",
        "openai_responses",
        "azure_openai_chat",
        "anthropic_messages",
        "ollama_chat",
    }
    MODEL_DISCOVERY_PROTOCOLS = {
        "openai_chat_completions",
        "openai_responses",
        "anthropic_messages",
        "ollama_chat",
    }
    # 协议×能力支持矩阵：各多模态能力当前服务端直连可用的协议集合。
    # vision 与协议服务 generate_text_with_images_with_usage 的分支实现保持一致
    # （openai_responses 经网关实测透传可用，2026-12-03 复测推翻旧结论；
    # ollama_chat 仍不支持）；audio/video 服务端生成方法尚未实现，
    # 先以空集合占位（声明即不支持）。
    PROTOCOL_CAPABILITIES = {
        "vision": {
            "openai_chat_completions",
            "azure_openai_chat",
            "anthropic_messages",
            "openai_responses",
        },
        "audio": set(),
        "video": set(),
    }
    # 模型级 capabilities 允许的能力键（capability_overrides.capabilities 结构）
    MODEL_CAPABILITY_KEYS = ("vision", "audio", "video")
    # 工单图片识别场景固定走服务端直连（视觉调用无 Worker 链路）
    IMAGE_RECOGNIZE_PROTOCOLS = PROTOCOL_CAPABILITIES["vision"]
    IMAGE_RECOGNIZE_EXECUTORS = ("direct_http",)
    # 工单 AI 分析场景允许的执行器，按顺序作为 Provider 候选与默认值回退顺序。
    ANALYSIS_WORKER_EXECUTORS = ("codex", "claude_code")
    # Claude Code Worker 在“只分析不改代码”场景下的权限模式与工具白名单。
    CLAUDE_CODE_PERMISSION_MODE = "plan"
    CLAUDE_CODE_ALLOWED_TOOLS = "Read,Grep,Glob,Bash(rg *)"

    @classmethod
    def normalize_values(cls, values: Iterable[str] | None) -> list[str]:
        """
        归一化多选字符串，清除空值与重复项并保持用户填写顺序。
        :param values: 原始多选值
        :return: 去重后的标准值列表
        """
        normalized: list[str] = []
        for item in values or []:
            value = str(item or "").strip()
            if value and value not in normalized:
                normalized.append(value)
        return normalized

    @classmethod
    def resolve_analysis_executor_options(cls, provider) -> list[str]:
        """
        返回 Provider 在工单 AI 分析场景下可选执行器列表。
        按 ANALYSIS_WORKER_EXECUTORS 的固定顺序与 provider.supported_executors 取交集，
        既保留约定顺序又只返回 Provider 实际支持的执行器。
        :param provider: Provider 数据库对象
        :return: 可选执行器列表，可能为空
        """
        supported = set(cls.normalize_values(getattr(provider, "supported_executors", None)))
        return [executor for executor in cls.ANALYSIS_WORKER_EXECUTORS if executor in supported]

    @classmethod
    def resolve_preferred_executor(cls, provider) -> str | None:
        """
        解析 Provider 在工单 AI 分析场景下的默认执行器。
        优先返回配置的 preferred_executor，未配置时回退到支持列表首个执行器。
        :param provider: Provider 数据库对象
        :return: 默认执行器编码，无可选执行器时返回 None
        """
        options = cls.resolve_analysis_executor_options(provider)
        if not options:
            return None
        preferred = str(getattr(provider, "preferred_executor", "") or "").strip()
        if preferred in options:
            return preferred
        return options[0]

    @classmethod
    def validate_provider_contract(
        cls,
        *,
        platform_code: str,
        api_protocol: str,
        supported_usages: Iterable[str] | None,
        supported_executors: Iterable[str] | None,
    ) -> tuple[list[str], list[str]]:
        """
        校验Provider能力契约并返回归一化后的用途和执行器列表。
        :param platform_code: 平台编码
        :param api_protocol: API协议编码
        :param supported_usages: 支持的业务用途
        :param supported_executors: 支持的执行器
        :return: (标准用途列表, 标准执行器列表)
        """
        platform_values = {item["value"] for item in cls.PLATFORM_OPTIONS}
        protocol_values = {item["value"] for item in cls.PROTOCOL_OPTIONS}
        usage_values = {item["value"] for item in cls.USAGE_OPTIONS}
        executor_values = {item["value"] for item in cls.EXECUTOR_OPTIONS}
        if platform_code not in platform_values:
            raise ValueError(f"不支持的平台编码：{platform_code}")
        if api_protocol not in protocol_values:
            raise ValueError(f"不支持的API协议：{api_protocol}")
        usages = cls.normalize_values(supported_usages)
        executors = cls.normalize_values(supported_executors)
        if not usages:
            raise ValueError("至少选择一个Provider用途")
        if not executors:
            raise ValueError("至少选择一个Provider执行器")
        invalid_usages = [item for item in usages if item not in usage_values]
        invalid_executors = [item for item in executors if item not in executor_values]
        if invalid_usages:
            raise ValueError(f"存在不支持的Provider用途：{','.join(invalid_usages)}")
        if invalid_executors:
            raise ValueError(f"存在不支持的Provider执行器：{','.join(invalid_executors)}")
        if "ticket_light_text" in usages and (
            "direct_http" not in executors or api_protocol not in cls.DIRECT_HTTP_PROTOCOLS
        ):
            raise ValueError("工单轻量AI必须配置服务端直连执行器和已支持的直连协议")
        if "ticket_image_recognize" in usages and (
            "direct_http" not in executors or api_protocol not in cls.IMAGE_RECOGNIZE_PROTOCOLS
        ):
            raise ValueError(
                "工单图片识别必须配置服务端直连执行器，且协议需支持视觉输入"
                f"（支持：{','.join(sorted(cls.IMAGE_RECOGNIZE_PROTOCOLS))}）"
            )
        if "provider_model_discovery" in usages and api_protocol not in cls.MODEL_DISCOVERY_PROTOCOLS:
            raise ValueError("当前协议不支持自动拉取模型目录，请移除模型目录发现用途")
        return usages, executors

    @classmethod
    def validate_runtime_config(
        cls,
        connection_config: dict | None = None,
        capability_overrides: dict | None = None,
    ) -> None:
        """
        校验 Provider 运行时配置（connection_config）与模型能力覆盖
        （capability_overrides）的结构与取值，供 Provider/模型保存前调用。
        :param connection_config: Provider 的协议连接扩展配置
        :param capability_overrides: 模型级能力覆盖配置
        :raises ValueError: 配置结构或取值非法时抛出
        """
        from utils.ticket_ai_runtime_config_util import (
            REASONING_EFFORT_VALUES,
            RUNTIME_CONFIG_KEYS,
            WIRE_PROTOCOL_VALUES,
        )

        allowed_keys = (*RUNTIME_CONFIG_KEYS, "thinking_required", "capabilities")
        for source_name, source in (
            ("connectionConfig", connection_config),
            ("capabilityOverrides", capability_overrides),
        ):
            if source is None:
                continue
            if not isinstance(source, dict):
                raise ValueError(f"{source_name} 必须是对象结构")
            unknown_keys = [str(key) for key in source if key not in allowed_keys]
            if unknown_keys:
                raise ValueError(
                    f"{source_name} 存在不支持的配置项：{','.join(unknown_keys)}，"
                    f"支持：{','.join(allowed_keys)}"
                )
            # capabilities 结构校验：dict 且键/值合法（vision/audio/video 必须布尔）。
            # 仅模型级 capability_overrides 声明多模态能力；connection_config 不允许该键。
            capabilities = source.get("capabilities")
            if capabilities is not None:
                if source_name != "capabilityOverrides":
                    raise ValueError("capabilities 仅支持在模型级能力覆盖（capabilityOverrides）中声明")
                if not isinstance(capabilities, dict):
                    raise ValueError(f"{source_name}.capabilities 必须是对象结构")
                invalid_cap_keys = [str(key) for key in capabilities if key not in cls.MODEL_CAPABILITY_KEYS]
                if invalid_cap_keys:
                    raise ValueError(
                        f"{source_name}.capabilities 存在不支持的能力键：{','.join(invalid_cap_keys)}，"
                        f"支持：{','.join(cls.MODEL_CAPABILITY_KEYS)}"
                    )
                invalid_cap_values = [
                    str(key) for key, value in capabilities.items() if not isinstance(value, bool)
                ]
                if invalid_cap_values:
                    raise ValueError(
                        f"{source_name}.capabilities 取值必须是布尔：{','.join(invalid_cap_values)}"
                    )
            wire_protocol = source.get("wire_protocol")
            if wire_protocol not in (None, "") and str(wire_protocol) not in WIRE_PROTOCOL_VALUES:
                raise ValueError(f"{source_name}.wire_protocol 取值不支持：{wire_protocol}")
            reasoning_effort = source.get("reasoning_effort")
            if reasoning_effort not in (None, "") and str(reasoning_effort).lower() not in REASONING_EFFORT_VALUES:
                raise ValueError(f"{source_name}.reasoning_effort 取值不支持：{reasoning_effort}")
            for int_key in ("context_window", "max_output_tokens"):
                int_value = source.get(int_key)
                if int_value in (None, ""):
                    continue
                try:
                    parsed_int = int(str(int_value).strip())
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{source_name}.{int_key} 必须是正整数") from exc
                if parsed_int <= 0:
                    raise ValueError(f"{source_name}.{int_key} 必须是正整数")
            thinking_required = source.get("thinking_required")
            if thinking_required not in (None, "") and not isinstance(thinking_required, bool):
                raise ValueError(f"{source_name}.thinking_required 必须是布尔值")

    @classmethod
    def is_provider_eligible(cls, provider, usage: str | None = None, executor: str | None = None) -> bool:
        """
        判断一个已启用Provider是否满足指定业务用途和执行器。
        :param provider: Provider数据库对象
        :param usage: 业务用途，为空时不按用途过滤
        :param executor: 执行器，为空时不按执行器过滤
        :return: 是否满足候选条件
        """
        if not provider or not bool(getattr(provider, "enabled", False)):
            return False
        usages = cls.normalize_values(getattr(provider, "supported_usages", None))
        executors = cls.normalize_values(getattr(provider, "supported_executors", None))
        return (not usage or usage in usages) and (not executor or executor in executors)

    @classmethod
    def require_provider_eligibility(cls, provider, *, usage: str, executor: str) -> None:
        """
        强制校验任务选中的Provider是否具备指定用途和执行器能力。
        :param provider: Provider数据库对象
        :param usage: 当前业务用途
        :param executor: 当前执行器
        :return: 无返回，不满足时抛出业务异常
        """
        if not provider:
            raise ValueError("未找到AI Provider配置")
        if not bool(getattr(provider, "enabled", False)):
            raise ValueError("所选AI Provider已禁用")
        if not cls.is_provider_eligible(provider, usage, executor):
            raise ValueError(f"AI Provider不兼容当前场景：usage={usage}, executor={executor}")
