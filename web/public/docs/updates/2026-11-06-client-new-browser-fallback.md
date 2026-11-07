# 2026-11-06 桌面客户端浏览器回退模式（缺 WebView2 不再白屏）

## 背景

pywebview 迁移后真实遇到不带 WebView2 Runtime 的机器（LTSC/精简系统）。此前版本（渲染环境探测）只能弹窗提示下载地址或眼睁睁看页面白屏，用户开始质疑 pywebview 迁移的价值。要求实现回退方案，硬性约束：**不新增任何依赖**。

## 方案

启动决策链：WebView2 Runtime 可用 → pywebview 正常路径（不变）；缺失 → **浏览器回退模式**——本机有 Edge 则用 `msedge --app=<本地地址>` 开独立应用窗口（无地址栏、观感接近 pywebview 窗口，Edge 是 Win10/11 系统组件，覆盖面远大于 WebView2 Runtime），没有 Edge 则打开系统默认浏览器。全程仅用 Python 标准库（winreg/http.server/select/subprocess）。

关键设计：pywebview 模式下前端本就由内置 HTTP 服务托管（`http_server=True`），回退模式只需自建同构通道即可让前端业务代码零改动：

1. **本地 HTTP 服务**（`ui_web/fallback/server.py`，标准库 http.server）：托管静态资源（index.html 注入垫片脚本）、POST `/bridge/<命名空间>/<方法>` 反射分发 Bridge 调用（白名单校验，异常统一转 `ok:false`，与 js_api 语义对齐）、GET `/bridge/events` SSE 长连接推送事件；
2. **前端垫片**（`ui_web/fallback/shim.py`）：构造与 js_api 同构的 `window.pywebview.api`（方法转发到 HTTP），EventSource 收 SSE 帧转投既有 `__qtrDispatch` 入口——`core.js` 及所有页面模块零改动；
3. **事件出口**（`ui_web/event_bus.py`）：新增 `bind_fallback(sink)`，无窗口时 `push` 走 SSE 出口，事件名与 pywebview 模式完全一致（ui_dialog/ui_toast 等后端弹窗桥自动兼容）；
4. **生命周期**：Edge/Chrome 启动器进程会把工作移交浏览器进程树后立刻退场，`proc.wait()` 监视失效——改为 **SSE 连接数监视**（页面全部断开超过 10 秒宽限期即退出应用，页面刷新重连不误退），对 Edge 与默认浏览器模式统一生效；SSE 写线程每秒用 `MSG_PEEK` 探测对端关闭，保证"关窗即感知"；
5. **功能降级**（均有既有降级约定）：原生文件/目录选择返回"窗口不可用"；桌面覆盖层经 `QTRCLIENT_RENDER_MODE=browser` 环境变量置 None；`quit_app` 无窗口时走退出钩子。

同时删除被取代的 `confirm_continue_without_webview2`（"继续白屏"路径不复存在）。

## 踩坑记录

- Edge 启动器进程秒退（rc=0）但浏览器进程树存活——`proc.wait()` 方案废弃；
- 同一 `ThreadingHTTPServer` 跑两个 `serve_forever` 循环时，`shutdown()` 只能停掉先退出的那个，另一个永久 select 已关闭 socket（WinError 10038）——循环只在 `start()` 线程跑一份，`serve_forever()` 包装改为等停止事件；
- 客户端关连接后服务端写操作未必立刻失败——`MSG_PEEK` 主动探测解决。

## 变更文件

- 新增：`client_new/ui_web/fallback/`（`__init__.py`、`server.py`、`shim.py`）、`client_new/tests/test_fallback_server.py`
- 修改：`ui_web/app.py`（决策链分流 `_run_pywebview_app`/`_run_fallback_app`）、`ui_web/event_bus.py`（fallback sink）、`ui_web/utils/render_env.py`（+Edge 探测、-旧弹窗）、`ui_web/api/app_api.py` + `api/bridge.py`（退出钩子）、`ui_web/desktop_overlay.py`（回退降级）、`ui_web/static/js/pages/about.js`（退出后尝试 window.close()）、`tests/test_render_env.py`

## 验证

- 新增 19 个测试全部通过：分发白名单（内部方法如 shutdown 被拦截）、静态托管、垫片注入唯一且先于业务脚本、目录穿越 403、SSE 事件与 event_bus 联动（含中文 payload）、生命周期监视（断开触发/未连接不触发）、Edge 探测；
- 全量测试：除 3 个基线既有失败文件（`test_p0_async_facade.py` 等，已用 git stash 对照确认与本次无关）外全部通过；
- 真实冒烟（强制走回退分支）：Edge `--app` 窗口成功拉起、页面完整渲染、`get_bootstrap`/状态栏轮询等 Bridge 调用全部经 HTTP 桥 200、SSE 事件通道连接；HTTP 调 `quit_app` → 清理链 → `run_app` 返回 0，无残留线程异常；
- `uvx ruff check` 与项目基线一致（新增仅防御式盲捕获，与存量风格相同）。

## 剩余风险

- 默认浏览器模式下若用户始终不打开页面，进程会驻留（有日志提示手动访问地址）；
- 回退模式下系统文件对话框与桌面覆盖层不可用（页面有失败提示），安装 WebView2 后重启即恢复完整功能；
- Edge `--app` 窗口的 `window.close()` 在个别 Edge 版本可能被策略拦截，此时关窗后由 SSE 生命周期监视在宽限期后退出进程兜底。
