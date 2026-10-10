---
title: 2026-10-03/04 移动端App第一版（工单查看与处理）
type: changelog
created: 2026-10-03
updated: 2026-10-04
---

# 2026-10-03/04 移动端 App 第一版

## 变更概述

新增 `app/` 目录：基于 uni-app（Vue3 + Vite）的移动端应用，一套代码支持 Android / iOS（后续可编译小程序/H5）。第一版实现工单查看与处理闭环。

## 10-04 增量：列表筛选增强 + 详情提速 + 日志拉取/AI

- 列表新增第二条「日志/AI 进度」筛选条（`processStatuses`，14 个处理状态，与 web 端枚举一致），卡片右下角新增进度标签。
- 工单状态筛选与状态标签改为**动态工作流配置**（`GET /ticket/workflow/config`）：修复外部同步状态（如 `dev_done`、`10. 返回 DFI 工单`）在卡片右上角直接显示编码的问题；配置加载失败回退本地默认枚举。
- 详情页首屏改用 web 端同款轻量概览接口 `GET /ticket/{id}/summary`（实测亚秒级，替代会同步外呼 embedding 的全量 bundle 接口），打开速度对齐 web 优化后水平。
- 详情页新增「日志拉取」「AI分析」两个 Tab：记录/任务列表 + 发起入口（`POST /ticket/{id}/log-pulls`、`POST /ticket/{id}/ai-analysis`），对齐 web 端基本操作能力。
- 已知限制：协同消息暂无轻量接口，「消息」Tab 首次进入走全量接口兜底（懒加载不影响首屏），待接入 web 已有的 `/ticket/{id}/messages/page` 分页接口。

## 10-04 增量二：筛选排序改版 + 描述译文

- 列表「状态」「日志/AI」筛选从横滑单选条改为**底部弹层多选**（草稿态与生效态分离，确定才应用），生效时按钮显示已选数量并高亮；多值按逗号拼接传 `statuses` / `processStatuses`。
- 列表新增**排序设置弹层**：排序字段（提交/创建/更新时间、内部优先级、当前处理人、解决/关闭时间、处理总耗时，均为后端白名单字段）+ 升降序，默认提交时间降序；支持「恢复默认」。
- 详情页描述改为**「原文 / 译文」双 Tab**，无译文时可在译文 Tab 一键「翻译」（`POST /ticket/{id}/translate-description`，完成后自动切到译文并刷新）；描述区支持「收起/展开」，长内容不再顶开整页。

## 10-04 增量三：译文缺失修复 + 飞书详情跳转

- **修复 App 一直显示「译文（无）」**：根因在后端轻量概览接口 `get_summary_async` 未从 `extraData` 提取译文（编辑详情接口有、概览漏了），顶层 `aiTranslation` 恒为 null，web 端靠自身 `extraData` 兜底链显示正常、App 读取顶层字段所以看不到。修复后概览与编辑详情口径一致（`originalDescription` + `aiTranslation` 一并回填）；App 端同时补齐与 web 相同的三级兜底链（`aiTranslation → extraData.aiTranslation → extraData.ai_translation`），连未升级的旧后端也能显示译文。
- 详情页描述区右上角新增**「飞书详情」按钮**（仅该工单有外部飞书记录时显示），跳转链接解析顺序与 web 端 `resolveTicketUrl` 完全一致（顶层 `ticketUrl` → `syncSummary` → `extraData.externalSync.source`）；App 端走 `plus.runtime.openURL` 调系统浏览器，H5 端新窗口打开，无链接时隐藏。

## 10-04 增量四：日志拉取回填 + 详情状态标签一致性

- 详情页「发起日志拉取」弹窗补齐**参数自动回填**（此前 App 只预填修改日期为今天，其余每次手填）：回填优先级对齐 web 端 `applyTicketDetailLogPullPrefill`——同步来源 `externalSync.source` → `extraData.log_pull_hints` → 概览 `latestLogPull`；vendorId 无命中时再按工单项目查商家映射兜底（新增 `GET /ticket/log-pull/project-vendor-maps/options` 调用）。`storeId` 只接受 org_no 空间回填值，`log_pull_hints.sourceStoreCode`（store_code 空间）仅展示绝不回填提交字段，规则与 web 一致。有值才覆盖，不会清掉用户已填内容。
- **修复详情页右上角状态与列表不一致**：详情页状态标签原先只用本地静态枚举，外部同步状态（如 `dev_done`、`10. 返回 DFI 工單`）回退显示编码原文；现改为与列表页同源——同样加载 `GET /ticket/workflow/config` 动态配置后显示平台状态名称（实测 `dev_done` → 「5. 产研处理完毕」、DFI 编码 → 原名称），配置加载失败仍回退本地枚举。

## 10-04 增量五：消息 Tab 提速 + Tab 加载提示

- **修复消息 Tab 打开慢**（实测从 41 秒级降到 0.3 秒级）：此前「消息」Tab 走全量详情接口 `GET /ticket/{id}` 兜底取消息，该接口会连带加载向量相似度等重逻辑（向量缺失/过期时同步外呼 embedding，慢环境分钟级甚至 500）；现改用 web 端同款轻量分页接口 `GET /ticket/{id}/messages/page?limit=20`（只查消息表，实测亚秒级），响应含 `hasMore`，超出 20 条时页面提示「仅显示最近 20 条」。全量详情接口在 App 中已无调用方。
- 四个 Tab（评论/消息/日志拉取/AI分析）内容区均增加**「加载中…」提示**（此前无提示，点击后长时间空白，用户无法区分加载中与无数据）。

## 10-05 增量六：日志拉取命中提示 + 拉取参数展示 + AI 详情与高级参数

- 发起日志拉取弹窗对齐 web 端门店匹配体验：新增**环境选择**（PROD/UAT，门店配置按环境隔离）与**门店下拉选项**（`GET /ticket/log-pull/vendor-store-options` 按 vender_no+environment 联动，显示门店名/org_no/SAP 编号，最多渲染 50 条）；回填或输入的 storeId 按 org_no 空间精确匹配选项，命中显示**绿色描边 +「已匹配门店 xxx」提示**，未命中显示**橙色描边 + 告警**，未命中提交时弹窗二次确认（对齐 web 提交规则）；merchantId 输入变化即重新联动加载。
- **商家字段改为下拉选择**：弹窗打开即加载商家列表（同接口 vendors），选项显示「编号 - 名称」（对齐 web `buildVendorOptionLabel`），带搜索框（按编号/名称过滤），也可直接手输编号；选中后联动加载该商家门店。
- 门店下拉选项 label 对齐 web 格式「门店名称 [org_no] (SAP编号)」，并增加关键字搜索框（按名称/org_no/SAP 过滤，无关键字取前 50 条）。
- 日志拉取记录列表的 meta 行由创建时间改为**拉取参数**（按时间显示 `时间 YYYY-MM-DD`、按路径显示 `路径 xxx`，对齐 web `formatLogPullParameter`），创建时间不再展示。
- AI 分析 Tab：点击任务记录打开**任务详情弹层**（任务ID/状态/Agent/版本/提交与完成时间/Token 用量/仓库分支 + 提示词、原始输出、分析结果三个可滚动区块；数据来自列表行自带的明细列，无额外请求）。
- 发起 AI 分析弹窗新增可收起的**高级参数区**：日志分析模式（hybrid/existing）、执行器 Provider 点选（`GET /system/aiprovider/options?usage=ticket_analysis_worker`）+ Agent 点选（`GET /qtr/agent/list?isPage=false`）+ 模型名称；选 Provider 自动带出其绑定 Agent（preferredAgentCode）与默认模型；高级参数仅在填写时携带，留空不覆盖平台默认解析链。

## 10-03 初版内容

- `app/` uni-app 工程骨架（官方 Vue3 preset）。
- 服务器地址运行时可配（存本地 storage，登录页与"我的"页可修改，修改后强制重新登录）。
- 登录：OAuth2 密码表单对接 `POST /login`，支持验证码分支（`captchaEnabled` 动态判断）；登录超时放宽到 90 秒。
- 工单列表：关键字搜索（500ms 防抖）、状态横滑筛选、下拉刷新、上拉分页（每页 20 条）。
- 工单详情：基本信息、描述、评论/协同消息 Tab；评论、状态流转、转派三个操作弹层。
- 我的页：用户信息展示、服务器地址修改、关于、退出登录。
- 统一请求封装：Bearer token 自动携带、统一响应解析、HTTP 401 与业务 401 双通道跳登录页。
- `package.json` 补 App 平台构建脚本（`build:app` 等，preset 默认未包含）。

## 后端配合变更

- `server/.env.dev`：`APP_ORIGINS` 追加 `http://localhost:5173`、`http://127.0.0.1:5173`（H5 dev 联调跨域白名单）。
- `server/modules/ticket/service/core/ticket_read_service.py`：`get_summary_async` 补齐 `originalDescription` / `aiTranslation` 提取（10-04 增量三，与 `get_edit_detail_async` 口径一致）。

## 实测发现的接口口径（App 已适配）

- 登录成功响应令牌字段为 `token`（非 `access_token`），App 做双字段兼容。
- 验证码 `img` 为 base64 SVG（`data:image/svg+xml;base64,` 渲染）。

## 已知问题（后端既有，非 App 引入）

- 工单详情全量接口在向量缺失场景会同步外呼 embedding 刷新（`search_similar_tickets_by_ticket` 内 `vectorize_ticket`），慢环境下耗时分钟级甚至同步会话超时 500；web 端同样受影响，待后端异步化治理。App 详情首屏已改用轻量 summary 接口规避。

## 文档

- 设计文档：`wiki/concepts/mobile-app-architecture.md`
- 用户说明：`web/public/docs/mobile_app.md`

