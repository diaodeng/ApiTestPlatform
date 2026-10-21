# 2026-10-17 修复发布报"阶段包含不存在的 stepId"（阶段幽灵引用）

## 问题现象

生产环境任务 `2053467369917440` 版本 4 发布失败：`发布失败：阶段 ware_info 包含不存在的 stepId：step-e5f127359df823b97edf`。

## 根因

时间线还原（数据库实锤）：

1. **08:50:53** 用户用「从录制追加」把 12 步录制追加进版本 4，生成阶段 `ware_info`（引用 12 个 stepId，`step_range` [15..26]），版本 `steps_json` 变为 27 步；
2. **08:52:04** 用户在**版本编辑器**里点保存——编辑器持有的是打开时的**旧步骤快照（21 步）**，全量覆盖 `steps_json`，追加进来的 6 步里有内容差异，其中 7 个阶段引用的 stepId 被覆盖掉；
3. 发布校验（正确地）拦截了幽灵引用。

本质缺陷：`update_version` 允许任意路径覆盖 `steps_json`，但不维护阶段定义与步骤的一致性；阶段校验只在发布时兜底，中间态无人修复。

## 修复内容

### 1. 生产数据修复（已执行）

`configuration_task_stage` 表 `stage_id=2061775988890624`（ware_info）：`step_ids_json` 从 12 个收缩到现存 6 个（追加段的全部现存步骤，含截图步），`step_range_json` [15..26] → [15..20]。修复前已备份原值（见下方），修复后按发布校验同口径复核通过（幽灵清零、range 与 stepId 映射一致）。全库扫描确认仅此一条脏数据。

原值备份：
```
step_ids_json = ["step-c26deb3c4b6acf0ba6eb","step-e5f127359df823b97edf","step-cc141e58d117c0d3c52b","step-ad260b53fad9a2db46a7","step-703a1e0039807ee1bb81","step-e65066b5feba0d891e19","step-2a84e2102314e95dc49c","step-fd801910eddae0e580df","step-21eb300325365a5bccb4","step-e21dd01e5eb1721d3eec","step-a392535d27c5f6c90a09","step-625e2c2f7355de4c4dd1"]
step_range_json = [15,16,17,18,19,20,21,22,23,24,25,26]
```

### 2. 代码修复：步骤保存时自动清理阶段幽灵引用

- `stage_service.py` 新增 `prune_stage_refs_for_version`：按版本当前步骤剔除各阶段 `step_ids_json` 中不存在的引用并重算 `step_range_json`；引用全部失效的阶段整阶段移除；引用完整的阶段原样保留。
- `task_service.update_version`：当本次保存携带 `steps_json` 时，更新后调用 prune（同一事务提交）。
- 发布校验 `validate_version_stages_for_publish` 保持不变，作为最终兜底。

### 3. 回归测试

新增 `tests/test_configuration_task_stage_ghost_ref_prune.py` 3 用例：部分失效收缩保留有效引用、全部失效整阶段移除、不含步骤的保存不触发清理。连同阶段追加/排序、分段转换、schedule、stage_artifact 共 32 用例全部通过。

## 使用建议（已写入用户文档）

追加录制生成阶段后，若还要进版本编辑器改步骤，请**先关闭再重新打开编辑弹窗**（或追加前先完成步骤编辑），避免编辑器旧快照把追加内容覆盖掉。即使发生覆盖，系统也会自动清理失效引用，发布前不会再报 stepId 错误。

## 影响范围

- `server/modules/configuration_task/service/stage_service.py`：`prune_stage_refs_for_version`
- `server/modules/configuration_task/service/task_service.py`：`update_version` 接入 prune
- `server/tests/test_configuration_task_stage_ghost_ref_prune.py`：新增
- `web/public/docs/configuration-task.md`：阶段顺序调整小节补充注意事项
