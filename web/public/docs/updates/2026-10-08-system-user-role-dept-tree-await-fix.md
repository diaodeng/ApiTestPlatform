# 2026-10-08 系统管理用户/角色页面部门树接口协程未 await 修复

## 问题现象

- Web 端进入「系统管理 → 用户管理」页面报错：`[TypeError("'coroutine' object is not iterable"), TypeError('vars() argument must have __dict__ attribute')]`，左侧部门树加载失败；
- 服务端日志定位到 `GET /system/user/deptTree`（`user_controller.get_system_dept_tree`）在 `ResponseUtil.success` 的 `jsonable_encoder` 中抛出异常。

## 根因

- 提交 `6c2b62b0`（异步化阶段3b——user/role/dept/menu/api_key 域全链路异步化）将 `DeptService.get_dept_tree_services` 改为 `async def`，但控制器两处调用点漏加 `await`：
  - `user_controller.py:48`（用户管理部门树）；
  - `role_controller.py:32`（角色管理-分配用户部门树，同一接口 `/system/role/deptTree/{role_id}` 也会以相同方式报错）。
- 协程对象未执行直接进入 `ResponseUtil.success` → `jsonable_encoder` 无法序列化 coroutine → 报 `'coroutine' object is not iterable`。
- 排查过程中全量扫描了控制器层 `XxxService.xxx(...)` 未带 `await` 的调用点，另发现同批异步化漏改的 3 处（均会导致 `coroutine` 对象后续取 `.is_success` 报 AttributeError）：
  - `role_controller.py:235` `UserService.add_user_role_services`（角色-批量授权用户）；
  - `role_controller.py:253`、`role_controller.py:271` `UserService.delete_user_role_services`（角色-取消授权/批量取消授权）。
- `post_controler.py:113` 的 `PostService.export_post_list_services` 为同步方法（`def`），不需要 `await`，属误报排除。

## 修复内容

- 上述 5 处调用全部补上 `await`，无其他逻辑改动。

## 变更文件

- `server/module_admin/controller/user_controller.py`（1 处）
- `server/module_admin/controller/role_controller.py`（4 处）

## 验证

- 修复后复扫控制器层，除同步方法 `export_post_list_services` 外无遗漏的未 `await` 调用；
- `uv run ruff check`：本次改动未引入新问题（`user_controller.py` 报的 F811 `query_detail_system_user` 重定义为存量问题，已通过 `git stash` 对比 HEAD 版本确认）；
- 两文件 `ast.parse` 语法检查通过；
- 未执行：起服务后浏览器端实测（当前环境无运行中的后端/前端），建议部署后回归用户管理页部门树、角色管理-分配用户弹窗。

## 风险与注意

- 纯修复性改动，接口路径、请求/响应契约均无变化；
- 同类「异步化改造漏 await」问题提示：后续分域异步化改造时，建议对被改造 service 的全部调用点做一次编译期或静态扫描（如 ruff 规则、`grep` 核对），避免运行期才暴露。
