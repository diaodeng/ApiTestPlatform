---
title: 2026-10-07 移动端App新增相似工单与日志查看
type: changelog
created: 2026-10-07
updated: 2026-10-07
---

# 2026-10-07 移动端 App：相似工单 Tab + 日志拉取记录查看日志

## 变更概述

工单详情页新增两块能力，均复用 web 端既有后端接口，无后端改动：

1. **相似工单 Tab**：详情页 Tab 栏从四个扩展为五个（评论/消息/日志拉取/AI分析/相似工单），展示「工单内容相似」与「处理案例相似」候选，点击候选跳转 App 内对应工单详情（`uni.navigateTo`），候选有外部链接时提供「飞书详情」跳转。数据来自 web 端同款接口 `GET /ticket/{id}/similar-tickets?limit=5`；当前工单自身案例摘要复用 summary 接口已附带的 `similarityCase`。App 端为只读查看（案例确认/驳回/归入同一问题等写操作仍在 web 端）。
2. **日志拉取记录支持查看日志**：「日志拉取」Tab 每条记录新增「查看日志」入口，弹出独立日志查看弹窗，实现 web 端 `LogViewerDialog` 的核心链路——准备（`POST /ticket/logs/prepare`，期间轮询 `GET /ticket/logs/prepare-progress` 展示远程下载进度；若后端已有准备任务在执行则直接等待其完成）→ 文件列表（`GET /ticket/logs/files`）→ 关键字搜索（`POST /ticket/logs/search`，多关键字任一命中，withContext 直接带出前后 5 行上下文，命中上限 200）→ 上下文展开（无内联上下文时按 10/10 行调 `GET /ticket/logs/context` 补拉）→ 异常摘要（`POST /ticket/logs/errors`，异常计数 + 样例可展开上下文）→ 命中内容单条/整批复制。与 web 差异：移动端不做内存曲线、高亮标色、列宽拖拽等重交互。

## 改动明细

- `app/src/api/ticket.js`：新增 `getTicketSimilarTickets`、`prepareTicketLogs`、`getTicketLogPrepareProgress`、`listTicketLogFiles`、`searchTicketLogs`、`getTicketLogContext`、`getTicketLogErrors` 七个接口封装（GET 查询参数用后端显式 snake_case，POST body 用 camelCase 别名；prepare/search/errors 超时放宽到 60~180 秒）。
- `app/src/components/ticket-similar-panel/ticket-similar-panel.vue`（新增）：相似工单展示面板（easycom 自动注册），props 传入两类候选/案例摘要/状态提示，自包含跳转逻辑；工单ID 为后端投影的字符串（BIGINT 防精度丢失），拼路由不做 Number 转换。
- `app/src/components/log-viewer-dialog/log-viewer-dialog.vue`（新增）：日志查看弹窗，v-if 挂载即自动执行准备流程；进度轮询 1 秒一次仅作展示、成败以 prepare 接口为准；`searchable-select` 采用显式导入（不依赖 easycom 在组件内的解析）。
- `app/src/pages/ticket/detail.vue`：Tab 栏与懒加载分支加 `similar`；日志拉取记录行加「查看日志」按钮与弹层挂载；外部飞书链接解析/打开、剪贴板复制两段逻辑下沉复用。
- `app/src/utils/ticket-link.js`（新增）：`resolveExternalTicketUrl`（解析顺序与 web `resolveTicketDetailUrl` 一致：顶层 ticketUrl/url → syncSummary → extraData.externalSync.source）与 `openExternalUrl`（App `plus.runtime.openURL` / H5 新窗口 / 其他端复制兜底），详情页与相似面板共用。
- `app/src/utils/clipboard.js`（新增）：统一 `copyText`（空文本/失败提示、成功沿用框架默认「内容已复制」提示），detail.vue 与 log-viewer-dialog 共用。

## 验证

- `npm run build:h5`、`npm run build:app` 均编译通过。
- 已用 mock 后端 + H5 dev 环境端到端走查：登录 → 工单列表 → 详情 → 相似工单 Tab（候选/原因/飞书详情按钮/案例摘要均正常渲染，点击候选正确跳转 `detail?ticketId=`，运行时无报错）。修复过程中发现并解决面板模板引用未定义函数 `resolveExternalUrl` 导致渲染抛错、整个 Tab 空白的问题（应为导入的 `resolveExternalTicketUrl`）。
- 日志查看链路（准备/进度轮询/搜索/异常摘要）接口契约已对照后端控制器与 VO 模型核对，真机回归待连真实后端进行。

## 已知边界

- 相似工单为只读：案例确认/驳回/回退、归入同一问题等写操作未开放（需 `ticket:similarity:case` / `ticket:issue:bind` 权限），维持 web 端操作。
- 日志查看的上下文行数固定（搜索内联 5/5、补拉 10/10），命中行内容超长时服务端按单行字节上限截断；完整大文件深分析仍建议网页端日志查看器。
- 「查看日志」需要 `ticket:logpull:query` 权限；「相似工单」需要 `ticket:ticket:query` 权限，与详情页其余能力同权。
