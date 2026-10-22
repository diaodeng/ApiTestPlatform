# 2026-10-22 步骤详情弹窗布局改版——动作类型与参数同栏

## 变更内容

步骤详情编辑弹窗（Web 用例与门店配置版本共用组件 WebStepDetailDialog）按"动作相关信息聚在一起、步骤通用信息弱化"原则改版：

1. **步骤概览行**（新增，顶部一行）：序号 + 步骤名称输入框 + 启用/停用开关，步骤身份信息集中一处。
2. **动作配置卡片**（改版）：左侧固定宽度为动作类型下拉，下拉下方实时显示该类型的中文说明文案（24 种动作类型逐一编写，见 `webcase/utils/shared.js` 的 `actionTypeHints`）；右侧为该类型对应的参数区（原各 `v-else-if` 参数区块整体迁入）。动作类型切换时右栏参数区与说明文案联动刷新；动作本身无参数且需要元素定位时，右栏显示占位提示"本动作无需额外参数，请在下方「元素定位」配置要操作的元素"。
3. **执行参数行**（弱化）：超时(ms)、思考(ms)、失败后继续执行、记录来源（改为只读 el-tag 大写展示）等步骤通用参数集中到动作配置卡片底部的弱化样式行。
4. **元素定位卡片**：标题由"定位与快照"改为"元素定位"；头部新增上下文提示"当前动作「××」将作用于以下元素"；"步骤元素ID"输入框从原基础区移到卡片头部内联；快照字段（元素文本/指纹/稳定分/页面URL/FrameURL）与定位器列表保持卡片内不变。
5. 小屏（≤900px）双栏自动退化为上下堆叠。

## 缺陷修复（实施过程中发现并修复）

计算属性 `currentActionTypeHint` / `currentActionTypeLabel` 初版误用 `currentStep.value`（`currentStep` 是 prop 而非 ref），运行时 ReferenceError 导致说明文案为空、且影响同渲染分支的参数区显示（click 步骤显示成 goto 参数区）。已改为读 `props.currentStep`。

## 影响范围

- `web/src/components/hrm/case/webcase/components/WebStepDetailDialog.vue`（模板重构 + 计算属性修复）
- `web/src/components/hrm/case/webcase/utils/shared.js`（新增 `actionTypeHints` 映射）
- `web/src/components/hrm/case/webcase/styles/web-step-editor.scss`（新增约 120 行布局样式）
- 两个入口共用：Web 用例编辑（web_case_use.md 4.2 节）与门店配置版本编辑（configuration-task.md 版本章节），文档已同步。

## 验证

- `npm run build:prod` 构建通过。
- 浏览器实测（dev 环境，门店配置任务 v12）：概览行渲染、动作类型说明文案、无参数占位提示、执行参数弱化行、定位卡片上下文提示与元素ID内联、类型切换联动（点击元素→固定等待→还原）、小屏堆叠均正常。

## 注意事项

- 弹窗内切换动作类型会直接改写编辑器内存中的步骤对象（与旧版行为一致，弹窗无取消回滚语义），未保存前可随时再改回。
- 纯前端变更，需重建 dist 部署后生效。
