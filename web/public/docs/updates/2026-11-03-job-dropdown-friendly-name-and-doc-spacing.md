# 2026-11-03 定时任务下拉显示中文名与任务说明弹窗空白修复

## 变更主题

1. **任务选择下拉显示友好中文名**：系统监控 → 定时任务的新增/编辑弹窗中，任务注册键下拉由原来的纯注册名（如 `module_task.scheduler_maintenance.cleanup_test_reports`）改为**上行任务中文名、下行灰色注册键**的双行展示；中文名取自任务说明 docstring 的首行标题，无说明的任务回退显示注册键。搜索框同时支持按中文名（如"清理"）或注册键片段（如 `cleanup`）过滤。

2. **任务说明弹窗空白过多修复**：说明弹窗（问号图标）的 Markdown 渲染由 `breaks: true` 改为 `breaks: false`。之前每个硬换行都会渲染成 `<br>`，叠加段落间距导致整篇大面积空白；现在单换行合并为同一段落，符合标准 Markdown 语义，docstring 的书写约定无需变化。

## 影响范围

- 后端：`server/module_task/job_doc_util.py`（新增 `extract_doc_title`、`list_registered_task_options`）、`server/module_task/celery_job_service.py`、`server/module_admin/service/job_service.py`、`server/module_admin/controller/job_controller.py`（taskKeys 接口返回 `{label: 中文名, value: 注册键}`）。
- 前端：`web/src/views/monitor/job/index.vue`（下拉双行选项 + 混合过滤）、`web/src/components/hrm/common/job-doc-help.vue`（breaks 配置）。
- 契约测试 `server/tests/test_job_doc_contracts.py` 新增：业务任务 docstring 首行必须是标题（不得以模板标记开头）、下拉选项覆盖全部注册键两项校验。

## 注意事项

- 新增定时任务时，docstring 首行必须写一句用户可读的中文任务名（契约测试会拦截漏写）。
- QTR 定时任务页面任务键固定，本次不涉及。
- 帮助中心（关于文档页面）的 Markdown 渲染仍为 `breaks: true`（`qtr-docs-back.vue`），因其渲染全部用户文档且可能依赖单换行断行，本次未改动。
