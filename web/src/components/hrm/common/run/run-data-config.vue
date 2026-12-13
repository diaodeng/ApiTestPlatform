<script setup>
/*
* 获取测试执行的数据id和类型
* */
import {useI18n} from "vue-i18n";
import {RunTypeEnum} from "@/components/hrm/enum.js";
import CaseTableQuery from "@/components/hrm/util-data-table/case-table-query.vue";
import ModuleTableQuery from "@/components/hrm/util-data-table/module-table-query.vue";
import ProjectTableQuery from "@/components/hrm/util-data-table/project-table-query.vue";
import SuiteTableQuery from "@/components/qtr/util-data-table/suite-table-query.vue";

const runType = defineModel("runType", {default: RunTypeEnum.case});
const runIds = defineModel("runIds", {default: []});
// const runType = ref(RunTypeEnum.case);
const dialogVisible = ref(false);
const caseDataDialog = ref(false);
const {t} = useI18n();

const dataTableRef = ref(null);
const tipsContent = computed(() => {
  return runIds.value ? runIds.value.join(",") : "";
});

const dialogTitle = computed(() => {
  if (runType.value === RunTypeEnum.case) {
    return t('hrmWidgets.runData.configCaseData');
  } else if (runType.value === RunTypeEnum.module) {
    return t('hrmWidgets.runData.configModuleData');
  } else if (runType.value === RunTypeEnum.project) {
    return t('hrmWidgets.runData.configProjectData');
  } else if (runType.value === RunTypeEnum.suite) {
    return t('hrmWidgets.runData.configSuiteData');
  }
  return ""
});

function changeType() {
  runIds.value = [];
  // if (runIds.value && runIds.value.length > 0){
  //   dialogVisible.value = true;
  // }
}

function selectChangeHandle(selected) {
  runIds.value = selected.map(item => item.suiteId);
}

function dataChange() {
  runIds.value = dataTableRef.value.getSelectedIds();
  caseDataDialog.value = false;
}

</script>

<template>
  <el-dialog
      v-model="dialogVisible"
      :title="t('hrmWidgets.runData.typeChangeTitle')"
      width="500"
  >
    <span>{{ t('hrmWidgets.runData.typeChangeTip') }}</span>
    <template #footer>
      <div class="dialog-footer">
        <el-button @click="dialogVisible = false">{{ t('hrmWidgets.common.cancel') }}</el-button>
        <el-button type="primary" @click="dialogVisible = false">
          {{ t('hrmWidgets.common.confirm') }}
        </el-button>
      </div>
    </template>
  </el-dialog>
  <el-radio-group v-model="runType" @change="changeType">
    <el-radio :value="RunTypeEnum.case">{{ t('hrmWidgets.runData.case') }}</el-radio>
    <el-radio :value="RunTypeEnum.module">{{ t('hrmWidgets.runData.module') }}</el-radio>
    <el-radio :value="RunTypeEnum.project">{{ t('hrmWidgets.runData.project') }}</el-radio>
    <el-radio :value="RunTypeEnum.suite">{{ t('hrmWidgets.runData.suite') }}</el-radio>
  </el-radio-group>
  <el-tooltip
      class="box-item"
      effect="dark"
      :content="tipsContent"
      placement="top-start"
  >
    <el-button style="margin-left: 10px" round type="success" @click="()=>{caseDataDialog=true}">{{ t('hrmWidgets.runData.configData') }}</el-button>
  </el-tooltip>

  <el-dialog v-model="caseDataDialog"
             :title="dialogTitle"
             width="90%"
             destroy-on-close>
    <template v-if="runType === RunTypeEnum.case">
      <CaseTableQuery ref="dataTableRef" :checked-ids="runIds"></CaseTableQuery>
    </template>
    <template v-else-if="runType === RunTypeEnum.module">
      <ModuleTableQuery ref="dataTableRef" :checked-ids="runIds"></ModuleTableQuery>
    </template>
    <template v-else-if="runType === RunTypeEnum.project">
      <ProjectTableQuery ref="dataTableRef" :checked-ids="runIds"></ProjectTableQuery>
    </template>
    <template v-else-if="runType === RunTypeEnum.suite">
      <SuiteTableQuery ref="dataTableRef" :checked-ids="runIds"></SuiteTableQuery>
    </template>
    <template #footer>
      <div class="dialog-footer">
        <el-button type="primary" @click="dataChange">{{ t('hrmWidgets.common.confirm') }}</el-button>
      </div>
    </template>
  </el-dialog>

</template>

<style scoped lang="scss">
</style>