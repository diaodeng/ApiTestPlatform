# 2026-10-22 步骤片段（跨任务复用的阶段级步骤模板）

## 解决的问题

门店配置任务中，登录、进菜单、导出报表这类多步骤组合在多个任务里反复出现。此前：

- 录制原始数据（事件流）不可改，录制后必须进任务版本调整；
- 版本步骤是任务内私有 JSON，无法被其他任务引用；
- 结果是每个任务都要独立录制、调整、设变量，重复劳动且口径漂移。

## 方案（与需求方确认的两个边界）

- 粒度：**阶段级/连续步骤段**，不做单步骤引用；
- 追溯边界：**编辑态实时引用 + 发布时物化**——已发布版本不受片段更新影响，需复制新草稿 → 刷新 → 重新发布才升级。

新增独立实体「步骤片段」`configuration_task_step_fragment`（名称/分类/说明/建议模式/steps_json/变量声明/revision/状态）。引用语义：

1. **插入**：片段步骤展开为真实步骤追加进版本 `steps_json`（每步带 `fragmentRef: {fragmentId, revision}` 元数据），并生成记录 `fragment_id/fragment_revision/变量覆盖` 的阶段；
2. **同步**：片段步骤/变量变化时 revision 递增；引用方通过 `GET /versions/{id}/fragment-refs` 比对 stored vs current 得到 outdated，编辑器顶部黄条提示，**显式刷新**（原地替换该阶段步骤，位置不变），不自动覆盖；
3. **解除引用**：阶段降级普通阶段，步骤剥离 fragmentRef 原样保留；
4. **删除保护**：片段存在任何版本阶段引用时拒绝删除；
5. **变量**：片段声明变量（默认值+说明），插入/刷新时"覆盖值 > 默认值"合并进版本变量，只补充版本中不存在的键；步骤内 `${var}` 与既有插值链完全兼容，运行链路零改动。

## 变更文件

后端（`server/`）：

- 新增 `entity/do/step_fragment_do.py`、`dao/step_fragment_dao.py`、`service/step_fragment_service.py`；
- `entity/do/stage_artifact_do.py`：`ConfigurationTaskStage` 增加 `fragment_id/fragment_revision/fragment_variables_json` 三列；
- `entity/vo/task_vo.py`：片段域 Pydantic 契约（创建/更新/沉淀/插入/刷新/引用状态模型）；
- `controller/task_controller.py`：`/fragments` CRUD + `from-version` 沉淀 + `/versions/{id}/fragment-refs` 三接口（注册在 `GET /{task_id}` 之前防路径参数吞并）；
- `perms.py`：5 个 `configuration_task:fragment:*` 权限码 + 「步骤片段」C 菜单与按钮权限；
- `service/stage_service.py`：`save_version_stages` 同 stage_key 重切且成员未变时保留片段引用列；`to_stage_def_model` 回传 fragmentId/fragmentRevision；
- `service/version_lifecycle_service.py`：`copy_version` 复制阶段时保留片段引用列；
- 迁移 SQL：`sql/20261022_configuration_task_step_fragment.sql`（新表 create_all 自动建；stage 补列需手动执行）；
- 测试：`tests/test_configuration_task_step_fragment.py` 11 例（CRUD/沉淀/插入/同步语义/刷新/解除/删除保护/重切保留）。

前端（`web/`）：

- `api/hrm/configuration_task.js`：片段域 API 封装；
- 新增 `views/hrm/configuration-task/fragment/index.vue` 片段管理页（列表/新建/编辑/停用/删除/详情含引用位置）；
- `views/hrm/configuration-task/components/VersionDrawer.vue`：编辑器「插入片段」「沉淀为片段」弹窗、过期引用黄条（逐个刷新/解除）、片段操作后重载版本与阶段。

文档：

- 新增用户说明 `web/public/docs/configuration-task-step-fragment.md`；`home.md` 导航与 `configuration-task.md` 阶段章节交叉引用；
- wiki 设计文档 `wiki/features/config-task-step-fragment.md`。

## 测试与验证

- `pytest tests/test_configuration_task_step_fragment.py`：11 例通过；
- 回归：stage_artifact 14 例、stage_append_reorder、ghost_ref_prune、recording_segments、run_domain 等 58 例通过；
- `ruff check` 通过；`npm run build:prod` 通过。

## 注意事项

- **部署需执行迁移**：`configuration_task_stage` 三列补列（SQL 文件头部有说明）；新表自动创建。
- 菜单「门店配置 → 步骤片段」由后端启动自动同步，需重启后端；前端需重新部署 dist。
- 片段禁止嵌套引用片段；片段自身不参与 Agent 协议（运行时看到的仍是展开后的普通步骤，Agent 零改动）。
