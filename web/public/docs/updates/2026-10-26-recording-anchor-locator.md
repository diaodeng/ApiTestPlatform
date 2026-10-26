# 录制锚点定位器：歧义元素自动生成语义锚点选择器

- 日期：2026-10-26
- 影响范围：Web 录制定位器快照生成（client_new Agent 端），需重打包 Agent 部署后新录制生效

## 背景与问题

录制生成的定位器在元素有多个同结构兄弟（如多个 Ant Design 筛选下拉、多个输入框）时，全部候选都会"匹配到多个元素"，回放只能靠 nth 序号兜底硬点第 N 个。序号是录制那一刻的快照，页面结构一变（下拉开合、筛选区增减）就会点错元素。典型案例：门店促销检查任务的「点击 Store 下拉 + 逐键输入门店编号」两步各耗满 300 秒步超时，靠索引兜底碰运气通过，且链式放大（点错下拉 → 输入框不可见 → 输入无效）。

## 实现方案

改动只在 Agent 端注入录制脚本（`client_new/services/web_test_service.py` 的 `RECORDER_SCRIPT`），服务端与回放执行端零改动（锚点选择器是普通 css 类型，Playwright 原生支持 `:has-text()`）。

### 生成时机

`buildLocators` 组装完常规候选（test_id/id/name/role/label/placeholder/text/css）后做唯一性分析：**仅当没有任何候选"唯一命中"**（即回放必然依赖 nth 兜底）时，才尝试生成锚点定位器。已有 id/data-testid 等稳定定位的元素不生成。

### 锚点算法

1. 目标元素自身生成"单层 css 记号"（`cssSelfToken`）：优先 id/testid/name/稳定 class，退化到裸标签名；不含祖先链与 nth。
2. 从 target 向上最多 6 层找祖先（Ant Design 表单控件内部嵌套普遍 4~5 层，字段名 label 挂在最外层容器，如 `search-form-item > item-control > ant-select > selection > rendered > input`）。
3. 每层祖先采集"字段名类"锚点文本（`collectAnchorTexts`）：祖先的 aria-label、title、直接子级 label 类元素文本；限 2~30 字符；**不深入业务内容区**（避免锚到会变化的业务数据）。长文本优先排序（"Store Name" 优于 "Store"，减少子串误命中）。
4. 每层组装 `"{祖先CSS}:has-text(\"{锚点文本}\") {目标自身CSS}"` 形态选择器，**录制当场验证**：命中数必须恰好为 1 且就是目标元素，不过则试下一候选/上一层，全部不过就放弃（宁缺毋滥，不生成会点错元素的假锚点）。

### 录制端验证的 `:has-text` 模拟

原生 `document.querySelectorAll` 不认识 Playwright 专属的 `:has-text()`。`resolveAnchorSelector` 把选择器拆成"基础祖先 CSS + 锚点文本 + 后代 CSS"三段：基础段原生解析，文本段用 `textContent` 包含匹配模拟（与 Playwright 的 `:has-text` 子串语义一致），后代段在命中节点内 scoped 查询。`analyzeLocator` 对含 `:has-text` 的选择器自动走该拆解验证（`parseAnchorSelector` 逆拆），保证锚点候选的 `matchCount`/`uniqueness` 字段正确、能参与既有优先级排序。

### 效果示例

两个同结构筛选块（Store/Type）中录制 Store 输入框，此前候选是 `role:textbox nth=0`（全页 2 个，靠索引兜底），现在生成：

```css
div.search-form-item:has-text("Store") input.ant-select-search__field
```

`priority=0`、`uniqueness=unique` 排首位，回放按业务语义收敛，不再依赖位置序号。

## 已验证场景（Node 模拟 DOM 直跑注入脚本函数段）

1. **歧义页面生成**：Store/Type 两个同构筛选块，Store 输入框生成 `div.search-form-item:has-text("Store") input.ant-select-search__field` 且排首位（unique）。
2. **子串 label 防误判**：label 为 "Store" 与 "Store Type" 时，`:has-text("Store")` 两块都命中不唯一、`Store Type` 命中块里也没有目标元素，两个锚点候选都被唯一性验证拒绝，正确放弃（不生成假锚点）。
3. **唯一元素不生成**：有稳定 id 的元素不触发锚点流程。

## 边界与已知限制

- 下拉选项（Ant Design 弹层挂在 body 末尾，不在表单容器祖先内）锚点覆盖不到，继续走 `role:option name` 等既有候选（实测该形态本身最稳）。
- 锚点文本选自字段名类短文本，理论上字段文案改版会导致锚点失效，但此时会自动落回既有候选链（role/css/text + nth 兜底），不会比现状更差。
- 存量录制不受影响：锚点只在新录制时生成；旧版本 Agent 的回放端无需升级也能执行锚点选择器（普通 css）。

## 部署

重打包 client_new Agent 即可；新录制保存的步骤即带锚点定位器。
