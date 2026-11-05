# -*- coding: utf-8 -*-
"""
本地文件 Mock：按规则匹配请求路径，直接读取本地文件内容构造响应。

设计要点：
- 规则存在 MitmProxyConfigModel.local_mock_rules，保存即热生效（运行时通过 RuntimeConfig 下发）；
- 匹配在远程 mock 探测之前执行，命中即短路（不再探测远程 mock 服务）；
- 文件内容按 (file_path, mtime, size) 缓存，文件未变化不重复读盘，
  用户直接编辑本地文件后下一次请求自动使用新内容；
- 大文件读盘走线程池（asyncio.to_thread），不阻塞代理事件循环；
- 本模块只做规则匹配与文件缓存，不做 HTTP 语义构造（Response.make 由调用方完成）。
"""

import asyncio
import os
import re
import threading
import time
from dataclasses import dataclass

from loguru import logger

from model.config import LocalMockRuleModel


@dataclass
class LocalMockFileCacheEntry:
    """本地 mock 文件缓存条目：按 mtime+size 判定是否失效。"""

    content: bytes  # 文件字节内容
    mtime: float  # 读取时的文件修改时间
    size: int  # 读取时的文件大小（字节）


class LocalMockFileCache:
    """
    本地 mock 文件内容缓存。

    线程安全：代理事件循环与线程池读盘线程都会访问，统一加锁保护。
    缓存键为文件绝对路径，值含内容与读取时的 mtime/size 快照；
    命中时校验 stat 与快照一致才复用，不一致（文件被编辑）则重新读盘。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._cache: dict[str, LocalMockFileCacheEntry] = {}

    def get_or_load(self, file_path: str) -> bytes:
        """
        获取文件内容：缓存有效直接复用，否则读盘并回填缓存。

        :param file_path: 文件绝对路径
        :return: 文件字节内容；读盘失败抛出原始异常由调用方处理
        """
        stat = os.stat(file_path)
        mtime = stat.st_mtime
        size = stat.st_size

        with self._lock:
            entry = self._cache.get(file_path)
            if (
                entry is not None
                and entry.mtime == mtime
                and entry.size == size
            ):
                return entry.content

        content = self._read_file(file_path)
        with self._lock:
            self._cache[file_path] = LocalMockFileCacheEntry(
                content=content, mtime=mtime, size=size
            )
        return content

    @staticmethod
    def _read_file(file_path: str) -> bytes:
        """
        同步读盘（在工作线程中调用），一次读入全量内容。

        :param file_path: 文件绝对路径
        :return: 文件字节内容
        """
        with open(file_path, "rb") as f:
            return f.read()

    def invalidate(self, file_path: str | None = None):
        """
        失效缓存：指定路径则仅删该路径，否则全量清空。

        :param file_path: 文件绝对路径；None 表示清空全部
        """
        with self._lock:
            if file_path is None:
                self._cache.clear()
            else:
                self._cache.pop(file_path, None)


# 模块级共享缓存：MockHandle 每次代理会话都会重建，文件缓存应跨会话保留
local_mock_file_cache = LocalMockFileCache()


def match_local_mock_rule(rules: list[LocalMockRuleModel], method: str, path: str):
    """
    按规则顺序匹配请求，返回第一条命中的规则。

    匹配口径：
    - path 取请求路径去 query 部分，忽略大小写（与流量过滤口径一致）；
    - method 为 ANY 时不校验方法，否则大写精确比较；
    - match_type 分派：exact 精确相等 / prefix 前缀 / contains 子串 / regex 正则（search 语义）；
    - 正则编译失败视为规则配置错误，记日志并跳过该规则，不中断整体匹配。

    :param rules: 本地 mock 规则列表（仅 enabled 的规则参与匹配）
    :param method: 请求方法
    :param path: 请求路径（可含 query）
    :return: 命中的规则对象；未命中返回 None
    """
    normalized_path = (path or "").split("?", 1)[0].lower()
    normalized_method = (method or "").upper()

    for rule in rules or []:
        if not rule.enabled:
            continue
        rule_path = (rule.path or "").strip()
        if not rule_path:
            continue

        if rule.method and rule.method.upper() != "ANY":
            if rule.method.upper() != normalized_method:
                continue

        rule_path_lower = rule_path.lower()
        match_type = (rule.match_type or "contains").lower()
        if match_type == "exact":
            matched = normalized_path == rule_path_lower
        elif match_type == "prefix":
            matched = normalized_path.startswith(rule_path_lower)
        elif match_type == "regex":
            try:
                matched = re.search(rule_path, normalized_path) is not None
            except re.error as e:
                logger.warning(f"本地mock规则正则无效，已跳过 name={rule.name}, pattern={rule_path}, err={e}")
                continue
        else:
            # contains 为默认口径
            matched = rule_path_lower in normalized_path

        if matched:
            return rule
    return None


def parse_extra_headers(raw_headers: str) -> list[tuple[str, str]]:
    """
    解析规则配置的附加响应头文本为键值对列表。

    支持 `k: v` 与 `k=v` 两种行内写法，逐条保留（不合并同名头）。

    :param raw_headers: 多行文本，每行一条
    :return: (key, value) 列表
    """
    result: list[tuple[str, str]] = []
    for line in (raw_headers or "").splitlines():
        current_line = line.strip()
        if not current_line:
            continue
        if ":" in current_line:
            key, value = current_line.split(":", 1)
        elif "=" in current_line:
            key, value = current_line.split("=", 1)
        else:
            continue
        key = key.strip()
        value = value.strip()
        if key:
            result.append((key, value))
    return result


async def load_local_mock_content(file_path: str) -> bytes:
    """
    线程池读取本地 mock 文件内容，避免大文件读盘阻塞事件循环。

    :param file_path: 文件绝对路径
    :return: 文件字节内容
    """
    return await asyncio.to_thread(local_mock_file_cache.get_or_load, file_path)


def build_local_mock_headers(rule: LocalMockRuleModel) -> list[tuple[bytes, bytes]]:
    """
    构造本地 mock 响应头列表（mitmproxy Response.make 接受的元组列表形态）。

    - Content-Type 取规则的响应格式（用户未配置时兜底 application/json）；
    - 附加响应头按行解析追加；
    - 不设置 Content-Length / Content-Encoding：Content-Length 由 mitmproxy 按
      body 自动重算，压缩声明与明文 body 不一致会导致解压失败（与远程 mock
      透传黑名单 MOCK_RESPONSE_HEADER_SKIP 同口径）。

    :param rule: 命中的本地 mock 规则
    :return: (key_bytes, value_bytes) 响应头列表
    """
    content_type = (rule.content_type or "").strip() or "application/json"
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", content_type.encode("utf-8"))
    ]
    # 同名覆盖：content-type 以规则配置的响应格式为准
    for key, value in parse_extra_headers(rule.extra_headers):
        if key.lower() == "content-type":
            continue
        headers.append(
            (key.encode("utf-8", "surrogateescape"), value.encode("utf-8", "surrogateescape"))
        )
    return headers


def format_local_mock_file_error(file_path: str, err: Exception) -> str:
    """
    格式化文件读取失败的提示文本（用于日志与 UI 状态提示）。

    :param file_path: 文件绝对路径
    :param err: 读取异常
    :return: 提示文本
    """
    return f"本地mock文件读取失败: {file_path}, err={err}"


def now_ms() -> int:
    """当前毫秒时间戳（延迟等待与日志耗时用）。"""
    return int(time.time() * 1000)
