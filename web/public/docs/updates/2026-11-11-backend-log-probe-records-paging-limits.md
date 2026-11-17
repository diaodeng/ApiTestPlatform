# 2026-11-11 后端日志探查：拉取记录表 + 分页查看 + 统一限额与产物 TTL

## 变更主题

三批一次落地（C 记录链 / B 分页查看 / A 统一限额），解决"产物看不了/重复拉取/限额口径混乱"三类问题。

### C. 拉取记录表（历史回看与重拉）

- 新表 `ticket_backend_log_probe_record`（SQL：`server/sql/20261111_ticket_backend_log_probe_record.sql`，首次部署手动执行；create_all 已注册模型自动建表）；
- 写入链：页面 fetch（registerContent=true）成功/部分成功/失败后服务端落一条记录——参数快照（tid/关键字/应用/文件/上下文行数/caps 覆盖）+ 产物引用（pods 行 resourceId/sha256/expires）+ 统计（行数/字节/截断标记）+ 产物最早过期时间；
- 记录只存引用不存内容；**AI 取证链路（evidenceDir 落盘）不记录**（产物已在任务工作区）；
- 查询接口：`GET /ticket/backend-log/records`（分页 rows/total 顶层契约，按时间倒序，可按工单/Agent/状态过滤、只看未过期）+ `GET /ticket/backend-log/records/{id}`（详情，重拉回填用）；
- 前端「历史拉取」页签：列表（有效期倒计时/过期红标）+ 行级「查看」（复用查看弹窗分页链路）+ 行级「重拉」（参数一键回填）；
- BIGINT 主键序列化为字符串（JS 安全整数边界约束）。

### B. 分页查看（落盘多少就能看多少）

- **Agent**：`file_read` 支持 `offset`/`length` 分页（seek 读取），返回 `totalSize`/`nextOffset`/`hasMore`；分页模式摘要校验改为整文件摘要（每页不做全文件重算，expected_sha256 仍强制校验防篡改）；不带 offset 的旧调用=整读，完全向后兼容；
- **服务端**：content 接口分页化——每次取 1M 页，按 UTF-8 解码并回退到最后一个完整换行（防多字节字符/半行被切）；**删除旧"超过 8M 拒绝"逻辑**（`CONTENT_VIEW_MAX_BYTES` 摘除，分页后无独立查看上限）；
- **前端**：查看弹窗首页 1M 秒开，顶部状态条"已加载 X/共 Y"+「加载更多」按钮（弹窗底部同款）；渲染护栏 5 万行（超过只渲染头部并提示，搜索范围=已渲染部分）。

### A. 统一限额与产物 TTL（一处配置，两端消费）

- **`fetchMaxBytes`**（配置顶层字段，默认 10M，1M~100M）：页面拉取链路单次产物上限——拉取截断/产物大小/可查看总量**三合一**；配置卡"执行限额"折叠区可视化编辑；服务端 `build_agent_runtime` 换算后并入 `caps` 下发；执行器按链路分叉：**页面链路（register_content）用 fetchMaxBytes，AI 取证链路保持 `totalBytesPerTask`（2M 证据量级不变）**；请求级 caps 覆盖白名单（执行参数弹窗）含此键；
- **`artifactRetentionHours`**（默认 24，1~720h）：产物在 Agent 受控目录存活时长；`save_text_file` 新增 per-call TTL 覆盖参数（`_future_expiry_with_ttl`），执行器按 caps 换算下发；Agent 已有 manifest 过期清理自然生效；
- **file_read 的 100M 全局闸不动**（所有受控资源共享的安全闸；fetchMaxBytes 上限 100M ≤ 全局闸，互恰）。

## 涉及文件

| 端 | 文件 |
|---|---|
| SQL | `server/sql/20261111_ticket_backend_log_probe_record.sql`（新表，首次部署手动执行） |
| 服务端 | `modules/ticket/entity/do/ticket_backend_log_probe_record_do.py`（新） |
| 服务端 | `modules/ticket/dao/ticket_backend_log_probe_record_dao.py`（新） |
| 服务端 | `modules/ticket/service/log_pull/ticket_backend_log_probe_record_service.py`（新） |
| 服务端 | `ticket_backend_log_probe_service.py`（caps 换算下发、content 分页化删 8M、probe 落记录） |
| 服务端 | `ticket_backend_log_vo.py`（ticketId/capsOverride）、`ticket_backend_log_controller.py`（records 两端点、content offset） |
| 服务端 | `config/get_db.py`（create_all 注册） |
| Agent | `client_new/services/agent_file_service.py`（file_read offset/length 分页） |
| Agent | `client_new/services/evidence_file_service.py`（save_text_file per-call TTL） |
| Agent | `client_new/services/backend_log_probe/probe_service.py`（fetchMaxBytes 链路分叉、TTL 换算） |
| 前端 | `web/src/api/ticket/logPull.js`（records 两 API） |
| 前端 | `web/src/components/ticket/BackendLogProbeCore.vue`（历史页签、分页查看、ticketId 透传） |
| 前端 | `web/src/views/ticket/syncAutomation/components/BackendLogConfigCard.vue`（统一限额+TTL 字段） |
| 测试 | client_new 58+15 用例（新增分页 5 + 限额 3）、server 14 用例回归 |

## 部署清单

| 项 | 操作 |
|---|---|
| 数据库 | **先手动执行** `20261111_ticket_backend_log_probe_record.sql`（幂等 IF NOT EXISTS） |
| Agent | **重打包部署**（file_read 分页 + 限额分叉 + TTL 换算） |
| 服务端 | 重启（新表写入/查询接口/分页 content） |
| 前端 | 重建 dist 已完成，部署 dist |

## 验证

- client_new：`test_agent_file_service.py` 15 passed（新增分页 5 例：窗口游标/末页/超长/篡改拒绝/旧调用兼容）；`test_backend_log_probe.py` 58 passed（新增限额 3 例）；
- server：`test_ticket_ai_backend_log_evidence.py` 14 passed；改动文件 ruff 全过（get_db.py 两处为存量非本次引入）；新模块导入链验证 ok；
- web：`npm run build:prod` ✓。

## 剩余风险

- 历史查看要求"当时的执行 Agent 在线且产物未过期"——Agent 离线/换机时查看报 RESOURCE_NOT_FOUND，页面提示按原参数重拉；
- 分页摘要校验在分页模式下每次整文件哈希一次（10M 产物 ~几十 ms，翻页多次会重复计算）——量大后可优化为 manifest 挂缓存，一期可接受；
- 渲染护栏是"截头部"策略（5 万行后不渲染），虚拟滚动二期再做；
- `fetchMaxBytes` 调大后 Agent 磁盘占用线性增长（10M×频次×TTL），配置卡 tip 已提示 TTL 联动。
