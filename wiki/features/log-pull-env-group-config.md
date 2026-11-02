---
title: 日志拉取环境分组配置
type: entity
entity_category: feature
source_type: code
knowledge_state: stable
confidence: high
created: 2026-08-12
updated: 2026-10-29
related_files:
  - server/modules/ticket/entity/vo/ticket_log_pull_vo.py
  - server/modules/ticket/controller/ticket_log_pull_controller.py
  - server/modules/ticket/service/log_pull/ticket_log_pull_service.py
  - server/modules/ticket/service/log_pull/store_config_row_util.py
  - server/modules/ticket/service/log_pull/ticket_store_sync_config_service.py
  - server/modules/ticket/service/log_pull/ticket_store_sync_service.py
  - server/modules/ticket/dao/ticket_log_pull_dao.py
  - server/modules/ticket/service/sync/ticket_sync_field_mapping_service.py
  - server/modules/ticket/service/sync/ticket_sync_automation_service.py
  - server/modules/ticket/service/sync/ticket_sync_payload_service.py
  - server/module_task/scheduler_maintenance.py
  - web/src/components/ticket/LogPullConfigFields.vue
  - web/src/views/ticket/logPullRecord/index.vue
  - web/src/views/ticket/hooks/useLogViewer.js
  - web/src/views/ticket/syncAutomation/index.vue
  - web/src/views/ticket/syncAutomation/hooks/useLogPullExternalConfig.js
  - web/src/api/ticket/logPull.js
  - web/src/api/ticket/ticket.js
  - server/tests/test_ticket_log_pull_record_environment_filter.py
---

# 日志拉取环境分组配置

## 概述

日志拉取外部接口配置从扁平多环境升级为 **"环境分组 → 子环境 → 商家映射"** 三层模型，实现用户选择环境分组和商家后自动匹配子环境及凭证，无需手动记忆子环境关系。

## 配置结构

配置存储在 `sys_config` 表，`config_key = "ticket.logPull.external"`，JSON 格式：

```json
{
  "prod": {
    "label": "生产环境",
    "items": {
      "prod": {
        "label": "生产环境",
        "insertUrl": "https://prod.xxx.com/api",
        "pageUrl": "https://prod.xxx.com",
        "credentialBindingId": "123",
        "origin": "https://erp.rta-os.com",
        "vendorFilter": ["*"]
      }
    },
    "defaultItem": "prod"
  },
  "uat": {
    "label": "UAT环境",
    "items": {
      "uat1": {
        "label": "UAT1",
        "insertUrl": "https://uat1.xxx.com/api",
        "pageUrl": "https://uat1.xxx.com",
        "credentialBindingId": "456",
        "origin": "https://uat1.rta-os.com",
        "vendorFilter": ["10001", "10002"]
      },
      "uat2": {
        "label": "UAT2",
        "insertUrl": "https://uat2.xxx.com/api",
        "pageUrl": "https://uat2.xxx.com",
        "credentialBindingId": "789",
        "origin": "https://uat2.rta-os.com",
        "vendorFilter": ["10003", "10004"]
      }
    },
    "defaultItem": null
  }
}
```

### 字段说明

| 层级 | 字段 | 类型 | 说明 |
|------|------|------|------|
| 分组 | `label` | string | 用户可见的分组名称（如"生产环境"） |
| 分组 | `items` | object | 子环境映射，key 为子环境标识 |
| 分组 | `defaultItem` | string / null | 商家未匹配时的兜底子环境 key |
| 子环境 | `label` | string | 子环境展示名称 |
| 子环境 | `insertUrl` | string | 日志录入接口地址 |
| 子环境 | `pageUrl` | string | 页面列表查询地址 |
| 子环境 | `credentialBindingId` | string | 统一凭证绑定 ID |
| 子环境 | `origin` | string | 请求 Origin 头 |
| 子环境 | `vendorFilter` | string[] | `["*"]` 全部商家，或 `["10001","10002"]` 指定 |

## 向后兼容

- **旧单环境格式** `{insertUrl, pageUrl, credentialBindingId, ...}` → 自动升级为一个默认分组
- **旧多环境格式** `{env1: {insertUrl,...}, env2: {insertUrl,...}}` → 每个环境升级为独立分组，`vendorFilter` 设为 `["*"]`
- 升级在 `_normalize_external_config` 中自动完成，保存时写入新格式

## 日志拉取记录存储

- `TicketLogPullRecord.environment` 字段存储 `group_key:item_key` 格式（如 `uat:uat2`）
- 历史记录存储旧环境 key 仍可兼容，`_get_external_config_dict` 会遍历分组查找匹配

### 记录列表的环境筛选口径（2026-10-29 修复）

**缺陷背景**：查询区「环境」下拉的选项来自外部接口配置的环境**分组**（`_get_environment_options` 返回 `key=group_key`），
而记录表存的是 `group_key:item_key`；早期 DAO 用等值匹配 `environment == 'UAT'`，对 `UAT:UAT1` 恒不成立，
导致「日志拉取管理页选环境后查询恒为空、选全部环境正常」。

**现行口径**（`TicketLogPullDao.build_environment_filter(environment, extra_values)`）：

| 匹配类型 | 命中值示例 | 覆盖场景 |
| --- | --- | --- |
| 分组等值 | `UAT` | 早期只存分组 key 的记录 |
| `分组key:` 前缀 | `UAT:UAT1`、`UAT:UAT2` | 当前口径；子环境后来从配置删除也能查到 |
| 历史子环境等值 | `uat2` | 环境分组改造前只存子环境 key 的旧记录，由 `extra_values` 传入 |

- 前缀匹配使用 `startswith(..., autoescape=True)`，分组 key 中的 `_`/`%` 按字面处理，不会误命中相似分组（如 `UAT` 不会命中 `UATX:...`）
- 传入值本身已含 `:` 时按精确复合值匹配，避免把 `uat` 当成 `uat1` 的前缀
- 历史子环境 key 由 `TicketLogPullService.resolve_environment_legacy_values(_async)` 按外部接口配置展开（仅在选择分组且分组存在时读配置）；分组被删除后返回空列表，只按原值匹配并留 debug 日志
- 生效范围：`list_log_pull_records(_async)`（管理页，带 `environment_legacy_values`）与 `list_ticket_records(_async)`（工单详情 Tab，无历史展开）；两个接口的 `environment` 参数行为因此一致

**配套变更**：

- `TicketLogPullEnvironmentOptionModel` 新增 `items: [{key, label}]`，`vendor-store-options` 的 `environments` 返回子环境信息，前端「环境」列按「分组名 / 子环境名」展示（`getEnvironmentLabel` + `environmentLabelMap`），历史值回退原始值
- 配置读取收敛到 `_load_normalized_external_config(_async)`，环境选项、历史值展开复用同一入口
- 回归测试：`server/tests/test_ticket_log_pull_record_environment_filter.py`（sqlite 内存库，覆盖三种口径、全部环境、LIKE 转义与异步链路）

## 门店编号空间治理（2026-09-22 新增，INC00002013662）

门店存在两个编号空间，全链路禁止混用：

| 字段 | 空间 | 用途 |
|------|------|------|
| `sourceStoreCode` | 商家业务编码（如 SAP 编号 215087） | 仅展示来源与 AI 一致性判断，**永不作为提交值** |
| `storeId` / `org_no` | 日志平台门店机构号（333） | 提交给外部日志接口 |

碰撞陷阱：同一数字可既是 A 店 `org_no` 又是 B 店 `sap_org_no`（惠康 vender5 下 org_no=333=WATERSIDE，而 org_no=550944 仓库的 sap_org_no=333），跨列匹配会把值改写到错误门店。

规则与实现：

- **自动链路**：`resolve_store_by_external_value` 按 `sap_org_no → org_no` 唯一候选映射；失败透传原值。`detect_fields` 输出 `storeMappingMatched` 标记（唯一映射=True，透传/回填=False）；自动化门禁 `verify_store_by_org_no` 拦截透传值（跳过并通知），歧义（多 org_no 命中）中断并留候选审计。
- **hints 写入**：`refresh_log_pull_hints` 仅在 `storeMappingMatched=True` 时写 `storeId`；透传场景（storeId==sourceStoreCode）不写并**清除旧值**；本次无门店字段时保留旧值；键缺失按旧口径写入（向后兼容）。保证 `hints.storeId` 恒为 org_no 空间或缺失。
- **web 回显**：`storeId` 回填候选中移除 store_code 空间的 `ticketStore`；`sourceStoreCode` 只进展示位（提示区展示映射关系/未匹配警告）。`syncStoreSelection` 匹配收窄为 org_no-only（storeId/storeCode 两列）；storeId 为空且 sourceStoreCode 存在时允许按 `sapOrgNo` 唯一兜底回填；切换商家清空 sourceStoreCode。
- **web 提交**：`store-match-change` 事件回报匹配状态；门店按 org_no 匹配不到配置时二次确认"确认按 org_no 直接提交？"（放行手输新店 org_no，拦住误填来源编码）；`sourceStoreCode` 不进提交 payload。
- 回归测试：`tests/test_ticket_sync_store_hints_space.py`。

## 门店配置的环境隔离（2026-08-29 新增）

`ticket_log_pull_store_config` 表增加 `environment` 字段（存环境分组 key，如 `prod`/`uat`），门店配置按环境隔离：

- **唯一键升级**：`environment + vender_no + org_no + sap_org_no` 四元组，同一门店可在不同环境各存一条
- **门店下拉联动**：拉取日志弹窗、记录查询区的门店选项均随所选环境分组过滤（`vendor-store-options` 接口新增 `environment` 参数）
- **导入归属环境**：导入弹窗必选环境，Excel 表格与解析逻辑不变；增量导入按四元组匹配，覆盖导入**只清空所选环境**旧数据
- **列表过滤**：门店配置列表弹窗支持按环境筛选并展示环境列；查询为精确匹配，环境为空的存量记录只能通过"全部环境"查询或空环境链路命中
- **自动分析联动**：自动识别/校验门店时使用同步配置 `logPullDefaults.environment`（`group:item` 格式）的**分组部分**过滤门店配置；`verify_store_by_org_no`、`list_store_candidates_by_external_value`、`resolve_store_by_external_value` 均已带上该环境

### 相关 DAO 方法签名变更

| 方法 | 变更 |
|------|------|
| `list_store_configs_by_vender_no(db, vender_no, environment=None)` | 新增环境参数 |
| `verify_store_by_org_no(db, *, vendor_no, org_no, environment=None)` | 新增环境参数 |
| `get_store_config_by_match(..., environment="")` | 匹配键加入环境 |
| `delete_store_configs_by_environment(db, environment)` | 新增：按环境删除，供覆盖导入使用 |
| `import_store_config_services(..., environment=None)` | 新增环境参数，未传拒绝导入 |

## 匹配逻辑

1. 用户选择环境分组（如 `uat`）
2. 用户选择商家（如 `10003`）
3. 前端调用 `GET /ticket/log-pull/resolve-env-item?group_key=uat&vender_no=10003`
4. 后端遍历 `uat.items`，检查各子环境的 `vendorFilter` 是否包含 `"*"` 或 `"10003"`
5. 匹配结果：
   - **无匹配**：前端提示"该商家在当前环境下未匹配到任何子环境配置"
   - **单匹配**：前端显示绿色提示"已匹配：UAT / UAT2"
   - **多匹配**：前端展示单选列表让用户选择

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/ticket/log-pull/vendor-store-options?environment=` | 商家/门店联动选项（environments 返回 `[{key,label}]`；`environment` 传入时门店只返回该环境配置） |
| GET | `/ticket/log-pull/resolve-env-item?group_key=&vender_no=` | 解析环境分组+商家匹配的子环境列表 |
| GET | `/ticket/log-pull/store-configs?environment=` | 门店配置分页列表（支持环境过滤） |
| POST | `/ticket/log-pull/store-configs/import` | 导入门店配置（Form 需带 `environment`） |
| GET | `/ticket/log-pull/external-config` | 获取分组格式外部接口配置 |
| PUT | `/ticket/log-pull/external-config` | 保存分组格式外部接口配置 |

## 配置页面入口

**工单同步自动化** → **外部接口** Tab

同一页面的“日志拉取配置 → 拉日志默认值”可选择自动拉日志默认环境，保存为 `group_key:item_key`（例如 `PROD:PROD`）。自动化任务未单独指定环境时使用该默认值；未配置时后端会在提交前记录缺少环境并跳过任务。

该 Tab 提供可视化的分组/子环境/商家映射/凭证绑定配置，支持：
- 新增/删除环境分组
- 新增/删除子环境，配置 insertUrl、pageUrl、凭证绑定、origin
- 商家范围多选（`*` 全部商家或指定商家 venderNo）
- 设置默认子环境（商家未匹配时的兜底）
- 凭证绑定下拉从统一凭证管理的 `ticket_log_pull` 类型绑定中获取

## 门店大数据定时同步（2026-10-11 新增）

门店数据源从"纯手工 Excel 导入"扩展为"大数据平台（Unidata）定时同步为主、手工导入兜底"。

### 链路与文件

- 配置：`sys_config` 键 `ticket.logPull.storeSync`，`targets[]` 数组（name/sourceCode/environment/sql/columnMapping/maxRows/timeoutSeconds/engine/removeMissing/enabled），服务 `ticket_store_sync_config_service.py`（字段白名单 + 默认值归一，懒初始化空配置行）。
- 编排：`ticket_store_sync_service.py` —— 本地 SQL 只读预校验（复用 `unidata_sql_guard.ensure_single_readonly_statement`）→ `UnidataGatewayService.build_source_client`（统一凭证投影，连接 10s 快速失败）→ `execute_query` → 列映射转换 → 四元组 upsert（复用 `store_config_row_util` 的实体构建与去重键）→ 缺失行处理 → 摘要。
- 入口：定时任务 `module_task.scheduler_maintenance.sync_store_from_unidata`（async 任务，`targetName` 可选参数）；手动接口 `POST /ticket/log-pull/store-configs/sync-from-unidata`（权限 `ticket:logpull:config`）；前端门店配置弹窗「从大数据同步」按钮。
- 公共工具：`store_config_row_util.py` 承载行字段解析/实体构建/四元组键，Excel 导入（`ticket_log_pull_service.import_store_config_services*`）与同步共用，导入语义不变。

### 语义要点

- 合并键 = environment + vender_no + org_no + sap_org_no（与增量导入一致）；链路的 `environment` 是写入本系统的归属值——大数据平台没有环境概念，prod 数据源配 environment=prod，UAT 无大数据源时继续手工导入。
- 缺失行（本地有、大数据无）默认仅日志报告，`removeMissing=true` 才物理清理；默认关闭是防止大数据维表口径波动误删在用门店（org_no/sap_org_no 交叉歧义场景）。
- 同键重复行以后行为准；单行失败记 failedRows 继续；单链路失败隔离不影响其他链路；结果截断（>maxRows，上限 10000）告警继续但要求调大或分批。
- 任务执行器 `_execute_job_function` 对协程自动 `asyncio.run` 并先 `async_engine.dispose()` 重建连接池（2026-10-01 凭证刷新任务已验证的模式），同步任务注册为 async def + `AsyncSessionLocal`。

### 测试

`server/tests/test_ticket_store_sync_service.py` 10 例：列映射、键归一、无链路跳过、链路名不存在报错、upsert 计数与同键覆盖、缺失行默认不删/开启清理、跨环境隔离、失败隔离、配置校验、配置键常量。

### 用户文档

`web/public/docs/ticket_log_pull.md`「门店配置管理」小节（配置表+示例+触发方式+语义）、`web/public/docs/job_tasks.md`「门店大数据同步」、更新记录 `web/public/docs/updates/2026-10-11-store-sync-from-unidata.md`。

### 二轮增强（2026-10-11 同日）

- **自动分页**：`_fetch_rows` 把用户 SQL 包装为 `SELECT * FROM (sql) store_sync_page LIMIT n OFFSET m` 循环拉取（每批 maxRows ≤10000，20 批护栏），prod 全商家一库超万行不再截断；分页 SQL 仍过 `ensure_single_readonly_statement` 单条校验。
- **可视化配置**：`StoreSyncConfigDialog.vue`（门店配置弹窗「同步配置」按钮）→ 后端 `get_config_payload`/`save_config_payload`/`preview_query`（ticket_store_sync_config_service.py）+ 3 路由（GET/PUT store-sync-config、POST store-sync-config/preview，权限 ticket:logpull:config）；保存强校验（重名/唯一键映射/只读 SQL）；VO `TicketLogPullStoreSyncConfigSaveModel`/`TicketLogPullStoreSyncPreviewModel`。环境下拉只到分组级（读 external 分组 keys），数据源下拉读 `unidata.sources`；分组与商家划分仍以 SQL 表达，不引入第二份商家映射配置。
- **探查结论（生产实测）**：`dim_store.store_id`=org_no、`store_code`=sap_org_no、`store_name`=org_name 英文、`vender_id`=vender_no；`dmall_oop.store`（OOP 原始 120 字段表）同链但英文名在 lang_version JSON 内，推荐数仓维表；双行真身=同 store_id 在 stable/gray06 双库并存；本地 58974/58954/58944/58979/58994 商家（1568 条）UAT 大数据无源；kyuubi 可用、starrocks 未配置；dim_store_snap 按 dt 分区查询必须带分区过滤。
- **environment 配对语义**：与数据源环境同名对应（uat→UAT、prod→PROD），分组库差异在 SQL 表达。
- 测试增至 13 例（新增分页包装/分页拉取/配置保存校验）。

### 与 external 配置的关系（不合并）

`ticket.logPull.external`（接口路由+凭证，运行时消费）与 `ticket.logPull.storeSync`（同步源配置，批处理消费）语义与生命周期不同，保持独立；可视化配置页仅把 external 的分组列表作环境下拉参照，不写回不耦合。
