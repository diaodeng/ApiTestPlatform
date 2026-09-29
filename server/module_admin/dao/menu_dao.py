from sqlalchemy import and_, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from module_admin.entity.do.menu_do import SysMenu
from module_admin.entity.do.role_do import SysRole, SysRoleMenu
from module_admin.entity.do.user_do import SysUser, SysUserRole
from module_admin.entity.vo.menu_vo import MenuModel, MenuQueryModel


class MenuDao:
    """
    菜单管理模块数据库操作层（异步）
    """

    @classmethod
    async def get_menu_detail_by_id(cls, db: AsyncSession, menu_id: int):
        """
        根据菜单id获取菜单详细信息
        :param db: 异步orm对象
        :param menu_id: 菜单id
        :return: 菜单信息对象
        """
        stmt = select(SysMenu).where(SysMenu.menu_id == menu_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_menu_detail_by_info(cls, db: AsyncSession, menu: MenuModel):
        """
        根据菜单参数获取菜单信息
        :param db: 异步orm对象
        :param menu: 菜单参数对象
        :return: 菜单信息对象
        """
        stmt = select(SysMenu).where(
            SysMenu.parent_id == menu.parent_id if menu.parent_id else True,
            SysMenu.menu_name == menu.menu_name if menu.menu_name else True,
            SysMenu.menu_type == menu.menu_type if menu.menu_type else True,
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_menu_list_for_tree(cls, db: AsyncSession, user_id: int, role: list):
        """
        根据角色信息获取所有在用菜单列表信息
        :param db: 异步orm对象
        :param user_id: 用户id
        :param role: 用户角色列表信息
        :return: 菜单列表信息
        """
        role_id_list = [item.role_id for item in role]
        if 1 in role_id_list:
            stmt = (
                select(SysMenu)
                .where(SysMenu.status == 0)
                .order_by(SysMenu.order_num)
                .distinct()
            )
            return (await db.execute(stmt)).scalars().all()

        stmt = (
            select(SysMenu)
            .select_from(SysUser)
            .where(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id)
            .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
            .outerjoin(
                SysRole, and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0)
            )
            .outerjoin(SysRoleMenu, SysRole.role_id == SysRoleMenu.role_id)
            .join(SysMenu, and_(SysRoleMenu.menu_id == SysMenu.menu_id, SysMenu.status == 0))
            .order_by(SysMenu.order_num)
            .distinct()
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_menu_list(cls, db: AsyncSession, page_object: MenuQueryModel, user_id: int, role: list):
        """
        根据查询参数获取菜单列表信息
        :param db: 异步orm对象
        :param page_object: 不分页查询参数对象
        :param user_id: 用户id
        :param role: 用户角色列表
        :return: 菜单列表信息对象
        """
        role_id_list = [item.role_id for item in role]
        if 1 in role_id_list:
            stmt = (
                select(SysMenu)
                .where(
                    SysMenu.status == page_object.status if page_object.status else True,
                    SysMenu.menu_name.like(f'%{page_object.menu_name}%') if page_object.menu_name else True,
                )
                .order_by(SysMenu.order_num)
                .distinct()
            )
            return (await db.execute(stmt)).scalars().all()

        stmt = (
            select(SysMenu)
            .select_from(SysUser)
            .where(SysUser.status == 0, SysUser.del_flag == 0, SysUser.user_id == user_id)
            .outerjoin(SysUserRole, SysUser.user_id == SysUserRole.user_id)
            .outerjoin(
                SysRole, and_(SysUserRole.role_id == SysRole.role_id, SysRole.status == 0, SysRole.del_flag == 0)
            )
            .outerjoin(SysRoleMenu, SysRole.role_id == SysRoleMenu.role_id)
            .join(
                SysMenu,
                and_(
                    SysRoleMenu.menu_id == SysMenu.menu_id,
                    SysMenu.status == page_object.status if page_object.status else True,
                    SysMenu.menu_name.like(f'%{page_object.menu_name}%') if page_object.menu_name else True,
                ),
            )
            .order_by(SysMenu.order_num)
            .distinct()
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_menu_dao(cls, db: AsyncSession, menu: MenuModel):
        """
        新增菜单数据库操作
        :param db: 异步orm对象
        :param menu: 菜单对象
        :return: 新增后的菜单 orm 对象（含主键）
        """
        db_menu = SysMenu(**menu.model_dump())
        db.add(db_menu)
        await db.flush()

        return db_menu

    @classmethod
    async def edit_menu_dao(cls, db: AsyncSession, menu: dict):
        """
        编辑菜单数据库操作
        :param db: 异步orm对象
        :param menu: 需要更新的菜单字典
        :return:
        """
        await db.execute(update(SysMenu).where(SysMenu.menu_id == menu.get('menu_id')).values(**menu))

    @classmethod
    async def delete_menu_dao(cls, db: AsyncSession, menu: MenuModel):
        """
        删除菜单数据库操作
        :param db: 异步orm对象
        :param menu: 菜单对象
        :return:
        """
        await db.execute(delete(SysMenu).where(SysMenu.menu_id == menu.menu_id))
