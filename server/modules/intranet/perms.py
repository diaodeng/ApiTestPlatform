"""内网工具箱菜单与权限定义。

当前阶段内网工具箱入口只在移动端 App（宿主页「内网工具箱」入口），
Web 端管理页尚未实现，因此本模块只注册目录与按钮（F）权限，不注册 C 类型菜单，
避免 Web 端出现指向不存在页面的导航项（与 jenkins/perms.py 同构）。

角色分配路径：系统管理 → 角色管理 → 对应角色勾选「内网工具箱」下的按钮权限；
App 端菜单与接口鉴权使用同一组权限码。
"""

from common.permission.model import MenuConfig
from common.permission.registry import register_menu

# 权限标识：站点/书签查询与打开（代登录、探测共用此门槛）
INTRANET_SITE_LIST_PERM = "intranet:site:list"
# 权限标识：个人站点/书签新增、修改、删除
INTRANET_SITE_EDIT_PERM = "intranet:site:edit"
# 权限标识：共享站点维护（管理员维护全员可见站点，P2）
INTRANET_SHARED_EDIT_PERM = "intranet:shared:edit"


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
    """构造菜单定义的统一模板，保持与 jenkins/monitor_log 同构。"""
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
        "intranet.root",
        "内网工具箱",
        "M",
        None,
        order=11,
        remark="内网站点快捷打开目录（App 端）",
    ),
    _menu(
        "intranet.site.list",
        "站点查看",
        "F",
        "intranet.root",
        perm=INTRANET_SITE_LIST_PERM,
        order=1,
        remark="查看内网站点/书签列表、代登录与可达性探测",
    ),
    _menu(
        "intranet.site.edit",
        "站点维护",
        "F",
        "intranet.root",
        perm=INTRANET_SITE_EDIT_PERM,
        order=2,
        remark="新增/修改/删除个人站点与书签（含凭证配置与SSL忽略开关）",
    ),
    _menu(
        "intranet.shared.edit",
        "共享站点维护",
        "F",
        "intranet.root",
        perm=INTRANET_SHARED_EDIT_PERM,
        order=3,
        remark="维护共享站点（全员可见，含共享凭证配置）；一般仅分配给管理员角色",
    ),
)


def register() -> None:
    """注册内网工具箱菜单与按钮权限（server 启动时调用）。"""
    for menu in MENU_DEFS:
        register_menu(menu)
