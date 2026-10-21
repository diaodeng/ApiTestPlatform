# 2026-10-21 客户端新增开机自启功能

## 变更内容

桌面客户端（client_new）「关于」页新增**开机自启**开关：启用后当前 Windows 用户登录时自动启动客户端。

## 实现方案

- 采用 **HKCU 注册表 Run 键**方案（`HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`，值名 `QTRClientNew`，值为带双引号的 exe 绝对路径）。对比过启动文件夹 .lnk（需 pywin32 COM）与任务计划程序（需 schtasks 子进程/COM）两个方案，均因引入新依赖或复杂度过高放弃；Run 键方案标准库 `winreg` 零依赖、当前用户级不需要管理员权限。
- **注册表是开关状态唯一事实源**：不另落配置文件，查询即读注册表，避免配置与实际状态漂移。
- 路径自愈：启动时（`run_app` 装配阶段）若检测到已启用但注册表路径与当前 exe 不一致（用户挪动安装目录/更新换位置），自动重写为当前路径；失败只记日志不影响主功能。
- 源码运行态（非 frozen）不支持：前端隐藏开关并提示「打包后可用」，后端 `set_auto_start` 同样拒绝，双保险。
- 写入失败（如企业终端安全策略禁写 Run 键）将具体 Windows 错误透传到前端 toast，不允许静默假成功；未启用时停用为幂等操作。

## 变更文件

- `client_new/utils/auto_start.py`（新增）：Run 键读写工具，`get_auto_start_enabled` / `enable_auto_start` / `disable_auto_start` / `repair_auto_start_path_if_needed`。
- `client_new/ui_web/api/app_api.py`：AppApi 新增 `get_auto_start` / `set_auto_start` 两个前端 API。
- `client_new/ui_web/app.py`：启动流程接入路径自愈（仅打包态生效）。
- `client_new/ui_web/static/js/pages/about.js`：关于页新增开关 UI，设置失败回滚勾选状态。
- `client_new/tests/test_auto_start.py`（新增）：8 个单测，monkeypatch 独立测试 Run 键路径避免污染真实注册表。
- `web/public/docs/client/pywebview-ui.md`：关于页小节补开机自启用户说明（事实源、权限要求、自愈、策略拦截、任务管理器查看入口）。

## 验证

- 单测 8/8 通过（启用写带引号路径、源码态拒绝、停用幂等、启用停用往返、旧路径自愈、未启用不自愈、源码态自愈跳过）。
- 源码态实测 `get_auto_start` 返回 `supported=false`、`set_auto_start` 正确拒绝。
- 测试中暴露并修复一个真实问题：`OpenKey(KEY_SET_VALUE)` 要求键已存在，改为 `CreateKey`（不存在则创建）兜底。
- ruff 全部通过；about.js 通过 node --check 语法检查。
- 未验证项：打包态（exe）真机开关一轮实测——源码态无法验证 frozen 分支写真实 Run 键，需打包后在真机确认启用→重启登录自启→停用全流程。

## 剩余风险

- 企业域机可能限制写 HKCU Run 键，失败时错误已透传，但未在受限环境实测提示文案。
- 打包 spec 未改动（winreg 为标准库，PyInstaller 自动打包，无需额外 hook）。
