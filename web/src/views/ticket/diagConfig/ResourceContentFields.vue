<script setup>
  /** 资源类型专属控件，所有值由上层表单管理；未显示的字段不主动清空。 */
  import { computed } from 'vue';
  import FormFieldHelp from '@/components/common/FormFieldHelp.vue';
  import PlaybookStepsEditor from './PlaybookStepsEditor.vue';

  const props = defineProps({ form: { type: Object, required: true }, appCodeOptions: { type: Array, default: () => [] } });
  const type = computed(() => props.form.resourceType);
  const db = computed(() => ['database', 'sqlite'].includes(type.value));
</script>

<template>
  <div>
    <el-row :gutter="12">
      <el-col v-if="type === 'backend_app'" :xs="24" :sm="12">
        <el-form-item :label="$t('diagConfig.resourceFields.appCode')" required>
          <div class="control-with-help">
            <el-select v-model="form.appCode" filterable allow-create default-first-option :placeholder="$t('diagConfig.resourceFields.appCodePlaceholder')" style="flex: 1; min-width: 0">
              <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <FormFieldHelp :content="$t('diagConfig.resourceFields.appCodeHelp')" />
          </div>
        </el-form-item>
      </el-col>
      <el-col v-if="db" :xs="24" :sm="12">
        <el-form-item :label="$t('diagConfig.resourceFields.dbKey')" required>
          <el-input v-model="form.dbKey" :placeholder="$t('diagConfig.resourceFields.dbKeyPlaceholder')" />
        </el-form-item>
      </el-col>
      <el-col v-if="type === 'identifier'" :xs="24" :sm="12">
        <el-form-item :label="$t('diagConfig.resourceFields.identifierName')" required><el-input v-model="form.name" :placeholder="$t('diagConfig.resourceFields.identifierNamePlaceholder')" /></el-form-item>
      </el-col>
      <el-col v-if="type === 'code_repo'" :xs="24" :sm="12">
        <el-form-item :label="$t('diagConfig.resourceFields.relatedApp')">
          <div class="control-with-help">
            <el-select v-model="form.appCode" filterable allow-create clearable default-first-option :placeholder="$t('diagConfig.resourceFields.relatedAppPlaceholder')" style="flex: 1; min-width: 0">
              <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <FormFieldHelp :content="$t('diagConfig.resourceFields.relatedAppHelp')" />
          </div>
        </el-form-item>
      </el-col>
    </el-row>
    <el-form-item v-if="type === 'database'" :label="$t('diagConfig.resourceFields.dbKind')">
      <el-select v-model="form.dbKind" :placeholder="$t('diagConfig.resourceFields.dbKindPlaceholder')" style="width: 100%">
        <el-option :label="$t('diagConfig.resourceFields.dbKindReadonlyMysql')" value="readonly_mysql" />
        <el-option :label="$t('diagConfig.resourceFields.dbKindSqliteSnapshot')" value="sqlite_snapshot" />
      </el-select>
    </el-form-item>
    <template v-if="type === 'code_repo'">
      <el-form-item :label="$t('diagConfig.resourceFields.gitUrl')"><el-input v-model="form.repoUrl" :placeholder="$t('diagConfig.resourceFields.gitUrlPlaceholder')" /></el-form-item>
      <el-form-item :label="$t('diagConfig.resourceFields.defaultBranch')"><el-input v-model="form.defaultBranch" :placeholder="$t('diagConfig.resourceFields.defaultBranchPlaceholder')" /></el-form-item>
      <el-form-item :label="$t('diagConfig.resourceFields.repoPurpose')"><el-input v-model="form.purpose" :placeholder="$t('diagConfig.resourceFields.repoPurposePlaceholder')" /></el-form-item>
      <el-alert type="warning" :closable="false" show-icon :title="$t('diagConfig.resourceFields.repoFactAlert')" style="margin-bottom: 12px" />
    </template>
    <el-form-item v-if="type === 'playbook'" :label="$t('diagConfig.resourceFields.appliesTo')"><el-input v-model="form.appliesTo" :placeholder="$t('diagConfig.resourceFields.appliesToPlaceholder')" /></el-form-item>
    <el-form-item v-if="type === 'playbook'" :label="$t('diagConfig.resourceFields.steps')"><PlaybookStepsEditor v-model="form.steps" /></el-form-item>
    <el-form-item :label="$t('diagConfig.resourceFields.description')"><el-input v-model="form.description" type="textarea" :rows="2" :placeholder="$t('diagConfig.resourceFields.descriptionPlaceholder')" /></el-form-item>
    <el-form-item v-if="type === 'backend_app'" :label="$t('diagConfig.resourceFields.logPaths')"><el-input v-model="form.defaultLogPathsText" type="textarea" :rows="2" :placeholder="$t('diagConfig.resourceFields.logPathsPlaceholder')" /></el-form-item>
    <el-row v-if="type === 'pos_log_profile'" :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('ticketPages.logPullRecord.table.dataType')"><el-radio-group v-model="form.commandDataType"><el-radio :value="1">{{ $t('ticketPages.logPull.dataType.log') }}</el-radio><el-radio :value="2">{{ $t('ticketPages.logPull.dataType.db') }}</el-radio></el-radio-group></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.resourceFields.defaultWindow')"><el-input-number v-model="form.defaultWindowMinutes" :min="5" :max="1440" controls-position="right" /><span class="form-tip">{{ $t('diagConfig.resourceFields.minutes') }}</span></el-form-item></el-col>
    </el-row>
    <el-form-item v-if="type === 'pos_log_profile'" :label="$t('diagConfig.resourceFields.extractHints')"><el-input v-model="form.extractHintsText" type="textarea" :rows="2" :placeholder="$t('diagConfig.resourceFields.extractHintsPlaceholder')" /></el-form-item>
    <el-form-item v-if="db || type === 'backend_app'" :label="$t('diagConfig.resourceFields.accessDesc')"><el-input v-model="form.accessDesc" :placeholder="$t('diagConfig.resourceFields.accessDescPlaceholder')" /></el-form-item>
    <el-form-item :label="$t('diagConfig.resourceFields.resourceKey')"><el-input v-model="form.resourceKey" :placeholder="$t('diagConfig.resourceFields.resourceKeyPlaceholder')" /></el-form-item>
  </div>
</template>

<style scoped>
  .control-with-help { display: flex; align-items: center; gap: 4px; width: 100%; }
  .form-tip { margin-left: 8px; color: #909399; font-size: 12px; }
</style>
