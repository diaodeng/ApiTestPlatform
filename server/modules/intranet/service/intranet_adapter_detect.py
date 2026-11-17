"""内网站点适配器自动识别：按公开特征探测站点类型，用户无需维护地址映射。

识别原理（按命中优先级）：
1. PVE：GET /api2/json/version 返回 200 且 JSON 含 data.version——PVE 独有 API，判据最强；
2. Dockge：站点首页 HTML 包含 Dockge 前端特征标记（标题/Docker 文案组合）；
3. NginxUI：站点首页 HTML 包含 NginxUI 特征标记；
4. 全部未命中 → none（纯浏览器打开兜底：用户手动登录一次，WebView 会话持久化）。

职责边界：本文件只做"HTTP 特征探测 → 类型判定"；保存流程的落库在 intranet_site_service。
"""

import httpx

from modules.intranet.entity.do.intranet_do import (
    SITE_ADAPTER_DOCKGE,
    SITE_ADAPTER_NGINXUI,
    SITE_ADAPTER_NONE,
    SITE_ADAPTER_PVE,
)
from utils.log_util import logger

# 探测超时：识别在保存站点时同步执行，过长会拖慢保存交互
DETECT_TIMEOUT_SEC = 8.0

# 首页 HTML 特征标记（小写匹配）：按站点前端实际渲染内容维护，命中任意一个即判定。
# PVE 的 /api2/json/version 在较新版本未认证也返回 401，API 指纹不可依赖，以首页特征为主
_PVE_MARKERS = ("proxmox", "pve2/images/logo-128")
_DOCKGE_MARKERS = (">dockge<", "dockge</title>")
_NGINXUI_MARKERS = ("nginxui</title", "nginx-ui", "nginxui")


def _is_html(content_type: str) -> bool:
    """响应是否为 HTML 页面（特征标记匹配仅对 HTML 有效）。"""
    return "html" in (content_type or "").lower()


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response | None:
    """GET 单个探测地址：任何网络/状态异常都视为该判据不命中（返回 None），不中断识别。"""
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp
    except httpx.HTTPError:
        return None


async def detect_adapter(site_url: str, ssl_ignore: bool = False) -> tuple[str, str]:
    """探测站点类型，返回 (适配器key, 判据说明)。

    ssl_ignore 与登录适配器同口径：站点为自签证书时可跳过校验完成识别。
    """
    base = site_url.rstrip("/")
    try:
        async with httpx.AsyncClient(
            verify=not ssl_ignore, timeout=DETECT_TIMEOUT_SEC, follow_redirects=True
        ) as client:
            # 1. PVE 独有版本 API（老版本未认证可访问；新版 401 时依赖下方首页特征兜底）
            resp = await _get(client, f"{base}/api2/json/version")
            if resp is not None:
                try:
                    version = str((resp.json().get("data") or {}).get("version") or "")
                except ValueError:
                    version = ""
                if version:
                    return SITE_ADAPTER_PVE, f"PVE版本接口命中（版本 {version}）"

            # 2. 首页 HTML 特征标记（PVE / Dockge / NginxUI）
            resp = await _get(client, f"{base}/")
            if resp is not None and _is_html(resp.headers.get("content-type", "")):
                text = resp.text.lower()
                if any(marker in text for marker in _PVE_MARKERS):
                    return SITE_ADAPTER_PVE, "首页HTML命中PVE特征（proxmox）"
                if any(marker in text for marker in _DOCKGE_MARKERS):
                    return SITE_ADAPTER_DOCKGE, "首页HTML命中Dockge特征"
                if any(marker in text for marker in _NGINXUI_MARKERS):
                    return SITE_ADAPTER_NGINXUI, "首页HTML命中NginxUI特征"
    except Exception as exc:  # noqa: BLE001 —— 识别失败退化为纯浏览器，不阻断保存
        logger.warning(f"适配器自动识别异常（退化为纯浏览器打开）: url={site_url}，错误={type(exc).__name__}")
        return SITE_ADAPTER_NONE, f"探测异常（{type(exc).__name__}），已按纯浏览器打开处理"

    return SITE_ADAPTER_NONE, "未识别到已知站点特征，按纯浏览器打开处理"
