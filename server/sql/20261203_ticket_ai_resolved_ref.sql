-- AI 分析任务表补 ref 解析事实三列（2026-12-03 一期回传）
-- 背景：映射分支留空时 Agent 按版本号智能匹配分支/tag（方案A），但实际解析结果
-- 只留在 Agent 本地工作区，任务表 branch_name 存的仍是映射原始值（留空即空），
-- 任务历史无法展示本次真正使用的分支/tag。本迁移加三列承接 Agent 回传的解析事实。

ALTER TABLE ticket_ai_analysis_task
    ADD COLUMN resolved_branch_name VARCHAR(200) NULL DEFAULT NULL COMMENT '实际使用的分支或tag（tag:名称）' AFTER branch_name,
    ADD COLUMN resolved_ref_type VARCHAR(20) NULL DEFAULT NULL COMMENT '实际ref类型：branch/tag' AFTER resolved_branch_name,
    ADD COLUMN resolved_ref_source VARCHAR(40) NULL DEFAULT NULL COMMENT '实际ref来源：explicit/version_branch/version_tag/default' AFTER resolved_ref_type;

-- 存量任务不做回填：解析事实发生在 Agent 执行现场，历史任务无此数据，保持 NULL
-- 由前端按"未记录"展示。新任务由 Agent 回传链路写入。
