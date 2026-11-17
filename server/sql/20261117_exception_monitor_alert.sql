-- 服务端异常监控与告警（2026-11-17）
--
-- 功能组成：
-- 1. exception_event 异常事件聚合表：采集点（全局异常 handler / Celery 任务失败分支）
--    按指纹（error_type+module+归一化消息哈希）upsert 聚合，同一类错误一行记录，
--    存最近样例消息/堆栈、累计发生次数、首次/最近发生时间、告警留痕字段。
-- 2. celery_periodic_task 登记 60 秒扫描任务 scan_exception_alerts：按 sys_config
--    `system.exceptionAlert` 配置（总开关默认关闭/黑白名单/去重窗口/告警时段/渠道/
--    电话加急）判定后发送告警。
--
-- 注意：
-- - exception_event 依赖 SQLAlchemy create_all 自动创建（get_db.py 已显式注册模型），
--   本脚本的 CREATE TABLE 仅用于手动初始化的环境（幂等，IF NOT EXISTS）；
-- - 扫描任务不执行本 SQL 也可在「任务调度」页面手动创建，任务键
--   module_task.scheduler_maintenance.scan_exception_alerts，间隔 60 秒；
-- - 告警默认关闭，开启方式见 web/public/docs/exception-alert.md。

CREATE TABLE IF NOT EXISTS `exception_event` (
    `id` BIGINT NOT NULL COMMENT '事件ID（雪花）',
    `fingerprint` VARCHAR(64) NOT NULL COMMENT '异常指纹（error_type+module+归一化消息哈希）',
    `error_type` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '异常类型名',
    `module` VARCHAR(200) NOT NULL DEFAULT '' COMMENT '来源模块（api/celery任务键/capture点名）',
    `normalized_message` VARCHAR(500) NOT NULL DEFAULT '' COMMENT '归一化后的异常消息（指纹口径）',
    `sample_message` TEXT COMMENT '最近一次原始异常消息样例（截断）',
    `sample_stack` TEXT COMMENT '最近一次堆栈样例（截断）',
    `first_trace_id` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '首次发生时的链路追踪ID',
    `last_trace_id` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '最近发生时的链路追踪ID',
    `occur_count` BIGINT NOT NULL DEFAULT 0 COMMENT '累计发生次数',
    `alert_count` BIGINT NOT NULL DEFAULT 0 COMMENT '累计告警次数',
    `first_seen_at` DATETIME NOT NULL COMMENT '首次发生时间',
    `last_seen_at` DATETIME NOT NULL COMMENT '最近发生时间',
    `last_alert_at` DATETIME DEFAULT NULL COMMENT '最近告警发送时间',
    `resolved_at` DATETIME DEFAULT NULL COMMENT '标记解决时间（复发时清空）',
    `create_time` DATETIME NOT NULL COMMENT '创建时间',
    `update_time` DATETIME NOT NULL COMMENT '更新时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_exception_event_fingerprint` (`fingerprint`),
    KEY `idx_exception_event_last_seen` (`last_seen_at`),
    KEY `idx_exception_event_error_type` (`error_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='服务端异常事件聚合表';

-- 登记异常告警扫描任务（幂等：已存在则跳过）
INSERT INTO celery_periodic_task (
    owner_type, task_name, task_key, queue_name, execution_mode,
    schedule_type, interval_every, interval_period,
    task_args_json, task_kwargs_json,
    enabled, allow_concurrent, lock_ttl_seconds, timezone,
    create_by, create_time, update_by, update_time, remark
) SELECT
    'sys', '服务端异常告警扫描', 'module_task.scheduler_maintenance.scan_exception_alerts', 'celery', 'thread',
    'interval', 60, 'seconds',
    '[]', '{}',
    1, 0, 120, 'Asia/Shanghai',
    'system', NOW(), 'system', NOW(), '扫描异常事件表按配置发送告警：黑白名单/去重窗口/告警时段/电话加急'
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM celery_periodic_task
    WHERE task_key = 'module_task.scheduler_maintenance.scan_exception_alerts'
);
