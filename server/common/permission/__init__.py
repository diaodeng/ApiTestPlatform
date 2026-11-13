# 权限定义注册层（纯定义，零外部业务依赖）：
# 各模块 perms.py 在 import 时向内存注册表登记菜单/权限定义，
# 由 module_admin/service/menu_sync_service.py 在启动时对齐到 sys_menu 表。
# ⚠️ 本包不得导入任何 module_* 业务模块或鉴权实现——
# 鉴权切面位于 module_admin/aspect/interface_auth.py（依赖 login_service），
# 路由扫描/菜单同步位于 module_admin/service/ 下，均不回收到本包。
from .model import MenuConfig, PermDef
from .registry import (
    get_all_auth_perm_codes,
    get_all_menus,
    get_all_perms,
    register_menu,
    register_perm,
)

__all__ = [
    "MenuConfig",
    "PermDef",
    "get_all_auth_perm_codes",
    "get_all_menus",
    "get_all_perms",
    "register_menu",
    "register_perm",
]
