# 2026-11-05 客户端渲染环境探测与白屏提示

## 变更主题

桌面客户端启动时主动探测 Microsoft Edge WebView2 Runtime 渲染环境并落日志；缺少 WebView2 时弹窗提示官方下载地址；页面启动失败时注入可见提示条——解决"没有 Edge 的机器启动后页面空白无任何报错"的排障与引导问题。

## 背景

pywebview 在 Windows 上依赖 WebView2 Runtime（通常随 Edge 浏览器安装）。没有 Edge 的机器（LTSC/精简系统/企业裁剪版）探测不到该运行时，pywebview 静默降级到 IE 内核（MSHTML），而前端是 ES module 应用，IE 内核无法执行模块脚本，表现为**整页空白且无任何报错**；pywebview 的降级 warning 是 DEBUG 级标准 logging，被 INFO 级文件 sink 过滤，日志中也查不到原因。安装 WebView2 Runtime（独立组件，与 Chrome 浏览器无关）即可解决。

## 功能变化

- 启动时探测并落日志：`logs/<日期>.log` 新增「渲染环境探测」行（WebView2 可用性/版本/通道/.NET Release），窗口关闭后补记最终渲染引擎（`pywebview 渲染引擎: edgechromium/mshtml`）；
- 缺少 WebView2 时启动前弹原生提示框，含官方下载地址（developer.microsoft.com/microsoft-edge/webview2/），用户可选择"仍然继续"（保持空白降级）或退出；
- 页面侧 ES5 启动看门狗：前端模块 8 秒内未完成启动（`window.__QTR_BOOTED` 未置位）时窗口顶部注入 WebView2 缺失提示条（含下载链接），错误以 `boot_watchdog` 关键字写入日志；
- 用户文档（client/pywebview-ui.md）新增「运行环境要求」章节。

## 部署

仅客户端改动，client_new 需重新打包；服务端零改动。
