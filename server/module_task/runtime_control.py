from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import quote

from redis import Redis

from config.env import RedisConfig

TASK_STOP_PREFIX = "celery:task:stop"
RUN_STOP_PREFIX = "hrm:run:stop"
RUN_STOP_TTL_SECONDS = 600


class TaskStopRequestedError(RuntimeError):
    """
    任务停止请求异常，用于在任务执行链路中统一中断。
    """


def build_redis_url(database: int) -> str:
    """
    构建 Redis 连接地址。

    :param database: Redis 数据库编号。
    :return: Redis URL。
    """
    username = (RedisConfig.redis_username or "").strip()
    password = (RedisConfig.redis_password or "").strip()
    auth = ""
    if username and password:
        auth = f"{quote(username)}:{quote(password)}@"
    elif password:
        auth = f":{quote(password)}@"
    elif username:
        auth = f"{quote(username)}@"
    return f"redis://{auth}{RedisConfig.redis_host}:{RedisConfig.redis_port}/{database}"


def build_runtime_client() -> Redis:
    """
    创建运行态 Redis 客户端。

    :return: Redis 客户端。
    """
    return Redis.from_url(build_redis_url(RedisConfig.redis_celery_database), decode_responses=True)


# 模块级单例客户端（进程内共享）：redis-py 客户端线程安全且内置连接池，所有命令
# 都以 task_id 隔离键名，多个任务/用例并发共用一个客户端不存在串数据问题。
# 收益：is_task_stop_requested 每条用例调用 2 次，大任务下避免数千次 TCP 连接建立/销毁。
_RUNTIME_CLIENT: Redis | None = None


def get_runtime_client() -> Redis:
    """
    获取运行态 Redis 单例客户端（进程内首次调用创建，之后复用）。

    :return: Redis 客户端。
    """
    global _RUNTIME_CLIENT
    if _RUNTIME_CLIENT is None:
        _RUNTIME_CLIENT = build_runtime_client()
    return _RUNTIME_CLIENT


def build_task_stop_key(task_id: int) -> str:
    """
    构建任务停止请求键。

    :param task_id: 任务ID。
    :return: Redis 键名。
    """
    return f"{TASK_STOP_PREFIX}:{task_id}"


def is_task_stop_requested(task_id: int) -> bool:
    """
    判断指定任务是否已收到停止请求。

    :param task_id: 任务ID。
    :return: 是否已请求停止。
    """
    if not task_id:
        return False
    try:
        return bool(get_runtime_client().get(build_task_stop_key(task_id)))
    except Exception:
        return False


def clear_task_runtime_state(task_id: int) -> None:
    """
    清理任务停止标记。

    :param task_id: 任务ID。
    :return: 无。
    """
    if not task_id:
        return
    try:
        get_runtime_client().delete(build_task_stop_key(task_id))
    except Exception:
        pass


def build_run_stop_key(report_id: int) -> str:
    """
    构建手动执行停止请求键（以报告ID为粒度）。

    :param report_id: 测试报告ID。
    :return: Redis 键名。
    """
    return f"{RUN_STOP_PREFIX}:{report_id}"


def request_run_stop(report_id: int, operator: str = "") -> bool:
    """
    写入手动执行停止请求标记。

    说明：手动执行链路不在 Celery 任务体系中（无 task_id），以报告ID为唯一运行标识；
    执行循环按用例粒度轮询该标记，命中即中断。标记带 TTL 兜底，避免残留键影响
    同 report_id 的后续复用（报告ID为雪花ID实际不会复用，TTL 仅作安全兜底）。

    :param report_id: 测试报告ID。
    :param operator: 操作人（仅记录在标记载荷中便于排查）。
    :return: 是否写入成功。
    """
    if not report_id:
        return False
    try:
        get_runtime_client().set(
            build_run_stop_key(report_id),
            json.dumps(
                {
                    "report_id": report_id,
                    "operator": operator or "",
                    "requested_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
            ),
            ex=RUN_STOP_TTL_SECONDS,
        )
        return True
    except Exception:
        return False


def is_run_stop_requested(report_id: int) -> bool:
    """
    判断指定报告的手动执行是否已收到停止请求。

    :param report_id: 测试报告ID。
    :return: 是否已请求停止。
    """
    if not report_id:
        return False
    try:
        return bool(get_runtime_client().get(build_run_stop_key(report_id)))
    except Exception:
        return False


def clear_run_stop(report_id: int) -> None:
    """
    清理手动执行停止标记。

    :param report_id: 测试报告ID。
    :return: 无。
    """
    if not report_id:
        return
    try:
        get_runtime_client().delete(build_run_stop_key(report_id))
    except Exception:
        pass
