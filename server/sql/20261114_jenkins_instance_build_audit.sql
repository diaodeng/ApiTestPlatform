-- Jenkins 实例与操作审计表（2026-11-14）
--
-- 设计说明：
-- - jenkins_instance：Jenkins 实例配置（地址 + 统一凭证绑定引用）。
--   认证信息不落本表，credential_binding_id 引用 auth_credential_binding
--   （business_type=jenkins、projection_type=basic_auth），凭证加密/轮换/审计复用统一凭证管理。
-- - jenkins_build_audit：触发/停止构建的操作审计。后端使用共享 Jenkins 服务账号调用 API，
--   Jenkins 侧无法区分平台内真实操作人，敏感动作必须在平台内落审计。
--
-- 注意：新表依赖 SQLAlchemy create_all 自动创建，本脚本仅用于手动初始化的环境；
-- 首次部署需手动执行一次（幂等，IF NOT EXISTS）。

CREATE TABLE IF NOT EXISTS `jenkins_instance` (
    `instance_id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '实例主键',
    `instance_name` VARCHAR(128) NOT NULL COMMENT '实例名称',
    `base_url` VARCHAR(500) NOT NULL COMMENT 'Jenkins基础地址（含上下文路径，结尾不带斜杠）',
    `credential_binding_id` BIGINT DEFAULT NULL COMMENT '统一凭证绑定ID（business_type=jenkins，basic_auth投影）',
    `enabled` TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
    `create_by` VARCHAR(64) DEFAULT '' COMMENT '创建者',
    `create_time` DATETIME DEFAULT NULL COMMENT '创建时间',
    `update_by` VARCHAR(64) DEFAULT '' COMMENT '更新者',
    `update_time` DATETIME DEFAULT NULL COMMENT '更新时间',
    `remark` VARCHAR(500) DEFAULT NULL COMMENT '备注',
    `del_flag` CHAR(1) DEFAULT '0' COMMENT '删除标志',
    PRIMARY KEY (`instance_id`),
    KEY `idx_jenkins_instance_name` (`instance_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8_general_ci COMMENT='Jenkins实例配置';

CREATE TABLE IF NOT EXISTS `jenkins_build_audit` (
    `audit_id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '审计主键',
    `instance_id` BIGINT NOT NULL COMMENT 'Jenkins实例主键',
    `job_name` VARCHAR(256) NOT NULL COMMENT 'Job名称（顶层路径段）',
    `build_number` BIGINT DEFAULT NULL COMMENT '构建号；触发时尚未入队关联到构建时为空',
    `action` VARCHAR(32) NOT NULL COMMENT '动作：trigger=触发构建/stop=停止构建',
    `status` VARCHAR(32) NOT NULL COMMENT '执行状态：success/fail',
    `operator` VARCHAR(64) NOT NULL COMMENT '操作人账号',
    `message` TEXT DEFAULT NULL COMMENT '结果说明（失败原因/队列项ID等）',
    `create_time` DATETIME DEFAULT NULL COMMENT '操作时间',
    PRIMARY KEY (`audit_id`),
    KEY `idx_jenkins_audit_instance` (`instance_id`),
    KEY `idx_jenkins_audit_time` (`create_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8_general_ci COMMENT='Jenkins构建操作审计';
