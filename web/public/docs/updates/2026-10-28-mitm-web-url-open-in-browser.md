# 2026-10-28 修复 mitmweb 地址链接在客户端内打开导致界面被覆盖

## 变更主题

桌面客户端（client_new）「mitmproxy」页 Web 模式下，证书状态旁显示的 mitmweb 地址链接（`webUrlLabel`）缺少 `target="_blank"`，点击后属于当前窗口导航，会把客户端整个界面替换为 mitmweb 页面；pywebview 主窗口没有地址栏与后退按钮，用户无法退出回到客户端。

## 根因

- 「打开 Web 页面」按钮走 `window.open(url, "_blank")`，触发 pywebview 的 `on_new_window_request`，由于 `OPEN_EXTERNAL_LINKS_IN_BROWSER` 默认开启，会在系统浏览器打开，行为正常。
- 证书状态旁的地址链接是普通 `<a href>`，没有 `target` 属性，点击等于在客户端窗口内直接导航，SPA 状态全部丢失且无法返回。

## 修复方式

`ui_web/static/js/pages/mitm.js` 中 `webUrlLabel` 元素补充 `target="_blank"` 与 `rel="noopener"`，与「打开 Web 页面」按钮行为统一：mitmweb 始终在系统浏览器新标签页打开，客户端界面不再被覆盖。

## 影响范围

- 仅前端静态资源 `client_new/ui_web/static/js/pages/mitm.js` 单处元素属性变更；后端零改动。
- 打包部署需重新构建客户端（静态资源随包分发）。

## 关联文档

- 用户说明：[抓包与Mock使用说明](../client/mitm-proxy.md)
