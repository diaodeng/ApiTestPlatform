"""流式透传决策纯函数：判定请求/响应体是否不整包缓冲、边收边转发。

只做无副作用的体积/类型判定，供 MockHandle 在 requestheaders / responseheaders
钩子中调用（mitmproxy 12 约定：stream 标志必须在 headers 钩子阶段设置，
在 request / response 钩子里设置已晚，body 已缓冲完）。

命中透传的语义代价（UI 与配置弹窗均有说明）：
- Body 在 UI 不可见（只显示头/状态/字节数，标注"已流式"）；
- 不能改写 Body、不能重放；
- mock / 断点命中的流量由调用方保证不透传（需要整包缓冲替换响应）。
"""

import math

from model.config import StreamPassthroughConfigModel

# 流式透传类型关键词分隔符：与流量过滤同口径（逗号或换行）
_FILE_TYPE_SEPARATORS = (",", "\n")


def parse_threshold_bytes(size_threshold_mb: float) -> int:
    """
    将配置的 MB 阈值换算为字节数。
    :param size_threshold_mb: 配置的体积阈值（MB），非法值已由模型校验器兜底为默认值
    :return: 字节数（向上取整，最小 1 字节）
    """
    try:
        resolved = float(size_threshold_mb)
    except (TypeError, ValueError):
        resolved = 1.0
    if math.isnan(resolved) or resolved <= 0:
        resolved = 1.0
    return max(int(resolved * 1024 * 1024), 1)


def split_file_type_keywords(file_types: str) -> list[str]:
    """
    拆分类型关键词清单：逗号/换行分隔，去除空白，统一小写。
    :param file_types: 配置的原始关键词文本
    :return: 小写关键词列表（保序、去空）
    """
    keywords: list[str] = []
    for chunk in (file_types or "").replace("\r", "").split("\n"):
        for item in chunk.split(","):
            keyword = item.strip().lower()
            if keyword:
                keywords.append(keyword)
    return keywords


def match_file_type(file_types: str, content_type: str) -> bool:
    """
    判断 Content-Type 是否命中文件类型关键词（子串匹配、忽略大小写）。
    :param file_types: 配置的关键词清单（逗号/换行分隔）
    :param content_type: 请求或响应的 Content-Type 头
    :return: 是否命中（任一关键词为 Content-Type 子串即命中）
    """
    normalized_type = (content_type or "").lower()
    if not normalized_type:
        return False
    return any(keyword in normalized_type for keyword in split_file_type_keywords(file_types))


def exceeds_threshold(size_threshold_mb: float, content_length: str | int | None) -> bool:
    """
    按 Content-Length 判断是否超过体积阈值。
    :param size_threshold_mb: 配置的体积阈值（MB）
    :param content_length: Content-Length 头原始值；缺失（分块传输）时无法判定返回 False
    :return: 是否超过阈值
    """
    if content_length is None or content_length == "":
        return False
    try:
        length = int(content_length)
    except (TypeError, ValueError):
        return False
    if length <= 0:
        return False
    return length >= parse_threshold_bytes(size_threshold_mb)


def should_stream_request(config: StreamPassthroughConfigModel, content_length, content_type: str) -> bool:
    """
    请求体透传判定：超过体积阈值或命中文件类类型（如 multipart 上传）即透传。
    :param config: 流式透传配置
    :param content_length: 请求 Content-Length 头原始值
    :param content_type: 请求 Content-Type 头
    :return: 是否透传请求体
    """
    if not config or not config.enabled or not config.stream_request:
        return False
    if exceeds_threshold(config.size_threshold_mb, content_length):
        return True
    return config.file_types_enabled and match_file_type(config.file_types, content_type)


def should_stream_response(config: StreamPassthroughConfigModel, content_length, content_type: str) -> bool:
    """
    响应体透传判定：超过体积阈值或命中文件类类型（如视频/安装包下载）即透传。
    :param config: 流式透传配置
    :param content_length: 响应 Content-Length 头原始值（分块响应缺失时仅类型命中可透传）
    :param content_type: 响应 Content-Type 头
    :return: 是否透传响应体
    """
    if not config or not config.enabled or not config.stream_response:
        return False
    if exceeds_threshold(config.size_threshold_mb, content_length):
        return True
    return config.file_types_enabled and match_file_type(config.file_types, content_type)
