# 工单AI诊断：分层知识配置 + MCP按需拉取 设计方案

> type: feature | source_type: 设计方案 | knowledge_state: 待评审
> related_files: server/modules/ticket/service/ai/ticket_ai_analysis_service.py, server/modules/ticket/service/log_pull/ticket_log_pull_service.py, server/module_hrm/entity/do/module_common_prompt_do.py, client_new/services/ticket_ai_analysis_service.py

## 一、背景与目标

当前工单AI分析是"一次性喂给 Codex"模式：服务端预拉取 POS 日志（80万字符级）塞进 context，AI 无法按需追加拉取；AI 缺少模块→应用/数据库/日志资源映射与字段字典知识，排查方向依赖模型猜测。

本方案目标（源自 ChatGPT 方案讨论的契合度分析结论，见 2026-11-16 会话）：

1. **P0**：建立"分层知识配置"能力——模块资源映射 + 排查知识 + 数据库字段字典，注入分析 prompt，先验证知识注入的准确率收益。
2. **P1**：引入 MCP Server，让 Codex 在分析过程中自主决定拉取 POS/后端日志、查询知识，替代一次性预拉取。

明确不做：双 Agent Orchestrator、独立决策模型、`ai_diagnosis_*` 全套新表（现有 `ticket_ai_analysis_task` + `_log_task_step` + `sys_ai_task_execution` 已覆盖步骤/证据/审计）。

## 二、问题1的回答：多次拉取与留痕

### 现状缺口

POS 日志拉取一条 `TicketLogPullCreateModel` 只支持**单个 pos_no、单种 command_data_type**，且分析链路只消费一次预拉取内容（`sourceLogPull.text`）。多机台、多日志类型场景需要 AI 在分析过程中**多次按需拉取**。

### MCP 后的拉取路径：走服务端，不走 Agent 直连

**结论：MCP 工具统一以 HTTP 回调服务端 API 的方式执行拉取，服务端全量留痕。**

链路设计：

```
Codex（Agent 进程内）
  → MCP Server 子进程（STDIO，env 绑定 DIAGNOSIS_ID/TOKEN）
    → HTTP 回调服务端 /ticket/ai-diagnosis/mcp/pos-log/pull（短期任务token鉴权）
      → 复用现有链路：创建 ticket_log_pull_record（外部厂商接口）→ 轮询 → 内容入库(gzip)
    → 轮询完成 → 回调取内容接口（复用 get_log_pull_content_services）
  → 内容落 MCP 工作区 evidence/，Codex 继续自主分析
```

不选 Agent 直连外部厂商接口的理由：

1. **留痕**：现有链路每次拉取在 `ticket_log_pull_record` 天然形成一条完整记录（外部流水号、状态、产物统计、内容本体）。AI 每调用一次工具 = 一条记录，多机台 = 多条记录，审计零成本。
2. **凭证边界**：外部接口地址、厂商凭证全在服务端 sys_config，不下发 Agent；AI 只传业务参数（门店/机台/时间窗）。
3. **存储复用**：local/ftp 存储模式、内容压缩、摘要统计全部复用。

### 多机台支持方式

不改造 `TicketLogPullCreateModel` 支持多 pos_no——AI 循环调用工具即可（`pull_pos_logs(pos_no=A)`、`pull_pos_logs(pos_no=B)`），每次一条记录，天然满足"不同机台、不同日志类型（command_data_type）"。这是 MCP 按需拉取相对批量接口的核心优势：**批量是人工预先猜的，按需是 AI 逐次决定的**。

新增字段：记录表增加 `pull_source_scene` 新枚举值 `ai_self_service`，并增加 `diagnosis_task_id` 关联分析任务，便于审计"这次拉取是哪次 AI 分析发起的"。

### 后端日志同理

`pull_backend_logs` 工具同样回调服务端，服务端复用 `ticket_backend_log_probe_service` 现有链路（`send_message_cross_process` 派发 Agent 探查），记录照旧落 `ticket_backend_log_probe_record`。区别仅在于：POS 拉取纯服务端执行；后端日志探查服务端受理后仍派发回 Agent 执行（集群 Pod 只有 Agent 能到达），这是既有拓扑决定的，审计同样完整。

## 三、问题2的回答：P0 配置维度设计

### 现状盘点：已有的分层先例

prompt 组装已存在四层结构（`ticket_prompt_service.py` + `_build_prompt`）：

| 层 | 来源 | 覆盖范围 |
|---|---|---|
| 项目层 | `hrm_project` 字段拼装 | 单项目 |
| 模块通用层 | `hrm_module_common_prompt` 表（唯一键 module_code） | **跨项目的同类模块** |
| 项目模块层 | `hrm_module` 字段拼装 | 单项目单模块 |
| 默认层 | 内置 | 全局 |

**结论：用户要的四个维度（全局通用 / 项目 / 跨项目同类模块 / 项目+模块）与 promptLayers 的分层语义完全同构，解析合并模式已被验证，直接沿用。** 现有设计只承载"提示词文本"，缺的是结构化资源映射与字段字典，属于扩展而非推翻。

### 四层作用域定义

| scope_type | 含义 | 对应用户诉求 | 必填键 |
|---|---|---|---|
| `global` | 各项目通用 | 所有项目共享的资源/知识 | 无 |
| `project` | 独立项目设置 | 某项目专属 | project_id |
| `module_common` | 跨项目同类模块 | 不同项目的同类模块共用（如所有项目的"支付"模块） | module_code |
| `module_project` | 项目内具体模块 | 最具体的模块配置 | project_id + module_code |

**解析合并规则**：

- **资源类**（resource）：按 `resource_key` 匹配，**高层完全覆盖低层**（module_project > module_common > project > global）。同一资源键只生效一份配置，避免"项目要收敛、通用要兜底"时配置打架。低层配置作为"未覆盖时的兜底"依然可见于管理页（标注来源层与被覆盖状态）。
- **知识类**（knowledge）：**四层全部合并**，按相关性排序注入/检索。知识不存在覆盖问题，越多越好，靠检索去重。
- **字段字典**（db_column_dict）：**不分层**，按 (db_key, table_name, column_name) 全局唯一。字段语义是客观事实，不随项目变化；用 `related_module_codes` 标签控制按模块筛选注入，不用作用域表达。

### 与现有提示词层的分工（防冗余判据）

新知识库**不替代** promptLayers / `hrm_module_common_prompt` / `sys_ai_prompt_template`，全部继续使用。维护时按以下判据归位：

- **指令**（怎么分析、注意什么、报告怎么写）→ 提示词层（原有各表不动）；
- **事实**（是什么、在哪、字段什么含义、这类问题怎么查）→ 知识库。

灰区内容允许先留在原地不迁移，出现"两边都写了且改一边忘另一边"时再迁入知识库；P0 不做任何存量迁移。注入顺序：promptLayers + 勾选模板 + 知识库三段落追加。

### 维护模型（结构化只在元数据）

一条知识 = 一个自由 Markdown 文档；结构化仅体现在条目元数据（作用域/类型/标题/标签/启用/排序，均为表单控件），正文不做任何格式拆解。资源映射的 JSON 字段（应用编码、默认时间窗等）由管理页表单控件生成，不让人手写 JSON。检索/注入按元数据筛选 + 标题标签关键词匹配，正文原样注入或经 MCP 返回，AI 收到的是带标题的 Markdown。每条可选 `source_url` 记录飞书原文链接备查（P0 仅存链接不抓取内容；飞书文档同步作为 P1 可选增强）。

### 表设计

不学 ChatGPT 方案的 `ai_config/*.yaml` 文件式管理——按项目惯例落库 + 前端管理页（与 aiRepoMapping、凭证管理同模式），且 AGENTS.md 要求 Pydantic 契约。

#### 表1：`ai_diag_config_entry`（诊断资源配置：资源映射 + 排查知识）

```sql
CREATE TABLE ai_diag_config_entry (
  entry_id        BIGINT       NOT NULL AUTO_INCREMENT COMMENT '主键',
  scope_type      VARCHAR(20)  NOT NULL DEFAULT 'global' COMMENT '作用域: global/module_common/project/module_project',
  project_id      BIGINT       NOT NULL DEFAULT 0 COMMENT '项目ID，global/module_common 固定0（避免NULL破坏唯一键）',
  module_code     VARCHAR(128) NOT NULL DEFAULT '' COMMENT '模块编码，global/project 固定空串',
  entry_type      VARCHAR(20)  NOT NULL COMMENT '条目类型: resource=资源映射 / knowledge=排查知识',
  resource_type   VARCHAR(32)  NOT NULL DEFAULT '' COMMENT '资源类型: backend_app/pos_log_profile/database/sqlite/code_repo/identifier，knowledge类型为空',
  resource_key    VARCHAR(128) NOT NULL DEFAULT '' COMMENT '资源唯一键，同键按作用域优先级覆盖',
  title           VARCHAR(256) NOT NULL COMMENT '标题（列表展示）',
  content         MEDIUMTEXT   NOT NULL COMMENT 'resource=JSON配置(后端Pydantic校验)；knowledge=Markdown正文',
  tags            VARCHAR(512) NOT NULL DEFAULT '' COMMENT '逗号分隔标签，检索用',
  source_url      VARCHAR(512) NOT NULL DEFAULT '' COMMENT '原文链接（如飞书文档），备查不抓取',
  enabled         TINYINT      NOT NULL DEFAULT 1 COMMENT '1启用0停用',
  sort            INT          NOT NULL DEFAULT 0 COMMENT '排序',
  create_by       VARCHAR(64)  NOT NULL DEFAULT '',
  create_time     DATETIME     NULL,
  update_by       VARCHAR(64)  NOT NULL DEFAULT '',
  update_time     DATETIME     NULL,
  del_flag        CHAR(1)      NOT NULL DEFAULT '0',
  PRIMARY KEY (entry_id),
  UNIQUE KEY uk_diag_entry_scope (del_flag, scope_type, project_id, module_code, entry_type, resource_type, resource_key, title(64)),
  KEY idx_diag_entry_resolve (del_flag, enabled, scope_type, project_id, module_code),
  KEY idx_diag_entry_project (project_id)
) COMMENT='工单AI诊断分层配置（资源映射/排查知识）';
```

`resource` 条目 content JSON 的 Pydantic 模型按 resource_type 分派，例如：

```python
class BackendAppResourceModel(BaseModel):
    """后端应用资源：MCP pull_backend_logs 与 prompt 资源清单共用"""
    app_code: str                     # 探查用应用编码
    description: str                  # 应用职责说明（注入prompt）
    default_log_paths: list[str] = [] # 常见日志路径提示

class PosLogProfileModel(BaseModel):
    """POS日志拉取档案：默认时间窗、日志类型提示"""
    command_data_type: int = 1        # 1日志/2DB，与现有拉取模型一致
    default_window_minutes: int = 30
    extract_hints: list[str] = []     # 提取要点提示，如"提取TID/订单号"

class DatabaseResourceModel(BaseModel):
    """数据库资源：关联字段字典 db_key，声明查询方式"""
    db_key: str                       # 关联 ai_diag_db_column_dict.db_key
    db_kind: str                      # sqlite_snapshot / readonly_mysql
    access_desc: str                  # 查询入口说明（P1只读查询用）

class IdentifierModel(BaseModel):
    """业务标识：说明该模块日志中值得提取的标识符"""
    name: str                         # 如 tid / order_no
    description: str
```

#### 表2：`ai_diag_db_column_dict`（数据库字段字典，全局）

```sql
CREATE TABLE ai_diag_db_column_dict (
  dict_id        BIGINT       NOT NULL AUTO_INCREMENT COMMENT '主键',
  db_key         VARCHAR(64)  NOT NULL COMMENT '数据库标识，如 pos_db/payment_db',
  table_name     VARCHAR(128) NOT NULL COMMENT '表名',
  column_name    VARCHAR(128) NOT NULL COMMENT '字段名',
  column_type    VARCHAR(64)  NOT NULL DEFAULT '' COMMENT '数据类型',
  column_desc    VARCHAR(1024) NOT NULL COMMENT '字段业务含义',
  enum_values    JSON         NULL COMMENT '枚举值[{"value":"4","meaning":"UNKNOWN=请求已发出未确认结果"}]',
  related_module_codes VARCHAR(512) NOT NULL DEFAULT '' COMMENT '关联模块编码逗号分隔，按模块筛选注入',
  enabled        TINYINT      NOT NULL DEFAULT 1,
  create_time    DATETIME     NULL,
  update_time    DATETIME     NULL,
  del_flag       CHAR(1)      NOT NULL DEFAULT '0',
  PRIMARY KEY (dict_id),
  UNIQUE KEY uk_diag_dict_col (db_key, table_name, column_name),
  KEY idx_diag_dict_module (related_module_codes(64), table_name)
) COMMENT='工单AI诊断数据库字段字典（全局）';
```

表级/库级描述放同表一条特殊行（column_name=`__table__`/`__db__`）避免再加两张表；表关联关系写在 `__table__` 行的 column_desc 中。

### 服务端落点（按工程化分层）

新增子包 `server/modules/ticket/service/diag_config/`，controller/service/dao/vo 分层：

| 文件 | 职责 |
|---|---|
| `controller/ticket_diag_config_controller.py` | 配置 CRUD + 解析预览接口，Pydantic 契约，权限标识 `ticket:diagConfig:*` |
| `service/diag_config/ticket_diag_config_admin_service.py` | 配置维护（查重、scope 合法性校验、resource content Pydantic 校验） |
| `service/diag_config/ticket_diag_config_resolve_service.py` | 四层解析合并（resolve_module_context），被 prompt 组装与 MCP 查询共用 |
| `service/diag_config/ticket_diag_config_prompt_service.py` | 生成 prompt 注入段落 + token 预算裁剪 |
| `dao/ticket_diag_config_dao.py` | 数据访问 |
| `entity/vo/ticket_diag_config_vo.py` | 请求/响应模型 |

对现有文件的侵入改动（明确列出）：

1. **`ticket_ai_analysis_service.py` `_build_prompt`（约2323行）**：在 promptLayers 之后追加"资源清单""字段字典摘录""排查知识"三个段落。理由：知识注入的宿主。影响：prompt_text 变化 → `request_fingerprint` 变化 → 存量幂等指纹不再命中（预期行为，新配置就该重新分析）；需回归重试/恢复链路对快照的重建。
2. **`_build_task_context_snapshot`（约2140行）**：快照增加 `diagConfigVersion`（解析到的配置内容摘要或版本号），保证重试时配置可重建。理由：现有 promptLayers 快照模式的延伸。
3. **`ticket_log_pull_service.py`**：新增 AI 自助拉取入口方法（内部复用创建/轮询逻辑），`pull_source_scene` 增加 `ai_self_service` 枚举；记录表 DO 增列 `diagnosis_task_id`。理由：MCP 回调的宿主，且必须留痕。
4. **`ticket_backend_log_probe_service.py`**：暴露"按 taskId 受理探查"的入口（现有预拉取链路已具备，包一层参数归一与限额）。影响小。
5. **新增 MCP 回调 controller**（`ticket_ai_mcp_controller.py`）：`/ticket/ai-diagnosis/mcp/{tool}` 系列端点，短期任务 token 鉴权（新增 `util/ticket_diag_task_token_util.py`，签发绑定 taskId+过期时间，复用现有 jwt 工具）。理由：MCP 工具的服务端宿主，独立于人工使用的 controller，鉴权模型不同（任务 token vs 用户登录态）。

### 前端落点

- 新增 `web/src/views/ticket/diagConfig/index.vue`：两个页签（资源配置 / 字段字典）。资源配置页签按作用域分组展示，被高层覆盖的条目标注"已被 module_project 层覆盖"。表单按 entry_type/resource_type 联动显示（遵循 AGENTS.md 配置页联动显示规则）。
- 路由 + 菜单登记；`docs-index.js` 若有新目录需同步 DIR_CATEGORY_RULES。
- 字段字典支持批量导入（CSV/粘贴），初始存量靠人工整理。

### MCP 工具集（P1，Agent 侧）

新增 `client_new/services/ticket_diag_mcp/` 子包：

| 文件 | 职责 |
|---|---|
| `mcp_server.py` | FastMCP Server（stdio），注册工具；日志必须走 stderr |
| `tools/pos_log.py` | `pull_pos_logs(store_id, pos_no, begin_time, end_time, command_data_type)` → 回调服务端 → 轮询 → 内容落 evidence/pos/ |
| `tools/backend_log.py` | `pull_backend_logs(apps, tid, keywords)` → 回调服务端受理 → 复用现有 probe 派发 → evidence/backend_logs/ |
| `tools/knowledge.py` | `get_module_info()` / `search_knowledge(query)` / `get_database_schema(db_key, table)` → 回调服务端查询解析后的配置与字典 |
| `client.py` | 服务端回调 HTTP client（带任务 token） |

接入方式：`ticket_ai_codex_config_service.py` patch config.toml 时按配置追加 `[mcp_servers.ticket_diag]`（command=本机 python -m，env 传 `DIAGNOSIS_ID`/`DIAGNOSIS_TOKEN`/`SERVER_BASE_URL`）；仅当 mapping/任务配置 `mcpEnabled=true` 时注入，**存量任务默认关闭**，灰度切换。

### 限额与安全（L2 边界）

| 项 | 规则 |
|---|---|
| 拉取次数预算 | 每诊断任务 POS 拉取 ≤ N 次（默认5，配置化），超限工具返回明确错误，AI 转向其他证据 |
| 内容大小 | 复用 file_max_size/zip_max_size 与 fetchMaxBytes 既有上限 |
| 参数白名单 | store_id 必须在工单可关联门店范围内（复用项目厂商映射校验），时间窗 ≤ 上限（默认72h） |
| token | 短期有效（默认2h）、绑定 taskId、单任务一签；泄露面=单任务只读+受控拉取 |
| SQL（后端库，P1 后置） | 仅 SELECT 白名单校验+行数限制，凭证不下发 |
| 审计 | 每次工具回调服务端均落 record/audit，MCP 侧仅做转发不落本地敏感信息 |

### token 预算（prompt 注入）

注入段落设总预算（默认 8k 字符）：资源清单（全量，通常很小）→ 字段字典摘录（按 related_module_codes 筛选 + 工单描述关键词粗排，超出截断并提示"可通过 get_database_schema 查询更多"）→ 排查知识（按标签相关性 top3）。P0 阶段纯注入；P1 后字典与知识改为按需检索为主、摘录为辅，进一步省 token。

## 四、实施阶段

| 阶段 | 内容 | 改动量 | 状态 |
|---|---|---|---|
| 一（P0） | 2张表 + SQL + diag_config 服务包 + CRUD + 前端管理页 + prompt 注入 + 快照 | 中，不碰 Codex 执行链 | ✅ 已实施（提交 dafe56d7，2026-11-16） |
| 二（P1a） | MCP Server + pull_pos_logs / get_module_info / search_knowledge 三个工具 + 回调 API + 任务token + 自助拉取 scene | 中偏大，首次引入 MCP，需实测 codex mcp_servers 配置 | ✅ 已实施（2026-11-16，实施记录见下） |
| 三（P1b） | pull_backend_logs 按需化 + get_database_schema + 注入改按需为主 | 小 | ✅ 已实施（2026-11-17，实施记录见下）；get_database_schema 已随 P1a 提前实现 |
| 四（后置） | Playbook 化、后端 MySQL 只读查询、历史案例自动关联 | 另行设计 | 未开始 |

### P1a 实施记录（2026-11-16）

**服务端**：
- `utils/ticket_diag_task_token_util.py`：任务 token（python-jose，aud=ticket-diag-mcp、typ=diag_task 与登录 token 隔离，2 小时有效，绑定 taskId）。
- `modules/ticket/controller/ticket_ai_mcp_controller.py`：6 个回调接口（pos-log pull/status/content、module-context、knowledge、db-schema），统一 Bearer 任务token 鉴权（`_resolve_mcp_auth`）；POS 拉取走 `create_log_pull_services_async(pull_source_scene="ai_self_service", diagnosis_task_id=...)`，预算 POS_PULL_MAX_PER_TASK=5。
- `ticket_log_pull_do.py` 新增 `diagnosis_task_id` 列（SQL 与 get_db 自愈同步）；`ticket_log_pull_service.py` 补 `count_ai_self_pulls_async` / `get_pull_record_for_mcp_async`。
- 派发链路：请求模型加 `mcpEnabled`；同步/异步创建路径写入 `context.mcpEnabled`；同步派发在 `_execute_task_attempt` 的 LOG_PROBE_RUNTIME 注入后按开关签发 `context.diagMcp = {taskToken, callbackBase:"", maxPosPulls}`；快照 `_build_task_context_snapshot` 保存 mcpEnabled、`_load_workspace_context_payload` 的 user_config_keys 恢复 mcpEnabled（token 不落快照，重试重新签发）。callbackBase 留空由客户端按 WS 地址推导（服务端 app_host=0.0.0.0 无法反推外部地址）。

**客户端（client_new）**：
- `services/ticket_diag_mcp/`：`server.py`（mcp 2.x MCPServer，5 工具：pull_pos_logs/get_pos_log_result/get_module_info/search_knowledge/get_database_schema；日志全走 stderr）、`callback_client.py`（Bearer 回调 + ResponseUtil 结构解析 + 全异常兜底为 error 文本）、`__main__.py` 入口。pyproject 加 `mcp>=1.9.0`（实际安装 2.x）。
- `main.py` 加 `--ticket-diag-mcp` 子进程分支（先于 --mitm-helper 判断）。
- codex config patch：`_prepare_ai_home/_prepare_codex_home` 加 mcp_config 参数；`_patch_codex_config_for_diag_mcp` 幂等托管块 `# --- ticket-diag mcp begin/end (managed) ---`（重试先删旧块再追加新 token）；服务端基址 `_diag_mcp_server_base_url` 从 AgentConfig.current_server（ws→http）推导；env 下发 DIAG_SERVER_BASE_URL/DIAG_TASK_TOKEN/DIAG_TICKET_ID/DIAG_MAX_POS_PULLS。
- **claude 执行器兼容（同批实施）**：`_write_claude_mcp_config` 写工作区 `.mcp_diag.json`（`--mcp-config` 消费的 JSON 格式）+ DIAG_* 环境变量写 `.env`；`_build_worker_command` claude 分支追加 `--mcp-config` 并把 5 个 `mcp__ticket_diag__*` 工具逗号合并进 `--allowedTools`（--permission-mode plan 下 MCP 工具需预批准）。

**验证**（含端到端实测，2026-11-16）：
- MCP stdio 端到端握手成功（initialize + tools/list 返回 5 工具）；托管块幂等（两次 patch 单块、token 更新生效、tomllib 解析通过）；工具在服务端不可达时返回可读错误文本不崩溃。
- 真实环境端到端（本地 dev 服务端 + dev 库数据 + prod 同款渠道 provider `ai-router.dmall.com/glm-5.3-flash-zp`，prod 库仅只读勘察）：6 个回调端点全部实测通过——module-context 返回真实工单上下文、knowledge/db-schema 空配置结构正确、POS 拉取真实创建（recordId 生成、走厂商接口提交）、状态轮询闭环（外部凭证过期"用户未登录"如实上报为 exception 终态，AI 可感知）。验证中发现并修复 4 个问题：TicketDao 方法名错用（get_ticket_detail_by_id→get_ticket_by_id）、拉取记录主键列错用（record_id→id）、vendor_id 语义错用（映射行主键雪花ID溢出 int 列→vender_no 数字值=外部 venderId，与历史记录一致）、MCP 请求模型缺 modifyTime/path 透传；并加固鉴权：`_resolve_mcp_auth` 增加 token 任务归属工单校验（防 A 工单任务 token 读 B 工单上下文），finished_statuses 补 exception/cancelled 终态（防凭证类异常无限轮询）。
- 回归：服务端 203（ticket_ai/log_pull/diag/token）+ 客户端 68（ticket_ai/codex）全过；全树 ruff 对齐基线。
- **真实分析链路全流程验证（2026-11-16 晚，dev 全真环境）**：prod 水滴 provider 复制到 dev（Fernet 解密重加密，provider_id=4，已验资后删除），Agent e454e8b37ff9 连本地 dev 服务端，对 dev 工单 2010907534195712（INC00001573205，SG711 Dash QR 金额争议）以 mcpEnabled=true + provider=shuidi + executor=codex 提交真实分析。全链路实锤通过：任务签发 diagMcp token→Agent 准备工作区→整包日志下载解压→`[mcp_servers.ticket_diag]` 托管块写入 codex config.toml（DIAG_* env 齐全）→codex Worker 真跑 10 分钟（rg 检索原始日志、rg 时间线还原、receipt 5586/5587 金额比对）→**AI 自主调用了 MCP 工具**（session rollout 中 `mcp__ticket_diag` namespace 的 `search_knowledge` 调用实锤，query="Dash QR e-topup 充值 金额 不一致"）→Worker 正常退出并回传完整分析结果（success=true，elapsed 735s，token 476 万，root_cause/confidence=0.92/证据引用原始日志行号齐全）。发现 2 个待办：
  1. **guardian 审查器模型 403（已于 2026-11-17 根治，见下方追加实施）**：codex `--approve-for-me` 的自动审批审查（guardian）对 MCP 工具调用走 fail-closed 风险评审，评审请求用目录内默认审查模型 `gpt-5.6-luna`，而水滴 token 只有 `qwen3.8-flash-ali` 权限 → 403 → 工具调用被"不可接受风险"拒绝（shell exec 命令在 workspace-write 沙箱内不需审查所以不受影响）。修复：客户端按 worker 模型补齐模型目录条目并设置 `auto_review_model_override`。
  2. **同步创建路径 diagInjection 解包缺陷（本次修复）**：`create_analysis_task_services` 中 `_build_diag_injection_safe_sync` 返回 dict|None 但调用处按元组解包，无诊断配置时直接 TypeError 崩掉创建（dafe56d7 引入，异步路径写法正确）；已对齐异步路径改为直接赋值。
  验证方式注记：DB 中任务终态为 AI_TASK_INTERRUPTED（验证用临时脚本进程内嵌 _run_task 线程，22:09 服务重启 resume_pending_tasks 清理运行中任务所致），属验证方式引入的环境假象，非链路缺陷——Agent 侧 worker stdout/result.json/服务端响应 payload 三处均可确认分析真实完成。

### P1a 追加实施（2026-11-17）：guardian 审查模型覆盖

**① guardian 审查模型覆盖（根治 403）**：
- 根因：worker 模型不在 cc-switch-model-catalog.json 目录内，guardian 评审回退目录默认审查模型 `gpt-5.6-luna`（水滴 token 无权限）→ 403 fail-closed。
- 修复：`ticket_ai_analysis_service.py` 新增 `_patch_codex_model_catalog_for_worker(codex_home, worker_model)` —— 读 config.toml 的 model_catalog_json，目录已有该 slug 时仅补 `auto_review_model_override=worker 模型`（幂等，一致则不改写）；目录没有该条目时克隆首条为模板追加（slug/display_name/description=worker 模型 + override）。无目录配置/目录文件缺失时 warning 跳过（优雅降级，不阻断分析）。
- 调用点：主派发与修复重试两处 `_prepare_codex_home` 均传 `worker_model`（重试路径从快照 context.selectedWorkerModel 恢复）。
- 设计口径：guardian 评审请求与 worker 用同一模型，provider 只需一个模型权限。

**② search_stored_logs 存档检索（已实施后撤销，2026-11-17）**：曾按"服务端检索已入库拉取记录"思路全链路实现（service+controller+客户端工具），撤销根因是**数据面不成立**——prod 实测（只读查询）：全表 4395 条拉取记录中 success 3311 条，带 compressed_content 的仅 1 条；截取入库前提是拉取时带时间范围（`has_log_time_range`），而历史人工/自动化拉取全部不带时间（3310 条状态="日志已下载，未截取内容"）。另：归档 zip 存容器内 `/app/logs/...`（无挂载卷），重启即失，历史归档本身不持久。结论：本地 rg 检索工作区 source_logs 是主路径（整包已在本地、无截断、shell exec 不需审查）；本次任务 AI 自助拉取的内容 get_pos_log_result 已直接回给 AI；服务端存档无可检索资产。MCP 保持 5 工具。

**③ 存量测试隐患根治**：`test_post_async.py` 用 `Base.metadata.create_all` 全量建表，其他测试模块引入带 MySQL 排序规则的 DO（sqlite 不识别 `utf8_general_ci`）或组合主键 autoincrement 的 DO（`hrm_module`）时全量建表编译失败——此前两个文件单独跑都过、组合跑必 6 errors。修复：注册排序规则别名 + 只建 SysPost 单表。

**回归（2026-11-17）**：client_new 全量通过 + 1 skipped；server 全量通过 0 errors；改动文件 ruff 对齐基线（client_new 无强制 ruff 配置，仅保证新增行不新增告警）。部署：服务端重启 + client_new 重打包 Agent（guardian 修复在客户端内）。

### P1b 实施记录（2026-11-17）：pull_backend_logs 工具 + prompt 注入按需化

**① pull_backend_logs MCP 工具（第 6 个工具）**：
- 服务端：`ticket_ai_mcp_controller` 新增 `POST /ticket/ai-diagnosis/mcp/ticket/{ticket_id}/backend-log/probe`（Bearer 任务token）。复用 `TicketBackendLogProbeService.probe` 现有链路（凭证服务端解密组装不下发、send_message_cross_process 派发回 Agent 执行、探查记录照旧落 `ticket_backend_log_probe_record`，create_by=ai-mcp 可审计区分）；动作白名单只放 locate/fetch（list-apps/list-files 属页面运维动作）；tid/keywords 二选一校验 + 关键字数量/长度护栏（5个/128字符，与执行器上限对齐）；Agent 编码复用 `_resolve_agent_code_async`（请求未指定时解析默认/首个在线 Agent）。**同步语义一次性返回**（无轮询环节），locate 秒级、fetch 分钟级、deepScan 分钟级~10分钟。
- 客户端：`callback_client.probe_backend_logs`（900s 超时兜底 deepScan）；`server.py` 注册 `pull_backend_logs` 工具（keywords/apps 以逗号分隔字符串入参适配 MCP 标量参数，工具内拆分；locate 返回参与图谱、fetch 返回各应用命中行数摘要与截断标记；skippedApps 显式列出防 AI 臆断未覆盖应用无异常）。
- `DIAG_MCP_TOOL_NAMES` 补第 6 个（claude allowedTools 预批准同步覆盖）。
- 测试：`server/tests/test_ticket_mcp_backend_log_probe.py` 5 例（tid/keywords 两模式+camelCase 别名、非法动作拒绝、缺证据键拒绝、上限常量与执行器对齐）。probe 编排行为由既有探查域测试覆盖。
- 设计边界：fetch 正文不整包回传给 AI（产品正文可能数万行），工具返回**各应用命中行数摘要**；AI 需要细节时按 app 维度收窄重拉。探查产物 resourceId 登记链路（页面查看）AI 侧不开放——AI 自助探查走 locate→fetch 摘要即可定位问题面。

**② prompt 注入按需化**（`ticket_diag_config_prompt_service.py`）：
- 字段字典摘录：40 行全字段表格 → **库/表描述行 + 字段总量统计**（"共 N 个字段，db.table(M)…"），明细全走 get_database_schema 按需查询；历史全字段路径以 `DB_DICT_SHOW_COLUMN_DETAIL` 开关保留。
- 排查知识摘录：top3 全文 → **标题清单**（5 条）+ "正文通过 search_knowledge 按需检索"指引；全文动辄占满 8k 预算且多数与当前工单无关。
- 收益：注入段落从最坏 8k 字符收敛到百级字符（资源清单保留全量，通常很小），主分析 prompt 预算让给工单上下文与日志证据。

**回归（2026-11-17）**：server 1220 passed 0 errors；client_new 407 passed + 1 skipped；MCP stdio 冒烟 6 工具注册确认（pull_pos_logs/get_pos_log_result/get_module_info/search_knowledge/get_database_schema/pull_backend_logs）。

**端到端真实验证（2026-11-17 晚，dev 本地服务端 9099 + 本地 Agent e454e8b37ff9 直跑免重打包，prod 水滴 provider 复制到 dev provider_id=5 且验证后保留）**：dev 工单 2010907534195712 提交 mcpEnabled=true + shuidi + codex（taskId=2072696625445888）→ 终态 success，confidence 0.88，373.9 万 token，约 12 分钟。关键实锤：① **guardian 403 根治生效**——任务 codex_home 模型目录出现 `qwen3.8-flash-ali -> auto_review_model_override=qwen3.8-flash-ali`（原目录无此条目，克隆模板追加路径实锤），全程 rollout 无 403/审查拒绝（62 次 exec_command 全部放行）；② MCP 托管块写入（DIAG_* env 齐全）、codex 真实拉起 `--ticket-diag-mcp` MCP 子进程；③ AI 本轮未主动调用 MCP 工具（60 次 exec_command 全为 rg/本地检索）——整包日志+代码检索已覆盖需求，MCP 属备用能力，非链路缺陷（pull_backend_logs 真调留待有后端日志取证需求的任务自然触发）。

### POS 拉取下载分流 Agent（方案B，2026-11-17）

**背景与决策**：AI 自助拉取 POS 日志（pull_pos_logs）复用服务端拉取链路，产物只落服务端容器临时目录，AI（跑在 Agent 机器的 codex worker 沙箱内）拿不到本地文件。用户拍板方案B：**服务端链路（提交/轮询/状态机/审计/凭证）原封不动、照常下载**，仅在拿到一次性下载地址（command_result_url）后的下载环节按场景旁路分流给 Agent，产物落 AI 任务工作区 evidence 目录供 AI 本地检索。

**服务端**（`ticket_log_pull_agent_dispatch_service.py` 新增）：
- 挂载点：`TicketLogPullService._process_download` 入口调用 `dispatch_download_to_agent`（fire-and-forget，异常全吞，绝不影响主链路）。
- 分流条件（三者齐备才派发）：`pull_source_scene=ai_self_service` + `diagnosis_task_id` 非空 + `command_result_url` 非空；Web 手工/自动化链路（scene 为空等）直接跳过零影响。
- 消息：`requestType=12`（`POS_PULL_DOWNLOAD_REQUEST_TYPE`，与 client_new `RequestTypeEnum.pos_pull_download` 对齐）+ recordId/ticketId/taskId/resultUrl；**不下发凭证**（一次性 URL 本身即凭证），不带 workspace 绝对路径（Agent 侧自行解析，E2E 已证实两边口径可能不同）。
- Agent 解析：任务 `analysis_context.selectedAgentCode` 快照优先，回退 `_resolve_agent_code` 默认解析；`send_message_cross_process` 发送（Celery worker 兼容），同步等 30s 只覆盖"受理"往返（真实下载在 Agent 侧异步进行）。
- 响应装配：`module_qtr/service/agent_service.py` 响应组装与超时分支补 `POS_PULL_DOWNLOAD_REQUEST_TYPE=12`（否则落到"响应数据类型不支持"）。

**客户端**（`services/pos_pull_download_service.py` 新增）：
- `agent_server.py`：`RequestTypeEnum.pos_pull_download = 12` + dispatch 分支（backend_log_query 同款 try/except 模式）。
- 执行器：解析工作区（AgentConfig.ticket_ai_workspace_root → get_client_root_dir()/storage/ticket_ai_analysis，与 ticket_ai_analysis_service 同源）→ `{root}/ticket_{ticketId}/task_{taskId}/evidence/pos/{recordId}/`；httpx 流式下载（2 次重试、半包清理、原子改名）→ 解压（zip/tar 系，不支持的格式保留原包）→ INDEX.md 索引（含文件清单/extractError 标注）。同步实现体走 `asyncio.to_thread`（大包分钟级，防心跳停发）。
- 日志脱敏：一次性 URL 只记 scheme/host/path，query（临时票据）剥离。

**行为口径**：best-effort 旁路——Agent 侧下载失败不影响服务端自身下载与状态机；AI 取不到 evidence 时仍可走服务端内容回传兜底（现状能力不变）；Agent 离线派发失败仅日志可见。

**测试**：`server/tests/test_ticket_log_pull_agent_dispatch.py` 10 例（分流条件命中/各字段缺失跳过/任务缺失跳过/ID 不可解析跳过/消息组装不含凭证/selectedAgentCode 优先与回退/网关异常全吞/URL 脱敏）；`client_new/tests/test_pos_pull_download_service.py` 7 例（参数校验/下载解压索引全链路打桩/重试成功/解压失败保留原包/归档名推导/URL 脱敏）。

**部署**：服务端重启 + client_new 重打包 Agent（requestType=12 两端同步上线，旧客户端收到消息会走"请求类型错误"分支返回，不影响服务端链路）。

### 数据库自助查询 MCP 工具（query_datastore，2026-11-17）

**背景与决策**：AI 分析查业务数据需要直接查库佐证（订单/支付/库存状态等），但生产数据库服务端不直连、只能经 Agent 代执行。拍板方案：查询统一走 MCP 工具（AI 不拼链接不碰凭证），**授权显式化**（数据源独立开关），**执行位置沿用数据源既有链路**（执行节点代理 use_agent_proxy / 服务端网关 / DBAPI 直连，不新增执行位置开关避免双开关口径冲突）。

**授权模型（双重校验防越权）**：
- 数据源配置页新增「AI查询」开关（`unidata_datasource.ai_query_enabled`，默认 0 不开放，列自愈）；存量数据源不因补列自动开放。
- 诊断配置 database 资源的 dbKey = 数据源编码（source_code）；MCP 端点先按工单解析诊断配置拿到授权 db_key 白名单（与 get_database_schema 同口径），再要求数据源 `ai_query_enabled=1`。

**服务端**（`ticket_ai_datastore_query_service.py` 新增）：
- `POST /ticket/ai-diagnosis/mcp/ticket/{ticket_id}/datastore/query`：任务token 鉴权 → db_key 白名单 → ai_query_enabled → 复用 `UnidataQueryService.execute_query`（内部完成 SQL 只读护栏：单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE 白名单 + sqlglot 方言解析 → 执行位置分流），requester=ai-mcp 与页面查询审计区分（UnidataGridJob 同表）。
- `GET /ticket/ai-diagnosis/mcp/ticket/{ticket_id}/datastore/sources`：授权范围内可查询数据源清单（code/name/type/engine，不含任何连接信息）。
- AI 场景限额收紧：maxRows ≤ 100（默认 100）、timeout ≤ 120s（默认 120）——防大结果集挤爆 AI 上下文。

**客户端**（MCP 第 7/8 个工具）：
- `list_datastore_sources`：列可查询库清单；清单为空时明确告知"未授权，不要猜 dbKey"。
- `query_datastore(dbKey, sql, maxRows, timeoutSeconds, engine)`：结果以 Markdown 表格返回（行内单元格 ≤120 字符防上下文膨胀，最多显示 100 行），截断显式标记建议加 WHERE 收窄；0 行给出排查建议（检查 WHERE / get_database_schema 确认表字段名）。
- `DIAG_MCP_TOOL_NAMES` 补至 8 个（claude allowedTools 同步覆盖）。

**prompt 注入**：字段字典段落尾部追加一条自助查询指引（先用 list_datastore_sources 看清单再 query_datastore），不内嵌连接信息，与库配置解耦。

**前端**：数据源配置页新增「AI查询」开关（任意类型可开）与列表「AI查询」标注列；诊断配置 database 资源的 dbKey 填数据源编码即完成关联。

**测试**：`server/tests/test_ticket_ai_datastore_query.py` 7 例（清单双过滤+输出无连接字段/授权矩阵三种拒绝/空 dbKey/限额收敛+requester 透传/空白 SQL 模型拒绝）。

**部署**：服务端重启（ai_query_enabled 列自愈）+ client_new 重打包 Agent（MCP 工具新增）+ Web 重建 dist（数据源页开关）。

### Playbook 排查手册（2026-11-17）

**定位**：人工沉淀的结构化排查步骤清单（模块/项目级），AI 判断工单场景匹配后按步骤顺序取证。正交旁路设计——未配置 Playbook 时整段缺席，行为与之前完全一致；与排查知识（knowledge 自由文本）互补，Playbook 是有序可执行步骤。

**实现**：
- 诊断配置新增 resource_type=`playbook`（无必填键约束，content 存 `{appliesTo, steps:[{title, detail?, toolHints?}]}`）；前端资源类型下拉新增「排查手册」，表单提供适用场景输入与步骤编辑（每行一步：`步骤标题 | 执行要点 | 取证手段1,手段2`）。
- prompt 注入：资源清单段落尾部追加「排查手册（Playbook）」小节——标题/适用场景/步骤标题+一行要点（detail 截断 120 字符、每手册最多 10 步、最多 5 个手册），AI 匹配适用场景后按步骤执行，取证手段与 MCP 工具（query_datastore/pull_backend_logs 等）衔接。
- 无需知识库/向量依赖，纯配置+prompt 注入，零新增基础设施。

**部署**：服务端重启 + Web 重建 dist（诊断配置页新增资源类型）。无客户端改动（Playbook 走 prompt 注入，不走 MCP）。

### 历史分析结论关联（similarAnalysis，2026-11-17）

**定位**：阶段四第三项。下发的相似工单（similarTickets）基于工单症状向量（title+description），只能关联"症状相似"的历史工单，带不出历史任务的**分析结论**。本能力把每次 AI 分析成功后的结构化结论（root_cause/analysis_summary/symptom/fix_suggestion）向量化落库，后续新工单分析时按当前症状检索历史结论注入 `similarAnalysis` 上下文，AI 可直接复用历史根因与修复建议。

**实现**（新服务 `modules/ticket/service/ai/ticket_ai_conclusion_vector_service.py`）：
- 向量化：新 embedding_scope=`analysis_conclusion`（EmbeddingRecord，object_type=ticket、object_id=ticket_id），复用 TicketEmbeddingService 全套基础设施（embed_text/内容哈希幂等/复用判断），无新表、无 Qdrant 依赖。结论文本组装：症状→根因→分析摘要→修复建议→首个风险项。
- 任务成功钩子：主链路与恢复链路在任务成功后 fire-and-forget 提交后台向量化（单线程池、独立会话，失败只记日志不影响任务状态；外部 Embedding 不可用时静默跳过，下次任务成功再补）。
- 相似检索：下发构建时按工单症状文本检索（scope 独立分页扫描，复用 `iter_ticket_embedding_pages` 的 scope 参数 + `_cosine` 打分），最多 3 条，排除当前工单自身，返回 ticketId/ticketNo/title/rootCause/analysisSummary/fixSuggestion/confidence/score（文本截断 300 字符防预算膨胀）。
- 注入点：同步/异步构建 payload 均新增 `similarAnalysis`（紧随 similarTickets），提示词补充使用指引——匹配则复用历史根因假设与修复步骤（evidence 注明"参考历史分析 ticketNo"），不匹配则忽略。
- 旁路口径：相似度配置未启用/检索文本为空/Embedding 不可用均静默返回空列表，payload 键为空数组，行为退化为现状。

**部署**：仅服务端重启。无客户端/Web 改动；存量历史结论在各自下次分析任务成功后自动补向量（无需迁移脚本）。

## 五、风险清单

1. **codex CLI MCP 支持度需实测**：config.toml `[mcp_servers.*]` 的行为（启动时机、失败是否阻断 exec）需先在 dev Agent 上验证，Phase 二的第一件事。
2. **STDIO 污染**：MCP Server 子进程 stdout 只能走协议，print/loguru 必须 stderr/文件，否则协议解析崩溃。
3. **幂等指纹漂移**：prompt 注入使 request_fingerprint 变化，属预期，但需同步评估"成功指纹复用"逻辑（`_audit_chain_has_token_recorded` 链路）在配置变更后的行为。
4. **知识质量**：配置内容靠人工整理，初始冷启动成本真实存在；建议先从 1-2 个高频模块（支付）做起。
5. **并发回调**：MCP 回调是异步 HTTP，服务端须用现有异步链路，禁止阻塞（AGENTS.md 铁律）；拉取轮询复用现有轮询机制而非回调进程内死等。

## 六、仓库解析改造与诊断规划前置（2026-11-20）

### 背景

prod 工单 SCTASK000000653857 暴露链路缺陷：映射 `localRepoPath` 为空时 Agent 走 bare clone 兜底，repoUrl 为 SSH 形式而本机 SSH key 未在 GitLab 登记（`Permission denied (publickey)`），但凭据管理器有该域 HTTP 凭证且全部本地仓库 remote 为 HTTP——SSH/HTTP 协议错位。同时 `ticket_ai_local_repo_path` 是死字段（定义+UI 存在、全库无消费方）。跨系统诊断演进（多系统日志/代码接入）要求 AI 能按需取用多仓库。

### 仓库解析三层架构

| 层 | 载体 | 职责 |
| --- | --- | --- |
| Agent 本地 | `ticket_ai_local_repo_path`（语义升级为仓库根目录） | 回答"代码在哪"：按 repoUrl 末段匹配同名目录，兼容旧单仓库值 |
| 仓库映射表 | `ticket_ai_repo_mapping`（project+version 唯一） | 回答"用哪个仓库哪个分支"（执行权威来源），`localRepoPath` 降级为选填覆盖 |
| 诊断资源卡 | code_repo content 新增 `repoUrl`/`defaultBranch`/`purpose` | 回答"应用↔仓库↔用途"认知事实，分支解析仍以映射表为准 |

解析优先级：映射路径覆盖 → Agent 根目录推导 → bare clone 兜底；协议归一（SSH→HTTP）在映射保存与克隆执行双处生效；分支留空按远端默认分支（`origin/HEAD` → bare `HEAD` → `master`/`main`）派生 worktree。

### 关键实现细节

- 指纹剔除：`local_repo_path` 从请求指纹 material 移除（repo_url+branch 唯一确定仓库身份），避免换路径/回写口径变化误判重跑。
- bare 仓库默认分支探测：`refs/remotes/origin/HEAD` 只存在于普通工作仓库，bare 仓库 HEAD 直接指向 `refs/heads/<分支>`（`symbolic-ref --short HEAD` 输出已去前缀），两段探测。
- 服务端本地 Worker 路径为空改为显式报错（原兜底服务端程序目录语义错误）。
- 鉴权边界：平台不托管/不下发 git 凭证；各 Agent 本机凭据管理器按域自理（实测 gitlab.dmall.com 与 gitlab.rta-os.com 两域凭证并存互不干扰）。

### 诊断规划前置（先规划后执行）

prompt 第 11 条约定：先明确业务场景/候选排查范围（`suspected_systems` 带优先级与理由）/初始诊断计划（`diagnostic_plan`），执行中证据指向新系统时修订计划并记录 `evidence_chain`（来源系统/证据类型/结论/引用定位）。防锚定效应——输出候选范围而非根因结论。schema 三字段均为可选数组，归一化补空 + 字符串包装，额外字段清洗基于 schema properties 白名单自动放行。

后续演进（暂缓）：业务场景/系统能力结构化表（业务知识中心）、独立规划 Agent、trace 跨系统关联工具——等一期数据评估后再建。

### 验证与部署

- 单测：`client_new/tests/test_ai_repo_root_resolution.py`（15 项）+ 既有解析回归 4 项；服务端 job 契约/AI prompt/schema 回归通过。
- 真实环境实测：SCTASK 同款场景（SSH URL + 旧存量配置）与 trade-df 空分支场景均在本机端到端通过，源仓库分支未被污染。
- 部署：Agent 重打包 + 服务端重启（+ dist 若需文档可见）。

## 七、MCP 启用入口补齐（2026-11-20）

### 背景：启用入口从未存在

排查 prod 当日三单（INC00002243885 / INC00002295541 / INC00002295468，两单 system 自动提交、一单 panda 手动）发现调用链全部只有 llm_turn 明细、0 条 mcp_tool。实锤链路：`mcpEnabled` 仅是 `TicketAiAnalysisRequestModel` 字段（ticket_vo.py，默认 False），前端 `submitAiAnalysis` payload 不含它（全 web/src 无引用）、自动同步链路 `_trigger_auto_ai_analysis` 构造请求不传它；prod 全库历史任务 `analysis_context` 带 `mcpEnabled` 键数量为 **0**。P1a/P1b 的 MCP 能力只在 dev 用 API 直传 `mcpEnabled=true` 验证过，prod 从未真正启用。

**未调 MCP 不需要新建记录机制**：未启用是提交时确定性事实（analysis_context 缺键 + prompt 无 MCP 段落 + 调用记录 0 行三处可零成本推断）；"启用了但 AI 没调"已可从调用链弹窗识别（dev E2E 已出现，rg 够用属预期）。

### 方案拍板：单开关，不按工具拆分

8 个工具不是平级关系，危险面各有既有闸门：pull_pos_logs 有每任务预算+门店白名单+时间窗上限；pull_backend_logs 有动作白名单+关键字护栏；query_datastore/list_datastore_sources 有数据源级 `ai_query_enabled` 授权开关（默认关）+ SQL 只读白名单+限额；三个只读工具读的就是平台配置。工具级开关唯一新增价值是"让 AI 少看到几个工具"，可用 prompt 表达，不值得 8 个配置项。若后续数据评估需要中间态，最多拆"取证拉取类/数据查询类"两个。

### 实施落点

| 层 | 改动 |
|---|---|
| 配置 | `ticket_sync_config_service.py` logPullDefaults 加 `aiMcpEnabled`（默认 False）+ 归一化 bool |
| VO | `ticket_log_pull_vo.py` TicketLogPullCreateModel 加 `ai_mcp_enabled` |
| 快照 | `ticket_log_pull_service.py` `_build_internal_command_content` 固化 `aiMcpEnabled` 到 `_automation` 快照；恢复链路 `_build_retry_payload` 系回填 |
| 触发 | `_trigger_auto_ai_analysis` 读快照 `aiMcpEnabled` → `TicketAiAnalysisRequestModel(mcp_enabled=...)`；公开入口与私有实现加 `mcp_enabled_override`（与 force_enabled 同语义：复用他人记录时以场景配置为准） |
| 场景 | `ticket_sync_automation_service.py` 自动化快照/运行时配置固化 aiMcpEnabled；两处 `trigger_auto_ai_analysis` 调用传 `mcp_enabled_override=bool(log_pull_defaults.get("aiMcpEnabled"))` |
| prompt | `ticket_diag_config_prompt_service.py` `join_injection_blocks` 加 `mcp_enabled` 参数，未启用时 `_strip_mcp_tool_references` 按行剔除引用 MCP 工具名的指引行（悬空引用防御——此前 AI 会看到"正文通过 search_knowledge 工具检索"但工具不存在）；`ticket_ai_analysis_service.py` `_build_prompt` 加 `mcp_enabled` 参数，同步/异步创建与重试三路径传入（重试从快照恢复） |
| 前端 | syncAutomation 页 logPullDefaults 区块、LogPullConfigFields 公共组件（手工拉取）、logPullRecord 管理页创建表单、TicketDetailWithList AI 分析弹窗四处加开关；logPull.shared.js 默认值/清理/预填、useSyncConfig.js 默认值与回填、ticket/index.vue 预填同步 |

### 测试与部署

- 新增 `server/tests/test_ticket_auto_ai_mcp_toggle.py` 9 例：归一化（缺键 False/显式保留/脏值收敛）、触发透传（快照 true→mcp_enabled=True、缺键 False、override 覆盖）、尾注剔除（未启用剔除四工具名/启用保留/无工具名段落 noop）。测试坑：`_trigger_auto_ai_analysis` 内延迟导入，必须 patch 定义模块（ticket_vo.TicketAiAnalysisRequestModel / TicketAiAnalysisService.create_analysis_task_services）；check_conditions 会查最新任务、提交成功后 `_log_chain_step`→`_add_ticket_event` 触库，db=None 场景需一并旁路；成功分支返回 status="submitted" 非 "success"。
- 回归：全量 1314 passed + 1 failed（test_ticket_feishu_event_dispatch_engine 主循环压测，干净树同样失败，存量环境噪声）；ruff 改动文件零新增告警（11 个 E501 为存量基线）；前端 vite build 通过。
- 部署：服务端重启 + Web dist。Agent 已是含 MCP 最新包无需重打包。存量配置缺键归一化 False，行为与历史一致。

## 八、诊断配置可靠性与后端候选仓库（2026-11-22）

### 当前问题与数据边界

prod 的“TID跨系统排查链路(促销/礼券/优惠券/会员)”手册确有存储记录，但只保存一条仅含 `title` 的步骤，无 `detail/toolHints/appliesTo`。配置列表此前把资源 `content` 作为 JSON 字符串返回，Web 编辑仅接受对象，导致打开资源为空表单、再次保存可能清空步骤；知识 Markdown 原文本身不受这个类型错位影响。步骤输入用真实换行和半角竖线拆分也会把一段流程误存为一个标题，或者在缺中间要点时把手段错写入要点。历史记录不得自动拆解、也不得从软删仓库卡猜测有效卡的地址。

服务端异步创建分析任务时 `build_injection_async` 漏 `await` 被异常兜底吞掉，配置虽能预览却不进入真实新任务。字段字典查询 `db_keys=[]` 原先不加库条件，会将本工单没有数据库资源误解释为全库（有效任务 token 内的可见范围扩大，非公开免鉴权）。创建作用域引用检查也漏 `await`；内层资源 JSON 与单条字段字典 *before* 校验器的 snake/camel 口径不一致。上述问题应先修并用新任务最终 prompt/快照而非静态资源渲染判断生效。

### P0/P1：契约、手册与编辑体验

- 数据库继续以 JSON 字符串存 `resource.content`，接口列表/解析/MCP 对外资源统一为对象、知识为 Markdown 字符串，BIGINT ID 为字符串。内容损坏时编辑禁止空表单覆盖，原始内容只读可查；编辑保留未改的扩展字段。创建/编辑共用双键归一、作用域引用与类型校验，旧仅描述的代码卡及仅标题步骤保留可读。
- Playbook 用结构化有序步骤（标题/执行要点/取证手段），不再以 `|` 文本往返；补明确的步骤数与渲染预览。MCP 关闭时只剔工具名指引而不是整条排查步骤。资源段落对手册预留预算，保证主流程能看到场景和步骤。
- 字段字典必须先通过当前模块生效的 database/sqlite `dbKey` 白名单限定库，再按关联模块准确匹配；空关联表示通用，空库白名单始终空集。配置摘要覆盖资源、知识及字典的有效内容，不只哈希条目 ID；同层同键覆盖规则固定为 sort 小者优先、entry_id 决定平局。
- 代码仓库卡提供 Git 地址、关联应用、用途、可选默认分支控件和安全 URL 校验。排查知识单独宽屏弹窗（约 95vw、90vh），正文编辑/预览独立滚动、footer 常驻；短字段资源表单不强制放大。

### P2：POS 主映射与后端候选双轨

- `ticket_ai_repo_mapping` 的项目+版本唯一约束和 POS 分支权威地位不变。后端仓库不按 POS 版本复制映射；当前项目/模块四层解析的有效 `code_repo` 卡形成逻辑候选清单，只包含 Git URL、应用、用途、默认分支和资源 ID。服务端去掉 POS 同址/重复项，并做下发上限，不存储 Agent 本地仓库路径或凭据；候选配置查询失败时只记录日志并退化为空清单，不阻断 POS 主仓分析。
- Agent 使用自身 `ticket_ai_local_repo_path` 仓库根目录，不改变 POS 单仓解析链。候选仅在本机已存在且 `origin` 完整地址匹配时准备；不批量 clone/fetch、checkout 或修改原仓分支。按远端追踪分支已存在的 commit 在 Agent 工作区根目录下的 `_candidate_code_repos/ticket_{id}/task_{id}/` 建隔离代码快照（位于 Worker 主工作区之外，避免失败项旧快照被主 cwd 意外访问）；资源/时间/文件数设上限，拒绝符号链接和目录逃逸；子模块/LFS 内容可能不在快照内，须向 AI 标注。前 12 项尝试准备、超额和失败项均记为未覆盖，不影响 POS 主任务。
- Agent 在启动 Worker 前把成功/失败清单、实际可读路径、分支、commit 和用途写入本地任务提示词及清单文件；仅成功的目录交给 Codex/Claude 的代码目录参数。服务端 prompt 只声明候选事实，不能承诺后端仓库已可读；AI 按 TID/日志实时证据选仓，未覆盖仓库不可作“排除异常”依据。任务快照保存逻辑候选，重试恢复沿用任务创建时的清单，不因后续资源卡变动漂移。

独立仓库注册表与 AI 按需开仓工具留待仓库规模增长后另行设计；本轮不改 POS 主映射唯一键、不在服务端配置 Agent 根目录、不对 prod 数据做自动迁移。

### Phase 3：刷新语义与预算修正（2026-11-22 晚间追加）

用户追问两处语义后拍板：①"重试固定首次 commit"不要——同一仓库被多工单并行分析，锚定反而引入歧义，不如每次按当次语义取代码并如实记录；②8000 预算不是总上下文上限（工单描述/日志不限），且 MCP 关闭时知识只给标题等于死数据——AI 无法调用 search_knowledge，必须创建时按相关性注入正文摘要。

**候选仓刷新语义（client_new/candidate_repo_service.py 重写）**：
- 不做跨尝试 commit 锚定。默认任务只读本地 `origin/<branch>` 跟踪引用（零网络）；`context.forceRefresh=true` 的任务对每个候选做有界 `git fetch origin <branch>`（单仓 45s/整批 240s，`GIT_TERMINAL_PROMPT=0`+`GIT_ASKPASS=echo` 禁交互凭证），取远端最新 commit；fetch 失败/超时/预算耗尽降级 stale 用本地引用并标注原因，不静默假冒最新。
- `_fetch_branch` 不清空 GIT_CONFIG_SYSTEM/GLOBAL：候选仓靠本机既有配置（凭据管理器/insteadOf）访问真实 origin，清空会导致内网域名无法鉴权（本地实测验证）。
- fetch 只更新远端跟踪引用，不碰原仓分支/工作区/未提交内容；POS 主仓不在此链路，沿用映射解析。
- 快照仍按 身份@分支@commit 内容寻址复用，无效快照自愈重建（删除后重新归档）；`_cleanup_managed_root` 清理本任务不再引用的旧快照与残缺暂存目录（保留 `.agent_candidate_snapshots` 所有权标记——初版漏掉导致第二次 prepare 拒绝覆盖，测试拦截）。
- 任务清单 `candidate_code_repos.json` 从 write-once 冻结改为每次派发重写的"本次尝试报告"，新增 fetchStatus/fetchedAt/fetchNote 字段与 freshCount；损坏/链接仍撤销访问权。
- prompt_section 区分 fresh（"已从远端刷新（UTC 时间）"）与 stale（"使用本地已同步引用，非远端最新（原因）"）。

**回传与审计（server）**：
- `AgentResponseWebUI` 新增 `candidate_repo_summary` 字段——不声明 Pydantic 会静默丢弃（探查 2026-11-05 同款教训）。
- `_process_task` 提取摘要（response_dump/response_payload/response_object 三源兼容），cache_hit 时置空（本次无真实执行），并入审计 response_payload（`audit_response_payload`）；`_update_execution_record` 对 response_payload 是整体替换，故摘要只落响应侧，request_payload 不动（派发时会整体覆盖）。
- prompt 第 11 条追加代码新鲜度说明：fresh=远端最新，stale=本地可能滞后，涉及最新改动需在 risk_items 注明。

**MCP 关闭注入定稿（ticket_diag_config_prompt_service.py 重写）**：
- `build_injection_sync/async`、`render_injection` 增加 `mcp_enabled`+`ticket_text` 参数；服务端创建路径把 `mcpEnabled` 落 context **前移到注入构建之前**（原先先构建后设开关，口径定不下来），`_build_diag_injection_safe_*` 加 context_payload 参数，重试兜底用快照开关值。
- MCP 开启：原按需化口径不变（5 条标题清单+字典统计行+工具尾注）。
- MCP 关闭：知识按相关性（标题 10 分/标签 5 分/正文 1 分，中文 2-gram+英文词，同分按 sort 稳定）选前 3 条注入"标题+正文摘要"（每条 ≤400 字符按完整行截断），省略计数显式注明；字典对命中工单文本的表摘录关键字段（每表 ≤8 行含枚举），未命中表只留描述行；不生成工具尾注（`_strip_mcp_tool_references` 保留作历史快照兜底）。
- 共享预算：资源段先渲染占位，剩余预算按 字典→知识 顺序传递，整条装箱、超预算整条跳过不中间截断；三段合计 ≤8000（容忍省略提示行）。
- 实施坑：`_rank_*` 返回 (下标, 行) 元组、调用方按行 `.get` 崩——两次 AttributeError 由测试拦截后改为解包返回纯行列表；`_column_score` 闭包置于使用点之后会 NameError，随 terms 提取一起前置。

**前端与文档**：强制刷新开关加 tip（双层语义明示）；ticket_ai_analysis.md 新增"强制刷新的代码更新语义"节与 MCP-off 口径说明；ticket_ai_diag_config.md 注意事项 5/6 改为共享预算+双口径；client/agent.md 候选段落补 fetch 能力与凭证前提。

**明确不做**：不做"勾选刷新哪些仓"UI（强制刷新=刷新本次实际准备的候选≤12）；不改 POS 主仓 worktree 语义（多工单并行下 fetch/checkout 才是冲突点，本轮不碰）；不把 8000 调大；不做 AI 运行中按需开仓工具。

**测试**：client_new `test_ticket_ai_candidate_repos.py` 17 例重写（fresh/stale/不 fetch/跟随引用/自愈/预算常量/端到端摘要脱敏等）；server `test_ticket_diag_config_contract.py` 新增 4 例（MCP-off 注入/开启不变/共享预算/相关性排序）+ 2 例适配新签名；`test_ticket_diag_code_repo_service.py` 6 例通过。真实 fetch 在测试环境无法联网，用 mock `_fetch_branch`+update-ref 解耦验证服务逻辑，真实 fetch 路径由降级用例覆盖参数分支。
