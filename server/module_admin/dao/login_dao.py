from sqlalchemy import and_, select

from module_admin.entity.do.dept_do import SysDept
from module_admin.entity.do.user_do import SysUser


async def login_by_account(db, user_name: str):
    """
    根据用户名查询用户信息（会话类型自适应：AsyncSession 走 select 异步实现，
    同步 Session 保留原 query 语义——供未迁移域的同步链路过渡使用）
    :param db: orm对象（同步或异步）
    :param user_name: 用户名
    :return: 用户对象
    """
    from sqlalchemy.ext.asyncio import AsyncSession as _AsyncSession

    if isinstance(db, _AsyncSession):
        stmt = (
            select(SysUser, SysDept)
            .where(SysUser.user_name == user_name, SysUser.del_flag == '0')
            .outerjoin(SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0))
            .distinct()
        )
        result = await db.execute(stmt)
        return result.first()

    user = db.query(SysUser, SysDept)\
        .filter(SysUser.user_name == user_name, SysUser.del_flag == '0') \
        .outerjoin(SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0)) \
        .distinct() \
        .first()

    return user
