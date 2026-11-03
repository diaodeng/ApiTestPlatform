-- 2026-11-03 轻量AI超时补偿（方案B）支撑索引
-- 用途：
--   idx_ai_task_execution_status_time   补偿扫描（status+error_code+create_time 时间窗过滤）
--   idx_ai_task_execution_type_ref_time 补偿幂等判定（同工单同任务查后继成功记录/重试来源计数）
-- 审计表数据持续增长，无索引时补偿任务每轮多次点查会退化为全表扫描。
-- 幂等性：重复执行无副作用（仅当索引不存在时创建）。

SET @exists_status := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sys_ai_task_execution'
    AND INDEX_NAME = 'idx_ai_task_execution_status_time'
);
SET @sql_status := IF(
  @exists_status = 0,
  'CREATE INDEX idx_ai_task_execution_status_time ON sys_ai_task_execution (status, error_code, create_time)',
  'SELECT ''idx_ai_task_execution_status_time already exists'''
);
PREPARE stmt FROM @sql_status;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @exists_ref := (
  SELECT COUNT(*) FROM information_schema.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'sys_ai_task_execution'
    AND INDEX_NAME = 'idx_ai_task_execution_type_ref_time'
);
SET @sql_ref := IF(
  @exists_ref = 0,
  'CREATE INDEX idx_ai_task_execution_type_ref_time ON sys_ai_task_execution (task_type, source_ref, create_time)',
  'SELECT ''idx_ai_task_execution_type_ref_time already exists'''
);
PREPARE stmt FROM @sql_ref;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
