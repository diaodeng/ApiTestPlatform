"""工单拉取与仅表格对账超出单轮上限时的持久游标轮转。"""

import asyncio
import hashlib
from threading import Lock
from typing import Protocol, TypeVar

from config.get_redis import CACHE_BACKEND, RedisUtil
from utils.log_util import logger


class NumberedEntry(Protocol):
    """轮转只读取原始编号。"""

    ticket_no: str


Entry = TypeVar("Entry", bound=NumberedEntry)


class TicketPullRotationService:
    """使用现有缓存保存最近处理工单号，列表变化时也按稳定工单号继续。"""

    _memory: dict[str, str] = {}
    _lock = Lock()

    @staticmethod
    def key(pull: dict) -> str:
        """游标按当前来源及查询范围隔离，不将配置原值暴露到日志或键中。"""
        if pull.get("sheetScope"):
            scope = repr(
                (pull["sheetScope"], pull.get("host"), pull.get("instanceUrl"), pull.get("credentialBindingId"))
            )
            return "ticket:sheet:cursor:" + hashlib.sha256(scope.encode()).hexdigest()
        scope = repr(
            (
                pull.get("host"),
                pull.get("credentialBindingId"),
                pull.get("searchStates"),
                pull.get("disableTimeWindow"),
                pull.get("windowMinutes"),
                pull.get("windowOverlapMultiplier"),
            )
        )
        return "ticket:sg:pull:cursor:" + hashlib.sha256(scope.encode()).hexdigest()

    @classmethod
    async def _read_cursor(cls, key: str) -> str:
        """读取已完成的最后一个编号。"""
        if CACHE_BACKEND == "memory":
            with cls._lock:
                return cls._memory.get(key, "")
        cache = await RedisUtil.create_redis_pool()
        try:
            return str(await cache.get(key) or "")
        finally:
            await cache.close()

    @classmethod
    async def _write_cursor(cls, key: str, number: str) -> None:
        """同步当前进程和共享缓存的轮转位置。"""
        with cls._lock:
            cls._memory[key] = number
        if CACHE_BACKEND != "memory":
            cache = await RedisUtil.create_redis_pool()
            try:
                await cache.set(key, number, ex=7 * 24 * 3600)
            finally:
                await cache.close()

    @classmethod
    def select(cls, entries: list[Entry], pull: dict, limit: int) -> list[Entry]:
        """返回本轮有限的明细候选；所有候选足够少时沿用原排序。"""
        if len(entries) <= limit:
            return entries
        key = cls.key(pull)
        try:
            cursor = asyncio.run(asyncio.wait_for(cls._read_cursor(key), timeout=4))
        except Exception as exc:
            logger.warning(f"工单轮转缓存读取失败，使用当前进程游标: error={type(exc).__name__}")
            with cls._lock:
                cursor = cls._memory.get(key, "")
        ordered = sorted(entries, key=lambda item: item.ticket_no, reverse=True)
        start = next((idx for idx, item in enumerate(ordered) if item.ticket_no < cursor), 0) if cursor else 0
        return (ordered[start:] + ordered[:start])[:limit]

    @classmethod
    def advance(cls, pull: dict, entries: list[Entry]) -> None:
        """一轮处理结束推进游标；演练不消耗进度，异常单下次轮转重新尝试。"""
        if not entries or pull.get("dryRun", True):
            return
        try:
            asyncio.run(asyncio.wait_for(cls._write_cursor(cls.key(pull), entries[-1].ticket_no), timeout=4))
        except Exception as exc:
            logger.warning(f"工单轮转缓存保存失败，进程内仍保留游标: error={type(exc).__name__}")
