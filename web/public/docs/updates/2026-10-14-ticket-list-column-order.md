# 2026-10-14 工单列表列顺序自定义

## 变更内容

工单列表「列设置」在原有"勾选显示列"基础上新增**列顺序自定义**：

- **拖动排序**：列设置弹窗中按住行首拖动手柄上下拖动即可调整列顺序（基于已有依赖 sortablejs）。
- **编号排序**：每行序号输入框可直接修改，列移动到指定序号位置，其余列依次后移；越界自动收敛到首/尾。
- **顺序与显隐解耦**：取消勾选的列在顺序列表中保留位置，重新勾选回到原位；恢复默认同时重置显示列与顺序。
- **持久化**：用户配置 `sys_user_config('ticket', 'ticket_list_columns')` 的 `configValue` 从 `{ visibleColumns }` 扩展为 `{ visibleColumns, columnOrder }`；旧配置（仅 visibleColumns）加载时按默认顺序兜底，兼容无需迁移。
- **渲染改造**：主表格可配置列区块改为 `<template v-for="colKey in visibleColumnsInOrder">` 按配置顺序动态渲染，单元格模板保持不变；selection 列固定最左、操作列固定最右，不参与排序。

## 代码结构

- 新增 `web/src/views/ticket/hooks/useTicketColumnsState.js`：列选项定义、显示/顺序状态、加载/保存/归一化的模块级单例（弹窗与列表页共享同一份状态，避免两次调用 composable 产生独立副本）。
- 新增 `web/src/views/ticket/components/TicketColumnConfigDialog.vue`：列设置弹窗组件（勾选 + 拖动 + 编号排序），内部维护编辑副本，保存时写回共享状态并持久化。
- `useTicketList.js`：删除列配置重复定义，改为解构共享模块；新增 `orderedVisibleColumnKeys()` 导出。
- `index.vue`：旧列设置弹窗替换为组件；表格列改为按顺序动态渲染。

## 用户文档

- 新增 `web/public/docs/ticket/ticket-list-columns.md`（工单列表列设置使用说明）。
