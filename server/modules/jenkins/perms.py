"""Jenkins 构建管理菜单与权限定义。

当前阶段 Jenkins 管理入口只在移动端 App（宿主页「Jenkins构建」面板），
Web 端管理页（实例维护）尚未实现，因此本模块只注册目录与按钮（F）权限，
不注册 C 类型菜单，避免 Web 端出现指向不存在页面的导航项。
后续补 Web 管理页时，在 jenkins.root 目录下追加 C 菜单即可。

角色分配路径：系统管理 → 角色管理 → 对应角色勾选「Jenkins构建」下的按钮权限；
App 端菜单与接口鉴权使用同一组权限码。
"""

from common.permission.model import MenuConfig
from common.permission.registry import register_menu

# 权限标识：实例管理
JENKINS_INSTANCE_LIST_PERM = "jenkins:instance:list"
JENKINS_INSTANCE_EDIT_PERM = "jenkins:instance:edit"
JENKINS_INSTANCE_REMOVE_PERM = "jenkins:instance:remove"
# 权限标识：Job 查看与构建操作
JENKINS_JOB_LIST_PERM = "jenkins:job:list"
JENKINS_BUILD_LIST_PERM = "jenkins:build:list"
JENKINS_BUILD_TRIGGER_PERM = "jenkins:build:trigger"
JENKINS_BUILD_STOP_PERM = "jenkins:build:stop"
JENKINS_CONSOLE_LIST_PERM = "jenkins:console:list"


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
    """构造菜单定义的统一模板，保持与 monitor_log/unidata 同构。"""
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
        "jenkins.root",
        "Jenkins构建",
        "M",
        None,
        order=10,
        remark="Jenkins 构建管理目录",
    ),
    _menu(
        "jenkins.account",
        "Jenkins账号",
        "C",
        "jenkins.root",
        perm=JENKINS_JOB_LIST_PERM,
        path="account",
        component="jenkins/index",
        icon="el-icon-connection",
        order=1,
        remark="Jenkins 个人连接管理：添加多个 Jenkins 地址与个人账号、设置默认连接（保存时实时验证）",
    ),
    _menu(
        "jenkins.instance.list",
        "实例查询",
        "F",
        "jenkins.root",
        perm=JENKINS_INSTANCE_LIST_PERM,
        order=1,
        remark="查看 Jenkins 实例列表与连通性测试",
    ),
    _menu(
        "jenkins.instance.edit",
        "实例维护",
        "F",
        "jenkins.root",
        perm=JENKINS_INSTANCE_EDIT_PERM,
        order=2,
        remark="新增/修改 Jenkins 实例与凭证绑定",
    ),
    _menu(
        "jenkins.instance.remove",
        "实例删除",
        "F",
        "jenkins.root",
        perm=JENKINS_INSTANCE_REMOVE_PERM,
        order=3,
        remark="删除 Jenkins 实例",
    ),
    _menu(
        "jenkins.job.list",
        "Job查看",
        "F",
        "jenkins.root",
        perm=JENKINS_JOB_LIST_PERM,
        order=4,
        remark="查看 Jenkins Job 列表与参数定义",
    ),
    _menu(
        "jenkins.build.list",
        "构建查看",
        "F",
        "jenkins.root",
        perm=JENKINS_BUILD_LIST_PERM,
        order=5,
        remark="查看构建状态、历史与操作审计",
    ),
    _menu(
        "jenkins.build.trigger",
        "触发构建",
        "F",
        "jenkins.root",
        perm=JENKINS_BUILD_TRIGGER_PERM,
        order=6,
        remark="触发/参数化构建",
    ),
    _menu(
        "jenkins.build.stop",
        "停止构建",
        "F",
        "jenkins.root",
        perm=JENKINS_BUILD_STOP_PERM,
        order=7,
        remark="停止运行中的构建",
    ),
    _menu(
        "jenkins.console.list",
        "日志查看",
        "F",
        "jenkins.root",
        perm=JENKINS_CONSOLE_LIST_PERM,
        order=8,
        remark="查看构建控制台日志",
    ),
)


def register() -> None:
    """把本模块的菜单与权限注册进全局注册表（server.py lifespan 调用）。"""
    for menu in MENU_DEFS:
        register_menu(menu)
