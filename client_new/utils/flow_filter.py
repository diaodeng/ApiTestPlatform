"""流量过滤规则解析与匹配。

规则文本按逗号或换行分隔，支持三类：
- 以 `.` 开头：按请求路径后缀匹配（如 `.png`）；
- 含 `/`：按请求路径子串匹配（如 `/health`）；
- 形如域名：按 host 子串匹配（如 `img.rtacdn-os.com`），并会同步加入
  mitmproxy 的 ignore_hosts，使该主机的连接完全不被解密与抓包。
其余规则按请求路径子串匹配。

域名规则支持 `*.example.com` 写法（等价于 `example.com` 子串匹配）。
"""

from __future__ import annotations

import re

# 形如域名的规则：至少包含一个点，且不含路径分隔符；允许 *. 通配前缀。
_HOST_RULE_RE = re.compile(r"^[a-z0-9*][a-z0-9.*_-]*\.[a-z0-9_-]+$", re.IGNORECASE)


def split_rules(raw: str) -> list[str]:
    """
    按换行与逗号拆分规则文本。

    :param raw: 原始规则文本
    :return: 去空白后的规则列表
    """
    rules: list[str] = []
    for line in (raw or "").splitlines():
        for item in line.split(","):
            value = item.strip()
            if value:
                rules.append(value)
    return rules


def is_host_rule(rule: str) -> bool:
    """
    判断规则是否按域名处理（用于同步到 mitmproxy ignore_hosts）。

    :param rule: 单条规则
    :return: 是否域名规则
    """
    text = (rule or "").strip()
    if not text or text.startswith(".") or "/" in text:
        return False
    return bool(_HOST_RULE_RE.match(text))


def derive_ignore_hosts(raw: str) -> list[str]:
    """
    从过滤规则中提取域名规则，转换为 mitmproxy ignore_hosts 正则。

    mitmproxy 用 re.search 匹配 `host:port` 与 TLS SNI，因此转义后的
    域名子串即可命中该主机下的所有请求。

    :param raw: 原始规则文本
    :return: 去重保序的正则列表
    """
    patterns: list[str] = []
    seen: set[str] = set()
    for rule in split_rules(raw):
        if not is_host_rule(rule):
            continue
        text = rule[2:] if rule.startswith("*.") else rule
        pattern = re.escape(text)
        if pattern not in seen:
            seen.add(pattern)
            patterns.append(pattern)
    return patterns


def match_flow_rule(path: str, host: str, raw: str) -> bool:
    """
    判断请求是否命中流量过滤规则。

    :param path: 请求路径（可含 query）
    :param host: 请求 host
    :param raw: 原始规则文本
    :return: 是否命中（命中则完全放行，不记录、不 mock、不延迟）
    """
    normalized_path = (path or "").split("?", 1)[0].lower()
    normalized_host = (host or "").lower()

    for rule in split_rules(raw):
        lower = rule.lower()
        if lower.startswith("."):
            if normalized_path.endswith(lower):
                return True
            continue
        if is_host_rule(lower):
            host_pattern = lower[2:] if lower.startswith("*.") else lower
            if host_pattern in normalized_host:
                return True
            continue
        if lower in normalized_path:
            return True
    return False