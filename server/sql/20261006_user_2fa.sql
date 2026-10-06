-- 二次认证（2FA/MFA）功能一期：用户 2FA 绑定表 + 管理员级系统配置种子
-- 设计文档：wiki/features/two-factor-auth.md
-- 【本脚本已不再需要手动执行】：
--   1) sys_user_2fa 表：后端启动时 create_all 自动建表（见 config/get_db.py）；
--   2) sys_config 默认参数：启动时 Login2FAService.ensure_param_config_rows 自动补齐（幂等，按 config_key 判重，
--      插入不指定 config_id，由自增主键分配，不会与既有主键段冲突）。
-- 本脚本仅保留供运维参考或需要显式初始化的场景；注意其中的 insert 带固定 config_id（11-17），
-- 仅适用于严格按 apitest.sql 全新初始化的库，已有业务库请勿执行该 insert 段。

-- ----------------------------
-- 1、用户二次认证绑定表（一行一用户）
-- ----------------------------
drop table if exists sys_user_2fa;
create table sys_user_2fa (
  user_id             int(11)        not null                   comment '用户ID（与sys_user一对一）',
  method              varchar(20)    default ''                 comment '二次认证渠道（totp动态口令 email邮箱验证码，sms/feishu/wechat预留）',
  secret_enc          varchar(500)   default ''                 comment 'TOTP密钥Fernet密文（验证码类渠道为空）',
  target              varchar(200)   default ''                 comment '验证码接收目标（邮箱地址，其他渠道预留）',
  status              char(1)        default '0'                comment '绑定状态（0未启用 1已启用）',
  recovery_codes_enc  text                                      comment '恢复码bcrypt哈希列表JSON（code:hash，使用即作废）',
  create_time         datetime                                  comment '创建时间',
  update_time         datetime                                  comment '更新时间',
  primary key (user_id)
) engine=innodb comment = '用户二次认证绑定表';

-- ----------------------------
-- 2、系统配置种子（config_id 从 11 起，避免与 apitest.sql 现有 1-10 冲突；
--    config_id 是主键，重复执行会主键冲突，请勿重复执行）
-- ----------------------------
insert into sys_config values(11, '安全二次认证-全局开关',        'sys.security.2faEnabled',            'false', 'Y', 'admin', sysdate(), '', null, '二次认证全局总开关（true开启，false关闭），关闭时所有用户不可使用二次认证');
insert into sys_config values(12, '安全二次认证-强制所有用户',    'sys.security.2faEnforced',           'false', 'Y', 'admin', sysdate(), '', null, '强制所有用户启用二次认证（true开启），需 2faEnabled 为 true 才生效');
insert into sys_config values(13, '安全二次认证-强制管理员',      'sys.security.2faEnforcedForAdmin',   'false', 'Y', 'admin', sysdate(), '', null, '强制持有超级管理员角色的账号启用二次认证（true开启），不受宽限期限制');
insert into sys_config values(14, '安全二次认证-允许渠道',        'sys.security.2faAllowedMethods',     'totp',  'Y', 'admin', sysdate(), '', null, '允许用户选择的二次认证渠道，逗号分隔（totp动态口令、email邮箱验证码），示例：totp,email');
insert into sys_config values(15, '安全二次认证-绑定宽限期天数',  'sys.security.2faGracePeriodDays',    '3',     'Y', 'admin', sysdate(), '', null, '强制模式生效后允许用户暂不绑定的宽限期天数，超期后强制对象登录将被拦截');
insert into sys_config values(16, '安全二次认证-强制生效时间',    'sys.security.2faEnforcedAt',         '',      'Y', 'admin', sysdate(), '', null, '强制开关最近一次开启的时间戳（ISO格式，由后端自动维护，请勿手工修改），用于宽限期计算');
insert into sys_config values(17, '安全二次认证-邮件发信配置',    'sys.security.2faEmailSender',        '',      'Y', 'admin', sysdate(), '', null, '邮箱验证码渠道 SMTP 发信配置 JSON（host/port/ssl/username/password/sender），password 由后端加密存储');
