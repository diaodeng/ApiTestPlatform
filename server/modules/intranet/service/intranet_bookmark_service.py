"""内网书签业务编排：个人书签 CRUD，站点关联校验。"""

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from modules.intranet.dao.intranet_bookmark_dao import IntranetBookmarkDao
from modules.intranet.dao.intranet_site_dao import IntranetSiteDao
from modules.intranet.entity.vo.intranet_vo import IntranetBookmarkResponseModel, IntranetBookmarkSaveModel
from utils.log_util import logger


class IntranetBookmarkError(Exception):
    """书签业务校验失败，message 面向用户展示。"""


class IntranetBookmarkService:
    """书签编排服务。"""

    @staticmethod
    async def list_bookmarks(db: AsyncSession, user_id: int) -> list[IntranetBookmarkResponseModel]:
        """查本人书签列表；关联站点时带出站点名（站点已删除则视为纯外链）。"""
        rows = await IntranetBookmarkDao.list_user_bookmarks(db, user_id)
        result: list[IntranetBookmarkResponseModel] = []
        for row in rows:
            site_name = None
            site_id_str = None
            if row.site_id:
                site = await IntranetSiteDao.get_site(db, row.site_id)
                if site:
                    site_id_str = str(row.site_id)
                    site_name = site.site_name
            result.append(
                IntranetBookmarkResponseModel(
                    bookmark_id=str(row.bookmark_id),
                    site_id=site_id_str,
                    site_name=site_name,
                    title=row.title,
                    url=row.url,
                    sort=row.sort,
                    update_time=row.update_time,
                )
            )
        return result

    @staticmethod
    async def save_bookmark(db: AsyncSession, model: IntranetBookmarkSaveModel, user_id: int, user_name: str) -> str:
        """新增/更新书签；bookmarkId 为空新增，否则更新（必须本人书签）。"""
        # 关联站点校验：个人站点仅归属人可关联；共享站点全员可关联
        if model.site_id:
            try:
                numeric_site_id = int(model.site_id)
            except (TypeError, ValueError) as exc:
                raise IntranetBookmarkError("站点ID格式错误") from exc
            site = await IntranetSiteDao.get_site(db, numeric_site_id)
            if not site or (site.owner_scope != "shared" and site.owner_user_id != user_id):
                raise IntranetBookmarkError("关联站点不存在或无权访问")

        if model.bookmark_id:
            bookmark = await IntranetBookmarkService._get_own_bookmark(db, model.bookmark_id, user_id)
            await IntranetBookmarkDao.update_bookmark(
                db,
                bookmark.bookmark_id,
                {
                    "site_id": int(model.site_id) if model.site_id else None,
                    "title": model.title,
                    "url": model.url,
                    "sort": model.sort,
                    "update_time": datetime.now(),
                },
            )
            await db.flush()
            await db.commit()
            logger.info(f"内网书签已更新: bookmark_id={bookmark.bookmark_id}，user={user_name}")
            return "更新成功"

        row = await IntranetBookmarkDao.add_bookmark(
            db,
            {
                "user_id": user_id,
                "site_id": int(model.site_id) if model.site_id else None,
                "title": model.title,
                "url": model.url,
                "sort": model.sort,
                "create_by": user_name,
            },
        )
        await db.flush()
        await db.commit()
        logger.info(f"内网书签已创建: bookmark_id={row.bookmark_id}，user={user_name}")
        return "创建成功"

    @staticmethod
    async def delete_bookmark(db: AsyncSession, bookmark_id: int, user_id: int, user_name: str) -> str:
        """删除本人书签（软删）。"""
        bookmark = await IntranetBookmarkService._get_own_bookmark(db, bookmark_id, user_id)
        await IntranetBookmarkDao.delete_bookmark(db, bookmark.bookmark_id)
        await db.flush()
        await db.commit()
        logger.info(f"内网书签已删除: bookmark_id={bookmark.bookmark_id}，user={user_name}")
        return "删除成功"

    @staticmethod
    async def _get_own_bookmark(db: AsyncSession, bookmark_id: str | int, user_id: int):
        """取本人书签；不存在或非本人所有统一报错。"""
        try:
            numeric_id = int(bookmark_id)
        except (TypeError, ValueError) as exc:
            raise IntranetBookmarkError("书签ID格式错误") from exc
        bookmark = await IntranetBookmarkDao.get_bookmark(db, numeric_id)
        if not bookmark or bookmark.user_id != user_id:
            raise IntranetBookmarkError("书签不存在或无权操作")
        return bookmark
