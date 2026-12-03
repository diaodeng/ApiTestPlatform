"""二期方案B：仓库 ref 探测自动回填的回归测试。

覆盖：
- ticket_ref_match_util.match_version_ref 档位（分支精确/tag 精确/包含/默认回退/
  同级多命中取字典序最大/分支优先于 tag/版本号异常回退）
- run_gap_backfill_async 编排（无 Agent 跳过 / 探测失败跳过不失败 /
  映射只补空不覆盖 / 版本中心只沉淀分支 tag 跳过 / tag 写 tag: 前缀）
- DAO 缺口查询过滤条件（enabled + branch 空 + repo_url 非空；confirmed + default_branch 空）
"""

import unittest
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.entity.do.ticket_do import TicketAiRepoMapping, TicketVersion
from modules.ticket.service.ai import ticket_repo_ref_probe_service as probe_module
from modules.ticket.service.ai.ticket_repo_ref_probe_service import TicketRepoRefProbeService
from modules.ticket.util.ticket_ref_match_util import match_version_ref

# ---------- 纯函数档位（与服务端/Agent 端同档位语义） ----------


class MatchVersionRefTests(unittest.TestCase):
    """服务端 ref 匹配纯函数档位回归。"""

    def test_branch_exact_hit(self):
        """档位1：分支末段归一精确相等。"""
        result = match_version_ref(["master", "release/2.1.3"], [], "2.1.3")
        self.assertEqual(result.ref_type, "branch")
        self.assertEqual(result.name, "release/2.1.3")
        self.assertEqual(result.source, "version_branch")

    def test_tag_exact_hit_after_branch_miss(self):
        """档位2：分支无精确命中时 tag 去前导 v 后精确相等。"""
        result = match_version_ref(["master", "develop"], ["v2.1.3", "hotfix-x"], "2.1.3")
        self.assertEqual(result.ref_type, "tag")
        self.assertEqual(result.name, "v2.1.3")
        self.assertEqual(result.source, "version_tag")

    def test_branch_contains_hit(self):
        """档位3：分支末段包含版本（release/2.1.3-rc1 包含 2.1.3）。"""
        result = match_version_ref(["master", "release/2.1.3-rc1"], [], "2.1.3")
        self.assertEqual(result.name, "release/2.1.3-rc1")

    def test_exact_beats_contains(self):
        """档位有序：精确命中优先于包含命中（release/2.1.3 胜过 2.1.3-fix）。"""
        result = match_version_ref(["release/2.1.3-fix", "release/2.1.3"], [], "2.1.3")
        self.assertEqual(result.name, "release/2.1.3")

    def test_multi_hit_takes_lexicographic_max(self):
        """同级多命中取字典序最大（rc2 > rc1，近似最新）。"""
        result = match_version_ref(["release/2.1.3-rc1", "release/2.1.3-rc2"], [], "2.1.3")
        self.assertEqual(result.name, "release/2.1.3-rc2")

    def test_branch_priority_over_tag(self):
        """同名归一命中时分支优先于 tag。"""
        result = match_version_ref(["release/2.1.3"], ["2.1.3"], "2.1.3")
        self.assertEqual(result.ref_type, "branch")

    def test_fallback_default_when_no_match(self):
        """无命中回退默认分支（name 空串）。"""
        result = match_version_ref(["master"], ["v9.9.9"], "2.1.3")
        self.assertEqual(result.name, "")
        self.assertEqual(result.source, "default")

    def test_invalid_version_token_falls_back(self):
        """版本号异常（中文/空白/超长符号）直接回退默认分支。"""
        result = match_version_ref(["release/2.1.3"], [], "中文版本!!")
        self.assertEqual(result.name, "")
        self.assertEqual(result.source, "default")


# ---------- 编排层（真实 SQLite 缺口查询 + mock 探测下发） ----------


@pytest_asyncio.fixture
async def db_session():
    """最小表集的 SQLite 异步会话（映射 + 版本中心两张表走真实查询/回写）。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[TicketAiRepoMapping.__table__, TicketVersion.__table__],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


def _mapping(mapping_id: int, repo_url: str, branch: str = "", project_id: int = 1) -> TicketAiRepoMapping:
    """构造启用、分支留空的仓库映射。"""
    return TicketAiRepoMapping(
        mapping_id=mapping_id,
        project_id=project_id,
        project_name="FOOD ERP",
        version_id=mapping_id * 10,
        repo_url=repo_url,
        branch_name=branch,
        local_repo_path="",
        workspace_root="",
        worker_command="",
        is_default=False,
        enabled=True,
    )


def _version(
    version_id: int,
    key: str,
    project_id: int = 1,
    default_branch: str = "",
    lifecycle: str = "confirmed",
) -> TicketVersion:
    """构造版本中心记录（默认 default_branch 留空）。"""
    return TicketVersion(
        version_id=version_id,
        project_id=project_id,
        project_name="FOOD ERP",
        version_key=key,
        version_name=key,
        lifecycle_status=lifecycle,
        default_branch=default_branch,
    )


def _probe_ok(branches: list[str], tags: list[str] | None = None) -> dict:
    """构造探测成功响应。"""
    return {"success": True, "branches": branches, "tags": tags or []}


@pytest.mark.asyncio
async def test_backfill_fills_mapping_and_skips_when_agent_missing(db_session):
    """无可用 Agent 时整轮跳过（不算失败），不产生任何回写。"""
    db_session.add(_mapping(100, "http://git.example.com/a.git"))
    await db_session.flush()
    with patch.object(
        TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="")
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
    assert result["probedRepoCount"] == 0
    assert result["filledMappingCount"] == 0
    assert any("无可用 Agent" in reason for reason in result["skipReasons"])


@pytest.mark.asyncio
async def test_backfill_fills_empty_branch_with_matched_branch(db_session):
    """映射分支留空：分支命中直接写分支名（无 tag: 前缀）。"""
    with (
        patch.object(TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="AGT-1")),
        patch.object(
            probe_module.TicketAiDao,
            "list_mappings_missing_branch_async",
            new=AsyncMock(return_value=[_mapping(100, "http://git.example.com/a.git")]),
        ),
        patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            TicketRepoRefProbeService,
            "probe_repo_refs_async",
            new=AsyncMock(return_value=_probe_ok(["master", "release/2.1.3"])),
        ),
        patch.object(probe_module.TicketAiDao, "update_repo_mapping_async", new=AsyncMock()) as update_mapping,
        patch.object(
            TicketRepoRefProbeService,
            "_get_version_key_for_mapping",
            new=AsyncMock(return_value="2.1.3"),
        ),
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
    assert result["filledMappingCount"] == 1
    written = update_mapping.call_args.args[2]
    assert written == {"branch_name": "release/2.1.3"}


@pytest.mark.asyncio
async def test_backfill_tag_hit_writes_tag_prefix(db_session):
    """tag 命中场景：映射写入 tag:名 格式（与 Agent 端 tag: 前缀约定一致）。"""
    db_session.add(_mapping(101, "http://git.example.com/b.git"))
    await db_session.flush()
    with (
        patch.object(TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="AGT-1")),
        patch.object(
            probe_module.TicketAiDao,
            "list_mappings_missing_branch_async",
            new=AsyncMock(return_value=[_mapping(101, "http://git.example.com/b.git")]),
        ),
        patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            TicketRepoRefProbeService,
            "probe_repo_refs_async",
            new=AsyncMock(return_value=_probe_ok(["master"], ["v3.0.1"])),
        ),
        patch.object(probe_module.TicketAiDao, "update_repo_mapping_async", new=AsyncMock()) as update_mapping,
        patch.object(
            TicketRepoRefProbeService,
            "_get_version_key_for_mapping",
            new=AsyncMock(return_value="3.0.1"),
        ),
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
    assert result["filledMappingCount"] == 1
    assert update_mapping.call_args.args[2] == {"branch_name": "tag:v3.0.1"}


@pytest.mark.asyncio
async def test_backfill_no_match_keeps_mapping_empty(db_session):
    """版本无匹配分支/tag：映射不回写（Agent 分析时按默认分支兜底）。"""
    with (
        patch.object(TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="AGT-1")),
        patch.object(
            probe_module.TicketAiDao,
            "list_mappings_missing_branch_async",
            new=AsyncMock(return_value=[_mapping(104, "http://git.example.com/c.git")]),
        ),
        patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            TicketRepoRefProbeService,
            "probe_repo_refs_async",
            new=AsyncMock(return_value=_probe_ok(["master"])),
        ),
        patch.object(probe_module.TicketAiDao, "update_repo_mapping_async", new=AsyncMock()) as update_mapping,
        patch.object(TicketRepoRefProbeService, "_get_version_key_for_mapping", new=AsyncMock(return_value="2.1.3")),
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
    assert result["filledMappingCount"] == 0
    update_mapping.assert_not_called()
    no_match = [
        item
        for detail in result["details"]
        for item in detail.get("mappingUpdates", [])
        if item.get("result") == "no_match"
    ]
    assert len(no_match) == 1


@pytest.mark.asyncio
async def test_backfill_probe_failure_skips_repo(db_session):
    """探测失败：该仓跳过并计入 skipReasons，任务不抛异常。"""
    db_session.add(_mapping(103, "http://git.example.com/d.git"))
    await db_session.flush()
    with (
        patch.object(TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="AGT-1")),
        patch.object(
            probe_module.TicketAiDao,
            "list_mappings_missing_branch_async",
            new=AsyncMock(return_value=[_mapping(103, "http://git.example.com/d.git")]),
        ),
        patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            TicketRepoRefProbeService,
            "probe_repo_refs_async",
            new=AsyncMock(return_value={"success": False, "message": "Agent 离线"}),
        ),
        patch.object(probe_module.TicketAiDao, "update_repo_mapping_async", new=AsyncMock()) as update_mapping,
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
    assert result["probedRepoCount"] == 0
    assert result["skipCount"] == 1
    assert any("Agent 离线" in reason for reason in result["skipReasons"])
    update_mapping.assert_not_called()


@pytest.mark.asyncio
async def test_backfill_version_default_branch_branch_only(db_session):
    """版本中心回填：分支命中沉淀 default_branch；tag 命中跳过（语义不符）。"""
    version = _version(31, "2.1.3")
    db_session.add(version)
    await db_session.flush()
    repo_url = "http://git.example.com/e.git"

    async def _fake_repo_url(db, ver):
        return repo_url

    call_state = {"round": 0}

    async def _fake_probe(db, agent_code, url, timeout_seconds=60):
        call_state["round"] += 1
        if call_state["round"] == 1:
            return _probe_ok(["master", "release/2.1.3"])
        return _probe_ok(["master"], ["v2.1.3"])

    # 两轮：第一轮分支命中写 default_branch，第二轮 tag 命中跳过
    with (
        patch.object(TicketRepoRefProbeService, "pick_probe_agent_code", new=AsyncMock(return_value="AGT-1")),
        patch.object(
            probe_module.TicketAiDao,
            "list_mappings_missing_branch_async",
            new=AsyncMock(return_value=[]),
        ),
        patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[version]),
        ),
        patch.object(TicketRepoRefProbeService, "_resolve_repo_url_for_version", side_effect=_fake_repo_url),
        patch.object(TicketRepoRefProbeService, "probe_repo_refs_async", side_effect=_fake_probe),
        patch.object(probe_module.TicketVersionDao, "update_version", new=AsyncMock()) as update_version,
    ):
        result = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
        assert result["filledVersionCount"] == 1
        assert update_version.call_args.args[1:] == (31, {"default_branch": "release/2.1.3"})

        # 第二轮：tag 命中不写 default_branch
        with patch.object(
            probe_module.TicketVersionDao,
            "list_versions_missing_default_branch_async",
            new=AsyncMock(return_value=[version]),
        ):
            result2 = await TicketRepoRefProbeService.run_gap_backfill_async(db_session)
        assert result2["filledVersionCount"] == 0
        tag_updates = [
            item
            for detail in result2["details"]
            for item in detail.get("versionUpdates", [])
            if item.get("result") == "tag_skipped"
        ]
        assert len(tag_updates) == 1


@pytest.mark.asyncio
async def test_dao_gap_query_filters(db_session):
    """缺口查询口径：排除禁用/已填分支/无 repo_url 的映射；排除非 confirmed 与已填默认分支的版本。"""
    db_session.add(_mapping(200, "http://git.example.com/ok.git"))  # 命中
    db_session.add(_mapping(201, "http://git.example.com/filled.git", branch="master"))  # 已填排除
    disabled = _mapping(202, "http://git.example.com/off.git")
    disabled.enabled = False
    db_session.add(disabled)  # 禁用排除
    no_url = _mapping(203, "")
    db_session.add(no_url)  # 无地址排除
    db_session.add(_version(50, "2.1.3"))  # 命中（confirmed + 空 default_branch）
    db_session.add(_version(51, "2.2.0", default_branch="master"))  # 已填排除
    db_session.add(_version(52, "2.3.0", lifecycle="discovered"))  # 未确认排除
    await db_session.flush()

    mappings = await probe_module.TicketAiDao.list_mappings_missing_branch_async(db_session, limit=20)
    assert {m.mapping_id for m in mappings} == {200}

    versions = await probe_module.TicketVersionDao.list_versions_missing_default_branch_async(db_session, limit=50)
    assert {v.version_id for v in versions} == {50}


if __name__ == "__main__":
    unittest.main()
