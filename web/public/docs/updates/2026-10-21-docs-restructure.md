# 帮助文档目录结构整理

- 日期：2026-10-21
- 影响范围：`web/public/docs` 目录结构、帮助中心分类、首页导航、AGENTS.md 文档规范

## 整理背景

帮助文档此前经过一次整理（更新记录独立目录、分类自动发现），但之后又积累出三类失序：更新记录双目录并行写入、根目录混入临时文档与重复文档、分类规则关键词子串误匹配导致约 1/4 文档归类错误或落入"其他文档"。本次按分析结论做结构化整理。

## 变更内容

### 1. 更新记录收敛为单目录（`updates/`）

- `changelog/` 目录 102 篇全部并入 `updates/`（现 298 篇），`changelog/` 目录删除。其中 `2026-09-23-client-mitm-detail-scroll-reset-fix.md` 两边同名，保留 changelog 侧更详细的版本。
- `updates/history.md` 月度汇总补登原 changelog 独有的 101 条变更（08-11 至 10-20 时期，异步化系列逐批条目全量收录），全部段落按日期严格倒序重排，历史链接死链清零。
- 修正 2 处历史文档中指向 `changelog/` 路径的引用。
- 唯一更新记录目录恢复为 `updates/`，此后变更记录只写入此处。

### 2. 分类规则修复（`web/vite/plugins/docs-index.js`）

- 新增「桌面客户端」分类与 `DIR_CATEGORY_RULES` 目录前缀映射：`client/` 六篇说明不再落入"其他文档"，`ticket/`、`updates/` 同样按前缀直接归类。
- 关键词匹配改为整词匹配（词边界正则），修复 `ticket_detail.md` 因 "detail" 含子串 "ai" 被误分到 AI 分类的问题。
- 补齐此前无规则可命中的文档：`job_tasks.md`→接口测试基础、`credential_management.md`/`two_factor_auth.md`/`unidata_query.md`/`configuration-task-resource.md`→配置说明、`memory-monitoring.md`→工单日志与分析。
- 新增 `FILE_NAME_OVERRIDES` 文件名特例机制（处理通用词歧义）。
- 置顶清单：移除不存在的 `develop.md`，新增 `job_tasks.md`、`client/mitm-proxy.md`、`client/agent.md`。
- 验证结果：343 篇文档根目录零"其他文档"，置顶引用全部真实存在。

### 3. 根目录临时文档与重复文档清理

- 删除 `2026-08-21-ticket-issue-association-plan.md`（设计方案，非用户说明）。
- 删除 `2026-08-26-ticket-ai-agent-response-json-fix.md`（单次修复说明，属更新记录性质；`history.md` 对应条目改为"详细修复记录已归档"）。
- 删除根目录 `ticket_issue.md`（与 `ticket/ticket-issue.md` 同主题重复，保留子目录较新版），修正 `updates/2026-09-02` 中的 1 处引用。
- 顺带修复全库存量死链 5 处（`./ticket/` 相对路径错误 2 处、指向 `server/docs` 的跨目录链接 2 处加注说明、指向已下线 `ai_task_execution_page.md` 1 处）。全库 md 相对链接死链清零。

### 4. 首页导航重写（`home.md`）

- 清除 RuoYi 模板 HTML 注释遗留（原文件大半为注释块），重写为真实功能导航：按接口测试基础 / 工单域 / 配置任务 / AI 与智能配置 / 系统配置与管理 / 桌面客户端与移动端六个板块列出全部 37 篇用户说明入口，并保留更新记录入口。

### 5. AI 文档生成规范（AGENTS.md）

- 「文档规则」新增「AI 生成/修改文档的硬性规范」小节，共 7 条：文件放置唯一入口（更新记录只进 `updates/`，设计文档进 wiki）、命名规范（说明不带日期前缀/更新记录必须日期开头）、禁止同主题重复建设、分类靠 `docs-index.js` 规则自动发现（新子目录必须同步加前缀映射）、链接有效性（增删改文档后必须查死链）、首页导航同步、置顶清单引用必须真实存在。

## 涉及文件

- 移动：`web/public/docs/changelog/*.md` → `web/public/docs/updates/`（102 篇，1 篇同名保留详细版）
- 删除：根目录 3 篇（2 篇日期前缀临时文档 + 1 篇重复文档）
- 修改：`web/vite/plugins/docs-index.js`（分类规则重写）、`web/public/docs/updates/history.md`（补登+重排）、`web/public/docs/home.md`（重写）、`AGENTS.md`（新增规范小节）、5 篇存量死链修正
- 后端/前端业务代码零改动

## 验证

- `vite build --mode staging` 通过，构建产物 `docs-index.json` 343 篇分类正确、`changelog/` 目录无残留。
- 全库 md 相对链接死链检查通过（0 死链）。
- `history.md` 54 个日期段严格倒序、101 条补登链接全部可达。
