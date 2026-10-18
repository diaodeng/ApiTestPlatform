-- 配置任务草稿调试运行（一期）：configuration_task_run 增加 steps_snapshot_json 列
-- 设计说明：草稿版本此前不能发起运行，每轮调试都要"复制新版本→编辑→发布→运行"，
-- 版本号被调试垃圾刷爆。现允许显式 debug_run 的调试运行在 DRAFT 版本上执行
-- （trigger_type=debug），正式链路（manual/scheduler）仍要求 PUBLISHED 不变。
-- 草稿后续还会编辑，正式运行靠版本不可变保证可追溯，调试运行必须自持快照：
-- 运行创建时把草稿当时的 steps_json 冻结进 steps_snapshot_json，运行记录才能
-- 还原"当时到底跑了什么"。
-- 存量回填策略：无需回填——该列只有调试运行（trigger_type=debug）才会写入，
-- 存量运行全部是正式运行，保持空串即可。
-- 【本脚本已不再需要手动执行】：后端启动 create_all 不会为已有表补列，
-- 首次部署包含本功能的版本时需在对应环境执行一次本脚本。

alter table configuration_task_run
  add column steps_snapshot_json text not null comment '步骤快照JSON（调试运行冻结草稿步骤，正式运行为空串）' after run_params_json;
