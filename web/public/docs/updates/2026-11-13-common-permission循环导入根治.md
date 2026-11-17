# 2026-11-13 common/permission 循环导入根治

## 变更背景

第二批验证时实锤的存量问题：`import module_admin.service.login_service` 单独执行必报
`cannot import name 'LoginService' from partially initialized module`，此前靠 server.py 固定导入顺序掩盖。循环链：

```
login_service → api_key_service → common.permission（__init__ 第1行拉起 auth_check）
→ auth_check.py:8（顶层 import LoginService）→ login_service
```

病根是层级倒挂：common（公共层）的 auth_check 反向依赖 module_admin（业务域）的 login_service；
包 `__init__` 的 re-export 让只要 registry 的 api_key_service 也被迫加载鉴权实现。

## 方案决策

- **采纳（Branch 1，层级归位）**：把依赖 login_service 的三个文件迁回 module_admin，common/permission 收缩为纯定义注册层（model + registry，零业务依赖）。
- **否决（Branch 2，registry 拆独立包）**：只剪断这一条边、倒挂仍在；权限域拆两包、9 个 perms.py 全改导入；且需新增转发层（禁止 re-export shim）。

## 变更内容

| 旧 | 新 | 说明 |
|---|---|---|
| `common/permission/auth_check.py` | `module_admin/aspect/interface_auth.py`（实现本体并入） | 原转发壳删除，58 个控制器 `from module_admin.aspect.interface_auth import CheckUserInterfaceAuth` 零改动 |
| `common/permission/route_scanner.py` | `module_admin/service/menu_permission_scanner.py` | isinstance 依赖鉴权类，归属 module_admin |
| `common/permission/sync.py` | `module_admin/service/menu_sync_service.py` | 直接写 SysMenu 表，本就是 module_admin 域 |
| `common/permission/__init__.py` | 收缩为 model + registry 导出 | 不再 re-export 鉴权类，包内注释明确"禁止导入业务模块" |

调用方同步更新：`server.py`（sync 导入路径）、`security_2fa_controller.py`（改走统一 aspect 入口）、
`tests/test_memory_leak_fixes.py`（引导导入换新路径）、`modules/configuration_task/perms.py`（docstring 路径订正）。

修后依赖完全单向：`controllers/perms → common.permission(纯)`；
`module_admin.aspect → login_service → api_key_service → common.permission.registry(纯)`。

## 兼容性说明

- 全部 58 个控制器的鉴权导入走 `module_admin.aspect.interface_auth`，路径未变、行为不变；
- `common.permission` 根包不再导出 `CheckUserInterfaceAuth`/`CheckRoleInterfaceAuth`（全库原仅 2 处直接引用，均已更新）；
- `perms.py` 各模块、菜单启动同步（sys_menu 对齐）、2FA/接口鉴权行为均无变化。

## 部署

仅服务端重启；无 SQL、无前端改动。可与同日第二批发一起重启。

## 验证

- 独立 `import module_admin.service.login_service` 成功（环根治，此前必炸）；
- 纯净进程导入 `common.permission` 后 sys.modules 无任何 `module_*` 泄漏；
- `import server` 成功 + 路由权限扫描识别 313 权限码/632 路径；
- 鉴权行为回归：超管通配/精确命中/未授权拦截/PermDef 归一/列表 any 模式全过；
- 44 个直接相关测试 + 全量 1204 通过（1 failed + 6 error 均为存量：feishu 压力用例 stash 基线同炸、其余 dev 库不可达）；ruff 全过。
