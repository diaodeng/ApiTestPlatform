"""工单延后后处理投递去重工具。

2026-11-12 排查 INC00002260329 时实锤：同一工单在数秒内被投递两份延后后处理
（两个不同 Celery task_id，非 broker 重发，是 send_task 被调用两次），两个任务各自
完整跑了一遍 AI 分类，多消耗一次 LLM 调用。根因候选为多维表格拉取锁 TTL 不续租
导致的两批次并发（先查后插竞态）。

本工具提供投递层幂等：以 ticket_no + scene + 快照哈希（可选）为键做短 TTL 占坑，
重复投递在 dispatch 前或 Celery 任务入口处直接识别并跳过。Redis 异常按放行处理，
宁可偶发重复执行，不因缓存故障阻塞同步链路。
"""
from typing import Any

from utils.log_util import logger

# 投递去重键前缀与 TTL（秒）：TTL 只需覆盖并发窗口（两次投递通常间隔秒级），
# 不承担长期防重职责——长期防重由后处理内部各自的幂等（翻译哈希/分类哈希/群推送去重）负责。
DISPATCH_DEDUP_KEY_PREFIX = "ticket:sync:dispatch:dedup"
DISPATCH_DEDUP_TTL_SECONDS = 120

# 任务执行标记键前缀与 TTL（秒）：Celery 任务入口用 NX 抢占，同键的第一份任务执行、
# 并发重复任务直接跳过；TTL 较短，先执任务异常终止时后续同步仍可尽快重试。
DISPATCH_EXEC_KEY_PREFIX = "ticket:sync:dispatch:exec"
DISPATCH_EXEC_TTL_SECONDS = 60


def build_dispatch_dedup_key(ticket_no: str, sync_scene: str, snapshot_hash: str | None = None) -> str:
    """
    构建投递去重键。
    :param ticket_no: 工单号。
    :param sync_scene: 同步场景。
    :param snapshot_hash: 快照哈希（可选；bitable_pull 场景传入可区分不同内容变更）。
    :return: 去重键。
    """
    parts = [
        DISPATCH_DEDUP_KEY_PREFIX,
        str(ticket_no or "").strip() or "-",
        str(sync_scene or "").strip() or "-",
    ]
    snapshot_hash = str(snapshot_hash or "").strip()
    if snapshot_hash:
        parts.append(snapshot_hash)
    return ":".join(parts)


def extract_sync_payload_snapshot_hash(sync_payload: dict[str, Any] | None) -> str:
    """
    从同步载荷中提取快照哈希（bitable_pull 场景写入的 bitable_pull.snapshotHash）。
    :param sync_payload: 外部同步入参字典。
    :return: 快照哈希，无则空字符串。
    """
    if not isinstance(sync_payload, dict):
        return ""
    extra_data = sync_payload.get("extraData") or sync_payload.get("extra_data")
    if not isinstance(extra_data, dict):
        return ""
    bitable_meta = extra_data.get("bitable_pull")
    if not isinstance(bitable_meta, dict):
        return ""
    return str(bitable_meta.get("snapshotHash") or "").strip()


def try_acquire_dispatch_dedup(ticket_no: str, sync_scene: str, snapshot_hash: str | None = None) -> bool:
    """
    尝试获取投递去重占坑（Redis SET NX EX）。
    :param ticket_no: 工单号。
    :param sync_scene: 同步场景。
    :param snapshot_hash: 快照哈希（可选）。
    :return: True=首次投递（占坑成功，允许继续）；False=短窗口内重复投递（应跳过）。
    """
    try:
        import redis as sync_redis

        from config.env import RedisConfig

        client = sync_redis.Redis(
            host=RedisConfig.redis_host,
            port=RedisConfig.redis_port,
            username=RedisConfig.redis_username or None,
            password=RedisConfig.redis_password or None,
            db=RedisConfig.redis_database,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        try:
            key = build_dispatch_dedup_key(ticket_no, sync_scene, snapshot_hash)
            acquired = client.set(key, "1", nx=True, ex=DISPATCH_DEDUP_TTL_SECONDS)
            return bool(acquired)
        finally:
            client.close()
    except Exception as exc:
        # 缓存异常按放行处理：宁可偶发重复执行（下游各环节均有幂等兜底），不阻塞同步链路。
        logger.warning(
            f"外部工单延后后处理投递去重占坑异常，按放行处理: "
            f"ticket_no={ticket_no or '-'}, sync_scene={sync_scene or '-'}, error={exc}"
        )
        return True


def check_dispatch_dedup_duplicate(ticket_no: str, sync_scene: str, snapshot_hash: str | None = None) -> bool:
    """
    只读检查投递去重键是否已存在（不写入）。
    :param ticket_no: 工单号。
    :param sync_scene: 同步场景。
    :param snapshot_hash: 快照哈希（可选）。
    :return: True=短窗口内重复投递。
    """
    try:
        import redis as sync_redis

        from config.env import RedisConfig

        client = sync_redis.Redis(
            host=RedisConfig.redis_host,
            port=RedisConfig.redis_port,
            username=RedisConfig.redis_username or None,
            password=RedisConfig.redis_password or None,
            db=RedisConfig.redis_database,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        try:
            key = build_dispatch_dedup_key(ticket_no, sync_scene, snapshot_hash)
            return bool(client.exists(key))
        finally:
            client.close()
    except Exception as exc:
        logger.warning(
            f"外部工单延后后处理投递去重检查异常，按非重复处理: "
            f"ticket_no={ticket_no or '-'}, sync_scene={sync_scene or '-'}, error={exc}"
        )
        return False


def try_claim_dispatch_execution(ticket_no: str, sync_scene: str, snapshot_hash: str | None = None) -> bool:
    """
    Celery 任务入口执行标记（Redis SET NX EX）。

    与 dispatch 层占坑不同：本标记在任务真正开始执行时抢占，同键并发到达的
    多份任务只有第一份执行，其余直接跳过；TTL 较短，先执任务异常终止后
    后续同步仍可尽快重试。Redis 异常按获取成功处理（放行）。
    :param ticket_no: 工单号。
    :param sync_scene: 同步场景。
    :param snapshot_hash: 快照哈希（可选）。
    :return: True=本任务获得执行权；False=已有并发任务在执行（应跳过）。
    """
    try:
        import redis as sync_redis

        from config.env import RedisConfig

        client = sync_redis.Redis(
            host=RedisConfig.redis_host,
            port=RedisConfig.redis_port,
            username=RedisConfig.redis_username or None,
            password=RedisConfig.redis_password or None,
            db=RedisConfig.redis_database,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        try:
            parts = [
                DISPATCH_EXEC_KEY_PREFIX,
                str(ticket_no or "").strip() or "-",
                str(sync_scene or "").strip() or "-",
            ]
            snapshot_hash = str(snapshot_hash or "").strip()
            if snapshot_hash:
                parts.append(snapshot_hash)
            key = ":".join(parts)
            acquired = client.set(key, "1", nx=True, ex=DISPATCH_EXEC_TTL_SECONDS)
            return bool(acquired)
        finally:
            client.close()
    except Exception as exc:
        logger.warning(
            f"外部工单延后后处理任务执行标记异常，按放行处理: "
            f"ticket_no={ticket_no or '-'}, sync_scene={sync_scene or '-'}, error={exc}"
        )
        return True
