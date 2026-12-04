"""飞书统计指令配置服务单元测试（sys_config 键 unidata.statsCommand）。

覆盖：保存（新增插入/更新刷新/编码校验/清空兜底）、保存后读取回环、
无效编码拒绝；读取链路的解析与归一化已在统计指令服务测试中覆盖。
"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import sessionmaker

from module_admin.entity.do.config_do import SysConfig
from modules.unidata.service.unidata_stats_command_config_service import (
    UnidataStatsCommandConfigService,
)


async def _list_config_rows(db: AsyncSession) -> list[SysConfig]:
    """查询全部统计指令配置行（异步口径，测试断言用）。"""
    result = await db.execute(
        select(SysConfig).where(SysConfig.config_key == UnidataStatsCommandConfigService.CONFIG_KEY)
    )
    return list(result.scalars().all())


@pytest.fixture()
async def db_session():
    """异步内存库会话（真实 ORM + AsyncSession，验证 upsert 与保存后读取回环）。

    sys_config DO 带 MySQL 排序规则（utf8_general_ci），先在原始连接注册
    排序规则别名再建异步引擎复用（与凭证/工单域测试既有做法一致）。
    """
    import sqlite3

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import StaticPool as SyncStaticPool

    raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
    raw_conn.create_collation(
        "utf8_general_ci",
        lambda left, right: (left > right) - (left < right),
    )
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        future=True,
        poolclass=SyncStaticPool,
        creator=lambda: raw_conn,
    )
    # 只建本测试需要的 sys_config 表：create_all 会把全库 DO（含复合主键自增表）
    # 都建出来，SQLite DDL 编译不过（与其他测试文件组合运行时按导入顺序暴露）
    async with engine.begin() as conn:
        await conn.run_sync(SysConfig.__table__.create)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, class_=AsyncSession)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture()
def patch_datasource_check(monkeypatch):
    """打桩数据源启用校验：记录入参，默认放行；返回可改写的命中开关。"""
    from types import SimpleNamespace

    state = {"enabled": True}

    async def fake_get_enabled_real(cls, db, source_code):
        if not state["enabled"]:
            raise ValueError(f"数据源 '{source_code}' 未启用")
        return SimpleNamespace(source_code=source_code, source_type="unidata")

    monkeypatch.setattr(
        "modules.unidata.service.unidata_datasource_service.UnidataDatasourceService.get_enabled_datasource",
        classmethod(fake_get_enabled_real),
    )
    return state


async def test_save_config_insert_then_update(db_session, patch_datasource_check):
    """保存：首次插入新行；再次保存刷新同键不重复插入。"""
    await UnidataStatsCommandConfigService.save_config_async(db_session, "prod", "admin")
    rows = await _list_config_rows(db_session)
    assert len(rows) == 1
    assert '"defaultSource": "prod"' in rows[0].config_value
    assert rows[0].create_by == "admin"

    await UnidataStatsCommandConfigService.save_config_async(db_session, "loca", "op2")
    rows2 = await _list_config_rows(db_session)
    assert len(rows2) == 1
    assert '"defaultSource": "loca"' in rows2[0].config_value
    assert rows2[0].update_by == "op2"
    # 保存后读取回环
    assert await UnidataStatsCommandConfigService.get_default_source_async(db_session) == "loca"


async def test_save_config_empty_clears_fallback(db_session, patch_datasource_check):
    """清空兜底：defaultSource 空串合法（不触发数据源校验），读回空串。"""
    await UnidataStatsCommandConfigService.save_config_async(db_session, "prod", "admin")
    await UnidataStatsCommandConfigService.save_config_async(db_session, "", "admin")
    assert await UnidataStatsCommandConfigService.get_default_source_async(db_session) == ""


async def test_save_config_rejects_disabled_datasource(db_session, patch_datasource_check):
    """编码非空但数据源停用/不存在 → ValueError 拒绝，配置保持原值不被破坏。"""
    patch_datasource_check["enabled"] = False
    with pytest.raises(ValueError):
        await UnidataStatsCommandConfigService.save_config_async(db_session, "ghost", "admin")
    # 校验失败不落库
    rows = await _list_config_rows(db_session)
    assert len(rows) == 0


async def test_save_then_load_roundtrip_with_merge(db_session, patch_datasource_check):
    """保存→读取走真实归一化链路（_merge_config JSON 解析 + 默认值合并）。"""
    await UnidataStatsCommandConfigService.save_config_async(db_session, "prod", "admin")
    merged = await UnidataStatsCommandConfigService.load_config_async(db_session)
    assert merged == {"defaultSource": "prod"}
