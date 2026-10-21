# 2026-10-20 门店配置导入 BOM 表头缺陷修复与唯一键加固

## 变更主题

修复门店配置 Excel 导入因表头带 UTF-8 BOM 导致 `vender_no` 列静默丢失、残缺数据落库的生产事故；空键校验由 `any` 修正为 `all`；数据库层新增四元组唯一索引兜底；清理生产环境 176 条脏数据。

## 事故根因

- 用户导入的 Excel 首列表头为 `\ufeffvender_no`（带 UTF-8 BOM，Excel 中肉眼不可见）。`cell_text()` 仅做 `strip()`，而 BOM 不是空白字符去不掉，导致表头匹配不上别名表，**整个 `vender_no` 列被静默丢弃**，176 行全部解析成 `vender_no=''`，失败列表为空、summary 照报"新增 176 条"。
- 空键校验 `if not any(match_key)` 中 match_key 四元组首项为 environment，导入入口已强制环境必填，`any()` 恒为真，**校验形同虚设**，残缺行全部放行。
- 判重只靠应用内存 map，表无唯一约束，同环境出现 `vender_no=''` 脏行与 `vender_no='7'` 存量门店并存。

## 变更内容

### 后端

- `store_config_row_util.cell_text()`：统一 `lstrip("\ufeff")` 清洗 BOM，表头识别与单元格取值同时受益（`store_config_row_util.py`）。
- 空键校验改为 `not all(match_key)`：环境/商户编号/机构编号/SAP机构编号任一为空即整行失败，Excel 导入（`ticket_log_pull_service.py` 同步+异步两处）与大数据同步（`ticket_store_sync_service.py`）三处统一。
- `TicketLogPullStoreConfig` 实体新增 `UniqueConstraint(environment, vender_no, org_no, sap_org_no)`（`ticket_log_pull_do.py`）。

### 数据库

- 迁移脚本：`server/sql/20261020_ticket_log_pull_store_config_unique_key.sql`，新增唯一索引 `uk_ticket_log_pull_store_config_match_key`，**需手动执行**。执行前已核实四元组重复组为 0（清理脏数据后）。
- 注意：`org_no`/`sap_org_no` 列可空，MySQL 唯一索引对 NULL 不去重，空键由应用层 `not all` 校验拦截，索引只兜底非空重复。

### 数据修复（生产）

- 删除 `ticket_log_pull_store_config` 中 2026-10-20 15:16:37 事故导入的 176 条 `vender_no=''` 脏数据（全部 PROD 环境），删除前后行数已核对（PROD 8378→8202）。

### 测试

- `test_ticket_log_pull_store_config_environment.py` 新增 3 用例：BOM 清洗单元测试、BOM 表头导入不丢列、残缺键整行失败。相关 30 用例回归全过。

## 部署注意事项

1. 执行 `server/sql/20261020_ticket_log_pull_store_config_unique_key.sql`（已在生产清理脏数据后可直接执行）。
2. 后端重启生效；前端无改动。
