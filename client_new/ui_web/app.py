import os
from pathlib import Path

from loguru import logger

def get_static_dir() -> Path:
    """
    前端静态资源目录：源码运行时在包内 static/；打包（PyInstaller）时
    兼容 _MEIPASS 解压目录下的 ui_web_static。
    """
    import sys

    frozen_static = getattr(sys, "_MEIPASS", None)
    if frozen_static:
        candidate = Path(frozen_static) / "ui_web_static"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent / "static"


def run_app() -> int:
    """
    装配并运行 pywebview 窗口（阻塞直到窗口关闭）。

    启动内容：
    - 单实例判定（重复启动时激活旧窗口并退出）；
    - Bridge js_api（前端 window.pywebview.api.*）；
    - EventBus 绑定窗口用于事件推送；
    - 关闭时执行 Bridge.shutdown 清理后台任务（mitm helper、Agent 连接等）。

    :return: 进程退出码
    """
    import webview

    from ui_web.api.bridge import Bridge
    from ui_web.event_bus import event_bus
    from ui_web.utils.single_instance import SingleInstanceManager

    single_instance = SingleInstanceManager()
    if not single_instance.acquire():
        return 0

    static_dir = get_static_dir()
    entry = static_dir / "index.html"
    if not entry.exists():
        logger.error(f"前端入口不存在: {entry}")
        return 1

    # 渲染环境探测：WebView2 Runtime 缺失时 pywebview 会静默降级 IE 内核导致整页
    # 空白且无报错（见 ui_web/utils/render_env.py 模块注释），启动前主动探测并落日志
    from ui_web.utils.render_env import confirm_continue_without_webview2, log_render_environment

    env_info = log_render_environment()
    if not env_info["available"]:
        # 用户选择"仍然继续"则保持降级行为（页面空白但至少窗口能开）；
        # 选择"退出"直接返回，不进入窗口创建
        if not confirm_continue_without_webview2(env_info):
            logger.info("用户选择退出：未安装 WebView2 Runtime，终止启动")
            return 1

    bridge_holder = {"window": None, "bridge": None}

    def window_holder():
        return bridge_holder["window"]

    bridge = Bridge(window_holder)
    bridge_holder["bridge"] = bridge

    # 启动自动连接：auto_connect 开启时在窗口创建前后台发起 Agent 连接
    # （连接准备为后台线程，不阻塞窗口）；关闭/未配服务器只记日志跳过。
    try:
        import threading

        threading.Thread(
            target=bridge.agent.try_auto_connect_on_startup, name="agent-auto-connect", daemon=True
        ).start()
    except Exception as e:
        logger.warning(f"启动自动连接调度失败（不影响主功能）: {e}")

    # 开机自启路径自愈：用户挪动安装目录后 Run 键残留旧路径会导致开机启动失败，
    # 启动时比对重写（仅打包态生效，失败只记日志不影响主功能）
    try:
        from utils.auto_start import repair_auto_start_path_if_needed

        repair_auto_start_path_if_needed()
    except Exception as e:
        logger.warning(f"开机自启路径自愈调度失败（不影响主功能）: {e}")

    window = webview.create_window(
        "QTRClient",
        str(entry),
        js_api=bridge,
        width=1280,
        height=860,
        min_size=(1000, 640),
    )
    bridge_holder["window"] = window
    event_bus.bind(window)

    def _on_closed():
        logger.info("主窗口已关闭，执行清理")
        bridge.shutdown()
        event_bus.unbind()
        single_instance.release()

    window.events.closed += _on_closed

    # HTTP server 必须开启：ES module 脚本在 file:// 协议下会被 WebView 拦截，
    # 通过内置 HTTP 服务托管静态资源才能正常加载前端模块。
    debug = os.environ.get("QTRCLIENT_WEBVIEW_DEBUG") == "1"
    logger.info("启动 pywebview 主窗口")
    # 窗口创建阶段（start 内部）pywebview 才实际选择渲染引擎；此处无法提前读到
    # 最终值，但降级事实（无 WebView2）已在启动前探测落日志，标准 logging 拦接
    # 会把 pywebview 的 DEBUG 级引擎选择日志送入 loguru（INFO 级文件 sink 会过滤
    # DEBUG），故窗口关闭后由 log_gui_renderer 显式补一行 INFO 引擎结果。
    try:
        webview.start(debug=debug, http_server=True)
        # start 正常返回（窗口关闭）后记录最终使用的渲染引擎，固化排障依据
        from ui_web.utils.render_env import log_gui_renderer

        log_gui_renderer()
    except Exception as e:
        logger.exception(f"pywebview 运行异常: {e}")
        bridge.shutdown()
        return 1
    return 0
