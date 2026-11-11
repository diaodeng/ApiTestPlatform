-- 后端日志探查拉取记录表（2026-11-11）
--
-- 设计说明：
-- 页面手动拉取（registerContent=true）成功/部分成功后，服务端落一条记录，
-- 保存拉取参数与产物资源引用（Agent evidlog_ 前缀受控资源 resourceId+sha256），
-- 供「历史拉取」页签直接回看产物正文（走既有 content 接口分页回读）与按原参数重拉。
--
-- 记录只存引用不存内容：产物本体在执行 Agent 本机受控目录（默认 24h，
-- artifactRetentionHours 可配置），过期后记录保留但查看按钮置灰、可一键重拉。
-- AI 取证链路（evidenceDir 落盘）不写本表——产物直接进任务工作区，已有任务记录。
--
-- locate 无产物不记录。credential 等敏感数据不在本表（探查凭证只在内存传递）。
--
-- 注意：新表依赖 SQLAlchemy create_all 自动创建，本脚本仅用于手动初始化的环境；
-- 首次部署需手动执行一次（幂等，IF NOT EXISTS）。

CREATE TABLE IF NOT EXISTS `ticket_backend_log_probe_record` (
    `id` BIGINT NOT NULL COMMENT '记录ID（雪花）',
    `ticket_id` BIGINT DEFAULT NULL COMMENT '工单ID（工单tab发起时记录；独立页为空）',
    `agent_code` VARCHAR(64) NOT NULL COMMENT '执行Agent编码（查看须Agent在线且资源未过期）',
    `environment` VARCHAR(50) DEFAULT NULL COMMENT '拉取时环境标识',
    `query_text` VARCHAR(512) DEFAULT NULL COMMENT '查询内容（tid或关键字，原样）',
    `query_mode` VARCHAR(20) NOT NULL DEFAULT 'tid' COMMENT '查询模式（tid/keyword）',
    `apps` VARCHAR(1024) DEFAULT NULL COMMENT '应用编码列表（逗号分隔；空=默认候选）',
    `use_all_apps` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否探测全部注册应用',
    `files` VARCHAR(2048) DEFAULT NULL COMMENT '圈定文件名列表（逗号分隔；空=默认集合）',
    `context_lines` INT NOT NULL DEFAULT 0 COMMENT '命中行前后上下文行数',
    `include_large` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否追加扫描大文件分片',
    `max_lines` INT DEFAULT NULL COMMENT '每应用拉取行数上限',
    `caps_override` JSON DEFAULT NULL COMMENT '执行参数覆盖（请求级caps，弹窗参数快照）',
    `pods_result` JSON DEFAULT NULL COMMENT 'fetch结果pods行摘要（app/lines/bytes/contentFile/resourceId/sha256/expires/endReason）',
    `total_lines` INT NOT NULL DEFAULT 0 COMMENT '总拉取行数',
    `total_bytes` BIGINT NOT NULL DEFAULT 0 COMMENT '总字节数',
    `truncated` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '产物是否因字节上限截断',
    `resource_expires_at` DATETIME DEFAULT NULL COMMENT '产物最早过期时间（登记时间+TTL）',
    `status` VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '记录状态（success/partial/failed）',
    `message` VARCHAR(512) DEFAULT NULL COMMENT '结果说明（失败原因或部分成功提示）',
    `create_by` VARCHAR(64) DEFAULT NULL COMMENT '操作人',
    `create_time` DATETIME NOT NULL COMMENT '创建时间',
    PRIMARY KEY (`id`),
    KEY `idx_backend_log_probe_record_created` (`create_time`),
    KEY `idx_backend_log_probe_record_ticket` (`ticket_id`),
    KEY `idx_backend_log_probe_record_agent` (`agent_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='后端日志探查拉取记录表';
