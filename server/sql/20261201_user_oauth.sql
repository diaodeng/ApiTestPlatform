-- 三方登录（企业微信扫码）一期：用户三方身份绑定表 + 系统配置种子
-- 设计文档：wiki/features/oauth-wecom-login-design.md
-- 【本脚本通常无需手动执行】：
--   1) sys_user_auth 表：后端启动时 create_all 自动建表（见 config/get_db.py 的 init_create_table）；
--   2) sys.login.oauth 配置键：启动时 OAuthLoginService.ensure_param_config_rows 自动补齐（幂等，按 config_key 判重）。
-- 本脚本仅保留供运维参考或需要显式初始化的场景。

-- ----------------------------
-- 1、用户三方登录绑定表（一行一个三方身份绑定，auth_type+open_id 唯一）
-- ----------------------------
create table sys_user_auth (
  id          bigint       not null auto_increment      comment '绑定ID',
  user_id     bigint       not null                     comment '关联的sys_user用户ID',
  auth_type   varchar(20)  not null                     comment '三方渠道类型（wecom=企业微信，后续扩展）',
  open_id     varchar(64)  not null                     comment '三方身份标识（企业微信为userid）',
  union_id    varchar(64)  default ''                   comment '三方union_id（预留，企业微信扫码登录暂无）',
  nick_name   varchar(100) default ''                   comment '三方侧昵称快照（绑定时的展示名）',
  create_time datetime                                  comment '创建时间',
  update_time datetime                                  comment '更新时间',
  remark      varchar(500) default ''                   comment '备注',
  primary key (id),
  unique key uk_sys_user_auth_type_open_id (auth_type, open_id),
  key idx_sys_user_auth_user_id (user_id)
) engine=innodb comment = '用户三方登录绑定表';

-- ----------------------------
-- 2、系统配置种子（由启动时 ensure_param_config_rows 自动补齐，此处仅供全新库参考；
--    config_id 不指定，由自增主键分配）
-- ----------------------------
-- config_name: 三方登录配置
-- config_key:  sys.login.oauth
-- config_value: {"wecomEnabled": false, "corpId": "", "agentId": "", "appSecret": "", "redirectUri": "", "autoRegister": false}
-- remark: 三方登录配置 JSON（wecomEnabled企微扫码开关/corpId企业ID/agentId应用ID/appSecret应用凭证/redirectUri回调地址/autoRegister首次登录自动注册开关）
