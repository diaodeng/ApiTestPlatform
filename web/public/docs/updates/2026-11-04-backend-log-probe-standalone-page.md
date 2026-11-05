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

## 追补（同日）：三大缺陷修复（cdf18baf，真机实证）

1. **NFS 挂载视图差异（搜不到日志的直接根因）**：共享存储同一 base 目录在不同 Pod 视角目录清单不同（.133 见 5 个、.137 见 1 个、.204 见 4 个，互不重叠），旧逻辑"从首个 Pod 列全目录共享"系统性漏扫。改为**逐 Pod 只查自己 IP 的目录**。
2. **大文件漏扫**：旧规则勾选"追加扫描大文件"只认带日期分片，1.8G heart.log 活跃主文件永不扫。改为近期写入的大文件全纳入（-mmin 30，caps.largeScanMtimeMinutes 可调）。
3. **fetch ok 标志**：行数统计只在 evidence 落盘分支累加，页面无落盘时恒报"无命中内容"。
4. **超时护栏**：Agent 端大文件链路连接硬超时放宽；服务端 fetch+includeLarge 等待 180s→900s。
5. **查询输入合并**：tid/关键字 radio 二选一改为**单输入框自动识别**——三段式自动走 tid 增强链（含毫秒窗兜底），其余按关键字处理。

真机验证：tid.281 locate 0→12 文件命中；tid.259 从 1.8G heart.log 拉到命中行（571s 全链路）。
**部署：Agent 需重打包 + 服务端重启 + 前端重建 dist。**

## 追补（同日）：Pod 级并发执行（d9d2a339）

locate/fetch 的逐 Pod 探测改为线程池并发（`caps.concurrency`，默认 3，终端网关压力控制，真机验证稳定可调 5）。真机实证（11 Pod）：locate 40s→15s、fetch 19.5s→7s，约 3 倍提速，结果与串行完全一致；单 Pod 失败隔离不扩散。前端 fetch 结果表补「结束原因」列（正常完成/空闲超时/硬超时/连接关闭）。AI 预拉取链路直接受益（无需改代码）。

## 追补（同日）：配置卡「执行限额」可视化

后端日志探查配置卡新增「执行限额（高级）」折叠区，caps 常用字段表单化编辑（此前整块透传不可见不可改）：Pod 并发数（concurrency，默认 3）/每应用探测上限（12）/大文件扫描窗口（30 分钟）/拉取行数上限（200）/活跃目录窗口（60 分钟）。留空回退执行器内置默认，未可视化键原样保留。纯前端改动，重建 dist 生效。

## 追补（同日）：Agent 请求日志凭证泄露修复（43b9d1ac）

agent_server.py 请求日志把探查任务下发的 `runtime.credential`（完整 Cookie 登录态）整段明文打印到客户端日志。`_safe_request_log_payload` 补脱敏：`runtime.credential` 整体替换为 `<redacted:credential>`（与 file_chunk Base64 脱敏同一入口）。**线上 Agent 日志已泄露过 Cookie 明文，部署本版后请到凭证管理更新探查凭证的 Cookie。**

## 追补（同日）：脱敏浅拷贝污染原请求修复

43b9d1ac 的日志脱敏在浅拷贝上修改 `runtime.credential`，直接污染了下发的原请求（执行器拿到占位字符串崩溃，requestType=11 全量失败）。改在 `copy.deepcopy` 上脱敏，并新增"原请求不受污染"防回归断言。

## 追补（同日晚）：服务端响应路由漏 request_type=11 修复

Agent 已是最新版且实际执行成功（Agent 日志可见命中行、请求日志脱敏正常），但服务端 `agent_service.py` 收到响应后按 `request_type` 白名单装配响应模型，白名单只到 `UNIDATA_GRID(10)`，`backend_log_query(11)` 掉进 else 兜底被误报"响应数据类型【11】不支持"。已新增 `BACKEND_LOG_QUERY_REQUEST_TYPE=11` 纳入白名单，并同步补齐 `agent_controller.py` 迟到响应补交（孤儿分片恢复链路）的同款白名单。**判别修正：报"数据类型【N】不支持"不一定是 Agent 旧版——若 Agent 日志显示已执行成功，则是服务端响应路由未同步更新。**
