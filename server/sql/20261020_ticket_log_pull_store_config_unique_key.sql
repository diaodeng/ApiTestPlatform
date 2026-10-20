-- 20261020 门店配置表新增四元组唯一索引
-- 背景：2026-10-20 生产导入事故——Excel 表头带 BOM 导致 vender_no 列静默丢弃，
-- 空键校验 not any(match_key) 因 environment 恒非空而失效，176 条 vender_no='' 的
-- 残缺行混入 PROD 且与 vender_no='7' 的存量门店并存。判重此前只靠应用内存 map，
-- 数据库层无唯一约束，无法兜底。
-- 唯一键口径与应用层去重键一致：environment + vender_no + org_no + sap_org_no。
-- 执行前必须确认无四元组重复（含本次事故脏数据，脏数据清理见更新记录），
-- 已核实 2026-10-20 清理后全表四元组重复组为 0。
-- 注意：org_no/sap_org_no 列可空，MySQL 唯一索引对 NULL 不去重（多条 NULL 可并存），
-- 空键拦截由应用层 not all(match_key) 校验负责（导入与大数据同步均已加固），索引只兜底非空重复。

ALTER TABLE ticket_log_pull_store_config
    ADD UNIQUE INDEX uk_ticket_log_pull_store_config_match_key (environment, vender_no, org_no, sap_org_no);
