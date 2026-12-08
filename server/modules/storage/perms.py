"""数据存储配置模块权限与菜单定义。

「数据存储配置」是跨业务通用能力（当前消费方：大数据导数），菜单暂时挂在
「大数据」目录下便于查找（order=4，排在导数任务之后）；后续其他业务接入时
可整体迁移到系统管理目录（只动 parent_key，权限码不变）。
"""
from common.permission.model import MenuConfig
from common.permission.registry import register_menu


def _menu(
    key: str,
    name: str,
    menu_type: str,
    parent_key: str | None = None,
    *,
    perm: str = "",
    path: str = "",
    component: str = "",
    icon: str = "#",
    order: int = 1,
    remark: str = "",
) -> MenuConfig:
    """构建菜单配置，公共字段取项目默认值。"""
    return MenuConfig(
        key=key,
        name=name,
        menu_type=menu_type,
        parent_key=parent_key,
        perm=perm,
        path=path,
        component=component,
        icon=icon,
        order=order,
        remark=remark,
    )


MENU_DEFS: tuple[MenuConfig, ...] = (
    _menu(
        "storage.page",
        "数据存储配置",
        "C",
        "unidata.root",
        perm="storage:config:list",
        path="storage-config",
        component="storage/index",
        icon="el-icon-coin",
        order=4,
        remark="通用数据存放渠道配置（SFTP 等），供大数据导数等业务选择",
    ),
    _menu("storage.config.add", "存储配置新增", "F", "storage.page", perm="storage:config:add", order=1),
    _menu("storage.config.edit", "存储配置编辑", "F", "storage.page", perm="storage:config:edit", order=2),
    _menu("storage.config.delete", "存储配置删除", "F", "storage.page", perm="storage:config:delete", order=3),
    _menu("storage.config.test", "存储配置测试连接", "F", "storage.page", perm="storage:config:test", order=4),
)


def register() -> None:
    """把本模块的菜单与权限注册进全局注册表。"""
    for menu in MENU_DEFS:
        register_menu(menu)
