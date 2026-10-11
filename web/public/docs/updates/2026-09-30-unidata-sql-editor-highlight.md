# 大数据查询 SQL 编辑器升级：关键字高亮

- 大数据查询页的 SQL 编辑器从纯文本 textarea 升级为 **Ace 编辑器**（复用项目既有 `vue3-ace-editor` + `ace-builds` 依赖，零新增依赖）：
  - **SQL 关键字高亮**：关键字、字符串、数字、注释着色（`ace/mode/sql`）；
  - 行号显示、当前行高亮；
  - `Ctrl+Enter`（Mac `Command+Enter`）执行快捷键保留；
  - SQL 上限 20000 字符保留：超限自动截断并提示一次（等价原 textarea 的 maxlength 行为）；
  - 空内容时显示 placeholder 提示文案。
- 实现说明：新增页面级轻量封装 `web/src/views/unidata/components/SqlAceEditor.vue`（静态引入 `mode-sql`/`theme-github`，关闭 SQL 模式 worker 避免无谓的 worker 加载报错），不改动项目公共的 `ace-editor.vue` 通用封装（避免影响 hrm/monitor 等其他使用方）。
- 配色补充（同日迭代）：github 主题对 SQL 关键字仅「加粗黑字」、当前行为淡黄底，观感不明显；已按主流数据库 IDE（DataGrip/VS）风格覆盖 token 配色——关键字蓝加粗、字符串暗红、数字绿、注释灰斜体、函数紫、当前行淡蓝底。
- 空态与字号迭代（同日迭代）：placeholder 提示改为编辑器**居中悬浮**（原左上角对齐会压到行号栏、叠在当前行底色上显突兀），颜色更淡、字号 14px；编辑器正文字号 14px → **15px**。
- 选中执行（同日迭代）：编辑器里**选中了部分语句时，「执行查询」/`Ctrl+Enter` 只执行选中内容**（自动去掉误选的前导分号），无选区时执行全部——编辑器可以粘贴多条语句逐段选中执行；预校验（单条只读+语法解析）对实际提交的 SQL 同样生效。
- 后端无任何改动；查询预校验、常用 SQL、导出等功能行为不变。

涉及文件：`web/src/views/unidata/components/SqlAceEditor.vue`（新增）、`web/src/views/unidata/index.vue`（替换编辑器）。
