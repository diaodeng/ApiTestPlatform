import os
import subprocess
import threading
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
    客户端界面启动总入口（渲染模式决策链）。

    决策顺序（零外部依赖，全部基于标准库探测）：
    1. WebView2 Runtime 可用 → pywebview 正常路径（js_api + evaluate_js 事件）；
    2. WebView2 缺失但本机有 Edge 浏览器 → 浏览器回退模式：
       本地 HTTP 服务托管前端 + `msedge --app` 打开独立窗口（观感接近 pywebview 窗口）；
    3. Edge 也没有 → 浏览器回退模式 + 系统默认浏览器打开页面。

    共享启动内容：单实例判定、前端入口校验、开机自启路径自愈。

    :return: 进程退出码
    """
    from ui_web.utils.single_instance import SingleInstanceManager

    single_instance = SingleInstanceManager()
    if not single_instance.acquire():
        return 0

    static_dir = get_static_dir()
    entry = static_dir / "index.html"
    if not entry.exists():
        logger.error(f"前端入口不存在: {entry}")
        single_instance.release()
        return 1

    # 开机自启路径自愈：用户挪动安装目录后 Run 键残留旧路径会导致开机启动失败，
    # 启动时比对重写（仅打包态生效，失败只记日志不影响主功能）。两种渲染模式共用。
    try:
        from utils.auto_start import repair_auto_start_path_if_needed

        repair_auto_start_path_if_needed()
    except Exception as e:
        logger.warning(f"开机自启路径自愈调度失败（不影响主功能）: {e}")

    # 渲染环境探测：WebView2 Runtime 缺失时 pywebview 会静默降级 IE 内核导致整页
    # 空白且无报错（见 ui_web/utils/render_env.py 模块注释），启动前主动探测并落日志
    from ui_web.utils.render_env import log_render_environment

    env_info = log_render_environment()
    if env_info["available"]:
        return _run_pywebview_app(static_dir, single_instance)
    return _run_fallback_app(static_dir, single_instance, env_info)


def _start_auto_connect(bridge) -> None:
    """
    启动自动连接线程：auto_connect 开启时后台发起 Agent 连接（两种渲染模式共用）。
    连接准备为后台线程，不阻塞界面；关闭/未配服务器只记日志跳过。
    """
    try:
        threading.Thread(
            target=bridge.agent.try_auto_connect_on_startup, name="agent-auto-connect", daemon=True
        ).start()
    except Exception as e:
        logger.warning(f"启动自动连接调度失败（不影响主功能）: {e}")


def _run_pywebview_app(static_dir: Path, single_instance) -> int:
    """
    pywebview 正常渲染路径（WebView2 可用时）。

    启动内容：
    - Bridge js_api（前端 window.pywebview.api.*）；
    - EventBus 绑定窗口用于事件推送（evaluate_js）；
    - 关闭时执行 Bridge.shutdown 清理后台任务（mitm helper、Agent 连接等）。
    """
    import webview

    from ui_web.api.bridge import Bridge
    from ui_web.event_bus import event_bus

    bridge_holder = {"window": None, "bridge": None}

    def window_holder():
        return bridge_holder["window"]

    bridge = Bridge(window_holder)
    bridge_holder["bridge"] = bridge

    _start_auto_connect(bridge)

    window = webview.create_window(
        "QTRClient",
        str(static_dir / "index.html"),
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


def _run_fallback_app(static_dir: Path, single_instance, env_info: dict) -> int:
    """
    浏览器回退渲染路径（WebView2 缺失时，零新依赖）。

    实现：本地 HTTP 服务（ui_web/fallback/server.py）托管前端静态资源并分发
    Bridge 调用与事件，前端经垫片（shim.py）无感替换 js_api 通道；窗口宿主
    优先 `msedge --app`（独立无地址栏窗口，观感接近 pywebview），没有 Edge 则
    打开系统默认浏览器。

    与 pywebview 模式的功能差异（均已有降级约定）：
    - 原生文件选择对话框不可用（choose_file/choose_dir 返回窗口不可用）；
    - 桌面覆盖层（desktop_overlay）不可用（按能力缺失降级）；
    - Bridge 调用与事件推送经 HTTP/SSE，语义与 js_api/evaluate_js 一致。

    退出语义：前端页面全部关闭（SSE 断开超过宽限期）或前端 quit_app 触发
    退出钩子时执行清理并结束进程，等价 pywebview 模式的"关窗退出"。

    :param env_info: render_env.log_render_environment 的探测结果（日志留痕用）
    """
    import webbrowser

    from ui_web.api.bridge import Bridge
    from ui_web.event_bus import event_bus
    from ui_web.fallback.server import FallbackHttpServer
    from ui_web.utils.render_env import detect_edge_browser

    # 覆盖层等 pywebview 专属能力据此判断降级（desktop_overlay._get_runtime 检查）
    os.environ["QTRCLIENT_RENDER_MODE"] = "browser"

    holder = {"bridge": None}
    cleanup_done = threading.Event()

    def _cleanup():
        """统一清理：Bridge 后台任务 → 事件出口 → HTTP 服务 → 单实例锁。"""
        if not cleanup_done.is_set():
            cleanup_done.set()
            bridge = holder["bridge"]
            if bridge is not None:
                bridge.shutdown()
            event_bus.unbind()
            server.shutdown()
            single_instance.release()
            logger.info("回退模式清理完成")

    bridge = Bridge(lambda: None, exit_hook=_cleanup)
    holder["bridge"] = bridge

    server = FallbackHttpServer(static_dir, bridge)
    # 页面全部关闭（SSE 断开超宽限期）即退出应用，等价 pywebview 模式的
    # "关窗退出"语义（Edge 启动器进程会移交后退场，无法用进程句柄监视）
    server.set_lifecycle_callback(_cleanup)
    port = server.start()
    if not port:
        _cleanup()
        return 1
    # 事件出口切换到 SSE（event_bus.push 在无窗口时走此通道）
    event_bus.bind_fallback(server)

    _start_auto_connect(bridge)

    url = server.url
    edge_path = detect_edge_browser()
    if edge_path:
        # 独立 user-data-dir：不污染用户 Edge 主配置，且保证 --app 总是新开窗口
        from utils.common import get_client_root_dir

        profile_dir = get_client_root_dir() / "storage" / "edge_app_profile"
        logger.info(
            f"WebView2 Runtime 不可用（版本={env_info['version'] or '未检出'}），"
            f"回退为 Edge 应用窗口模式: {edge_path}"
        )
        try:
            subprocess.Popen(
                [
                    edge_path,
                    f"--app={url}",
                    f"--user-data-dir={profile_dir}",
                    "--window-size=1280,860",
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
            )
        except Exception as e:
            logger.warning(f"Edge 应用窗口启动失败，改用系统默认浏览器: {e}")
            edge_path = ""
        if edge_path:
            event_bus.push(
                "ui_toast",
                {"level": "info", "message": "本机缺少 WebView2 运行时，当前以 Edge 窗口模式运行"},
            )
            server.serve_forever()
            return 0

    logger.warning(
        f"WebView2 Runtime 与 Edge 浏览器均未检出，回退为系统默认浏览器模式: {url}"
        f"（安装 WebView2 后可获得完整体验: https://developer.microsoft.com/microsoft-edge/webview2/）"
    )
    try:
        webbrowser.open(url)
    except Exception as e:
        logger.error(f"打开系统默认浏览器失败: {e}，请手动访问 {url}")
    event_bus.push(
        "ui_toast",
        {"level": "info", "message": "本机缺少 WebView2 运行时，当前以浏览器模式运行"},
    )
    # 进程存活由 SSE 生命周期监视维持：页面全部关闭（超宽限期）即退出
    server.serve_forever()
    return 0
