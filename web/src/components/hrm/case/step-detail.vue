<script setup>
import {CaseStepTypeEnum} from "@/components/hrm/enum";
import TableHooks from "@/components/hrm/table-hooks.vue";
import TableVariables from "@/components/hrm/table-variables.vue";
import TableValidate from "@/components/hrm/table-validate.vue";
import TableExtract from "@/components/hrm/table-extract.vue";
import {initRequestData, initStepData, initWebsocketData} from "@/components/hrm/data-template.js";
import StepRequest from "@/components/hrm/case/step-request.vue"
import StepWebsocket from "@/components/hrm/case/step-websocket.vue"

const currentStepDataRef = defineModel("stepData", {required: true});
const loading = defineModel('loading');
const props = defineProps({tabsHeight: {type: Number}});
const activeRequestName = ref("stepRequest");
watch(() => currentStepDataRef.value, async (newData) => {
  await nextTick();
  loading.value = false;
});


const httpStepData = computed({
  get() {
    if (currentStepDataRef.value && currentStepDataRef.value.step_type === CaseStepTypeEnum.http) {
      return currentStepDataRef.value;
    } else {
      const stepData = JSON.parse(JSON.stringify(initStepData));
      stepData.request = JSON.parse(JSON.stringify(initRequestData));
      return stepData;
    }
  },
  set(newValue) {
  }

});

const websocketStepData = computed({
  get() {
    if (currentStepDataRef.value && currentStepDataRef.value.step_type === CaseStepTypeEnum.websocket) {
      return currentStepDataRef.value;
    } else {

      const stepData = JSON.parse(JSON.stringify(initStepData));
      stepData.request = JSON.parse(JSON.stringify(initWebsocketData));
      return stepData;
    }
  },
  set(newValue) {
  }

});

</script>

<template>
  <el-tabs type="" v-model="activeRequestName">
    <el-tab-pane :label="$t('message.caseDetail.tabNames.request_base')" name="stepRunCondition" lazy>
      <div>
        <div>
          <el-text style="font-weight: bold">{{ $t('hrmCase.stepDetail.runSwitch') }}</el-text>
          <el-switch v-model="currentStepDataRef.run_condition.isRunInfo.enable"
                     inline-prompt
                     :active-text="$t('hrmCase.common.enable')"
                     :inactive-text="$t('hrmCase.common.disable')"
          ></el-switch>
        </div>
        <div>
          <el-input v-model="currentStepDataRef.run_condition.isRunInfo.conditionSource">
            <template #prepend>{{ $t('hrmCase.stepDetail.conditionLabel') }}</template>
          </el-input>
        </div>
      </div>
      <div style="margin-top: 10px">
        <div>
          <el-text style="font-weight: bold">{{ $t('hrmCase.stepDetail.loopSwitch') }}</el-text>
          <el-switch v-model="currentStepDataRef.run_condition.loopRunInfo.enable"
                     inline-prompt
                     :active-text="$t('hrmCase.common.enable')"
                     :inactive-text="$t('hrmCase.common.disable')"
          ></el-switch>
        </div>

        <div style="margin-bottom: 10px">

          <el-input v-model="currentStepDataRef.run_condition.loopRunInfo.conditionSource">
            <template #prepend>{{ $t('hrmCase.stepDetail.loopConditionLabel') }}</template>
          </el-input>
        </div>
        <div>
          <el-input v-model="currentStepDataRef.run_condition.loopRunInfo.loopVar">
            <template #prepend>{{ $t('hrmCase.stepDetail.loopVarLabel') }}</template>
          </el-input>
        </div>
      </div>
    </el-tab-pane>
    <el-tab-pane :label="$t('message.caseDetail.tabNames.request')" name="stepRequest" lazy>
      <StepRequest v-model:step-detail-data="httpStepData"
                   :request-container-height="tabsHeight - 5"
                   v-if="currentStepDataRef.step_type === CaseStepTypeEnum.http"
      ></StepRequest>
      <StepWebsocket v-model:step-detail-data="websocketStepData"
                     :step-container-height="tabsHeight - 5"
                     v-else-if="currentStepDataRef.step_type === CaseStepTypeEnum.websocket"
      ></StepWebsocket>

    </el-tab-pane>
    <el-tab-pane :label="$t('message.caseDetail.tabNames.ev')" name="stepEv" lazy>
      <el-scrollbar :max-height="tabsHeight-55">
        <el-card>
          <TableExtract v-model="currentStepDataRef.extract"
                      :table-title="$t('message.configTable.header.extract')"></TableExtract>
        </el-card>
        <el-card style="margin-top: 10px">
          <TableValidate v-model="currentStepDataRef.validate"
                       :table-title="$t('message.configTable.header.validate')"></TableValidate>
        </el-card>
      </el-scrollbar>
    </el-tab-pane>
    <el-tab-pane :label="$t('message.caseDetail.tabNames.vh')" name="stepVh" lazy
                 :class="['step-variables-hooks-stepVh' + currentStepDataRef.step_id]">
      <el-scrollbar :max-height="tabsHeight-55">
        <el-card>
          <TableVariables v-model="currentStepDataRef.variables"
                          :table-title="$t('message.configTable.header.variables')"
          ></TableVariables>
        </el-card>
        <el-card style="margin-top: 10px">
          <TableHooks v-model="currentStepDataRef.setup_hooks"
                      :table-title="$t('message.configTable.header.setup_hooks')"
                      :editor-key="`step-${currentStepDataRef.step_id}-setup-hooks`"
                      :editor-title="`${currentStepDataRef.name || currentStepDataRef.step_id || $t('hrmCase.common.currentStep')} - ${$t('hrmCase.options.hooks.setup')}`"></TableHooks>
        </el-card>
        <el-card style="margin-top: 10px">
          <TableHooks v-model="currentStepDataRef.teardown_hooks"
                      :table-title="$t('message.configTable.header.teardown_hooks')"
                      :editor-key="`step-${currentStepDataRef.step_id}-teardown-hooks`"
                      :editor-title="`${currentStepDataRef.name || currentStepDataRef.step_id || $t('hrmCase.common.currentStep')} - ${$t('hrmCase.options.hooks.teardown')}`"></TableHooks>
        </el-card>
      </el-scrollbar>
    </el-tab-pane>
    <el-tab-pane :label="$t('message.caseDetail.tabNames.other')" name="stepThinktime" lazy>
      <el-row>
        <el-input
            v-model="currentStepDataRef.think_time.limit"
            style="max-width: 600px"
            placeholder="Please input"
        >
          <template #prepend>
            <el-switch v-model="currentStepDataRef.think_time.enable"
                       size="small"
            ></el-switch>
            {{ $t('message.other.thinktime') }}
          </template>
        </el-input>
      </el-row>
      <el-row style="margin-top: 5px">

        <el-input
            v-model="currentStepDataRef.time_out.limit"
            style="max-width: 600px"
            placeholder="Please input"
        >
          <template #prepend>
            <el-switch v-model="currentStepDataRef.time_out.enable"
                       size="small"
            ></el-switch>
            {{ $t('message.other.timeout') }}
          </template>
        </el-input>
      </el-row>
      <el-row style="margin-top: 5px">

        <el-input
            v-model="currentStepDataRef.retry.limit"
            style="max-width: 600px"
            placeholder="Please input"
        >
          <template #prepend>
            <el-switch v-model="currentStepDataRef.retry.enable"
                       size="small"
            ></el-switch>
            {{ $t('message.other.retry') }}
          </template>
        </el-input>
      </el-row>
    </el-tab-pane>
  </el-tabs>
</template>

<style scoped lang="scss">

</style>
