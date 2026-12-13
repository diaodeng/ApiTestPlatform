<script setup>
import EnvSelector from "@/components/hrm/common/env-selector.vue";
import AgentSelect from "@/components/common/AgentSelect.vue";
import {useI18n} from "vue-i18n";
import {all as getAllForwardRules} from "@/api/hrm/forward";
import {allPushConfig as getAllPushRules} from "@/api/hrm/push.js";
import {initRunConfig} from "@/components/hrm/data-template.js";

const {t} = useI18n();

const configData = defineModel('configData');
const emits = defineEmits(['update']);
const form = ref(JSON.parse(JSON.stringify(initRunConfig)));

const allForwardRules = ref([]);
const allPushRules = ref([]);

function getForwardRule() {
  getAllForwardRules().then(response => {
    allForwardRules.value = response.data;
  });
}

function getPushRule() {
  getAllPushRules().then(response => {
    allPushRules.value = response.data;
  });
}

// Agent 列表改由公共 AgentSelect 组件内部加载（全局单例），这里不再单独请求。

// watch(() => form.value.runBySort, (newValue) => {
//   if (form.value.runBySort) {
//     form.value.concurrent = 1;
//   }
// });

watch(() => configData.value, (newValue) => {
  form.value = configData.value;
}, {deep: true});


watch(() => form.value, (newValue) => {
  if (form.value.runBySort) {
    form.value.concurrent = 1;
  }
  emits('update', form.value);
}, {deep: true});

onMounted(() => {
  if (configData.value) {
    form.value = configData.value;
    console.log(form.value);
  }
  nextTick(() => {
    getForwardRule();
    getPushRule();
  });

});

const runConfigRules = ref({
  env: [{required: true, message: t('hrmWidgets.run.envRequired'), trigger: 'blur'}],
});

</script>

<template>
  <el-form :model="form" :rules="runConfigRules">

    <el-form-item :label="t('hrmWidgets.run.envLabel')" prop="env">
      <EnvSelector v-model:selected-env="form.env" selector-width="100%"></EnvSelector>
    </el-form-item>
    <el-form-item :label="t('hrmWidgets.run.reportName')">
      <el-input v-model="form.reportName" autocomplete="off" :placeholder="t('hrmWidgets.run.reportNamePlaceholder')"/>
    </el-form-item>

    <el-form-item :label="t('hrmWidgets.run.repeatNumLabel')">
      <el-input-number :min="1" controls-position="right" v-model="form.repeatNum"/>
    </el-form-item>
    <el-form-item :label="t('hrmWidgets.run.syncLabel')">
      <el-select v-model="form.isAsync" :placeholder="t('hrmWidgets.run.syncModePlaceholder')">
        <el-option :label="t('hrmWidgets.run.sync')" :value="false"/>
        <el-option :label="t('hrmWidgets.run.async')" :value="true"/>
      </el-select>
    </el-form-item>
    <el-form-item :label="t('hrmWidgets.run.concurrentLabel')">
      <el-input-number :min="1" controls-position="right" v-model="form.concurrent"
                       :placeholder="t('hrmWidgets.run.concurrentPlaceholder')" :disabled="form.runBySort"></el-input-number>
    </el-form-item>
    <el-form-item :label="t('hrmWidgets.run.logLevelLabel')">
      <el-select v-model="form.logLevel" :placeholder="t('hrmWidgets.run.logLevelPlaceholder')">
        <el-option label="DEBUG" :value="10"/>
        <el-option label="INFO" :value="20"/>
        <el-option label="WARNING" :value="30"/>
        <el-option label="ERROR" :value="40"/>
        <el-option label="CRITICAL" :value="50"/>
      </el-select>
    </el-form-item>

    <el-form-item :label="t('hrmWidgets.run.forwardLabel')">
      <div style="display: flex;flex-direction: row;flex-grow: 1">
        <el-checkbox v-model="form.forwardConfig.forward" style="margin-right: 20px"></el-checkbox>
        <el-row style="flex-grow: 1" :gutter="10">
          <el-col :span="12">
            <AgentSelect
                v-model="form.forwardConfig.agentId"
                value-type="agentId"
                :placeholder="t('hrmWidgets.run.agentPlaceholder')"
                clearable
            />
          </el-col>
          <el-col :span="12">
            <el-select multiple
                       :placeholder="t('hrmWidgets.run.forwardRulePlaceholder')"
                       v-model="form.forwardConfig.forwardRuleIds"
            >
              <el-option
                  v-for="item in allForwardRules"
                  :key="item.ruleId"
                  :label="item.ruleName"
                  :value="item.ruleId"
              />
            </el-select>
          </el-col>
        </el-row>
      </div>
    </el-form-item>

    <el-form-item :label="t('hrmWidgets.run.runBySortLabel')">
      <!--        <el-input v-model="form.push" type="checkbox"></el-input>-->
      <el-checkbox v-model="form.runBySort"></el-checkbox>
    </el-form-item>
    <el-form-item :label="t('hrmWidgets.run.notifyLabel')">
      <div style="display: flex;flex-direction: column;flex-grow: 1">

        <!--        <el-row>-->
        <!--          <el-radio-group v-model="form.push">-->
        <!--          <el-radio :value="0">不通知</el-radio>-->
        <!--          <el-radio :value="1">始终通知</el-radio>-->
        <!--          <el-radio :value="2">仅失败通知</el-radio>-->
        <!--        </el-radio-group>-->
        <!--        </el-row>-->
        <!--        <el-checkbox v-model="form.push" style="margin-right: 20px"></el-checkbox>-->
        <el-row style="flex-grow: 1" :gutter="10" >
          <el-checkbox v-model="form.push"></el-checkbox>
          <el-col :span="18" v-if="form.push">
            <el-select multiple
                       :placeholder="t('hrmWidgets.run.pushTargetPlaceholder')"
                       v-model="form.pushConfig.pushIds"
            >
              <el-option
                  v-for="item in allPushRules"
                  :key="item.pushId"
                  :label="item.name"
                  :value=item.pushId*1
              />
            </el-select>

          </el-col>

        </el-row>
        <el-row v-if="form.push">
          <el-col>
            <el-row>
              <el-col :span="5">
                <el-checkbox v-model="form.pushConfig.success.push">{{ t('hrmWidgets.run.successLabel') }}</el-checkbox>
              </el-col>
              <el-col :span="19">
                <el-radio-group v-model="form.pushConfig.success.reminder" :disabled="!form.pushConfig.success.push">
                  <el-radio :value="1">{{ t('hrmWidgets.run.mentionNone') }}</el-radio>
                  <el-radio :value="2">{{ t('hrmWidgets.run.mentionAll') }}</el-radio>
                </el-radio-group>
              </el-col>
            </el-row>
            <el-row>
              <el-col :span="5">
                <el-checkbox v-model="form.pushConfig.failed.push">{{ t('hrmWidgets.run.failedLabel') }}</el-checkbox>
              </el-col>
              <el-col :span="19">
                <el-radio-group v-model="form.pushConfig.failed.reminder" :disabled="!form.pushConfig.failed.push">
                  <el-radio :value="1">{{ t('hrmWidgets.run.mentionNone') }}</el-radio>
                  <el-radio :value="2">{{ t('hrmWidgets.run.mentionAll') }}</el-radio>
                </el-radio-group>
              </el-col>
            </el-row>
          </el-col>

        </el-row>
      </div>
    </el-form-item>


  </el-form>
</template>

<style scoped lang="scss">

</style>