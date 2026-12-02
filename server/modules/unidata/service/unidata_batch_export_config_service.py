"""大数据批量导出配置服务：目标行数上限、产物保留期等运营参数。

配置存 sys_config 键 `unidata.batchExport`（JSON），未配置或键缺字段时用默认值；
读取时做边界钳制，非法值回退默认（服务层归一惯例，不在 Pydantic 层拒）。

默认值口径（2026-12-02 用户拍板）：
- 单任务目标行数上限默认 1000 万（原硬编码 100 万，调整为可配置）；
- 产物保留期默认 24 小时（飞书统计指令的 agent 侧留存 TTL 后续与该值同源）。

硬编码常量 MAX_TARGET_ROWS / FILE_RETAIN_HOURS 已由本配置取代；runner 侧
BATCH_SIZE / PART_ROWS（批次/分片大小）保持常量不动（单批大小不受上限影响）。
"""
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.config_do import SysConfig
from utils.log_util import logger

# 目标行数硬边界：低于下限无意义，高于上限是防误配置的保护值
MIN_TARGET_ROWS = 10000
MAX_TARGET_ROWS_LIMIT = 100_000_000
# 保留期硬边界（小时）：1 小时 ~ 30 天
MIN_RETAIN_HOURS = 1
MAX_RETAIN_HOURS = 720


class UnidataBatchExportConfigService:
    """大数据批量导出配置读取服务（sys_config 键 unidata.batchExport）。"""

    CONFIG_KEY = "unidata.batchExport"
    DEFAULTS: dict[str, Any] = {
        "maxTargetRows": 10_000_000,
        "fileRetainHours": 24,
    }

    @classmethod
    async def load_config_async(cls, db: AsyncSession) -> dict[str, Any]:
        """读取配置（异步主方法）：默认值合并 + 边界钳制，缺失/非法回退默认。"""
        row = (
            await db.execute(select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY))
        ).scalars().first()
        return cls._merge_config(row.config_value if row else None)

    @classmethod
    def load_config_sync(cls, db: Session) -> dict[str, Any]:
        """读取配置（同步方法，语义与异步版一致）。"""
        row = db.query(SysConfig).filter(SysConfig.config_key == cls.CONFIG_KEY).first()
        return cls._merge_config(row.config_value if row else None)

    @classmethod
    async def get_max_target_rows_async(cls, db: AsyncSession) -> int:
        """单任务目标行数上限（已钳制）。"""
        return int((await cls.load_config_async(db)).get("maxTargetRows") or cls.DEFAULTS["maxTargetRows"])

    @classmethod
    async def get_file_retain_hours_async(cls, db: AsyncSession) -> int:
        """产物保留期小时数（已钳制）。"""
        return int((await cls.load_config_async(db)).get("fileRetainHours") or cls.DEFAULTS["fileRetainHours"])

    @classmethod
    def _merge_config(cls, raw_value: Any) -> dict[str, Any]:
        """合并默认值并钳制边界；JSON 解析失败回退默认并留痕。"""
        merged = dict(cls.DEFAULTS)
        if raw_value:
            try:
                parsed = json.loads(raw_value) if isinstance(raw_value, str) else raw_value
                if isinstance(parsed, dict):
                    merged.update({k: v for k, v in parsed.items() if k in cls.DEFAULTS})
            except (ValueError, TypeError) as exc:
                logger.warning(f"批量导出配置解析失败，使用默认值: key={cls.CONFIG_KEY}, error={exc}")
        try:
            merged["maxTargetRows"] = min(
                max(int(merged.get("maxTargetRows") or cls.DEFAULTS["maxTargetRows"]), MIN_TARGET_ROWS),
                MAX_TARGET_ROWS_LIMIT,
            )
        except (TypeError, ValueError):
            merged["maxTargetRows"] = cls.DEFAULTS["maxTargetRows"]
        try:
            merged["fileRetainHours"] = min(
                max(int(merged.get("fileRetainHours") or cls.DEFAULTS["fileRetainHours"]), MIN_RETAIN_HOURS),
                MAX_RETAIN_HOURS,
            )
        except (TypeError, ValueError):
            merged["fileRetainHours"] = cls.DEFAULTS["fileRetainHours"]
        return merged
