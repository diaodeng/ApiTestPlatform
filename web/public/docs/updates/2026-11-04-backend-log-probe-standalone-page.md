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

## 追补（同日）：凭证配置闭环

- **prod 已配置探查专用凭证**：新增 http_cookie 凭证「后端日志探查-CMDB」（credential_id=10）+ 绑定（binding_id=10，业务类型 ticket_backend_log_probe），完整 Cookie 已加密入库；`ticket.logPull.backendLog.credentialBindingId` 已指向该绑定。
- **配置页凭证可回显可修改**（提交 cfabe9ab）：GET config 回显 credentialBindingId 与绑定展示名（Cookie 仍不出网）；配置卡凭证占位输入改为绑定下拉（HTTP 投影过滤），保存显式回传并经服务端校验（存在/启用/HTTP 投影）；绑定被删除/停用时页面警示 + 探查报错明确指向修复动作。
- **Cookie 更新方式**：凭证管理 → 编辑探查凭证 → 替换 secret.cookie 为新的整行 Cookie；探查配置无需改动。

## 追补（同日）：三连修复（de8d0e58 / 298d5472 / 4d079c20）

1. **model_content 传 dict**：probe 与 GET config 端点 `ResponseUtil.success(model_content=)` 要求 BaseModel，传 dict 直接 AttributeError 500——dict 改走 `data=` 分支；
2. **凭证提醒配置模板变量**：`TEMPLATE_VARIABLES` 是模块级常量，controller 误以类属性引用，进"提醒配置"页签即 500——改模块导入 + AST 回归测试；
3. **绑定列表 500**：探查专用绑定（business_type=ticket_backend_log_probe）入库后，`CredentialBindingModel` Literal 枚举不含该值，凭证管理列表页 ValidationError 500——保存/响应模型枚举补齐，前端业务场景下拉补显示名。

## 追补（同日）：凭证提醒推送位置下拉无数据修复（0b25d813）

`/hrm/pushManager/all` 返回 **data 顶层数组**（行字段 `pushId`/`name`），提醒配置卡误按 `rows` 解析且兜底字段链含不存在的 `row.id`，导致"推送位置"下拉恒为空。改为 `data||rows` 双形态解析，label 格式与工单日志拉取通知配置统一（`名称 [pushId]`）。仅前端改动，重建 dist 生效。
