from __future__ import annotations

import re
from urllib.parse import urlsplit

_SCP_GIT_URL = re.compile(r"^git@(?P<host>[A-Za-z0-9.-]+):(?P<path>[^?#]+)$")
_HOST = re.compile(r"^[A-Za-z0-9.-]+$")
_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def normalize_git_repo_identity(repo_url: str | None) -> str:
    """
    把 HTTP/HTTPS/SSH 仓库地址转换为用于比较的 host/path 身份。

    只比较仓库身份，不修改原地址或执行网络访问；路径大小写保留，防止
    不同大小写的 Git 仓库被错误合并。地址带凭证、查询参数或片段时拒绝。
    :param repo_url: Git 仓库地址
    :return: 规范化的 host/path 身份，无效地址返回空字符串
    """
    text = str(repo_url or "").strip()
    if not text or re.search(r"\s|[\x00-\x1f\x7f%]", text):
        return ""
    scp_match = _SCP_GIT_URL.fullmatch(text)
    if scp_match:
        host = scp_match.group("host").lower()
        path = scp_match.group("path")
    else:
        try:
            parsed = urlsplit(text)
            if parsed.scheme.lower() not in {"http", "https", "ssh"} or not parsed.hostname:
                return ""
            if parsed.password or parsed.query or parsed.fragment:
                return ""
            if parsed.scheme.lower() == "ssh" and parsed.username not in (None, "git"):
                return ""
            if parsed.scheme.lower() != "ssh" and parsed.username is not None:
                return ""
            host = parsed.hostname.lower()
            port = parsed.port
            if port and port not in (22, 80, 443):
                host += f":{port}"
            path = parsed.path.lstrip("/")
        except ValueError:
            return ""
    hostname = host.split(":", 1)[0]
    if (
        not _HOST.fullmatch(hostname)
        or hostname.startswith((".", "-"))
        or hostname.endswith((".", "-"))
        or ".." in hostname
    ):
        return ""
    path = path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]
    segments = path.split("/")
    if not path or any(not _PATH_SEGMENT.fullmatch(segment) or segment in (".", "..") for segment in segments):
        return ""
    return f"{host}/{path}"
