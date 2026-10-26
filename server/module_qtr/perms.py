"""Agent 运行日志查看菜单与权限定义。"""

from common.permission.model import MenuConfig
from common.permission.registry import register_menu

# 权限标识：Agent（client_new）运行日志远程查看（收敛管理员/运维角色）
AGENT_LOG_PERM = "qtr:agentlog:view"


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
        "admin.monitor.agentlog",
        "客户端日志",
        "C",
        "admin.monitor",
        perm=AGENT_LOG_PERM,
        path="agentLog",
        component="monitor/agentLog/index",
        icon="el-icon-monitor",
        order=8,
        remark="Agent（client_new）运行日志远程查看菜单（清单/增量/搜索）",
    ),
)


def register() -> None:
    """
    注册 Agent 日志查看菜单与权限定义。
    :return: 无
    """
    for menu in MENU_DEFS:
        register_menu(menu)
