-- 内网工具箱站点与书签表（2026-11-15）
--
-- 设计说明（详见 wiki/features/intranet-toolbox.md）：
-- - intranet_site：内网站点配置（App 内网工具箱托管入口）。
--   认证信息不落本表，binding_id 引用 auth_credential_binding
--   （business_type=intranet_site、projection_type=basic_auth），凭证加密/轮换/审计复用统一凭证管理。
-- - intranet_bookmark：个人书签快捷入口，与站点分离（可指向站点子页面或任意内网 URL）。
--
-- 注意：新表依赖 SQLAlchemy create_all 自动创建，本脚本仅用于手动初始化的环境；
-- 首次部署需手动执行一次（幂等，IF NOT EXISTS）。

CREATE TABLE IF NOT EXISTS `intranet_site` (
    `site_id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '站点主键',
    `site_name` VARCHAR(128) NOT NULL COMMENT '站点名称',
    `site_url` VARCHAR(500) NOT NULL COMMENT '站点入口地址',
    `adapter` VARCHAR(32) NOT NULL DEFAULT 'none' COMMENT '登录适配器：pve/dockge/nginxui/generic/none',
    `auto_login` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否启用自动登录（需要凭证）',
    `binding_id` BIGINT DEFAULT NULL COMMENT '凭证绑定ID（auth_credential_binding，business_type=intranet_site）',
    `owner_scope` VARCHAR(16) NOT NULL DEFAULT 'personal' COMMENT '归属范围：personal/shared',
    `owner_user_id` BIGINT NOT NULL COMMENT '归属用户ID（personal站点为创建者）',
    `ssl_ignore` TINYINT(1) NOT NULL DEFAULT 0 COMMENT '是否忽略SSL证书错误（默认关闭）',
    `ssl_ignore_confirmed_at` DATETIME DEFAULT NULL COMMENT '用户确认红字警告时间（审计留痕）',
    `enabled` TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
    `sort` INT NOT NULL DEFAULT 0 COMMENT '排序值（越小越靠前）',
    `remark` VARCHAR(500) DEFAULT NULL COMMENT '备注',
    `create_by` VARCHAR(64) DEFAULT '' COMMENT '创建者',
    `create_time` DATETIME DEFAULT NULL COMMENT '创建时间',
    `update_by` VARCHAR(64) DEFAULT '' COMMENT '更新者',
    `update_time` DATETIME DEFAULT NULL COMMENT '更新时间',
    `del_flag` CHAR(1) DEFAULT '0' COMMENT '删除标志',
    PRIMARY KEY (`site_id`),
    KEY `idx_intranet_site_owner` (`owner_user_id`),
    KEY `idx_intranet_site_binding` (`binding_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8_general_ci COMMENT='内网工具箱站点配置';

CREATE TABLE IF NOT EXISTS `intranet_bookmark` (
    `bookmark_id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '书签主键',
    `user_id` BIGINT NOT NULL COMMENT '所属用户ID（书签是个人数据）',
    `site_id` BIGINT DEFAULT NULL COMMENT '关联站点ID（可空=纯外链书签）',
    `title` VARCHAR(128) NOT NULL COMMENT '书签标题',
    `url` VARCHAR(1000) NOT NULL COMMENT '完整地址',
    `sort` INT NOT NULL DEFAULT 0 COMMENT '排序值（越小越靠前）',
    `create_by` VARCHAR(64) DEFAULT '' COMMENT '创建者',
    `create_time` DATETIME DEFAULT NULL COMMENT '创建时间',
    `update_time` DATETIME DEFAULT NULL COMMENT '更新时间',
    `del_flag` CHAR(1) DEFAULT '0' COMMENT '删除标志',
    PRIMARY KEY (`bookmark_id`),
    KEY `idx_intranet_bookmark_user` (`user_id`),
    KEY `idx_intranet_bookmark_site` (`site_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8_general_ci COMMENT='内网工具箱个人书签';
