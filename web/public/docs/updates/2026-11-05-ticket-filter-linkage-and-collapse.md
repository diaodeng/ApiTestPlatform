# 2026-11-05 工单筛选联动与折叠区显示改版

## 变更主题

工单列表页与工单统计页的筛选区改造：项目-模块精细化联动、模块下拉候选收敛、「更多筛选」折叠区显示行为改版、新增筛选显示设置。

## 具体变化

### 1. 项目与模块联动规则（列表页 + 统计页，同一语义）

旧版：项目筛选任何变化都会清空「模块」和「模块Code」的全部已选项。

新版按操作类型区分：

- 增加勾选项目：模块、模块Code 均不变，不自动补充；
- 减少勾选项目：仅剔除属于被移除项目的模块；模块Code 保留（跨项目字符串条件）；
- 清空全部项目：系统模块全清；模块Code 保留。

### 2. 模块下拉候选范围收敛

- 已选项目：只显示所选项目的模块；
- 未选项目且模块条件无值：候选为空，placeholder 提示「请先选择项目」；
- 未选项目但模块条件有值（默认筛选回填/先选后清场景）：回退全量候选，保证已选值可见。

列表页模块全量数据改为一次拉取缓存复用，并维护 moduleId→projectId 映射供联动剔除使用。

### 3. 「更多筛选」折叠区改版（列表页）

- 折叠区从整体 `v-if` 改为逐条件 `v-show`：折叠不再销毁组件，已填条件值与组件状态（如 UserSelect 回显）不丢失；
- 收起时展开按钮上以徽标数字提示折叠区内生效条件的个数；
- 首次进入不再因默认筛选配置有值而自动展开，改为默认收起+数字提示；新增「自动展开」开关（默认关）可恢复旧行为。

### 4. 筛选显示设置（列表页新增）

「展开更多筛选」旁新增齿轮按钮，弹窗内可：

- 勾选常驻外显的条件（pinnedFilters），收起状态下仍显示在筛选栏；
- 开关"首次进入自动展开折叠区"。

设置随默认筛选配置（`sys_user_config` 的 `ticket/ticket_list_filters`）持久化，web/App 共用；`configValue` 结构扩展 `pinnedFilters`、`autoExpandMoreFilters` 字段（旧配置缺失时按默认值处理，向后兼容）。

### 5. 默认筛选回填有效性收敛

应用默认筛选配置后，按回填的项目范围重载模块候选，并剔除不在候选内的模块/模块Code 失效值（旧版配置回填不做校验）。

## 涉及文件

- `web/src/views/ticket/index.vue`：联动 watch 三态化、筛选区模板 v-show 化、徽标、设置弹窗、回填收敛
- `web/src/views/ticket/hooks/useOptions.js`：模块候选加载（缓存+空态规则+moduleId→projectId 映射）
- `web/src/views/ticket/hooks/useTicketList.js`：配置结构扩展 pinnedFilters/autoExpandMoreFilters、自动展开开关化
- `web/src/views/ticket/statistics/index.vue`：统计页同步联动语义与空态规则
- `web/public/docs/ticket/ticket-list-filters.md`：新增用户说明

## 用户说明

见 [工单列表筛选与显示设置](../ticket/ticket-list-filters.md)。
