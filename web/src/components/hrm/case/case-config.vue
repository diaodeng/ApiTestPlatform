<script setup>

import {inject} from "vue";
import {decompressText, compressData, Json, parseHeightValue, randomString} from "@/utils/tools.js"
import TableHeaders from "@/components/hrm/table-headers.vue";
import TableHooks from "@/components/hrm/table-hooks.vue";
import TableVariables from "@/components/hrm/table-variables.vue";
import {selectModulList} from "@/api/hrm/module.js";
import {list as listConfig, allConfig} from "@/api/hrm/config.js";
import {HrmDataTypeEnum} from "@/components/hrm/enum.js";
import {getComparator} from "@/api/hrm/case.js";
import ParamsDalog from "@/components/hrm/common/edite-table.vue";
import CaseParamsDbEditor from "@/components/hrm/case/case-params-db-editor.vue";
import {ElMessage, ElMessageBox} from "element-plus";
import {useResizeObserver} from "@vueuse/core";
import {useI18n} from "vue-i18n";

const {t} = useI18n();

const qtr_case_status = inject("qtr_case_status");

const props = defineProps({
  projectOptions: {
    type: Object,
    default: () => ([])
  },
  dataName: {
    type: String,
    default: ""
  },
  dataType: {
    type: Number,
    default: HrmDataTypeEnum.case
  },
  configContainerHeight: {
    default: 100
  }
})
// const selectConfigList = ref([]);
const selectConfigList = inject("hrm_case_config_list");
const formData = defineModel("formData", {required: true});

const activeTabName = ref("caseMessages");
// const projectOptions = ref([]);
const moduleOptions = ref([]);

const hrm_comparator_dict = inject("hrm_comparator_dict");

const parameterDialogShow = ref(false);
const uploadParameterDialogShow = ref(false);
const parameterInfo = ref({tableHeaders: [], tableDatas: []});

const loading = ref({
  initParameter: false,
  save: false,
  debug: false,
  updateData: false
});

const configContainerRef = ref();
const configContainerCurrentHeight = ref(0);

function getModuleSelect() {
  selectModulList(formData.value).then(response => {
    moduleOptions.value = response.data;
  });
}

const getVariableTabName = computed(() => {
  return props.dataType === HrmDataTypeEnum.config ? t('message.caseDetail.tabNames.vphc') : t('message.caseDetail.tabNames.vph');
})

function getConfigSelect() {
  if (props.dataType === HrmDataTypeEnum.case) {
    let data = {
      projectId: formData.value.projectId,
      moduleId: formData.value.moduleId,
      type: HrmDataTypeEnum.config
    }
    allConfig(data).then(response => {
      selectConfigList.value = response.data;
    });
  }
}

function resetModule() {
  formData.value.moduleId = undefined;
  formData.value.request.config.include.configId = null;
  // getModuleSelect();
  let projectId = "";
  if (formData.value && formData.value.projectId) {
    projectId = formData.value.projectId;
  }

  getComparator({projectId: projectId}).then(response => {
    hrm_comparator_dict.value = response.data;
  });
}

function resetConfig() {
  formData.value.request.config.include.configId = null;
  // getConfigSelect();
}

function startParameterDialog() {
  loading.value.initParameter = true;
  let parameterData = formData.value.request.config.parameters.value;
  let parameterDataObj = parameterData ? Json.parse(decompressText(parameterData)) : {};
  parameterInfo.value.tableHeaders = parameterDataObj.tableHeaders || [];
  parameterInfo.value.tableDatas = parameterDataObj.tableDatas || [];
  parameterInfo.value.tableDatas.forEach(value => {
    if (!value.__row_key) {
      value.__row_key = randomString(10);
    }
  });
  parameterDialogShow.value = true;
}

function startUploadParameterDialog() {
  if (!formData.value.caseId) {
    ElMessage.warning(t("hrmCase.params.manageDbParamsFirst"));
    return;
  }
  loading.value.initParameter = true;
  uploadParameterDialogShow.value = true;
}

function replacer(key, value) {
  // 如果值是 undefined，则返回空字符串，否则返回原始值
  return value === undefined ? "" : value;
}

function saveParameters(header, data) {
  let parameterData = {
    tableHeaders: parameterInfo.value.tableHeaders,
    tableDatas: parameterInfo.value.tableDatas
  }
  formData.value.request.config.parameters.value = compressData(JSON.stringify(parameterData, replacer));
  parameterDialogShow.value = false;
  loading.value.initParameter = false;

}

onMounted(() => {
  nextTick(() => {
    getModuleSelect();
    getConfigSelect();
    useResizeObserver(configContainerRef, (entries) => {
      const entry = entries[0]
      const {width, height} = entry?.contentRect;
      nextTick(() => {
        configContainerCurrentHeight.value = height;
      });
    });
  });

});

watch(() => formData.value.projectId, () => {
  // resetModule();
  getModuleSelect()
});

watch(() => formData.value.moduleId, () => {
  nextTick(() => {
    // resetConfig();
    getConfigSelect();
  });
});

function beforeColseDialog(done) {
  done();
  loading.value.initParameter = false;
  return;
  ElMessageBox.confirm(t("hrmCase.common.exitConfirmMessage"), t("hrmCase.common.exitConfirmTitle"), {
    type: "warning",
    cancelButtonText: t("hrmCase.common.backToSave"),
    confirmButtonText: t("hrmCase.common.continueExit")
  }).then(() => {
    done();
    loading.value.initParameter = false;
  }).catch(() => {

  });
}

const calcConfigContainerHeight = computed(() => {
  return parseHeightValue(props.configContainerHeight);

})


</script>

<template>
  <div :style="{height:calcConfigContainerHeight}" ref="configContainerRef">
    <el-tabs type="" v-model="activeTabName">
      <el-tab-pane :label="$t('message.caseDetail.tabNames.message')" name="caseMessages" lazy>
        <el-scrollbar :height="configContainerCurrentHeight - 55">
          <el-form-item :label="$t('hrmCase.form.nameField', {name: dataName})" prop="caseName">
            <el-input v-model="formData.caseName" :placeholder="$t('hrmCase.form.namePlaceholder')" clearable/>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.project')" prop="projectId">
            <el-select v-model="formData.projectId" :placeholder="$t('hrmCase.form.selectPlaceholder')" @change="resetModule">
              <el-option
                  v-for="option in projectOptions"
                  :key="option.projectId"
                  :label="option.projectName"
                  :value="option.projectId">
              </el-option>
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.module')" prop="moduleId">
            <el-select v-model="formData.moduleId" :placeholder="$t('hrmCase.form.selectPlaceholder')" @change="resetConfig">
              <el-option
                  v-for="option in moduleOptions"
                  :key="option.moduleId"
                  :label="option.moduleName"
                  :value="option.moduleId">
              </el-option>
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.optionalConfig')" v-if="dataType === HrmDataTypeEnum.case">
            <el-select v-model="formData.request.config.include.config.id"
                       :placeholder="$t('hrmCase.form.selectPlaceholder')"
                       clearable
                       filterable
            >
              <template #label="{ label, value }">
                <template v-for="item in selectConfigList">
                  <template v-if="item.caseId === value">
                    <el-tag round size="small" type="success" v-if="item.isSelf">{{ $t('hrmCase.form.tagManageable') }}</el-tag>
                    <el-tag round size="small" type="info" v-if="!item.isSelf">{{ $t('hrmCase.form.tagUsable') }}</el-tag>
                    <el-tag round size="small" type="warning" v-if="item.global">{{ $t('hrmCase.form.tagGlobal') }}</el-tag>
                    <el-tag round size="small" type="primary" v-else-if="!item.global">{{ $t('hrmCase.form.tagLocal') }}</el-tag>
                  </template>
                </template>
                {{ label }}
              </template>
              <el-option
                  v-for="option in selectConfigList"
                  :key="option.caseId"
                  :label="option.caseName"
                  :value="option.caseId">
                <template #default>
                  <el-tag round size="small" type="success" v-if="option.isSelf">{{ $t('hrmCase.form.tagManageable') }}</el-tag>
                  <el-tag round size="small" type="info" v-if="!option.isSelf">{{ $t('hrmCase.form.tagUsable') }}</el-tag>
                  <el-tag round size="small" type="warning" v-if="option.global">{{ $t('hrmCase.form.tagGlobal') }}</el-tag>
                  <el-tag round size="small" type="primary" v-else-if="!option.global">{{ $t('hrmCase.form.tagLocal') }}</el-tag>
                  {{ option.caseName }}
                </template>
              </el-option>
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.notes')" prop="notes">
            <el-input v-model="formData.notes" type="textarea" :rows="2" :placeholder="$t('hrmCase.form.notesPlaceholder')"/>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.sort')" prop="sort">
            <el-input-number v-model="formData.sort" controls-position="right" :min="0"/>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.status')" prop="status">
            <el-radio-group v-model="formData.status">
              <el-radio
                  v-for="dict in qtr_case_status"
                  :key="dict.value * 1"
                  :label="dict.label"
                  :value="dict.value * 1"
              ></el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item :label="$t('hrmCase.form.remark')" prop="remark">
            <el-input v-model="formData.remark" type="textarea" :rows="9" :placeholder="$t('hrmCase.form.remarkPlaceholder')"/>
          </el-form-item>
        </el-scrollbar>

      </el-tab-pane>
      <el-tab-pane :label="$t('message.caseDetail.tabNames.headers')" name="caseHeaders" lazy>
        <el-scrollbar :height="configContainerCurrentHeight - 55">
          <TableHeaders v-model="formData.request.config.headers"></TableHeaders>
        </el-scrollbar>

      </el-tab-pane>
      <el-tab-pane :label="getVariableTabName" name="caseVph" lazy>
        <el-scrollbar :height="configContainerCurrentHeight - 55">
          <el-card>
            <TableVariables v-model="formData.request.config.variables"
                            :tableTitle="$t('message.configTable.header.variables')"></TableVariables>
          </el-card>
          <el-card style="margin-top: 10px">
            <template v-if="dataType !== HrmDataTypeEnum.config">
              {{ $t('message.configTable.header.parameters') }}
              <el-row v-if="formData.request.config.parameters" v-loading="loading.initParameter">
                <el-select :placeholder="$t('hrmCase.form.selectPlaceholder')" style="width: 120px;" v-model="formData.request.config.parameters.type">
                  <el-option :value="3" :key="3" :label="$t('hrmCase.params.localTable')"></el-option>
                  <el-option :value="4" :key="4" :label="$t('hrmCase.params.localData')" disabled></el-option>
                  <el-option :value="1" :key="1" :label="$t('hrmCase.params.file')" disabled></el-option>
                  <el-option :value="2" :key="2" :label="$t('hrmCase.params.database')"></el-option>
                </el-select>
                <el-button @click="startParameterDialog" style="padding-left: 5px" type="primary"
                           :disabled="formData.request.config.parameters.type !== 3">{{ $t('hrmCase.common.set') }}
                </el-button>
                <el-button @click="startUploadParameterDialog" style="padding-left: 5px" type="primary"
                           :disabled="formData.request.config.parameters.type !== 2">{{ $t('hrmCase.params.uploadCsvButton') }}
                </el-button>

              </el-row>
              <el-row style="padding-bottom: 10px" v-if="formData.request.config.parameters">
                <template v-if="formData.request.config.parameters.type === 2">
                  <el-text type="primary">{{ $t('hrmCase.params.dbModeHint') }}</el-text>
                </template>
                <template v-else-if="formData.request.config.parameters.value">
                  <el-text type="success">{{ $t('hrmCase.params.localModeHint') }}</el-text>
                </template>
                <template v-else>
                  <el-text type="warning">{{ $t('hrmCase.params.noData') }}</el-text>
                </template>
              </el-row>
            </template>
          </el-card>
          <el-card  style="margin-top: 10px">
            <TableHooks v-model="formData.request.config.setup_hooks"
                        v-if="dataType !== HrmDataTypeEnum.config"
                        :table-title="$t('message.configTable.header.setup_hooks')"
                        editor-key="case-config-setup-hooks"
                        :editor-title="`${formData.caseName || $t('hrmCase.common.currentCase')} - ${$t('hrmCase.options.hooks.setup')}`"></TableHooks>
          </el-card>
          <el-card  style="margin-top: 10px">
            <TableHooks v-model="formData.request.config.teardown_hooks"
                        v-if="dataType !== HrmDataTypeEnum.config"
                        :table-title="$t('message.configTable.header.teardown_hooks')"
                        editor-key="case-config-teardown-hooks"
                        :editor-title="`${formData.caseName || $t('hrmCase.common.currentCase')} - ${$t('hrmCase.options.hooks.teardown')}`"></TableHooks>
          </el-card>


        </el-scrollbar>

      </el-tab-pane>
      <el-tab-pane :label="$t('message.caseDetail.tabNames.other')" name="caseThinktime" lazy>
        <el-row>
          <el-input
              v-model="formData.request.config.think_time.limit"
              style="max-width: 600px"
              placeholder="Please input"
          >
            <template #prepend>
              <el-switch v-model="formData.request.config.think_time.enable"
                         size="small"
              ></el-switch>
              {{ $t('message.other.thinktime') }}
            </template>
          </el-input>
        </el-row>
        <el-row style="margin-top: 5px">

          <el-input
              v-model="formData.request.config.time_out.limit"
              style="max-width: 600px"
              placeholder="Please input"
          >
            <template #prepend>
              <el-switch v-model="formData.request.config.time_out.enable"
                         size="small"
              ></el-switch>
              {{ $t('message.other.timeout') }}
            </template>
          </el-input>
        </el-row>
        <el-row style="margin-top: 5px">

          <el-input
              v-model="formData.request.config.retry.limit"
              style="max-width: 600px"
              placeholder="Please input"
          >
            <template #prepend>
              <el-switch v-model="formData.request.config.retry.enable"
                         size="small"
              ></el-switch>
              {{ $t('message.other.retry') }}
            </template>
          </el-input>
        </el-row>
      </el-tab-pane>
    </el-tabs>
    <el-dialog fullscreen :title="$t('hrmCase.params.dialogTitle', {name: formData.caseName})"
               v-model="parameterDialogShow"
               :before-close="beforeColseDialog"
               append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <el-main style="max-height: calc(100vh - 95px);">
          <ParamsDalog v-model:columns-ref="parameterInfo.tableHeaders"
                       v-model:table-datas-ref="parameterInfo.tableDatas"
                       @submit="saveParameters"
          ></ParamsDalog>
        </el-main>
      </el-container>
    </el-dialog>
  </div>

  <el-dialog fullscreen :title="$t('hrmCase.params.uploadDialogTitle', {name: formData.caseName})"
             v-model="uploadParameterDialogShow"
             :before-close="beforeColseDialog"
             append-to-body destroy-on-close>
    <el-container style="height: 100%">
      <el-main style="max-height: calc(100vh - 95px);">
        <CaseParamsDbEditor :case-id="formData.caseId" :case-name="formData.caseName" />
      </el-main>
    </el-container>
  </el-dialog>

</template>

<style scoped lang="scss">

</style>
