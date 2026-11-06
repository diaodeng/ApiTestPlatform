import os
import subprocess
import sys
from pathlib import Path


CERT_FILE_NAMES = ("mitmproxy-ca-cert.cer", "mitmproxy-ca-cert.pem")

# certifi/cacert.pem 相对「进程可执行文件目录」及其父目录的候选位置：
# - 标准安装/venv 的 python.exe：<prefix>/Lib/site-packages/certifi/cacert.pem
# - venv 的 Scripts/python.exe：<venv>/Lib/site-packages/certifi/cacert.pem（由父目录命中）
# - PyInstaller onedir 打包程序：<exe目录>/certifi/cacert.pem、<exe目录>/_internal/certifi/cacert.pem
CERTIFI_RELATIVE_PATHS = (
    ("Lib", "site-packages", "certifi", "cacert.pem"),
    ("lib", "site-packages", "certifi", "cacert.pem"),
    ("certifi", "cacert.pem"),
    ("_internal", "certifi", "cacert.pem"),
)


def resolve_mitmproxy_cert_path(config) -> Path:
    candidates: list[Path] = []

    raw_cert_path = str(getattr(config, "cert_path", "") or "").strip()
    if raw_cert_path:
        cert_path = Path(raw_cert_path).expanduser()
        if cert_path.is_dir():
            candidates.extend(cert_path / name for name in CERT_FILE_NAMES)
        else:
            candidates.append(cert_path)

    config_dir = (
        str(getattr(config, "mitmproxy_config_dir", "") or "").strip()
        or os.path.join(os.path.expanduser("~"), ".mitmproxy")
    )
    config_dir_path = Path(config_dir).expanduser()
    candidates.extend(config_dir_path / name for name in CERT_FILE_NAMES)

    default_dir = Path.home() / ".mitmproxy"
    candidates.extend(default_dir / name for name in CERT_FILE_NAMES)

    seen = set()
    fallback = None
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if fallback is None:
            fallback = candidate
        if candidate.exists():
            return candidate

    return fallback or (default_dir / CERT_FILE_NAMES[0])


def describe_windows_cert_status(config) -> tuple[bool, bool, str, str]:
    cert_path = resolve_mitmproxy_cert_path(config)
    cert_path_text = str(cert_path)

    if not sys.platform.startswith("win"):
        return (
            False,
            False,
            cert_path_text,
            "当前系统不是 Windows，一键导入当前用户根证书功能不可用。",
        )

    if not cert_path.exists():
        return (
            False,
            False,
            cert_path_text,
            f"未找到 mitmproxy CA 证书：{cert_path_text}",
        )

    try:
        result = _run_certutil(["-user", "-store", "Root"])
    except Exception as e:
        return (
            False,
            True,
            cert_path_text,
            f"证书文件已存在，但检查当前用户根证书库失败：{e}",
        )
    if result.returncode != 0:
        detail = _collect_certutil_output(result)
        return (
            False,
            True,
            cert_path_text,
            f"证书文件已存在，但检查当前用户根证书库失败：{detail or 'certutil 返回非 0'}",
        )

    trusted = "mitmproxy" in (result.stdout or "").lower()
    if trusted:
        message = "当前用户已信任 mitmproxy CA，HTTPS 网站可以正常通过浏览器访问。"
    else:
        message = (
            "当前用户尚未信任 mitmproxy CA，浏览器会提示证书不安全，"
            "HTTPS 网站可能无法打开。"
        )

    return trusted, True, cert_path_text, message


def install_mitmproxy_cert_for_current_user(config) -> tuple[bool, str, str]:
    cert_path = resolve_mitmproxy_cert_path(config)
    cert_path_text = str(cert_path)

    if not sys.platform.startswith("win"):
        return False, "当前系统不是 Windows，暂不支持一键导入证书。", cert_path_text

    if not cert_path.exists():
        return False, f"未找到可导入的 mitmproxy CA 证书：{cert_path_text}", cert_path_text

    try:
        result = _run_certutil(["-user", "-addstore", "Root", cert_path_text])
    except Exception as e:
        return False, f"导入 mitmproxy CA 失败：{e}", cert_path_text
    if result.returncode != 0:
        detail = _collect_certutil_output(result)
        return (
            False,
            f"导入 mitmproxy CA 失败：{detail or 'certutil 返回非 0'}",
            cert_path_text,
        )

    return True, f"已导入 mitmproxy CA 到当前用户根证书库：{cert_path_text}", cert_path_text


def _iter_process_executables(process_names: list[str]) -> list[Path]:
    """
    按进程名（不区分大小写）枚举运行中进程的可执行文件路径（去重）。

    :param process_names: 进程名列表，如 ["python.exe"]（local 模式可逗号分隔多个）
    :return: 可执行文件路径列表；psutil 不可用或无匹配时返回空列表
    """
    targets = {name.strip().lower() for name in process_names if name and name.strip()}
    if not targets:
        return []

    try:
        import psutil
    except Exception:
        return []

    result: list[Path] = []
    seen: set[str] = set()
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            name = (proc.info.get("name") or "").strip().lower()
            exe = (proc.info.get("exe") or "").strip()
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        if name not in targets or not exe:
            continue
        key = exe.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(Path(exe))
    return result


def _certifi_candidates_for_executable(exe: Path) -> list[Path]:
    """
    由进程可执行文件推导 certifi/cacert.pem 候选路径。

    :param exe: 进程可执行文件路径
    :return: 候选路径列表（未过滤存在性）
    """
    exe_dir = exe.parent
    candidates: list[Path] = []
    # exe 所在目录与上一级目录都试：覆盖 Scripts/python.exe 与 <prefix>/python.exe 两种布局
    for root in (exe_dir, exe_dir.parent):
        for parts in CERTIFI_RELATIVE_PATHS:
            candidates.append(root.joinpath(*parts))

    # venv 内没有 certifi 时，按 pyvenv.cfg 的 home 回退到基础解释器目录
    pyvenv_cfg = exe_dir.parent / "pyvenv.cfg"
    if pyvenv_cfg.exists():
        try:
            for line in pyvenv_cfg.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.strip().lower().startswith("home") and "=" in line:
                    base_dir = Path(line.split("=", 1)[1].strip())
                    for parts in CERTIFI_RELATIVE_PATHS:
                        candidates.append(base_dir.joinpath(*parts))
                    break
        except Exception:
            pass

    return candidates


def resolve_certifi_paths_for_processes(process_names: list[str]) -> list[Path]:
    """
    定位运行中进程对应的 certifi/cacert.pem。

    :param process_names: 被拦截的进程名列表
    :return: 实际存在的 cacert.pem 路径（去重保序）；找不到返回空列表
    """
    result: list[Path] = []
    seen: set[str] = set()
    for exe in _iter_process_executables(process_names):
        for candidate in _certifi_candidates_for_executable(exe):
            key = str(candidate).lower()
            if key in seen:
                continue
            seen.add(key)
            if candidate.is_file():
                result.append(candidate)
    return result


def append_mitmproxy_cert_to_certifi(
    cert_path: Path,
    targets: list[Path],
) -> tuple[list[str], list[str], list[str]]:
    """
    把 mitmproxy CA 证书幂等追加到 certifi 的 cacert.pem 末尾。

    requests 不读取 Windows 证书库，只信任 certifi 自带的 cacert.pem；
    仅安装到根证书库对 requests 无效，因此需要直接补充该文件。
    以证书内容是否已存在判断，重复点击不会重复写入。

    :param cert_path: mitmproxy CA 证书文件（.cer/.pem 内容相同，均为 PEM）
    :param targets: 待追加的 cacert.pem 路径列表
    :return: (已追加, 已存在, 失败) 三个路径文本列表
    """
    appended: list[str] = []
    already: list[str] = []
    failed: list[str] = []

    try:
        cert_content = Path(cert_path).read_text(encoding="utf-8", errors="ignore").strip()
    except Exception as e:
        return [], [], [f"{cert_path}（读取失败: {e}）"]
    if not cert_content:
        return [], [], [f"{cert_path}（内容为空）"]

    for target in targets:
        try:
            old_content = target.read_text(encoding="utf-8", errors="ignore")
            if cert_content in old_content:
                already.append(str(target))
                continue
            with target.open("a", encoding="utf-8") as f:
                if old_content and not old_content.endswith("\n"):
                    f.write("\n")
                f.write(f"\n# mitmproxy CA (QTRClient 自动追加)\n{cert_content}\n")
            appended.append(str(target))
        except Exception as e:
            failed.append(f"{target}（{e}）")

    return appended, already, failed


def is_mitmproxy_cert_trusted_for_local_machine() -> bool:
    """
    检查「本地计算机」根证书库是否已信任 mitmproxy CA。

    读取机器级证书库不需要管理员权限，用于避免每次点击按钮都弹 UAC。
    """
    if not sys.platform.startswith("win"):
        return False
    try:
        result = _run_certutil(["-store", "Root"])
    except Exception:
        return False
    if result.returncode != 0:
        return False
    return "mitmproxy" in (result.stdout or "").lower()


def install_mitmproxy_cert_for_local_machine(
    config,
    timeout: float = 120.0,
) -> tuple[bool, str, str]:
    """
    将 mitmproxy CA 导入「本地计算机」根证书库（需管理员，会弹 UAC）。

    Python 3.6 的 ssl.create_default_context() 只加载本地计算机证书库，
    不读当前用户库，因此 aiohttp 等使用默认 SSL 上下文的程序必须依赖
    机器级导入。这里通过 ShellExecuteExW + runas 提权运行 certutil，
    用户拒绝 UAC 时返回失败并说明。

    :param config: mitmproxy 配置（用于解析证书路径）
    :param timeout: 等待提权进程完成的最长秒数
    :return: (是否成功, 说明, 证书路径)
    """
    cert_path = resolve_mitmproxy_cert_path(config)
    cert_path_text = str(cert_path)

    if not sys.platform.startswith("win"):
        return False, "当前系统不是 Windows，暂不支持机器级导入。", cert_path_text
    if not cert_path.exists():
        return False, f"未找到可导入的 mitmproxy CA 证书：{cert_path_text}", cert_path_text

    try:
        import ctypes
        from ctypes import wintypes

        class SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", ctypes.c_ulong),
                ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR),
                ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int),
                ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p),
                ("lpClass", wintypes.LPCWSTR),
                ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD),
                ("hIcon", wintypes.HANDLE),
                ("hProcess", wintypes.HANDLE),
            ]

        SEE_MASK_NOCLOSEPROCESS = 0x00000040
        SW_HIDE = 0
        WAIT_TIMEOUT = 0x00000102
        ERROR_CANCELLED = 1223

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
        shell32.ShellExecuteExW.restype = wintypes.BOOL
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        sei = SHELLEXECUTEINFOW()
        sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
        sei.fMask = SEE_MASK_NOCLOSEPROCESS
        sei.lpVerb = "runas"
        sei.lpFile = "certutil.exe"
        sei.lpParameters = f'-addstore Root "{cert_path_text}"'
        sei.nShow = SW_HIDE

        if not shell32.ShellExecuteExW(ctypes.byref(sei)):
            err = ctypes.get_last_error()
            if err == ERROR_CANCELLED:
                return False, "已取消管理员授权，未导入本地计算机证书库", cert_path_text
            return False, f"提权导入失败（错误码 {err}）", cert_path_text

        h_process = sei.hProcess
        if not h_process:
            return False, "提权进程未返回句柄", cert_path_text

        try:
            wait_result = kernel32.WaitForSingleObject(h_process, int(timeout * 1000))
            if wait_result == WAIT_TIMEOUT:
                return False, "等待证书导入超时", cert_path_text
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(h_process, ctypes.byref(exit_code)):
                return False, "无法获取证书导入进程退出码", cert_path_text
        finally:
            kernel32.CloseHandle(h_process)

        if exit_code.value != 0:
            return (
                False,
                f"导入本地计算机证书库失败（certutil 退出码 {exit_code.value}）",
                cert_path_text,
            )
        return True, "已导入本地计算机根证书库", cert_path_text
    except Exception as e:
        return False, f"导入本地计算机证书库失败：{e}", cert_path_text


def _run_certutil(arguments: list[str]):
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        ["certutil", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
        timeout=20,
        creationflags=creationflags,
    )


def _collect_certutil_output(result) -> str:
    for value in ((result.stderr or "").strip(), (result.stdout or "").strip()):
        if value:
            return value.splitlines()[-1].strip()
    return ""
