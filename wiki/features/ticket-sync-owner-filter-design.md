# 工单多渠道同步归属过滤设计（bitable 对称让位护栏）

> 创建：2026-12-01。关联文档：`ticket-snow-pull-design.md`（SN 拉取）、`ticket-snow-pull-design.md` 中冲突策略章节。

## 1. 背景与问题

平台工单同步渠道演进：早期全部从飞书多维表格拉取（bitable_pull，表内数据混有 SN 与 SG 两个上游来源），随后 SN 直连拉取（snow_pull）上线，后续还会有 SG 直连拉取。

SN 侧上线时已带"让位"护栏：`resolve_service_now_conflict` 遇到存量单归属 bitable_pull 且策略为 skip 时跳过（原因码 `snow_conflict_bitable_owner`）。但 **bitable 侧没有对称护栏**——`should_skip_bitable_pull_record` 只做快照哈希去重，SN 直连维护的单仍会被 bitable 拉取继续覆盖，造成：

1. bitable 侧无效拉取量（SN 单本不该它管）；
2. 覆盖 SN 直连写入的细粒度状态（对账服务为此专门做了 legacy 终态防打粗）；
3. 来源口径混乱，影响对账与场景判定。

SG-only 工单（SN 中不存在）仍需从多维表格同步，因此 bitable 渠道不能直接关停，需要按归属过滤。

## 2. 设计原则

- **渠道归属不落在 `ticket.source` 列**（该列语义是 external_sync/manual/excel），继续使用 `extra_data.external_sync.sync_state.sync_scene` 场景标记 + `sourceSystem` 推断口径。
- **对称护栏**：任何一条拉取链路遇到"存量单归属其他链路"时按冲突策略让位；判定逻辑收敛到共享服务，各拉取服务不各自维护一份。
- **单号前缀兜底**：历史工单可能既无 `sync_scene` 也无可推断的 `sourceSystem`，用上游平台标准号段（SN 的 INC/SCTASK）直接拦截，判定与业务数据解耦（号段是 SN 产品标准，非业务映射）。

## 3. 共享归属判定服务

`server/modules/ticket/service/sync/ticket_sync_owner_service.py`（class `TicketSyncOwnerService`）：

| 方法 | 职责 |
| --- | --- |
| `resolve_ticket_sync_scene(ticket)` | 读 `sync_state.sync_scene`；无 scene 时按 `sourceSystem` 推断（`feishu_bitable_pull`→`bitable_pull`、`snow_pull`→`snow_pull`），推断映射收敛在 `SOURCE_SYSTEM_SCENE_MAP`；两者都无返回空串（无归属，不拦截） |
| `resolve_scene_owner_conflict(ticket, *, owner_scene, conflict_policy, skip_reason)` | 策略 skip 且存量单归属 == owner_scene 时返回 `(True, skip_reason)`，否则放行 |
| `matches_number_prefix(ticket_no, prefixes)` | 单号 strip+upper 后前缀匹配（大小写不敏感）；单号或清单为空不拦截 |

SN 拉取侧 `resolve_service_now_conflict` 方法签名与调用点不变，内部改为委托共享服务（`owner_scene="bitable_pull"`，原因码 `snow_conflict_bitable_owner`），原内联 scene 推断逻辑删除。

## 4. bitable 拉取侧两层过滤

`ticket_bitable_pull_service.py` 新增 `resolve_bitable_pull_conflict`，在 run 循环快照去重之后调用（与 SN 侧检查位置对称）：

1. **前缀层**：拉取记录的 `ticketNo` 命中配置的 SN 号段 → skip，原因码 `bitable_conflict_snow_prefix`。拦截存量单尚无归属标记的历史 SN 单（不需要查库存单即可判定）。
2. **归属层**：存量单归属 scene == snow_pull → skip，原因码 `bitable_conflict_snow_owner`。防止 bitable 拉取覆盖 SN 直连写入的状态。

行为约束：

- **策略 overwrite 时两层全部放行**（以 bitable 数据为准的逃生门），与 SN 侧口径一致。
- **冲突检查不受 forceSync 豁免**（与 SN 侧一致：forceSync 只豁免快照去重）。
- 跳过计入 `summary["skippedCount"]` 与 `summary["skipReasons"]` 聚合（现有机制复用，零新结构）。

## 5. 配置项（bitablePull）

| 键 | 默认值 | 归一化 |
| --- | --- | --- |
| `conflictPolicy` | `skip` | 只允许 skip/overwrite，非法回退 skip（与 snowPull 同口径） |
| `skipNumberPrefixes` | `["INC", "SCTASK"]` | 列表内去空白、统一大写、剔除空项；非列表输入视为未配置（前缀层关闭） |

默认值即开即用：SN 号段是 ServiceNow 全平台标准编号（非业务映射，可入 git）；SG 号段接入时补充到清单即可。

## 6. SG 直连接入扩展点

SG 拉取服务落地时复用同一套设施：

1. `resolve_ticket_sync_scene` 的 `SOURCE_SYSTEM_SCENE_MAP` 增加 SG 来源推断；
2. SG 拉取侧按 `resolve_scene_owner_conflict` 加对 bitable（以及 SN 单号不冲突校验）的让位；
3. bitable 侧对称加 SG 归属层（owner_scene=sg_pull，原因码 `bitable_conflict_sg_owner`）与前缀清单补 SG 号段；
4. 最终 bitable 渠道收敛为"直连未覆盖的存量/兜底"。

## 7. 遗留与后续统一

- 评论同步的 `_is_snow_owned_ticket`（`ticket_service_now_pull_service.py`）仍独立用 `sourceSystem == snow_pull` 判断，本次不动；后续可统一到 `resolve_ticket_sync_scene`（其判定比 scene 读取更严格，统一时需评估评论门控口径）。
- 不做"多维表格加来源列 + filterFormula 过滤"（方案 B）与"numberIN 动态反查"（方案 C）：前者依赖表格结构与写入方改造，后者每次拉取多一次 SN 批量查询且有窗口期误判。

## 8. 验证

- `server/tests/test_ticket_sync_owner_filter.py`：scene 读取/推断/无标记、前缀匹配（大小写/空值）、bitable 冲突矩阵（前缀命中/owner 命中/SG 放行/overwrite 全放行/空清单）、配置归一化。
- `server/tests/test_ticket_service_now_pull.py`：SN 侧冲突测试回归（委托共享服务后语义不变）。
- 部署：服务端重启 + Web 重建 dist。
