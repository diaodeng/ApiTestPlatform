"""大数据查询模块的菜单与权限定义，注册进平台统一权限同步机制。"""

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
    query: str = "",
    icon: str = "#",
    order: int = 1,
    is_frame: int = 1,
    is_cache: int = 0,
    visible: str = "0",
    status: str = "0",
    remark: str = "",
) -> MenuConfig:
    return MenuConfig(
        key=key,
        name=name,
        menu_type=menu_type,
        parent_key=parent_key,
        perm=perm,
        path=path,
        component=component,
        query=query,
        icon=icon,
        order=order,
        is_frame=is_frame,
        is_cache=is_cache,
        visible=visible,
        status=status,
        remark=remark,
    )


MENU_DEFS: tuple[MenuConfig, ...] = (
    # 顶级目录：路由组装器只给顶级 M 目录加 "/" 前缀和 Layout 组件，顶级 C 菜单会导致
    # vue-router "Invalid path" 报错（项目内所有 C 菜单均挂在 M 目录下，保持同一约定）。
    _menu(
        "unidata.root",
        "大数据",
        "M",
        None,
        path="bigdata",
        icon="el-icon-histogram",
        order=9,
        remark="大数据工具目录",
    ),
    _menu(
        "unidata.query",
        "大数据查询",
        "C",
        "unidata.root",
        perm="unidata:query:list",
        path="query",
        component="unidata/index",
        icon="el-icon-zoom-in",
        order=1,
        remark="大数据（Unidata）只读查询：数据源切换、权限库表浏览与 SQL 执行",
    ),
    _menu(
        "unidata.datasource",
        "数据查询配置",
        "C",
        "unidata.root",
        perm="unidata:datasource:list",
        path="datasource-config",
        component="unidata/datasource",
        icon="el-icon-set-up",
        order=2,
        remark="数据查询数据源配置：Unidata 网关与 MySQL/Oracle/OceanBase/Doris 直连数据源维护、测试连接",
    ),
    _menu(
        "unidata.batchjob",
        "大数据导数",
        "C",
        "unidata.root",
        perm="unidata:job:list",
        path="batch-job",
        component="unidata/batchjob",
        icon="el-icon-download",
        order=3,
        remark="大数据循环导数：SQL 模板 × 商家/时间变量矩阵展开批量执行，产物本地下载或投递 SFTP",
    ),
    _menu("unidata.batchjob.run", "创建导数作业", "F", "unidata.batchjob", perm="unidata:job:run", order=1),
    _menu("unidata.batchjob.cancel", "取消导数作业", "F", "unidata.batchjob", perm="unidata:job:cancel", order=2),
    _menu("unidata.batchjob.retry", "重试失败实例", "F", "unidata.batchjob", perm="unidata:job:retry", order=3),
    _menu("unidata.batchjob.download", "下载导数产物", "F", "unidata.batchjob", perm="unidata:job:download", order=4),
)


def register() -> None:
    """把本模块的菜单与权限注册进全局注册表。"""
    for menu in MENU_DEFS:
        register_menu(menu)
