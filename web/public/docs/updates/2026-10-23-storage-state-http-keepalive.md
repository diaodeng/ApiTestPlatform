# 2026-10-23 浏览器状态凭证支持纯 HTTP 保活刷新

## 变更主题

`HTTP 刷新` 的响应提取规则新增 **`storageState.cookies.<名称>`** 写回目标：浏览器状态凭证（playwright_storage 投影）可以把纯 HTTP 刷新拿到的新 Cookie 值写回 `storageState` 内部，**保活不再依赖 Agent 与浏览器**，密文保持浏览器状态格式，任务执行链零改动。

## 背景（rta-os 实测，2026-10-23）

- rta-os 的会话核心 Cookie `__token_` 是 **15 分钟滑动窗口**（`Max-Age=900`），任意业务接口响应的 `Set-Cookie` 都会重新颁发（expires = 请求时刻 + 15 分钟），无专门心跳接口，页面 JS 不可触碰（httpOnly）；
- 此前 `browser_refresh` 纯请求模式探活 URL 是 SPA 主页——主页只返回静态壳，**响应不带 token Set-Cookie**，刷新无效果但探活 200 假成功，导致凭证悄悄失效、任务执行弹登录页；
- 纯 httpx（无浏览器）GET `manesc.rta-os.com/getCurrUserInfo` 实测可持续续期（每轮 +14.8min，网关不拦，5 分钟间隔轮转安全）。

## 功能说明

- 响应提取规则凭证字段支持 `storageState.cookies.<名称>`（兼容 `storage_state.cookies.<名称>`）：
  - 值更新；持久 Cookie 的 `expires` 自动推后 900 秒（会话 Cookie 保持会话语义）；域名/路径等属性保留；
  - storageState 中尚无该 Cookie 时新增兜底条目（带 expires，防 Chromium 丢弃）；
  - 值为 dict/list 时报错（禁止整体覆盖语义误用）；
  - storageState 不存在时初始化空结构；
- 密文仍为浏览器状态格式：绑定投影 `playwright_storage`、配置任务/录制/回写链零改动；
- 请求 Cookie 自动取自 storageState（`secret_cookies` 既有能力），无需手工维护 Cookie Header。

## 配置要点（凭证 7 / rta-os 示例）

- 认证方式改 **HTTP 刷新**；刷新地址 `https://manesc.rta-os.com/getCurrUserInfo`，方法 GET；
- 响应提取规则：`storageState.cookies.__token_` ← `cookie:__token_`；
- 不要配 status=200 断言（接口偶发 500 但 Set-Cookie 照发）；网关校验 UA 时在请求头模板显式加浏览器 UA；
- 刷新间隔 ≤5 分钟（窗口 15 分钟）。

## 涉及文件

- `server/modules/credential/util/credential_http_util.py`：`write_response_value` 新增 `storageState.cookies.<名>` 分支 + `_write_storage_state_cookie` 辅助
- `server/tests/test_credential_storage_state_refresh.py`：4 用例（映射更新/缺失新增/对象值拒绝/无规则不隐式更新）
- `web/public/docs/credential_management.md`：响应提取规则表新增目标行 + 「浏览器状态凭证改配 HTTP 刷新」配置指南

## 部署注意

- 纯服务端改动，无 SQL 变更；部署后按文档配置凭证 7 并手动触发一次刷新验证。
