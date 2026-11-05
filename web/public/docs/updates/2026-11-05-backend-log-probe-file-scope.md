# 2026-11-05 后端日志探查文件圈定与页面共用组件改版

## 变更内容

### 1. 文件圈定（list-files 动作 + files 参数）

- 新增 `action=list-files`：逐 Pod 在自己 IP 的活跃目录执行 `ls -l`，返回各应用日志文件清单；
- **同名文件跨实例去重合并**（用户决策）：同应用多实例下按文件名聚合，大小取各实例最大值、超 200M 标"大文件"——用户只知道要搜哪个文件名，不需要知道文件在哪个 IP；
- locate/fetch 请求新增可选 `files` 参数（裸文件名，最多 20 个，仅字母数字 `._-`，路径分隔符/引号/管道等注入形态一律拒绝）：圈定后文件集合退化为 `find -name` 显式匹配，覆盖持有该文件的全部实例；不圈定走原有分级文件集合（<200M 小文件 + 可选大文件护栏）；
- 圈定模式下 locate 绕开结果缓存（扫描范围已变）。

### 2. 页面共用组件改版

- 抽取公共核心 `web/src/components/ticket/BackendLogProbeCore.vue`：独立菜单页与工单详情"日志拉取"tab 共用同一探查组件（含文件选择弹窗）；
- 工单 tab 紧凑化（compact 模式）：高级项（行数上限/大文件/全部应用/匹配策略）收进"高级选项"折叠区；
- 结果区改 el-tabs 页签互斥展示（探测结果/拉取结果），跳过应用收进各页签内折叠区；
- 独立页专属的"从工单提取 tid"（工单号搜索）移到卡片头部工具区。

### 3. locate 命中策略（locateHitPolicy）

- 新增 `caps.locateHitPolicy`（`auto`/`first`/`list`，默认 `auto`）；
- `first`：每实例首个命中文件即收（head -1，grep 被 SIGPIPE 提前终止，省掉继续扫其余文件找第 2~20 个文件名的时间）——依据是同一请求（tid）只落在一个实例，首个文件已足以证明应用参与；
- `list`：保持原行为（每实例最多列 20 个命中文件，关键字探索看分布）；
- `auto`（默认）：tid 模式自动 first、关键字模式自动 list；显式配置可强制覆盖；
- locate 结果每应用新增 `hitPolicy` 字段回显实际生效策略。

### 4. 应用内提前收（locateAppEarlyStop）

- first 策略（tid 模式默认）下增强：应用内**首个实例命中**即确认"该应用参与"——其余实例立即终止（排队任务撤销、在跑任务经 stop_event 约 1 秒内中断），不再陪跑全量空扫；
- Pod 级 first（45b45cb2）只省了命中 Pod 自己的 grep 时间，其余未命中 Pod 仍要扫完整个文件集合；本改动砍掉这段尾巴——命中应用的耗时 ≈ 命中 Pod 返回时间；
- 未命中的应用行为不变（无人触发提前收，各 Pod 照常扫完）；应用间不提前退出保持不变（防漏参与图谱）；
- 新增 `caps.locateAppEarlyStop`（默认 `true`）；locate 结果命中应用标注 `earlyStop: true`。

## 部署

- **服务端重启**（probe 契约新增 files 字段与 list-files 动作）；
- **Agent 重打包部署**（执行器新增 list-files/文件圈定逻辑）；
- **前端重建 dist**。

## 验证

- client_new 33 用例全过（新增文件圈定 7 例：合法性/注入拒绝/上限/显式集合命令构造/缓存绕开）；
- server 相关 31 用例全过；ruff 改动文件全过；
- 前端 vite build 通过。

### 5. 追补（同日）：探查失败原因被吞修复（dc84a429）

线上实锤：探查全量报"Agent 响应为空或结构异常"，真实原因（**探查凭证 Cookie 过期**，`flag=40001 SSO 返回用户token过期`）只在服务端日志可见，页面与文件圈定弹窗均不可见。

两层根因（都在服务端，Agent 无需重打包）：
1. 响应装配：requestType=11 载荷被按通用 WebUI 模型装配，探查业务字段（skippedApps/probedApps/apps 等）不在该模型中被 pydantic 静默丢弃成空壳；
2. 归一化：探查服务只认 dict/str，同进程链路拿到的是模型对象，掉进"响应为空"兜底。

修复：新增探查专属响应契约 `AgentResponseBackendLog`，装配与跨进程分派均按 request_type 精确路由（键名双兼容同进程/跨进程两种序列化形态）。修复后页面与文件圈定弹窗可直接看到"实例枚举业务失败 flag=40001 msg=SSO 返回用户token过期"这类可行动的错误原因。

**Cookie 过期是预期行为**（JWT 有效期约 7 天）：到 统一凭证管理 更新「后端日志探查-CMDB」凭证的 Cookie 即恢复。

### 6. 追补（同日）：提前收误触发修复（f41ebd7f，需 Agent 重打包）

线上实锤：locate 返回 `hitFiles: []` 但 `earlyStop: true` 且全量零命中——提前收的命中判定用了返回值真值判断，而 worker 返回元组 `(dirs, files, reason)`，**空命中元组也是真值**，首个完成的 Pod（零命中）就停掉了同应用其余实例（含 tid 所在的、还没轮到执行的实例）。

修复：命中判定改显式谓词 `hit_check`（files 非空才算命中）。同批修复服务端探查失败响应装配访问不存在的 `error_message` 字段导致的 AttributeError（被兜底吞成 UNKNOWN_EXCEPTION）。

**部署：服务端重启 + Agent 重打包**（两个修复分别涉及两端）。

### 7. 追补（同日）：fetch 结果页面可查看正文

- fetch 请求新增 `registerContent` 开关（页面链路默认开）：产物登记为 **Agent 受控资源**（复用 evidence 截图同款 manifest 通道，`evidlog_` 前缀），结果行回传 `resourceId/sha256/expires`；
- 服务端新增 `POST /ticket/backend-log/content`：凭 resourceId+sha256 走 Agent 受控 `file_read` 取回正文（摘要二次校验防错位；resourceId 形态白名单只接受探查产物前缀，拒绝注入）；
- 前端 fetch 结果表新增「查看」操作：弹窗展示日志正文（等宽字体+自动换行，证据文件名+字节数元信息）；
- 产物过期（Agent 清理节奏约 24h）后查看会提示"已过期被清理，请重新拉取"；
- AI 取证链路（evidenceDir 落盘）不受影响，不传该开关避免双写。

**部署：服务端重启 + Agent 重打包 + 前端重建 dist。**

### 8. 追补（同日）：controller 漏透传 registerContent 修复

fetch 响应 pods 行无 resourceId（查看按钮不出现）：controller 调 probe() 时漏传 register_content（VO 契约与 service 签名均已有，唯独调用点没接）。已补齐并端到端验证消息组装包含 registerContent=true。**只需服务端重启**。

### 9. 追补（同日）：content 接口缺 query_db 注入修复

查看正文接口 500（Agent file_read 实际已成功）：`@log_decorator` 审计链路经 `kwargs.get("query_db")` 取会话传给 get_current_user，新接口因业务不用数据库没注入该依赖，拿到 None 后 db.query 崩。已显式注入（业务不消费，仅供审计），并新增 AST 静态检查防回归。**只需服务端重启。**
