# 开机自启：读写 HKCU 注册表 Run 键。
# 方案说明：选择注册表 Run 键而非启动文件夹（需 COM/pywin32 生成 .lnk）或
# 任务计划程序（需 schtasks 子进程/COM，复杂度过高）；HKCU 为当前用户级，
# 不需要管理员权限，标准库 winreg 即可完成，键存在与否即开关状态的事实源，
# 不另落配置文件，避免配置与注册表实际状态漂移。
import sys
import winreg
from pathlib import Path

from loguru import logger

from utils.common import is_frozen_client_runtime

# HKCU Run 键路径：当前用户登录后由 explorer 自动执行其中的命令
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# 注册表值名：固定为 QTRClientNew，避免与其它软件的 Run 值撞名
_VALUE_NAME = "QTRClientNew"


def _current_exe_command() -> str:
    """
    构造当前主 exe 的启动命令串（绝对路径，带引号）。

    路径必须套双引号，否则含空格路径（如 Program Files）会被系统截断解析。

    :return: 形如 '"C:\\xxx\\QTRClientNew.exe"' 的命令串
    """
    return f'"{str(Path(sys.executable).resolve())}"'


def _get_run_value() -> str:
    """
    读取当前 Run 值内容。

    :return: 注册表中已写入的命令串；未写入时返回空串
    :raises RuntimeError: 注册表读取失败（非"值不存在"）时
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, _VALUE_NAME)
            return str(value or "")
    except FileNotFoundError:
        return ""
    except OSError as e:
        # 权限被策略限制等场景：读不到不等于未启用，向上抛出让调用方提示用户
        raise RuntimeError(f"读取开机自启注册表值失败: {e}") from e


def get_auto_start_enabled() -> bool:
    """
    查询开机自启是否已启用（以注册表 Run 键中是否存在本应用值为准）。

    :return: True 表示已启用
    :raises RuntimeError: 注册表读取失败（非"值不存在"）时
    """
    return bool(_get_run_value())


def enable_auto_start() -> None:
    """
    启用开机自启：将当前 exe 绝对路径写入 HKCU Run 键。

    仅打包态允许启用；源码态 sys.executable 是 python.exe，写入无意义。

    :raises RuntimeError: 源码态调用或注册表写入失败时
    """
    if not is_frozen_client_runtime():
        raise RuntimeError("源码运行态不支持设置开机自启（打包后才可用）")
    command = _current_exe_command()
    try:
        # CreateKey：键不存在时创建（Run 键正常总存在，这里兜底防策略清理过键）
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, command)
        logger.info(f"开机自启已启用: {command}")
    except OSError as e:
        # 企业策略禁止写 Run 键等场景：必须把具体错误透传，不允许静默假成功
        logger.error(f"写入开机自启注册表值失败: {e}")
        raise RuntimeError(f"启用开机自启失败（可能被终端安全策略拦截）: {e}") from e


def disable_auto_start() -> None:
    """
    停用开机自启：删除 HKCU Run 键中的本应用值。

    值本就不存在时视为已停用，直接返回（幂等）。

    :raises RuntimeError: 注册表删除失败（非"值不存在"）时
    """
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, _VALUE_NAME)
        logger.info("开机自启已停用")
    except FileNotFoundError:
        # 幂等：未启用过/已删除均视为成功
        pass
    except OSError as e:
        logger.error(f"删除开机自启注册表值失败: {e}")
        raise RuntimeError(f"停用开机自启失败: {e}") from e


def repair_auto_start_path_if_needed() -> None:
    """
    自愈：已启用但注册表中的 exe 路径与当前实际路径不一致时，重写为当前路径。

    场景：用户把绿色版目录整体挪动、或更新程序换了安装位置后，Run 键里
    残留旧路径导致开机启动失败。仅在打包态执行；任何失败只记日志，
    不影响应用正常启动。
    """
    if not is_frozen_client_runtime():
        return
    try:
        if not get_auto_start_enabled():
            return
        expected = _current_exe_command()
        actual = _get_run_value()
        if actual and actual != expected:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, expected)
            logger.info(f"开机自启路径已自愈: {actual} -> {expected}")
    except Exception as e:
        logger.warning(f"开机自启路径自愈检查失败（不影响主功能）: {e}")
