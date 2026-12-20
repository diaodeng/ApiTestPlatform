<template>
  <el-card shadow="never" class="sync-config-card mt16">
    <template #header>
      <div class="sync-card-header">
        <span>{{ label('title') }}</span>
        <HelpTip :width="410"><p>{{ label('help') }}</p></HelpTip>
        <el-button class="card-setting-btn" type="primary" plain size="small" @click="open">
          {{ $t('ticketSyncPanels.common.settings') }}
        </el-button>
      </div>
    </template>
    <el-space wrap size="large">
      <span v-for="channel in channels" :key="channel">{{ label(channel) }} · {{ label(policy[channel]) }}</span>
      <el-tag>{{ label('rules') }} · {{ policy.rules.filter(row => row.enabled).length }}</el-tag>
      <el-tag v-if="policy.rules.some(r => r.migrated)" type="warning">{{ label('migrated') }}</el-tag>
    </el-space>
  </el-card>
  <el-dialog v-model="visible" :title="label('title')" width="min(1060px, 94vw)" append-to-body destroy-on-close>
    <el-form :model="draft" label-width="auto">
      <el-row :gutter="20">
        <el-col v-for="channel in channels" :key="channel" :span="12">
          <el-form-item :label="label(channel)">
            <el-select v-model="draft[channel]">
              <el-option v-for="key in modes" :key="key" :label="label(key)" :value="key" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="label('initialMode')">
            <el-select v-model="draft.initialMode">
              <el-option v-for="key in ['map','fixed']" :key="key" :label="label(key)" :value="key" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="label(draft.initialMode === 'map' ? 'fallback' : 'fixed')">
            <StatusCode v-model="draft.defaultStatus" :options="options" />
          </el-form-item>
        </el-col>
        <template v-if="allowEvents">
          <el-col :span="12">
            <el-form-item>
              <template #label>
                {{ label('reentryEnabled') }}
                <HelpTip :width="390"><p>{{ label('reentryHelp') }}</p></HelpTip>
              </template>
              <el-switch v-model="draft.reentryEnabled" />
            </el-form-item>
          </el-col>
          <el-col v-if="draft.reentryEnabled" :span="12">
            <el-form-item :label="label('reentryStatus')">
              <StatusCode v-model="draft.reentryStatus" :options="options" />
            </el-form-item>
          </el-col>
        </template>
      </el-row>
      <el-divider content-position="left">
        {{ label('rules') }}
        <HelpTip :width="510">
          <p>{{ label('orderHelp') }}</p>
          <p>{{ label('example') }}</p>
          <p class="fields">{{ conditionKeys }}</p>
        </HelpTip>
      </el-divider>
      <el-alert v-if="migrated" type="info" :closable="false" :title="label('migrationHelp')" />
      <el-alert v-if="overlap" type="warning" :closable="false" :title="label('conflict')" />
      <el-empty v-if="!draft.rules.length" :image-size="46" :description="label('noRules')" />
      <div v-for="(row, i) in draft.rules" v-show="allowEvents || ['create','empty'].includes(row.event)" :key="i" class="rule">
        <el-space wrap>
          <el-switch v-model="row.enabled" :aria-label="label('enabled')" />
          <el-tag v-if="row.migrated" type="warning">{{ label(row.migrated) }}</el-tag>
          <el-input v-model.trim="row.name" :placeholder="label('name')" maxlength="200" style="width: 190px" />
          <span>{{ label('priority') }}</span>
          <el-input-number v-model="row.priority" :min="0" :max="99999" :precision="0" controls-position="right" style="width: 105px" />
          <el-select v-model="row.source" style="width: 145px">
            <el-option v-for="key in ['both', ...channels]" :key="key" :value="key" :label="label(key)" />
          </el-select>
          <el-button link type="danger" @click="draft.rules.splice(i,1)">{{ $t('ticketSyncPanels.common.delete') }}</el-button>
        </el-space>
        <el-row :gutter="10" class="mt8">
          <el-col :span="9">
            <el-select v-model="row.event" :aria-label="label('event')">
              <el-option v-for="key in eventKeys" :key="key" :value="key" :label="label(key)" />
            </el-select>
          </el-col>
          <el-col :span="7">
            <el-select v-model="row.action">
              <el-option v-for="key in ['set','keep','map']" :key="key" :value="key" :label="label(key)" />
            </el-select>
          </el-col>
          <el-col v-if="row.action === 'set'" :span="8">
            <StatusCode v-model="row.target" :options="options" />
          </el-col>
        </el-row>
        <el-input v-model.trim="row.condition" type="textarea" :autosize="{ minRows: 1, maxRows: 5 }"
          class="mt8" :placeholder="label('condition')" />
      </div>
      <el-button type="primary" plain @click="add">{{ label('add') }}</el-button>
    </el-form>
    <template #footer>
      <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
      <el-button @click="visible = false">{{ $t('ticketSyncPanels.common.cancel') }}</el-button>
      <el-button type="primary" @click="finish">{{ $t('ticketSyncPanels.common.done') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import HelpTip from '@/views/ticket/components/HelpTip.vue'
import StatusCode from './InternalStatusCode.vue'

const props = defineProps({ policy: { type: Object, required: true }, options: { type: Array, required: true } })
const emit = defineEmits(['update:policy'])
const { t } = useI18n()
const label = key => t('ticketSyncPanels.policy.' + key)
const channels = ['snow_pull', 'sg_pull']
const modes = ['event_driven','initialize_only','follow_external']
const events = ['create','empty','reentry','transfer','resolved','closed','external','customer','assigned','group','enter']
const conditionKeys = 'sourceSystem, externalTicketType, previousExternalStatus, currentExternalStatus, previousCustomerStatus, currentCustomerStatus, previousHandlingRequired, currentHandlingRequired, internalStatus, externalGroupInScope, externalAssignedToEmpty, internalCurrentAssigneeId, projectId, moduleId, merchantName'
const visible = ref(false)
const draft = ref({ rules: [] })
const allowEvents = computed(() => channels.some(key => draft.value[key] !== 'initialize_only'))
const eventKeys = computed(() => allowEvents.value ? events : events.slice(0, 2))
const migrated = computed(() => draft.value.rules.some(row => row.migrated))
// 条件表达式可能交叠，提示用户核对顺序，不在浏览器推断表达式等价性。
const overlap = computed(() => draft.value.rules.some((r,i,all) => r.enabled && all.slice(i+1).some(other =>
  other.enabled && other.event === r.event && (r.source === other.source || [r.source,other.source].includes('both'))
  && (r.action !== other.action || r.target !== other.target))))
function open() {
  draft.value = JSON.parse(JSON.stringify(props.policy))
  visible.value = true
}
function add() {
  draft.value.rules.push({ name: '', source: 'both', enabled: true, priority: 100, event: allowEvents.value ? 'reentry' : 'create',
    action: 'set', condition: '', target: draft.value.reentryStatus })
}
function finish() {
  const valid = value => /^[A-Za-z][A-Za-z0-9_-]{0,49}$/.test(value || '')
  if (!valid(draft.value.defaultStatus) || !valid(draft.value.reentryStatus)
    || draft.value.rules.some(r => !r.name || r.priority == null || (r.action === 'set' && !valid(r.target)))) {
    ElMessage.warning(label('invalid'))
    return
  }
  emit('update:policy', draft.value)
  visible.value = false
}
</script>

<style scoped>
.rule { margin: 12px 0; padding: 12px; background: var(--el-fill-color-lighter); border-radius: 6px; }
.mt8 { margin-top: 8px; }
.fields { overflow-wrap: anywhere; }
</style>
