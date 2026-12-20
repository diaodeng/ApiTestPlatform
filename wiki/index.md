---
title: 内容目录
type: index
source_type: code
created: 2026-05-20
updated: 2026-11-09
---

# 内容目录

## 总览

- [项目总览](overview.md)

## 概念

- [架构总览](concepts/architecture-overview.md)
- [双客户端架构](concepts/desktop-client-architecture.md)
- [模块全景图](concepts/module-landscape.md)
- [工单项目版本中心](concepts/ticket-version-center.md)
- [移动端App架构](concepts/mobile-app-architecture.md)

## 实体

- [后端应用服务](entities/services/backend-application.md)
- [后端基础设施层](entities/components/server-infrastructure.md)
- [系统管理域](entities/services/admin-domain.md)
- [HRM 测试管理域](entities/services/hrm-domain.md)
- [QTR 执行域](entities/services/qtr-domain.md)
- [任务调度域](entities/services/task-scheduler-domain.md)
- [工单域](entities/services/ticket-domain.md)
- [工单自定义实时统计服务](entities/services/ticket-custom-statistics.md)
- [系统管理核心数据模型](entities/data-models/admin-core-models.md)
- [HRM 核心数据模型](entities/data-models/hrm-core-models.md)
- [任务调度核心数据模型](entities/data-models/task-core-models.md)
- [工单核心数据模型](entities/data-models/ticket-core-models.md)
- [统一凭证数据模型](entities/data-models/credential-management.md)
- [配置任务资源与运行数据模型](entities/data-models/configuration-task-resource-models.md)
- [HRM 枚举集](entities/enums/hrm-enums.md)
- [工单枚举集](entities/enums/ticket-enums.md)
- [前端启动骨架](entities/components/frontend-bootstrap.md)
- [Web 控制台壳层](entities/components/web-shell.md)
- [Web 功能模块](entities/services/web-feature-domains.md)
- [旧版 Flet 客户端](entities/services/legacy-flet-client.md)
- [新版 PySide6 客户端](entities/services/new-pyside-client.md)
- [旧版客户端启动壳](entities/components/legacy-client-bootstrap.md)
- [新版客户端启动壳](entities/components/new-client-bootstrap.md)
- [旧版客户端壳层](entities/components/legacy-client-shell.md)
- [旧版客户端运行时](entities/components/legacy-client-runtime.md)
- [旧版客户端功能模块](entities/services/legacy-client-features.md)
- [新版客户端壳层](entities/components/new-client-shell.md)
- [新版客户端 pywebview 界面](entities/components/new-client-webview-ui.md)
- [新版客户端运行时](entities/components/new-client-runtime.md)
- [新版客户端服务模块](entities/services/new-client-services.md)
- [门店配置任务域设计](entities/services/configuration-task-domain.md)
- [上传文件 buffer 注入与文件留存](features/config-task-upload-buffer-injection.md)
- [门店配置运行取证与证据包实施方案](features/configuration-task-evidence-collection-plan.md)
- [异步化改造（阶段1+2：基础设施与岗位试点）](features/async-migration-phase1-2.md)
- [二次认证（2FA/MFA）功能设计](features/two-factor-auth.md)
- [定时任务使用说明内置化（问号帮助）](features/job-task-doc-help.md)
- [Host 管理功能设计（系统设置）](features/host-manage.md)
- [日志中心功能设计（服务端/客户端/App日志查看）](features/log-viewing-center.md)
- [定时任务执行日志防覆盖与服务端日志按进程分文件设计](features/celery-execution-log-pk-update-and-log-role-split.md)
- [工单统计排除功能设计（统计口径剔除）](features/ticket-statistics-exclude.md)
- [工单版本登记对账功能（多维表格登记对比通知）](features/ticket-version-registration-check.md)
- [凭证保活与 browser_refresh 自刷新设计](features/credential-browser-keepalive-and-refresh.md)
- [Agent 选择公共组件化（AgentSelect）](features/agent-select-common-component.md)
- [定位器健康度标记与CSS定位器生成器设计](features/web-locator-health-and-builder.md)
- [菜单图标全量迁移 Element Plus（双轨渲染）](features/menu-icon-element-plus.md)
- [工单 DB 在线查看（SQLite）功能设计](features/ticket-db-online-viewer.md)
- [工单后端日志拉取（AI 取证扩展）详细设计](features/ticket-backend-log-pull.md)
- [凭证通用提醒（临期/刷新失败）设计](features/credential-alert.md)
- [数据查询数据源管理（网关+DB直连）](features/unidata-datasource-management.md)
- [生产查询执行节点池（client_new 直连，已实施）](features/unidata-grid-worker.md)
- [大数据本机桥接直连方案（prod 接入，已替代）](features/unidata-local-bridge.md)
- [列表页满高布局约定（分页固定底部/表格内部滚动）](features/list-page-pagination-layout.md)
- [工单AI分析记录实时状态与结果Markdown渲染](features/ticket-ai-status-and-markdown.md)
- [Web 前端响应式改造清单（含操作列下拉化）](features/web-responsive-refactor-plan.md)
- [工单AI诊断分层配置与MCP按需拉取方案](features/ticket-ai-diag-config-and-mcp.md)
- [工单图片信息识别与AI分析注入（一期设计）](features/ticket-ai-image-recognition.md)
- [ServiceNow 工单拉取（snowPull）完整设计](features/ticket-snow-pull-design.md)
- [SN 与 SG 同步生命周期及分期清单](features/ticket-sync-lifecycle.md)
- [工单→人员映射（ticketAssignments）设计](features/ticket-assignment-rules.md)
- [工单字段归属规则（ticketFieldRules）设计](features/ticket-field-rules.md)
- [工单处理演进方向分析（多源接入/知识沉淀/复盘机制）](features/ticket-process-evolution-analysis.md)
- [工单建议回复（已验证案例→AI草稿→人工审核发送）](features/ticket-suggested-reply.md)

## 流程

- [HTTP API 入口流程](flows/http-api-entrypoint.md)
- [工单流转路由流程](flows/ticket-workflow-routing.md)
- [工单问题实例关联流程](flows/ticket-issue-attribution-flow.md)
- [工单自动化链路流程](flows/ticket-automation-flow.md)
- [工单自定义统计通知流程](flows/ticket-custom-statistics-notification.md)
- [统一凭证刷新流程](flows/credential-refresh.md)
- [Web 录制流程](flows/ticket-recording-flow.md)
- [门店配置文件存储流程](flows/configuration-task-file-storage.md)
- [配置任务复用 Web 录制与执行](flows/configuration-task-web-reuse.md)
- [配置任务文件上传录制与回放流程](flows/configuration-task-upload-recording-flow.md)
- [内存增长监控流程](flows/memory-growth-monitoring.md)
- [工单日志拉取记录独立查看流程](flows/ticket-log-record-isolated-view.md)

## 契约

- [工单自定义统计接口与配置契约](contracts/ticket-custom-statistics.md)
- [工单外部同步与内网拉取流程](flows/ticket-external-sync-flow.md)
- [统一凭证接口契约](contracts/credential-api.md)
- [配置任务文件协议](contracts/configuration-task-file-protocol.md)

## 决策

- [用例执行链路稳定性加固](decisions/case-execution-chain-stability-hardening.md)
