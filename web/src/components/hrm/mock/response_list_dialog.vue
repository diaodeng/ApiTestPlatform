<template>
  <el-dialog
    v-model="openDialog"
    width="1200px"
    append-to-body
    destroy-on-close
    align-center
  >
    <template #header>
      <div class="dialog-title">
        <span>{{ t('hrmWidgets.mock.list.listTitle') }}</span>
        <el-tag type="info" effect="plain">{{ t('hrmWidgets.mock.list.ruleIdLabel') }}: {{ props.ruleId || '-' }}</el-tag>
        <el-text v-if="props.ruleName">{{ props.ruleName }}</el-text>
      </div>
    </template>

    <el-form :model="queryForm" :inline="true" class="query-form">
      <el-form-item :label="t('hrmWidgets.mock.list.responseNameLabel')">
        <el-input
          v-model="queryForm.name"
          :placeholder="t('hrmWidgets.mock.list.fuzzyPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="t('hrmWidgets.mock.list.conditionKeywordLabel')">
        <el-input
          v-model="queryForm.responseConditionKeyword"
          :placeholder="t('hrmWidgets.mock.list.conditionKeywordPlaceholder')"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="t('hrmWidgets.common.status')">
        <el-select v-model="queryForm.status" clearable :placeholder="t('hrmWidgets.common.all')" style="width: 120px">
          <el-option
            v-for="dict in qtr_data_status"
            :key="dict.value * 1"
            :label="dict.label"
            :value="dict.value * 1"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery" :loading="loading.list">{{ t('hrmWidgets.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ t('hrmWidgets.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <MockConditionEditor
      v-model="queryForm.responseCondition"
      :title="t('hrmWidgets.mock.list.advancedConditionTitle')"
      :add-button-text="t('hrmWidgets.mock.list.addFilterCondition')"
      class="advanced-condition"
      :empty-text="t('hrmWidgets.mock.list.noAdvancedCondition')"
    ></MockConditionEditor>

    <el-row :gutter="10" class="toolbar">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="openCreateDialog">{{ t('hrmWidgets.mock.list.addResponse') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          type="danger"
          plain
          icon="Delete"
          :disabled="selectedResponseIds.length === 0"
          @click="handleBatchDelete"
        >{{ t('hrmWidgets.mock.list.batchDelete') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="success" plain icon="Refresh" @click="fetchResponseList" :loading="loading.list"
        >{{ t('hrmWidgets.mock.list.refreshList') }}</el-button>
      </el-col>
    </el-row>

    <el-table
      :data="responseList"
      v-loading="loading.list"
      border
      max-height="calc(100vh - 340px)"
      @selection-change="handleSelectionChange"
    >
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="t('hrmWidgets.mock.list.responseIdLabel')" prop="ruleResponseId" width="180" />
      <el-table-column :label="t('hrmWidgets.common.name')" prop="name" min-width="180" />
      <el-table-column :label="t('hrmWidgets.common.tag')" prop="responseTag" min-width="120" />
      <el-table-column :label="t('hrmWidgets.common.priority')" width="100">
        <template #default="{ row }">
          <el-input
            v-model="row.priority"
            type="number"
            min="1"
            max="999"
            step="1"
            @blur="handlePriorityBlur(row)"
          />
        </template>
      </el-table-column>
      <el-table-column :label="t('hrmWidgets.common.status')" width="100">
        <template #default="{ row }">
          <DictTag :options="qtr_data_status" :value="row.status" />
        </template>
      </el-table-column>
      <el-table-column :label="t('hrmWidgets.mock.list.defaultResponseLabel')" width="100">
        <template #default="{ row }">
          <el-tag :type="row.isDefault ? 'success' : 'info'">{{ row.isDefault ? t('hrmWidgets.common.yes') : t('hrmWidgets.common.no') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="t('hrmWidgets.mock.list.responseConditionLabel')" min-width="360" show-overflow-tooltip>
        <template #default="{ row }">
          <div class="condition-text">{{ formatConditionText(row.responseCondition) }}</div>
        </template>
      </el-table-column>
      <el-table-column :label="t('hrmWidgets.common.updateTime')" width="170">
        <template #default="{ row }">
          <span>{{ parseTime(row.updateTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="t('hrmWidgets.common.operate')" fixed="right" width="300">
        <template #default="{ row }">
          <el-button link type="primary" icon="Edit" @click="openEditDialog(row)">{{ t('hrmWidgets.common.edit') }}</el-button>
          <el-button link type="warning" icon="CopyDocument" @click="handleCopy(row)">{{ t('hrmWidgets.common.copy') }}</el-button>
          <el-button link type="success" icon="Select" @click="setAsDefault(row)"
          >{{ t('hrmWidgets.mock.list.setDefaultLabel') }}</el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(row)">{{ t('hrmWidgets.common.delete') }}</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-dialog>

  <el-dialog
    v-model="editor.visible"
    :title="editor.isEdit ? t('hrmWidgets.mock.list.editResponseTitle') : t('hrmWidgets.mock.list.addResponseTitle')"
    width="900px"
    append-to-body
    destroy-on-close
  >
    <el-form :model="editorForm" label-width="100px" v-loading="loading.detail">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('hrmWidgets.mock.list.responseNameLabel')" required>
            <el-input v-model="editorForm.name" :placeholder="t('hrmWidgets.mock.list.responseNamePlaceholder')" />
          </el-form-item>
        </el-col>
        <el-col :span="6">
          <el-form-item :label="t('hrmWidgets.common.priority')">
            <el-input-number v-model="editorForm.priority" :min="1" :max="999" />
          </el-form-item>
        </el-col>
        <el-col :span="6">
          <el-form-item :label="t('hrmWidgets.common.status')">
            <el-select v-model="editorForm.status" style="width: 100%">
              <el-option
                v-for="dict in qtr_data_status"
                :key="dict.value * 1"
                :label="dict.label"
                :value="dict.value * 1"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('hrmWidgets.mock.list.responseTagLabel')">
        <el-input v-model="editorForm.responseTag" :placeholder="t('hrmWidgets.mock.list.tagExamplePlaceholder')" />
      </el-form-item>
      <MockResponseEditor
        v-model="editorForm"
        :show-variable-guide="false"
        :condition-title="t('hrmWidgets.mock.response.matchConditionTitle')"
        :condition-add-button-text="t('hrmWidgets.mock.condition.addCondition')"
      ></MockResponseEditor>
    </el-form>

    <template #footer>
      <el-button @click="editor.visible = false">{{ t('hrmWidgets.common.cancel') }}</el-button>
      <el-button type="primary" @click="saveResponse" :loading="loading.save">{{ t('hrmWidgets.common.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
  import { getCurrentInstance, reactive, ref, watch } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { ElMessage, ElMessageBox } from 'element-plus';
  import DictTag from '@/components/DictTag/index.vue';
  import MockConditionEditor from '@/components/hrm/mock/condition_editor.vue';
  import MockResponseEditor from '@/components/hrm/mock/response_editor.vue';
  import {
    addResponseDetail,
    copyResponseDetail,
    delResponseDetail,
    editResponseDetail,
    editResponsePriority,
    getRuleResponseDetail,
    listMockRuleResponse,
    listMockRuleResponseByCondition,
    setDefaultResponse,
  } from '@/api/hrm/mock.js';

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();
  const { qtr_data_status } = proxy.useDict('qtr_data_status');

  const props = defineProps({
    ruleId: { type: [Number, String], default: null },
    ruleName: { type: String, default: '' },
  });
  const openDialog = defineModel('openDialog', { type: Boolean, default: false });

  const queryForm = reactive({
    name: '',
    responseConditionKeyword: '',
    status: undefined,
    responseCondition: [],
  });
  const loading = reactive({
    list: false,
    save: false,
    detail: false,
  });
  const responseList = ref([]);
  const selectedResponseIds = ref([]);

  const editor = reactive({
    visible: false,
    isEdit: false,
  });
  const editorForm = reactive(createEditorForm());

  function createEditorForm() {
    return {
      ruleResponseId: null,
      ruleId: props.ruleId,
      name: '',
      responseTag: '',
      isDefault: 0,
      status: 2,
      priority: 1,
      responseCondition: [],
      statusCode: 200,
      headersTemplate: [{ key: 'Content-Type', value: 'application/json' }],
      bodyTemplate: '',
      delay: 0,
      desc: '',
    };
  }

  function normalizeResponseData(data) {
    return {
      ...createEditorForm(),
      ...(data || {}),
      ruleId: props.ruleId,
      responseCondition: normalizeArray(data?.responseCondition, []),
      headersTemplate: normalizeArray(data?.headersTemplate, []),
    };
  }

  function normalizeArray(value, fallback = []) {
    if (Array.isArray(value)) {
      return value;
    }
    if (typeof value === 'string' && value.trim()) {
      try {
        const parsed = JSON.parse(value);
        if (Array.isArray(parsed)) {
          return parsed;
        }
      } catch (e) {
        return fallback;
      }
    }
    return fallback;
  }

  function formatConditionText(conditions) {
    const conditionList = normalizeArray(conditions, []);
    if (!conditionList.length) {
      return t('hrmWidgets.mock.response.noConditionDefault');
    }
    return conditionList
      .map((item) => {
        const source = item?.source || 'query';
        const key = item?.key || '';
        const operator = item?.operator || '=';
        const value = item?.operator === 'exists' ? '' : item?.value ?? '';
        const dataType = item?.data_type || item?.dataType || 'str';
        return `${source}.${key} ${operator} ${value} (${dataType})`.trim();
      })
      .join(' && ');
  }

  async function fetchResponseList() {
    if (!props.ruleId) {
      responseList.value = [];
      return;
    }
    loading.list = true;
    try {
      const hasAdvancedCondition =
        Array.isArray(queryForm.responseCondition) && queryForm.responseCondition.length > 0;
      let rows = [];

      if (hasAdvancedCondition) {
        const response = await listMockRuleResponseByCondition({
          ruleId: props.ruleId,
          responseCondition: queryForm.responseCondition,
        });
        rows = Array.isArray(response.data) ? response.data : [];
        rows = rows.filter((item) => {
          const matchedName = queryForm.name
            ? String(item?.name || '').includes(queryForm.name)
            : true;
          const matchedStatus =
            queryForm.status !== undefined && queryForm.status !== null && queryForm.status !== ''
              ? item?.status === queryForm.status
              : true;
          const matchedKeyword = queryForm.responseConditionKeyword
            ? JSON.stringify(normalizeArray(item?.responseCondition, [])).includes(
                queryForm.responseConditionKeyword
              )
            : true;
          return matchedName && matchedStatus && matchedKeyword;
        });
      } else {
        const response = await listMockRuleResponse({
          ruleId: props.ruleId,
          name: queryForm.name || undefined,
          status: queryForm.status,
          responseConditionKeyword: queryForm.responseConditionKeyword || undefined,
        });
        rows = Array.isArray(response.data) ? response.data : [];
      }
      responseList.value = rows;
    } catch (error) {
      ElMessage.error(error?.message || t('hrmWidgets.mock.list.loadListFail'));
    } finally {
      loading.list = false;
    }
  }

  function handleSelectionChange(selection) {
    selectedResponseIds.value = selection.map((item) => item.ruleResponseId);
  }

  function handleQuery() {
    fetchResponseList();
  }

  function resetQuery() {
    queryForm.name = '';
    queryForm.status = undefined;
    queryForm.responseConditionKeyword = '';
    queryForm.responseCondition = [];
    fetchResponseList();
  }

  async function handlePriorityBlur(row) {
    if (!row?.ruleResponseId) {
      return;
    }
    const priorityValue = Number(row.priority);
    if (Number.isNaN(priorityValue) || priorityValue < 1) {
      row.priority = 1;
    }
    try {
      await editResponsePriority({
        ruleResponseId: row.ruleResponseId,
        priority: Number(row.priority),
      });
      ElMessage.success(t('hrmWidgets.mock.list.priorityUpdated'));
    } catch (error) {
      ElMessage.error(error?.message || t('hrmWidgets.mock.list.priorityUpdateFail'));
    }
  }

  function openCreateDialog() {
    editor.isEdit = false;
    Object.assign(editorForm, createEditorForm());
    editor.visible = true;
  }

  async function openEditDialog(row) {
    if (!row?.ruleResponseId) {
      return;
    }
    editor.isEdit = true;
    Object.assign(editorForm, normalizeResponseData(row));
    editor.visible = true;
    loading.detail = true;
    try {
      const response = await getRuleResponseDetail({ ruleResponseId: row.ruleResponseId });
      const rowData = response?.data || row;
      Object.assign(editorForm, normalizeResponseData(rowData));
    } catch (error) {
      ElMessage.warning(t('hrmWidgets.mock.list.loadDetailFail'));
    } finally {
      loading.detail = false;
    }
  }

  async function saveResponse() {
    if (!props.ruleId) {
      ElMessage.warning(t('hrmWidgets.mock.list.ruleIdEmpty'));
      return;
    }
    if (!editorForm.name || !editorForm.name.trim()) {
      ElMessage.warning(t('hrmWidgets.mock.list.responseNameRequired'));
      return;
    }
    const payload = JSON.parse(JSON.stringify(editorForm));
    payload.ruleId = props.ruleId;
    payload.name = payload.name.trim();
    payload.responseCondition = normalizeArray(payload.responseCondition, []);
    payload.headersTemplate = normalizeArray(payload.headersTemplate, []);

    loading.save = true;
    try {
      if (editor.isEdit && payload.ruleResponseId) {
        await editResponseDetail(payload);
        ElMessage.success(t('hrmWidgets.mock.list.responseUpdated'));
      } else {
        payload.ruleResponseId = null;
        payload.id = null;
        await addResponseDetail(payload);
        ElMessage.success(t('hrmWidgets.mock.list.responseAdded'));
      }
      editor.visible = false;
      await fetchResponseList();
    } catch (error) {
      ElMessage.error(error?.message || t('hrmWidgets.mock.list.responseSaveFail'));
    } finally {
      loading.save = false;
    }
  }

  async function handleDelete(row) {
    if (!row?.ruleResponseId) {
      return;
    }
    try {
      await ElMessageBox.confirm(t('hrmWidgets.mock.list.deleteConfirm', {name: row.name}), t('hrmWidgets.mock.list.deleteConfirmTitle'), {
        confirmButtonText: t('hrmWidgets.common.confirm'),
        cancelButtonText: t('hrmWidgets.common.cancel'),
        type: 'warning',
      });
      await delResponseDetail({ ruleResponseIds: [row.ruleResponseId] });
      ElMessage.success(t('hrmWidgets.common.deleteSuccess'));
      await fetchResponseList();
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') {
        ElMessage.error(error?.message || t('hrmWidgets.common.delete'));
      }
    }
  }

  async function handleBatchDelete() {
    if (!selectedResponseIds.value.length) {
      ElMessage.warning(t('hrmWidgets.mock.list.selectDeleteFirst'));
      return;
    }
    try {
      await ElMessageBox.confirm(t('hrmWidgets.mock.list.batchDeleteConfirm', {count: selectedResponseIds.value.length}), t('hrmWidgets.mock.list.batchDeleteTitle'), {
        confirmButtonText: t('hrmWidgets.common.confirm'),
        cancelButtonText: t('hrmWidgets.common.cancel'),
        type: 'warning',
      });
      await delResponseDetail({ ruleResponseIds: selectedResponseIds.value });
      ElMessage.success(t('hrmWidgets.mock.list.batchDeleteSuccess'));
      selectedResponseIds.value = [];
      await fetchResponseList();
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') {
        ElMessage.error(error?.message || t('hrmWidgets.mock.list.batchDelete'));
      }
    }
  }

  async function handleCopy(row) {
    if (!row?.ruleResponseId) {
      return;
    }
    try {
      const { value } = await ElMessageBox.prompt(t('hrmWidgets.mock.list.copyNamePrompt'), t('hrmWidgets.mock.list.copyTitle'), {
        confirmButtonText: t('hrmWidgets.common.confirm'),
        cancelButtonText: t('hrmWidgets.common.cancel'),
        inputValue: `${row.name}_copy`,
        inputValidator: (inputValue) => !!inputValue && !!inputValue.trim(),
        inputErrorMessage: t('hrmWidgets.mock.list.responseNameRequired'),
      });
      await copyResponseDetail({
        ruleId: props.ruleId,
        ruleResponseId: row.ruleResponseId,
        name: value.trim(),
      });
      ElMessage.success(t('hrmWidgets.mock.list.copySuccess'));
      await fetchResponseList();
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') {
        ElMessage.error(error?.message || t('hrmWidgets.mock.list.copyFail'));
      }
    }
  }

  async function setAsDefault(row) {
    if (!row?.ruleResponseId) {
      return;
    }
    try {
      await ElMessageBox.confirm(t('hrmWidgets.mock.list.setDefaultConfirm'), t('hrmWidgets.mock.list.setDefaultTitle'), {
        confirmButtonText: t('hrmWidgets.common.confirm'),
        cancelButtonText: t('hrmWidgets.common.cancel'),
        type: 'warning',
      });
      await setDefaultResponse({
        ruleId: props.ruleId,
        ruleResponseId: row.ruleResponseId,
        responseCondition: normalizeArray(row.responseCondition, []),
      });
      ElMessage.success(t('hrmWidgets.mock.list.setDefaultSuccess'));
      await fetchResponseList();
    } catch (error) {
      if (error !== 'cancel' && error !== 'close') {
        ElMessage.error(error?.message || t('hrmWidgets.mock.list.setDefaultFail'));
      }
    }
  }

  watch(
    () => openDialog.value,
    (visible) => {
      if (visible) {
        fetchResponseList();
      }
    }
  );

  watch(
    () => props.ruleId,
    () => {
      if (openDialog.value) {
        fetchResponseList();
      }
    }
  );
</script>

<style scoped>
  .dialog-title {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .query-form {
    margin-bottom: 10px;
  }

  .toolbar {
    margin-bottom: 10px;
  }

  .advanced-condition {
    margin-bottom: 10px;
  }

  .condition-text {
    white-space: pre-wrap;
    line-height: 1.4;
    color: #606266;
  }
</style>
