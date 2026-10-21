# 2026-10-17 阶段编辑支持从录制追加新阶段与阶段排序

## 变更内容

配置任务的版本阶段编辑（版本列表「阶段」按钮弹窗）新增两项能力，解决"已存在的草稿版本想引用新录制作为新阶段"与"阶段执行顺序调整"两个场景：

### 1. 从录制追加阶段

- 阶段编辑器新增「从录制追加」按钮：选择一条已结束的录制记录，填写阶段标识/名称/模式与段内变量、fileKey 标记，追加后录制步骤拼接到版本步骤末尾，并立即生成顺序在最后的新阶段；
- 追加在服务端一个事务内完成（步骤 + 阶段定义原子写入），成功后无需再点「保存切分」；已有步骤与阶段的稳定 stepId 关联不受影响；
- 边界保护：仅 DRAFT 可追加（已发布版本引导先复制为新草稿）、阶段标识版本内唯一、阶段总数上限 20、steps 大小上限 512KB，超限明确报错且不产生半成品。

### 2. 阶段顺序调整

- 阶段卡片新增上移/下移按钮，交换顺序后点「保存切分」，执行顺序按保存时从上到下的顺序生效；
- 服务端新增 `POST /configuration-tasks/versions/{versionId}/stages/reorder`：按提交的 stage_key 全量重排 `stage_order`，各阶段步骤引用、模式、证据策略不变；key 列表与现有阶段不一致时拒绝并提示刷新。

### 顺带修复的存量 bug

1. **保存阶段接口缺 await**（`task_controller.save_version_stages`）：`ConfigurationTaskVersionDao.get_version` 是 async 方法但调用处没加 `await`，返回 coroutine 直接判假导致该接口必然返回"版本不存在"——本次修复；
2. **录制转模板在异步链路传 AsyncSession 给同步 DAO**（`convert_recording_to_version` / 分段转换）：`WebCaseService.recording_detail_services` 内部用 `db.query`（同步 Session 专用），AsyncSession 上必然 `AttributeError`。修复为在独立同步会话（`SessionLocal`）+ `run_in_threadpool` 中读取录制详情，同时消除事件循环阻塞；
3. 段内标记索引口径梳理：录制重建步骤的 `stepIndex` 字段从 1 计数，而标记契约按 0 开始的列表位置——新公共方法 `_mark_segment_step` 显式按 enumerate 位置标记并注释说明，单段/分段/追加三条链路统一复用。

## 接口变更

| 接口 | 说明 |
|---|---|
| `POST /configuration-tasks/versions/{versionId}/stages/append-recording` | 录制追加为新阶段（body：recordingId/stageKey/stageName/mode/markVariables/uploadFileKeys） |
| `POST /configuration-tasks/versions/{versionId}/stages/reorder` | 阶段重排（body：`{ "stageKeys": ["b", "a"] }`，全量 key 按新顺序） |

## 影响范围

- `server/modules/configuration_task/service/task_schedule_service.py`：录制详情线程池读取、段标记公共化、`append_recording_stage` / `reorder_version_stages` 新方法；
- `server/modules/configuration_task/entity/vo/task_vo.py`：`StageReorderModel` / `RecordingAppendStageModel`；
- `server/modules/configuration_task/controller/task_controller.py`：两个新路由 + await 修复；
- `web/src/views/hrm/configuration-task/components/StageEditor.vue`：追加弹窗 + 上移/下移；
- `web/src/api/hrm/configuration_task.js`：`appendRecordingStage` / `reorderVersionStages`。

## 验证

- 新增 `server/tests/test_configuration_task_stage_append_reorder.py` 5 用例：追加成功（步骤拼接/新阶段 stepIds/原阶段不受影响）、重复标识与非草稿拒绝、录制缺失整体失败、重排只改顺序、key 不完整拒绝；
- 既有回归：分段录制转换 4 用例、报告嵌图 3 用例、schedule/stage_artifact 20 用例全部通过；`ruff check` 通过；
- 前端 `npm run build:prod` 构建通过。

## 注意事项

- 前端需发布本次构建产物后，页面才能看到「从录制追加」按钮与上移/下移按钮；
- 历史上保存阶段接口因缺 await 一直不可用（返回"版本不存在"），修复后该接口首次真正可用。
