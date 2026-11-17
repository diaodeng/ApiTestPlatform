# 工单同步映射快照统一（提取指纹白名单 + raw_payload 收敛）

**日期**：2026-11-16
**范围**：服务端（无 SQL、无 Agent 重打包、无 dist 重建，仅服务端+worker 重启生效）

## 一、背景与根因

prod 实锤（INC00002265336，近3天 34 次重复真实调用 AI）：统一提取（`ticket_sync_extract`）的缓存闸门失效。

**根因**：提取指纹 `sourceHash` 的构造方式是"对 `rawPayload` 原始键做黑名单剔除后再哈希"（`ticket_sync_extract_state_service.py` 的 `VOLATILE_KEYS`/`COMMENT_KEYS`）。黑名单只覆盖英文键，bitable 表格的以下噪声键未被过滤，导致哈希每次不同、缓存永不命中：

- `更新时间`（中文键，每次拉取变化）
- `Last Modiied By`（错拼键；人员快照在"多维表格助手↔汤利"间轮换，avatar_url 的 CDN host 在 s1/s3 间轮换）

**架构方向**（用户拍板）：入口即映射，内部一切处理用内部字段；外部原始字段只保留两个合法用途——AI 提示词上下文、调试/审计存档。没配置或配置错 = 改配置，不靠代码兜底掩盖。

## 二、改动内容

### 1. 提取指纹改映射快照白名单（阶段1）

**文件**：`modules/ticket/service/sync/ticket_sync_extract_state_service.py`

- 新增 `FINGERPRINT_MAPPING_KEYS` 业务键白名单：`ticketStore / ticketVender / ticketModle / ticketPos / ticketSco / l1Response / stepReason / reason`；
- `build_source_hash` / `build_source_snapshot` 新增 `mapping_snapshot` 参数：快照存在且有业务键值时，指纹 = `title + description + 映射快照业务键`；快照缺失或业务键全空时**回退旧 rawPayload 过滤口径**（存量行为不回退）；
- `ticketStatus` 不参与指纹：工单状态流转不再触发重提取（分类/状态总结链路各自处理状态变化）；
- `bitableRecordId/Url/createTime`、人员、优先级等元数据键不参与指纹；
- 黑名单逻辑保留，仅作回退口径与 description 内嵌噪声剔除。

**调用方同步修改**：
- `modules/ticket/service/sync/ticket_sync_post_process_service.py`：从工单 `extra_data.external_field_mapping` 读快照传入；
- `modules/ticket/service/ai/ticket_light_ai_service.py`：`extract_ticket_sync_fields` 新增 `mapping_snapshot` 参数；
- `modules/ticket/service/ai/ticket_light_ai_retry_service.py`：补偿重跑同口径传入。

**部署后过渡**：已落库工单的缓存状态（`ai_sync_extract.meta.sourceHash`）是旧口径哈希，新口径下首次同步会 miss 一次并重跑提取（一次性代价），跑完后按新口径收敛。

### 2. 补全 remote_sync 映射快照（阶段1.5）

**文件**：`modules/ticket/service/sync/ticket_remote_sync_service.py`

此前 `build_upsert_model` 仅在客户/内部优先级存在时才写 `external_field_mapping` 快照（残缺），导致 remote 通道提取指纹只能回退旧口径。现对齐另外两个入口，把远端工单的关键业务字段完整写入快照：`ticketNo/title/description/ticketStatus/ticketModle/internalOwner/internalOwnerEmail/stepReason/customerPriority/internalPriority`（文本型）+ `ticketStore/ticketPos/ticketSco/ticketVender/reporterName/reporterEmail`（从原始 item 多别名提取）。已有键不覆盖（`setdefault`）。

### 3. 兜底收敛为"映射快照优先"（阶段2）

口径统一为：**映射快照（业务事实源）→ extra_data 顶层直传 → raw_payload（末级兜底，存量数据保护）**。

| 文件 | 改动 |
|---|---|
| `modules/ticket/util/ticket_store_resolution_util.py` | `resolve_source_store_code` 优先级从 `raw_payload→extra_data→log_pull_config→快照` 改为 `快照→extra_data→log_pull_config→raw_payload` |
| `modules/ticket/service/sync/ticket_sync_automation_service.py` | assignee_email 兜底链把 `mapping_payload` 提到 `raw_payload` 之前 |
| `modules/ticket/service/sync/ticket_sync_comment_service.py` | `_read_sync_field_text` 读取链插入映射快照层（模型属性→extra_data→**映射快照**→raw_payload） |

**保留不改**：`ticket_sync_payload_service.py` 的 `externalCreateTime` 读取——它是入口级同步元数据（不经过字段映射体系，两个通道键名不统一），且 `sync_object.create_time` 优先级更高。

### 4. 拉取快照哈希剔除噪声（顺带）

**文件**：`modules/ticket/util/ticket_feishu_bitable_util.py`

`build_pull_snapshot_hash` 排除 `source_payload` 中的 `raw_payload` 键：哈希主体只看映射后业务字段。此前 `Last Modiied By` avatar 轮换等噪声会误判"记录有变化"，触发整条同步链（含提取）重复入库。

**部署后过渡**：存量工单的 `bitable_pull.snapshotHash` 是旧口径（含 raw_payload），新口径下首次拉取会因哈希不同而入库一次（幂等 upsert，无重复数据风险），之后按新口径跳过。

### 5. 审计失败 error_code 兜底分类（P3）

**文件**：`modules/ticket/service/ai/ticket_light_ai_service.py`

`_resolve_error_code` 从"仅识别超时（其余返回 None）"改为四类判定：超时→`AI_TIMEOUT`、HTTP 状态错误→`AI_HTTP_FAILED`、JSON 解析→`AI_RESULT_UNPARSEABLE`、其余→`AI_UNKNOWN_ERROR`。消除 prod 近30天 stat_classify 722 条、sync_extract 299 条失败记录 error_code 空值问题。

## 三、映射后字段与原始字段的格式差异（重要）

下游消费从原始字段切换到映射快照时，须注意映射转换（`FeishuBitableUtil.build_pull_field_mapping_from_record`）对格式做了归一化：

| 目标字段类型 | 原始格式（bitable fields） | 映射后格式 | 影响 |
|---|---|---|---|
| 普通文本 | 任意标量/富文本片段/多值列表 | `normalize_record_scalar`：富文本拼接为纯文本；多值按 `joinSeparator`（默认逗号）拼接；dict 抽 text/name/value 键或 JSON 序列化 | 与原始值可能不同（如多选变逗号串） |
| 人员姓名 | `[{id,name,en_name,avatar_url...}]` 人员结构数组 | `extract_person_name`：抽 name 键，多人逗号拼接 | avatar/email 等结构信息丢失（有 email 目标字段单独映射） |
| 人员邮箱 | 同上 | `extract_person_email`：抽 email 键 | 同上 |
| 附件 | 附件结构 | `extract_attachment_tokens`：fileToken 列表 | 只存 token |
| 时间类（createTime） | 毫秒时间戳/文本 | `normalize_record_datetime_text`：`YYYY-MM-DD HH:MM:SS` | 格式固定 |
| 空值 | null/空 | 跳过不写（可配 defaultValue） | 快照中键可能缺失 |

**本次改动的适配情况**：上述使用位置（提取指纹、门店解析、评论读取、拉取快照）均只做**等值比较或文本消费**，映射后格式（标量化）不影响判定逻辑；指纹口径变化导致的"首次重跑"见上文过渡说明。

## 四、阶段3：散落外部键配置收敛指引（运维操作，未改代码）

以下配置仍单独配置 bitable 列名（外部字段），与 `bitablePull.fieldMappings` 形成两处维护。消费点已逐一核实，收敛方式如下（**本版本不强制改，改配置时参照执行**）：

| 配置项 | 位置（同步配置页面） | prod 当前值 | 消费位置 | 收敛方式 |
|---|---|---|---|---|
| `messageSync.bitableTicketNoField` | 同步自动化→消息同步→工单号字段 | `(IT)SNow工单号_TICKET_NO` | **无实际消费点**（仅默认值归一化，代码已死配置） | 可直接清空或保留默认 `ticketNo`，无需配置 |
| `messageSync.bitableStepReasonField` | 同步自动化→消息同步→排查过程字段 | `跟進過程沟通和结论【...】` | `ticket_message_sync_service.py:1162/1259`（实时读表格字段） | 属"实时读表格列"场景，与 fieldMappings 无关，**保留**（见下方说明） |
| `personReminder.personField` | 同步自动化→人员提醒→人员字段 | `当前负责人` | `ticket_sync_notify_service.py:5223+`（实时读表格字段聚合） | 同上，**保留** |
| `summaryReport.statusField/categoryField/priorityField` | 同步自动化→汇总报告 | `状态`/`分类`/`优先级` | `ticket_sync_notify_service.py:3880/6437`（实时读表格字段统计） | 同上，**保留** |
| `versionRegistrationCheck.crField/versionField` | 同步自动化→版本登记核对 | `CR# or IN# or Jira No.` | `ticket_version_registration_check_service.py:341`（实时读表格字段） | 同上，**保留** |

**为什么"实时读表格"类配置不能收敛进 fieldMappings**：`summaryReport`、`personReminder`、`versionRegistrationCheck`、消息同步的排查过程回读，都是**直接查询多维表格当前值**（不经过工单入库链路），读的是原始 fields，必须用表格列名寻址。fieldMappings 只在"拉取入库"时生效，管不到这些场景。它们属于入口寻址的合法外部字段配置（同 `filterFormula`），不算体外循环。

**结论修正**：上一轮分析中"6 个散配置收敛进 fieldMappings"的判断，经消费点逐一核实后修正——真正无消费的只有 `bitableTicketNoField`（死配置），其余 5 个都是实时读表格场景，外部列名是其合法形态，**保持现状即可**。

## 五、验证

- 全量测试：1208 passed；1 failed（`test_ticket_feishu_event_dispatch_engine`，基线问题，与本次无关）+ 6 errors（`test_post_async` 本地连不上 DB 的环境错误）均经 stash 对照实锤为存量问题；
- 本次新增测试：提取指纹映射快照口径 4 个用例（噪声免疫/状态免疫/业务键变化/回退口径），全过；
- ruff 全部通过。

## 六、剩余风险与后续

1. **一次性重跑**：部署后首次同步，提取指纹（新口径）与拉取快照哈希（新口径）均与存量不同，各触发一次入库/提取，幂等无数据风险；
2. **remote 快照完整性**：阶段1.5 补齐后建议观察 remote 通道工单的 `external_field_mapping` 是否按预期落全；
3. **兜底未彻底删除**：raw_payload 兜底保留为末级（存量数据保护），后续可按用户"配置错=改配置"原则在存量数据确认后移除；
4. 翻译补偿对永久失败工单的无限重试：用户决定自行调整超时时间，未改。
