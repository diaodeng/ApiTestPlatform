# 2026-10-22 阶段切分步骤顺序按录制顺序归一

## 问题现象

以 prod 任务 2063552767876096 版本 v1（录制 2063551347678208 转模板）为例：录制转模板保存切分后，在版本阶段切分弹窗中从下往上勾选步骤，保存后版本编辑列表中阶段内步骤顺序变成倒序。用户预期：无论怎么勾选，阶段内步骤都应保持录制顺序（勾选只决定"哪些步骤"归这个阶段，不决定顺序）。

## 根因

1. 前端阶段切分（StageEditor.vue）的"阶段步骤"用 `el-select multiple`，`stepIds` 数组按用户点击顺序写入——从下往上选提交的就是倒序列表。
2. 后端 `save_version_stages`（stage_service.py）按 `stepIds` 的提交顺序重排 `steps_json`（`_reorder_steps_by_stages` 逐个按 `step_ids_json` 顺序输出），勾选顺序被固化为保存顺序。
3. `steps_json` 数组顺序即 Agent 真实执行顺序，倒序会实际影响执行，不只是显示问题。阶段先后顺序（阶段列表行序）不受影响。

## 修复（方案一：后端单源归一）

`save_version_stages` 中把每个阶段的 `stepIds` 映射回 steps_json 原始索引后**按原位置升序排序**，再写 `step_ids_json`/重排。效果：

- 无论前端怎么勾选（倒序/跳选），阶段内步骤顺序恒等于录制顺序；
- 跳选场景（中间步骤不选或被 removed_step_ids 删除）下剩余步骤保持原相对顺序；
- 纯索引提交路径（stepIds 为空回退 stepIndexes）同样补排序，口径统一；
- 与既有"stepIndexes 由后端单源推导"设计一致，API 直调也收敛。

改动位置：`server/modules/configuration_task/service/stage_service.py`（save_version_stages 内约 10 行）；无 DDL、无前端改动、无需修存量数据（重新保存一次切分即按新口径落库）。

## 测试

- 新增回归 `test_save_version_stages_normalizes_step_selection_order`：两阶段乱序勾选（s5→s4→s2 / s3→s1），断言落库顺序归一为 `[s2,s4,s5,s1,s3]` 且阶段 step_range 升序。
- 回归：`test_configuration_task_run_domain.py` 31 例、`test_configuration_task_stage_artifact.py` 14 例、`test_job_doc_contracts.py` 10 例全部通过；ruff 通过。

## 注意事项

- 存量已倒序的版本：在阶段切分中重新保存一次即按录制顺序重排（stepId 不变，仅顺序变化）。
- 纯后端变更，需服务端部署生效；前端无需重建。
