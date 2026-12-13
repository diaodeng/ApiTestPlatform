<template>
  <div class="app-container">
    <CaseTableQuery @select-change="handleSelectionChange" :data-type="dataType" ref="caseQueryViewRef">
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
              type="success"
              plain
              icon="Edit"
              :disabled="single"
              @click="handleUpdate"
              v-hasPermi="['hrm:case:edit']"
          >{{ $t('hrmViews.common.edit') }}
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
        <el-col :span="1.5">
          <el-button type="warning"
                     icon="CaretRight"
                     @click="runTest"
                     v-hasPermi="['hrm:case:run']"
                     :title="$t('hrmViews.common.run')"
                     v-if="dataType === HrmDataTypeEnum.case"
                     :disabled="multiple"
          >
            {{ $t('hrmViews.common.run') }}
          </el-button>
        </el-col>
      </template>
      <template #caseStatus="{scope}">
        <TagSelector v-model:selected-value="scope.row.status"
                     :options="qtr_case_status"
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
        <el-button link type="warning" icon="CaretRight" :loading="loading.run" @click="runTest(scope.row)"
                   v-hasPermi="['hrm:case:run']" :title="$t('hrmViews.common.run')" v-if="dataType === HrmDataTypeEnum.case">
        </el-button>
        <el-button link type="warning" icon="CopyDocument" :loading="loading.copy" @click="showCopyDialog(scope.row)"
                   v-hasPermi="['hrm:case:copy']" :title="$t('hrmViews.common.copy')">
        </el-button>
        <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['hrm:case:remove']" :title="$t('hrmViews.common.delete')">
        </el-button>
      </template>
    </CaseTableQuery>

    <!-- 添加或修改用例对话框 -->
    <CaseEditDialog :form-datas="form"
                    :data-type="dataType"
                    :form-rules="mergedFormRules"
                    v-model:open-case-edit-dialog="open"
                    :title=caseEditDialogTitle

    ></CaseEditDialog>

    <!-- 用例执行历史对话框 -->
    <el-dialog fullscreen :title="'【' + currentCaseInfo?.caseId + '】' + currentCaseInfo?.caseName"
               v-model="showHistoryDialog" append-to-body
               v-if="dataType===HrmDataTypeEnum.case" destroy-on-close>
      <el-container style="height: 100%">
        <!--          <el-header height="20px" border="2px" style="border-bottom-color: #97a8be;text-align: right">-->
        <!--          </el-header>-->
        <el-main style="max-height: calc(100vh - 95px);">
          <RunDetail :run-id="currentRunId" :view-type="runDetailViewTypeEnum.case"></RunDetail>
        </el-main>
      </el-container>
    </el-dialog>

    <!-- 复制用例对话框 -->
    <el-dialog :title="copyCaseInfo?.caseName" v-model="copyDialog" append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <!--          <el-header height="20px" border="2px" style="border-bottom-color: #97a8be;text-align: right">-->
        <!--          </el-header>-->
        <el-main style="max-height: calc(100vh - 95px);">
          <el-input :placeholder="$t('hrmViews.case.namePlaceholder')" v-model="copyCaseInfo.caseName">
            <template #suffix>
              <el-button @click="copyCaseHandle">{{ $t('hrmViews.common.save') }}</el-button>
            </template>
          </el-input>
        </el-main>
      </el-container>
    </el-dialog>

    <!-- 运行用例对话框 -->
    <RunDialog v-model:dialog-visible="runDialogShow" :run-type="RunTypeEnum.case" :run-ids="runIds"></RunDialog>
  </div>
</template>

<script setup>
import {changeCaseStatus, copyCase, delCase, getCase, listCase} from "@/api/hrm/case";
import TagSelector from "@/components/hrm/common/tag-selector.vue";
import CaseEditDialog from "@/components/hrm/case/case-edit-dialog.vue"
import {initCaseFormData} from "@/components/hrm/data-template.js";
import RunDetail from '@/components/hrm/common/run/run-detail.vue';
import RunDialog from '@/components/hrm/common/run/run_dialog.vue';
import {HrmDataTypeEnum, runDetailViewTypeEnum, RunTypeEnum} from "@/components/hrm/enum.js";
import {ElMessage, ElMessageBox} from "element-plus";
import { useI18n } from "vue-i18n";
import CaseTableQuery from "@/components/hrm/util-data-table/case-table-query.vue";
// import JsonEditorVue from "json-editor-vue3";

const { t } = useI18n();

const {proxy} = getCurrentInstance();
const {sys_normal_disable} = proxy.useDict("sys_normal_disable");
const {hrm_data_type} = proxy.useDict("hrm_data_type");
const {qtr_case_status} = proxy.useDict("qtr_case_status");

// 校验规则改为 computed：defineProps 的 default 不能引用本地声明的变量（t），
// 因此 props.formRules 不再提供带文案的默认值，文案统一在下方 computed 中用 t() 生成。
const props = defineProps({
  dataType: {type: Number, default: HrmDataTypeEnum.case},
  formRules: {
    type: Object,
    default: () => ({})
  }
});

// 用例表单校验规则（响应式，语言切换时同步更新）。
const caseFormRules = computed(() => ({
  caseName: [{required: true, message: t("hrmViews.case.nameRequired"), trigger: "blur"}],
  projectId: [{required: true, message: t("hrmViews.mock.projectRequired"), trigger: "blur"}],
  moduleId: [{required: true, message: t("hrmViews.mock.moduleRequired"), trigger: "blur"}]
}));

// 对外暴露的规则：优先使用父组件传入的 formRules，否则回退到内置 computed 规则。
const mergedFormRules = computed(() => {
  return props.formRules && Object.keys(props.formRules).length ? props.formRules : caseFormRules.value;
});

const dataName = computed(() => {
  return props.dataType === HrmDataTypeEnum.case ? t("hrmViews.case.caseName") : t("hrmViews.case.configName");
});

provide("hrm_data_type", hrm_data_type);
provide('sys_normal_disable', sys_normal_disable);
provide('qtr_case_status', qtr_case_status);

const caseQueryViewRef = ref(null);
const projectOptions = ref([]);
const open = ref(false);
// const loading = ref(true);
const showSearch = ref(true);
const selectIds = ref([]);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");
const onlySelf = ref(true);

const runDialogShow = ref(false);
const runIds = ref([]);

const showHistoryDialog = ref(false);
const currentCaseInfo = ref(null);
const currentRunId = ref();

const copyDialog = ref(false);
const copyCaseInfo = ref(initCaseFormData);

const queryParams = toRef({
  pageNum: 1,
  pageSize: 10,
  type: props.dataType,
  caseId: undefined,
  caseName: undefined,
  projectId: undefined,
  moduleId: undefined,
  status: undefined,
  onlySelf: onlySelf
});

const form = ref(initCaseFormData);
const loading = ref({
  page: false,
  edite: false,
  run: false,
  copy: false
});

const caseEditDialogTitle = computed(() => {
  const caseId = form.value.caseId ? '【' + form.value.caseId + '】' : "";
  return title.value + '>> ' + caseId + form.value.caseName;
});

function lineStatusChange(selectValue, dataSource) {
  changeCaseStatus({caseId: dataSource.caseId, status: selectValue}).then((response) => {
    ElMessage.success(t("hrmViews.common.updateSuccess"));
  }).catch(() => {
    ElMessage.error(t("hrmViews.common.updateFailed"));
  });
}

/*
* 行执行用例
* **/
function runTest(row) {
  if (row && "caseId" in row && row.caseId) {
    runIds.value = [row.caseId];
  }else {
    runIds.value = selectIds.value;
  }

  if (!runIds.value || runIds.value.length === 0) {
    ElMessageBox.alert(t('hrmViews.case.selectToRun'), t('hrmViews.common.notice'), {type: "warning"});
    return;
  }
  runDialogShow.value = true;
}

/*
* 换起用例复制弹窗
* */
function showCopyDialog(data) {
  copyDialog.value = true;
  copyCaseInfo.value = structuredClone(toValue(toRaw(data)));
}

/*
* 复制用例
* */
function copyCaseHandle() {
  copyDialog.value = true;
  let data = {
    caseId: copyCaseInfo.value.caseId,
    caseName: copyCaseInfo.value.caseName,
  }
  copyCase(data).then(response => {
    ElMessage.success(t("hrmViews.mock.copySuccess"));
  }).finally(() => {
    copyDialog.value = false;
  });
}

/** 新增按钮操作 */
function handleAdd() {
  title.value = t("hrmViews.mock.addTitle", { name: dataName.value });
  form.value = JSON.parse(JSON.stringify(initCaseFormData));
  open.value = true;
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value.edite = true;
  const caseId = row.caseId || selectIds.value;
  getCase(caseId).then((response) => {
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
  const caseId = row.caseId || selectIds.value;
  currentCaseInfo.value = row;
  currentRunId.value = caseId;
  showHistoryDialog.value = true;
}

/** 删除按钮操作 */
function handleDelete(row) {
  const caseIds = row.caseId || selectIds.value;
  proxy.$modal.confirm(t("hrmViews.mock.deleteConfirm", { ids: caseIds })).then(function () {
    return delCase(caseIds);
  }).then(() => {
    if (caseQueryViewRef.value){
      caseQueryViewRef.value.handleQuery();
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
  selectIds.value = selection.map(item => item.caseId);
  single.value = selection.length !== 1;
  multiple.value = !selection.length;
}

</script>
