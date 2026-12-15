<h1 align="center" style="margin: 30px 0 30px; font-weight: bold;">TRunner 帮助中心</h1>

平台帮助文档自动收录 `public/docs` 目录，按模块分类展示；左侧搜索框输入即过滤文档列表，**按回车可全文搜索正文内容**，点击搜索结果可直接跳转到对应章节。

## 平台功能导航

### 接口测试基础

- [使用介绍](use_guide.md)——平台整体使用步骤：项目管理、模块管理、配置管理、用例管理、报告管理、环境管理、接口管理。
- [用例配置](case_config.md)——用例基础信息、请求头、变量与参数化配置。
- [执行运行](run.md)——用例的执行方式与运行配置。
- [执行配置](configs.md)——执行相关配置项说明。
- [Hooks](hooks.md)——用例前后置钩子的编写方法。
- [断言](assert.md)——接口断言规则配置。
- [Web 用例](web_case_use.md)——Web UI 用例的录制与执行。
- [桌面用例设置](desktop_case_settings.md)——桌面测试截图存储与图像比对默认管线配置。
- [关于定时任务](about_jobs.md)——定时任务机制说明。
- [关于转发](about_forward.md)——转发规则与变量使用。

### 工单域（同步 / 日志 / 分析 / 通知）

- [工单同步自动化](ticket-sync-automation.md)——多维表格工单同步、字段映射、ServiceNow 拉取与自动化配置。
- [日志拉取](ticket_log_pull.md)——门店日志拉取配置与使用。
- [日志中心](log_center.md)——服务端日志 / 客户端日志 / App 日志在线查看。
- [工单日志查看器](ticket_log_viewer.md)——拉取日志的在线浏览与搜索。
- [后端日志探查](ticket_backend_log_probe.md)——按 tid 到后端应用容器内检索日志（AI 取证扩展）。
- [工单深度 AI 分析](ticket_ai_analysis.md) · [工单附件图片识别](ticket_image_recognition.md)——AI 分析任务、Provider 与执行器配置。
- [AI诊断配置](ticket_ai_diag_config.md)——按四层作用域维护资源映射、排查知识与数据库字段字典，注入 AI 分析。
- [MCP 工具调用审计](ticket_ai_mcp_call_audit.md)——AI 分析过程中 MCP 工具调用明细、调用链时间线与按工具统计。
- [轻量 AI 测试工作台](ticket_ai_test.md)——轻量 AI 用例的调试与执行。
- [轻量 AI 说明](ai_ticket_light_ai.md)——工单翻译/知识提炼/分类统计/同步提取的触发时机、防重口径、Provider 与审计说明。
- [工单统计](ticket_statistics.md)——实时/快照统计与趋势指标配置。
- [工单详情页](ticket_detail.md)——工单详情、评论、AI 分析入口说明。
- [相似工单](ticket_similarity.md)——相似工单检索与向量配置。
- [工单通知](ticket_notification.md)——通知渠道与推送配置。
- [问题实例管理](ticket/ticket-issue.md)——问题实例归因与管理。
- [工单附件与评论](ticket/ticket-attachment-comments.md)——附件与评论来源扩展。
- [工单列表列设置](ticket/ticket-list-columns.md) / [工单列表导出](ticket/ticket-list-export.md)——列表自定义与导出。
- [工单列表筛选与显示设置](ticket/ticket-list-filters.md)——项目/模块联动规则、更多筛选折叠区与常驻外显设置。
- [工单状态流转](ticket/ticket-status-transition.md)——状态流转弹窗、状态一致时仅保存字段变更的行为说明。

### 配置任务与资源

- [配置任务管理](configuration-task.md)——配置任务的录制、版本、阶段与运行。
- [配置任务资源与 Agent 传输](configuration-task-resource.md)——Agent 本地资源管理与产物传输。
- [步骤片段](configuration-task-step-fragment.md)——跨任务复用的阶段级步骤模板：沉淀、插入引用、显式刷新与解除引用。

### AI 与智能配置

- [AI Provider 管理](ai_provider_management.md)——AI Provider、模型与可观测配置。
- [AI 配置中心](ai_config_center.md)——AI 全局配置入口。
- [通用提示词](module_common_prompt.md)——模块级通用提示词维护。
- [AI 仓库映射](ticket_ai_repo_mapping.md)——项目版本到代码仓库分支的映射维护。

### 系统配置与管理

- [界面语言切换](ui-language.md)——Web 界面中英文切换入口、语言偏好记忆与翻译覆盖范围说明。
- [系统配置](global_config.md)——跨域/验证码/同时登录/IP归属地/站点备案信息展示等全局开关可视化配置（热生效）。
- [API Key 管理](apikey.md)——机器调用凭证的创建、授权与调用方式。
- [凭证管理](credential_management.md)——业务凭证的录入、刷新与绑定。
- [二次认证（2FA）](two_factor_auth.md)——登录二次认证配置。
- [三方登录（企业微信/飞书扫码）](oauth_login.md)——企业微信/飞书扫码登录与飞书客户端内免登的使用说明与凭证/回调地址/自动注册配置。
- [Host 管理](host_config.md)——服务端与 Agent 执行机的 hosts 解析管理。
- [菜单图标](menu-icon.md)——菜单图标双体系（Element Plus / 本地）与图标选择器使用说明。
- [大数据查询](unidata_query.md)——Unidata 网关与 MySQL/Oracle/OceanBase/Doris 直连的只读 SQL 查询。
- [数据查询配置](unidata_datasource.md)——数据源（网关/直连）维护、测试连接与密码安全说明。
- [大数据导数](unidata_batch_job.md)——SQL 模板 × 商家/时间变量循环导数，产物本地下载或自动投递 SFTP（含数据存储配置）。
- [定时任务总览](job_tasks.md)——平台全部定时任务的使用说明。
- [服务端异常监控与告警](exception-alert.md)——接口/任务异常自动采集、去重窗口、告警时段与飞书告警配置。

### 桌面客户端与移动端

- [抓包与 Mock（mitmproxy）](client/mitm-proxy.md)——客户端抓包、Mock、断点与语法高亮。
- [Agent 连接](client/agent.md)——客户端 Agent 连接与浏览器配置。
- [POS 页面](client/pos.md)——客户端 POS 功能。
- [插件管理](client/plugins.md)——客户端插件下载与更新。
- [桌面客户端界面（pywebview）](client/pywebview-ui.md)——client_new 界面说明。
- [移动端 App](mobile_app.md)——移动端工单处理与大数据查询。
- [Jenkins构建（移动端）](jenkins_mobile.md)——App 内触发/观察/停止 Jenkins 构建与日志查看。
- [内网工具箱](intranet_toolbox.md)——App 内直接打开 PVE/Dockge/NginxUI 等内网站点：代登录、书签与多标签页。

## 更新记录

平台变更的一句话摘要统一收录在 [变更摘要](updates/history.md)，按时间倒序排列，便于快速了解"最近改了什么"；技术实现细节不再在此展开。
