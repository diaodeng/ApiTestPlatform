# 2026-11-10 mitmproxy 管理本地规则弹窗表格布局优化

## 变更主题

「管理本地规则」弹窗与规则表格可读性优化（用户反馈弹窗太小、表格无线框、路径列被挤窄、操作列随滚动隐藏）：

1. **弹窗宽度 90% 主窗口**：原 `wide` 档（min(1040px, 94vw)）在宽屏主窗口下不够宽，改为 `modalClass: rules-modal` → `width: 90vw`、取消 max-width 限制。
2. **表格线**：规则表格由 `kv-table` 换为专用 `rules-table` 样式——全边框线（th/td 均 1px 边框）、表头浅底加粗。
3. **单元格不换行**：全部单元格 `white-space: nowrap` + 溢出省略；规则名/匹配/路径/响应文件列补 `title` 悬停看全文。
4. **列宽调整**：规则名 18%、匹配 14%、路径 30%（不再被挤窄）、状态码 60px、响应文件自动占剩余、操作列 150px 固定。
5. **操作列固定右侧**：`position: sticky; right: 0` + 不透明背景，横向滚动时启停/编辑/删除按钮始终可见。

## 实现

- `app.css`：新增 `.modal.rules-modal` 与 `.rules-table` 样式组（含 sticky 操作列）。
- `mitm.js`：`openRulesManager` 表格类名/弹窗参数调整，长文本列补 title。

## 验证

- `node --check` 通过；前端 stub 测试（test_ui_syntax + stub_mitm_detail_scroll 全场景）通过。

## 部署

仅 client_new 前端静态资源改动，需重新打包。
