from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.user_2fa_do import SysUser2fa
from module_admin.entity.do.user_do import SysUser
from module_admin.entity.vo.user_2fa_vo import TwoFaUserPageQueryModel
from utils.page_util import AsyncPageUtil


class User2faDao:
    """
    用户二次认证绑定数据库操作层（异步）
    仅封装查询与持久化，不包含业务状态判断。
    """

    @classmethod
    async def get_user_2fa_by_user_id(cls, db: AsyncSession, user_id: int) -> SysUser2fa | None:
        """
        根据用户ID获取二次认证绑定记录
        :param db: 异步orm对象
        :param user_id: 用户ID
        :return: 绑定记录对象，不存在时返回None
        """
        return (
            await db.execute(select(SysUser2fa).where(SysUser2fa.user_id == user_id))
        ).scalars().first()

    @classmethod
    def get_user_2fa_by_user_id_sync(cls, db: Session, user_id: int) -> SysUser2fa | None:
        """
        根据用户ID获取二次认证绑定记录（同步链路，供登录鉴权依赖等同步场景使用）
        :param db: 同步orm对象
        :param user_id: 用户ID
        :return: 绑定记录对象，不存在时返回None
        """
        return db.query(SysUser2fa).filter(SysUser2fa.user_id == user_id).first()

    @classmethod
    async def add_user_2fa_dao(cls, db: AsyncSession, user_2fa: SysUser2fa) -> SysUser2fa:
        """
        新增用户二次认证绑定记录
        :param db: 异步orm对象
        :param user_2fa: 绑定记录对象
        :return: 新增后的绑定记录对象
        """
        db.add(user_2fa)
        await db.flush()
        return user_2fa

    @classmethod
    async def update_user_2fa_dao(cls, db: AsyncSession, user_id: int, update_data: dict):
        """
        按用户ID更新绑定记录字段
        :param db: 异步orm对象
        :param user_id: 用户ID
        :param update_data: 待更新字段字典
        """
        await db.execute(
            update(SysUser2fa)
            .where(SysUser2fa.user_id == user_id)
            .values(**update_data, update_time=datetime.now())
        )

    @classmethod
    async def delete_user_2fa_dao(cls, db: AsyncSession, user_id: int):
        """
        删除用户二次认证绑定记录（解绑）
        :param db: 异步orm对象
        :param user_id: 用户ID
        """
        await db.execute(delete(SysUser2fa).where(SysUser2fa.user_id == user_id))

    @classmethod
    async def get_user_2fa_page_list(
        cls, db: AsyncSession, query_object: TwoFaUserPageQueryModel, is_page: bool = False
    ):
        """
        获取用户二次认证绑定列表（联表用户信息，管理员端使用）
        :param db: 异步orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否开启分页
        :return: 分页数据对象或全量列表
        """
        stmt = (
            select(SysUser, SysUser2fa)
            .outerjoin(SysUser2fa, SysUser.user_id == SysUser2fa.user_id)
            .where(
                SysUser.del_flag == '0',
                SysUser.user_name.like(f'%{query_object.user_name}%') if query_object.user_name else True,
                SysUser2fa.method == query_object.method if query_object.method else True,
                SysUser2fa.status == query_object.status if query_object.status else True,
                # bound=True 时仅返回已绑定用户（已选择认证渠道，即关联表中渠道字段非空）
                SysUser2fa.method.isnot(None) if query_object.bound else True,
            )
            .order_by(SysUser.user_id)
        )
        return await AsyncPageUtil.paginate(db, stmt, query_object.page_num, query_object.page_size, is_page)
