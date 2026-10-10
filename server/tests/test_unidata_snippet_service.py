"""大数据查询常用 SQL 服务单元测试：归属过滤、scope 归一与编辑/删除权限（DAO 全部打桩）。"""
from datetime import datetime

import pytest

from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
from modules.unidata.entity.vo.unidata_vo import UnidataSqlSnippetSaveModel
from modules.unidata.service.unidata_snippet_service import UnidataSnippetService


class _FakeDb:
    """替代 AsyncSession 的最小桩：只验证 commit 被调用。"""

    def __init__(self):
        self.commits = 0

    async def commit(self):
        self.commits += 1


class _Row:
    """替代 UnidataSqlSnippet ORM 行的最小桩。"""

    def __init__(self, snippet_id: int, create_by: str, name: str = "订单查询"):
        self.snippet_id = snippet_id
        self.snippet_name = name
        self.sql_text = "SELECT 1"
        self.remark = "备注"
        self.create_by = create_by
        self.create_time = datetime(2026, 9, 30, 10, 0, 0)
        self.del_flag = "0"


def _save_model(name: str = "新片段", sql: str = "SELECT 2", remark: str = "r") -> UnidataSqlSnippetSaveModel:
    return UnidataSqlSnippetSaveModel(snippet_name=name, sql=sql, remark=remark)


def _patch_dao(monkeypatch, rows: list[_Row] | None = None):
    """打桩 DAO：记录调用参数，list/get/update/delete 按给定行数据返回。"""
    state = {"list_owner": "未调用", "added": None, "updated": None, "deleted": None}

    async def fake_list(cls, db, owner=None):
        state["list_owner"] = owner
        return [row for row in (rows or []) if owner is None or row.create_by == owner]

    async def fake_get(cls, db, snippet_id):
        return next((row for row in (rows or []) if row.snippet_id == snippet_id), None)

    async def fake_add(cls, db, values):
        state["added"] = values
        return _Row(99, values.get("create_by", ""))

    async def fake_update(cls, db, snippet_id, values):
        state["updated"] = (snippet_id, values)
        return any(row.snippet_id == snippet_id for row in (rows or []))

    async def fake_delete(cls, db, snippet_id):
        state["deleted"] = snippet_id
        return any(row.snippet_id == snippet_id for row in (rows or []))

    monkeypatch.setattr(UnidataSnippetDao, "list_snippets", classmethod(fake_list))
    monkeypatch.setattr(UnidataSnippetDao, "get_snippet", classmethod(fake_get))
    monkeypatch.setattr(UnidataSnippetDao, "add_snippet", classmethod(fake_add))
    monkeypatch.setattr(UnidataSnippetDao, "update_snippet", classmethod(fake_update))
    monkeypatch.setattr(UnidataSnippetDao, "delete_snippet", classmethod(fake_delete))
    return state


@pytest.mark.asyncio
async def test_list_scope_mine_filters_by_owner(monkeypatch):
    rows = [_Row(1, "zhangsan"), _Row(2, "lisi", "他人片段")]
    state = _patch_dao(monkeypatch, rows)
    result = await UnidataSnippetService.list_snippets(_FakeDb(), "zhangsan", "mine")
    assert state["list_owner"] == "zhangsan"
    assert [item.snippet_id for item in result] == ["1"]
    assert result[0].owner is True
    assert result[0].create_time == "2026-09-30 10:00:00"


@pytest.mark.asyncio
async def test_list_scope_all_returns_all_with_owner_flag(monkeypatch):
    rows = [_Row(1, "zhangsan"), _Row(2, "lisi", "他人片段")]
    state = _patch_dao(monkeypatch, rows)
    result = await UnidataSnippetService.list_snippets(_FakeDb(), "zhangsan", "all")
    assert state["list_owner"] is None
    assert {item.snippet_id for item in result} == {"1", "2"}
    flags = {item.snippet_id: item.owner for item in result}
    assert flags == {"1": True, "2": False}


@pytest.mark.asyncio
async def test_list_invalid_scope_falls_back_to_mine(monkeypatch):
    state = _patch_dao(monkeypatch, [_Row(1, "zhangsan")])
    await UnidataSnippetService.list_snippets(_FakeDb(), "zhangsan", "unexpected")
    assert state["list_owner"] == "zhangsan"


@pytest.mark.asyncio
async def test_list_requires_owner(monkeypatch):
    _patch_dao(monkeypatch)
    with pytest.raises(ValueError):
        await UnidataSnippetService.list_snippets(_FakeDb(), "", "mine")


@pytest.mark.asyncio
async def test_create_uses_owner_and_commits(monkeypatch):
    state = _patch_dao(monkeypatch)
    db = _FakeDb()
    snippet_id = await UnidataSnippetService.create_snippet(db, "zhangsan", _save_model())
    assert snippet_id == "99"
    assert state["added"]["create_by"] == "zhangsan"
    assert state["added"]["snippet_name"] == "新片段"
    assert db.commits == 1


@pytest.mark.asyncio
async def test_create_requires_owner(monkeypatch):
    _patch_dao(monkeypatch)
    with pytest.raises(ValueError):
        await UnidataSnippetService.create_snippet(_FakeDb(), "", _save_model())


@pytest.mark.asyncio
async def test_update_rejects_non_owner(monkeypatch):
    _patch_dao(monkeypatch, [_Row(1, "lisi")])
    with pytest.raises(ValueError):
        await UnidataSnippetService.update_snippet(_FakeDb(), "zhangsan", 1, _save_model())


@pytest.mark.asyncio
async def test_update_owner_succeeds(monkeypatch):
    state = _patch_dao(monkeypatch, [_Row(1, "zhangsan")])
    db = _FakeDb()
    await UnidataSnippetService.update_snippet(db, "zhangsan", 1, _save_model(name="改名"))
    assert state["updated"][0] == 1
    assert state["updated"][1]["snippet_name"] == "改名"
    assert db.commits == 1


@pytest.mark.asyncio
async def test_update_missing_snippet_raises(monkeypatch):
    _patch_dao(monkeypatch, [])
    with pytest.raises(ValueError):
        await UnidataSnippetService.update_snippet(_FakeDb(), "zhangsan", 404, _save_model())


@pytest.mark.asyncio
async def test_remove_rejects_non_owner_and_missing(monkeypatch):
    _patch_dao(monkeypatch, [_Row(1, "lisi")])
    with pytest.raises(ValueError):
        await UnidataSnippetService.remove_snippet(_FakeDb(), "zhangsan", 1)
    _patch_dao(monkeypatch, [])
    with pytest.raises(ValueError):
        await UnidataSnippetService.remove_snippet(_FakeDb(), "zhangsan", 404)


@pytest.mark.asyncio
async def test_remove_owner_soft_deletes(monkeypatch):
    state = _patch_dao(monkeypatch, [_Row(1, "zhangsan")])
    db = _FakeDb()
    await UnidataSnippetService.remove_snippet(db, "zhangsan", 1)
    assert state["deleted"] == 1
    assert db.commits == 1
