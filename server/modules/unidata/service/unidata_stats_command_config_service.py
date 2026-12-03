"""飞书统计指令配置服务：默认数据源等运营参数。

配置存 sys_config 键 `unidata.statsCommand`（JSON），未配置或键缺字段时用默认值；
读取时做归一化，非法值回退默认（服务层归一惯例，不在 Pydantic 层拒）。

默认值口径（2026-12-03 用户拍板方案A）：
- defaultSource 默认空串（不启用默认数据源兜底）；配置后统计指令在
  「显式语法 > 语义提取 > 默认数据源」优先级链中作为第三级兜底，
  解决多数据源环境下用户未指定数据源时的 source_ambiguous 跳过问题。
"""
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.config_do import SysConfig
from utils.log_util import logger


class UnidataStatsCommandConfigService:
    """飞书统计指令配置读取服务（sys_config 键 unidata.statsCommand）。"""

    CONFIG_KEY = "unidata.statsCommand"
    DEFAULTS: dict[str, Any] = {
        "defaultSource": "",
    }

    @classmethod
    async def load_config_async(cls, db: AsyncSession) -> dict[str, Any]:
        """读取配置（异步主方法）：默认值合并，缺失/非法/会话不可用回退默认。

        实现过程：查 sys_config 键；db 会话不可用（None/测试桩）或键缺失时
        直接回默认值，不抛异常打断统计指令主链路。
        """
        merged = dict(cls.DEFAULTS)
        if db is None:
            return merged
        try:
            row = (
                await db.execute(select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY))
            ).scalars().first()
        except AttributeError:
            return merged
        return cls._merge_config(row.config_value if row else None)

    @classmethod
    async def get_default_source_async(cls, db: AsyncSession) -> str:
        """默认数据源编码（空串=未配置）。"""
        return str((await cls.load_config_async(db)).get("defaultSource") or "").strip()

    @classmethod
    def _merge_config(cls, raw_value: Any) -> dict[str, Any]:
        """合并默认值；JSON 解析失败回退默认并留痕。"""
        merged = dict(cls.DEFAULTS)
        if raw_value:
            try:
                parsed = json.loads(raw_value) if isinstance(raw_value, str) else raw_value
                if isinstance(parsed, dict):
                    merged.update({k: v for k, v in parsed.items() if k in cls.DEFAULTS})
            except (ValueError, TypeError) as exc:
                logger.warning(f"统计指令配置解析失败，使用默认值: key={cls.CONFIG_KEY}, error={exc}")
        merged["defaultSource"] = str(merged.get("defaultSource") or "").strip()
        return merged
