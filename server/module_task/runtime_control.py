from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import quote

from redis import Redis

from config.env import RedisConfig

TASK_STOP_PREFIX = "celery:task:stop"
RUN_STOP_PREFIX = "hrm:run:stop"
RUN_STOP_TTL_SECONDS = 600
RUN_STATE_PREFIX = "hrm:run:state"
RUN_STATE_HEARTBEAT_SECONDS = 30
RUN_STATE_TTL_SECONDS = 90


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


def build_run_state_key(report_id: int) -> str:
    """
    构建手动执行运行态心跳键（以报告ID为粒度）。

    :param report_id: 测试报告ID。
    :return: Redis 键名。
    """
    return f"{RUN_STATE_PREFIX}:{report_id}"


def refresh_run_state(report_id: int) -> bool:
    """
    刷新手动执行运行态心跳。

    说明：执行实例每次刷新会重写键值并重置 TTL（90s）。实例死亡后心跳停更，
    键在 TTL 内自然过期——停止接口以"键是否仍存在"判定执行实例存活，
    解决服务重启/崩溃后报告卡 running、点停止无人消费标记的孤儿问题。
    心跳模式与定时任务的 celery:task:state:{task_id}（celery_tasks.py）一致。

    :param report_id: 测试报告ID。
    :return: 是否写入成功。
    """
    if not report_id:
        return False
    try:
        get_runtime_client().set(
            build_run_state_key(report_id),
            json.dumps({"report_id": report_id, "heartbeat_at": datetime.now().isoformat()}, ensure_ascii=False),
            ex=RUN_STATE_TTL_SECONDS,
        )
        return True
    except Exception:
        return False


def is_run_alive(report_id: int) -> bool:
    """
    判断指定报告的手动执行实例是否存活（心跳键未过期即视为存活）。

    :param report_id: 测试报告ID。
    :return: 执行实例是否存活。
    """
    if not report_id:
        return False
    try:
        return bool(get_runtime_client().get(build_run_state_key(report_id)))
    except Exception:
        return False


def filter_alive_run_states(report_ids: list[int]) -> set[int]:
    """
    批量判定报告执行实例存活集合（孤儿报告惰性收敛用）。

    一次 Redis 往返（MGET）判定多个报告，供报告列表查询等批量场景使用，
    避免逐条 GET 的串行开销。Redis 异常时返回空集合（全部视为不存活）——
    调用方须以"创建时间超过心跳 TTL 保护窗"作为孤儿修正前置条件，
    Redis 故障时保护窗会阻止误判刚创建的报告。

    :param report_ids: 报告ID列表。
    :return: 存活（心跳键存在）的 report_id 集合。
    """
    valid_ids = [int(rid) for rid in (report_ids or []) if rid]
    if not valid_ids:
        return set()
    try:
        keys = [build_run_state_key(rid) for rid in valid_ids]
        values = get_runtime_client().mget(keys)
        # strict=True：键与返回值列表长度必须一致（正常恒成立），不一致立即暴露而非静默丢判定
        return {rid for rid, value in zip(valid_ids, values, strict=True) if value}
    except Exception:
        return set()


def clear_run_state(report_id: int) -> None:
    """
    清理手动执行运行态心跳键（执行正常收尾时调用）。

    :param report_id: 测试报告ID。
    :return: 无。
    """
    if not report_id:
        return
    try:
        get_runtime_client().delete(build_run_state_key(report_id))
    except Exception:
        pass
