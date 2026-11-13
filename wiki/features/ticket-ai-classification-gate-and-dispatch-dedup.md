# 工单 AI 分类防重与延后后处理投递去重设计

- 日期：2026-11-12
- 状态：已实施
- 关联排查：INC00002260329（prod，bitable_pull 场景）

## 一、问题背景

prod 工单 INC00002260329 的同步日志暴露两个问题：

1. **每次同步必重分类**：09:50（两次）、10:10、10:16 共四次完整 AI 分类，各消耗一次 LLM 调用，且无评论变化（comment_count=0 恒定）。根因是闸门顺序缺陷：
   - 旧闸门先判 `has_complete_ticket_classification_fields`（要求 category_name 等 10 个字段全部非空）；
   - `categoryName` 允许为空（提示词明确"不确定时留空字符串，不要编造"），本单三次结果均为空；
   - 字段完整性永不通过 → 每次同步无条件重分类，`has_successful_ai_classification`（内容哈希比对）永远走不到。
2. **并发双投递**：09:50:22 与 09:50:27 两个不同 task_id 的延后后处理任务（两个独立 trace），各自完整跑了一遍后处理。非 broker 重发（task_id 不同 = send_task 被调用两次），根因候选为多维表格拉取锁 TTL 280s 不续租的两批次并发（先查后插竞态，见记忆 ticket-bitable-pull-lock-race）。

副作用实证：同一输入四次分类结论漂移（needRnd/rootCauseType/solutionType 来回翻转），重复执行本身在制造结果不稳定。

## 二、分类闸门重排

### 2.1 新闸门顺序（run_auto_ticket_ai_classification）

```
场景/开关判定（原有，不变）
  ↓
force_reclassify？→ 是：直接执行（手动/批量强制语义不变）
  ↓
成功记录存在？（extra_data.ai_classification.success == True）
  ├─ 存在 → 按场景口径比对哈希 → 未变化：跳过（categoryName 为空也跳过）
  │         - 同步类场景（bitable_pull/external_sync/remote_pull/manual_create）：静态哈希
  │         - 状态变更场景（ticket_status_change_*）：全量哈希（含评论）
  └─ 不存在 → 同步场景失败计数 < 3？→ 是：执行 / 否：跳过（状态变更/强制不受限）
  ↓
执行占坑（Redis SET NX EX，同工单并发只有第一个执行）
  ↓
_execute_classification（原 LLM 调用与回填逻辑抽出为私有方法）
```

`has_complete_ticket_classification_fields` 保留但降级为日志诊断，不再参与闸门。

### 2.2 双口径哈希

| 哈希 | 构成 | 写入字段 | 消费场景 |
|---|---|---|---|
| 全量 | 标题+描述+**评论**+根因+方案 | `sourceHash` | 状态变更场景比对（状态切换代表新阶段，结合最新讨论重判） |
| 静态 | 标题+描述+根因+方案（不含评论） | `staticSourceHash` | 同步场景比对（评论区是排查讨论，不应被任意同步捎带触发重分类） |

存量成功记录无 `staticSourceHash` 时按旧全量哈希（评论传 None 口径）兜底比对，不一致则重跑一次并补齐新哈希，之后收敛。

### 2.3 失败计数节流

- AI 无结果路径补写 `ai_classification = {success: False, failCount: N+1, lastFailAt, lastFailReason}`（最近一次结果整体覆盖：失败覆盖成功、成功覆盖失败清零）；
- 同步场景 `failCount >= 3`（`SYNC_SCENE_FAIL_LIMIT`）跳过，等待状态变更或手动重归类；
- 状态变更场景与 `force_reclassify` 不受限。

### 2.4 执行占坑

- 键：`ticket:classify:run:{ticket_id}`，`SET NX EX 300`；
- 获取失败 → 后到任务跳过（skipReason=同一工单已有分类任务执行中）；
- Redis 异常按放行处理（宁可偶发重跑，不卡死分类链路）。

## 三、投递去重（两层）

### 3.1 dispatch 层占坑（ticket_sync_post_process_service.dispatch_deferred_sync_post_process_task）

- 键：`ticket:sync:dispatch:dedup:{ticket_no}:{scene}:{snapshotHash}`，`SET NX EX 120`；
- snapshotHash 取 `sync_payload.extraData.bitable_pull.snapshotHash`（bitable_pull 场景），无哈希场景键退化为 ticket_no+scene；
- 重复投递返回 `skipped=True, skipReason=duplicate_dispatch`，不再发送 Celery 任务；
- Redis 异常按放行。

### 3.2 Celery 入口执行标记（module_task.celery_tasks.run_ticket_sync_deferred_post_process_task）

- 键：`ticket:sync:dispatch:exec:{ticket_no}:{scene}:{snapshotHash}`，`SET NX EX 60`；
- 兜住绕过 dispatch 层的投递来源；60s 短窗口只拦并发，先执任务异常终止后后续同步可尽快重试；
- Redis 异常按放行，业务层幂等（翻译哈希/分类哈希/群推送去重）继续兜底。

### 3.3 工具下沉

`modules/ticket/util/ticket_dispatch_dedup_util.py`：键构建、快照哈希提取、占坑/标记获取均为纯 Redis 操作无 DB 副作用，dispatch 层与 Celery 入口层共用，符合 util 边界。

## 四、变更文件

| 文件 | 变更 |
|---|---|
| `server/modules/ticket/service/ai/ticket_auto_classification_service.py` | 闸门重排、双口径哈希、失败计数、执行占坑、_execute_classification 抽取 |
| `server/modules/ticket/service/sync/ticket_sync_post_process_service.py` | dispatch 层投递占坑 |
| `server/module_task/celery_tasks.py` | Celery 入口执行标记 |
| `server/modules/ticket/util/ticket_dispatch_dedup_util.py` | 新增投递去重工具 |
| `server/tests/test_ticket_auto_classification_gate.py` | 新增 11 用例 |

调用方（ticket_service 状态变更 / ticket_batch_reclassification_service 批量 / ticket_sync_post_process_service 同步）签名不变，无需改动。

## 五、对现有行为的影响

- categoryName 恒空工单：从"每次同步必重分类"收敛为"成功一次后同步跳过"；
- 评论变化：同步场景完全不触发重分类；状态变更场景按全量哈希判断（有新讨论才重判）；
- 失败工单：同步场景 3 次封顶（行为变化：不再无限重试）；
- 存量已分类工单：首次同步各重跑一次补齐 staticSourceHash，之后收敛（一次性 LLM 成本）；
- 手动/批量强制重归类：语义不变；
- classification_source=external_mapping 的 issueType 保护：不变。

## 六、后续可选项（未实施）

- 拉取锁 TTL 不续租根治（心跳续租/调大 TTL）——投递去重已兜住其后果；
- 存量活跃工单低峰期批量预热补哈希。

## 七、旧分类候选清单配置化与归一化收紧（2026-11-12 二批）

### 7.1 背景

`category_name`（工单列表"分类"列）的候选清单原硬编码在 `TicketLightAiService.TICKET_CATEGORY_CANDIDATES`（11 项），改清单需发版；归一化兜底 `_normalize_ticket_category(raw) or raw` 会把 AI 无视约束返回的预设外自由文本原样写入 `category_name`，污染按分类聚合的统计维度（工单统计分组、专题统计、导入链路均无枚举校验）。

### 7.2 配置结构

`statClassification` 新增两个配置项（工单同步配置页 ⑥ 卡片可视化维护）：

| 配置项 | 类型 | 默认值 | 语义 |
|---|---|---|---|
| `categories` | string[] | 历史 11 项硬编码清单 | 旧分类候选清单，AI 分类统计与同步统一提取共用；提示词候选注入、prompt_hash、归一化均从配置读取 |
| `autoExpandCategory` | bool | false | AI 返回预设外分类时是否自动加入候选清单：开启=追加到配置并采用；关闭（默认）=按留空处理 |

### 7.3 归一化收紧

`_normalize_ticket_category` 增加可选 `candidates` 参数；**删除 `or raw` 兜底**——识别失败的分类文本统一返回空字符串，与提示词"不确定时留空，不要编造"口径一致。闸门重排（本文第二节）后留空无代价，不会再触发重复分类。

### 7.4 链路改造点

- `classify_ticket_statistics`：读配置 → 候选清单传入归一化 → 自动扩展在调用方处理（`TicketSyncConfigService.append_ticket_category_candidate` 持久化回写 sys_config，失败不抛出只告警）；
- `extract_ticket_sync_fields`：request_payload/系统提示词/user_prompt/prompt_hash 四处候选来源改为配置；
- AI 测试服务两条链路同步改为配置读取，测试链路演示自动扩展语义但不落库；
- 循环导入说明：config→notify→light_ai 存在环，light_ai 内按项目惯例函数内延迟导入 config 服务。

### 7.5 边界

- ~~别名表 `TICKET_CATEGORY_ALIASES` 保持硬编码~~（2026-11-13 已删除，见 7.7）；
- Excel 导入"问题分类"列的枚举校验未加（另一入口，可后置）；
- 存量自由文本 `category_name` 数据未清洗，需要时用批量重归类清理。

### 7.6 后续二批（2026-11-13）

1. **工单列表主表格新增「问题分类」列**：`categoryName` 在列设置中按需勾选（`defaultHidden`，默认不显示，与状态总结同策略）；排序白名单（`_ticket_sort_expression_map`）补 `categoryName/category_name`；导出列选项自动继承（基于同一 options 数组）。
2. **专题统计分类维度跟随配置**：`CATEGORY_ORDER`（促销/券/会员/印花）降级为回退清单；新增 `get_topic_category_order(db)` 读 `statClassification.categories`（末尾追加"其他"兜底桶），AI 归类校验、`build_summary`/`build_result`、飞书卡片 `category_rows` 三处全部改用动态清单；飞书卡片遍历改为 `summary["category"].keys()` 与汇总同源。配置读取失败告警并回退固定清单。

### 7.7 别名表删除（2026-11-13 三批，方案二）

原硬编码 `TICKET_CATEGORY_ALIASES`（25 条：promotion→促销、优惠券→券、卡死→POS卡死、挂单→取单挂单等）整体删除，归一化收敛为**两级匹配**：

1. 候选精确匹配；
2. 候选双向包含匹配（`候选.lower() in 返回文本.lower()` 或反向）。

AI 返回不在两级匹配内的文本 → 判为预设外新内容 → 由 `autoExpandCategory` 开关决定入清单采用（记录）或留空（丢弃）。语义与"让 AI 只返回配置枚举，枚举外按开关处理"的目标对齐，代码零硬编码映射。

**实测边界**（双向包含的固有语义，与别名表无关）：

- 仍被兜住的变体："日结算"→日结（含"日结"）、"优惠券"→券、"客户端"→POS客户端（子串）——删表前后行为一致；
- 删表后改为留空的变体："死机"→空（旧映射 POS卡死）、"support"→空（旧映射 支持类）、"promotion"→空（旧映射 促销）、"挂单"→空（旧映射 取单挂单，注意"取单挂单"含"挂单"所以反向命中不成立）——此类变体依赖自动扩展开关自愈，或用户把变体加进候选清单。

经验：别名表 25 条中约六成条目本就被包含匹配冗余覆盖，真实增量只有上述四个语义变体；为它们维护一张硬编码表不如把责任交给已有的自动扩展机制。
