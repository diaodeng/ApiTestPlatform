-- 录制来源区分（一期）：hrm_web_recording_session 增加 source 列
-- 设计说明：门店配置任务与 Web 用例管理共用同一录制会话表，此前只能靠
-- web_case_id 是否为空猜测来源（不可靠：用例录制也可不关联用例）。
-- 现增加 source 显式区分：web_case=用例录制（默认），config_task=配置任务录制。
-- 存量回填策略：全部按 web_case 处理（配置录制是近期功能，少量存量配置期
-- 录制会被误标为用例录制，只影响默认筛选展示，不影响任何功能链路）。
-- 【本脚本已不再需要手动执行】：后端启动 create_all 不会为已有表补列，
-- 首次部署包含本功能的版本时需在对应环境执行一次本脚本。

alter table hrm_web_recording_session
  add column source varchar(32) not null default 'web_case' comment '录制来源，web_case=用例录制 config_task=配置任务录制' after web_case_id;

-- 来源筛选是高频查询条件（录制记录列表默认按来源过滤），补索引
alter table hrm_web_recording_session
  add index idx_web_recording_source_status (source, status);
