<template>
  <el-form-item>
    <template #label>
      {{ $t('ticketSyncPanels.source.handlingMode') }}
      <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.handlingHelp') }}</p></HelpTip>
    </template>
    <el-select v-model="form.handlingMode">
      <el-option value="mapped" :label="$t('ticketSyncPanels.source.mappedStatuses')" />
      <el-option value="external" :label="$t('ticketSyncPanels.source.externalLists')" />
    </el-select>
  </el-form-item>
  <template v-if="form.handlingMode === 'external'">
    <el-form-item v-for="key in ['requiredExternalStatuses', 'resolvedExternalStatuses']" :key="key"
                  :label="$t('ticketSyncPanels.source.' + key)">
      <el-select v-model="form[key]" multiple filterable allow-create default-first-option :reserve-keyword="false"
                 :placeholder="$t('ticketSyncPanels.source.addState')">
        <el-option value="transfered" label="transfered" />
      </el-select>
    </el-form-item>
  </template>
  <el-form-item v-else>
    <template #label>
      {{ $t('ticketSyncPanels.source.resolvedStatuses') }}
      <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.resolvedStatusesHelp') }}</p></HelpTip>
    </template>
    <el-select v-model="form.resolvedStatuses" multiple filterable allow-create default-first-option :reserve-keyword="false">
      <el-option v-for="item in options" :key="item.value" :label="item.label" :value="item.value" />
    </el-select>
  </el-form-item>
</template>

<script setup>
import HelpTip from '@/views/ticket/components/HelpTip.vue'

defineProps({ form: { type: Object, required: true }, options: { type: Array, default: () => [] } })
</script>
