import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

from loguru import logger

from context.request_context import request_id_var

log_formate = "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>[{extra[request_id]}] {message}</level>"

max_file_size = 1024 * 1024 * 1024
log_dir = os.path.join(os.getcwd(), 'logs')
if not os.path.exists(log_dir):
    os.mkdir(log_dir)
env_debug = os.environ.get("QTRDEBUG", "false").lower() == "true"
log_to_console = os.environ.get("LOG_TO_CONSOLE", "false").lower() == "true"
level_name = "DEBUG" if env_debug else "INFO"
use_enqueue = os.name != "nt"

# 进程角色标识：supervisord 各 program 已注入 QTR_METRICS_ROLE（api/celery_beat/celery_worker），
# 日志文件名带角色后缀，避免多进程写同一文件导致 rotation 改名互相覆盖；
# 本地开发（直接 uv run python app.py）无该变量，回退 api。
LOG_ROLE = os.environ.get("QTR_METRICS_ROLE", "api").strip() or "api"

# 单文件大小上限：达到即轮转（与旧实现 rotation="500 MB" 一致）
ROTATE_SIZE_BYTES = 500 * 1024 * 1024

# 存储 sink ID 用于动态修改日志级别
_main_sink_id = None
_error_sink_id = None
_console_sink_id = None
_mock_sink_id = None
_current_level = level_name


def build_log_sink_path(name: str = "app") -> str:
    """
    构建 loguru sink 路径模板。

    使用 {time:YYYY-MM-DD} 占位模板而非启动时求值的固定路径：loguru 在每次
    rotation 触发时重新渲染模板，轮转后的新文件自动落入当前日期目录，
    解决旧实现"日期目录固化为进程启动日"导致的单文件跨天累积问题。

    :param name: 日志文件基础名（app/error/mock 等），文件名带进程角色后缀。
    :return: 日志文件路径模板字符串，形如 logs/{time:YYYY-MM-DD}/app-api.log。
    """
    return os.path.join(log_dir, "{time:YYYY-MM-DD}", f"{name}-{LOG_ROLE}.log")


def _render_sink_path(template: str, moment: datetime) -> str:
    """
    按给定时间渲染 sink 路径模板中的 {time:YYYY-MM-DD} 段。

    与 loguru 内部渲染口径保持一致（轮转时以触发消息的 record time 渲染新文件名），
    仅替换本模板用到的固定格式段，避免引入 loguru 私有渲染接口。

    :param template: 含 {time:YYYY-MM-DD} 的路径模板。
    :param moment: 用于渲染日期的时间点。
    :return: 渲染后的真实路径。
    """
    return template.replace("{time:YYYY-MM-DD}", moment.strftime("%Y-%m-%d"))


def _make_size_or_day_rotation(path_template: str):
    """
    构造"大小或跨天任一满足即轮转"的自定义 rotation 回调（按 sink 闭包隔离状态）。

    loguru 0.7.2 在每次写入前以 rotation_function(message, file) 调用回调（file 为
    loguru 当前打开的日志文件路径对象），返回 True 时：先把当前文件按时间戳改名
    归档，再用触发消息的 record time 重新渲染路径模板并打开新文件。回调内部维护
    "当前正在写入的文件路径"状态：file_obj 可用时以其为准（最可靠），仅在轮转后
    自行预渲染下一个文件路径（loguru 不向回调暴露改名后的新路径，需自行推算）。

    轮转判据：
    - 大小触发：当前文件实际大小达到 ROTATE_SIZE_BYTES；
    - 跨天触发：当前文件所在日期目录名与本条日志时间（record time）日期不一致，
      即日期已翻天后第一条日志触发切换目录。

    enqueue=True（Linux）时写入在队列消费线程内串行执行，状态天然无竞争；
    Windows（enqueue=False）下多线程并发写时用锁保护状态，避免路径状态错乱。

    :param path_template: 该 sink 的路径模板（build_log_sink_path 产物）。
    :return: rotation 回调函数，签名为 (message, file) -> bool。
    """
    lock = threading.Lock()
    # 初始值 = sink 创建时按当前时间渲染的路径（与 loguru 首次打开行为一致）
    state = {"current_file": _render_sink_path(path_template, datetime.now())}

    def _should_rotate(message, file_obj=None) -> bool:
        record_time = message.record["time"]
        with lock:
            # loguru 实际打开的文件路径可用时以其为准并同步到状态
            if file_obj is not None:
                state["current_file"] = str(file_obj)
            current_file = state["current_file"]
            should_rotate = False
            try:
                path = Path(current_file)
                if path.exists() and path.stat().st_size >= ROTATE_SIZE_BYTES:
                    should_rotate = True
                elif path.parent.name != record_time.strftime("%Y-%m-%d"):
                    should_rotate = True
            except OSError:
                # 文件系统状态不可读时保守起见不轮转，避免误切导致写入中断
                should_rotate = False
            if should_rotate:
                # 预渲染下一个文件路径：loguru 将以本条消息时间渲染模板并打开新文件
                state["current_file"] = _render_sink_path(path_template, record_time)
            return should_rotate

    return _should_rotate


def get_log_path(name="app"):
    """
    生成即时生效的日志文件路径（调用时求值一次，供非 loguru sink 场景直接写文件使用，
    如内存诊断快照）。注意：该路径不会跨天自动切换，loguru sink 请使用 build_log_sink_path。

    :param name: 日志文件基础名，实际文件名追加进程角色后缀。
    :return: 形如 logs/2026-11-13/app-api.log 的真实路径。
    """
    date = datetime.now().strftime("%Y-%m-%d")
    day_dir = os.path.join(log_dir, date)

    os.makedirs(day_dir, exist_ok=True)

    return os.path.join(day_dir, f"{name}-{LOG_ROLE}.log")

def inject_context(record):
    record["extra"]["request_id"] = request_id_var.get()
    return record

logger.remove()
logger.configure(patcher=inject_context)

if log_to_console:
    _console_sink_id = logger.add(sys.stderr, format=log_formate)

# 主/错误/mock 三个 sink 统一走 {time} 模板路径 + 自定义 rotation（大小或跨天任一满足即轮转）。
# 多进程（api/celery_beat/celery_worker）文件名各带角色后缀，互不竞争。
_main_sink_id = logger.add(
    build_log_sink_path(),
    format=log_formate,
    level=level_name,
    rotation=_make_size_or_day_rotation(build_log_sink_path()),
    diagnose=False,
    backtrace=False,
    encoding="utf-8",
    retention="7 days",
    enqueue=use_enqueue,
    filter=lambda record: record["extra"].get("name", "") != "mock_request",
)
_error_sink_id = logger.add(
    build_log_sink_path(name="error"),
    format=log_formate,
    level=level_name,
    rotation=_make_size_or_day_rotation(build_log_sink_path(name="error")),
    diagnose=False,
    backtrace=False,
    encoding="utf-8",
    retention="30 days",
    enqueue=use_enqueue,
    filter=lambda record: record["level"].no >= logging.ERROR,
)


logger_mock = logger.bind(name="mock_request")
_mock_sink_id = logger_mock.add(
    build_log_sink_path(name="mock"),
    format=log_formate,
    level=level_name,
    rotation=_make_size_or_day_rotation(build_log_sink_path(name="mock")),
    diagnose=False,
    backtrace=False,
    encoding="utf-8",
    retention="7 days",
    enqueue=use_enqueue,
    filter=lambda record: record["extra"].get("name", "") == "mock_request",
)


def set_log_level(level: str):
    """
    动态修改 loguru 日志级别，支持运行时在 DEBUG/INFO/WARNING/ERROR/CRITICAL 之间切换。
    主要用于生产环境排查问题时临时开启 DEBUG 日志。
    """
    global _current_level, _main_sink_id, _error_sink_id, _console_sink_id, _mock_sink_id

    level = level.upper()
    if level == _current_level:
        return

    _current_level = level

    # --- 重建主日志 sink ---
    if _main_sink_id is not None:
        logger.remove(_main_sink_id)
    _main_sink_id = logger.add(
        build_log_sink_path(),
        format=log_formate,
        level=level,
        rotation=_make_size_or_day_rotation(build_log_sink_path()),
        diagnose=False,
        backtrace=False,
        encoding="utf-8",
        retention="7 days",
        enqueue=use_enqueue,
        filter=lambda record: record["extra"].get("name", "") != "mock_request",
    )

    # --- 重建错误日志 sink ---
    if _error_sink_id is not None:
        logger.remove(_error_sink_id)
    _error_sink_id = logger.add(
        build_log_sink_path(name="error"),
        format=log_formate,
        level=level,
        rotation=_make_size_or_day_rotation(build_log_sink_path(name="error")),
        diagnose=False,
        backtrace=False,
        encoding="utf-8",
        retention="30 days",
        enqueue=use_enqueue,
        filter=lambda record: record["level"].no >= logging.ERROR,
    )

    # --- 重建 mock 日志 sink ---
    if _mock_sink_id is not None:
        logger_mock.remove(_mock_sink_id)
    _mock_sink_id = logger_mock.add(
        build_log_sink_path(name="mock"),
        format=log_formate,
        level=level,
        rotation=_make_size_or_day_rotation(build_log_sink_path(name="mock")),
        diagnose=False,
        backtrace=False,
        encoding="utf-8",
        retention="7 days",
        enqueue=use_enqueue,
        filter=lambda record: record["extra"].get("name", "") == "mock_request",
    )

    # --- 同步更新标准 logging 根级别 + InterceptHandler 重定向 ---
    log_level_num = getattr(logging, level, logging.INFO)
    logging.root.setLevel(log_level_num)

    logger.info(f"日志级别已动态切换为: {level}")


def get_loguru_level() -> str:
    """获取当前 loguru 日志级别"""
    return _current_level


# 拦截标准 logging 日志，交给 loguru
class InterceptHandler(logging.Handler):
    def emit(self, record):
        logger_opt = logger.opt(depth=6, exception=record.exc_info).bind(name=record.name,request_id=request_id_var.get())
        logger_opt.log(record.levelname, record.getMessage())

logging.basicConfig(handlers=[InterceptHandler()], level=logging.DEBUG if env_debug else logging.INFO, force=True)
logging.captureWarnings(True)  # 捕获 warnings
# warnings.simplefilter("default")  # 或 "ignore" / "always"
# uvicorn_logger = logging.getLogger("uvicorn")
# uvicorn_logger.handlers = [InterceptHandler()]
# uvicorn_logger.propagate = False
# logging.getLogger("uvicorn.access").handlers = [InterceptHandler()]
# logging.getLogger("uvicorn.error").handlers = [InterceptHandler(level=logging.ERROR)]
# print(logging.getLogger("fastapi").handlers)
# logging.getLogger("fastapi").handlers = [InterceptHandler()]
