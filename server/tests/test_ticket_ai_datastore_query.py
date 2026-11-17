"""AI 自助数据库查询仲裁服务测试（MCP query_datastore 服务端侧）。

验证口径：
1. 授权矩阵：数据源不存在/未启用/未开启 ai_query_enabled 一律 ValueError，
   可读消息直接给 AI（不暴露连接信息）；
2. 可查询清单：ai_query_enabled 与 db_key 白名单双过滤，输出不含连接字段；
3. 行数/超时收敛：请求值超出 AI 场景上限时收敛到上限；
4. SQL 只读护栏与执行链路复用由 unidata 域既有测试覆盖，此处 mock execute_query
   验证参数透传（requester=ai-mcp 审计区分）。

运行环境：不依赖外部 MySQL/Agent/网关（aiosqlite 内存库真实异步 ORM + mock）。
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.service.diag_config.ticket_ai_datastore_query_service import (
    AI_QUERY_MAX_ROWS,
    AI_QUERY_TIMEOUT_SECONDS,
    TicketAiDatastoreQueryService,
)
from modules.unidata.entity.do.unidata_do import UnidataDatasource


@pytest_asyncio.fixture
async def db_session():
    """AI 数据源查询测试使用的异步内存库会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(sync_conn, tables=[UnidataDatasource.__table__])
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


async def _add_source(
    db, code: str, *, enabled: str = "1", ai_enabled: str = "1", source_type: str = "unidata"
) -> UnidataDatasource:
    """构造数据源行（默认启用且已授权 AI 查询）。"""
    row = UnidataDatasource(
        code=code,
        name=f"数据源-{code}",
        source_type=source_type,
        base_url="https://gw.example.com",
        workbench_code="wb1",
        credential_binding_id="b1",
        use_agent_proxy="1",
        ai_query_enabled=ai_enabled,
        enabled=enabled,
    )
    db.add(row)
    await db.commit()
    return row


# ---------- list_queryable_sources ----------


@pytest.mark.asyncio
async def test_list_queryable_sources_filters_by_ai_flag_and_whitelist(db_session):
    """清单按 ai_query_enabled 与白名单双过滤，输出不含连接字段。"""
    await _add_source(db_session, "payment_db", ai_enabled="1")
    await _add_source(db_session, "log_db", ai_enabled="0")
    await _add_source(db_session, "other_db", ai_enabled="1")

    sources = await TicketAiDatastoreQueryService.list_queryable_sources(db_session, ["payment_db", "log_db"])

    assert [s["dbKey"] for s in sources] == ["payment_db"]
    row = sources[0]
    # 输出只含描述字段，不含 base_url/credential 等连接信息
    assert not any("url" in k.lower() or "credential" in k.lower() or "password" in k.lower() for k in row)


# ---------- execute_ai_query 授权矩阵 ----------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs, expect_msg",
    [
        ({"code": "ghost_db", "seed": False}, "不存在或未启用"),
        ({"code": "off_db", "seed": True, "enabled": "0"}, "不存在或未启用"),
        ({"code": "noai_db", "seed": True, "ai_enabled": "0"}, "未开放AI分析查询"),
    ],
)
async def test_execute_ai_query_rejects_unauthorized(db_session, kwargs, expect_msg):
    """数据源不存在/未启用/未授权 AI 查询时 ValueError，消息可读且不含连接信息。"""
    if kwargs.get("seed"):
        await _add_source(
            db_session,
            kwargs["code"],
            enabled=kwargs.get("enabled", "1"),
            ai_enabled=kwargs.get("ai_enabled", "1"),
        )
    with pytest.raises(ValueError, match=expect_msg):
        await TicketAiDatastoreQueryService.execute_ai_query(db_session, kwargs["code"], "SELECT 1")


@pytest.mark.asyncio
async def test_execute_ai_query_empty_db_key(db_session):
    """dbKey 为空直接拒绝。"""
    with pytest.raises(ValueError, match="dbKey 不能为空"):
        await TicketAiDatastoreQueryService.execute_ai_query(db_session, "", "SELECT 1")


# ---------- execute_ai_query 参数收敛与透传 ----------


@pytest.mark.asyncio
async def test_execute_ai_query_clamps_limits_and_passes_requester(db_session):
    """行数/超时收敛到 AI 上限，执行链路收到 requester=ai-mcp 与收敛后参数。"""
    await _add_source(db_session, "payment_db")
    captured: dict = {}

    class _FakeResult:
        row_count = 0
        truncated = False
        elapsed_ms = 1
        executor_agent = ""
        sql_type = "SELECT"
        columns = []
        rows = []

    async def _fake_execute(db, source_code, model, requester=""):
        captured["source_code"] = source_code
        captured["model"] = model
        captured["requester"] = requester
        return _FakeResult()

    with patch_execute_query(_fake_execute):
        await TicketAiDatastoreQueryService.execute_ai_query(
            db_session, "payment_db", "SELECT 1", max_rows=9999, timeout_seconds=9999
        )

    assert captured["source_code"] == "payment_db"
    assert captured["requester"] == "ai-mcp"
    assert captured["model"].max_rows == AI_QUERY_MAX_ROWS
    assert captured["model"].timeout_seconds == AI_QUERY_TIMEOUT_SECONDS
    assert AI_QUERY_MAX_ROWS == 100 and AI_QUERY_TIMEOUT_SECONDS == 120


@pytest.mark.asyncio
async def test_execute_ai_query_rejects_blank_sql_via_model(db_session):
    """空白 SQL 在请求模型层被拒绝（min_length 校验）。"""
    from pydantic import ValidationError

    from modules.unidata.entity.vo.unidata_vo import UnidataQueryRequestModel

    with pytest.raises(ValidationError):
        UnidataQueryRequestModel(sql="   ")


def patch_execute_query(fake):
    """patch 仲裁服务命名空间下的执行入口（延迟导入场景按定义模块打桩无效）。"""
    from unittest.mock import patch

    return patch(
        "modules.ticket.service.diag_config.ticket_ai_datastore_query_service.UnidataQueryService.execute_query",
        side_effect=fake,
    )
