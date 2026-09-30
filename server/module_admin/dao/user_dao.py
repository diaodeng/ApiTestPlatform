from datetime import datetime, time

from sqlalchemy import and_, delete, desc, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.dept_do import SysDept
from module_admin.entity.do.menu_do import SysMenu
from module_admin.entity.do.post_do import SysPost
from module_admin.entity.do.role_do import SysRole, SysRoleMenu
from module_admin.entity.do.user_do import SysUser, SysUserPost, SysUserRole
from module_admin.entity.vo.common_vo import DataScopeExpr
from module_admin.entity.vo.user_vo import (
    UserModel,
    UserPageQueryModel,
    UserPostModel,
    UserRoleModel,
    UserRolePageQueryModel,
    UserRoleQueryModel,
)
from utils.page_util import AsyncPageUtil


class UserDao:
    """
    用户管理模块数据库操作层（异步）
    """

    @classmethod
    async def get_user_by_id(cls, db: Session, user_id: int):
        """
        根据user_id获取用户信息（全局鉴权热路径，会话类型自适应）
        :param db: orm对象（同步 Session 或 AsyncSession）
        :param user_id: 用户id
        :return: 当前user_id的用户信息对象
        """
        if isinstance(db, AsyncSession):
            return await cls._get_user_by_id_async(db, user_id)
        return cls._get_user_by_id_sync(db, user_id)

    @classmethod
    def _get_user_by_id_sync(cls, db: Session, user_id: int):
        """
        同步会话实现：保持原 query 语义。
        :param db: 同步orm对象
        :param user_id: 用户id
        :return: 当前user_id的用户信息对象
        """
        query_user_basic_info = db.query(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
            .distinct().first()
        query_user_dept_info = db.query(SysDept).select_from(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
            .join(SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0)) \
            .distinct().first()
        query_user_role_info = db.query(SysRole).select_from(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
            .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id) \
            .join(SysRole, and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0)) \
            .distinct().all()
        query_user_post_info = db.query(SysPost).select_from(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
            .outerjoin(SysUserPost, SysUser.user_id == SysUserPost.user_id) \
            .join(SysPost, and_(SysUserPost.post_id == SysPost.post_id, SysPost.status == 0)) \
            .distinct().all()
        role_id_list = [item.role_id for item in query_user_role_info]
        if 1 in role_id_list:
            query_user_menu_info = db.query(SysMenu) \
                .filter(SysMenu.status == 0) \
                .distinct().all()
        else:
            query_user_menu_info = db.query(SysMenu).select_from(SysUser) \
                .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
                .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id) \
                .outerjoin(
                    SysRole, and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0)
                ) \
                .outerjoin(SysRoleMenu, SysRole.role_id == SysRoleMenu.role_id) \
                .join(SysMenu, and_(SysRoleMenu.menu_id == SysMenu.menu_id, SysMenu.status == 0)) \
                .order_by(SysMenu.order_num) \
                .distinct().all()

        results = {
            'user_basic_info': query_user_basic_info,
            'user_dept_info': query_user_dept_info,
            'user_role_info': query_user_role_info,
            'user_post_info': query_user_post_info,
            'user_menu_info': query_user_menu_info
        }

        return results

    @classmethod
    async def _get_user_by_id_async(cls, db: AsyncSession, user_id: int):
        """
        异步会话实现：select 语句等价改写，语义与同步版一致。
        :param db: 异步orm对象
        :param user_id: 用户id
        :return: 当前user_id的用户信息对象
        """
        user_cond = (SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id)

        query_user_basic_info = (
            (await db.execute(select(SysUser).where(*user_cond).distinct())).scalars().first()
        )
        query_user_dept_info = (
            (
                await db.execute(
                    select(SysDept)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .join(
                        SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0)
                    )
                    .distinct()
                )
            )
            .scalars()
            .first()
        )
        query_user_role_info = (
            (
                await db.execute(
                    select(SysRole)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
                    .join(
                        SysRole,
                        and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0),
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        query_user_post_info = (
            (
                await db.execute(
                    select(SysPost)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .outerjoin(SysUserPost, SysUser.user_id == SysUserPost.user_id)
                    .join(SysPost, and_(SysUserPost.post_id == SysPost.post_id, SysPost.status == 0))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        role_id_list = [item.role_id for item in query_user_role_info]
        if 1 in role_id_list:
            query_user_menu_info = (
                (await db.execute(select(SysMenu).where(SysMenu.status == 0).distinct())).scalars().all()
            )
        else:
            query_user_menu_info = (
                (
                    await db.execute(
                        select(SysMenu)
                        .select_from(SysUser)
                        .where(*user_cond)
                        .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
                        .outerjoin(
                            SysRole,
                            and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0),
                        )
                        .outerjoin(SysRoleMenu, SysRole.role_id == SysRoleMenu.role_id)
                        .join(SysMenu, and_(SysRoleMenu.menu_id == SysMenu.menu_id, SysMenu.status == 0))
                        .order_by(SysMenu.order_num)
                        .distinct()
                    )
                )
                .scalars()
                .all()
            )

        results = {
            'user_basic_info': query_user_basic_info,
            'user_dept_info': query_user_dept_info,
            'user_role_info': query_user_role_info,
            'user_post_info': query_user_post_info,
            'user_menu_info': query_user_menu_info
        }

        return results

    @classmethod
    async def get_user_by_name(cls, db: Session, user_name: str):
        """
        根据用户名获取用户信息（会话类型自适应）
        :param db: orm对象（同步 Session 或 AsyncSession）
        :param user_name: 用户名
        :return: 当前用户名的用户信息对象
        """
        if isinstance(db, AsyncSession):
            stmt = (
                select(SysUser)
                .where(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_name == user_name)
                .order_by(desc(SysUser.create_time))
                .distinct()
            )
            return (await db.execute(stmt)).scalars().first()

        query_user_info = db.query(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_name == user_name) \
            .order_by(desc(SysUser.create_time)).distinct().first()

        return query_user_info

    @classmethod
    def get_user_basic_by_id(cls, db: Session, user_id: int):
        """
        根据user_id获取用户基本信息（同步轻量查询，供密码校验等简单场景）
        :param db: 同步orm对象
        :param user_id: 用户id
        :return: 用户基本信息对象，不存在时返回None
        """
        query_user_info = db.query(SysUser) \
            .filter(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id) \
            .distinct().first()

        return query_user_info


    @classmethod
    async def get_user_basic_by_id_async(cls, db: AsyncSession, user_id: int):
        """
        根据user_id获取用户基本信息（异步主方法，供密码校验等简单场景，语义与同步版一致）。
        :param db: 异步orm对象
        :param user_id: 用户id
        :return: 用户基本信息对象，不存在时返回None
        """
        stmt = (
            select(SysUser)
            .where(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id)
            .limit(1)
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_user_by_info(cls, db: AsyncSession, user: UserModel):
        """
        根据用户参数获取用户信息
        :param db: 异步orm对象
        :param user: 用户参数对象
        :return: 当前用户的用户信息对象
        """
        query_user_info = (
            await db.execute(
                select(SysUser)
                .where(
                    SysUser.del_flag == 0,
                    SysUser.user_name == user.user_name,
                )
                .order_by(desc(SysUser.create_time))
                .distinct()
            )
        ).scalars().first()

        return query_user_info

    @classmethod
    async def get_user_detail_by_id(cls, db: AsyncSession, user_id: int):
        """
        根据user_id获取用户详细信息
        :param db: 异步orm对象
        :param user_id: 用户id
        :return: 当前user_id的用户信息对象
        """
        user_cond = (SysUser.del_flag == 0, SysUser.user_id == user_id)

        query_user_basic_info = (
            (await db.execute(select(SysUser).where(*user_cond).distinct())).scalars().first()
        )
        query_user_dept_info = (
            (
                await db.execute(
                    select(SysDept)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .join(SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0))
                    .distinct()
                )
            )
            .scalars()
            .first()
        )
        query_user_role_info = (
            (
                await db.execute(
                    select(SysRole)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
                    .join(
                        SysRole,
                        and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0),
                    )
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        query_user_post_info = (
            (
                await db.execute(
                    select(SysPost)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .outerjoin(SysUserPost, SysUser.user_id == SysUserPost.user_id)
                    .join(SysPost, and_(SysUserPost.post_id == SysPost.post_id, SysPost.status == 0))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        query_user_menu_info = (
            (
                await db.execute(
                    select(SysMenu)
                    .select_from(SysUser)
                    .where(*user_cond)
                    .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
                    .outerjoin(
                        SysRole,
                        and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0),
                    )
                    .outerjoin(SysRoleMenu, SysRole.role_id == SysRoleMenu.role_id)
                    .join(SysMenu, and_(SysRoleMenu.menu_id == SysMenu.menu_id, SysMenu.status == 0))
                    .distinct()
                )
            )
            .scalars()
            .all()
        )
        results = {
            'user_basic_info': query_user_basic_info,
            'user_dept_info': query_user_dept_info,
            'user_role_info': query_user_role_info,
            'user_post_info': query_user_post_info,
            'user_menu_info': query_user_menu_info
        }

        return results

    @classmethod
    async def get_user_list(
        cls,
        db: AsyncSession,
        query_object: UserPageQueryModel,
        data_scope_sql: DataScopeExpr,
        is_page: bool = False,
    ):
        """
        根据查询参数获取用户列表信息
        :param db: 异步orm对象
        :param query_object: 查询参数对象
        :param data_scope_sql: 数据权限对应的查询sql语句
        :param is_page: 是否开启分页
        :return: 用户列表信息对象
        """
        dept_subq = select(SysDept.dept_id).where(func.find_in_set(query_object.dept_id, SysDept.ancestors))
        stmt = (
            select(SysUser, SysDept)
            .where(
                SysUser.del_flag == 0,
                or_(
                    SysUser.dept_id == query_object.dept_id,
                    SysUser.dept_id.in_(dept_subq),
                )
                if query_object.dept_id
                else True,
                SysUser.user_name.like(f'%{query_object.user_name}%') if query_object.user_name else True,
                SysUser.nick_name.like(f'%{query_object.nick_name}%') if query_object.nick_name else True,
                SysUser.email.like(f'%{query_object.email}%') if query_object.email else True,
                SysUser.phonenumber.like(f'%{query_object.phonenumber}%') if query_object.phonenumber else True,
                SysUser.status == query_object.status if query_object.status else True,
                SysUser.sex == query_object.sex if query_object.sex else True,
                SysUser.create_time.between(
                    datetime.combine(datetime.strptime(query_object.begin_time, '%Y-%m-%d'), time(00, 00, 00)),
                    datetime.combine(datetime.strptime(query_object.end_time, '%Y-%m-%d'), time(23, 59, 59)))
                if query_object.begin_time and query_object.end_time else True,
                data_scope_sql,
            )
            .outerjoin(SysDept, and_(SysUser.dept_id == SysDept.dept_id, SysDept.status == 0, SysDept.del_flag == 0))
            .distinct()
        )
        user_list = await AsyncPageUtil.paginate(db, stmt, query_object.page_num, query_object.page_size, is_page)

        return user_list

    @classmethod
    async def add_user_dao(cls, db: AsyncSession, user: UserModel):
        """
        新增用户数据库操作
        :param db: 异步orm对象
        :param user: 用户对象
        :return: 新增后的用户 orm 对象（含主键）
        """
        db_user = SysUser(**user.model_dump(exclude={'admin'}))
        db.add(db_user)
        await db.flush()

        return db_user

    @classmethod
    async def edit_user_dao(cls, db: AsyncSession, user: dict):
        """
        编辑用户数据库操作
        :param db: 异步orm对象
        :param user: 需要更新的用户字典
        :return:
        """
        await db.execute(update(SysUser).where(SysUser.user_id == user.get('user_id')).values(**user))

    @classmethod
    async def delete_user_dao(cls, db: AsyncSession, user: UserModel):
        """
        删除用户数据库操作（逻辑删除）
        :param db: 异步orm对象
        :param user: 用户对象
        :return:
        """
        await db.execute(
            update(SysUser)
            .where(SysUser.user_id == user.user_id)
            .values(del_flag='2', update_by=user.update_by, update_time=user.update_time)
        )

    @classmethod
    async def get_user_role_allocated_list_by_user_id(cls, db: AsyncSession, query_object: UserRoleQueryModel):
        """
        根据用户id获取用户已分配的角色列表信息数据库操作
        :param db: 异步orm对象
        :param query_object: 用户角色查询对象
        :return: 用户已分配的角色列表信息
        """
        allocated_subq = select(SysUserRole.role_id).where(SysUserRole.user_id == query_object.user_id)
        stmt = (
            select(SysRole)
            .where(
                SysRole.del_flag == 0,
                SysRole.role_id != 1,
                SysRole.role_name == query_object.role_name if query_object.role_name else True,
                SysRole.role_key == query_object.role_key if query_object.role_key else True,
                SysRole.role_id.in_(allocated_subq),
            )
            .distinct()
        )
        allocated_role_list = (await db.execute(stmt)).scalars().all()

        return allocated_role_list

    @classmethod
    async def get_user_role_allocated_list_by_role_id(
        cls,
        db: AsyncSession,
        query_object: UserRolePageQueryModel,
        is_page: bool = False,
    ):
        """
        根据角色id获取已分配的用户列表信息
        :param db: 异步orm对象
        :param query_object: 用户角色查询对象
        :param is_page: 是否开启分页
        :return: 角色已分配的用户列表信息
        """
        allocated_subq = select(SysUserRole.user_id).where(SysUserRole.role_id == query_object.role_id)
        stmt = (
            select(SysUser)
            .where(
                SysUser.del_flag == 0,
                SysUser.user_id != 1,
                SysUser.user_name == query_object.user_name if query_object.user_name else True,
                SysUser.phonenumber == query_object.phonenumber if query_object.phonenumber else True,
                SysUser.user_id.in_(allocated_subq),
            )
            .distinct()
        )
        allocated_user_list = await AsyncPageUtil.paginate(
            db, stmt, query_object.page_num, query_object.page_size, is_page
        )

        return allocated_user_list

    @classmethod
    async def get_user_role_unallocated_list_by_role_id(
        cls,
        db: AsyncSession,
        query_object: UserRolePageQueryModel,
        is_page: bool = False,
    ):
        """
        根据角色id获取未分配的用户列表信息
        :param db: 异步orm对象
        :param query_object: 用户角色查询对象
        :param is_page: 是否开启分页
        :return: 角色未分配的用户列表信息
        """
        allocated_subq = select(SysUserRole.user_id).where(SysUserRole.role_id == query_object.role_id)
        stmt = (
            select(SysUser)
            .where(
                SysUser.del_flag == 0,
                SysUser.user_id != 1,
                SysUser.user_name == query_object.user_name if query_object.user_name else True,
                SysUser.phonenumber == query_object.phonenumber if query_object.phonenumber else True,
                ~SysUser.user_id.in_(allocated_subq),
            )
            .distinct()
        )
        unallocated_user_list = await AsyncPageUtil.paginate(
            db, stmt, query_object.page_num, query_object.page_size, is_page
        )

        return unallocated_user_list

    @classmethod
    async def add_user_role_dao(cls, db: AsyncSession, user_role: UserRoleModel):
        """
        新增用户角色关联信息数据库操作
        :param db: 异步orm对象
        :param user_role: 用户角色关联对象
        :return:
        """
        db_user_role = SysUserRole(**user_role.model_dump())
        db.add(db_user_role)

    @classmethod
    async def delete_user_role_dao(cls, db: AsyncSession, user_role: UserRoleModel):
        """
        删除用户角色关联信息数据库操作
        :param db: 异步orm对象
        :param user_role: 用户角色关联对象
        :return:
        """
        await db.execute(delete(SysUserRole).where(SysUserRole.user_id == user_role.user_id))

    @classmethod
    async def delete_user_role_by_user_and_role_dao(cls, db: AsyncSession, user_role: UserRoleModel):
        """
        根据用户id及角色id删除用户角色关联信息数据库操作
        :param db: 异步orm对象
        :param user_role: 用户角色关联对象
        :return:
        """
        await db.execute(
            delete(SysUserRole).where(
                SysUserRole.user_id == user_role.user_id,
                SysUserRole.role_id == user_role.role_id if user_role.role_id else True,
            )
        )

    @classmethod
    async def get_user_role_detail(cls, db: AsyncSession, user_role: UserRoleModel):
        """
        根据用户角色关联获取用户角色关联详细信息
        :param db: 异步orm对象
        :param user_role: 用户角色关联对象
        :return: 用户角色关联信息
        """
        stmt = (
            select(SysUserRole)
            .where(SysUserRole.user_id == user_role.user_id, SysUserRole.role_id == user_role.role_id)
            .distinct()
        )
        user_role_info = (await db.execute(stmt)).scalars().first()

        return user_role_info

    @classmethod
    async def add_user_post_dao(cls, db: AsyncSession, user_post: UserPostModel):
        """
        新增用户岗位关联信息数据库操作
        :param db: 异步orm对象
        :param user_post: 用户岗位关联对象
        :return:
        """
        db_user_post = SysUserPost(**user_post.model_dump())
        db.add(db_user_post)

    @classmethod
    async def delete_user_post_dao(cls, db: AsyncSession, user_post: UserPostModel):
        """
        删除用户岗位关联信息数据库操作
        :param db: 异步orm对象
        :param user_post: 用户岗位关联对象
        :return:
        """
        await db.execute(delete(SysUserPost).where(SysUserPost.user_id == user_post.user_id))

    @classmethod
    async def get_user_dept_info(cls, db: AsyncSession, dept_id: int):
        """
        根据部门id获取部门基本信息
        :param db: 异步orm对象
        :param dept_id: 部门id
        :return: 部门信息对象
        """
        stmt = select(SysDept).where(
            SysDept.dept_id == dept_id,
            SysDept.status == 0,
            SysDept.del_flag == 0,
        )
        dept_basic_info = (await db.execute(stmt)).scalars().first()
        return dept_basic_info
