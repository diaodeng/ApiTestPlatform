"""Git ref 版本号匹配纯工具（二期方案B，服务端侧）。

与 Agent 端 `client_new/services/ticket_ai_repos/branch_resolver.py` 的
match_version_ref 保持同一档位语义（两边独立实现，服务端不能 import
client_new）：

1. 分支末段归一 == 版本归一（如 release/2.1.3 匹配版本 2.1.3）；
2. tag 归一 == 版本归一（tag v2.1.3 去前导 v 后等于 2.1.3）；
3. 分支末段归一包含版本归一（release/2.1.3-rc1 包含 2.1.3）；
4. tag 归一包含版本归一；
5. 无命中 → 回退默认分支。

同级多命中取字典序最大（近似最新版本）；分支优先于 tag。本模块只做
无副作用纯计算，不做任何 Git 操作与数据库访问。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 版本 token 归一后允许的字符集（与 Agent 端口径一致）
_VERSION_TOKEN = re.compile(r"^[0-9a-z][0-9a-z._-]*$")


@dataclass(frozen=True)
class RefMatchResult:
    """一次 ref 匹配结果；name 为空表示回退默认分支。"""

    ref_type: str  # branch / tag
    name: str  # 空串 = 回退默认分支
    source: str  # version_branch / version_tag / default


def normalize_version_token(value: str | None) -> str:
    """版本号归一：去空白、去前导 v/V（后随数字才去）、转小写。"""
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] in ("v", "V") and text[1].isdigit():
        text = text[1:]
    return text.lower()


def _tail_segment(ref_name: str) -> str:
    """取引用名末段：release/2.1.3 → 2.1.3。"""
    return ref_name.rsplit("/", 1)[-1].strip()


def match_version_ref(
    branches: list[str] | tuple[str, ...],
    tags: list[str] | tuple[str, ...],
    version_key: str | None,
) -> RefMatchResult:
    """按版本号在远端引用中匹配分支/tag（纯函数，档位与 Agent 端一致）。

    :param branches: 远端分支名列表
    :param tags: 远端 tag 名列表
    :param version_key: 版本中心版本标识
    :return: 匹配结果；无命中/版本号异常时回退默认分支（name=""）
    """
    token = normalize_version_token(version_key)
    if not token or not _VERSION_TOKEN.fullmatch(token):
        return RefMatchResult("branch", "", "default")
    branch_norm = {b: normalize_version_token(_tail_segment(b)) for b in branches}
    tag_norm = {t: normalize_version_token(_tail_segment(t)) for t in tags}
    # 档位1：分支末段精确相等
    hits = sorted(b for b, n in branch_norm.items() if n == token)
    if hits:
        return RefMatchResult("branch", hits[-1], "version_branch")
    # 档位2：tag 精确相等
    hits = sorted(t for t, n in tag_norm.items() if n == token)
    if hits:
        return RefMatchResult("tag", hits[-1], "version_tag")
    # 档位3：分支末段包含版本
    hits = sorted(b for b, n in branch_norm.items() if token in n)
    if hits:
        return RefMatchResult("branch", hits[-1], "version_branch")
    # 档位4：tag 包含版本
    hits = sorted(t for t, n in tag_norm.items() if token in n)
    if hits:
        return RefMatchResult("tag", hits[-1], "version_tag")
    return RefMatchResult("branch", "", "default")
