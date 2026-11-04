# 2026-11-04 后端日志探查独立菜单页与关键字模式

## 变更内容

后端日志探查新增**独立菜单页**（工单管理 → 后端日志探查），并支持**关键字模式**查询。

### 1. 独立菜单页

- 原先探查入口只在工单详情"日志拉取"页签内，页面较挤且强依赖工单上下文；
- 后端各服务是同一套，探查往往只需要 tid 或关键字即可发起，不必先定位到具体工单；
- 新增独立页 `ticket/backendLogProbe/index`（菜单 key `ticket.backendlog.probe`，权限 `ticket:logpull:query`，菜单自动同步无需手工 SQL）；
- 页面提供 tid/关键字双模式查询、应用范围、执行 Agent、行数上限、大文件开关，locate 图谱与 fetch 结果展示与工单详情面板一致。

### 2. 关键字模式

- 适用场景：无 tid（如历史工单未记录 tid、纯后端报错），只知道报错文案/异常类名；
- 关键字为**固定串精确匹配**（grep -F），最多 5 个、单键最长 128 字符、OR 合并；给出关键字时优先于 tid；
- 输入支持逗号/空格/换行分隔；执行端 `build_keyword_keys` 统一去重、剔空、校验；
- tid 模式新增"从工单提取"：按工单号搜索选中后，自动从工单标题/描述提取三段式 tid 填充。

### 3. 接口变化

- `POST /ticket/backend-log/probe` 请求体新增可选 `keywords: string[]`；locate/fetch 校验放宽为"tid 与 keywords 至少提供一个"；
- 旧调用方（只传 tid）行为完全不变，纯增量兼容。

## 影响范围 / 部署

| 端 | 是否需动作 |
|---|---|
| 服务端 | 重启（新菜单 key 注册 + VO/编排透传） |
| 前端 | 重建 dist（新增独立页） |
| Agent（client_new） | **需重打包**（执行器关键字模式代码） |
| 数据库 | 无表变更；菜单由 lifespan 自动同步 |

## 相关文档

- 用户说明：[ticket_backend_log_probe.md](../ticket_backend_log_probe.md)
- 权限：`ticket:logpull:query`（与工单详情面板共用，无需新授权）
