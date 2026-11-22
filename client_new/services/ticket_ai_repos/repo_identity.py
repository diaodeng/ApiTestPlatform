"""候选 Git URL 与分支的纯校验工具；不执行 Git，也不解析外部路径。"""

from __future__ import annotations

import re
from urllib.parse import urlsplit


_SCP_URL = re.compile(r"^git@([A-Za-z0-9.-]+):([^?#]+)$")
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def normalize_repo_identity(url: str) -> tuple[str, str]:
    """把 SSH/HTTP(S) 的完整 origin URL 归一为 (host[:port], group/repo)。

    只将传输协议视为等价；不能只比较末段，也不接受本地路径、查询参数、
    URL 凭证或编码后的路径片段（后者可隐藏目录分隔符）。
    """
    text = str(url or "").strip()
    if any(character.isspace() or ord(character) < 32 for character in text):
        raise ValueError("repoUrl 不允许空白或控制字符")
    scp_match = _SCP_URL.fullmatch(text)
    if scp_match:
        host, path, port = scp_match.group(1).lower(), scp_match.group(2), None
    else:
        parsed = urlsplit(text)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https", "ssh"} or not parsed.hostname:
            raise ValueError("repoUrl 仅允许带主机名的 HTTP(S)/SSH Git 地址")
        if ((scheme in {"http", "https"} and parsed.username is not None)
                or (scheme == "ssh" and parsed.username not in {None, "git"})
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("repoUrl 不允许 HTTP 用户名、凭证、查询参数或锚点")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("repoUrl 端口无效") from exc
        host, path = parsed.hostname.lower(), parsed.path.lstrip("/")
    if (not re.fullmatch(r"[a-z0-9.-]+", host) or host in {".", ".."}
            or host.startswith((".", "-")) or host.endswith((".", "-")) or ".." in host):
        raise ValueError("repoUrl 主机名无效")
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = path.split("/")
    if not parts or any(not _SEGMENT.fullmatch(part) or part in {".", ".."} for part in parts):
        raise ValueError("repoUrl 路径不安全")
    # 22/80/443 为 SSH/HTTP(S) 默认端口；显式非默认端口须精确匹配。
    return (f"{host}:{port}" if port and port not in {22, 80, 443} else host, "/".join(parts))


def normalize_remote_branch(value: str) -> str:
    """校验并剥离可选 refs/heads/、origin/ 前缀；拒绝 ref 注入。"""
    branch = str(value or "").strip()
    for prefix in ("refs/heads/", "refs/remotes/origin/", "origin/"):
        if branch.startswith(prefix):
            branch = branch[len(prefix):]
            break
    if (
        not branch or len(branch) > 128 or not _BRANCH.fullmatch(branch)
        or "//" in branch or ".." in branch or branch.endswith(("/", ".", ".lock"))
        or any(part.startswith(".") for part in branch.split("/"))
    ):
        raise ValueError("defaultBranch 不是安全的 Git 分支名")
    return branch
