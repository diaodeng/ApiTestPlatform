<script setup>

import {ElMessageBox} from "element-plus";
import {addCase, getComparator, updateCase} from "@/api/hrm/case.js"
import {HrmDataTypeEnum, RunTypeEnum} from "@/components/hrm/enum.js";
import TestStep from "@/components/hrm/case/step.vue";
import CaseConfig from "@/components/hrm/case/case-config.vue";
import {listProject} from "@/api/hrm/project.js";
import {initCaseFormData} from "@/components/hrm/data-template.js";
import {allConfig} from "@/api/hrm/config.js";
import {useResizeObserver} from "@vueuse/core";
import DebugComponent from "@/components/hrm/common/debug_component.vue";
import SharedScriptEditorDialog from "@/components/hrm/common/ace-editor-plug/SharedScriptEditorDialog.vue";
import {useI18n} from "vue-i18n";

const {t} = useI18n();


const {proxy} = getCurrentInstance();
const props = defineProps({
  dataType: {type: Number, default: HrmDataTypeEnum.case},
  formRules: {
    type: Object,
    default: {}
  },
  formDatas: {type: Object, default: initCaseFormData},
  openCaseEditDialog: {type: Boolean, default: false},
  title: {type: String, default: ""}
});


const dataChange = ref(false);
const openCaseEditDialog = defineModel("openCaseEditDialog");

const formData = toRef(props.formDatas);
const projectOptions = ref([]);
const activeCaseName = ref("caseConfig")
const hrm_comparator_dict = ref({});
const selectConfigList = ref([]);
const loading = ref({
  save: false,
  debug: false,
  init: false
});
const dialogContentReady = ref(false);
const scriptEditorRef = ref();
let stopDataWatch = null;

const caseMainRef = ref();
const caseMainHeight = ref(0);

const dataName = computed(() => {
  return props.dataType === HrmDataTypeEnum.case ? t("hrmCase.common.testCase") : t("hrmCase.common.config");
});


provide("hrm_comparator_dict", hrm_comparator_dict);
provide("hrm_case_config_list", selectConfigList);
provide("hrm_script_editor", {
  openScriptEditor(payload) {
    scriptEditorRef.value?.open?.(payload);
  }
});

watch(() => props.formDatas, () => {
  formData.value = props.formDatas;
  activeCaseName.value = "caseConfig"
});


/** 提交按钮 */
function submitForm(closeDialog) {

  proxy.$refs["postRef"].validate(valid => {
    if (valid) {
      loading.value.save = true;
      let caseData = toRaw(formData.value);
      caseData = JSON.parse(JSON.stringify(caseData));
      caseData.request.config.name = caseData.caseName;
      caseData.request.config.result = {}
      caseData.type = props.dataType;
      for (let step of caseData.request.teststeps) {
        step.result = {}
      }
      if (caseData.caseId !== undefined) {
        updateCase(caseData).then(response => {
          proxy.$modal.msgSuccess(t("hrmCase.dialog.saveSuccess"));
          openCaseEditDialog.value = closeDialog;
          dataChange.value = false;
          // getList();
        }).finally(() => {
          loading.value.save = false;
        });
      } else {
        addCase(caseData).then(response => {
          proxy.$modal.msgSuccess(t("hrmCase.dialog.addSuccess"));
          formData.value.caseId = response.data.caseId;
          openCaseEditDialog.value = closeDialog;
          dataChange.value = false;
          // getList();
        }).finally(() => {
          loading.value.save = false;
        });
      }
    }
  });
}

function debugToRun(response) {
  // 按 step_id 回填调试结果；找不到对应步骤时跳过并提示，避免 find 返回 undefined 直接赋值抛 TypeError
  // （执行详情等外部来源的数据可能存在步骤缺 step_id 的情况）
  const missingStepIds = [];
  for (const step_result_key in response.data) {
    const step = formData.value.request.teststeps.find(dict => dict['step_id'] === step_result_key);
    if (step) {
      step.result = response.data[step_result_key];
    } else {
      missingStepIds.push(step_result_key);
    }
  }
  if (missingStepIds.length > 0) {
    console.warn('调试结果存在无法匹配步骤的step_id，已跳过回填：', missingStepIds);
  }
}


/** 查询项目列表 */
async function getProjectSelect() {
  await listProject({isPage: false}).then(response => {
    projectOptions.value = response.data;
  });
}

/** 表单重置 */
function reset() {
  activeCaseName.value = "caseConfig"
  // activeRequestName.value = "stepRequest"
  // activeRequestDetailName.value = "requestHeader"
  // activeTestStepName.value = 0
  // formData.value = JSON.parse(JSON.stringify(initCaseFormData));
  // formData.value.type = props.dataType
  proxy.resetForm("postRef");
}

/*
* 获取可以使用的断言方法
* */
async function getComparatorFromNetwork() {
  let data = "";
  if (formData.value && formData.value.caseId) {
    data = formData.value.caseId;
  }
  await getComparator({caseId: data}).then(response => {
    hrm_comparator_dict.value = response.data;
  });
}

/*
* 获取可以使用的配置数据（所属模块或者全局的）
* */
async function getConfigSelect() {
  if (props.dataType === HrmDataTypeEnum.case) {
    let data = {
      projectId: formData.value.projectId,
      moduleId: formData.value.moduleId,
      type: HrmDataTypeEnum.config
    }
    await allConfig(data).then(response => {
      selectConfigList.value = response.data;
    });
  }
}


async function initDialog() {
  if (loading.value.init) {
    return;
  }
  loading.value.init = true;
  dialogContentReady.value = true;
  await nextTick();
  reset();
  await Promise.all([
    getProjectSelect(),
    getConfigSelect(),
    getComparatorFromNetwork()
  ]);

  stopDataWatch?.();
  stopDataWatch = watch(() => formData.value, () => {
    dataChange.value = true;
  }, {deep: true});
  dataChange.value = false;
  loading.value.init = false;
}

watch(() => openCaseEditDialog.value, async (newValue) => {
  if (newValue) {
    await initDialog();
    return;
  }
  stopDataWatch?.();
  stopDataWatch = null;
  dataChange.value = false;
  activeCaseName.value = "caseConfig";
  dialogContentReady.value = false;
}, {immediate: true});

onBeforeUnmount(() => {
  stopDataWatch?.();
});

function beforeCloseDialog(done) {
  if (props.dataType === HrmDataTypeEnum.run_detail || !dataChange.value) {
    done();
    return;
  }

  ElMessageBox.confirm(t("hrmCase.common.exitConfirmMessage"), t("hrmCase.common.exitConfirmTitle"), {
    type: "warning",
    cancelButtonText: t("hrmCase.common.backToSave"),
    confirmButtonText: t("hrmCase.common.continueExit")
  }).then(() => {
    done();
  }).catch(() => {
  });
}

useResizeObserver(caseMainRef, (entries) => {
  const entry = entries[0];
  const {width, height} = entry.contentRect;
  nextTick(() => {
    caseMainHeight.value = height;
  });

});

</script>

<template>
  <el-dialog fullscreen :title='title'
             v-model="openCaseEditDialog"
             :before-close="beforeCloseDialog"
             append-to-body>
    <el-form v-if="dialogContentReady"
             ref="postRef"
             :model="formData"
             :rules="formRules"
             label-width="100px"
             style="height: 100%"
             v-loading="loading.init">
      <el-container style="height: 100%; overflow-y: hidden">
        <el-header height="40px" border="2px" style="border-bottom-color: #97a8be;text-align: right">
          <el-button-group>
            <div style="display: flex;flex-direction: row">
              <el-button type="success"
                         @click="submitForm(true)"
                         v-hasPermi="['hrm:case:edit']"
                         v-if="dataType !== HrmDataTypeEnum.run_detail"
                         :loading="loading.save"
              >{{ $t('hrmCase.common.save') }}
              </el-button>
              <el-button type="primary"
                         @click="submitForm(false)"
                         v-hasPermi="['hrm:case:edit']"
                         v-if="dataType !== HrmDataTypeEnum.run_detail"
                         :loading="loading.save"
              >{{ $t('hrmCase.common.saveAndBack') }}
              </el-button>
              <DebugComponent :case-data="formData"
                              :run-type="RunTypeEnum.case_debug"
                              @debug-run="debugToRun"
                              v-show="dataType !== HrmDataTypeEnum.config"
              ></DebugComponent>
            </div>
          </el-button-group>


        </el-header>
        <el-main style="height: calc(100vh - 112px); padding-top: 0;padding-bottom: 0" ref="caseMainRef">
          <CaseConfig v-model:form-data="formData"
                      :project-options="projectOptions"
                      v-if="dataType === HrmDataTypeEnum.config"
                      :data-type="dataType"
                      :data-name="dataName"
                      :config-container-height="caseMainHeight"
          ></CaseConfig>
          <el-tabs type="border-card" v-model="activeCaseName" style="height: 100%;"
                   v-else-if="dataType !== HrmDataTypeEnum.config">
            <el-tab-pane :label="$t('message.caseDetail.tabNames.configLabel')" name="caseConfig" lazy>
              <CaseConfig v-model:form-data="formData"
                          :project-options="projectOptions"
                          :data-type="dataType"
                          :config-container-height="caseMainHeight - 57"

              ></CaseConfig>
            </el-tab-pane>
            <el-tab-pane :label="$t('message.caseDetail.tabNames.stepsLabel')" name="caseSteps" lazy>
              <TestStep v-model:test-steps-data="formData.request.teststeps"
                        :steps-height="caseMainHeight - 57"
              ></TestStep>
            </el-tab-pane>
          </el-tabs>
        </el-main>
      </el-container>
    </el-form>
    <SharedScriptEditorDialog ref="scriptEditorRef" v-if="dialogContentReady"></SharedScriptEditorDialog>
  </el-dialog>
</template>

<style scoped lang="scss">

</style>
