"""前端 pywebview.api 垫片（浏览器回退模式专用）。

pywebview 正常路径下，前端通过 window.pywebview.api.<ns>.<method>(...) 调用
Python（js_api 注入）；浏览器回退模式下没有 pywebview 运行时，由本垫片在
页面最前面构造同构的 window.pywebview.api：

1. 方法调用：fetch POST /bridge/<命名空间>/<方法名>，请求体 {"args": [...]}，
   响应 JSON 即方法返回值——与 js_api 的 Promise 语义一致，前端 core.js 的
   rawCall/call 无需任何改动；
2. 事件接收：EventSource 订阅 /bridge/events，把 SSE 帧转投 index.html 提供
   的 window.__qtrDispatch 入口（其自带早期事件队列缓冲）。

垫片以 <script src="/bridge/shim.js"> 注入 index.html <head> 顶部（由回退
服务在输出 index.html 时动态注入），先于所有业务脚本执行。JS 保持 ES5
兼容写法，避免在极端老旧内核上再踩脚本不执行的坑。
"""

# 命名空间清单与 ui_web/api/bridge.py 的子 API 聚合保持一致；
# 顶层透传方法与 Bridge 的平铺属性一致（resolve_dialog/choose_file/choose_dir/quit_app）。
SHIM_JS = r"""(function () {
  "use strict";
  // 已存在真实 js_api（pywebview 正常路径）时不做任何垫片
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.app === "object") {
    return;
  }

  /** 调用后端 Bridge 方法：POST /bridge/<path>，响应 JSON 即返回值。 */
  function callBridge(path, args) {
    return fetch("/bridge/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ args: args || [] })
    }).then(function (res) { return res.json(); });
  }

  function slice(args) { return Array.prototype.slice.call(args); }

  var NAMESPACES = ["app", "agent", "pos", "sqlite", "mitm", "log", "about"];
  var TOP_METHODS = ["resolve_dialog", "choose_file", "choose_dir", "quit_app"];

  var api = {};
  NAMESPACES.forEach(function (ns) {
    var nsObj = {};
    // 方法懒生成：任意属性访问都返回"转发到 /bridge/<ns>/<prop>"的函数，
    // 与 pywebview _createApi 的平铺方法注入行为对齐。
    api[ns] = new Proxy(nsObj, {
      get: function (target, prop) {
        if (typeof prop !== "string") return undefined;
        if (!target[prop]) {
          target[prop] = function () {
            return callBridge(ns + "/" + prop, slice(arguments));
          };
        }
        return target[prop];
      }
    });
  });
  TOP_METHODS.forEach(function (name) {
    api[name] = function () { return callBridge(name, slice(arguments)); };
  });
  window.pywebview = { api: api };

  // 事件通道：SSE → __qtrDispatch（index.html 的队列保证早于模块加载的事件不丢）
  try {
    var source = new EventSource("/bridge/events");
    source.onmessage = function (ev) {
      try {
        var data = JSON.parse(ev.data);
        window.__qtrDispatch(data.event, data.payload || {});
      } catch (e) { /* 单帧解析失败不影响后续事件 */ }
    };
    source.onerror = function () { /* 断线由 EventSource 自动重连 */ };
  } catch (e) { /* 无 EventSource 时仅事件推送功能降级，方法调用不受影响 */ }
})();
"""
