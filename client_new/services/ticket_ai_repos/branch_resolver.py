"""按版本号智能匹配远端分支/tag 的纯解析服务；解析失败一律降级默认分支。

职责边界（2026-12-03 方案A设计）：
- 仅服务于 POS 主仓 AI 分析链路：映射 branchName 留空时，按服务端下发的
  versionKey 在远端引用列表中自动选择分支或 tag；显式手填（含 tag: 前缀）
  完全不走本服务，存量映射行为零变化。
- 匹配档位从高到低：分支末段精确 == 版本 → tag 精确 == 版本 → 分支末段包含
  版本 → tag 包含版本 → 回退默认分支。同级多命中取字典序最大（近似最新版本）。
- 解析失败（ls-remote 超时/网络/凭证问题）不判任务失败，降级为默认分支语义，
  与"分支留空回退 master/main"的既有行为一致；失败原因写入日志与审计字段。
- 纯函数与 Git 只读命令分离：match_version_ref 是纯函数可单测；list_refs 只做
  `git ls-remote`，不 fetch、不 clone、不改本地仓库任何状态。
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from utils.subprocess_util import build_hidden_subprocess_kwargs


# ls-remote 单次上限：远端引用列表通常数百行，60s 覆盖内网 GitLab 慢查询场景。
LS_REMOTE_TIMEOUT_SEC = 60
# 版本 token 归一后允许的字符集：数字、小写字母、点、下划线、连字符。
_VERSION_TOKEN = re.compile(r"^[0-9a-z][0-9a-z._-]*$")


@dataclass(frozen=True)
class RemoteRefs:
    """远端引用列表：分支与 tag 分开存放，均不带 refs/heads/、refs/tags/ 前缀。"""

    branches: tuple[str, ...]
    tags: tuple[str, ...]


@dataclass(frozen=True)
class RefResolution:
    """一次 ref 解析结果；name 为空表示回退默认分支（调用方继续走默认分支探测）。"""

    ref_type: str  # branch / tag
    name: str  # 空串 = 回退默认分支
    source: str  # explicit / version_branch / version_tag / default
    note: str = ""  # 解析过程说明（降级原因等），仅日志与审计展示


def parse_ref_spec(raw: str | None) -> tuple[str | None, str]:
    """解析映射 branchName 原始值 → (ref_type, name)。

    - 空/纯空白 → (None, "")：需要按版本号智能解析；
    - "tag:" 前缀（大小写不敏感）→ ("tag", 名称)：显式指定 tag；
    - 其余 → ("branch", 名称)：显式指定分支，行为与历史完全一致。
    注意：不做格式合法性校验，交给调用方的分支名/tag 名校验逻辑。
    """
    text = str(raw or "").strip()
    if not text:
        return None, ""
    if text.lower().startswith("tag:"):
        return "tag", text[4:].strip()
    return "branch", text


def normalize_version_token(value: str | None) -> str:
    """版本号归一：去空白、去前导 v/V（后随数字才去）、转小写。

    例：'V2.1.3' → '2.1.3'，'release/2.1.3' → 'release/2.1.3'（末段匹配时再取末段）。
    非 v 前缀（如 'verify'）不受影响：v 后必须跟数字才剥离。
    """
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] in ("v", "V") and text[1].isdigit():
        text = text[1:]
    return text.lower()


def _tail_segment(ref_name: str) -> str:
    """取引用名末段：release/2.1.3 → 2.1.3，v2.1.3 → v2.1.3。"""
    return ref_name.rsplit("/", 1)[-1].strip()


def match_version_ref(refs: RemoteRefs, version_key: str | None) -> RefResolution:
    """按版本号在远端引用中匹配分支/tag（纯函数）。

    档位（高→低）：
    1. 分支末段归一 == 版本归一（如 release/2.1.3 匹配 2.1.3）；
    2. tag 归一 == 版本归一（含去 v 前缀后相等，如 tag v2.1.3 匹配 2.1.3）；
    3. 分支末段归一包含版本归一（release/2.1.3-rc1 包含 2.1.3）；
    4. tag 同上；
    5. 无命中 → 回退默认分支（source=default）。

    同档多命中取字典序最大（近似最新版本）；分支优先于 tag（活跃分支通常比
    发版快照更适合根因分析，tag 仅在无任何版本分支时兜底）。
    """
    token = normalize_version_token(version_key)
    if not token or not _VERSION_TOKEN.fullmatch(token):
        return RefResolution("branch", "", "default", note="版本号为空或格式异常，跳过智能匹配")
    # 预归一：末段 + 去 v 前缀，比较集缓存避免重复归一。
    branch_norm = {b: normalize_version_token(_tail_segment(b)) for b in refs.branches}
    tag_norm = {t: normalize_version_token(_tail_segment(t)) for t in refs.tags}
    # 档位1：分支末段精确相等。
    hits = sorted(b for b, n in branch_norm.items() if n == token)
    if hits:
        return RefResolution("branch", hits[-1], "version_branch")
    # 档位2：tag 精确相等。
    hits = sorted(t for t, n in tag_norm.items() if n == token)
    if hits:
        return RefResolution("tag", hits[-1], "version_tag")
    # 档位3：分支末段包含版本（如 2.1.3-rc1 包含 2.1.3）。
    hits = sorted(b for b, n in branch_norm.items() if token in n)
    if hits:
        return RefResolution("branch", hits[-1], "version_branch",
                             note=f"分支末段包含版本号，非精确匹配: {hits[-1]}")
    # 档位4：tag 包含版本。
    hits = sorted(t for t, n in tag_norm.items() if token in n)
    if hits:
        return RefResolution("tag", hits[-1], "version_tag",
                             note=f"tag 包含版本号，非精确匹配: {hits[-1]}")
    return RefResolution("branch", "", "default", note=f"远端无版本号相关分支/tag，回退默认分支: version={token}")


def list_remote_refs(repo_path_or_url: Path | str) -> RemoteRefs:
    """对本地仓库（取其 origin）或任意 URL 执行 `git ls-remote`，返回分支/tag 列表。

    只读操作：不 fetch、不 clone、不改工作区与本地引用；隐藏窗口、禁交互凭证，
    凭证取不到立即失败由调用方降级。输出解析：
    - 跳过 `^{}` 结尾的 peel 行（annotated tag 会输出两条，取对象行即可）；
    - refs/heads/* → branches，refs/tags/* → tags，HEAD 与其他引用忽略。
    """
    target = str(repo_path_or_url)
    env = {**_base_git_env()}
    result = subprocess.run(
        ["git", "-c", "credential.interactive=false", "ls-remote", "--heads", "--tags", target],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=LS_REMOTE_TIMEOUT_SEC, env=env,
        **build_hidden_subprocess_kwargs(),
    )
    if result.returncode:
        stderr_lines = [line.strip() for line in (result.stderr or "").splitlines() if line.strip()]
        detail = stderr_lines[-1][:200] if stderr_lines else f"exit={result.returncode}"
        raise RuntimeError(f"ls-remote 失败: {detail}")
    branches: list[str] = []
    tags: list[str] = []
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if not line or "\t" not in line:
            continue
        ref_name = line.split("\t", 1)[1].strip()
        if ref_name.endswith("^{}"):
            continue
        if ref_name.startswith("refs/heads/"):
            branches.append(ref_name[len("refs/heads/"):])
        elif ref_name.startswith("refs/tags/"):
            tags.append(ref_name[len("refs/tags/"):])
    return RemoteRefs(branches=tuple(branches), tags=tuple(tags))


def _base_git_env() -> dict[str, str]:
    """ls-remote 的基础环境：禁交互凭证弹窗，保留既有凭证管理器/代理配置。

    与候选仓 _fetch_branch 同口径：不清空 GIT_CONFIG_SYSTEM/GIT_CONFIG_GLOBAL，
    否则内网 GitLab 域的凭证管理器会失联。
    """
    import os

    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo",
            "GIT_NO_REPLACE_OBJECTS": "1"}


def resolve_ref_for_version(
    *,
    branch_name_raw: str | None,
    version_key: str | None,
    ls_remote_target: Path | str | None,
) -> RefResolution:
    """入口：显式指定直接返回，留空时按版本号智能匹配。

    :param branch_name_raw: 映射 branchName 原始值（可能含 tag: 前缀或为空）。
    :param version_key: 服务端下发的版本号（mapping.versionKey）。
    :param ls_remote_target: 本地仓库路径（取其 origin）或远端 URL；为 None 时
        无法列出远端引用，直接降级默认分支。
    :return: RefResolution；解析失败不抛异常，降级为默认分支并在 note 说明。
    """
    ref_type, name = parse_ref_spec(branch_name_raw)
    if ref_type is not None:
        # 显式指定（分支或 tag:xxx）：原样返回，不做任何智能替换。
        return RefResolution(ref_type, name, "explicit")
    if not ls_remote_target:
        return RefResolution("branch", "", "default", note="无 ls-remote 目标，跳过智能匹配")
    try:
        refs = list_remote_refs(ls_remote_target)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        logger.warning(f"AI仓库智能选分支失败，降级默认分支: target={ls_remote_target}, error={exc}")
        return RefResolution("branch", "", "default", note=f"远端引用列表获取失败，已降级默认分支: {exc}")
    resolution = match_version_ref(refs, version_key)
    logger.info(
        f"AI仓库智能选分支: version={normalize_version_token(version_key) or '(空)'}, "
        f"branches={len(refs.branches)}, tags={len(refs.tags)}, "
        f"result={resolution.ref_type}:{resolution.name or '(默认分支)'}, source={resolution.source}"
    )
    return resolution
