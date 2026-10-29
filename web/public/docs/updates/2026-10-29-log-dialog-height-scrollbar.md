# 全屏弹窗右侧多出一条竖向滚动条（DB 在线查看 / 日志查看器）

用户反馈：「DB 在线查看」弹窗右侧有一条竖向滚动条，而且只能拖动十几像素。

## 现象

- 弹窗是全屏（`el-dialog fullscreen`），右侧边缘出现一条**几乎占满整列**的竖向滚动条，滑块几乎与轨道等高；
- 拖动它几乎没有效果（可滚动距离只有十几像素），属于"多余但刺眼"的滚动条；
- 「工单日志查看器」（`LogViewerDialog`）是同一套弹窗结构，存在完全相同的问题。

## 根因

全屏弹窗的高度被写成了估算值：

```css
/* 修复前 */
.ticket-db-viewer-dialog .el-dialog__body { height: calc(100vh - 56px); }
.ticket-log-viewer-dialog .el-dialog__body { height: calc(100vh - 56px); }
```

而 Element Plus 的全屏弹窗实际结构是：

| 元素 | 实际尺寸 |
|---|---|
| `.el-dialog.is-fullscreen` | `height: 100%`（= 100vh）、`padding: 16px`、**`overflow: auto`** |
| `.el-dialog` 内容盒高度 | `100vh - 32px`（上下内边距各 16px） |
| `.el-dialog__header` | 标题行高 24px + `padding-bottom: 16px` ≈ 40px |
| 真实可用高度 | `100vh - 32 - 40 = 100vh - 72px` |

`56px` 比真实的 `72px` 少了 `16px` → 内容比内容盒高 `16px` → `.el-dialog.is-fullscreen` 自带的 `overflow: auto` 立刻生效，浏览器就在弹窗右边画了一条"只能滚 16px"的整列滚动条。

同类问题在 2026-10-28「大数据查询」页也出现过（外层容器用 `calc(100vh - 120px)` 估算导致整页多一条滚动条），本质都是**用 magic number 猜视口可用高度**。

## 修复

全屏弹窗统一改成「标题栏固定 + body 由 flex 撑满剩余高度」，不再估算：

```css
.el-dialog.is-fullscreen.ticket-db-viewer-dialog {   /* 同样适用于 .ticket-log-viewer-dialog */
  display: flex;
  flex-direction: column;
  overflow: hidden;          /* 覆盖 EP 的 is-fullscreen: overflow auto */
}
.el-dialog.is-fullscreen.ticket-db-viewer-dialog .el-dialog__header { flex: none; }
.el-dialog.is-fullscreen.ticket-db-viewer-dialog .el-dialog__body {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
}
```

配套改动：

- `DbViewerDialog.vue`：`.db-viewer-content` 由 `height: calc(100vh - 140px); min-height: 420px` 改为 `height: 100%; min-height: 0`（高度由 body 的 flex 尺寸提供）；
- `LogViewerDialog.vue`：`.log-viewer-content` 本来就是 `height: 100%`，无需改动；
- 删除两处**页面级重复覆盖**：`views/ticket/index.vue` 与 `views/ticket/components/TicketDetailWithList.vue` 里 `.ticket-page :deep(.ticket-log-viewer-dialog .el-dialog__body) { height: calc(100vh - 56px) }`。这两条选择器特异性更高，会把组件内修好的规则再次压回去，现在只保留 `overflow: hidden`，高度交给组件自身。

选择器用 `.el-dialog.is-fullscreen.ticket-xxx-dialog`（而非 `.ticket-xxx-dialog`）是为了压过 EP 的 `.el-dialog.is-fullscreen { overflow: auto }`（同权重下靠更具体的选择器取胜，不依赖 CSS 打包顺序）。

## 影响范围

- 仅前端样式：`web/src/components/ticket/DbViewerDialog.vue`、`web/src/components/ticket/LogViewerDialog.vue`、`web/src/views/ticket/index.vue`、`web/src/views/ticket/components/TicketDetailWithList.vue`；
- 接口、后端、数据均不变；
- 视觉变化：弹窗底部内容（分页、导出按钮）不再被那条滚动条顶动；窗口很矮时内容在 body 内部滚动，不再出现"能拖十几像素"的弹窗级滚动。

## 验证

- `cd web && npx vite build --logLevel info`：构建通过（exit 0）；
- 数值核对：按 EP 2.10.7 主题（`--el-dialog-padding-primary: 16px`、标题行高 24px + `padding-bottom: 16px`）推导真实可用高度 `100vh - 72px`，与写死的 `56px` 相差 16px，与截图里"滑块几乎占满轨道、只能滚十几像素"的现象一致；
- 未执行：浏览器实操回归（本地无 headless 浏览器，页面需登录态与真实拉取记录）。

## 用户说明

见 [工单日志查看器使用说明](../ticket_log_viewer.md)（2.1 界面布局、6.2 界面说明、Q8）。