# 列表页满高布局约定（分页固定底部 + 表格内部滚动）

## 背景

项目列表页（带 `<pagination>` 的查询页）此前是文档流布局：表格按内容自然增高，分页紧跟在表格后面。结果是数据少时分页跑到页面中部、数据多时分页沉到很下面，且滚动条作用于整个页面（表头跟随滚动，看不到列名）。2026-10-27 引入统一约定。

## 约定内容

全局样式定义在 `web/src/assets/styles/ruoyi.scss`：

```scss
.list-page              // 页面根节点：height calc(100vh - 120px)、纵向 flex、gap 12px
.list-page__table       // 主表格容器：flex 1 1 auto、min-height 0、overflow hidden
.list-page__pager       // 分页容器：flex 0 0 auto
.list-page .pagination-container  // 覆盖全局分页容器 height:25px / margin-top:15px / padding:10px 20px
```

配套：`el-table` 需显式 `height="100%"`，配合 `.list-page__table` 产生表格内部滚动（表头固定）。

## 关键坑：不要用 height:100%

`.app-main` 是 `display:flex; overflow:auto; contain: layout size`，页面根节点的 `height:100%` 会退化为内容高度 → 表格按内容增高 → 整页出现滚动条、分页被推到底部。必须用 `calc(100vh - 120px)`（`大数据查询` 页已于 2026-10-28 改为 flex 拉伸方案，见下文「例外」）。

`120px` 估算依据：顶部导航 + 标签栏约 84px + `.app-container` 上下内边距 20px + 余量。底部十几像素留白属正常；关闭标签栏时留白增大到约 34px，如需自适应需引入运行时高度变量（当前项目未维护 `--header-height`，仅 CSS 有 `var(--header-height, 0)` 引用）。

## 例外：「大数据查询」不按本约定（2026-10-28）

`web/src/views/unidata/index.vue` 的页面根节点已**去掉 `calc(100vh - 120px)`**，改为：

```scss
.unidata-page { min-height: 0; min-width: 0; overflow-x: clip; }  // 不写显式 height
```

原因：该页是「SQL 编辑器 + 结果表」上下分割页、没有分页器，结果表列多时必然横向滚动。写死 `120px` 只要与该页真实可用高度差十几像素，`.app-main`（`overflow: auto`）就会多出一条**整页滚动条**，和表格自身的横向滚动条叠成"两条滚动条"（2026-10-28 用户反馈）。

可行的替代做法：`.app-main` 是 `grid-template-rows: auto 1fr` + `display:flex`，`.app-container`（`flex: 1 1 auto`）会被 **`align-items: stretch` 拉伸**到 app-main 高度——这是拉伸而非百分比高度，不受 `contain: size` 影响，因此**不需要** `height` 或 `calc`；横向溢出用 `overflow-x: clip`（不产生滚动容器）裁掉即可。

带分页的列表页继续沿用 `calc(100vh - 120px)`（改动面小、已回归），后续若要彻底根治，建议引入运行时可用高度变量（如 `--app-main-height`，由布局层 `ResizeObserver` 写入）统一替代 calc。

## 接入范围（截至 2026-10-27）

已接入 6 个：

| 模块 | 页面 |
|---|---|
| ticket | `ticket/index.vue`（工单列表） |
| ticket | `knowledge/index.vue` |
| ticket | `aiRepoMapping/index.vue` |
| ticket | `version/index.vue` |
| ticket | `logPullRecord/index.vue` |
| unidata | `datasource.vue`（数据查询配置） |

未接入 38 个（含分页页面共 44 个），其中约 30 个为可接入列表页：system 16、hrm 8、monitor 6、qtr 2、tool 1。以下类型不建议接入：

- 弹窗内分页：`system/role/authUser.vue`、`system/role/selectUser.vue`、`system/user/authRole.vue`、`system/dict/data.vue`、`tool/gen/importTable.vue`、`ticket/statistics/index.vue`（分页在「已排除工单」弹窗内）
- 详情内嵌组件：`ticket/components/detail-tabs/TicketDetailLogPullTab.vue`

## 接入检查清单

1. 根节点：`class="app-container list-page"`（保留原自定义类）
2. 主表格外包 `<div class="list-page__table">`，`el-table` 加 `height="100%"`
3. 分页外包 `<div class="list-page__pager">`
4. 检查页面内是否有多个分页：只处理属于页面主列表的那个
5. 检查是否有其他块（统计卡片、图表）与表格同级：它们会作为 flex item 占高，必要时给表格容器设 `min-height`
6. `npm run build:prod` 验证，重点看「显示/隐藏搜索」切换后布局

## 关联文档

- 用户说明：`web/public/docs/updates/2026-10-27-list-page-pagination-layout.md`