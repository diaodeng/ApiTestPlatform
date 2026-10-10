# 2026-10-05 工单人员解析显示名与邮箱补齐幂等修复

## 背景

生产环境（.env.prod）发现同一人员在不同工单上显示名不一致：多维表格拉取的工单 INC00002081089 当前处理人显示 `panda`（登录名），而 INC00002076832 显示 `熊杰`（昵称）。两者实际都解析到本地用户 `user_id=4`（登录名 panda / 昵称 熊杰 / 邮箱 jie.xiong@dmall.com），身份没有错，仅显示口径漂移。

### 根因

1. **显示名取值**：人员解析（`resolve_external_person_by_mapping_or_email` 等）命中本地用户后返回 `user_name or nick_name`，登录名优先导致邮箱匹配路径下显示 `panda`；无邮箱路径返回外部源文本"熊杰"。
2. **邮箱补齐幂等过宽**：`TicketExternalBitableEmailService.enrich_person_emails` 原条件为"同 recordId 已成功过即跳过"。多维表格主动拉取只映射姓名字段（生产 `bitablePull.fieldMappings` 无邮箱目标），邮箱全靠该服务补齐：
   - 首次拉取（如 INC00002081089）：补齐邮箱 → 邮箱匹配命中 → 显示 panda；
   - 重复拉取（如 INC00002076832，revision=4）：跳过补齐 → 无邮箱 → 仅返回源文本 → 显示熊杰、ID 继承旧值。

### 隐藏问题（本次一并修复）

重复拉取期间多维表格中人员变更时，原逻辑下姓名会更新为新人员（snapshotHash 变化触发入库），但邮箱因幂等跳过永远补不到 → 处理人 ID 仍是旧人，出现 **"ID 是旧人、显示名是新人"** 的错位，催办/群推送 @/AI 归属按 ID 找人全部算到旧人头上。

## 变更内容

### 1. 人员显示名统一昵称优先

`server/modules/ticket/service/sync/ticket_sync_field_mapping_service.py` 三个解析函数共 9 处返回点改为 `nick_name or user_name or 兜底`：

- `resolve_assignee_by_external_value`（4 处）
- `resolve_external_person_by_mapping_or_email`（3 处）
- `resolve_remote_assignee_by_email_or_name`（2 处）

### 2. 邮箱补齐幂等条件升级

`server/modules/ticket/service/sync/ticket_external_bitable_email_service.py`：

- 跳过条件从"同 recordId 已成功"升级为"同 recordId 且人员未变化"；
- 新增 `detect_person_change`：对比本次载荷（raw_payload 双键风格 + extra_data.external_field_mapping）与存量工单映射快照的报告人/当前处理人/内部负责人**姓名**；姓名一致时，若本次载荷显式携带**邮箱**再比邮箱（多维拉取无邮箱信号自然只比姓名）；本次载荷无该人员信号时跳过该键判断，避免误触发重查；
- 新增 `reuse_existing_emails`：判定跳过时把存量已补齐邮箱回填到本次载荷的 `external_field_mapping`，保证重复拉取的 `detect_fields` 邮箱匹配与首次入库同一口径（修复 INC00002076832 型漂移）；
- 人员变化时重新查询多维表格补齐新邮箱 → 新邮箱命中本地用户 → ID 与显示名一起正确切换（修复人员变更错位）。

## 验证

- `uv run ruff check`：改动文件零新增问题（总量与基线一致）；
- `uv run pytest tests/test_ticket_sync_mapping_boundary.py`：60 通过（含 3 个新增用例：跳过并回填存量邮箱、人员变化重新执行、存量无姓名快照重新执行；及 `detect_person_change` 三种对比场景）。

## 遗留

- 存量已落库的 `panda` 显示名不回刷，可按需用 SQL 或重新拉取修正；
- 生产 `assigneeMappings` 为空，人员 ID 识别完全依赖邮箱补齐链路，如遇无邮箱记录建议补映射。
