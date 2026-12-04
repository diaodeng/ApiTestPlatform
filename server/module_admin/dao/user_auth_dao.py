from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.user_auth_do import SysUserAuth
from module_admin.entity.do.user_do import SysUser


class UserAuthDao:
    """
    用户三方登录绑定数据访问层：只封装查询与持久化，不做登录状态机判断
    """

    @classmethod
    async def get_auth_by_id(cls, db: AsyncSession, auth_id: int):
        """
        按绑定ID查询绑定记录
        :param db: 异步orm对象
        :param auth_id: 绑定ID
        :return: 绑定记录对象，不存在时返回None
        """
        stmt = select(SysUserAuth).where(SysUserAuth.id == auth_id).limit(1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_auth_by_openid(cls, db: AsyncSession, auth_type: str, open_id: str):
        """
        按渠道与三方身份标识查询绑定记录（登录与绑定链路的核心查重）
        :param db: 异步orm对象
        :param auth_type: 渠道类型
        :param open_id: 三方身份标识
        :return: 绑定记录对象，不存在时返回None
        """
        stmt = (
            select(SysUserAuth)
            .where(SysUserAuth.auth_type == auth_type, SysUserAuth.open_id == open_id)
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_auth_list_by_user_id(cls, db: AsyncSession, user_id: int) -> list[SysUserAuth]:
        """
        查询用户全部三方绑定记录
        :param db: 异步orm对象
        :param user_id: 用户ID
        :return: 绑定记录列表
        """
        stmt = select(SysUserAuth).where(SysUserAuth.user_id == user_id).order_by(SysUserAuth.create_time.desc())
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_active_user_by_email(cls, db: AsyncSession, email: str):
        """
        按邮箱查询正常状态的系统账号（首次扫码登录的 email 匹配链路）
        匹配口径与工单群成员软关联一致：小写比对、del_flag=0、status=0；
        多命中时取 user_id 最小者（与群成员匹配策略对齐）
        :param db: 异步orm对象
        :param email: 邮箱地址
        :return: 系统用户对象，无命中时返回None
        """
        stmt = (
            select(SysUser)
            .where(
                SysUser.del_flag == 0,
                SysUser.status == 0,
                SysUser.email.isnot(None),
                SysUser.email != '',
            )
            .order_by(SysUser.user_id.asc())
        )
        rows = (await db.execute(stmt)).scalars().all()
        matched = [row for row in rows if str(row.email or '').strip().lower() == email.strip().lower()]
        return matched[0] if matched else None

    @classmethod
    async def add_user_auth_dao(cls, db: AsyncSession, user_auth: SysUserAuth) -> SysUserAuth:
        """
        新增三方绑定记录
        :param db: 异步orm对象
        :param user_auth: 绑定实体对象
        :return: 已写入的绑定实体对象
        """
        db.add(user_auth)
        await db.flush()
        await db.refresh(user_auth)
        return user_auth

    @classmethod
    async def delete_user_auth_dao(cls, db: AsyncSession, user_auth: SysUserAuth) -> None:
        """
        删除三方绑定记录（物理删除，绑定关系无历史保留诉求）
        :param db: 异步orm对象
        :param user_auth: 绑定实体对象
        """
        await db.delete(user_auth)
        await db.flush()


def build_user_auth_entity(
    user_id: int,
    auth_type: str,
    open_id: str,
    nick_name: str,
    remark: str = '',
    union_id: str = '',
) -> SysUserAuth:
    """
    构造三方绑定实体对象（统一 create_time/update_time 赋值口径）
    :param user_id: 用户ID
    :param auth_type: 渠道类型
    :param open_id: 三方身份标识
    :param nick_name: 三方侧昵称快照
    :param remark: 备注
    :param union_id: 三方跨应用唯一标识（飞书渠道写入，其余渠道留空）
    :return: 绑定实体对象
    """
    now = datetime.now()
    return SysUserAuth(
        user_id=user_id,
        auth_type=auth_type,
        open_id=open_id,
        union_id=union_id or '',
        nick_name=nick_name or '',
        create_time=now,
        update_time=now,
        remark=remark,
    )
