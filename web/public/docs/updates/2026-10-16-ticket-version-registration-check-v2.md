# 2026-10-16 工单版本登记对账优化（版本一致性检查与范围过滤）

## 功能增强

在 2026-10-15 版本登记对账基础上按需求优化四点：

### 1. 工单状态过滤默认关闭
- 原「排除工单状态」默认 `closed`（已关闭不检查），现改为**默认不过滤任何状态**（含已关闭工单都参与对账）。
- 仍可在配置中显式选择排除状态，显式配置后才过滤。

### 2. 版本号范围过滤
- 新增「最小版本号」（minVersion）与「最大版本号」（maxVersion）配置，闭区间（两端都含）。
- 如最小版本号填 `1.1.1.1`，则只检查版本号大于等于 `1.1.1.1` 的工单（例：商家A版本号大于 1.1.1.1 才检查）。
- 比较口径：点分段逐段数值比较，缺失段补 0（`1.1` 等于 `1.1.0.0`、`1.1.10` 大于 `1.1.9`），支持 `v` 前缀。

### 3. 字段名可配置 + 未配置日志提示
- 登记工单号字段名（crField）与表格发布版本字段名（versionField）均为可配置项，不再有隐含默认。
- 登记工单号字段名未配置：跳过执行并记 warning 日志。
- 发布版本字段名未配置：正常执行登记对比，跳过版本一致性检查，记 info 日志说明。

### 4. 版本一致性检查（新增）
- 配置了发布版本字段名后，对**已登记**的工单再核对其本地预计修复版本与表格发布版本是否一致。
- 一致性判断为版本号数值比较而非文本等于：`1.1.1.1` 与 `v1.1.1.1`、`1.1.1.1.0` 视为一致，与 `1.1.1.2` 不一致。
- 不一致工单单独进入「版本不一致清单」，与未登记清单一起渲染进消息，模板变量 `${mismatch_count}` `${mismatch_rows_text}`。
- 新增「不一致行模板」（mismatchRowTemplate）可自定义每行展示，`${registered_version}` 为表格发布版本。
- 表格发布版本为空的登记记录不参与一致性检查。
- 试运行/正式执行结果均新增 `mismatchCount`/`mismatchTickets` 字段，前端手动执行结果区同步展示两份清单。

## 涉及文件

- `server/modules/ticket/service/sync/ticket_version_registration_check_service.py`（登记索引含版本、一致性比较、范围过滤、字段日志）
- `server/modules/ticket/service/sync/ticket_sync_config_service.py`（配置段新增 4 项，excludedStatuses 默认空）
- `web/src/views/ticket/syncAutomation/`（配置卡片与手动执行展示）

## 说明文档

- 用户说明：`web/public/docs/ticket-sync-automation.md` 7.5 节
- 任务说明：`web/public/docs/job_tasks.md` 「工单版本登记对账」小节
