<template>
  <div class="web-step-editor">
    <el-tabs v-model="activeTab" class="case-editor-tabs">
      <el-tab-pane :label="t('hrmCase.webEditor.visualTab')" name="visual">
        <div class="step-table-toolbar">
          <div class="panel-title">{{ t('hrmCase.webEditor.panelTitle') }}</div>
          <div class="step-table-toolbar-actions">
            <el-button type="primary" icon="Plus" @click="addStep()">{{ t('hrmCase.webEditor.addStep') }} </el-button>
          </div>
        </div>
        <el-table
          :data="displayRows"
          border
          class="step-edit-table"
          :max-height="tableMaxHeight || undefined"
          :empty-text="t('hrmCase.webEditor.emptyText')"
          :row-class-name="getRowClassName"
          :span-method="stageGroups.length ? stageHeaderSpanMethod : undefined"
          @row-click="handleRowClick"
        >
          <el-table-column :label="t('hrmCase.webEditor.columnNo')" width="100" fixed="left">
            <template #default="scope">
              <!-- 阶段分组头行：展示展开/收起开关与阶段概要，占据整行 -->
              <div v-if="scope.row.__isStageHeader" class="stage-header-cell">
                <el-link
                  :underline="false"
                  :icon="scope.row.expanded ? 'ArrowDown' : 'ArrowRight'"
                  @click.stop="toggleStageExpand(scope.row)"
                >{{ scope.row.expanded ? t('hrmCase.webEditor.collapse') : t('hrmCase.webEditor.expand') }}</el-link>
                <el-tag :type="stageTagType(scope.row.mode)" size="small">{{ scope.row.stageName }}</el-tag>
                <span class="stage-header-mode">{{ scope.row.mode }}</span>
                <span class="stage-header-count">{{ t('hrmCase.webEditor.stepCountUnit', { count: scope.row.stepCount }) }}</span>
                <span class="stage-header-order">{{ t('hrmCase.webEditor.stageOrder', { order: scope.row.stageOrder }) }}</span>
              </div>
              <div v-else class="step-order-cell">
                <span>#{{ stepDisplayNo(scope.$index) }}</span>
                <el-switch
                  v-model="scope.row.enabled"
                  size="small"
                  inline-prompt
                  :active-text="t('hrmCase.common.on')"
                  :inactive-text="t('hrmCase.common.off')"
                  @click.stop
                />
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="t('hrmCase.webEditor.columnAction')" width="170">
            <template #default="scope">
              <div
                class="step-edit-cell"
                @click.stop="startStepCellEditing(realStepIndex(scope), 'actionType')"
              >
                <el-select
                  v-if="isStepCellEditing(realStepIndex(scope), 'actionType')"
                  v-model="scope.row.actionType"
                  filterable
                  style="width: 100%"
                  @click.stop
                  @change="
                    handleStepActionTypeChange(scope.row);
                    finishStepCellEditing();
                  "
                  @visible-change="
                    (visible) => {
                      if (!visible) finishStepCellEditing();
                    }
                  "
                >
                  <el-option
                    v-for="item in actionOptions"
                    :key="item.value"
                    :label="item.label"
                    :value="item.value"
                  />
                </el-select>
                <span v-else class="step-cell-text">
                  {{ getActionLabel(scope.row.actionType) }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="t('hrmCase.webEditor.columnStepName')" min-width="220" show-overflow-tooltip>
            <template #default="scope">
              <div
                class="step-edit-cell"
                @click.stop="startStepCellEditing(realStepIndex(scope), 'stepName')"
              >
                <el-input
                  v-if="isStepCellEditing(realStepIndex(scope), 'stepName')"
                  v-model="scope.row.stepName"
                  @click.stop
                  @blur="finishStepCellEditing"
                  :placeholder="t('hrmCase.webEditor.stepNamePlaceholder')"
                />
                <span v-else class="step-cell-text">
                  {{ scope.row.stepName || '-' }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="t('hrmCase.webEditor.columnLocator')" min-width="320" show-overflow-tooltip>
            <template #default="scope">
              <div
                class="step-edit-cell"
                @click.stop="startStepCellEditing(realStepIndex(scope), 'target')"
              >
                <template v-if="isStepCellEditing(realStepIndex(scope), 'target')">
                  <template
                    v-if="stepNeedsTarget(scope.row.actionType) && getPrimaryLocator(scope.row)"
                  >
                    <div class="step-inline-target" @click.stop>
                      <el-select
                        :model-value="getPrimaryLocator(scope.row)?.locatorType"
                        style="width: 110px"
                        @update:model-value="updatePrimaryLocatorType(scope.row, $event)"
                      >
                        <el-option
                          v-for="item in locatorTypeOptions"
                          :key="item.value"
                          :label="item.label"
                          :value="item.value"
                        />
                      </el-select>
                      <template v-if="getPrimaryLocator(scope.row)?.locatorType === 'role'">
                        <el-input
                          :model-value="getPrimaryLocator(scope.row)?.locatorValue?.role || ''"
                          :placeholder="t('hrmCase.webStepDialog.fieldRole')"
                          @update:model-value="updatePrimaryLocatorValue(scope.row, 'role', $event)"
                        />
                        <el-input
                          :model-value="getPrimaryLocator(scope.row)?.locatorValue?.name || ''"
                          :placeholder="t('hrmCase.webStepDialog.fieldName')"
                          @update:model-value="updatePrimaryLocatorValue(scope.row, 'name', $event)"
                        />
                      </template>
                      <el-input
                        v-else-if="
                          ['label', 'placeholder', 'text'].includes(
                            getPrimaryLocator(scope.row)?.locatorType
                          )
                        "
                        :model-value="getPrimaryLocator(scope.row)?.locatorValue?.text || ''"
                        :placeholder="t('hrmCase.webStepDialog.fieldTextPlaceholder')"
                        @update:model-value="updatePrimaryLocatorValue(scope.row, 'text', $event)"
                      />
                      <el-input
                        v-else-if="getPrimaryLocator(scope.row)?.locatorType === 'test_id'"
                        :model-value="getPrimaryLocator(scope.row)?.locatorValue?.testId || ''"
                        placeholder="Test ID"
                        @update:model-value="updatePrimaryLocatorValue(scope.row, 'testId', $event)"
                      />
                      <el-input
                        v-else-if="getPrimaryLocator(scope.row)?.locatorType === 'id'"
                        :model-value="getPrimaryLocator(scope.row)?.locatorValue?.id || ''"
                        :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderId')"
                        @update:model-value="updatePrimaryLocatorValue(scope.row, 'id', $event)"
                      />
                      <el-input
                        v-else-if="getPrimaryLocator(scope.row)?.locatorType === 'name'"
                        :model-value="getPrimaryLocator(scope.row)?.locatorValue?.name || ''"
                        :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderName')"
                        @update:model-value="updatePrimaryLocatorValue(scope.row, 'name', $event)"
                      />
                      <el-input
                        v-else
                        :model-value="getPrimaryLocator(scope.row)?.locatorValue?.selector || ''"
                        :placeholder="
                          getPrimaryLocator(scope.row)?.locatorType === 'xpath'
                            ? '//*[@id=&quot;login&quot;]'
                            : '.login-button'
                        "
                        @update:model-value="updatePrimaryLocatorValue(scope.row, 'selector', $event)"
                      />
                    </div>
                  </template>
                  <span v-else class="step-cell-placeholder">{{ t('hrmCase.webEditor.currentActionNoLocator') }}</span>
                </template>
                <span v-else class="step-cell-text">
                  {{ describeStepTarget(scope.row) }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="t('hrmCase.webEditor.columnParams')" min-width="260" show-overflow-tooltip>
            <template #default="scope">
              <div
                class="step-edit-cell"
                @click.stop="startStepCellEditing(realStepIndex(scope), 'params')"
              >
                <template v-if="isStepCellEditing(realStepIndex(scope), 'params')">
                  <template v-if="scope.row.actionType === 'goto'">
                    <el-input
                      v-model="scope.row.params.url"
                      @click.stop
                      @blur="finishStepCellEditing"
                      placeholder="https://example.com/path"
                    />
                  </template>
                  <template v-else-if="scope.row.actionType === 'set_window_size'">
                    <el-row :gutter="8" style="width: 100%" @click.stop>
                      <el-col :span="12">
                        <el-input-number
                          v-model="scope.row.params.width"
                          :min="1"
                          :step="100"
                          controls-position="right"
                          style="width: 100%"
                          :placeholder="t('hrmCase.webStepDialog.paramWindowWidth')"
                        />
                      </el-col>
                      <el-col :span="12">
                        <el-input-number
                          v-model="scope.row.params.height"
                          :min="1"
                          :step="100"
                          controls-position="right"
                          style="width: 100%"
                          :placeholder="t('hrmCase.webStepDialog.paramWindowHeight')"
                        />
                      </el-col>
                    </el-row>
                  </template>
                  <template v-else-if="scope.row.actionType === 'fill'">
                    <el-input
                      v-model="scope.row.params.value"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.webStepDialog.paramInput')"
                    />
                  </template>
                  <template v-else-if="scope.row.actionType === 'upload_file'">
                    <div class="upload-file-cell" @click.stop>
                      <UploadFileSourceEditor
                        :params="scope.row.params"
                        :agent-code="uploadResourceAgentCode"
                        @change="emitChange"
                      />
                    </div>
                  </template>
                  <template v-else-if="scope.row.actionType === 'press'">
                    <el-select
                      v-model="scope.row.params.key"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="t('hrmCase.webStepDialog.paramPressKey')"
                      @click.stop
                      @visible-change="
                        (visible) => {
                          if (!visible) finishStepCellEditing();
                        }
                      "
                    >
                      <el-option
                        v-for="item in keyboardKeyOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </template>
                  <template v-else-if="scope.row.actionType === 'type_text'">
                    <el-input
                      v-model="scope.row.params.text"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.hints.typeTextPlaceholder')"
                    />
                  </template>
                  <template v-else-if="scope.row.actionType === 'select_option'">
                    <el-select
                      v-model="scope.row.params.values"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      collapse-tags
                      collapse-tags-tooltip
                      style="width: 100%"
                      :placeholder="t('hrmCase.webStepDialog.paramSelectValuesPlaceholder')"
                      @click.stop
                    />
                  </template>
                  <template v-else-if="['sleep', 'wait'].includes(scope.row.actionType)">
                    <el-input-number
                      v-model="scope.row.params.waitMs"
                      :min="0"
                      :step="100"
                      controls-position="right"
                      style="width: 100%"
                    />
                  </template>
                  <template
                    v-else-if="
                      ['assert_page_contains', 'assert_page_not_contains'].includes(
                        scope.row.actionType
                      )
                    "
                  >
                    <el-input
                      v-model="scope.row.params.text"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.webStepDialog.paramPageTextPlaceholder')"
                    />
                  </template>
                  <template v-else-if="scope.row.actionType === 'assert_title_contains'">
                    <el-input
                      v-model="scope.row.params.title"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.webStepDialog.paramTitleKeyword')"
                    />
                  </template>
                  <template v-else-if="scope.row.actionType === 'assert_url_contains'">
                    <el-input
                      v-model="scope.row.params.urlPart"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.webStepDialog.paramUrlKeyword')"
                    />
                  </template>
                  <template
                    v-else-if="
                      ['assert_text_equals', 'assert_text_contains'].includes(scope.row.actionType)
                    "
                  >
                    <el-input
                      v-model="scope.row.params.expected"
                      @click.stop
                      @blur="finishStepCellEditing"
                      :placeholder="t('hrmCase.webStepDialog.expectedPlaceholder')"
                    />
                  </template>
                  <span v-else class="step-cell-placeholder">{{ t('hrmCase.webEditor.currentActionNoParams') }}</span>
                </template>
                <span v-else class="step-cell-text">
                  {{ summarizeStepParams(scope.row) }}
                </span>
              </div>
            </template>
          </el-table-column>
          <el-table-column v-if="hasEvidenceStep" :label="t('hrmCase.webEditor.columnEvidence')" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="row.actionType === 'capture_screenshot'">
                <el-tag size="small" type="info">{{ row.params?.evidenceType || 'checkpoint_screenshot' }}</el-tag>
                <el-tag v-if="row.params?.required" size="small" type="warning" class="ml4">{{ t('hrmCase.common.required') }}</el-tag>
                <span v-if="row.params?.evidenceKey" class="step-cell-text">{{ row.params.evidenceKey }}</span>
              </template>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column :label="t('hrmCase.webEditor.columnOp')" width="230" fixed="right">
            <template #default="scope">
              <div class="step-op-buttons">
                <el-button
                  link
                  type="primary"
                  icon="Plus"
                  :title="t('hrmCase.webEditor.titleInsertBefore')"
                  @click.stop="insertStep(realStepIndex(scope))"
                />
                <el-button
                  link
                  icon="Top"
                  :title="t('hrmCase.webEditor.titleMoveUp')"
                  :disabled="realStepIndex(scope) === 0"
                  @click.stop="moveStep(realStepIndex(scope), -1)"
                />
                <el-button
                  link
                  icon="Bottom"
                  :title="t('hrmCase.webEditor.titleMoveDown')"
                  :disabled="realStepIndex(scope) === steps.length - 1"
                  @click.stop="moveStep(realStepIndex(scope), 1)"
                />
                <el-button
                  link
                  type="primary"
                  icon="EditPen"
                  :title="t('hrmCase.webEditor.titleEdit')"
                  @click.stop="openStepDetailByIndex(realStepIndex(scope))"
                />
                <el-button
                  link
                  type="danger"
                  icon="Delete"
                  :title="t('hrmCase.common.delete')"
                  @click.stop="removeStep(realStepIndex(scope))"
                />
              </div>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="t('hrmCase.webEditor.jsonTab')" name="json">
        <div class="json-toolbar">
          <el-button type="primary" icon="Check" @click="handleApplyJson"
            >{{ t('hrmCase.webEditor.applyJson') }}
          </el-button>
          <el-button icon="RefreshRight" @click="syncStepsTextFromForm"
            >{{ t('hrmCase.webEditor.refreshJsonFromVisual') }}
          </el-button>
        </div>
        <AceEditor v-model:content="stepsText" lang="json" :can-set="true" height="560px" />
      </el-tab-pane>
    </el-tabs>

    <WebStepDetailDialog
      v-model="showStepDetailDialog"
      :current-step="currentStep || {}"
      :step-index="selectedStepIndex"
      :show-fingerprint="showFingerprint"
      :upload-resource-agent-code="uploadResourceAgentCode"
      @change="emitChange"
    />
  </div>
</template>

<script setup>
  import { ref, computed, onMounted } from 'vue';
  import { ElMessage } from 'element-plus';
  import { useI18n } from 'vue-i18n';
  import AceEditor from '@/components/hrm/common/ace-editor.vue';
  import WebStepDetailDialog from './WebStepDetailDialog.vue';
  import UploadFileSourceEditor from './UploadFileSourceEditor.vue';
  import { actionOptions, keyboardKeyOptions, locatorTypeOptions } from '../utils/shared.js';
  import { useStepEditorTable } from '../composables/useStepEditorTable.js';

  const { t } = useI18n();

  const props = defineProps({
    // 步骤数组：由调用方持有，组件只做原地变更（push/splice），
    // 每次变更后 emit('change') 通知调用方。
    steps: { type: Array, required: true },
    // JSON Tab 文本序列化钩子；默认直接序列化步骤数组，
    // 用例管理注入提交格式序列化（prepareStepForSubmit）。
    serializeSteps: { type: Function, default: null },
    // 上传步骤资源/目录文件选择使用的执行 Agent 编码；
    // 由配置任务版本编辑器传任务默认 Agent，Web 用例编辑器不传（隐藏来源选择）。
    uploadResourceAgentCode: { type: String, default: '' },
    // 是否在详情弹窗中显示"指纹"字段：用例管理显示（服务端落库），
    // 门店配置版本步骤不落指纹，传 false 隐藏。
    showFingerprint: { type: Boolean, default: true },
    // 表格内部滚动限高；传空值表示不限高，由外层容器（如弹窗 body）统一滚动，
    // 避免表格内滚动条与外层滚动条叠加出现两个竖向滚动条。
    tableMaxHeight: { type: [String, Number], default: 560 },
    // 阶段分组元数据（可选，仅配置任务版本编辑器传入）：按执行顺序排列的阶段定义，
    // 元素形如 { stageKey, stageName, mode, stageOrder, stepIds }。
    // 传入后表格按 steps 真实顺序渲染，每个阶段的第一个成员前插入可展开/收起的
    // 阶段头行；分组内步骤与普通步骤一样可编辑（下标换算到真实步骤序列）。
    stageGroups: { type: Array, default: () => [] },
  });

  // ---------- 阶段分组行渲染（仅 stageGroups 非空时生效） ----------
  // 展开状态按 stageKey 记录；默认全部展开，收起只隐藏表格显示，不影响步骤数据。
  const stageExpanded = ref({});

  // 阶段头行对象：显示模型，不进入 steps 数据。
  function buildStageHeaderRow(group) {
    return {
      __isStageHeader: true,
      stageKey: group.stageKey,
      stageName: group.stageName || group.stageKey,
      mode: group.mode || 'READ',
      stageOrder: group.stageOrder || 0,
      stepCount: (group.stepIds || []).length,
      expanded: stageExpanded.value[group.stageKey] !== false,
    };
  }

  // 显示行 = steps 真实顺序 + 阶段第一个成员前插入头行（阶段在 steps 中
  // 的成员按真实位置连续出现——后端保存切分时已按阶段顺序重排步骤序列）。
  // 收起时该阶段成员行隐藏（头行保留，便于重新展开）。
  const displayRows = computed(() => {
    if (!props.stageGroups.length) {
      return props.steps;
    }
    const groupByKey = new Map(props.stageGroups.map((group) => [group.stageKey, group]));
    const ownerByStepId = new Map();
    for (const group of props.stageGroups) {
      for (const stepId of group.stepIds || []) {
        ownerByStepId.set(String(stepId), group.stageKey);
      }
    }
    const headerEmitted = new Set();
    const hiddenStages = new Set(
      Object.entries(stageExpanded.value)
        .filter(([, expanded]) => expanded === false)
        .map(([stageKey]) => stageKey),
    );
    const rows = [];
    for (const step of props.steps) {
      const stepId = String(step?.stepId ?? step?.step_id ?? '');
      const stageKey = ownerByStepId.get(stepId);
      if (stageKey && !headerEmitted.has(stageKey)) {
        headerEmitted.add(stageKey);
        rows.push(buildStageHeaderRow(groupByKey.get(stageKey) || { stageKey }));
      }
      if (stageKey && hiddenStages.has(stageKey)) {
        continue;
      }
      rows.push(step);
    }
    return rows;
  });

  // 显示行下标 → steps 真实下标；阶段头行返回 -1（其操作列不会渲染步骤按钮）。
  function realStepIndex(scope) {
    if (scope.row.__isStageHeader) {
      return -1;
    }
    return props.steps.indexOf(scope.row);
  }

  // 序号列展示：始终按真实步骤顺序编号（含收起阶段内的步骤），与执行序列一致。
  function stepDisplayNo(displayIndex) {
    const row = displayRows.value[displayIndex];
    if (!row || row.__isStageHeader) {
      return '';
    }
    return props.steps.indexOf(row) + 1;
  }

  function toggleStageExpand(row) {
    stageExpanded.value = { ...stageExpanded.value, [row.stageKey]: !row.expanded };
  }

  function stageTagType(mode) {
    return { WRITE: 'danger', PREPARE_WRITE: 'warning', VERIFY: 'success' }[mode] || 'info';
  }

  // 阶段头行整行合并（从第一列跨到最后一列），并跳过其余列的行内渲染。
  // 列数固定 7 列（序号/动作/名称/定位/参数/操作 + 可选证据列），合并按当前
  // 实际列数计算：有证据列 7 列，无证据列 6 列。
  function stageHeaderSpanMethod({ row, columnIndex }) {
    if (row.__isStageHeader) {
      if (columnIndex === 0) {
        return { rowspan: 1, colspan: hasEvidenceStep.value ? 7 : 6 };
      }
      return { rowspan: 0, colspan: 0 };
    }
    return { rowspan: 1, colspan: 1 };
  }

  // 行点击与选中样式：头行只切换展开，步骤行走原选中逻辑。
  function handleRowClick(row) {
    if (row.__isStageHeader) {
      toggleStageExpand(row);
      return;
    }
    handleStepRowClick(row);
  }

  function getRowClassName({ row }) {
    if (row.__isStageHeader) {
      return 'stage-header-row';
    }
    return getStepRowClassName({ row });
  }


  const emit = defineEmits(['change']);

  function emitChange() {
    emit('change', props.steps);
  }

  const editor = useStepEditorTable({
    getSteps: () => props.steps,
    emitChange,
    serializeSteps: props.serializeSteps || undefined,
  });

  // 顶层解构：模板中的 ref 自动解包，函数直接可用。
  const {
    activeTab,
    selectedStepIndex,
    stepsText,
    showStepDetailDialog,
    currentStep,
    syncStepsTextFromForm,
    applyStepsTextToForm,
    getActionLabel,
    startStepCellEditing,
    finishStepCellEditing,
    isStepCellEditing,
    handleStepRowClick,
    getStepRowClassName,
    openStepDetailByIndex,
    addStep,
    insertStep,
    removeStep,
    moveStep,
    handleStepActionTypeChange,
    getPrimaryLocator,
    updatePrimaryLocatorType,
    updatePrimaryLocatorValue,
    summarizeStepParams,
    describeStepTarget,
    stepNeedsTarget,
    resetUi,
    watchSteps,
  } = editor;

  // 存在截图步骤时展示证据列，与门店配置版本编辑器保持一致。
  const hasEvidenceStep = computed(() => props.steps.some((step) => step.actionType === 'capture_screenshot'));

  // 上传步骤"文件来源"交互已抽到 UploadFileSourceEditor 公共组件：
  // 表格单元格与步骤详情弹窗共用同一套资源/目录选择与样本展示逻辑。

  function handleApplyJson() {
    const result = applyStepsTextToForm(true);
    if (!result.ok) {
      ElMessage.error(result.message);
      return;
    }
    if (result.success) {
      ElMessage.success(result.message);
    }
    emitChange();
  }

  onMounted(() => {
    watchSteps();
    syncStepsTextFromForm();
  });

  /**
   * 保存前由调用方调用：若当前在 JSON Tab，把 JSON 文本应用回步骤数组。
   * 应用失败时提示并返回 false，调用方应中止保存。
   * @returns {boolean}
   */
  function flush() {
    if (editor.flushJsonToSteps()) {
      return true;
    }
    ElMessage.error(t('hrmCase.webEditor.flushFailed'));
    return false;
  }

  defineExpose({
    flush,
    resetUi,
    syncStepsTextFromForm,
  });
</script>

<style scoped lang="scss">
  @import '../styles/web-step-editor.scss';
</style>
