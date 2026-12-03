# dpi_scale_util.py
"""Windows per-exe DPI 兼容层工具（POS 缩放支持）。

原理：向注册表 HKCU\\Software\\Microsoft\\Windows NT\\CurrentVersion\\
AppCompatFlags\\Layers 写入以 POS exe 完整路径为值名的兼容标志字符串，
让 Windows 对该 exe 强制按系统 DPI 位图拉伸显示（~HIGHDPIAWARE 的反面：
DPIUNAWARE 让系统把低 DPI 界面放大），无需 POS 程序配合，无需管理员权限。

仅使用 HKCU（当前用户），不动 HKLM；恢复即删除对应值名。
"""
import winreg

from loguru import logger

# 兼容层注册表键（当前用户作用域）
_LAYERS_KEY = r"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
# 强制系统放大模式：POS 程序按 DPIUNAWARE 声明，Windows 位图拉伸放大整个窗口
_SCALE_FLAG = "~ HIGHDPIAWARE DPIUNAWARE"


def apply_dpi_scale(exe_path: str) -> tuple[bool, str]:
    """
    为指定 exe 写入 DPI 缩放兼容标志（系统放大）。

    :param exe_path: POS exe 完整路径（注册表值名，须绝对路径）
    :return: (是否成功, 提示消息)
    """
    normalized = _normalize_path(exe_path)
    if not normalized:
        return False, "POS 路径为空，无法设置缩放"
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _LAYERS_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, normalized, 0, winreg.REG_SZ, _SCALE_FLAG)
        logger.info(f"DPI缩放已写入: {normalized} -> {_SCALE_FLAG}")
        return True, "已设置系统DPI缩放（重启POS后生效）"
    except OSError as e:
        logger.error(f"DPI缩放写入失败: {normalized}, error={e}")
        return False, f"设置缩放失败: {e}"


def restore_dpi_scale(exe_path: str) -> tuple[bool, str]:
    """
    恢复（删除）指定 exe 的 DPI 缩放兼容标志。

    :param exe_path: POS exe 完整路径
    :return: (是否成功, 提示消息)；条目本不存在视为恢复成功
    """
    normalized = _normalize_path(exe_path)
    if not normalized:
        return False, "POS 路径为空，无法恢复缩放"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _LAYERS_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, normalized)
            except FileNotFoundError:
                logger.info(f"DPI缩放恢复: {normalized} 无已写条目，视为成功")
                return True, "未设置过缩放，无需恢复"
        logger.info(f"DPI缩放已恢复（删除注册表条目）: {normalized}")
        return True, "已恢复默认缩放（重启POS后生效）"
    except OSError as e:
        logger.error(f"DPI缩放恢复失败: {normalized}, error={e}")
        return False, f"恢复缩放失败: {e}"


def _normalize_path(exe_path: str) -> str:
    """注册表值名规约：绝对路径、反斜杠、不带引号（与系统兼容层写法一致）。"""
    text = str(exe_path or "").strip().strip('"')
    return text
