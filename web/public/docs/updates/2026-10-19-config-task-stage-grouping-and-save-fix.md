# 配置任务阶段功能缺陷修复：分组视图失效与阶段保存索引不一致

- 日期：2026-10-19
- 影响范围：门店配置任务 → 版本管理（编辑页分组视图、阶段切分编辑器）
- 前置说明：本修复针对 2026-10-18「阶段顺序同步重排步骤 + 编辑页分组视图（三期）」提交（be583b41）引入的两个缺陷

## 问题一：版本编辑页面步骤列表没有按阶段分组

**现象**：版本编辑弹窗中步骤区不显示阶段块，所有步骤都堆在"未分组步骤"表格里，看起来分组功能没实现。

**根因**：`VersionDrawer.vue` 的 `openEditor` 调用了 `listVersionStages(row.versionId)` 拉取阶段定义，但该函数没有出现在组件的 import 列表中（三期提交时遗漏）。运行时抛 `ReferenceError`，恰好被外层 `catch {}` 吞掉后**静默退化**为不分组视图。auto-import 只覆盖 vue/vue-router/pinia，不会兜底业务 API 导入。

**修复**：补上 `listVersionStages` 的 import。

**附带教训**：`catch {}` 用于"阶段拉取失败退化为整表编辑"的兜底是合理的，但它同时掩盖了代码级错误。此类静默兜底建议仅在确认请求失败语义时使用，编码期错误应让构建期工具（ESLint no-undef）拦截。

## 问题二：调整阶段顺序后保存报错"stepIds 与 stepIndexes 不一致"

**现象**：在阶段编辑器中上移/下移阶段后点"保存切分"，后端报 `阶段 ware_souce_check 的 stepIds 与 stepIndexes 不一致`（`stage_service.py` 保存校验）。

**根因**：后端保存阶段切分时会按阶段顺序**同步重排 steps_json**（三期新增语义）。StageEditor 保存时用 `props.version.steps`（抽屉版本列表加载时的快照）计算 `stepIndexes`，但第一次保存重排后抽屉列表行里的 steps 快照没有刷新。第二次打开阶段编辑器时，前端按旧顺序算出的 `stepIndexes` 与库内新顺序的 stepId 位置映射对不上（两个集合不相等），命中后端一致性校验。

**时序**（以两阶段 A、B 为例，B 含步骤 s4,s5）：

1. 初始 steps 顺序 `s1|A(s2)|s3|B(s4,s5)`，抽屉加载快照；
2. 用户重排 B 到最前并保存：后端 steps_json 变为 `s1,s4,s5,s2,s3`，抽屉快照仍是旧顺序；
3. 再次打开阶段编辑器：下拉步骤标签"第N步"按旧快照编号，保存载荷里 `stepIds` 正确、`stepIndexes` 按旧顺序计算——与库内 stepId 的实际位置不一致 → 保存被拒。

**修复**（StageEditor.vue 两处）：

- 弹窗打开时先调 `refreshVersionSteps()`（已有方法，拉 `getVersion` 原位更新 `props.version.steps`）再加载阶段定义，保证步骤下拉与索引计算基于最新库内顺序；
- 保存成功后也刷新一次步骤快照，保证抽屉列表行与后续编辑器打开时拿到重排后的顺序。

## 涉及文件

- `web/src/views/hrm/configuration-task/components/VersionDrawer.vue`（补 import）
- `web/src/views/hrm/configuration-task/components/StageEditor.vue`（打开时/保存后刷新步骤快照）
- 用户说明：`web/public/docs/configuration-task.md`（无语义变化，不更新）

## 验证

- `npm run build:prod` 构建通过；
- 未做浏览器端到端实测（需启动前后端与 Agent 环境），建议按以下路径回归：版本管理 → 编辑弹窗确认步骤区显示阶段块 → 阶段编辑器重排阶段 → 保存 → 再次打开阶段编辑器 → 再次保存不报错。
