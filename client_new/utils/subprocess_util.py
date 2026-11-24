"""Windows 子进程窗口隐藏参数工具。

供 GUI 进程（QTRClientNew.exe）spawn 控制台程序（git / CLI Worker / 解压工具等）
时统一使用，避免每次调用在桌面闪现一闪而过的 conhost 黑窗。
"""

from __future__ import annotations

import os
import subprocess
from typing import Any


def build_hidden_subprocess_kwargs() -> dict[str, Any]:
    """
    构建 Windows 下隐藏子进程控制台窗口的 subprocess 参数。

    实现过程：
    - 非 Windows 平台直接返回空 dict，调用方 ``**`` 展开无副作用；
    - Windows 下同时使用两层隐藏机制：
      1. ``CREATE_NO_WINDOW``：进程不分配新控制台；
      2. ``STARTUPINFO`` 的 ``STARTF_USESHOWWINDOW + SW_HIDE``：兜底隐藏窗口显示。
    :return: subprocess.run / subprocess.Popen 可用的额外参数字典
    """
    if os.name != "nt":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
    startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "startupinfo": startupinfo,
    }
