from __future__ import annotations

from urllib.parse import quote

from redis import Redis

from config.env import RedisConfig

TASK_STOP_PREFIX = "celery:task:stop"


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
