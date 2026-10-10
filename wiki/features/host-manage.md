# Host 管理（系统设置）功能设计

> 2026-10-09 实施。目标：在系统设置中管理服务端本机与各 Agent 的 hosts 域名解析配置，
> 支持实时查看、新增、删除、启停，并解决 Docker 重新部署后 hosts 配置丢失的问题。

## 背景与决策

- 测试平台的被测系统部分依赖 hosts 绑定才能访问：
  - Web/桌面 UI 用例**始终在 Agent 本机执行**（Playwright），需要 Agent 机器绑 host；
  - HTTP 用例默认在 **server 本机**执行（不转发时），日志拉取、AI 分析、凭证刷新也是
    server 直接外发 HTTP，需要 server 机器绑 host；
  - 因此目标机器同时覆盖 `server` 与 `agent` 两类。
- server 为 Docker 部署，容器重建后 `/etc/hosts` 会重置 → **数据库为唯一事实源**，
  hosts 文件只是投影；重建后由恢复机制自动增量补齐。

## 核心语义（需求确认结论）

1. **合并语义 = 只增、不改、不删，冲突只提示**：
   - 数据库有而文件没有的启用条目 → 追加到托管区；
   - 文件有而数据库没有（手动内容、托管区孤儿行）→ 一律保留，页面只读展示；
   - 停用条目 → 托管区内平台写入的行改为注释（不删除），启用时取消注释；
   - 冲突：目标域名在文件中已有生效行、其 IP 不在数据库该域名的设置集合内 →
     不写入不覆盖，条目标记冲突并展示文件侧 IP；用户可「仍要写入」（追加并存）或
     先清理文件再重新应用。
2. **同域名多 IP 支持**：唯一键 `(target_type, agent_code, hostname, ip)`，
   同域名不同 IP 可并存多条；完全相同的"域名+IP"被 DB 约束拦截。
3. **删除两段式**：
   - 第一段：删数据库 + 清理托管区内平台写入的精确行（ip+hostname，含注释态）；
     若存在同名"手动"行（托管区外），返回 `needConfirm` 与行明细；
   - 第二段（页面确认后 `confirmManual=true`）：同名手动行（含注释态）一并删除；
   - 另提供「删除文件行」：对未纳管行/手动行的直接精确删除（页面确认）。
4. **恢复触发点**（增量、幂等）：
   - server 启动（lifespan `create_task` 后台恢复本机条目，不阻塞启动）；
   - Agent WebSocket 上线后**主动拉取** bootstrap 条目并本机应用
     （`GET /system/hosts/bootstrap/agent-entries?agentCode=`；拉取模式规避
     module_qtr ↔ module_admin 反向依赖，与现有配置同步机制同构）；
   - 页面「重新应用」按钮（`POST /system/hosts/apply`）。
5. **实时性**：列表每次查询即时读取目标文件（本机直读 / Agent 经 WS 取回原始文本后
   用同一解析器解析），逐条比对 DB 得出状态；Windows 写后执行 `ipconfig /flushdns`。

## 托管区机制

hosts 文件尾部维护带标记的托管区块，平台的一切自动写动作只发生在区块内：

```
# ==== API-TEST-PLATFORM MANAGED BEGIN (do not edit) ====
10.1.2.3 pos.example.com  # 备注
#10.1.2.4 pos.example.com          ← 停用即注释
# ==== API-TEST-PLATFORM MANAGED END ====
```

- 标记外的内容（镜像自带/运维手工）平台绝不自动修改或删除；
- 写入策略：优先"临时文件 + `os.replace`"原子替换；**Docker 容器内 `/etc/hosts` 是宿主机
  bind-mount 文件，rename 替换目录项会被内核拒绝（EBUSY: Device or resource busy）**，
  Windows 下 hosts 被 DNS Client 等占用时也可能替换失败——这两类场景（EBUSY/EPERM/EACCES）
  自动退化为"打开原文件 `r+` 截断重写"（保持同一 inode，bind-mount 可用），其他错误照常抛出；
- 写前轮转备份 `hosts.atp.bak.1..5`（copy2 与写入方式无关，始终有效）。

## 分层与文件

| 层 | 文件 | 职责 |
|---|---|---|
| controller | `server/module_admin/controller/host_manage_controller.py` | `/system/hosts/*`（登录+按钮权限）与 `/system/hosts/bootstrap/agent-entries`（Agent 拉取，无用户态，镜像现有 bootstrap 约定） |
| service | `service/host_manage_service.py` | 目标归一化、校验、CRUD 编排、状态计算、应用/删除编排（文件 IO 统一 `asyncio.to_thread`，不阻塞事件循环） |
| service | `service/host_manage_file_service.py` | hosts 纯算法：解析/合并/原子写/备份/flushdns（同步、无 DB 无网络） |
| service | `service/host_manage_agent_service.py` | Agent 转发（复用 `module_qtr.agent_service.send_message`，requestType=8，超时 20s） |
| service | `service/host_manage_recover_service.py` | 启动恢复编排（`schedule_server_recover`） |
| dao | `dao/sys_host_dao.py` | 纯数据访问 |
| entity | `entity/do/host_manage_do.py`、`entity/vo/host_manage_vo.py` | ORM `sys_host_entry`（`create_all` 自动建表）与 Pydantic 契约（驼峰别名） |
| Agent | `client_new/services/host_manage_service.py` | **镜像同语义算法**：list 返回原始文本、apply 本机合并写盘 + flushdns；`pull_and_recover_from_server` 上线拉取 |
| Agent | `client_new/server/agent_server.py` | `RequestTypeEnum.hosts_manage = 8` 分发 + connect 后拉取恢复（create_task，失败不影响连接） |
| 前端 | `web/src/api/system/hostManage.js`、`web/src/views/system/hostmanage/index.vue` | 目标选择器 + 托管配置表 + 未纳管行表 + 新增/删除/启停/重新应用/冲突放行 |
| 菜单 | `module_admin/perms.py` | `admin.system.hostmanage`（C）+ list/add/edit/remove/apply（F），启动时 `sync_registered_menus` 落库 |

## 一致性状态口径（列表页）

状态由服务端用 `compute_merge` 对"DB 条目 vs 实时文件"计算得出，无落库状态列：

| 状态 | 判定 |
|---|---|
| applied 已生效 | 托管区已有精确生效行，或域名+IP 已由手动行满足 |
| pending 待生效 | 需要追加/启用/停用注释（含 Agent 离线无法确认时） |
| conflict 冲突 | 文件中该域名存在生效 IP 且不在设置集合内 |
| disabled 已停用 | 停用条目且文件无对应生效行 |

## 线格式约定

- 服务端 ↔ Agent 载荷统一 **snake 键**（`entry_id`/`force_entry_ids`），与合并算法
  输入输出形状一致，双端结果可直接互构 `HostsMergeResult`；
- 服务端 ↔ 浏览器统一**驼峰别名**（Pydantic `to_camel` + `populate_by_name`）。

## 验证

- 合并算法冒烟 23 项全过（`server/test_host_manage_merge_smoke.py`，临时文件，覆盖
  首次建区/幂等/手动保留/冲突/启停/删除/备份轮转）；
- 双引擎一致性对比：同一输入下 server 与 client_new 的合并统计与输出文本逐字节一致；
- `ruff check` 通过；前端 `npm run build:prod` 通过。

## 已知边界与风险

- **Agent 权限硬门槛**：Windows 写 hosts 需管理员，客户端默认非管理员启动；
  无权限时写操作返回明确错误（只读可用），文档要求管理员启动。
- Agent 离线时：查看/删除的文件动作不可用（返回明确提示）；DB 操作照常，
  文件靠上线拉取与手动应用收敛。
- 容器内写 `/etc/hosts` 属容器级文件：同容器 restart 保留、重建丢失（正由落库+恢复覆盖）。
- bootstrap 端点无用户鉴权（内网工具链约定，与现有 `/qtr/agent/bootstrap/*` 一致），
  仅暴露该 Agent 编码下的启用条目。
