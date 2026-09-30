from datetime import datetime, time

from sqlalchemy import delete, desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.dept_do import SysDept
from module_admin.entity.do.role_do import SysRole, SysRoleDept, SysRoleMenu
from module_admin.entity.vo.role_vo import RoleDeptModel, RoleMenuModel, RoleModel, RolePageQueryModel
from utils.page_util import AsyncPageUtil


class RoleDao:
    """
    角色管理模块数据库操作层（异步）
    """

    @classmethod
    async def get_role_by_name(cls, db: AsyncSession, role_name: str):
        """
        根据角色名获取在用角色信息
        :param db: 异步orm对象
        :param role_name: 角色名
        :return: 当前角色名的角色信息对象
        """
        stmt = (
            select(SysRole)
            .where(SysRole.status == 0, SysRole.del_flag == 0, SysRole.role_name == role_name)
            .order_by(desc(SysRole.create_time))
            .distinct()
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_role_by_info(cls, db: AsyncSession, role: RoleModel):
        """
        根据角色参数获取角色信息
        :param db: 异步orm对象
        :param role: 角色参数
        :return: 当前角色参数的角色信息对象
        """
        stmt = (
            select(SysRole)
            .where(
                SysRole.del_flag == 0,
                SysRole.role_name == role.role_name if role.role_name else True,
                SysRole.role_key == role.role_key if role.role_key else True,
            )
            .order_by(desc(SysRole.create_time))
            .distinct()
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_role_by_id(cls, db: Session, role_id: int):
        """
        根据角色id获取在用角色信息（会话类型自适应，注册默认角色校验等异步链路使用）
        :param db: orm对象（同步 Session 或 AsyncSession）
        :param role_id: 角色id
        :return: 当前角色id的角色信息对象
        """
        if isinstance(db, AsyncSession):
            stmt = select(SysRole).where(
                SysRole.role_id == role_id,
                SysRole.status == 0,
                SysRole.del_flag == 0,
            )
            return (await db.execute(stmt)).scalars().first()

        role_info = db.query(SysRole) \
            .filter(SysRole.role_id == role_id,
                    SysRole.status == 0,
                    SysRole.del_flag == 0) \
            .first()

        return role_info

    @classmethod
    async def get_role_detail_by_id(cls, db: AsyncSession, role_id: int):
        """
        根据role_id获取角色详细信息
        :param db: 异步orm对象
        :param role_id: 角色id
        :return: 当前role_id的角色信息对象
        """
        stmt = select(SysRole).where(SysRole.del_flag == 0, SysRole.role_id == role_id).distinct()
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_role_select_option_dao(cls, db: AsyncSession):
        """
        获取编辑页面对应的在用角色列表信息
        :param db: 异步orm对象
        :return: 角色列表信息
        """
        stmt = select(SysRole).where(SysRole.role_id != 1, SysRole.status == 0, SysRole.del_flag == 0)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_role_list(cls, db: AsyncSession, query_object: RolePageQueryModel, is_page: bool = False):
        """
        根据查询参数获取角色列表信息
        :param db: 异步orm对象
        :param query_object: 查询参数对象
        :param is_page: 是否开启分页
        :return: 角色列表信息对象
        """
        stmt = (
            select(SysRole)
            .where(
                SysRole.del_flag == 0,
                SysRole.role_name.like(f'%{query_object.role_name}%') if query_object.role_name else True,
                SysRole.role_key.like(f'%{query_object.role_key}%') if query_object.role_key else True,
                SysRole.status == query_object.status if query_object.status else True,
                SysRole.create_time.between(
                    datetime.combine(datetime.strptime(query_object.begin_time, '%Y-%m-%d'), time(00, 00, 00)),
                    datetime.combine(datetime.strptime(query_object.end_time, '%Y-%m-%d'), time(23, 59, 59)))
                if query_object.begin_time and query_object.end_time else True,
            )
            .order_by(SysRole.role_sort)
            .distinct()
        )
        role_list = await AsyncPageUtil.paginate(db, stmt, query_object.page_num, query_object.page_size, is_page)

        return role_list

    @classmethod
    async def add_role_dao(cls, db: AsyncSession, role: RoleModel):
        """
        新增角色数据库操作
        :param db: 异步orm对象
        :param role: 角色对象
        :return: 新增后的角色 orm 对象（含主键）
        """
        db_role = SysRole(**role.model_dump(exclude={'admin'}))
        db.add(db_role)
        await db.flush()

        return db_role

    @classmethod
    async def edit_role_dao(cls, db: AsyncSession, role: dict):
        """
        编辑角色数据库操作
        :param db: 异步orm对象
        :param role: 需要更新的角色字典
        :return:
        """
        await db.execute(update(SysRole).where(SysRole.role_id == role.get('role_id')).values(**role))

    @classmethod
    async def delete_role_dao(cls, db: AsyncSession, role: RoleModel):
        """
        删除角色数据库操作（逻辑删除）
        :param db: 异步orm对象
        :param role: 角色对象
        :return:
        """
        await db.execute(
            update(SysRole)
            .where(SysRole.role_id == role.role_id)
            .values(del_flag='2', update_by=role.update_by, update_time=role.update_time)
        )

    @classmethod
    async def get_role_menu_dao(cls, db: AsyncSession, role_id: int):
        """
        根据角色id获取角色菜单关联列表信息
        :param db: 异步orm对象
        :param role_id: 角色id
        :return: 角色菜单关联列表信息
        """
        stmt = select(SysRoleMenu).where(SysRoleMenu.role_id == role_id).distinct()
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_role_menu_dao(cls, db: AsyncSession, role_menu: RoleMenuModel):
        """
        新增角色菜单关联信息数据库操作
        :param db: 异步orm对象
        :param role_menu: 用户角色菜单关联对象
        :return:
        """
        db_role_menu = SysRoleMenu(**role_menu.model_dump())
        db.add(db_role_menu)

    @classmethod
    async def delete_role_menu_dao(cls, db: AsyncSession, role_menu: RoleMenuModel):
        """
        删除角色菜单关联信息数据库操作
        :param db: 异步orm对象
        :param role_menu: 角色菜单关联对象
        :return:
        """
        await db.execute(delete(SysRoleMenu).where(SysRoleMenu.role_id == role_menu.role_id))

    @classmethod
    async def get_role_dept_dao(cls, db: AsyncSession, role_id: int):
        """
        根据角色id获取角色部门关联列表信息（排除子部门已含祖先的重复展开）
        :param db: 异步orm对象
        :param role_id: 角色id
        :return: 角色部门关联列表信息
        """
        ancestor_exists = (
            select(1)
            .select_from(SysDept)
            .where(func.find_in_set(SysRoleDept.dept_id, SysDept.ancestors))
            .exists()
        )
        stmt = (
            select(SysRoleDept)
            .where(SysRoleDept.role_id == role_id, ~ancestor_exists)
            .distinct()
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_role_dept_dao(cls, db: AsyncSession, role_dept: RoleDeptModel):
        """
        新增角色部门关联信息数据库操作
        :param db: 异步orm对象
        :param role_dept: 用户角色部门关联对象
        :return:
        """
        db_role_dept = SysRoleDept(**role_dept.dict())
        db.add(db_role_dept)

    @classmethod
    async def delete_role_dept_dao(cls, db: AsyncSession, role_dept: RoleDeptModel):
        """
        删除角色部门关联信息数据库操作
        :param db: 异步orm对象
        :param role_dept: 角色部门关联对象
        :return:
        """
        await db.execute(delete(SysRoleDept).where(SysRoleDept.role_id == role_dept.role_id))
