<template>
  <div class="app-container">
    <MockTableQuery @select-change="handleSelectionChange" :data-type="dataType" ref="mockQueryViewRef">
      <template #table-tool>
        <el-col :span="1.5">
          <el-button
              type="primary"
              plain
              icon="Plus"
              @click="handleAdd"
              v-hasPermi="['hrm:case:add']"
          >{{ $t('hrmViews.common.add') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button
              type="danger"
              plain
              icon="Delete"
              :disabled="multiple"
              @click="handleDelete"
              v-hasPermi="['hrm:case:remove']"
          >{{ $t('hrmViews.common.delete') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button
              type="warning"
              plain
              icon="Download"
              @click="handleExport"
              v-hasPermi="['hrm:case:export']"
          >{{ $t('hrmViews.common.export') }}
          </el-button>
        </el-col>
      </template>
      <template #rulePriority="{scope}">
        <el-input v-model="scope.row.priority" @blur="linePriorityChange(scope.row)" type="number" max="999" step="1" min="1" />
      </template>
      <template #ruleStatus="{scope}">
        <TagSelector v-model:selected-value="scope.row.status"
                     :options="qtr_data_status"
                     selector-width="90px"
                     :source-data="scope.row"
                     @selectChanged="lineStatusChange"
        ></TagSelector>
      </template>
      <template #tableOperate="{scope}">
        <el-button link type="primary" icon="Histogram" @click="showHistory(scope.row)"
                   v-hasPermi="['hrm:case:history']"
                   :title="$t('hrmViews.mock.runHistory')" v-if="dataType === HrmDataTypeEnum.case">
        </el-button>
        <el-button link type="warning" icon="Edit" :loading="loading.edite" @click="handleUpdate(scope.row)"
                   v-hasPermi="['hrm:case:edit']" :title="$t('hrmViews.common.edit')">
        </el-button>
        <el-button link type="primary" icon="Tickets" @click="showResponseListDialog(scope.row)"
                   v-hasPermi="['hrm:mockManager:responseList']" :title="$t('hrmViews.mock.responseList')">
        </el-button>
        <el-button link type="warning" icon="CopyDocument" :loading="loading.copy" @click="showCopyDialog(scope.row)"
                   v-hasPermi="['hrm:case:copy']" :title="$t('hrmViews.common.copy')">
        </el-button>
        <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['hrm:case:remove']" :title="$t('hrmViews.common.delete')">
        </el-button>
      </template>
    </MockTableQuery>

    <!-- 添加或修改mock规则对话框 -->
    <MockRuleDetailDialog v-model:open-dialog="open"
                          :rule-id="editingRuleId"
                          :is-add="isAdd"
    ></MockRuleDetailDialog>
    <MockResponseListDialog
      v-model:open-dialog="openResponseListDialog"
      :rule-id="responseDialogRuleId"
      :rule-name="responseDialogRuleName"
    ></MockResponseListDialog>

    <!-- 复制mock规则对话框 -->
    <el-dialog :title="copyMockRuleInfo?.name" v-model="copyDialog" append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <!--          <el-header height="20px" border="2px" style="border-bottom-color: #97a8be;text-align: right">-->
        <!--          </el-header>-->
        <el-main style="max-height: calc(100vh - 95px);">
          <el-input :placeholder="$t('hrmViews.common.namePlaceholder')" v-model="copyMockRuleInfo.name">
            <template #suffix>
              <el-button @click="copyMockRuleHandle">{{ $t('hrmViews.common.save') }}</el-button>
            </template>
          </el-input>
        </el-main>
      </el-container>
    </el-dialog>

  </div>
</template>

<script setup>
import {getMockRule, copyMockRule, delMockRule, updateMockRule, updateMockRuleInfo} from "@/api/hrm/mock.js";
import TagSelector from "@/components/hrm/common/tag-selector.vue";
import MockRuleDetailDialog from "@/components/hrm/mock/rule_detail.vue"
import MockResponseListDialog from "@/components/hrm/mock/response_list_dialog.vue";
import { initMockRuleFormData } from "@/components/hrm/data-template.js";
import { HrmDataTypeEnum } from "@/components/hrm/enum.js";
import { ElMessage } from "element-plus";
import { useI18n } from "vue-i18n";
import MockTableQuery from "@/components/hrm/util-data-table/mock-table-query.vue";
// import JsonEditorVue from "json-editor-vue3";

const { t } = useI18n();

const {proxy} = getCurrentInstance();
const {hrm_data_type} = proxy.useDict("hrm_data_type");
const {qtr_data_status} = proxy.useDict("qtr_data_status");


const props = defineProps({
  dataType: {type: Number, default: 2},
  formRules: {
    type: Object,
    default: () => ({})
  }
});

const dataName = computed(() => {
  return t("hrmViews.mock.ruleName");
});

provide("hrm_data_type", hrm_data_type);


const mockQueryViewRef = ref(null);
const projectOptions = ref([]);
const open = ref(false);
const showSearch = ref(true);
const selectIds = ref([]);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");
const onlySelf = ref(true);
const editingRuleId = ref(null);
const isAdd = ref(false);

const runIds = ref([]);

const showHistoryDialog = ref(false);
const currentCaseInfo = ref(null);
const currentRunId = ref();
const openResponseListDialog = ref(false);
const responseDialogRuleId = ref(null);
const responseDialogRuleName = ref("");

const copyDialog = ref(false);
const copyMockRuleInfo = ref(initMockRuleFormData);

const queryParams = toRef({
  pageNum: 1,
  pageSize: 10,
  type: props.dataType,
  ruleId: undefined,
  name: undefined,
  projectId: undefined,
  moduleId: undefined,
  status: undefined,
  onlySelf: onlySelf
});

const form = ref(initMockRuleFormData);
const loading = ref({
  page: false,
  edite: false,
  run: false,
  copy: false
});

const ruleEditDialogTitle = computed(() => {
  const ruleId = form.value.ruleId ? '【' + form.value.ruleId + '】' : "";
  return title.value + '>> ' + ruleId + form.value.name;
});

function lineStatusChange(selectValue, dataSource) {
  updateMockRuleInfo({ruleId: dataSource.ruleId, status: selectValue}).then((response) => {
    ElMessage.success(t("hrmViews.common.updateSuccess"));
  }).catch(() => {
    ElMessage.error(t("hrmViews.common.updateFailed"));
  });
}

function linePriorityChange(row) {
  updateMockRuleInfo({ruleId: row.ruleId, priority: row.priority}).then((response) => {
    ElMessage.success(t("hrmViews.common.updateSuccess"));
  }).catch(() => {
    ElMessage.error(t("hrmViews.common.updateFailed"));
  });
}


/*
* 换起mock规则复制弹窗
* */
function showCopyDialog(data) {
  copyDialog.value = true;
  copyMockRuleInfo.value = structuredClone(toValue(toRaw(data)));
}

/*
* 复制mock规则
* */
function copyMockRuleHandle() {
  copyDialog.value = true;
  let data = {
    ruleId: copyMockRuleInfo.value.ruleId,
    name: copyMockRuleInfo.value.name,
  }
  copyMockRule(data).then(response => {
    ElMessage.success(t("hrmViews.mock.copySuccess"));
  }).finally(() => {
    copyDialog.value = false;
  });
}


/** 新增按钮操作 */
function handleAdd() {
  title.value = t("hrmViews.mock.addTitle", { name: dataName.value });
  editingRuleId.value = null;
  isAdd.value = true;
  form.value = JSON.parse(JSON.stringify(initMockRuleFormData));
  open.value = true;
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value.edite = true;
  isAdd.value = false;
  const ruleId = row.ruleId || selectIds.value;
  editingRuleId.value = ruleId;
  open.value = true;
  loading.value.edite = false;
  return;
  getMockRule(ruleId).then((response) => {
    if (!response.data || Object.keys(response.data).length === 0) {
      ElMessage.warning(t("hrmViews.common.notFound"));
      return;
    }
    form.value = response.data;

    title.value = t("hrmViews.mock.editTitle", { name: dataName.value });
    open.value = true;
  }).finally(() => {
    loading.value.edite = false;
  });
}

function showHistory(row) {
  const ruleId = row.ruleId || selectIds.value;
  currentCaseInfo.value = row;
  currentRunId.value = ruleId;
  showHistoryDialog.value = true;
}

/*
* 打开mock响应列表弹窗
* */
function showResponseListDialog(row) {
  responseDialogRuleId.value = row.ruleId;
  responseDialogRuleName.value = row.name;
  openResponseListDialog.value = true;
}

/** 删除按钮操作 */
function handleDelete(row) {
  let ruleIds = [];
  if (row.ruleId){
    ruleIds = [row.ruleId];
  }else {
    ruleIds = selectIds.value;
  }

  proxy.$modal.confirm(t("hrmViews.mock.deleteConfirm", { ids: ruleIds })).then(function () {
    return delMockRule({ruleIds: ruleIds});
  }).then(() => {
    if (mockQueryViewRef.value) {
      mockQueryViewRef.value.handleQuery();
    }
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

/** 导出按钮操作 */
function handleExport() {
  proxy.download("hrm/case/export", {
    ...queryParams.value
  }, `Case_${new Date().getTime()}.xlsx`);
}

/** 多选框选中数据 */
function handleSelectionChange(selection) {
  selectIds.value = selection.map(item => item.ruleId);
  single.value = selection.length !== 1;
  multiple.value = !selection.length;
}

</script>
