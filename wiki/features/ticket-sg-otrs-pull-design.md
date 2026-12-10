# SG 工单拉取（sgPull）设计

> 2026-12-10 落地并**当日重构**：v1 为"OTRS 抓取 → 直写飞书目标表"（原脚本平移）；按业务口径重构为"OTRS 抓取 → 字段映射 → 内部模型 → 公共入库链路"（SN 拉取同模式）。本文档以重构后为准，第 7 节保留 v1→v2 演进记录。

## 1. 背景与目标

原 sg 工单提取脚本（compare_ticket/read_ticket/sync_tickets.sh）为独立 Python 脚本：硬编码账密登录 OTRS（helpdesk.css1983.com，Znuny 6.5）→ 抓开放工单 → 与飞书目标表差集 → 写回目标表。痛点：凭证硬编码、无幂等护栏、无可观测性、POS 路由等业务规则与平台公共模块逻辑割裂。

目标（业务口径）：
- **字段提取逻辑保留**：OTRS 页面解析、正文清洗、图片抓取原样保留；
- **业务路由废弃**：POS 关键词路由、商家映射等不再保留，统一按平台公共系统模块逻辑处理；
- **字段映射可配置**：外部字段（OTRS 页面 label）→ 内部工单模型标准外部字段，SN 同款 fieldMappings 机制；
- **走公共入库链路**：模块归属/状态映射/人员映射/优先级/通知/AI 全部复用 `detect_fields` 公共解析，零 SG 专用分支。

## 2. 技术路线

- **纯 HTML 抓取**：网关层实测阻断 Generic Interface（SOAP rpc.pl 502 / REST 503），账号无管理员权限；HTML 链路本地与阿里云双端实测可用。
- **SN 同模式**：套 `TicketServiceNowPullService` 模式——`build_sg_pull_sync_object` 转换 → 双层查重 → 快照哈希去重 → 冲突让位 → `TicketSyncService.sync_external_ticket(scene="sg_pull")` → 延后后处理。
- **独立场景**：`SOURCE_SYSTEM/SYNC_SCENE = "sg_pull"`，场景×步骤开关总表新增「SG拉取」列。

## 3. 文件布局

```
sgPull 配置段（ticket_sync_config_service.py，SN 口径重定义）
    ↓
定时任务 pull_sg_otrs_ticket_sync（scheduler_maintenance.py）
    ↓
TicketSgPullService.run_sg_pull_services（service/sync/ticket_sg_pull_service.py，主编排）
    ├── TicketSgOtrsSessionService      会话（登录/cookie 缓存/互斥重登/重试原语）——保留
    ├── TicketSgOtrsOpenPullService     列表（dashboard 分页 + In Progress CSV）——保留
    ├── TicketSgOtrsDetailService       详情（label/value/正文清洗/图片）——保留
    ├── ticket_sg_otrs_field_util       纯函数（P 码提取/工单号归一/OTRS 时间解析）——瘦身保留
    └── TicketSyncService.sync_external_ticket  公共入库（scene=sg_pull）
凭证：CredentialResolveService.resolve_basic_auth_credentials_sync（basic_auth 投影，本次新增公开方法）
已删除：ticket_sg_otrs_sync_service.py / ticket_sg_otrs_bitable_write_service.py（v1 直写链路）
数据模型：entity/vo/ticket_sg_otrs_vo.py（SgOtrsTicketData / SgOtrsTicketImage（含 src_url））
```

## 4. 字段映射

默认映射（`DEFAULT_FIELD_MAPPINGS`，sgPull.fieldMappings 配置覆盖/追加，成对替换语义与 SN 一致）：

| OTRS sourceField | 内部 targetField | 说明 |
|---|---|---|
| Ticket No | ticketNo | 幂等主键（显示号） |
| Title | title | 事件主题 |
| Email Content | description | 清洗后正文 |
| Created | createTime | 报障时间（parse_otrs_datetime 解析 MM/DD/YYYY HH:MM） |
| Customer Email | reporterEmail | 报告人邮箱 |
| Customer Name | reporterName / firstLineAssigneeName | 报告人（一线默认=报告人，SN 同款） |
| Queue | ticketModle | 模块归属入口 → 公共映射链 |
| Site | ticketVender | 商家原值直传（vendorMappings/项目映射归一） |
| State | ticketStatus | 状态 → 公共 statusMappings |

优先级：`Service` P 码（兜底 `Priority` 首位数字）→ `priorityMappings`（默认 P1→P0…P4→P3）→ `complete_ticket_priority_pair` 成对补齐。

模块归属公共链优先级（全来源通用，`TicketSyncAutomationService.detect_fields`）：ticketFieldRules > moduleMappings 关键词 > moduleCode 直查 > moduleName 映射 > moduleId 直查。

## 5. 幂等、冲突与护栏

- **查重**：`TicketDao.get_ticket_by_no_sync`（ticketNo 权威）→ `get_ticket_by_source_record_sync("sg_pull", OTRS TicketID)`（辅助）；
- **快照哈希**：映射后业务字段白名单（SN 同款 18 字段）SHA256，存 `extra_data.sg_otrs_pull.snapshotHash`，未变化跳过；
- **冲突让位**：`resolve_scene_owner_conflict(owner_scene="bitable_pull", skip_reason="sg_conflict_bitable_owner")`——存量单属多维表格拉取维护时 skip（可配 overwrite）；
- **护栏登记**：`SOURCE_SYSTEM_SCENE_MAP` 加 `sg_pull`；post-process 向量/翻译/自动化三个场景 map、AI 提取/分类场景 map、群推送场景 map 全部补 `sg_pull` 键（snowPullEnabled 曾因漏登 map 成为死键的教训已吸取）；`automationConfig` 新增 `autoIdentifyOnSgPull` 等三键；`aiSyncExtract.sgPullEnabled`；`groupPush.sendAfterSgPull`；`translateConfig.translateOnSgPull`。

## 6. 附件与回写

- **附件策略**（sgPull.attachmentMode）：`auto`（默认）——图片 URL 不带 cookie 匿名 GET 200 且 image/* 时存直连链接 `{"name","url"}`；否则二进制传飞书 im 文件（`upload_feishu_file_async`，feishuAuth 凭证）存 `{"name","mediaKey","size"}`；`always_upload` 一律传飞书。统一落 `extra_data.sg_otrs_attachments = {"otrsImages": [...]}`；飞书形态查看复用评论媒体换链（`get_uploaded_file_async`）。
- **回写**（sgPull.bitableWriteback）：复用 SN 回写模式——`TicketSnowBitableWritebackService.writeback_for_ticket` 场景感知取段（snow_pull→snowPull 段，sg_pull→sgPull 段），查到更新/查不到新增，默认关 + dryRun 开。

## 7. v1 → v2 演进记录

- v1（当日早些时候部署阿里云）：抓取 → POS 路由/商家映射 → 直写飞书目标表（差集=全表比对 1.3 万行）。dryRun 验证通过（75 单/13202 条/missed=0），未做过真实写入，目标表零污染。
- 重构动因（业务口径）：POS 路由等 SG 专用业务规则不需要，统一走公共系统模块逻辑；"尽量保留原有逻辑"限定为**字段提取逻辑**；外部字段需配置映射进内部模型。
- v2 变更：删 POS 路由全套 + 直写服务；查重从"目标表全表比对"改为"平台库 ticketNo 双层查重"（顺带消除 10 分钟全表拉取）；新增公共入库编排、场景开关、回写段、附件双形态策略。
- v1 遗留配置键（target/fieldMapping/merchantMap/posRouting 等）由 `normalize_sg_otrs_pull_config` 显式清除，存量配置平滑迁移。

## 8. 已知边界与后续

- 拉取范围是"当前开放工单"快照（仪表盘 + In Progress），已关闭单不在范围（原脚本同口径）；
- 模块归属质量依赖 moduleMappings/字段规则配置——首轮 dryRun 关注未解析单；
- OTRS 页面结构变更会批量解析失败（任务日志 failures 暴露）；
- 历史存量单（目标表 1.3 万行）不入平台库；如需历史补数，走后续对账/导入方案另行评估。
