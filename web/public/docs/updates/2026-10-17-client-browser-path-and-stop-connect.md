# 2026-10-17 客户端：chrome/msedge 指定路径 + 手动停止立即断开

## 变更内容

### 1. 浏览器设置支持为 chrome/msedge 指定本机路径

此前浏览器设置弹窗只有 chromium/firefox/webkit 三种内核有"路径"输入，chrome/msedge 只有下载按钮——但这两类是系统浏览器（channel 模式），根本没有 Playwright 内置内核可下载，装在非标准目录时无法干预。

- `playwright_browser_runtime.py`：chrome/msedge 的 `config_key` 从复用 `chromium` 改为独立的 `chrome`/`msedge`，`_resolve_manual_executable_path` 按 spec 动态取值无需改动——配置了路径直接用作 `executable_path`，跳过 Playwright 的系统目录自动发现；留空仍走 channel 自动查找（行为不变）；
- `model/config.py`：`AgentBrowserConfigModel` 新增 `chrome_executable_path` / `msedge_executable_path`；
- `ui_web/static/js/pages/agent.js`：浏览器设置弹窗新增"chrome 路径""msedge 路径"两行（带浏览按钮）；手动下载区移除 chrome/msedge 按钮（系统浏览器无内置内核），改为提示文案。

### 2. 手动停止连接立即断开，不再卡「停止中」

根因：`reconnect` 的重连等待是一整段 `asyncio.sleep(interval)`（低频永续默认 300 秒）。`send_close`（停止按钮）只置 `manual_stop=True`/`running=False` 并尝试关 socket，但**不打断这个 sleep**——要等 sleep 结束、下一次 `connect(is_retry=True)` 真正尝试连接后才走异常分支收敛到 stopped，期间界面一直显示"停止中"，且重连等待结束后还会再连上一次。

修复：

- `agent_server.py` 新增 `_wait_retry_delay`：重连等待切成 0.5 秒小步循环，每步检查 `manual_stop`/`running`，手动停止后立即取消本次重连（高频/低频两段等待都接入）；
- `send_close`：socket 不可关闭（重连等待期 websocket 为 None 或已关）时不再视为异常，静默收敛。

## 影响范围

- `client_new/services/playwright_browser_runtime.py`、`client_new/model/config.py`、`client_new/ui_web/static/js/pages/agent.js`、`client_new/server/agent_server.py`
- 用户文档：`web/public/docs/client/agent.md`（浏览器设置/手动下载/连接设置三节）

## 验证

- 四个 py 文件 ast 语法通过、agent.js `node --check` 通过；
- spec 表自检：chrome/msedge 的 config_key/install_name/channel 正确；新 config 字段按 spec 解析正确；
- ⚠️ 客户端改动需**重新打包**（`uv run python scripts/build_release.py --mode=dev`）并部署后才生效。

## 注意

- 存量配置文件没有这两个新键，Pydantic 默认空串，读取兼容；
- 重连等待期间停止后再次点「连接服务器」立即可用，无需等待旧周期。
