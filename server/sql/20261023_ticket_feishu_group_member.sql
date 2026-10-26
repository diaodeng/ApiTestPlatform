-- 工单飞书群成员本地缓存表（2026-10-23）
--
-- 设计说明：
-- 定时任务从飞书 im/v1/chats/{chat_id}/members 拉取配置群（groupMemberSync.chatIds，
-- 支持手动指定多个群）的成员姓名+open_id，逐个调 contact/v3/users/{open_id} 补齐邮箱，
-- 按群全量覆盖落库。用途：工单手动发消息输入框 @ 人的本地联系人查询
--（姓名/拼音全拼/拼音首字母/邮箱四种模糊匹配），以及需要 open_id 的链路直接查本地。
--
-- 拼音列（name_pinyin_full/name_pinyin_initial）由服务端在同步写入时用 pypinyin 计算，
-- 查询侧只做 LIKE。sys_user_id 为按邮箱匹配 sys_user 的软关联，匹配不上留空，不自动建账号。
--
-- 注意：新表依赖 SQLAlchemy create_all 自动创建，本脚本仅用于手动初始化的环境；
-- 首次部署需手动执行一次（幂等，IF NOT EXISTS）。

CREATE TABLE IF NOT EXISTS `ticket_feishu_group_member` (
    `id` BIGINT NOT NULL COMMENT '成员ID',
    `chat_id` VARCHAR(64) NOT NULL COMMENT '飞书群chat_id',
    `open_id` VARCHAR(64) NOT NULL COMMENT '飞书成员open_id',
    `name` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '飞书成员姓名',
    `email` VARCHAR(128) NOT NULL DEFAULT '' COMMENT '飞书成员邮箱（详情接口补齐）',
    `name_pinyin_full` VARCHAR(256) NOT NULL DEFAULT '' COMMENT '姓名拼音全拼（小写无分隔，如 xiongjie）',
    `name_pinyin_initial` VARCHAR(64) NOT NULL DEFAULT '' COMMENT '姓名拼音首字母（小写，如 xj）',
    `member_id_type` VARCHAR(20) NOT NULL DEFAULT 'open_id' COMMENT '成员ID类型（open_id/user_id/union_id）',
    `sys_user_id` BIGINT DEFAULT NULL COMMENT '软关联的本系统用户ID（按邮箱匹配 sys_user，匹配不上为空）',
    `sync_time` DATETIME NOT NULL COMMENT '最近同步时间',
    `create_time` DATETIME NOT NULL COMMENT '写入时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_ticket_feishu_group_member_chat_open_id` (`chat_id`, `open_id`),
    KEY `idx_ticket_feishu_group_member_chat` (`chat_id`),
    KEY `idx_ticket_feishu_group_member_name` (`name`),
    KEY `idx_ticket_feishu_group_member_email` (`email`),
    KEY `idx_ticket_feishu_group_member_pinyin_full` (`name_pinyin_full`),
    KEY `idx_ticket_feishu_group_member_pinyin_initial` (`name_pinyin_initial`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='工单飞书群成员本地缓存表';
