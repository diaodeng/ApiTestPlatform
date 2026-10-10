# 大数据查询按钮布局重构（按操作对象分三组）

按 UI/UX 建议完成按钮位置重构——核心原则：**编辑器操作、查询管理、结果操作分三组，不再挤在编辑器下方同一条工具栏**。

## 布局调整

- **SQL 编辑器标题栏右侧（仅作用于编辑器）**：格式化（魔棒）、保存为常用 SQL（星标）、编辑器全屏（新增：fixed 铺满视口）。
- **编辑器下方（查询执行区，左侧主按钮）**：「执行查询」（主按钮，悬停提示 Ctrl+Enter / 选中执行）、「清空」（改为垃圾桶图标 + tooltip）、「查询记录 ▾」（**执行历史 + 常用 SQL 合并**的下拉）；行尾低干扰快捷键提示（Ctrl+Enter 执行 · Ctrl+Space 补全 · 右键树节点可复制）。
- **结果区右上角（仅结果操作）**：「复制」全部行（TSV，可粘贴 Excel，新增）、「导出 ▾」（已加载结果 Excel/CSV + 大批量导出 + 导出任务，合并为一个下拉；无结果时 Excel/CSV 置灰，大批量/任务仍可用）、「全屏」（结果区全屏，新增）。
- **顶部工具栏**：只保留数据源、引擎与「查询设置」（最大行数/超时收进 Popover，含限制说明）；不再放导出类按钮。
- **左侧库表面板**：标题右侧新增「折叠全部」图标（刷新图标保留），均为 link 图标 + tooltip。

## 涉及文件

`web/src/views/unidata/components/SqlAceEditor.vue`（新增标题栏与全屏，对外 emit format/save）、`web/src/views/unidata/components/QueryResultTable.vue`（新增结果工具栏/复制全部/导出下拉/全屏，can-export 属性 + export 事件）、`web/src/views/unidata/index.vue`（底部精简、查询设置 Popover、树折叠、事件接线）。
