-- 2026-11-16 工单AI诊断分层配置（资源映射/排查知识 + 数据库字段字典）
--
-- 使用说明：
-- 1. ai_diag_config_entry：承载四层作用域的诊断配置条目。
--    scope_type=global（各项目通用）/ project（独立项目）/
--    module_common（跨项目同类模块，module_code 维度）/
--    module_project（项目内具体模块，project_id+module_code 维度）。
--    entry_type=resource（资源映射，content 存 JSON，服务端 Pydantic 校验）/
--    knowledge（排查知识，content 存自由 Markdown）。
-- 2. ai_diag_db_column_dict：数据库字段字典，全局唯一，
--    用 related_module_codes 标签按模块筛选注入，不分作用域。
--    表级/库级描述复用同表特殊行：column_name='__table__' / '__db__'。
-- 3. project_id 用 0 表示"不限定项目"（global/module_common），避免 NULL 破坏唯一键；
--    module_code 用空串表示"不限定模块"（global/project）。
-- 4. 由「工单 -> AI诊断配置」页面录入维护。

CREATE TABLE IF NOT EXISTS ai_diag_config_entry (
  entry_id BIGINT NOT NULL COMMENT '主键（雪花ID）',
  scope_type VARCHAR(20) NOT NULL DEFAULT 'global' COMMENT '作用域: global/module_common/project/module_project',
  project_id BIGINT NOT NULL DEFAULT 0 COMMENT '项目ID，global/module_common 固定0',
  module_code VARCHAR(128) NOT NULL DEFAULT '' COMMENT '模块编码，global/project 固定空串',
  entry_type VARCHAR(20) NOT NULL COMMENT '条目类型: resource/knowledge',
  resource_type VARCHAR(32) NOT NULL DEFAULT '' COMMENT '资源类型: backend_app/pos_log_profile/database/sqlite/code_repo/identifier，knowledge 为空串',
  resource_key VARCHAR(128) NOT NULL DEFAULT '' COMMENT '资源唯一键，同键按作用域优先级覆盖',
  title VARCHAR(256) NOT NULL COMMENT '标题（列表展示与关键词匹配）',
  content MEDIUMTEXT NOT NULL COMMENT 'resource=JSON配置(Pydantic校验)；knowledge=Markdown正文',
  tags VARCHAR(512) NOT NULL DEFAULT '' COMMENT '逗号分隔标签，检索用',
  source_url VARCHAR(512) NOT NULL DEFAULT '' COMMENT '原文链接（如飞书文档），备查不抓取',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
  sort INT NOT NULL DEFAULT 0 COMMENT '排序',
  create_by VARCHAR(64) NULL DEFAULT '' COMMENT '创建者',
  create_time DATETIME NOT NULL COMMENT '创建时间',
  update_by VARCHAR(64) NULL DEFAULT '' COMMENT '更新者',
  update_time DATETIME NOT NULL COMMENT '更新时间',
  remark VARCHAR(500) NULL DEFAULT '' COMMENT '备注',
  del_flag CHAR(1) NOT NULL DEFAULT '0' COMMENT '删除标志：0存在 2删除',
  PRIMARY KEY (entry_id),
  KEY idx_diag_entry_resolve (enabled, del_flag, scope_type, project_id, module_code),
  KEY idx_diag_entry_project (project_id),
  KEY idx_diag_entry_module (module_code),
  KEY idx_diag_entry_type (entry_type, resource_type, resource_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工单AI诊断分层配置';

CREATE TABLE IF NOT EXISTS ai_diag_db_column_dict (
  dict_id BIGINT NOT NULL COMMENT '主键（雪花ID）',
  db_key VARCHAR(64) NOT NULL COMMENT '数据库标识，如 pos_db/payment_db',
  table_name VARCHAR(128) NOT NULL COMMENT '表名；库级描述固定为 __db__',
  column_name VARCHAR(128) NOT NULL COMMENT '字段名；表级描述固定为 __table__',
  column_type VARCHAR(64) NOT NULL DEFAULT '' COMMENT '数据类型',
  column_desc VARCHAR(1024) NOT NULL COMMENT '字段业务含义；表级行为表用途与关联关系',
  enum_values JSON NULL COMMENT '枚举值 [{"value":"4","meaning":"UNKNOWN=请求已发出未确认结果"}]',
  related_module_codes VARCHAR(512) NOT NULL DEFAULT '' COMMENT '关联模块编码逗号分隔，按模块筛选注入',
  enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '是否启用',
  create_by VARCHAR(64) NULL DEFAULT '' COMMENT '创建者',
  create_time DATETIME NOT NULL COMMENT '创建时间',
  update_by VARCHAR(64) NULL DEFAULT '' COMMENT '更新者',
  update_time DATETIME NOT NULL COMMENT '更新时间',
  del_flag CHAR(1) NOT NULL DEFAULT '0' COMMENT '删除标志：0存在 2删除',
  PRIMARY KEY (dict_id),
  UNIQUE KEY uk_diag_dict_col (db_key, table_name, column_name),
  KEY idx_diag_dict_module (related_module_codes(64), table_name),
  KEY idx_diag_dict_enabled (enabled, del_flag)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工单AI诊断数据库字段字典';

-- P1a 追加（同批部署）：AI 自助拉取留痕列
-- 服务端启动时 _ensure_ticket_log_pull_record_diagnosis_task_id_column 会自动补齐，
-- 此 DDL 供手动初始化环境使用。
-- ALTER TABLE ticket_log_pull_record
--   ADD COLUMN diagnosis_task_id VARCHAR(32) NULL
--   COMMENT '发起本次拉取的AI分析任务ID（ai_self_service场景回填，审计追溯用）';
