"""AI 分析上下文 mapping.versionKey 注入回归测试。

背景：服务端发给 Agent 的 mapping 历史上由 ORM 直接 transform，永远不含
versionKey，导致 Agent 端按版本号智能匹配分支/tag（方案A）拿不到版本号、
prompt 的"版本:"行恒为空、任务快照 snapshot.versionKey 恒为 None。
修复：同步/异步两版 _build_context_payload 在返回前查版本中心注入 versionKey。

测试策略：_build_context_payload 依赖大量 DAO（时间线/消息/快照/日志摘要/
向量检索），本测试聚焦注入逻辑，统一把这些外部查询桩化为最小返回；版本中心
读取走真实 SQLite 会话（异步版）或桩化 DAO（同步版无 db 会话入参路径）。
"""

from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from module_admin.entity.do.config_do import SysConfig
from modules.ticket.entity.do.ticket_do import (
    Ticket,
    TicketAiRepoMapping,
    TicketAssignHistory,
    TicketComment,
    TicketEvent,
    TicketMessage,
    TicketRca,
    TicketSnapshot,
    TicketStatusHistory,
    TicketVersion,
)
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.service.ai import ticket_ai_analysis_service as svc_module
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService


@pytest_asyncio.fixture
async def db_session():
    """创建最小表集的 SQLite 异步会话（版本中心与时间线表走真实查询）。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    TicketVersion.__table__,
                    Ticket.__table__,
                    TicketAiRepoMapping.__table__,
                    TicketStatusHistory.__table__,
                    TicketAssignHistory.__table__,
                    TicketEvent.__table__,
                    TicketMessage.__table__,
                    TicketSnapshot.__table__,
                    TicketRca.__table__,
                    TicketComment.__table__,
                    TicketLogPullRecord.__table__,
                    SysConfig.__table__,
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _version(version_id: int, key: str, project_id: int = 1) -> TicketVersion:
    """构造版本中心记录。"""
    return TicketVersion(
        version_id=version_id,
        project_id=project_id,
        project_name="FOOD ERP",
        version_key=key,
        version_name=key,
    )


def _mapping(version_id: int | None, mapping_id: int = 100) -> TicketAiRepoMapping:
    """构造仓库映射 ORM 实体（异步用例需真实入库以通过防御性 db.refresh）。"""
    return TicketAiRepoMapping(
        mapping_id=mapping_id,
        project_id=1,
        project_name="FOOD ERP",
        version_id=version_id,
        repo_url="http://gitlab.example.com/cpos-group/cpos-df.git",
        branch_name="",
        local_repo_path="",
        workspace_root="",
        worker_command="",
        is_default=False,
        enabled=True,
        create_by="tester",
        update_by="tester",
    )


def _ticket() -> Ticket:
    """构造工单最小替身。"""
    return Ticket(
        ticket_id=9001,
        ticket_no="T20261203-001",
        project_id=1,
        title="POS 无法启动",
    )


def _stub_heavy_daos(include_log_options: bool = False):
    """桩化 _build_context_payload(_async) 依赖的全部重查询，返回 patch 列表。

    桩化口径：时间线/消息/快照/日志摘要返回空列表或 None，向量检索返回空列表，
    相似分析返回 None；embedding 翻译等副作用链路不进入（无数据即短路）。
    :param include_log_options: 同步测试传 None 会话时额外桩化日志分析选项
    （内部查 sys_config，None 会话会直接 AttributeError）。
    """
    patches = [
        patch.object(svc_module.TicketDao, "get_timeline_sync", side_effect=lambda db, ticket_id: []),
        patch.object(svc_module.TicketDao, "list_messages_sync", side_effect=lambda db, ticket_id, limit: []),
        patch.object(svc_module.TicketDao, "list_snapshots_sync", side_effect=lambda db, ticket_id, limit: []),
        patch.object(
            svc_module.TicketLogPullService,
            "get_latest_summary_sync",
            side_effect=lambda db, ticket_id: None,
        ),
        patch.object(
            svc_module.TicketEmbeddingService,
            "search_tickets",
            side_effect=lambda db, text, limit: [],
        ),
        patch.object(
            svc_module.TicketEmbeddingService,
            "search_tickets_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            svc_module.TicketAiConclusionVectorService,
            "search_similar_conclusions",
            side_effect=lambda db, text, exclude_ticket_id=None: [],
        ),
        patch.object(
            svc_module.TicketAiConclusionVectorService,
            "search_similar_conclusions_async",
            new=AsyncMock(return_value=[]),
        ),
    ]
    if include_log_options:
        patches.append(
            patch.object(
                svc_module.TicketAiAnalysisService,
                "_resolve_log_analysis_options",
                side_effect=lambda db, request=None: {"mode": "digest", "windowMissingStrategy": "fail"},
            )
        )
    return patches


def _awaitable_empty():
    """返回可直接 await 的空列表协程。"""

    async def _coro():
        return []

    return _coro()


@pytest.mark.asyncio
async def test_async_context_injects_version_key_into_mapping(db_session):
    """异步版：版本存在时 mapping.versionKey 必须注入，且不影响既有字段。

    ticket/mapping 用真实入库实体：_build_context_payload_async 内部有防御性
    db.refresh，临时（transient）对象会直接抛 InvalidRequestError。
    """
    db_session.add(_version(31, "2.1.3"))
    ticket = _ticket()
    db_session.add(ticket)
    await db_session.flush()
    # refresh 要求实体已持久化；映射实体直接插入
    mapping = _mapping(31)
    db_session.add(mapping)
    await db_session.flush()
    patches = _stub_heavy_daos()
    for item in patches:
        item.start()
    try:
        payload = await TicketAiAnalysisService._build_context_payload_async(
            db_session, ticket, mapping, None, None
        )
    finally:
        for item in patches:
            item.stop()
    assert payload["mapping"]["versionKey"] == "2.1.3"
    assert payload["mapping"]["versionId"] == 31
    assert payload["mapping"]["repoUrl"].endswith("cpos-df.git")


@pytest.mark.asyncio
async def test_async_context_keeps_mapping_without_version(db_session):
    """异步版：版本不存在时 mapping 不得出现空 versionKey 键。"""
    ticket = _ticket()
    db_session.add(ticket)
    await db_session.flush()
    mapping = _mapping(9999, mapping_id=101)
    db_session.add(mapping)
    await db_session.flush()
    patches = _stub_heavy_daos()
    for item in patches:
        item.start()
    try:
        payload = await TicketAiAnalysisService._build_context_payload_async(
            db_session, ticket, mapping, None, None
        )
    finally:
        for item in patches:
            item.stop()
    assert "versionKey" not in payload["mapping"]


def test_sync_context_injects_version_key_into_mapping():
    """同步版：版本存在时 mapping.versionKey 必须注入。

    同步版版本读取走 TicketVersionDao.get_version_by_id_sync（同步 Session 查询），
    这里桩化为固定返回，聚焦注入行为本身。
    """
    mapping = _mapping(31)
    patches = _stub_heavy_daos(include_log_options=True) + [
        patch.object(
            svc_module.TicketVersionDao,
            "get_version_by_id_sync",
            side_effect=lambda db, version_id: _version(version_id, "2.1.3") if version_id == 31 else None,
        ),
    ]
    for item in patches:
        item.start()
    try:
        payload = TicketAiAnalysisService._build_context_payload(
            None, _ticket(), mapping, None, None
        )
    finally:
        for item in patches:
            item.stop()
    assert payload["mapping"]["versionKey"] == "2.1.3"


def test_sync_context_keeps_mapping_without_version():
    """同步版：版本不存在时 mapping 不得出现空 versionKey 键。"""
    mapping = _mapping(None)
    patches = _stub_heavy_daos(include_log_options=True)
    for item in patches:
        item.start()
    try:
        payload = TicketAiAnalysisService._build_context_payload(
            None, _ticket(), mapping, None, None
        )
    finally:
        for item in patches:
            item.stop()
    assert "versionKey" not in payload["mapping"]
