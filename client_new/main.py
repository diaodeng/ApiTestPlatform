import faulthandler
import os
import sys
import threading
from datetime import datetime
from multiprocessing import freeze_support

_FAULT_LOG_FILE = None


def _install_global_exception_handlers():
    from utils.logger import logger

    def _log_uncaught_exception(prefix, exc_type, exc_value, exc_traceback):
        if exc_type is None:
            return
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        if exc_value is None:
            exc_value = exc_type(prefix)
        logger.opt(exception=(exc_type, exc_value, exc_traceback)).critical(prefix)

    def _sys_excepthook(exc_type, exc_value, exc_traceback):
        _log_uncaught_exception("主线程未捕获异常", exc_type, exc_value, exc_traceback)

    def _thread_excepthook(args):
        thread_name = getattr(getattr(args, "thread", None), "name", "") or "unknown"
        _log_uncaught_exception(
            f"线程未捕获异常[{thread_name}]",
            getattr(args, "exc_type", None),
            getattr(args, "exc_value", None),
            getattr(args, "exc_traceback", None),
        )

    def _unraisablehook(unraisable):
        exc_value = getattr(unraisable, "exc_value", None)
        message = getattr(unraisable, "err_msg", None) or "存在未处理的不可抛出异常"
        obj = getattr(unraisable, "object", None)
        if obj is not None:
            message = f"{message}: {obj!r}"
        logger.opt(exception=exc_value).error(message)

    sys.excepthook = _sys_excepthook
    if hasattr(threading, "excepthook"):
        threading.excepthook = _thread_excepthook
    if hasattr(sys, "unraisablehook"):
        sys.unraisablehook = _unraisablehook

    global _FAULT_LOG_FILE
    try:
        # faulthandler 日志同样锚定应用根目录，避免 cwd 漂移时写错位置
        from utils.common import get_client_root_dir

        fault_log_dir = get_client_root_dir() / "logs"
        os.makedirs(fault_log_dir, exist_ok=True)
        _FAULT_LOG_FILE = open(
            os.path.join(fault_log_dir, "fatal_error.log"),
            "a",
            encoding="utf-8",
            buffering=1,
        )
        _FAULT_LOG_FILE.write(
            f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] faulthandler enabled\n"
        )
        faulthandler.enable(file=_FAULT_LOG_FILE, all_threads=True)
    except Exception as e:
        logger.warning(f"启用 faulthandler 失败: {e}")


def _handle_agent_auto_connect_arg(argv: list[str]) -> bool:
    """
    处理 --agent-auto-connect 命令行参数（终端远程运维入口）。

    使用场景：无人值守远程机只能通过远程终端执行命令，无法操作图形界面，
    用本参数直接改写 agent_config.json 的 auto_connect 开关后退出，
    下次应用启动时即按开关决定是否自动连接服务器。示例：

        QTRClientNew.exe --agent-auto-connect on    # 开启启动自动连接
        QTRClientNew.exe --agent-auto-connect off   # 关闭启动自动连接
        QTRClientNew.exe --agent-auto-connect       # 查看当前开关状态

    实现过程：只读写配置文件、不加载 UI 与业务模块，执行完立即退出；
    其余命令行参数（--mitm-helper 等）不受影响。

    :param argv: 命令行参数列表
    :return: True 表示参数已被消费（调用方应直接退出进程），False 继续正常启动
    """
    if "--agent-auto-connect" not in argv:
        return False

    # 日志先于业务模块启用：开关写入结果要落到 logs/ 供远程终端回查
    from utils.logger import logger

    index = argv.index("--agent-auto-connect")
    value = argv[index + 1].strip().lower() if index + 1 < len(argv) else ""

    try:
        from server.config import AgentConfig

        config = AgentConfig.read_config()
        if value in {"on", "1", "true"}:
            config.auto_connect = True
            AgentConfig.save_config(config)
            logger.info(f"--agent-auto-connect on：启动自动连接已开启，服务器: {config.current_server or '(未选择)'}")
        elif value in {"off", "0", "false"}:
            config.auto_connect = False
            AgentConfig.save_config(config)
            logger.info("--agent-auto-connect off：启动自动连接已关闭")
        else:
            logger.info(
                f"当前启动自动连接状态: {'on' if config.auto_connect else 'off'}"
                f"（用法: --agent-auto-connect on|off，不带参数为查看）"
            )
    except Exception as e:
        logger.error(f"处理 --agent-auto-connect 失败: {e}")
        print(f"处理 --agent-auto-connect 失败: {e}", file=sys.stderr)
    return True


if __name__ == "__main__":
    if "--ticket-diag-mcp" in sys.argv:
        # 工单诊断 MCP Server 子进程（codex 按 config.toml 拉起，stdio 通道）：
        # stdout 专用于 JSON-RPC，日志一律走 stderr
        import os

        os.environ.setdefault("PYTHONUNBUFFERED", "1")
        from services.ticket_diag_mcp.server import main as ticket_diag_mcp_main

        ticket_diag_mcp_main()
        sys.exit(0)

    if "--mitm-helper" in sys.argv:
        # helper 子进程同样需要先激活插件目录（mitmproxy 已拆为 proxy 插件）；
        # 打包态下插件根目录按 exe 所在目录解析，不受 cwd 影响
        try:
            from plugins.manager import plugin_manager

            plugin_manager.activate_installed()
        except Exception:
            pass
        from services.mitmproxy_service.helper_process import main as mitm_helper_main

        mitm_helper_main()
        sys.exit(0)

    # --agent-auto-connect 仅改写配置后退出，不进入 UI 启动流程
    if _handle_agent_auto_connect_arg(sys.argv):
        sys.exit(0)

    from utils.logger import logger

    logger.info("应用开始启动（pywebview 界面）")
    freeze_support()
    # 在导入任何业务模块之前激活已安装插件目录，
    # 使 desktop_test_service / playwright 的守卫导入能命中插件包；
    # 激活失败只记录日志，不阻塞主功能启动。
    try:
        from plugins.manager import plugin_manager

        plugin_manager.activate_installed()
    except Exception as e:
        logger.warning(f"插件激活失败（不影响主功能）: {e}")
    _install_global_exception_handlers()
    if sys.platform.startswith("win"):
        try:
            import ctypes

            # 任务栏分组用 AppUserModelID，保持与旧版一致
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "api-test-platform.client.qtrclient"
            )
        except Exception:
            pass

    from ui_web.app import run_app

    exit_code = run_app()
    logger.info(f"应用退出 exit_code={exit_code}")
    sys.exit(exit_code)
