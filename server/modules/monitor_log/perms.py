"""服务端日志查看菜单与权限定义。"""

from common.permission.model import MenuConfig
from common.permission.registry import register_menu

# 权限标识：服务端日志查看（收敛管理员/运维角色）
MONITOR_LOG_PERM = "monitor:serverlog:view"
# 权限标识：App 日志查看（管理员查看用户上传的 App 运行日志）
APP_LOG_PERM = "qtr:applog:view"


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
    """构造菜单定义的统一模板，保持与 module_admin.perms 同构。"""
    return MenuConfig(
        key=key,
        name=name,
        menu_type=menu_type,
        parent_key=parent_key,
        perm=perm,
        path=path,
        component=component,
        query="",
        icon=icon,
        order=order,
        is_frame=1,
        is_cache=0,
        visible="0",
        status="0",
        remark=remark,
    )


MENU_DEFS: tuple[MenuConfig, ...] = (
    _menu(
        "admin.monitor.serverlog",
        "服务端日志",
        "C",
        "admin.monitor",
        perm=MONITOR_LOG_PERM,
        path="serverLog",
        component="monitor/serverLog/index",
        icon="el-icon-memo",
        order=7,
        remark="服务端运行日志查看菜单（分页/搜索/实时）",
    ),
    _menu(
        "admin.monitor.applog",
        "App日志",
        "C",
        "admin.monitor",
        perm=APP_LOG_PERM,
        path="appLog",
        component="monitor/appLog/index",
        icon="el-icon-cellphone",
        order=9,
        remark="App 运行日志查看菜单（用户授权上传后可远程查看）",
    ),
)


def register() -> None:
    """
    注册服务端日志查看菜单与权限定义。
    :return: 无
    """
    for menu in MENU_DEFS:
        register_menu(menu)
