# -*- coding: utf-8 -*-
"""
客户端渲染环境探测与用户提示。

背景：pywebview 在 Windows 上依赖 Microsoft Edge WebView2 Runtime 渲染
（Runtime 通常随 Edge 浏览器安装，但 LTSC/精简系统/企业裁剪版可能没有）。
探测不到时 pywebview 会静默降级到 IE 内核（MSHTML），而前端是 ES module
应用，IE 内核无法执行模块脚本，表现为**整页空白且无任何报错**。

本模块职责：
1. 启动前探测 WebView2 Runtime / .NET Framework / pywebview 将选择的渲染引擎，
   结果落日志（排障依据，对应 pywebview winforms.py 的同款注册表逻辑）；
2. 探测 Edge 浏览器路径：WebView2 缺失时，浏览器回退模式（ui_web/fallback）
   用 `msedge --app` 托管前端窗口；
3. 提供 pywebview 渲染引擎就绪探针 URL（index.html ES5 兜底脚本回跳用）。
"""

import os
import sys
from pathlib import Path

from loguru import logger

# WebView2 Evergreen Runtime 官方独立安装器下载地址（微软开发者站点）
WEBVIEW2_DOWNLOAD_URL = "https://developer.microsoft.com/microsoft-edge/webview2/"

# pywebview 判定可用的最低 WebView2 版本（与 winforms.py _is_chromium 口径一致）
WEBVIEW2_MIN_VERSION = "86.0.622.0"

# 注册表中的 WebView2 发行通道键（顺序与 pywebview winforms.py 相同）
_WEBVIEW2_CHANNEL_KEYS = [
    ("{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "WebView2 Runtime（正式版）"),
    ("{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}", "WebView2 Beta"),
    ("{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}", "WebView2 Dev"),
    ("{65C35B14-6C1D-4122-AC46-7148CC9D6497}", "WebView2 Canary"),
]

# .NET Framework 4.6.2 对应的 Release 注册表值（pywebview 硬性要求）
_NET_RELEASE_MIN = 394802


def _read_edge_build(hive, key_guid: str) -> str:
    """
    读取指定注册表蜂巢下 WebView2 通道的版本号（pv 值）。

    口径与 pywebview winforms.py edge_build 一致：
    x86 机器或 HKCU 走原路径，x64 HKLM 走 WOW6432Node 路径。

    :param hive: winreg 蜂巢（HKEY_CURRENT_USER / HKEY_LOCAL_MACHINE）
    :param key_guid: 通道 GUID
    :return: 版本号字符串；未安装返回 "0"
    """
    import winreg
    from platform import machine

    try:
        if machine() == "x86" or hive == winreg.HKEY_CURRENT_USER:
            sub_path = rf"Microsoft\EdgeUpdate\Clients\{key_guid}"
        else:
            sub_path = rf"WOW6432Node\Microsoft\EdgeUpdate\Clients\{key_guid}"
        with winreg.OpenKey(hive, rf"SOFTWARE\{sub_path}") as reg_key:
            build, _ = winreg.QueryValueEx(reg_key, "pv")
            return str(build)
    except Exception:
        return "0"


def _read_net_framework_release() -> int | None:
    """
    读取 .NET Framework 4 的 Release 注册表值。

    :return: Release 值；读不到（未装 .NET 4.x）返回 None
    """
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full"
        ) as net_key:
            release, _ = winreg.QueryValueEx(net_key, "Release")
            return int(release)
    except Exception:
        return None


def detect_webview2_runtime() -> dict:
    """
    探测 WebView2 Runtime 安装状态。

    探测顺序与 pywebview 一致：优先环境变量 WEBVIEW2_RUNTIME_PATH
    （Fixed Version 指定路径方式），再逐通道查注册表取最高版本。

    :return: {
        available: bool,           # 是否可用
        version: str,              # 版本号（不可用为 "0"）
        channel: str,              # 命中的通道描述（不可用为 ""）
        via_env: bool,             # 是否通过 WEBVIEW2_RUNTIME_PATH 命中
        net_release: int | None,   # .NET Framework Release 值（读不到为 None）
        net_ok: bool,              # .NET 版本是否满足 pywebview 要求
    }
    """
    # 非 Windows 平台（开发环境 macOS/Linux）直接报可用，跳过注册表探测
    if not sys.platform.startswith("win"):
        return {
            "available": True, "version": "", "channel": "非 Windows 平台",
            "via_env": False, "net_release": None, "net_ok": True,
        }

    via_env = bool(os.environ.get("WEBVIEW2_RUNTIME_PATH"))
    best_version = "0"
    best_channel = ""
    import winreg

    for key_guid, description in _WEBVIEW2_CHANNEL_KEYS:
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            version = _read_edge_build(hive, key_guid)
            if _version_at_least(version, WEBVIEW2_MIN_VERSION) and version > best_version:
                best_version = version
                best_channel = description

    net_release = _read_net_framework_release()
    net_ok = net_release is not None and net_release >= _NET_RELEASE_MIN
    # pywebview 的可用判定 = .NET 达标 且 WebView2 版本达标（环境变量路径方式视为可用）
    available = net_ok and (via_env or best_version != "0")
    return {
        "available": available,
        "version": best_version,
        "channel": best_channel,
        "via_env": via_env,
        "net_release": net_release,
        "net_ok": net_ok,
    }


def _version_at_least(version: str, minimum: str) -> bool:
    """按数字段比较版本号是否不低于最低要求（口径同 pywebview _is_new_version）。"""
    current_parts = version.split(".")
    for index, part in enumerate(minimum.split(".")):
        if len(current_parts) > index:
            try:
                if int(current_parts[index]) < int(part):
                    return False
                if int(current_parts[index]) > int(part):
                    return True
            except ValueError:
                return False
    return True


# Edge 浏览器常见安装路径（WebView2 缺失时的回退渲染宿主候选）
_EDGE_COMMON_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def detect_edge_browser() -> str:
    """
    探测本机 Edge 浏览器可执行文件路径（浏览器回退模式用）。

    背景：Edge 浏览器是 Win10/11 的系统组件，覆盖面远大于 WebView2 Runtime
    （LTSC/精简系统往往只有 Edge 没有 WebView2）。WebView2 缺失时，应用改为
    用 `msedge --app=<本地地址>` 打开本地 HTTP 服务托管的前端页面，观感与
    pywebview 窗口几乎一致。

    探测顺序：
    1. 注册表 App Paths 键（覆盖自定义安装位置）；
    2. Program Files 常见安装路径。

    :return: msedge.exe 绝对路径；未找到返回空字符串
    """
    if not sys.platform.startswith("win"):
        return ""
    import winreg

    # App Paths 注册表键：Edge 安装/更新时会登记实际路径
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(
                hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
            ) as reg_key:
                value, _ = winreg.QueryValueEx(reg_key, None)  # 默认值
                path = str(value).strip().strip('"')
                if path and Path(path).is_file():
                    return path
        except Exception:
            continue
    for raw_path in _EDGE_COMMON_PATHS:
        if Path(raw_path).is_file():
            return raw_path
    return ""


def log_render_environment() -> dict:
    """
    探测渲染环境并落日志（启动时调用，在 webview.start 之前）。

    :return: detect_webview2_runtime() 的探测结果
    """
    result = detect_webview2_runtime()
    if result["via_env"]:
        logger.info("渲染环境探测: WEBVIEW2_RUNTIME_PATH 环境变量已指定 WebView2 路径")
    logger.info(
        f"渲染环境探测: WebView2 Runtime 可用={result['available']}, "
        f"版本={result['version'] or '(未检出)'}, 通道={result['channel'] or '(未检出)'}, "
        f".NET Release={result['net_release'] if result['net_release'] is not None else '(未检出)'}"
        f"（要求 >= {_NET_RELEASE_MIN} 即 .NET 4.6.2）"
    )
    if not result["available"]:
        logger.warning(
            "未检出可用的 WebView2 Runtime，pywebview 将降级到 IE 内核（MSHTML），"
            "前端页面将无法渲染（白屏）。提示用户安装 WebView2 Runtime 后重启。"
        )
    return result


def log_gui_renderer():
    """
    记录 pywebview 实际选择的渲染引擎（webview.start 之后调用）。

    pywebview 内部用标准 logging（非 loguru），选择结果默认不落我们的日志；
    main.py 已把标准 logging 拦接转发到 loguru，这里再显式读一次
    platforms.winforms.renderer，把"最终用了什么引擎"固化成一行明确日志。
    仅 Windows 下尝试读取；失败静默跳过。
    """
    if not sys.platform.startswith("win"):
        return
    try:
        from webview.platforms import winforms

        logger.info(f"pywebview 渲染引擎: {getattr(winforms, 'renderer', '(未知)')}")
    except Exception as e:
        logger.debug(f"读取 pywebview 渲染引擎失败（不影响运行）: {e}")


def frontend_entry_exists(static_dir: Path) -> bool:
    """
    检查前端入口 index.html 是否存在（打包漏带静态资源时给出明确报错）。

    :param static_dir: 前端静态资源目录
    :return: 是否存在
    """
    return (static_dir / "index.html").exists()
