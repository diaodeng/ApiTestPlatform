-- 配置任务步骤片段（一期）：跨任务复用的阶段级步骤模板
-- 设计说明：录制原始事件不可改，任务版本步骤又是任务内私有数据，导致
-- "登录/进菜单/导出" 这类多步骤组合在每个任务里都要独立录制和调整。
-- 新增独立片段实体 configuration_task_step_fragment：以"阶段/连续步骤段"
-- 为粒度沉淀可复用步骤，其他任务版本以阶段为单位引用。
-- 引用语义：编辑态实时引用（插入时展开为真实步骤写入版本 steps_json，
-- 携带 fragmentRef 元数据），片段更新后由使用者在版本编辑器显式刷新，
-- 版本发布即固化，已发布版本不受片段更新影响。
-- 存量回填策略：全新表无需回填。
-- 【本脚本已不再需要手动执行】：后端启动 create_all 会创建新表；
-- configuration_task_stage 的两列补列需在部署包含本功能的版本时执行一次。

create table configuration_task_step_fragment (
  fragment_id bigint not null comment '片段ID，Snowflake BIGINT',
  fragment_name varchar(128) not null comment '片段名称，全局唯一',
  category varchar(64) not null default '' comment '分类标签，空表示未分类',
  description varchar(500) not null default '' comment '片段用途说明',
  mode varchar(32) not null default 'READ' comment '建议阶段模式：READ/PREPARE_WRITE/WRITE/VERIFY',
  steps_json text not null comment '片段步骤列表JSON，与版本steps_json同构',
  variables_json text not null comment '片段变量声明JSON，{变量名: {default, remark}}',
  revision int not null default 1 comment '片段版本号，内容变更时递增',
  status varchar(32) not null default 'ACTIVE' comment '片段状态：ACTIVE/DISABLED，DISABLED 不可被新引用',
  create_by varchar(64) not null default '' comment '创建者',
  create_time datetime not null comment '创建时间',
  update_by varchar(64) not null default '' comment '更新者',
  update_time datetime not null comment '更新时间',
  remark varchar(500) not null default '' comment '备注',
  primary key (fragment_id),
  unique key uk_ct_fragment_name (fragment_name),
  key idx_ct_fragment_status (status)
) engine=InnoDB default charset=utf8mb4 comment='配置任务步骤片段：跨任务复用的阶段级步骤模板';

-- 阶段定义表补列：记录阶段来源片段与变量覆盖，引用同步检测和刷新的数据基础
alter table configuration_task_stage
  add column fragment_id bigint not null default 0 comment '来源片段ID，0表示普通阶段' after evidence_policy_json,
  add column fragment_revision int not null default 0 comment '插入/最近一次刷新时的片段revision，与片段当前revision比对判断是否已更新' after fragment_id,
  add column fragment_variables_json text not null comment '片段变量覆盖JSON（引用方覆盖值），空对象表示全部用片段默认值' after fragment_revision;
