<template>
  <el-card shadow="never" class="sync-config-card mt16">
    <template #header>
      <div class="sync-card-header">
        <span>{{ $t('ticketSyncPanels.source.snowAdvancedCard') }}</span>
        <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.snowAdvancedHelp') }}</p></HelpTip>
        <el-button type="primary" plain size="small" class="card-setting-btn" @click="dialogVisible = true">
          {{ $t('ticketSyncPanels.common.settings') }}
        </el-button>
      </div>
    </template>
    <div class="card-summary-grid">
      <div class="card-summary-item">
        <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.resolutionSla') }}</div>
        <div class="card-summary-item__value">
          {{ form.resolutionSla.enabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
          · {{ form.resolutionSla.slaNameKeywords.join(', ') || '-' }}
        </div>
      </div>
      <div class="card-summary-item">
        <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.statusEvents') }}</div>
        <div class="card-summary-item__value">
          {{ form.statusEvents.enabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
          · {{ form.statusEvents.status }}
        </div>
      </div>
      <div class="card-summary-item">
        <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.ackRecovery') }}</div>
        <div class="card-summary-item__value">
          {{ form.ackWrite.enabled && form.ackWrite.recoveryEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
        </div>
      </div>
      <div class="card-summary-item">
        <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.resolvedAtSync') }}</div>
        <div class="card-summary-item__value">
          {{ (form.resolvedStatuses || []).length ? form.resolvedStatuses.join(', ') : $t('ticketSyncPanels.source.resolvedAtSyncOff') }}
        </div>
      </div>
    </div>
  </el-card>

  <el-dialog
    v-model="dialogVisible"
    :title="$t('ticketSyncPanels.source.snowAdvancedDialogTitle')"
    class="config-dialog"
    append-to-body
    destroy-on-close
    v-bind="configDialogAttrs"
  >
    <el-form :model="form" label-width="180px">
      <el-divider content-position="left">{{ $t('ticketSyncPanels.source.resolutionSla') }}</el-divider>
      <el-form-item>
        <template #label>
          {{ $t('ticketSyncPanels.source.enableResolutionSla') }}
          <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.slaRefreshHelp') }}</p></HelpTip>
        </template>
        <el-switch v-model="form.resolutionSla.enabled" />
      </el-form-item>
      <!-- 仅展示已启用链路的参数；v-if 不清空共享 form，切回时恢复原值。 -->
      <template v-if="form.resolutionSla.enabled">
        <el-form-item>
          <template #label>
            {{ $t('ticketSyncPanels.source.slaDryRun') }}
            <HelpTip :width="360"><p>{{ $t('ticketSyncPanels.source.slaDryRunHelp') }}</p></HelpTip>
          </template>
          <el-switch v-model="form.resolutionSla.dryRun" />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncPanels.source.slaBatchSize')">
          <el-input-number v-model="form.resolutionSla.batchSize" :min="1" :max="200" />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncPanels.source.slaMaxTickets')">
          <el-input-number v-model="form.resolutionSla.maxTickets" :min="1" :max="5000" />
        </el-form-item>
        <el-form-item>
          <template #label>
            {{ $t('ticketSyncPanels.source.slaNameKeywords') }}
            <HelpTip :width="380"><p>{{ $t('ticketSyncPanels.source.slaKeywordsHelp') }}</p></HelpTip>
          </template>
          <el-select v-model="form.resolutionSla.slaNameKeywords" multiple filterable allow-create default-first-option :reserve-keyword="false" style="width: 100%">
            <el-option v-for="keyword in form.resolutionSla.slaNameKeywords" :key="keyword" :label="keyword" :value="keyword" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <template #label>
            {{ $t('ticketSyncPanels.source.slaWritebackFields') }}
            <HelpTip :width="460">
              <div>
                <p>{{ $t('ticketSyncPanels.source.slaWritebackFieldsHelp') }}</p>
                <p>{{ $t('ticketSyncPanels.source.slaWritebackFieldsHelp2') }}</p>
                <p>{{ $t('ticketSyncPanels.source.slaWritebackFieldsHelp3') }}</p>
              </div>
            </HelpTip>
          </template>
          <!-- 字段→列名映射清单：一行为一条直写映射，行数不限；旧 bitableField/dueAtBitableField 仍兼容生效 -->
          <el-table :data="form.resolutionSla.writebackFields" size="small" border style="width: 100%">
            <el-table-column :label="$t('ticketSyncPanels.source.slaWritebackField')" width="280">
              <template #default="scope">
                <el-select v-model="scope.row.field" filterable allow-create default-first-option style="width: 100%">
                  <el-option
                    v-for="item in slaWritebackFieldOptions"
                    :key="`sla-wb-field-${item.value}`"
                    :label="`${item.value} - ${$t('ticketSyncPanels.source.' + item.labelKey)}`"
                    :value="item.value"
                  />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketSyncPanels.source.slaWritebackColumn')">
              <template #default="scope">
                <el-input v-model="scope.row.bitableField" :placeholder="$t('ticketSyncPanels.source.slaWritebackColumnPlaceholder')" />
              </template>
            </el-table-column>
            <el-table-column width="60" align="center">
              <template #default="scope">
                <el-button type="danger" link @click="form.resolutionSla.writebackFields.splice(scope.$index, 1)">
                  {{ $t('ticketSyncPanels.common.delete') }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-button
            link
            type="primary"
            style="margin-top: 6px"
            @click="form.resolutionSla.writebackFields.push({ field: '', bitableField: '' })"
          >
            {{ $t('ticketSyncPanels.source.slaWritebackFieldAdd') }}
          </el-button>
        </el-form-item>
      </template>

      <el-divider content-position="left">{{ $t('ticketSyncPanels.source.resolvedAtSync') }}</el-divider>
      <el-form-item>
        <template #label>
          {{ $t('ticketSyncPanels.source.resolvedStatuses') }}
          <HelpTip :width="440"><p>{{ $t('ticketSyncPanels.source.resolvedStatusesHelp') }}</p></HelpTip>
        </template>
        <el-select v-model="form.resolvedStatuses" multiple filterable allow-create default-first-option :reserve-keyword="false" style="width: 100%">
          <el-option v-for="item in workflowStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
        <div class="switch-inline-desc__text">{{ $t('ticketSyncPanels.source.resolvedStatusesHint') }}</div>
      </el-form-item>

      <el-divider content-position="left">{{ $t('ticketSyncPanels.source.statusEvents') }}</el-divider>
      <el-form-item>
        <template #label>
          {{ $t('ticketSyncPanels.source.enableStatusEvents') }}
          <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.statusEventsHelp') }}</p></HelpTip>
        </template>
        <el-switch v-model="form.statusEvents.enabled" />
      </el-form-item>
      <template v-if="form.statusEvents.enabled">
        <el-form-item :label="$t('ticketSyncPanels.source.eventStatus')">
          <el-select v-model="form.statusEvents.status" filterable allow-create default-first-option style="width: 100%">
            <el-option v-for="item in workflowStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketSyncPanels.source.eventTables')">
          <el-checkbox-group v-model="form.statusEvents.tables">
            <el-checkbox value="incident">incident</el-checkbox>
            <el-checkbox value="sc_task">sc_task</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </template>

      <el-divider content-position="left">{{ $t('ticketSyncPanels.source.ackRecovery') }}</el-divider>
      <el-form-item>
        <template #label>
          {{ $t('ticketSyncPanels.source.enableAckRecovery') }}
          <HelpTip :width="420"><p>{{ $t('ticketSyncPanels.source.ackRecoveryHelp') }}</p></HelpTip>
        </template>
        <el-switch v-model="form.ackWrite.recoveryEnabled" :disabled="!form.ackWrite.enabled" />
      </el-form-item>
      <template v-if="form.ackWrite.enabled && form.ackWrite.recoveryEnabled">
        <el-form-item :label="$t('ticketSyncPanels.source.recoveryBatchSize')">
          <el-input-number v-model="form.ackWrite.recoveryBatchSize" :min="1" :max="200" />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncPanels.source.recoveryMaxAttempts')">
          <el-input-number v-model="form.ackWrite.recoveryMaxAttempts" :min="1" :max="20" />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncPanels.source.recoveryIntervalSeconds')">
          <el-input-number v-model="form.ackWrite.recoveryIntervalSeconds" :min="60" :max="86400" :step="60" />
        </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
      <el-button type="primary" @click="dialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { ref, toRefs } from 'vue'
import HelpTip from '@/views/ticket/components/HelpTip.vue'

const props = defineProps({
  form: { type: Object, required: true },
  configDialogAttrs: { type: Object, default: () => ({}) },
  workflowStatusOptions: { type: Array, default: () => [] },
})
// 父级加载配置会替换 snowPull，响应式属性引用保证回显与保存始终操作同一对象。
const { form, configDialogAttrs, workflowStatusOptions } = toRefs(props)
const dialogVisible = ref(false)

// SLA 任务允许直写位表的内部字段选项（与后端 SLA_WRITEBACK_FIELD_KEYS 白名单一致）；
// value 为逻辑值不参与翻译，label 走 i18n
const slaWritebackFieldOptions = [
  { value: 'resolutionBusinessTimeLeft', labelKey: 'slaFieldBusinessTimeLeft' },
  { value: 'resolutionSlaDueAt', labelKey: 'slaFieldDueAt' },
  { value: 'resolutionSlaRemainingSeconds', labelKey: 'slaFieldRemainingSeconds' },
]
</script>
