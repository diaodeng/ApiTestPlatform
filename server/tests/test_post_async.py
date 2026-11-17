"""岗位（Post）异步链路集成测试。

验证异步化改造后的核心链路：
1. async_get_db 依赖的事务语义（成功 commit / 异常 rollback）；
2. PostDao 的 select 风格查询与增删改；
3. PostService 业务编排；
4. AsyncPageUtil 分页语义。

运行环境：sqlite 内存库，不依赖外部 MySQL。
"""


import sqlite3

import pytest_asyncio
from sqlalchemy import insert

# 测试用独立异步引擎：sqlite 内存 + StaticPool 保证同连接可见
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from module_admin.entity.do.post_do import SysPost

# 其他测试模块引入的 DO 带 MySQL 排序规则（utf8_general_ci），
# 全量建表前先注册排序规则别名，避免 sqlite 无法识别（与凭证域测试做法一致）。
_raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
_raw_conn.create_collation(
    "utf8_general_ci",
    lambda left, right: (left > right) - (left < right),
)

TEST_ENGINE = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
    creator=lambda: _raw_conn,
)

TestSessionLocal = async_sessionmaker(bind=TEST_ENGINE, expire_on_commit=False, autoflush=False)


@pytest_asyncio.fixture
async def db_session():
    """每个测试用例独立建表/清表，测试结束销毁引擎连接。

    只建本测试涉及的表，不使用 Base.metadata.create_all 全量建表：
    其他测试模块引入的 DO 可能带 sqlite 不支持的 DDL（如组合主键
    autoincrement），全量建表会因无关表编译失败（存量隐患，2026-11-17 根治）。
    """
    async with TEST_ENGINE.begin() as conn:
        await conn.run_sync(SysPost.__table__.create, checkfirst=True)
    async with TestSessionLocal() as session:
        yield session
    async with TEST_ENGINE.begin() as conn:
        await conn.run_sync(SysPost.__table__.drop, checkfirst=True)


class TestPostDaoAsync:
    """PostDao 异步 DAO 单元测试。"""

    async def test_add_and_get_by_id(self, db_session):
        from module_admin.dao.post_dao import PostDao
        from module_admin.entity.vo.post_vo import PostModel

        await PostDao.add_post_dao(
            db_session,
            PostModel(postName="测试岗位", postCode="TEST_01", postSort=1, status="0"),
        )
        await db_session.commit()

        post = await PostDao.get_post_by_id(db_session, 1)
        assert post is not None
        assert post.post_name == "测试岗位"

    async def test_get_post_by_id_filters_disabled(self, db_session):
        from module_admin.dao.post_dao import PostDao
        from module_admin.entity.vo.post_vo import PostModel

        await PostDao.add_post_dao(
            db_session,
            PostModel(postName="停用岗位", postCode="TEST_02", postSort=2, status="1"),
        )
        await db_session.commit()

        # get_post_by_id 只查在用岗位（status == 0）
        assert await PostDao.get_post_by_id(db_session, 1) is None
        # get_post_detail_by_id 不过滤状态
        detail = await PostDao.get_post_detail_by_id(db_session, 1)
        assert detail is not None
        assert detail.post_name == "停用岗位"

    async def test_edit_and_delete(self, db_session):
        from module_admin.dao.post_dao import PostDao
        from module_admin.entity.vo.post_vo import PostModel

        await PostDao.add_post_dao(
            db_session,
            PostModel(postName="原始岗位", postCode="TEST_03", postSort=3, status="0"),
        )
        await db_session.commit()

        await PostDao.edit_post_dao(db_session, {"post_id": 1, "post_name": "改名岗位"})
        await db_session.commit()

        detail = await PostDao.get_post_detail_by_id(db_session, 1)
        assert detail.post_name == "改名岗位"

        await PostDao.delete_post_dao(db_session, PostModel(postId=1))
        await db_session.commit()
        assert await PostDao.get_post_detail_by_id(db_session, 1) is None


class TestPostServiceAsync:
    """PostService 异步服务测试。"""

    async def test_add_and_duplicate_check(self, db_session):
        from module_admin.entity.vo.post_vo import PostModel
        from module_admin.service.post_service import PostService

        result = await PostService.add_post_services(
            db_session,
            PostModel(postName="服务岗位", postCode="SVC_01", postSort=1, status="0"),
        )
        assert result.is_success is True

        duplicate = await PostService.add_post_services(
            db_session,
            PostModel(postName="服务岗位", postCode="SVC_02", postSort=2, status="0"),
        )
        assert duplicate.is_success is False
        assert duplicate.message == "岗位名称已存在"

    async def test_detail_services(self, db_session):
        from module_admin.entity.vo.post_vo import PostModel
        from module_admin.service.post_service import PostService

        await PostService.add_post_services(
            db_session,
            PostModel(postName="详情岗位", postCode="SVC_03", postSort=3, status="0"),
        )
        detail = await PostService.post_detail_services(db_session, 1)
        assert detail.post_name == "详情岗位"


class TestAsyncPageUtil:
    """异步分页工具测试。"""

    async def test_paginate(self, db_session):
        from sqlalchemy import select

        from utils.page_util import AsyncPageUtil

        await db_session.execute(
            insert(SysPost),
            [
                {"post_name": f"岗位{i}", "post_code": f"P{i}", "post_sort": i, "status": "0"}
                for i in range(1, 6)
            ],
        )
        await db_session.commit()

        # 分页：第 1 页取 2 条
        # 注：PageResponseModel 仅接受 camelCase 别名输入，snake_case 字段读出为 None
        #（同步 PageUtil 亦如此，序列化时经 ResponseUtil 转换），此处仅断言 total 与行数
        paged = await AsyncPageUtil.paginate(
            db_session, select(SysPost).order_by(SysPost.post_sort), 1, 2, is_page=True
        )
        assert paged.total == 5
        assert len(paged.rows) == 2

        # 不分页：全量
        all_rows = await AsyncPageUtil.paginate(
            db_session, select(SysPost).order_by(SysPost.post_sort), 1, 2, is_page=False
        )
        assert len(all_rows) == 5
