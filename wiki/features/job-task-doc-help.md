# 定时任务使用说明内置化（问号帮助）

> 状态：已实施　|　创建：2026-10-09　|　更新：2026-10-09

## 1. 背景与目标

定时任务参数只存在于任务函数的 kwargs 解析代码中，一段时间后使用者不清楚某任务有哪些参数、什么含义、默认值是什么；`web/public/docs/about_jobs.md` 仅覆盖 `job_run_test` 且存在字段错误。

目标：把任务使用说明的**单一来源**放在任务函数 docstring 中，通过接口暴露给前端，在任务新增/编辑/详情弹窗以问号弹出方式呈现，并配套防腐化测试防止说明缺失或漂移。

## 2. 架构与数据流

```
scheduler_*.py 任务函数 docstring（唯一来源，统一 Markdown 模板）
        │  @register_job 注册进 JOB_REGISTRY（API 进程与 Worker 进程同构）
        ▼
job_doc_util.get_task_doc()  ── inspect.getdoc + cleandoc 去缩进
job_doc_util.extract_doc_example_json()  ── 提取第一个 ```json 代码块
        ▼
CeleryJobService.get_task_doc(task_key)  ── 返回 TaskDocModel(taskKey/hasDoc/doc/exampleJson)
        ▼
GET /monitor/job/taskDoc（monitor:job:query）
GET /qtr/job/taskDoc（qtr:job:query）   ← 对称双入口，复用同一 service
        ▼
前端 job-doc-help.vue（内部复用全局组件 PromptButton 做 popover 外壳）
  - markdown-it（html:false）渲染 + highlight.js
  - 复制参数示例 / 填入参数（emit fillExample，页面写回 AceEditor 或 runConfig）
  - 底部深链 /about?file=job_tasks.md&anchor=小节标题
```

关键设计取舍：

- **docstring 而非独立文档文件**：改参数时顺手改注释，比记得改另一个目录的 md 可靠；接口在 API 进程内读 `JOB_REGISTRY`，不依赖 Worker/Redis。
- **结构化 meta 注册（二期再议）**：当前任务参数多为自由 kwargs（驼峰/下划线别名极多），Schema 化成本高；Markdown 模板 + 契约测试即可满足。
- **TaskDocModel 走 `ResponseUtil.success(model_content=...)`**：`by_alias=True` 输出 camelCase，符合全局响应约定。
- **渲染 `html:false`**：docstring 只用 Markdown 表格/代码块，不需要也不允许 raw HTML，规避注入。

## 3. 变更清单

| 层 | 文件 | 内容 |
|---|---|---|
| util | `server/module_task/job_doc_util.py`（新增） | get_task_doc / extract_doc_example_json / list_registered_task_docs；前缀常量：`BUSINESS_TASK_PREFIXES`（maintenance/configuration/qtr）、`TEST_STUB_TASK_PREFIXES`（test/promo）、`REQUIRED_DOC_MARKERS`（参数：/参数示例/注意事项） |
| vo | `server/module_task/celery_job_vo.py` | 新增 `TaskDocModel`；`module_admin/entity/vo/job_vo.py` 与 `module_hrm/entity/vo/job_vo.py` 两个转发文件同步导出 |
| service | `server/module_task/celery_job_service.py` | `get_task_doc` 类方法：未注册键或无 docstring 返回 `has_doc=False` 不抛错 |
| controller | `module_admin/controller/job_controller.py`、`module_hrm/controller/qtrJob_controller.py` | 各新增 `GET /job/taskDoc` |
| docstring | `scheduler_maintenance.py`（16 个）、`scheduler_configuration.py`（1 个）、`scheduler_qtr.py`（5 个）、`scheduler_test.py`（1 个） | 全部按模板重写；`job_run_test` 参数对照 `CaseRunModel` 校准（执行人用户ID=`runner`，修正旧文档的 userId 误导）；修复 test_error 函数体未被破坏 |
| 测试 | `server/tests/test_job_doc_contracts.py`（新增） | 6 组契约：业务任务必有 docstring、必含模板标记与 json 示例、示例可解析为对象、必指明 job_tasks.md、注册表前缀全覆盖（新模块未归类报红）、测试桩有一句话说明 |
| 前端组件 | `web/src/components/hrm/common/job-doc-help.vue`（新增）、`components/PromptButton/index.vue` | PromptButton 透传 el-popover 的 show/hide 事件（供懒加载）；job-doc-help 按 taskKey 拉取并渲染 |
| 前端 API | `web/src/api/monitor/job.js` | `getTaskDoc(taskKey)` |
| 页面接入 | `views/monitor/job/index.vue`、`views/qtr/job/index.vue` | monitor：编辑弹窗任务注册键旁 + 任务参数 label + 详情弹窗；qtr：编辑弹窗"测试数据"label（taskKey 固定 QTR_TASK_KEY）+ 详情弹窗；两页面 `handleFillExample` 写回 taskKwargs |
| 深链 | `views/about/about.vue` | `initDocs` 支持 `?file=xx.md&anchor=标题`，按标题文本匹配 scrollIntoView |
| 用户文档 | `web/public/docs/job_tasks.md`（新增）、`about_jobs.md`（收敛）、`updates/2026-10-09-job-task-doc-help.md` | 完整说明含通用说明 + 逐任务小节 |

## 4. docstring 模板约定（新增任务必须遵守）

1. 第一段：一句话功能 + 行为说明（默认值逻辑、调用模式）；
2. `**参数：**` Markdown 表：参数名/类型/必填/默认值/说明，覆盖全部 kwargs 别名，标注系统注入字段（`_task_id`）无需填写；
3. `**参数示例：**` 一个 ```json 代码块，内容为可直接填入参数编辑框的 JSON 对象（契约测试会 json.loads 校验）；
4. `**注意事项：**` 跳过条件、通知行为、常见坑；
5. 末行：`详细文档：web/public/docs/job_tasks.md 的「任务中文名」小节`。

模板标记变更需同步 `job_doc_util.REQUIRED_DOC_MARKERS` 与契约测试。

## 5. 防腐化机制

- 契约测试直接遍历 `JOB_REGISTRY`，新增任务不写说明 → CI 红；
- 新任务模块未在 `job_doc_util` 前缀常量归类 → 红（防业务/桩判定漂移）；
- `test_business_task_prefixes_cover_registry` 保证注册表中的每个键都能被业务/桩二分覆盖。

## 6. 已知边界与遗留

- `scheduler_promo.py` 为全注释遗留代码，无注册任务，未清理（存量 ruff E501 同样保留）。
- 参数示例 `fillExample` 是整体覆盖当前参数，不与已有参数合并（避免示例里大量默认值污染已配置项），提示文案已说明。
- about 深链锚点按标题文本匹配，markdown-it 未启用 anchor 插件；标题改名会导致锚点失效，深链由组件 docAnchor prop 传入，可同步维护。
- `docs-index.js` 的 PINNED_DOCS 未加入 job_tasks.md（非 pinned 文档按分类自动展示于"接口测试基础"分类下，category 规则含 about_jobs 关键词可命中；如需置顶可后续加入）。
