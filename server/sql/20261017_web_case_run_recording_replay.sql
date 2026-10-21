-- 录制回放记录落库（二期）：hrm_web_case_run 支持录制回放执行记录
-- 设计说明：回放执行记录与用例执行记录同表（结构同构：浏览器/步骤结果/状态机/事件上报
-- 全部一致），新增可空 recording_id 指向来源录制会话；web_case_id 放开为可空
-- （回放记录不关联用例）。trigger_type 用 'recording_replay' 与用例执行区分。
-- 【本脚本已不再需要手动执行】：后端启动 create_all 不会为已有表补列/改列，
-- 首次部署包含本功能的版本时需在对应环境执行一次本脚本。

alter table hrm_web_case_run
  modify column web_case_id bigint null comment 'Web用例ID（录制回放记录为空）';

alter table hrm_web_case_run
  add column recording_id bigint null comment '关联录制会话ID（录制回放记录专用）' after web_case_id;

alter table hrm_web_case_run
  add index idx_web_case_run_recording (recording_id);
