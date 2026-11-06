"""浏览器回退渲染模式。

目标机器缺少 WebView2 Runtime 时的零依赖兜底链：
WebView2（pywebview 正常路径）→ Edge `--app` 窗口模式 → 系统默认浏览器。

本包职责：
- server.py：标准库 http.server 托管前端静态资源 + Bridge 方法 HTTP 分发 + SSE 事件推送；
- shim.py：前端 `window.pywebview.api` 垫片，把 js_api 调用转成 HTTP 请求，
  把后端事件（SSE）转投既有的 `__qtrDispatch` 入口，前端业务代码零改动。

设计约束：只依赖 Python 标准库与既有 Bridge 对象，不新增任何第三方依赖；
服务只绑定 127.0.0.1，Bridge 方法调用走白名单命名空间。
"""
