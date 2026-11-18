# 大数据查询编辑器多标签页

## 需求

大数据查询页的 SQL 编辑器原先单会话：切一段 SQL 就得覆盖/复制走已有内容。用户要求编辑器上方（工具栏与「SQL 编辑器」标题之间）支持多标签并行编辑。

## 设计决策

- **一个 Ace 实例 + 标签状态层**：不渲染 N 个编辑器，`editorTabs` 数组承载 `{ id, name, sql }`，编辑区始终绑定当前标签。`sqlText` 从 `ref` 改为**可写 computed 代理当前标签**——既有全部读写点（编辑器 v-model、格式化、清空、历史/常用回填、导出默认 SQL、执行取选区兜底）零改动。
- **标签操作**：`addEditorTab`（名称 SQL N 顺序、跳过同名）、`removeEditorTab`（非空内容 `$modal.confirm` 二次确认；最后一个标签 `closable=false` 隐藏 ×，代码兜底重置新空标签；同步 `tabResultStates.delete` 释放结果）、`renameEditorTab`（`ElMessageBox.prompt`，去空格限 32 字符）。UI 用 `el-tabs type="card" editable`（原生 +/×）。**重命名触发**：dblclick 委托在标签栏容器 `onEditorTabBarDblclick`——经 `.el-tabs__item` 的 DOM id（EP `tab-nav` 渲染 `id="tab-{name}"`，已核实源码）反查标签，双击标签任意区域（含内边距）都命中；初版把 dblclick 只挂标签文字 span，点空白无反应，用户反馈后改为委托。
- **持久化（草稿语义）**：`unidata.editorTabs` localStorage 键存 `{ tabs, activeId }`；watch deep + **500ms 防抖**写入（打字期间不频繁写存储），写失败（配额满）仅 console.warn 不阻断编辑；`loadEditorTabs` 对结构做校验、非法/为空回退单默认标签（兼容首用与旧版本）。刷新恢复标签与激活项，等同 App 端"草稿自动保存"能力对齐。
- **与变量/执行的关系**：变量值仍按名字全局记忆（`unidata.queryVariables` 不变、跨标签共用）；`variableNames` 跟随当前标签 SQL；执行历史、常用 SQL、大批量导出默认 SQL 均作用于当前标签，语义不变。切换标签时 `clearErrorMarkers` 清掉上一标签的语法错误红标，避免误导。
- **分层**：状态与编排都在页面 `index.vue`（编辑器标签是页面自身交互，非跨页面复用能力，不抽组件/服务）；新组件零新增。

## 前端改动点

`web/src/views/unidata/index.vue`：sql-card 顶部 el-tabs 标签栏；`sqlText` ref→computed 代理；标签增删改/持久化/防抖函数；切换清标注 watch；`.editor-tabs` 样式（紧凑、标签名省略）。

## 验证

- `npm run build:prod` 通过（首跑出现已知偶发 worker 崩溃 `PostQueuedCompletionStatus`，重跑 exit 0）。
- 待实机：多标签切换/重命名/关闭确认/刷新恢复；localStorage 配额满场景仅告警。

## 结果区标签绑定（2026-11-18 追加）

- 每个标签各自持有查询结果与错误状态：`tabResultStates`（`ref(new Map())`，key=标签 id，value=`{ result, error, rawVisible }`）；`queryResult/queryError/errorRawVisible` 改为**可写 computed 代理当前标签**（getter 纯读不建条目，setter 经 `tabResultState(id)` 懒建），模板与导出/错误面板既有读写点零改动。
- **按发起标签回写**：`runQuery` 在发请求前捕获 `requestTabId` 并取该标签 state，then/catch 直接写 state 字段——执行期间用户切标签，结果仍落发起标签；语法错误 `markError` 仅在发起标签仍是当前标签时执行（共享 Ace 实例编辑的是当前标签内容，防止标注错页）。
- **生命周期**：结果只存内存不落盘（单次最多 1 万行，体量远超 localStorage 草稿量级）；`removeEditorTab` 关闭标签时 `tabResultStates.delete(tabId)` 释放；刷新页面结果清空（SQL 草稿仍恢复）。
- `queryError` 的 computed setter 保留原全局行为：错误内容变化时自动收起原始堆栈（`rawVisible=false`）。

## 注意事项

- 草稿只在本机浏览器，换环境不迁移；重要语句引导「保存常用 SQL」。
- 标签内容持久化包含完整 SQL 文本，与查询页数据源权限无关（只存文本不存结果）。

用户说明：`web/public/docs/unidata_query.md`「编辑器多标签」。更新记录：`web/public/docs/updates/2026-11-18-unidata-sql-editor-tabs.md`。
