from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import httpx

from utils.api_key_util import ApiKeyUtil
from utils.log_util import logger

# API Key mask threshold
_API_KEY_MASK_MIN_LEN = 8


@dataclass
class TextGenerationResult:
    """
    文本生成结果。

    :ivar text: 模型回复文本
    :ivar token_usage: 上游响应中的 Token 用量（prompt_tokens/completion_tokens/total_tokens
        或 input_tokens/output_tokens），上游未返回时为 None
    """

    text: str = ""
    token_usage: dict[str, Any] | None = field(default=None)


@dataclass
class EmbeddingResult:
    """
    向量生成结果。

    :ivar vector: 归一化前的原始向量
    :ivar token_usage: 上游响应中的 Token 用量（embeddings 接口为 prompt_tokens），
        上游未返回时为 None
    """

    vector: list[float] = field(default_factory=list)
    token_usage: dict[str, Any] | None = field(default=None)


@dataclass
class ImagePayload:
    """
    视觉识别图片载荷（服务端内存中转，不落盘）。

    :ivar mime_type: 图片 MIME 类型（image/png 等）
    :ivar data_base64: 图片字节的 base64 编码（不含 data: 前缀）
    """

    mime_type: str
    data_base64: str


class ProviderVisionUnsupportedError(ValueError):
    """
    Provider 协议不支持视觉输入异常。

    调用方（工单附件识别服务）捕获后记 recognition_status=unsupported，
    不重试不报错，主链路继续。
    """


class AiProviderProtocolService:
    """
    AI Provider协议服务。

    按已声明的协议构造模型目录请求和文本生成请求，禁止调用方再根据平台名称猜测URL、
    请求头或响应结构。
    """

    DEFAULT_TIMEOUT_SEC = 30

    @classmethod
    def _mask_headers(cls, headers):
        masked = {}
        sensitive_keys = {"authorization", "api-key", "x-api-key", "cookie", "set-cookie"}
        for key, value in headers.items():
            if key.lower() in sensitive_keys:
                if len(value) > _API_KEY_MASK_MIN_LEN:
                    masked[key] = value[:4] + "***" + value[-4:]
                else:
                    masked[key] = "***"
            else:
                masked[key] = value
        return masked

    @classmethod
    def _truncate_text(cls, text: str, max_len: int = 100) -> str:
        if len(text) <= max_len:
            return text
        return text[:max_len] + "..." + str(len(text)) + "chars"

    @classmethod
    def _format_request_body(cls, **kwargs):
        for key in ("json", "data", "content", "params"):
            if key in kwargs:
                body = kwargs[key]
                if body is None:
                    return "-"
                try:
                    body_str = json.dumps(body, ensure_ascii=False)
                except (TypeError, ValueError):
                    body_str = str(body)
                return cls._truncate_text(body_str)
        return "-"

    @classmethod
    def discover_models(cls, provider, api_key: str | None = None) -> list[dict[str, str]]:
        """
        调用Provider的模型目录接口并标准化为模型标识列表。
        :param provider: Provider对象或包含连接字段的草稿模型
        :param api_key: 可选明文密钥，草稿预览时优先使用
        :return: 标准化后的模型目录
        """
        protocol = cls._get_protocol(provider)
        if protocol in {"openai_chat_completions", "openai_responses"}:
            url = cls._build_openai_url(provider, "models")
            response = cls._request("GET", url, headers=cls._build_headers(provider, api_key))
            return cls._parse_openai_models(response.json())
        if protocol == "anthropic_messages":
            url = f"{cls._get_anthropic_base_url(provider)}/v1/models"
            response = cls._request("GET", url, headers=cls._build_headers(provider, api_key))
            return cls._parse_openai_models(response.json())
        if protocol == "ollama_chat":
            url = f"{cls._get_ollama_base_url(provider)}/api/tags"
            response = cls._request("GET", url, headers=cls._build_headers(provider, api_key))
            payload = response.json()
            return [
                {"model_id": str(item.get("name") or "").strip(), "display_name": str(item.get("name") or "").strip()}
                for item in payload.get("models", [])
                if isinstance(item, dict) and str(item.get("name") or "").strip()
            ]
        raise ValueError(f"协议{protocol}不支持自动拉取模型目录")

    @classmethod
    def generate_text(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> str:
        """
        使用Provider声明的协议生成文本（仅返回文本，兼容旧调用方）。
        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: 解析后的模型文本
        """
        return cls.generate_text_with_usage(
            provider=provider,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout_sec=timeout_sec,
            api_key=api_key,
            model_name=model_name,
        ).text

    @classmethod
    def generate_text_with_usage(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> TextGenerationResult:
        """
        使用Provider声明的协议生成文本，并透出上游 Token 用量。
        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: 文本与 Token 用量结果对象
        """
        protocol = cls._get_protocol(provider)
        model = (model_name or "").strip() or str(getattr(provider, "default_model", "") or "").strip()
        if not model:
            raise ValueError("Provider默认模型不能为空")
        headers = cls._build_headers(provider, api_key)
        if protocol == "openai_chat_completions":
            payload = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = cls._request(
                "POST",
                cls._build_openai_url(provider, "chat/completions"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "openai_responses":
            payload = {
                "model": model,
                "input": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = cls._request(
                "POST",
                cls._build_openai_url(provider, "responses"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "azure_openai_chat":
            payload = {
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = cls._request(
                "POST",
                cls._build_azure_url(provider),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "anthropic_messages":
            payload = {
                "model": model,
                "max_tokens": cls._get_connection_config(provider).get("maxTokens", 4096),
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = cls._request(
                "POST",
                f"{cls._get_anthropic_base_url(provider)}/v1/messages",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_anthropic_text(response_payload),
                token_usage=cls._extract_anthropic_usage(response_payload),
            )
        if protocol == "ollama_chat":
            payload = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "stream": False,
                "options": {"temperature": temperature},
            }
            response = cls._request(
                "POST",
                f"{cls._get_ollama_base_url(provider)}/api/chat",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=str((response_payload.get("message") or {}).get("content") or "").strip(),
                token_usage=cls._extract_ollama_usage(response_payload),
            )
        raise ValueError(f"协议{protocol}暂不支持服务端直连文本生成")

    @classmethod
    def generate_text_with_images_with_usage(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        images: list[ImagePayload],
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        max_tokens: int = 2000,
        protocol_override: str = "",
    ) -> TextGenerationResult:
        """
        使用Provider声明的协议生成带图片输入的文本（视觉识别，同步版）。

        实现过程：
        1. openai_chat_completions / azure_openai_chat：user content 构造为
           [{"type":"text"},{"type":"image_url"(data URL)}] 数组（2026-11-23 实测
           deepseek-v4.1-flash/glm-5.3-flash/qwen3.8-flash 均可用）；
        2. anthropic_messages：content 构造 [{"type":"image","source":{"type":"base64"}}]
           数组（公司网关当前无视觉路由权限，调用失败按上游错误透出）；
        3. openai_responses：/responses 端点 input 数组构造 [{"type":"input_text"},
           {"type":"input_image"(data URL, detail=high)}]（2026-12-03 实测公司网关
           glm-5.3-flash-zp/qwen3.8-flash-ali/deepseek-v4.1-flash 全部可用，此前判
           不支持系网关旧版限制，现已升级透传；ollama_chat 仍不支持）；
        4. protocol_override 非空时替代 Provider 级协议（模型级 wire_protocol 覆盖，
           openai_responses 网关下可单独声明某模型走 chat 协议识别）。

        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param images: 图片载荷列表（至少一张）
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :param max_tokens: 输出上限（现网视觉模型均为推理模型，推理token挤占输出，
            实测 max_tokens 过小会导致 content 为空，默认 2000）
        :param protocol_override: 模型级协议覆盖（空=按 Provider 级 api_protocol）
        :return: 文本与 Token 用量结果对象
        :raises ProviderVisionUnsupportedError: 协议不支持图片输入
        :raises ValueError: 模型或协议配置缺失
        """
        if not images:
            raise ValueError("视觉识别调用至少需要一张图片")
        protocol = str(protocol_override or "").strip() or cls._get_protocol(provider)
        model = (model_name or "").strip() or str(getattr(provider, "default_model", "") or "").strip()
        if not model:
            raise ValueError("Provider默认模型不能为空")
        headers = cls._build_headers(provider, api_key)
        if protocol in ("openai_chat_completions", "azure_openai_chat"):
            # user content 数组：文本在前、图片依次追加（data URL 内联，不落盘）
            user_content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
            user_content.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image.mime_type};base64,{image.data_base64}"},
                }
                for image in images
            )
            payload: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            url = (
                cls._build_openai_url(provider, "chat/completions")
                if protocol == "openai_chat_completions"
                else cls._build_azure_url(provider)
            )
            response = cls._request("POST", url, headers=headers, json=payload, timeout_sec=timeout_sec)
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "openai_responses":
            # responses 端点视觉：input 数组用 input_text/input_image 类型（data URL
            # 内联 + detail=high 保识别精度），复用 openai 文本/用量提取器。
            input_content: list[dict[str, Any]] = [{"type": "input_text", "text": user_prompt}]
            input_content.extend(
                {
                    "type": "input_image",
                    "image_url": f"data:{image.mime_type};base64,{image.data_base64}",
                    "detail": "high",
                }
                for image in images
            )
            payload = {
                "model": model,
                "input": [{"role": "system", "content": system_prompt}, {"role": "user", "content": input_content}],
                "max_output_tokens": max_tokens,
            }
            response = cls._request(
                "POST",
                cls._build_openai_url(provider, "responses"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "anthropic_messages":
            # anthropic 图片块：base64 source，图片块在前文本在后（官方推荐顺序）
            message_content: list[dict[str, Any]] = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": image.mime_type, "data": image.data_base64},
                }
                for image in images
            ]
            message_content.append({"type": "text", "text": user_prompt})
            payload = {
                "model": model,
                "max_tokens": max_tokens,
                "system": system_prompt,
                "messages": [{"role": "user", "content": message_content}],
                "temperature": temperature,
            }
            response = cls._request(
                "POST",
                f"{cls._get_anthropic_base_url(provider)}/v1/messages",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_anthropic_text(response_payload),
                token_usage=cls._extract_anthropic_usage(response_payload),
            )
        raise ProviderVisionUnsupportedError(f"协议{protocol}不支持图片输入，已按不支持处理")

    @classmethod
    def _request(
        cls,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        timeout_sec: int | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """
        执行Provider HTTP请求并转换上游错误。
        :param method: HTTP方法
        :param url: 完整请求地址
        :param headers: 请求头
        :param timeout_sec: 超时时间秒数
        :param kwargs: HTTP客户端其他参数
        :return: 成功响应
        """
        masked_headers = cls._mask_headers(headers)
        body_summary = cls._format_request_body(**kwargs)
        timeout = timeout_sec or cls.DEFAULT_TIMEOUT_SEC
        logger.info(
            "AI model request: method=" + str(method) + " url=" + str(url) + " timeout=" + str(timeout) + "s"
            + " headers=" + str(masked_headers) + " body=" + body_summary
        )
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            try:
                response = client.request(method, url, headers=headers, **kwargs)
                response.raise_for_status()
                logger.info(
                    "AI model success: method=" + str(method) + " url=" + str(url)
                    + " status=" + str(response.status_code) + " size=" + str(len(response.content)) + "bytes"
                )
                return response
            except httpx.HTTPStatusError as exc:
                logger.error(
                    "AI model HTTP error: method=" + str(method) + " url=" + str(url)
                    + " status=" + str(exc.response.status_code)
                    + " body=" + cls._truncate_text(exc.response.text[:200])
                )
                raise
            except httpx.TimeoutException as exc:
                logger.error(
                    "AI model timeout: method=" + str(method) + " url=" + str(url)
                    + " timeout=" + str(timeout) + "s reason=" + str(exc)
                )
                raise
            except Exception as exc:
                logger.error(
                    "AI model exception: method=" + str(method) + " url=" + str(url)
                    + " type=" + type(exc).__name__ + " reason=" + str(exc)
                )
                raise

    @classmethod
    def _get_protocol(cls, provider) -> str:
        """读取并校验Provider协议编码。"""
        protocol = str(getattr(provider, "api_protocol", "") or "").strip()
        if not protocol:
            raise ValueError("Provider API协议不能为空")
        return protocol

    @classmethod
    def _get_base_url(cls, provider) -> str:
        """读取Provider基础地址并移除末尾斜杠。"""
        base_url = str(getattr(provider, "base_url", "") or "").strip().rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("Provider基础地址必须使用HTTP或HTTPS协议")
        return base_url

    @classmethod
    def _get_connection_config(cls, provider) -> dict[str, Any]:
        """读取Provider协议连接扩展配置。"""
        config = getattr(provider, "connection_config", None)
        return config if isinstance(config, dict) else {}

    @classmethod
    def _resolve_api_key(cls, provider, api_key: str | None = None) -> str:
        """优先使用草稿密钥，否则解密已保存Provider密钥。"""
        if str(api_key or "").strip():
            return str(api_key).strip()
        try:
            return ApiKeyUtil.decrypt_api_key(str(getattr(provider, "api_key_cipher_text", "") or ""))
        except Exception as exc:
            raise ValueError(f"Provider密钥解密失败: {exc}") from exc

    @classmethod
    def _build_headers(cls, provider, api_key: str | None = None) -> dict[str, str]:
        """按协议构造请求头。"""
        protocol = cls._get_protocol(provider)
        secret = cls._resolve_api_key(provider, api_key)
        headers = {"Content-Type": "application/json"}
        if protocol == "azure_openai_chat":
            headers["api-key"] = secret
        elif protocol == "anthropic_messages":
            headers["x-api-key"] = secret
            headers["anthropic-version"] = str(
                cls._get_connection_config(provider).get("anthropicVersion") or "2023-06-01"
            )
        elif secret:
            headers["Authorization"] = f"Bearer {secret}"
        return headers

    @classmethod
    def _build_openai_url(cls, provider, endpoint: str) -> str:
        """
        构造 OpenAI 兼容协议端点地址。
        :param provider: Provider对象
        :param endpoint: 相对接口路径
        :return: 完整接口地址
        """
        base_url = cls._get_openai_base_url(provider)
        return base_url if base_url.endswith(f"/{endpoint}") else f"{base_url}/{endpoint}"

    @classmethod
    def _get_openai_base_url(cls, provider) -> str:
        """
        获取 OpenAI 协议服务根地址，并去除误填的具体接口路径。
        :param provider: Provider对象
        :return: OpenAI API 根地址
        """
        base_url = cls._get_base_url(provider)
        for endpoint in ("/chat/completions", "/responses", "/models"):
            if base_url.endswith(endpoint):
                return base_url[: -len(endpoint)]
        return base_url

    @classmethod
    def _get_anthropic_base_url(cls, provider) -> str:
        """
        获取 Anthropic 服务根地址，并去除误填的版本或消息接口路径。
        :param provider: Provider对象
        :return: Anthropic API 根地址
        """
        base_url = cls._get_base_url(provider)
        for endpoint in ("/v1/messages", "/v1/models", "/v1"):
            if base_url.endswith(endpoint):
                return base_url[: -len(endpoint)]
        return base_url

    @classmethod
    def _get_ollama_base_url(cls, provider) -> str:
        """
        获取 Ollama 服务根地址，并去除误填的具体接口路径。
        :param provider: Provider对象
        :return: Ollama 服务根地址
        """
        base_url = cls._get_base_url(provider)
        for endpoint in ("/api/chat", "/api/tags"):
            if base_url.endswith(endpoint):
                return base_url[: -len(endpoint)]
        return base_url

    @classmethod
    def _build_azure_url(cls, provider) -> str:
        """
        构造 Azure OpenAI Chat Completions 地址。
        :param provider: Provider对象
        :return: Azure OpenAI 完整请求地址
        """
        config = cls._get_connection_config(provider)
        deployment = str(config.get("deployment") or getattr(provider, "default_model", "") or "").strip()
        api_version = str(config.get("apiVersion") or "").strip()
        if not deployment or not api_version:
            raise ValueError("Azure OpenAI必须配置deployment和apiVersion")
        query = urlencode({"api-version": api_version})
        return f"{cls._get_azure_base_url(provider)}/openai/deployments/{deployment}/chat/completions?{query}"

    @classmethod
    def _get_azure_base_url(cls, provider) -> str:
        """
        获取 Azure OpenAI 服务根地址，并去除误填的 Azure 接口路径。
        :param provider: Provider对象
        :return: Azure OpenAI 服务根地址
        """
        base_url = cls._get_base_url(provider)
        endpoint_start = base_url.find("/openai/deployments/")
        if endpoint_start >= 0:
            return base_url[:endpoint_start]
        return base_url[: -len("/openai")] if base_url.endswith("/openai") else base_url

    @classmethod
    def _parse_openai_models(cls, payload: Any) -> list[dict[str, str]]:
        """解析OpenAI风格或Anthropic风格的模型目录响应。"""
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        models = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if model_id:
                models.append({"model_id": model_id, "display_name": str(item.get("display_name") or model_id).strip()})
        return models

    @classmethod
    def _extract_openai_text(cls, payload: Any) -> str:
        """解析OpenAI Chat或Responses协议的文本结果。"""
        if not isinstance(payload, dict):
            return ""
        if str(payload.get("output_text") or "").strip():
            return str(payload["output_text"]).strip()
        choices = payload.get("choices") or []
        if choices and isinstance(choices[0], dict):
            content = ((choices[0].get("message") or {}).get("content"))
            if isinstance(content, str):
                return content.strip()
        output = payload.get("output") or []
        texts = [
            str(content["text"]).strip()
            for item in output
            for content in ((item.get("content") or []) if isinstance(item, dict) else [])
            if isinstance(content, dict) and str(content.get("text") or "").strip()
        ]
        return "\n".join(texts).strip()

    @classmethod
    def _extract_anthropic_text(cls, payload: Any) -> str:
        """解析Anthropic Messages协议的文本结果。"""
        if not isinstance(payload, dict):
            return ""
        return "\n".join(
            str(item.get("text") or "").strip()
            for item in payload.get("content", [])
            if isinstance(item, dict) and str(item.get("type") or "") == "text" and str(item.get("text") or "").strip()
        ).strip()

    @classmethod
    def _extract_openai_usage(cls, payload: Any) -> dict[str, Any] | None:
        """
        提取OpenAI协议响应中的Token用量。

        Chat Completions 返回 prompt_tokens/completion_tokens/total_tokens；
        Responses 协议返回 input_tokens/output_tokens/total_tokens。
        :param payload: 上游响应JSON
        :return: Token用量字典，响应中无用量时返回 None
        """
        usage = payload.get("usage") if isinstance(payload, dict) else None
        if not isinstance(usage, dict):
            return None
        normalized = {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "input_tokens": usage.get("input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "total_tokens": usage.get("total_tokens"),
        }
        # 去掉上游未返回的键，保留真实存在的计数字段
        filtered = {key: value for key, value in normalized.items() if value is not None}
        return filtered or None

    @classmethod
    def _extract_anthropic_usage(cls, payload: Any) -> dict[str, Any] | None:
        """
        提取Anthropic Messages协议响应中的Token用量。
        :param payload: 上游响应JSON
        :return: Token用量字典（input_tokens/output_tokens），无用量时返回 None
        """
        usage = payload.get("usage") if isinstance(payload, dict) else None
        if not isinstance(usage, dict):
            return None
        filtered = {
            key: usage[key]
            for key in ("input_tokens", "output_tokens")
            if usage.get(key) is not None
        }
        return filtered or None

    @classmethod
    def _extract_ollama_usage(cls, payload: Any) -> dict[str, Any] | None:
        """
        提取Ollama协议响应中的Token用量。
        :param payload: 上游响应JSON
        :return: Token用量字典（prompt_tokens/eval_tokens 等），无用量时返回 None
        """
        if not isinstance(payload, dict):
            return None
        filtered = {
            key: payload[key]
            for key in ("prompt_eval_count", "eval_count", "total_duration")
            if payload.get(key) is not None
        }
        if not filtered:
            return None
        # Ollama 的字段名与通用口径对齐：prompt_eval_count=输入token数，eval_count=输出token数
        return {
            "prompt_tokens": filtered.get("prompt_eval_count"),
            "completion_tokens": filtered.get("eval_count"),
            "total_tokens": filtered.get("total_tokens"),
        }


    # ------------------------------------------------------------------
    # 批10 异步化：异步主方法（语义与同步版一致），httpx.Client → AsyncClient 收口
    # ------------------------------------------------------------------

    @classmethod
    async def _request_async(
        cls,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        timeout_sec: int | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        """
        执行Provider HTTP请求并转换上游错误（异步主方法，语义与同步版一致）。
        :param method: HTTP方法
        :param url: 完整请求地址
        :param headers: 请求头
        :param timeout_sec: 超时时间秒数
        :param kwargs: HTTP客户端其他参数
        :return: 成功响应
        """
        masked_headers = cls._mask_headers(headers)
        body_summary = cls._format_request_body(**kwargs)
        timeout = timeout_sec or cls.DEFAULT_TIMEOUT_SEC
        logger.info(
            "AI model request: method=" + str(method) + " url=" + str(url) + " timeout=" + str(timeout) + "s"
            + " headers=" + str(masked_headers) + " body=" + body_summary
        )
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            try:
                response = await client.request(method, url, headers=headers, **kwargs)
                response.raise_for_status()
                logger.info(
                    "AI model success: method=" + str(method) + " url=" + str(url)
                    + " status=" + str(response.status_code) + " size=" + str(len(response.content)) + "bytes"
                )
                return response
            except httpx.HTTPStatusError as exc:
                logger.error(
                    "AI model HTTP error: method=" + str(method) + " url=" + str(url)
                    + " status=" + str(exc.response.status_code)
                    + " body=" + cls._truncate_text(exc.response.text[:200])
                )
                raise
            except httpx.TimeoutException as exc:
                logger.error(
                    "AI model timeout: method=" + str(method) + " url=" + str(url)
                    + " timeout=" + str(timeout) + "s reason=" + str(exc)
                )
                raise
            except Exception as exc:
                logger.error(
                    "AI model exception: method=" + str(method) + " url=" + str(url)
                    + " type=" + type(exc).__name__ + " reason=" + str(exc)
                )
                raise

    @classmethod
    async def discover_models_async(cls, provider, api_key: str | None = None) -> list[dict[str, str]]:
        """
        调用Provider的模型目录接口并标准化为模型标识列表（异步主方法，语义与同步版一致）。
        :param provider: Provider对象或包含连接字段的草稿模型
        :param api_key: 可选明文密钥，草稿预览时优先使用
        :return: 标准化后的模型目录
        """
        protocol = cls._get_protocol(provider)
        if protocol in {"openai_chat_completions", "openai_responses"}:
            url = cls._build_openai_url(provider, "models")
            response = await cls._request_async("GET", url, headers=cls._build_headers(provider, api_key))
            return cls._parse_openai_models(response.json())
        if protocol == "anthropic_messages":
            url = f"{cls._get_anthropic_base_url(provider)}/v1/models"
            response = await cls._request_async("GET", url, headers=cls._build_headers(provider, api_key))
            return cls._parse_openai_models(response.json())
        if protocol == "ollama_chat":
            url = f"{cls._get_ollama_base_url(provider)}/api/tags"
            response = await cls._request_async("GET", url, headers=cls._build_headers(provider, api_key))
            payload = response.json()
            return [
                {"model_id": str(item.get("name") or "").strip(), "display_name": str(item.get("name") or "").strip()}
                for item in payload.get("models", [])
                if isinstance(item, dict) and str(item.get("name") or "").strip()
            ]
        raise ValueError(f"协议{protocol}不支持自动拉取模型目录")

    @classmethod
    async def generate_text_async(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> str:
        """
        使用Provider声明的协议生成文本，仅返回文本（异步主方法，语义与同步版一致）。
        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: 解析后的模型文本
        """
        result = await cls.generate_text_with_usage_async(
            provider=provider,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout_sec=timeout_sec,
            api_key=api_key,
            model_name=model_name,
        )
        return result.text

    @classmethod
    async def generate_text_with_usage_async(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
    ) -> TextGenerationResult:
        """
        使用Provider声明的协议生成文本并透出上游 Token 用量（异步主方法，分支与同步版一致）。
        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: 文本与 Token 用量结果对象
        """
        protocol = cls._get_protocol(provider)
        model = (model_name or "").strip() or str(getattr(provider, "default_model", "") or "").strip()
        if not model:
            raise ValueError("Provider默认模型不能为空")
        headers = cls._build_headers(provider, api_key)
        if protocol == "openai_chat_completions":
            payload = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = await cls._request_async(
                "POST",
                cls._build_openai_url(provider, "chat/completions"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "openai_responses":
            payload = {
                "model": model,
                "input": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = await cls._request_async(
                "POST",
                cls._build_openai_url(provider, "responses"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "azure_openai_chat":
            payload = {
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = await cls._request_async(
                "POST",
                cls._build_azure_url(provider),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "anthropic_messages":
            payload = {
                "model": model,
                "max_tokens": cls._get_connection_config(provider).get("maxTokens", 4096),
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
                "temperature": temperature,
            }
            response = await cls._request_async(
                "POST",
                f"{cls._get_anthropic_base_url(provider)}/v1/messages",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_anthropic_text(response_payload),
                token_usage=cls._extract_anthropic_usage(response_payload),
            )
        if protocol == "ollama_chat":
            payload = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
                "stream": False,
                "options": {"temperature": temperature},
            }
            response = await cls._request_async(
                "POST",
                f"{cls._get_ollama_base_url(provider)}/api/chat",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=str((response_payload.get("message") or {}).get("content") or "").strip(),
                token_usage=cls._extract_ollama_usage(response_payload),
            )
        raise ValueError(f"协议{protocol}暂不支持服务端直连文本生成")

    @classmethod
    async def generate_text_with_images_with_usage_async(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        images: list[ImagePayload],
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        api_key: str | None = None,
        model_name: str | None = None,
        max_tokens: int = 2000,
        protocol_override: str = "",
    ) -> TextGenerationResult:
        """
        使用Provider声明的协议生成带图片输入的文本（视觉识别，异步主方法，分支与同步版一致）。

        实现过程：
        1. openai_chat_completions / azure_openai_chat：user content 构造为
           [{"type":"text"},{"type":"image_url"(data URL)}] 数组（2026-11-23 实测
           deepseek-v4.1-flash/glm-5.3-flash/qwen3.8-flash 均可用）；
        2. anthropic_messages：content 构造 [{"type":"image","source":{"type":"base64"}}]
           数组（公司网关当前无视觉路由权限，调用失败按上游错误透出）；
        3. openai_responses：/responses 端点 input 数组构造 [{"type":"input_text"},
           {"type":"input_image"(data URL, detail=high)}]（2026-12-03 实测公司网关
           glm-5.3-flash-zp/qwen3.8-flash-ali/deepseek-v4.1-flash 全部可用，此前判
           不支持系网关旧版限制，现已升级透传；ollama_chat 仍不支持）；
        4. protocol_override 非空时替代 Provider 级协议（模型级 wire_protocol 覆盖，
           openai_responses 网关下可单独声明某模型走 chat 协议识别）。

        :param provider: 已保存Provider对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param images: 图片载荷列表（至少一张）
        :param temperature: 生成温度
        :param timeout_sec: 超时时间秒数
        :param api_key: 可选明文密钥，仅用于未保存草稿测试
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :param max_tokens: 输出上限（现网视觉模型均为推理模型，推理token挤占输出，
            实测 max_tokens 过小会导致 content 为空，默认 2000）
        :param protocol_override: 模型级协议覆盖（空=按 Provider 级 api_protocol）
        :return: 文本与 Token 用量结果对象
        :raises ProviderVisionUnsupportedError: 协议不支持图片输入
        :raises ValueError: 模型或协议配置缺失
        """
        if not images:
            raise ValueError("视觉识别调用至少需要一张图片")
        protocol = str(protocol_override or "").strip() or cls._get_protocol(provider)
        model = (model_name or "").strip() or str(getattr(provider, "default_model", "") or "").strip()
        if not model:
            raise ValueError("Provider默认模型不能为空")
        headers = cls._build_headers(provider, api_key)
        if protocol in ("openai_chat_completions", "azure_openai_chat"):
            # user content 数组：文本在前、图片依次追加（data URL 内联，不落盘）
            user_content: list[dict[str, Any]] = [{"type": "text", "text": user_prompt}]
            user_content.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{image.mime_type};base64,{image.data_base64}"},
                }
                for image in images
            )
            payload: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            url = (
                cls._build_openai_url(provider, "chat/completions")
                if protocol == "openai_chat_completions"
                else cls._build_azure_url(provider)
            )
            response = await cls._request_async("POST", url, headers=headers, json=payload, timeout_sec=timeout_sec)
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "openai_responses":
            # responses 端点视觉：input 数组用 input_text/input_image 类型（data URL
            # 内联 + detail=high 保识别精度），复用 openai 文本/用量提取器。
            input_content: list[dict[str, Any]] = [{"type": "input_text", "text": user_prompt}]
            input_content.extend(
                {
                    "type": "input_image",
                    "image_url": f"data:{image.mime_type};base64,{image.data_base64}",
                    "detail": "high",
                }
                for image in images
            )
            payload = {
                "model": model,
                "input": [{"role": "system", "content": system_prompt}, {"role": "user", "content": input_content}],
                "max_output_tokens": max_tokens,
            }
            response = await cls._request_async(
                "POST",
                cls._build_openai_url(provider, "responses"),
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_openai_text(response_payload),
                token_usage=cls._extract_openai_usage(response_payload),
            )
        if protocol == "anthropic_messages":
            # anthropic 图片块：base64 source，图片块在前文本在后（官方推荐顺序）
            message_content: list[dict[str, Any]] = [
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": image.mime_type, "data": image.data_base64},
                }
                for image in images
            ]
            message_content.append({"type": "text", "text": user_prompt})
            payload = {
                "model": model,
                "max_tokens": max_tokens,
                "system": system_prompt,
                "messages": [{"role": "user", "content": message_content}],
                "temperature": temperature,
            }
            response = await cls._request_async(
                "POST",
                f"{cls._get_anthropic_base_url(provider)}/v1/messages",
                headers=headers,
                json=payload,
                timeout_sec=timeout_sec,
            )
            response_payload = response.json()
            return TextGenerationResult(
                text=cls._extract_anthropic_text(response_payload),
                token_usage=cls._extract_anthropic_usage(response_payload),
            )
        raise ProviderVisionUnsupportedError(f"协议{protocol}不支持图片输入，已按不支持处理")
