# 2026-10-10 App 新增运行日志（本机接口与异常记录）

## 变更内容

App 端新增**运行日志**能力：自动把客户端运行过程中的关键事件记录到手机本地，App 出现报错、卡住、数据不对时可自助查看或复制日志反馈，不再只能靠口述复现。

- **自动记录**：所有接口调用的失败（网络失败/超时、HTTP 401、业务错误码，含方法、路径、耗时、错误信息）；页面脚本未捕获异常与未处理的 Promise 拒绝；接口调用发起仅开发包记录。
- **查看入口**：个人中心 →「运行日志」独立页面：关键字过滤、错误/警告行着色、复制全部、清空、下拉刷新，顶部展示日志条数与文件大小。
- **落盘策略**（性能与容量保障）：内存环形缓冲 500 条 + 批量落盘（攒 10 条或遇 error / 切后台时写一次）；文件约 200KB 自动旋转保留较新一半；不记录请求/响应体与 token。
- **USB 调试**：所有日志同步镜像 console（error/warn 分级），HBuilderX 真机调试控制台直接可见；正式包仅落本机文件。

## 涉及范围

- `app/src/utils/logger.js`（新增）：分级、环形缓冲、批量落盘（plus.io `_doc/app_runtime.log`）、旋转上限、读取/清空/统计 API；H5 端降级仅内存缓冲。
- `app/src/utils/request.js`：请求发起（debug 级）与全部失败分支（error 级）埋点；替换原单点 console.error。
- `app/src/App.vue`：onError / onUnhandledRejection 全局异常兜底、onHide 强制 flush。
- `app/src/pages/app-log/app-log.vue`（新增）+ `pages.json` 注册（开启下拉刷新）。
- `app/src/pages/mine/mine.vue`：个人中心新增「运行日志」入口。
- 用户说明：`web/public/docs/mobile_app.md` 新增「## 运行日志」章节与 FAQ。

## 注意事项

- 日志仅存本机 App 私有目录（卸载即清除），不上传服务端；跨设备不同步。
- 「运行日志」与工单详情「查看日志」（商家服务器日志文件）是两个功能，互不相关。
