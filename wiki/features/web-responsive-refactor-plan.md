---
title: Web 前端响应式改造清单（含操作列下拉化）
type: feature
status: plan
created: 2026-11-16
updated: 2026-11-16
---

# Web 前端响应式改造清单（含操作列下拉化）

## 一、目标与范围

- **目标**：让现有 Vue3 + Element Plus 后台在平板/小屏（<992px）下可用：主布局不溢出、筛选区不错乱、弹窗表单完整可操作、宽表格可横向滚动。
- **明确不做**：不追求手机端像素级体验；不更换前端框架（Element Plus 渗透率 el-table 104 文件 / el-form 130 文件 / el-dialog 100 文件，换框架等于重写）。
- **底座现状**：`web/src/layout/index.vue` 已自带 <992px mobile 模式（侧边栏变抽屉），框架级骨架免费，改造集中在业务页面。

## 二、统一改造规范（先定模式，再逐页套用）

### 2.1 操作列下拉化（本次新增重点）

现状：78 个文件 / 约 110 个操作列，81% 为 `fixed="right"`，典型 2~5 个 link 图标按钮，列宽 70~400px。

**统一模式**（参考现成模板 `views/ticket/logPullRecord/index.vue`）：

1. **操作列保留 `fixed="right"` 不变**，列宽统一收敛为 `width="70"`~`"90"`（单按钮触发器所需宽度）。
2. 默认展开的多个操作按钮 **收敛为 1 个触发按钮**：文案（如 `操作`）或图标（`MoreFilled`）均可，推荐统一用 `el-button link type="primary" icon="MoreFilled"`，与既有先例一致。
3. 点击触发 `el-dropdown trigger="click"`，`@command="(cmd) => handleRowCommand(cmd, scope.row)"`，每个 `el-dropdown-item` 对应一个原操作。
4. **保留权限**：`v-hasPermi` 直接挂在 `el-dropdown-item` 上（已有 3 处先例验证有效；指令实现是无权限时移除 DOM，下拉项同样适用）。
5. **保留行状态**：原按钮上的 `:disabled`（行状态控制）迁移到 `el-dropdown-item`。
6. **危险操作隔离**：删除等危险项置底，加 `divided` + `class="danger-dropdown-item"` 标红（复用 logPullRecord 的 `:deep` 样式，可抽成公共样式）。
7. 按钮语义保留 tooltip 场景：原纯图标按钮有 `el-tooltip` 说明的，改为下拉项文字即可，无需 tooltip。
8. 插槽透传的表格（`components/hrm/util-data-table/` 5 个文件，操作列为 `<slot name="tableOperate">`）：改造落到各父组件，公共组件只提供标准触发器子组件。

**建议沉淀公共子组件** `components/Common/RowActionDropdown.vue`（props：`actions`（含 command/label/icon/perm/disabled/danger）、`row`），避免 110 个操作列各自手写 dropdown。

### 2.2 筛选区/表单固定宽度清理

- 约 **450 处**硬编码 px（width 398 / max-width 35 / min-width 17），重灾区：`views/ticket/index.vue`（24 处）、`views/ticket/logPullRecord/index.vue`（17）、`CredentialDialog.vue`（11）、`views/unidata/index.vue`、`views/ticket/statistics/index.vue`。
- 规则：筛选项内联 `style="width: 260px"` → el-form 栅格（`el-row :gutter` + `el-col :xs=24 :sm=12 :md=8`）或 `min-width + flex: 1` 自适应；`max-width` 语义保留可不动。
- 密集模块：ticket、system、unidata。

### 2.3 弹窗与表单

- 100 个 el-dialog 文件：px 宽度改 `width="80%"`（或保留 px 但补 `max-width: 92vw`）；约一半已是百分比，天然自适应。
- 130 个 el-form 文件：多列 label-width 表单套 `el-col :xs=24 :md=12`。

### 2.4 表格小屏策略

- el-table（104 文件）小屏统一 **接受横向滚动**，不做移动端重设计；去掉与滚动冲突的过度压缩。
- `fixed` 列只保留操作列（下拉化后 70~90px）与必要主键列，减少小屏遮挡。
- echarts 仅 5 个文件且已有 resize 自适应，不专项处理。

### 2.5 其他统一项

- `index.html` viewport 的 `maximum-scale=1, user-scalable=no`：保留（后台场景防误缩放），如后续要手机端再评估。
- 巨型文件 `views/ticket/syncAutomation/index.vue`（6800+ 行）：单独排期，逐列逐块改，禁止一次性大改。

## 三、分期实施清单

每阶段完成后验证：DevTools 切 768px/375px 两档，检查主容器无横向溢出、筛选区不错乱、弹窗可完整操作。

### 阶段 0：规范与公共组件（先行，约 0.5~1 天）

| # | 事项 | 说明 |
|---|---|---|
| 0.1 | 沉淀 `RowActionDropdown` 公共子组件 | 按 2.1 规范实现，含危险项样式 |
| 0.2 | 定稿筛选区栅格/自适应写法规范 | 按 2.2/2.3，可写成本文档附录 |
| 0.3 | 以 `logPullRecord` 为样板页面验收改造模式 | 已是下拉方案，作为基准 |

### 阶段 1：试点模块 — system 域（29 页，约 2~3 天）

- 重点：`views/system/user`（操作列 5 按钮 w150）、`views/system/role`（4）、`views/system/apikey`（4）、`views/system/credential`（4+2，含 CredentialStepsEditor/CredentialDialog 已有 @media 可衔接）。
- 同步清理该模块 px 固定宽度与弹窗宽度。

### 阶段 2：ticket 域（29 页，约 3~4 天）

- 重点：`views/ticket/index.vue`（px 24 处 + 操作列 5 圆形按钮 w240）、`logPullRecord`（px 17，操作列已是下拉，仅清理宽度）、`views/ticket/statistics`、`TicketDetailWithList.vue`（4 按钮）、`TicketDetailLogPullTab.vue`。
- `syncAutomation/index.vue` 在本阶段末单独处理（10+ 个子表操作列各 1~2 按钮，主要清理 `width="110px"` 不规范写法与内联 px）。

### 阶段 3：hrm 域（41 页，约 3~5 天）

- 重点（按钮数 top）：`configuration-task/components/VersionDrawer.vue`（8 按钮 w340）、`TaskTab.vue`（6 按钮 w400）、`desktopcase/index.vue`（5 按钮 w370 + 另两列）、`RunRecordTab.vue`（4）、`forward/index.vue`、`report/index.vue`。
- 组件：`components/hrm/table-logic-common.vue`（5）、`webcase/WebStepEditor.vue`（5）、`mock/response_list_dialog.vue`（4）、5 个 util-data-table 插槽透传落到父组件。
- 该域已有 webcase @media 模式可复用；页面数最多，可按 desktopcase → configuration-task → webcase → 其余 拆子批。

### 阶段 4：monitor / tool / qtr（24 页，约 1.5~2 天）

- 重点：`views/monitor/job/index.vue`（5 按钮 w270，全带 v-hasPermi）、`views/qtr/job/index.vue`（5+2）、`views/tool/gen/index.vue`（5 按钮 w330）。
- monitor 其余多为只读监控页，工作量低。

### 阶段 5：unidata / dashboard / 其余零散（约 1~1.5 天）

- `views/unidata`（8 页，datasource 操作列 3 按钮 w210）、`views/dashboard`、login/register、404 等。

## 四、验收标准（每阶段通用）

1. <992px 时侧边栏为抽屉模式，主内容区无横向溢出（表格自身滚动除外）。
2. 操作列均为单触发按钮 + 下拉，列宽 ≤90px，权限项与行状态 disabled 行为与改造前一致。
3. 危险操作（删除类）在下拉中置底、分隔线、标红。
4. 弹窗在 375px 宽度下可完整看到表单字段并提交。
5. 对应模块的用户说明文档（`web/public/docs`）如有截图/操作描述涉及按钮布局的，同步更新。

## 五、风险与注意事项

- **v-hasPermi 是移除 DOM**：无权限时下拉项直接消失，若某操作列全部项无权限会出现"空下拉"，公共组件需处理（无可见项时隐藏触发按钮）。
- **dropdown 在表格滚动容器内**：el-dropdown 默认 teleport 到 body，横向滚动表格时菜单不会跟随列滚动，属可接受行为，验收时确认无遮挡即可。
- **util-data-table 插槽透传**：5 个公共表格组件的父组件都要逐一改，容易漏；改造时以 grep `tableOperate` 清单为准。
- **syncAutomation 巨型文件**：只做局部替换，不顺手重构。
- 行为回归：下拉化后 `handleRowCommand` 必须复用原按钮的 handler，不重写业务逻辑。

## 六、工作量汇总

| 阶段 | 内容 | 预估 |
|---|---|---|
| 0 | 规范 + 公共组件 | 0.5~1 天 |
| 1 | system 域 | 2~3 天 |
| 2 | ticket 域 | 3~4 天 |
| 3 | hrm 域 | 3~5 天 |
| 4 | monitor/tool/qtr | 1.5~2 天 |
| 5 | unidata/零散 | 1~1.5 天 |
| 合计 | | **约 11~16 天**（单人） |
