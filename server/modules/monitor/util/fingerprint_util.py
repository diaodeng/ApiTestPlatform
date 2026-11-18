from __future__ import annotations

import hashlib
import re

# 指纹归一化规则：把消息中易变片段替换为占位符，保证"同一类错误"聚合为同一条事件记录。
# 归一化只处理数字/引号内容/UUID/十六进制串，不做分词，避免把不同错误错误合并。
_NORMALIZE_PATTERNS: list[tuple[re.Pattern, str]] = [
    # UUID（含大写）
    (re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"), "<uuid>"),
    # 十六进制长串（16位以上，常见于 trace_id / session / hash）
    (re.compile(r"\b[0-9a-fA-F]{16,}\b"), "<hex>"),
    # 纯数字串（2位以上，覆盖工单号、ID、端口等）
    (re.compile(r"\d{2,}"), "<num>"),
    # 单双引号内的字符串内容（路径、JSON 片段等易变部分）
    (re.compile(r"'[^'\n]{4,}'"), "'<s>'"),
    (re.compile(r'"[^"\n]{4,}"'), '"<s>"'),
]

# 指纹消息长度上限：只取异常消息前若干字符参与哈希，避免超长堆栈撑爆指纹
_FINGERPRINT_MESSAGE_MAX = 400


def normalize_error_message(message: str) -> str:
    """归一化异常消息，用于指纹计算。

    实现过程：
    1. 依次应用 UUID / 长十六进制 / 数字 / 引号内容替换规则；
    2. 压缩连续空白为单个空格；
    3. 截断到 _FINGERPRINT_MESSAGE_MAX 长度。

    :param message: 原始异常消息文本。
    :return: 归一化后的消息文本。
    """
    text = str(message or "")
    for pattern, replacement in _NORMALIZE_PATTERNS:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:_FINGERPRINT_MESSAGE_MAX]


def build_fingerprint(error_type: str, message: str, module: str) -> str:
    """计算异常事件指纹（error_type + 模块 + 归一化消息 的 SHA-1）。

    指纹维度设计：
    - error_type 与 module 必须参与：不同接口/不同任务的同名异常要分开告警；
    - 消息先归一化再参与：同一接口对不同工单/ID 报错仍聚合为同一指纹。

    :param error_type: 异常类型名（如 ValueError / ConnectionError）。
    :param message: 原始异常消息。
    :param module: 来源模块标识（如 api / celery 任务键 / capture 点名）。
    :return: 40 位十六进制指纹串。
    """
    normalized = normalize_error_message(message)
    raw = f"{str(error_type or 'UnknownError').strip()}|{str(module or '').strip()}|{normalized}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()
