-- 工单 AI 分析任务层级字段（阶段三：多子任务并行拆分）。
-- parent_task_id：主任务（调度壳）ID；子任务/汇总任务指向主任务；主任务与传统单任务为 NULL。
-- slice_no：子任务在拆分计划中的序号（从 1 开始）；汇总任务为 0；主任务与传统单任务为 NULL。
-- 两列均为可选，NULL 即传统单任务链路，历史数据零影响、零回归。
ALTER TABLE ticket_ai_analysis_task
    ADD COLUMN parent_task_id BIGINT NULL DEFAULT NULL COMMENT '主任务ID（阶段三拆分子任务/汇总任务指向主任务，NULL为传统单任务）',
    ADD COLUMN slice_no INT NULL DEFAULT NULL COMMENT '拆分序号（子任务从1开始，汇总任务为0，主任务/单任务为NULL）';

-- 子任务按主任务聚合查询是最高频新链路（聚合状态判断/取消级联/重试定位）
CREATE INDEX idx_ticket_ai_task_parent ON ticket_ai_analysis_task (parent_task_id, slice_no);
