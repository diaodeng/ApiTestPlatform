-- 2026-11-03 轻量AI超时补偿（方案B）支撑索引
-- 用途：
--   idx_ai_task_execution_status_time   补偿扫描（status+error_code+create_time 时间窗过滤）
--   idx_ai_task_execution_type_ref_time 补偿幂等判定（同工单同任务查后继成功记录/重试来源计数）
-- 审计表数据持续增长，无索引时补偿任务每轮多次点查会退化为全表扫描。
--
-- 注意：使用普通 CREATE INDEX 语句，不做动态 SQL 幂等包装。
-- 原因：SET @var / PREPARE / EXECUTE 均为会话级，逐条执行或 OceanBase 环境下会报
-- 1243 Unknown prepared statement handle。若索引已存在会报"同名索引已存在"，无害，忽略即可。

-- 索引1：补偿扫描（时间窗过滤失败记录）
CREATE INDEX idx_ai_task_execution_status_time ON sys_ai_task_execution (status, error_code, create_time);

-- 索引2：补偿幂等判定（按工单号查后继成功记录、统计重试次数）
CREATE INDEX idx_ai_task_execution_type_ref_time ON sys_ai_task_execution (task_type, source_ref, create_time);

-- 执行后自检（应各返回1行）：
-- SHOW INDEX FROM sys_ai_task_execution WHERE Key_name = 'idx_ai_task_execution_status_time';
-- SHOW INDEX FROM sys_ai_task_execution WHERE Key_name = 'idx_ai_task_execution_type_ref_time';
