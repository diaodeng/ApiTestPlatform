# 2026-10-23 浏览器凭证手动刷新按钮

## 变更主题

凭证列表的「刷新」按钮此前只对 HTTP 类凭证（http_login/http_refresh）显示，浏览器刷新凭证（browser_refresh）没有手动刷新入口；本次补齐——browser_refresh 凭证操作列也显示「刷新」按钮，点击立即调度 Agent 执行一次会话续期并回写。

## 功能说明

- **入口**：凭证管理 → 凭证列表 → 操作列「刷新」按钮（browser_refresh 凭证可见），执行约 30 秒，按钮转圈防重复点击，点击前有确认提示；
- **手动刷新不受自动刷新开关限制**：未开启自动维护的浏览器凭证也能手动刷新（这是手动按钮的主要价值）；
- **不受刷新间隔限制**：用户显式动作，无需等到期；
- **凭证忙保护保留**：业务任务运行中或已有刷新持有租约时返回失败原因（租约 + Agent 侧互斥锁双重防重入）；
- **适用场景**：自动刷新失败后人工补一次、任务批次前主动续期、验证刷新链路是否恢复。

## 接口说明

- 新增 `POST /system/credentials/{credential_id}/browser-refresh`（权限 `system:credential:refresh`，与 HTTP 刷新一致）；成功返回 `{success, status, message}`，失败返回具体原因（凭证忙/未配置探活地址/无在线 Agent 等）。

## 涉及文件

- 服务端：`credential_browser_refresh_service.py`（新增 `manual_refresh` 入口，`execute_refresh` 增加 `skip_auto_refresh_check` 参数，调度链路行为不变）、`credential_controller.py`（新端点）
- 前端：`web/src/api/system/credential.js`（`refreshBrowserCredential`，超时 300s）、`web/src/views/system/credential/index.vue`（按钮放开 browser_refresh + loading 态）
- 测试：`test_credential_browser_refresh_service.py` 新增 5 用例（手动放行未开自动刷新/类型拒绝/不存在拒绝/调度链路仍拦未开自动刷新）

## 部署注意

- 纯服务端 + 前端改动，无 SQL 变更；须重建前端 dist 并部署服务端。
