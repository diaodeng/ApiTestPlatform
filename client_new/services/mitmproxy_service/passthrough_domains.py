"""直通域名（TLS 层 ignore_hosts）配置转换纯函数。

把用户输入的域名/IP 清单转换为 mitmproxy ``ignore_hosts`` 正则列表。

mitmproxy 12 的匹配语义（addons/next_layer.py，已核实源码）：
- 候选串固定为 ``host:port`` 形式（服务器地址 IP、HTTP Host 头、TLS SNI）；
- 使用 ``re.search(rex, host, re.IGNORECASE)`` 子串匹配。

因此用户输入 ``example.com`` 必须转换为 ``(^|\\.)example\\.com(?::\\d+)?$``：
- ``(^|\\.)`` 保证按域边界匹配（``example.com`` 不会误伤 ``notexample.com``），
  同时天然覆盖全部子域（``api.example.com``）；
- ``(?::\\d+)?$`` 兼容候选串自带的 ``:port`` 后缀。

作用域说明：直通发生在 TLS 握手前，唯一可判定依据是目标域名（SNI）或 IP，
不支持按数据类型判断（此时内容还是密文）；按内容类型放行 body 是流式透传的职责。
"""

import re

# 通配符 * 在域名段内的正则替身：匹配单个域名段内任意字符（不含点）
_WILDCARD_SEGMENT = r"[^.]*"


def normalize_domain_token(token: str) -> str:
    """
    归一化单条域名/IP 输入：去空白、小写、剥离 ``*.`` 与前导点、剥离路径与尾部端口。
    :param token: 用户输入的单条 token
    :return: 归一化后的域名或 IP 字面量（如 ``*.Example.COM:443/`` → ``example.com``）
    """
    normalized = token.strip().lower()
    # 剥离通配前缀与手误的前导点/协议头：*.a.com、.a.com、https://a.com 等价于 a.com
    for prefix in ("*.", ".", "http://", "https://"):
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):]
    # 取路径前的主机部分，再剥离尾部 :端口（mitmproxy 候选串自带端口，用户可能顺手带上）
    host_part = normalized.split("/", 1)[0]
    return re.sub(r":\d+$", "", host_part)


def _token_to_regex(token: str) -> str:
    """
    单条 token 转正则：``*`` 通配符转为段内任意匹配，其余字符转义，
    加域边界前缀与可选端口后缀锚定。
    :param token: 归一化后的域名或 IP
    :return: mitmproxy ignore_hosts 正则字符串
    """
    parts = [re.escape(part) if part != "*" else _WILDCARD_SEGMENT for part in token.split("*")]
    return r"(^|\.)" + r"[^.]*".join(parts) + r"(?::\d+)?$"


def build_ignore_hosts(patterns: str) -> list[str]:
    """
    把用户输入的直通域名清单转为 mitmproxy ignore_hosts 正则列表。
    逗号/换行分隔；空串/未启用场景返回空列表（mitmproxy 默认全量拦截）。
    :param patterns: 用户输入的原始清单文本
    :return: 去重保序的正则字符串列表
    """
    regexes: list[str] = []
    seen: set[str] = set()
    for chunk in (patterns or "").replace("\r", "").split("\n"):
        for item in chunk.split(","):
            token = normalize_domain_token(item)
            if not token:
                continue
            regex = _token_to_regex(token)
            if regex in seen:
                continue
            seen.add(regex)
            regexes.append(regex)
    return regexes
