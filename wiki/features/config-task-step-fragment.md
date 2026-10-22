# 配置任务步骤片段设计（跨任务复用的阶段级步骤模板）

> 状态：已实施（2026-10-22）。用户说明见 `web/public/docs/configuration-task-step-fragment.md`。

## 背景与问题

配置任务域的复用断链：

1. 录制数据（`hrm_web_recording_session` + `hrm_web_recording_event`）是原始事件流，设计上不可改——这是对的（原始证据不可污染）；
2. 任务版本步骤（`configuration_task_version.steps_json`）是任务内私有 JSON，步骤不是独立实体，没有跨任务共享机制；
3. 结果：登录/进菜单/导出这类组合流程在每个任务中独立录制、独立调整、独立设变量，重复劳动且相同流程的口径在各任务间漂移。

需求方诉求：「步骤调整好后可以在其他地方直接引用（不是复制），修改原始那一个后引用位置同步变化」。

## 与需求方确认的两个设计边界

| 决策点 | 结论 | 理由 |
|---|---|---|
| 引用粒度 | **阶段级/连续步骤段**，不做单步骤引用 | 痛点主体是多步骤组合；单步骤太碎，管理成本>复用成本；且会打碎 stepId/阶段归属/顺序三个不变量 |
| 同步语义 | **编辑态实时引用 + 发布时物化**：草稿编辑器提示过期并显式刷新；发布固化当前展开结果，已发布版本永不自动变化 | 与"发布后不可变 + 运行快照追溯"的既有机制零冲突；生产任务行为可追溯 |

明确否决的方向（勿再提议）：

- 运行时动态解析引用——破坏追溯，Agent 需改动；
- 版本只存 fragment_id、渲染时动态拼接——steps_json 退化为视图，阶段推导/查重/JSON Tab/发布校验全部重写；
- 直接引用"某任务某阶段"（移动靶，级联语义乱）。

## 数据模型

```
configuration_task_step_fragment（新表）
  fragment_id BIGINT PK（雪花）
  fragment_name VARCHAR(128) UNIQUE
  category / description / remark
  mode VARCHAR(32)          -- 建议阶段模式 READ/PREPARE_WRITE/WRITE/VERIFY
  steps_json TEXT           -- 与版本 steps_json 同构（含 stepId，无 fragmentRef/stepIndex）
  variables_json TEXT       -- {变量名: {default, remark}}
  revision INT              -- steps/variables 变化时 +1，引用同步检测的依据
  status VARCHAR(32)        -- ACTIVE/DISABLED（DISABLED 不可新引用，已有引用仍可刷新）

configuration_task_stage（补三列）
  fragment_id BIGINT default 0            -- 0 = 普通阶段
  fragment_revision INT default 0         -- 插入/最近刷新时的片段 revision
  fragment_variables_json TEXT            -- 引用方变量覆盖
```

**版本 steps_json 中的引用表示**：片段来源步骤携带内联元数据 `fragmentRef: {fragmentId, revision}`。步骤是展开后的真实数据（不是引用视图），因此：

- `ensure_step_ids` / 阶段推导 / stepId 查重 / JSON Tab / 发布校验 / 运行下发 / Agent 执行——全部零改动；
- 发布时无需额外"物化"动作（展开数据本来就已落库），不可变性天然成立。

## 核心流程

### 沉淀（create_from_version，复制语义）

按 stage_key（优先）或 step_ids 取版本步骤 → 剥离 fragmentRef/stepIndex → `ensure_step_ids` 归一化 → 扫描 `${var}` 占位符自动生成变量声明 → create_fragment。片段与源版本此后解耦。

### 插入（insert_fragment_ref）

校验 DRAFT/ACTIVE/阶段标识唯一/阶段数上限 → 片段步骤加 fragmentRef → `ensure_step_ids(existing + expanded)` 全量查重（撞号重生成，复用 10-19 撞号根治机制）→ 追加 steps_json → 变量合并（覆盖值 > 片段默认值，只补充版本中不存在的键）→ 新阶段行记 fragment_id/revision/覆盖 → 与已有阶段一起全量重建。

### 刷新（refresh_fragment_ref，显式同步）

按阶段旧 stepIds 从 steps_json **原位摘除**旧步骤、在原位置插入片段最新步骤（重新带 fragmentRef）→ 重算阶段 step_ids/step_range → fragment_revision 更新为当前 revision → 变量覆盖默认沿用阶段已有配置（可传参覆盖）。保证阶段在执行序列中的位置不变、前后步骤不受影响。

### 解除引用（detach_fragment_ref）

步骤剥离 fragmentRef 原样保留，阶段 fragment_* 列清零。面向"大部分复用、个别任务魔改"。

### 删除保护

`StageFragmentRefDao.list_stage_refs`（阶段表 fragment_id 反查）非空即拒绝删除。

## 与既有机制的交互点（改造时易漏）

1. **`save_version_stages` 全量重建阶段行**：重切阶段会丢片段列 → 已在成员未变（stepIds 集合相等）时按 stage_key 保留引用列；成员变化则不保留（引用提示与内容脱节）。
2. **`copy_version` 复制阶段**：显式带上三列——副本是草稿，保留溯源与后续刷新能力。
3. **`prune_stage_refs_for_version`**：从 `__dict__` 全量拷贝重建，片段列自动保留，无需改动。
4. **`snapshot_run_stages` / 运行下发**：按 step_ids 复制阶段字段，片段列不参与运行，无需改动。
5. **路由注册顺序**：`GET /fragments` 必须注册在 `GET /{task_id}` 之前（同 `/runs` 先例）。
6. **`update_fragment` revision 规则**：仅 steps_json/variables_json 实际变化时递增；改名/分类/描述不递增（不触发无意义刷新提示）。
7. **停用语义**：DISABLED 拒绝新引用（insert 校验 status），但不阻止已有引用刷新——避免片段作者停用后历史任务被锁死。

## 测试

`server/tests/test_configuration_task_step_fragment.py`（11 例）覆盖：

- 创建归一化与重名拒绝；更新 revision 递增规则；
- 引用保护的删除拒绝；解除引用后可删；
- 按阶段沉淀（复制语义/剥离元数据/变量自动扫描）；
- 插入展开（步骤数/fragmentRef/阶段列/变量合并默认值/引用状态 not outdated）；
- 阶段标识重复与停用片段拒绝；
- **核心同步语义**：片段更新后引用不自动变化（步骤数不变 + outdated=true），显式刷新后原地替换（位置不变）且 outdated 清除；
- 刷新不影响阶段前后步骤；已发布版本拒绝刷新；
- 刷新变量覆盖优先级（显式传入 > 阶段已有覆盖）与"不覆盖版本已有键"；
- 解除引用后 fragmentRef 剥离、阶段列清零；
- 重切阶段：成员未变保留引用 / 成员变化不保留。

## 部署

1. `configuration_task_stage` 三列补列：执行 `server/sql/20261022_configuration_task_step_fragment.sql` 的 alter 段（新表由 create_all 自动建）；
2. 重启后端（菜单/权限自动同步：「门店配置 → 步骤片段」）；
3. 前端重新构建部署（VersionDrawer 与片段管理页）。
