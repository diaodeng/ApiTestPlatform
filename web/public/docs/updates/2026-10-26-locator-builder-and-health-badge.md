# 定位器生成器与健康度徽标（PR-2 前端）

- 日期：2026-10-26
- 前置：PR-1 服务端探针接口 + Agent locator_probe 命令已合入（`6c064cab`），wiki 设计文档 `wiki/features/web-locator-health-and-builder.md`
- 影响范围：Web 用例编辑器与门店配置版本编辑器共用的步骤详情弹窗；纯前端改动需重建 dist + 部署新服务端（探针接口）+ 重打包 Agent（locator_probe 命令）

## 交付内容

### 1. 定位器生成器（LocatorBuilder.vue，新增组件）

步骤详情弹窗「元素定位」卡片的新入口：头部「生成器新增」、每条定位器行尾「生成器」（编辑既有候选，原位替换）。

- **四种定位方式**（radio 切换，带中文说明）：CSS 选择器（默认，四段拼接）、角色 Role、文本 Text、属性（id/name/data-testid/placeholder）；
- **CSS 四段拼接**：锚点容器（tag+class）→ 容器文字（`:has-text`）→ 目标元素（tag+class）→ 附加条件（文本包含 / 取第 N 个映射为 `>> nth=N-1` 与 `locatorValue.nth`）；
- **实时拼接与中文语义解释**：输入变化即重拼选择器并更新解释文案（"在 class 为 search-form-item 的容器内，该容器包含文字 Store，找 class 为 ant-select-search__field 的 input 元素"）；
- **Agent 实测验证**：`POST /hrm/web-case/locator-probe`（30s 前端超时），Agent 临时无头浏览器解析选择器返回 count + 前 5 个元素文本/可见性摘要；
- **保存护栏**：命中 0 → 红条、禁止"保存并设为首选"；命中 >1 → "保存并设为首选"弹确认框（回放取第 1 个）；命中 1 → 直接过；
- **预填解析**：编辑既有候选时 `parseAnchorCss` 把 `div.x:has-text("t") input.y >> nth=1` 拆回各段（与录制端 parseAnchorSelector 同语义）；复杂选择器（多级中间层）无法完整回填时保留原样不误导。

### 2. 健康度徽标（WebStepDetailDialog 内）

每条定位器标题旁的只读小标签，数据源为录制快照的 `uniqueness` 字段（锚点定位器功能已落库）：

| 徽标 | 含义 |
|---|---|
| 绿「唯一命中」 | 录制页面上唯一命中目标元素 |
| 黄「靠序号/多命中」 | 多元素匹配，回放按序号取第 N 个 |
| 红「未命中」 | 录制时未命中任何元素 |

无 uniqueness 字段的存量录制不显示徽标（不打扰）。

### 3. 配套改动

- `web/src/api/hrm/web_case.js`：新增 `probeLocator(data)`（30s 超时）；
- `locatorDomain.js`：新增 `insertLocator(step, locator, setPrimary, editing)`——编辑原位替换 / 新增追加 / 置顶复用 `setPrimaryLocator`。

## 已验证

- `npm run build:prod` 构建通过；
- 服务端 10 个探针契约测试全过（PR-1，`6c064cab`）；
- 未做浏览器实测（无 dev 环境浏览器），剩余风险：生成器预填解析对多级中间层选择器只回填末段（设计如此，不破坏原值）；探针在需登录页面的误判已在面板提示与用户文档中说明。

## 部署

1. 部署新服务端（探针接口 + 权限点 `hrm:webCase:locatorProbe`，权限随菜单同步自动落库，需给角色授权）；
2. 重建前端 dist 并部署；
3. 重打包 client_new Agent（`locator_probe` 命令处理）。
