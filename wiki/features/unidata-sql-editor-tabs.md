# 大数据查询编辑器多标签页

## 需求

大数据查询页的 SQL 编辑器原先单会话：切一段 SQL 就得覆盖/复制走已有内容。用户要求编辑器上方（工具栏与「SQL 编辑器」标题之间）支持多标签并行编辑。

## 设计决策

- **一个 Ace 实例 + 标签状态层**：不渲染 N 个编辑器，`editorTabs` 数组承载 `{ id, name, sql }`，编辑区始终绑定当前标签。`sqlText` 从 `ref` 改为**可写 computed 代理当前标签**——既有全部读写点（编辑器 v-model、格式化、清空、历史/常用回填、导出默认 SQL、执行取选区兜底）零改动。
- **标签操作**：`addEditorTab`（名称 SQL N 顺序、跳过同名）、`removeEditorTab`（非空内容 `$modal.confirm` 二次确认；最后一个标签 `closable=false` 隐藏 ×，代码兜底重置新空标签；关闭激活标签后选中相邻标签）、`renameEditorTab`（双击标签，`ElMessageBox.prompt`，去空格限 32 字符）。UI 用 `el-tabs type="card" editable`（原生 +/×），标签名走 `#label` 插槽挂 dblclick。
- **持久化（草稿语义）**：`unidata.editorTabs` localStorage 键存 `{ tabs, activeId }`；watch deep + **500ms 防抖**写入（打字期间不频繁写存储），写失败（配额满）仅 console.warn 不阻断编辑；`loadEditorTabs` 对结构做校验、非法/为空回退单默认标签（兼容首用与旧版本）。刷新恢复标签与激活项，等同 App 端"草稿自动保存"能力对齐。
- **与变量/执行的关系**：变量值仍按名字全局记忆（`unidata.queryVariables` 不变、跨标签共用）；`variableNames` 跟随当前标签 SQL；执行历史、常用 SQL、大批量导出默认 SQL 均作用于当前标签，语义不变。切换标签时 `clearErrorMarkers` 清掉上一标签的语法错误红标，避免误导。
- **分层**：状态与编排都在页面 `index.vue`（编辑器标签是页面自身交互，非跨页面复用能力，不抽组件/服务）；新组件零新增。

## 前端改动点

`web/src/views/unidata/index.vue`：sql-card 顶部 el-tabs 标签栏；`sqlText` ref→computed 代理；标签增删改/持久化/防抖函数；切换清标注 watch；`.editor-tabs` 样式（紧凑、标签名省略）。

## 验证

- `npm run build:prod` 通过（首跑出现已知偶发 worker 崩溃 `PostQueuedCompletionStatus`，重跑 exit 0）。
- 待实机：多标签切换/重命名/关闭确认/刷新恢复；localStorage 配额满场景仅告警。

## 注意事项

- 草稿只在本机浏览器，换环境不迁移；重要语句引导「保存常用 SQL」。
- 标签内容持久化包含完整 SQL 文本，与查询页数据源权限无关（只存文本不存结果）。

用户说明：`web/public/docs/unidata_query.md`「编辑器多标签」。更新记录：`web/public/docs/updates/2026-11-18-unidata-sql-editor-tabs.md`。
