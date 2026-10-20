# 2026-10-20 配置任务/用例执行器新增 type_text 动作与定位器变量插值

## 变更主题

1. **新增 `type_text`（逐键输入文本）动作**：对定位器元素逐字符真实键盘输入（`locator.press_sequentially`），每个字符触发完整 keydown/keypress/keyup/input 事件链。适配 Chosen.js 等只监听键盘事件的控件——此前 `fill` 能写入值但不触发过滤，导致此类控件无法自动化。
2. **定位器支持运行时变量插值**：`targetSnapshot.locators[*].locatorValue` 在构建 Playwright 定位器前做 `${var}` / `{{var}}` 变量替换，与 params 插值同源同语法。此前只有 params/assertions 参与插值，定位器里的变量写法不生效。

## 背景

prod 门店配置任务 2053467369917440 v6 阶段 waire_info 的 Chosen 多选下拉无法自动化：fill 不触发过滤、press 单键动作无法表达变长输入。实测确认可用序列为"点击开下拉 → 逐键输入 → 等待过滤 → 点选项 → Query"，其中输入内容与选项文本过滤都需要变量化（门店 ID 不固定）。

## 使用说明

- 动作类型：`type_text`，参数 `text`（兼容 `value` 别名），支持 `${变量名}`；定位器必填（按键/输入都落在定位器元素上）。
- 定位器变量示例：CSS 填 `li.active-result:has-text("${storeId}")`，运行时按变量值过滤文本包含匹配（`:has-text` 本身即"包含"语义）。
- 变量来源：任务级/版本级 `variables_json` + 运行级参数合并（优先级后者高）；未定义的变量保持原文不替换。
- 前端入口：步骤编辑器与详情弹窗的动作下拉新增"逐键输入文本"，参数单元格与详情表单均支持编辑。

## 变更文件

- `client_new/services/web_test_service.py`：`_resolve_locator` 对 targetSnapshot 做变量插值；`_execute_action` 新增 type_text 分支。
- `web/src/components/hrm/case/webcase/utils/shared.js`：动作选项加 `type_text`。
- `web/src/components/hrm/case/webcase/components/WebStepEditor.vue`：参数单元格编辑 UI。
- `web/src/components/hrm/case/webcase/components/WebStepDetailDialog.vue`：详情表单编辑 UI。
- `web/src/components/hrm/case/webcase/domain/stepDomain.js`：参数归一化与摘要展示。
- `client_new/tests/test_web_type_text_and_locator_vars.py`：8 个单测（插值/定位器替换/type_text 分发）。

## 验证

- 单测 8/8 通过；client_new 全量套件 118 通过（2 个失败为既有问题，与本改动无关：`test_agent_file_service::test_stat_rehashes_file_and_rejects_modified_content`、`test_ticket_ai_result_retry::test_retry_success_...`，在不带本改动的代码上同样失败）。
- 前端 `npm run build:prod` 构建通过。
- prod v6 已按新形态改库：4×press + 2 步 → `type_text ${storeId}` + 等待 + 点选项 `${storeId}`（31 步），版本变量 `storeId=7581` 可被运行参数覆盖。**type_text 动作需 Agent 客户端重打包部署后才生效**。

## 二期：录制自动区分 type_text / fill（同日追加）

- 机制：录制注入脚本新增 keydown 追踪——input/textarea 元素上出现真实可打印键（含 Backspace/Delete）即加入 `WeakSet` 标记；change 事件时该元素被标记过则记为 `type_text`（步骤名"逐键输入文本"，params.text），否则维持 `fill`（粘贴、自动填充、脚本赋值）。
- 不受影响的分支：checkbox/radio（空格快捷键不误判为打字）、file、button/submit/reset 类输入；Enter 单独走既有 press 步骤（Enter 不算打字）。
- rawEvent 增加 `inputMode` 字段（type_text / fill）便于运行记录溯源。
- 场景：在 Chosen 搜索框手动打字 → 录制出 type_text，回放自动走逐字符事件链，无需再手动改步骤；普通输入框粘贴/自动填充 → 仍记 fill。
- 验证：`node --check` 语法通过；stub DOM 环境真跑 5 场景断言全过（`tests/test_recorder_type_text_distinction.py`，教训：node --check 查不出运行时问题必须 stub 真跑）；全套件 119 过。**同样需 Agent 客户端重打包部署后生效**。

## 注意事项

- `press_sequentially` 的 timeout 是整个输入动作的总超时，默认步骤超时即可。
- `type_text` 前一般需要先点击打开下拉（Chosen 控件搜索框初始隐藏或需聚焦）。
- 变量插值作用于定位器全部类型（css/text/role 等），包括 `elementText`（用于多命中时的文本收敛）。
- 录制出的 type_text 若需要变量化，把 params.text 的固定值改成 `${变量}` 即可，变量在任务/版本/运行参数里给值。
