"""仓库映射保存唯一性预检回归测试。

背景：prod 新增映射时同一项目+版本已存在记录，数据库 1062 原样抛给前端。
修复：保存前按唯一键口径（含停用记录）预检并返回友好提示。
"""

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from module_admin.entity.do.config_do import SysConfig
from modules.ticket.entity.do.ticket_do import TicketAiRepoMapping, TicketVersion
from modules.ticket.entity.vo.ticket_vo import TicketAiRepoMappingCreateModel, TicketAiRepoMappingUpdateModel
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def db_session():
    """创建仓库映射保存测试所需的 SQLite 异步会话。"""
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
                    TicketAiRepoMapping.__table__,
                    TicketVersion.__table__,
                    SysConfig.__table__,
                ],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _version(version_id: int, key: str, project_id: int = 1) -> TicketVersion:
    """构造版本中心记录替身。"""
    return TicketVersion(
        version_id=version_id,
        project_id=project_id,
        project_name="FOOD ERP",
        version_key=key,
        version_name=key,
    )


def _add_model(version_id: int) -> TicketAiRepoMappingCreateModel:
    """构造新增映射请求模型（SSH 形式仓库地址，验证归一与预检同时生效）。"""
    return TicketAiRepoMappingCreateModel(
        project_id=1,
        version_id=version_id,
        repo_url="git@gitlab.dmall.com:cpos-group/cpos-df.git",
        branch_name="release_sgfood_v1561",
    )


async def test_add_blocked_when_same_version_exists(db_session):
    """同项目+版本已存在映射（含停用）时，新增应返回友好失败而不是 1062。"""
    db_session.add(_version(101, "v1.0.0"))
    db_session.add(
        TicketAiRepoMapping(
            mapping_id=1001,
            project_id=1,
            project_name="FOOD ERP",
            version_id=101,
            repo_url="http://gitlab.dmall.com/cpos-group/cpos-df.git",
            branch_name="release_v1",
            enabled=False,
        )
    )
    await db_session.commit()

    result = await TicketAiAnalysisService.save_repo_mapping_services_async(db_session, _add_model(101), None)

    assert result.is_success is False
    assert "已存在仓库映射" in result.message
    assert "停用" in result.message


async def test_add_success_when_no_conflict(db_session):
    """无冲突时新增成功，SSH 地址归一为 HTTP 并落库。"""
    db_session.add(_version(102, "v1.0.1"))
    await db_session.commit()

    result = await TicketAiAnalysisService.save_repo_mapping_services_async(db_session, _add_model(102), None)

    assert result.is_success is True
    rows = (await db_session.execute(select(TicketAiRepoMapping))).scalars().all()
    assert len(rows) == 1
    assert rows[0].repo_url == "http://gitlab.dmall.com/cpos-group/cpos-df.git"


async def test_edit_repoint_to_conflicting_version_blocked(db_session):
    """编辑改绑到已有映射的版本时应被预检拦截，排除自身后不再误报。"""
    db_session.add_all(
        [
            _version(101, "v1.0.0"),
            _version(102, "v1.0.1"),
            TicketAiRepoMapping(
                mapping_id=2001,
                project_id=1,
                project_name="FOOD ERP",
                version_id=101,
                repo_url="http://gitlab.dmall.com/a.git",
                branch_name="main",
                enabled=True,
            ),
            TicketAiRepoMapping(
                mapping_id=2002,
                project_id=1,
                project_name="FOOD ERP",
                version_id=102,
                repo_url="http://gitlab.dmall.com/b.git",
                branch_name="dev",
                enabled=True,
            ),
        ]
    )
    await db_session.commit()

    # 改绑到 2002 已占用的版本 → 拦截
    conflict_result = await TicketAiAnalysisService.save_repo_mapping_services_async(
        db_session,
        TicketAiRepoMappingUpdateModel(mapping_id=2001, project_id=1, version_id=102, repo_url="http://a.git"),
        None,
    )
    assert conflict_result.is_success is False
    assert "已存在仓库映射" in conflict_result.message

    # 保持自身版本不变 → 正常更新
    ok_result = await TicketAiAnalysisService.save_repo_mapping_services_async(
        db_session,
        TicketAiRepoMappingUpdateModel(mapping_id=2001, project_id=1, version_id=101, repo_url="http://a.git"),
        None,
    )
    assert ok_result.is_success is True
