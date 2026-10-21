# 配置任务版本编辑页步骤列表改版：完整步骤列表 + 阶段分组头行

- 日期：2026-10-19
- 影响范围：门店配置任务 → 版本管理 → 版本编辑弹窗步骤区；公共组件 WebStepEditor 新增可选分组能力
- 前置说明：本改版针对同日用户反馈——三期分组视图（阶段块+未分组步骤表格并存）导致"分组内步骤看不到也改不了"

## 需求

用户反馈：编辑页将归属阶段的步骤收起成阶段块后，无法看到分组内的步骤，也无法编辑；希望步骤列表仍显示全部步骤、按真实执行顺序排列，归属阶段的步骤可按阶段展开/收起，未分组步骤穿插在真实位置。

## 语义依据（为什么"显示顺序=执行顺序"成立）

- 运行下发链路（`task_run_service.py:704-714`）：Agent 收到整个 `steps_json` 数组并**按数组顺序执行**；阶段定义只决定归属标注、审批闸门（WRITE）与按阶段试跑的裁剪，不单独决定执行顺序。
- 三期改造后保存阶段切分/重排阶段会同步重排 `steps_json`（阶段块整体移动、未分组步骤跟随前方块），保证库内步骤顺序就是阶段顺序。
- 因此编辑页显示 steps 数组的真实顺序，就是运行的真实执行顺序。

## 实现

### WebStepEditor（公共组件，新增可选 prop `stageGroups`）

- 新增 prop `stageGroups`：按执行顺序排列的阶段定义数组 `{ stageKey, stageName, mode, stageOrder, stepIds }`；不传或为空时行为与旧版完全一致（web 用例管理两处使用方不受影响）。
- 表格 `:data` 改为 `displayRows` 计算属性：无分组时直接返回 steps；有分组时按 steps 真实顺序渲染，在每个阶段的**第一个成员步骤**前插入阶段头行（头行成员在 steps 中连续出现——后端保存切分时已重排）。
- 阶段头行是显示模型（`__isStageHeader` 标记，不进入步骤数据），用 `span-method` 跨列合并整行（有证据列 7 列 / 无证据列 6 列），内容为展开/收起链接 + 阶段名 tag + 模式 + 步骤数 + 执行顺序。
- 展开/收起：`stageExpanded` 按 stageKey 记录，默认全部展开；收起只隐藏该阶段成员行（头行保留），不改动步骤数据。
- 所有单元格编辑与行操作的下标从 `scope.$index`（displayRows 下标）换算为真实步骤下标（`realStepIndex`）：`startStepCellEditing`/`isStepCellEditing`/`insertStep`/`moveStep`/`openStepDetailByIndex`/`removeStep` 共 15 处；序号列 `stepDisplayNo` 始终按真实步骤顺序编号（含收起阶段内的步骤）。
- 行点击：头行点击切换展开，步骤行走原选中逻辑。
- 样式追加到共享样式 `web-step-editor.scss`（stage-header-row 底色 + 头行布局），两个使用方（web 用例 / 配置任务）一致。

### VersionDrawer（配置任务版本编辑弹窗）

- `openEditor` 不再把已分组步骤从编辑表格剔除：`editorSteps` 始终持有完整步骤列表，阶段定义仅作为 `editorStages`（含 stageOrder）传给 WebStepEditor。
- 保存（`saveVersion`）直接提交 `editorSteps` 全量数组，删除 `composeFullSteps` 重组逻辑（阶段内+未分组拼回的复杂度不再需要）；步骤被删除后后端 `update_version` 已有幽灵引用清理（`prune_stage_refs_for_version`），阶段定义自动收缩。
- 删除不再使用的 `stageStepsSummary`/`stageModeTagType` 与 stage-block 样式。

## 与既有能力的配合

- 步骤上下移跨越阶段边界：移动后阶段归属不变（归属按 stepId），但阶段成员在 steps 中可能不再连续——分组头行仍显示在该阶段第一个成员前，收起时只隐藏连续成员之间的步骤……（说明：头行插入逻辑按"第一个未发射成员"判定，成员不连续时中间插入的未分组步骤会显示在头行后，不影响编辑；阶段归属调整建议仍走「阶段」编辑器）。
- 高级 JSON Tab 序列化完整步骤数组（含分组内步骤），应用后归属关系不变。

## 涉及文件

- `web/src/components/hrm/case/webcase/components/WebStepEditor.vue`（stageGroups prop、displayRows、头行渲染、下标换算）
- `web/src/components/hrm/case/webcase/styles/web-step-editor.scss`（头行样式）
- `web/src/views/hrm/configuration-task/components/VersionDrawer.vue`（完整步骤列表 + 分组元数据，删 composeFullSteps）
- 用户说明：`web/public/docs/configuration-task.md`（分组视图小节重写）

## 验证

- `npm run build:prod` 构建通过；
- web 用例管理两个使用方不传 stageGroups，走原逻辑（displayRows 直返 steps），无行为变化；
- 未做浏览器端到端实测：建议回归 ①编辑弹窗确认阶段头行展开/收起；②分组内步骤内联编辑/详情/删除/上下移正常；③保存草稿后重开显示一致；④无阶段版本显示与旧版一致；⑤web 用例编辑器回归冒烟。

## 同日补充修复（改版后两处报错）

1. **保存草稿报 `F.map is not a function`**：改版时 `saveVersion` 提交步骤误写为 `editorSteps.map(...)` 漏了 `.value`（script 中 ref 不自动解包，editorSteps 是 ref 不是数组）。修复为 `editorSteps.value.map(...)`。
2. **阶段编辑器"删除阶段+同时删除步骤"保存报"stepIds 与 stepIndexes 不一致"**：后端保存时先把 removedStepIds 从版本步骤列表**剔除**，再按剔除后的列表校验索引映射（`stage_service.py` removed_ids 处理在前、校验在后）；前端 stepIndexes 仍按完整列表计算，被删步骤之后的步骤索引全部偏大。修复：StageEditor 保存时对带 removedStepIds 的载荷按同一口径重算 stepIndexes——完整索引减去"排在自己之前的被删步骤数"。已用脚本验证前端调整后索引与后端剔除口径逐项相等。

## 剩余风险

- 头行"成员连续"假设依赖后端重排语义；用户在编辑器内把分组步骤移动到别的阶段块之间时，可能出现成员不连续，头行仍指向第一个成员，收起时未连续成员仍显示（不丢数据、不误导执行顺序，阶段归属调整以「阶段」编辑器为准）。
- span-method 跨列合并与 fixed 列在 element-plus 2.10.7 单表 sticky 实现下兼容（已核实源码），但需浏览器实测确认合并行在横向滚动时表现正常。
