# 菜单权限路由扫描：从 FastAPI 路由的依赖项中收集 CheckUserInterfaceAuth 声明的权限码。
# 历史上位于 common/permission/route_scanner.py，2026-11-13 迁回 module_admin
# （其 isinstance 判断依赖 module_admin.aspect 的鉴权类，归属本域）。
from fastapi import FastAPI
from fastapi.routing import APIRoute

from common.permission.model import MenuConfig, PermDef
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth


def _normalize_perm(permission) -> str | None:
    # 权限声明归一：定义对象取 perm 码，字符串原样返回，其余视为无效
    if isinstance(permission, (MenuConfig, PermDef)):
        return permission.perm
    if isinstance(permission, str):
        return permission
    return None


def scan_fastapi_permissions(app: FastAPI) -> dict[str, dict[str, list[str]]]:
    """扫描全部路由的 dependencies，汇总权限码 -> 路径/方法映射。"""
    perms_map: dict[str, dict[str, set[str]]] = {}

    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue

        for dependency in route.dependencies:
            call = dependency.dependency
            # 只识别鉴权切面声明的依赖，其余依赖不参与权限清单
            if not isinstance(call, CheckUserInterfaceAuth):
                continue

            permissions = call.perm if isinstance(call.perm, list) else [call.perm]
            for permission in permissions:
                perm_code = _normalize_perm(permission)
                if not perm_code:
                    continue

                info = perms_map.setdefault(
                    perm_code,
                    {"paths": set(), "methods": set()},
                )
                info["paths"].add(route.path)
                info["methods"].update(route.methods or [])

    return {
        perm: {
            "paths": sorted(info["paths"]),
            "methods": sorted(info["methods"]),
        }
        for perm, info in perms_map.items()
    }
