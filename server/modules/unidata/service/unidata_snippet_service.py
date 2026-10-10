"""大数据查询常用 SQL 片段服务：保存、列表（只看自己/查看所有）、编辑、删除。

归属以当前登录账号（sys_user.user_name）为准：默认只看自己保存的，scope=all
时全员可见但仅创建人能编辑/删除。
"""
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.dao.unidata_snippet_dao import UnidataSnippetDao
from modules.unidata.entity.vo.unidata_vo import (
    UnidataSqlSnippetModel,
    UnidataSqlSnippetSaveModel,
)
from utils.log_util import logger

_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


class UnidataSnippetService:
    """常用 SQL 片段业务编排入口。"""

    @classmethod
    async def list_snippets(cls, db: AsyncSession, owner: str, scope: str) -> list[UnidataSqlSnippetModel]:
        """列出常用 SQL。

        :param owner: 当前登录账号（归属依据，同时用于 owner 标记）
        :param scope: mine（仅自己）/ all（全部用户）；其他值按 mine 处理
        """
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        normalized_scope = "all" if scope == "all" else "mine"
        rows = await UnidataSnippetDao.list_snippets(db, None if normalized_scope == "all" else owner)
        result = [
            UnidataSqlSnippetModel(
                snippet_id=str(row.snippet_id),
                snippet_name=row.snippet_name,
                sql=row.sql_text,
                remark=row.remark or "",
                creator=row.create_by or "",
                create_time=row.create_time.strftime(_TIME_FORMAT) if row.create_time else "",
                owner=(row.create_by or "") == owner,
            )
            for row in rows
        ]
        logger.info(f"已获取大数据查询常用 SQL: owner={owner} scope={normalized_scope} count={len(result)}")
        return result

    @classmethod
    async def create_snippet(cls, db: AsyncSession, owner: str, model: UnidataSqlSnippetSaveModel) -> str:
        """保存常用 SQL，返回新片段 ID（字符串化）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        row = await UnidataSnippetDao.add_snippet(
            db,
            {
                "snippet_name": model.snippet_name.strip(),
                "sql_text": model.sql,
                "remark": model.remark.strip(),
                "create_by": owner,
                "create_time": datetime.now(),
                "update_time": datetime.now(),
            },
        )
        await db.commit()
        logger.info(f"已保存大数据查询常用 SQL: owner={owner} id={row.snippet_id} name={model.snippet_name.strip()}")
        return str(row.snippet_id)

    @classmethod
    async def update_snippet(
        cls, db: AsyncSession, owner: str, snippet_id: int, model: UnidataSqlSnippetSaveModel
    ) -> None:
        """编辑常用 SQL（仅创建人可改）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        row = await UnidataSnippetDao.get_snippet(db, snippet_id)
        if row is None:
            raise ValueError(f"常用 SQL 不存在或已删除：{snippet_id}")
        if row.create_by != owner:
            raise ValueError("只能编辑自己保存的常用 SQL")
        updated = await UnidataSnippetDao.update_snippet(
            db,
            snippet_id,
            {
                "snippet_name": model.snippet_name.strip(),
                "sql_text": model.sql,
                "remark": model.remark.strip(),
                "update_time": datetime.now(),
            },
        )
        if not updated:
            raise ValueError(f"常用 SQL 不存在或已删除：{snippet_id}")
        await db.commit()
        logger.info(f"已更新大数据查询常用 SQL: owner={owner} id={snippet_id}")

    @classmethod
    async def remove_snippet(cls, db: AsyncSession, owner: str, snippet_id: int) -> None:
        """删除常用 SQL（软删，仅创建人可删）。"""
        if not owner:
            raise ValueError("无法识别当前登录用户，请重新登录后再试")
        row = await UnidataSnippetDao.get_snippet(db, snippet_id)
        if row is None:
            raise ValueError(f"常用 SQL 不存在或已删除：{snippet_id}")
        if row.create_by != owner:
            raise ValueError("只能删除自己保存的常用 SQL")
        await UnidataSnippetDao.delete_snippet(db, snippet_id)
        await db.commit()
        logger.info(f"已删除大数据查询常用 SQL: owner={owner} id={snippet_id}")
