# 2026-10-16 配置任务支持分段录制转模板

## 变更内容

录制转模板新增**分段录制**模式，解决一次录制太长（如完整离职/入职流程）没有断点的问题：

- 录制方式不变（本页面「新建录制」或 Web 测试管理），按阶段一段一段录制，段间可关浏览器；
- 「录制转模板」弹窗顶部新增「单段录制 / 分段录制」模式切换，单段形态与原来完全一致；
- 分段模式按顺序维护多个录制段（可上移/下移调整顺序），每段选择一条录制记录、填写阶段标识/名称/模式（READ/PREPARE_WRITE/WRITE/VERIFY），变量与 fileKey 标记按段内索引填写；
- 转换时所有段按顺序拼接为同一个版本草稿（起始地址/浏览器取第一段），并按段边界**自动生成阶段**（每段一个阶段，稳定 stepId 关联），无需再手工阶段切分；
- 失败保护：任一段不存在/无步骤、阶段标识重复时整体失败，不产生半成品版本草稿；自动阶段切分失败时版本草稿保留，可手工切分。

## 使用注意

- 段的顺序就是执行顺序，回放时所有段在同一浏览器顺序执行，上一段结束的页面状态是下一段的起点；
- 单段形态接口契约不变（recordingId/markVariables/uploadFileKeys），分段形态走新的 recordings 数组字段，互不影响。

## 涉及文件

- server/modules/configuration_task/entity/vo/task_vo.py（RecordingSegmentModel 新增、RecordingToTemplateModel 支持分段形态）
- server/modules/configuration_task/service/task_schedule_service.py（_convert_segmented_recordings 分段拼接 + 自动阶段）
- server/tests/test_configuration_task_recording_segments.py（新增 4 个回归测试）
- web/src/views/hrm/configuration-task/components/ConvertDialog.vue（模式切换与分段编辑 UI）
- web/public/docs/configuration-task.md（分段录制使用说明）
