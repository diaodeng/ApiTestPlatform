<template>
  <div class="app-container">
    <el-alert
      :title="$t('ticketPages.workflow.alert')"
      type="warning"
      show-icon
      class="mb16"
    />

    <el-row :gutter="16">
      <el-col :span="10">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>{{ $t('ticketPages.workflow.statusNodes') }}</span>
              <div>
                <el-button type="primary" link icon="Plus" @click="openStatusDialog()" v-hasPermi="['ticket:workflow:edit']">
                  {{ $t('common.button.add') }}
                </el-button>
                <el-button type="primary" link icon="Refresh" @click="getWorkflow">{{ $t('common.button.refresh') }}</el-button>
              </div>
            </div>
          </template>
          <el-table v-loading="loading" :data="workflow.statuses || []" row-key="id">
            <el-table-column :label="$t('ticketPages.workflow.table.code')" prop="code" min-width="150" show-overflow-tooltip />
            <el-table-column :label="$t('ticketPages.workflow.table.name')" prop="name" width="120" />
            <el-table-column :label="$t('ticketPages.workflow.table.isStart')" prop="isStart" width="70" align="center">
              <template #default="scope">
                <el-tag v-if="scope.row.isStart" type="success">{{ $t('ticketPages.workflow.yes') }}</el-tag>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.isEnd')" prop="isEnd" width="70" align="center">
              <template #default="scope">
                <el-tag v-if="scope.row.isEnd" type="info">{{ $t('ticketPages.workflow.yes') }}</el-tag>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.common.actions')" width="135" fixed="right">
              <template #default="scope">
                <el-button link type="primary" icon="Edit" @click="openStatusDialog(scope.row)" v-hasPermi="['ticket:workflow:edit']">
                  {{ $t('common.button.edit') }}
                </el-button>
                <el-button
                  link
                  type="danger"
                  icon="Delete"
                  @click="handleDeleteStatus(scope.row)"
                  v-hasPermi="['ticket:workflow:remove']"
                >
                  {{ $t('common.button.delete') }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>

      <el-col :span="14">
        <el-card shadow="never">
          <template #header>
            <div class="card-header">
              <span>{{ $t('ticketPages.workflow.transitions') }}</span>
              <el-button type="primary" link icon="Plus" @click="openTransitionDialog()" v-hasPermi="['ticket:workflow:edit']">
                {{ $t('common.button.add') }}
              </el-button>
            </div>
          </template>
          <el-table v-loading="loading" :data="workflow.transitions || []" row-key="id">
            <el-table-column :label="$t('ticketPages.workflow.table.fromStatus')" prop="fromStatus" min-width="150">
              <template #default="scope">{{ statusName(scope.row.fromStatus) }}</template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.toStatus')" prop="toStatus" min-width="150">
              <template #default="scope">{{ statusName(scope.row.toStatus) }}</template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.needComment')" prop="needComment" width="95" align="center">
              <template #default="scope">
                <el-tag :type="scope.row.needComment ? 'warning' : 'info'">
                  {{ scope.row.needComment ? $t('ticketPages.workflow.yes') : $t('ticketPages.workflow.no') }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.needResolution')" prop="needResolution" width="95" align="center">
              <template #default="scope">
                <el-tag :type="scope.row.needResolution ? 'warning' : 'info'">
                  {{ scope.row.needResolution ? $t('ticketPages.workflow.yes') : $t('ticketPages.workflow.no') }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.defaultAssignee')" min-width="160" show-overflow-tooltip>
              <template #default="scope">{{ scope.row.targetAssigneeName || '-' }}</template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.workflow.table.notifyReserved')" width="100" align="center">
              <template #default="scope">
                <el-tag :type="scope.row.notifyEnabled ? 'success' : 'info'">
                  {{ scope.row.notifyEnabled ? $t('ticketPages.workflow.on') : $t('ticketPages.workflow.off') }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="$t('ticketPages.common.actions')" width="135" fixed="right">
              <template #default="scope">
                <el-button link type="primary" icon="Edit" @click="openTransitionDialog(scope.row)" v-hasPermi="['ticket:workflow:edit']">
                  {{ $t('common.button.edit') }}
                </el-button>
                <el-button
                  link
                  type="danger"
                  icon="Delete"
                  @click="handleDeleteTransition(scope.row)"
                  v-hasPermi="['ticket:workflow:remove']"
                >
                  {{ $t('common.button.delete') }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-dialog :title="statusTitle" v-model="statusOpen" width="560px" append-to-body>
      <el-form ref="statusRef" :model="statusForm" :rules="statusRules" :label-width="labelWidth">
        <el-form-item :label="$t('ticketPages.workflow.form.statusCode')" prop="code">
          <el-input v-model="statusForm.code" placeholder="pending/custom_review" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.statusName')" prop="name">
          <el-input v-model="statusForm.name" :placeholder="$t('ticketPages.workflow.form.statusNamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('diagConfig.entryForm.sort')">
          <el-input-number v-model="statusForm.orderNum" :min="0" controls-position="right" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.statusFlags')">
          <el-checkbox v-model="statusForm.isStart">{{ $t('ticketPages.workflow.form.startFlag') }}</el-checkbox>
          <el-checkbox v-model="statusForm.isEnd">{{ $t('ticketPages.workflow.form.endFlag') }}</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitStatus">{{ $t('common.button.confirm') }}</el-button>
        <el-button @click="statusOpen = false">{{ $t('common.button.cancel') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog :title="transitionTitle" v-model="transitionOpen" width="640px" append-to-body>
      <el-form ref="transitionRef" :model="transitionForm" :rules="transitionRules" :label-width="transitionLabelWidth">
        <el-form-item :label="$t('ticketPages.workflow.table.fromStatus')" prop="fromStatus">
          <el-select v-model="transitionForm.fromStatus" :placeholder="$t('ticketPages.workflow.form.fromStatusPlaceholder')" filterable>
            <el-option v-for="item in workflow.statuses" :key="item.code" :label="statusName(item.code)" :value="item.code" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.table.toStatus')" prop="toStatus">
          <el-select v-model="transitionForm.toStatus" :placeholder="$t('ticketPages.workflow.form.toStatusPlaceholder')" filterable>
            <el-option v-for="item in workflow.statuses" :key="item.code" :label="statusName(item.code)" :value="item.code" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.allowedRoles')">
          <el-input v-model="allowedRolesText" :placeholder="$t('ticketPages.workflow.form.allowedRolesPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.table.defaultAssignee')">
          <UserSelect
            v-model="transitionForm.targetAssigneeId"
            :initial-option="transitionAssigneeOption"
            @change="handleTransitionAssigneeChange"
          />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.assigneeName')">
          <el-input v-model="transitionForm.targetAssigneeName" :placeholder="$t('ticketPages.workflow.form.assigneeNamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.transitionRequirements')">
          <el-checkbox v-model="transitionForm.needComment">{{ $t('ticketPages.workflow.table.needComment') }}</el-checkbox>
          <el-checkbox v-model="transitionForm.needResolution">{{ $t('ticketPages.workflow.form.needResolutionFlag') }}</el-checkbox>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.table.notifyReserved')">
          <el-switch v-model="transitionForm.notifyEnabled" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.workflow.form.notifyRemark')">
          <el-input
            v-model="transitionForm.notifyRemark"
            type="textarea"
            :rows="2"
            :placeholder="$t('ticketPages.workflow.form.notifyRemarkPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitTransition">{{ $t('common.button.confirm') }}</el-button>
        <el-button @click="transitionOpen = false">{{ $t('common.button.cancel') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketWorkflow">
import { useI18n } from 'vue-i18n'
import {
  delWorkflowStatus,
  delWorkflowTransition,
  getTicketWorkflow,
  saveWorkflowStatus,
  saveWorkflowTransition
} from '@/api/ticket/ticket'
import UserSelect from '../components/UserSelect.vue'

const { proxy } = getCurrentInstance()
const { t } = useI18n()
// 表单 label 宽度：英文文案比中文长，按当前语言动态调整
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '100px'))
const transitionLabelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '190px' : '110px'))

const loading = ref(false)
const statusOpen = ref(false)
const transitionOpen = ref(false)
const statusTitle = ref('')
const transitionTitle = ref('')
const allowedRolesText = ref('')
const transitionAssigneeOption = ref(null)

const workflow = ref({
  statuses: [],
  transitions: []
})

const data = reactive({
  statusForm: {},
  transitionForm: {},
  statusRules: {
    code: [{ required: true, message: () => t('ticketPages.workflow.rule.codeRequired'), trigger: 'blur' }],
    name: [{ required: true, message: () => t('ticketPages.workflow.rule.nameRequired'), trigger: 'blur' }]
  },
  transitionRules: {
    fromStatus: [{ required: true, message: () => t('ticketPages.workflow.rule.fromStatusRequired'), trigger: 'change' }],
    toStatus: [{ required: true, message: () => t('ticketPages.workflow.rule.toStatusRequired'), trigger: 'change' }]
  }
})

const { statusForm, transitionForm, statusRules, transitionRules } = toRefs(data)

function getWorkflow() {
  loading.value = true
  getTicketWorkflow().then(response => {
    workflow.value = response.data || { statuses: [], transitions: [] }
  }).finally(() => {
    loading.value = false
  })
}

function statusName(status) {
  const item = (workflow.value.statuses || []).find(row => row.code === status)
  return item ? `${item.name}（${item.code}）` : status
}

function openStatusDialog(row) {
  statusForm.value = row ? { ...row } : {
    id: undefined,
    code: '',
    name: '',
    isStart: false,
    isEnd: false,
    orderNum: 0
  }
  statusTitle.value = row ? t('ticketPages.workflow.dialog.editStatus') : t('ticketPages.workflow.dialog.addStatus')
  statusOpen.value = true
}

function submitStatus() {
  proxy.$refs.statusRef.validate(valid => {
    if (!valid) return
    saveWorkflowStatus(statusForm.value).then(() => {
      proxy.$modal.msgSuccess(statusForm.value.id ? t('ticketPages.common.updateSuccess') : t('ticketPages.common.createSuccess'))
      statusOpen.value = false
      getWorkflow()
    })
  })
}

function handleDeleteStatus(row) {
  proxy.$modal.confirm(t('ticketPages.workflow.deleteStatusConfirm', { name: row.name })).then(() => delWorkflowStatus(row.id)).then(() => {
    proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'))
    getWorkflow()
  }).catch(() => {})
}

function openTransitionDialog(row) {
  transitionForm.value = row ? { ...row } : {
    id: undefined,
    fromStatus: '',
    toStatus: '',
    allowedRoles: [],
    targetAssigneeId: undefined,
    targetAssigneeName: '',
    notifyEnabled: false,
    notifyRemark: '',
    needComment: false,
    needResolution: false
  }
  transitionAssigneeOption.value = transitionForm.value.targetAssigneeId
    ? {
        userId: transitionForm.value.targetAssigneeId,
        userName: transitionForm.value.targetAssigneeName,
        nickName: transitionForm.value.targetAssigneeName,
        label: transitionForm.value.targetAssigneeName
      }
    : null
  allowedRolesText.value = Array.isArray(transitionForm.value.allowedRoles)
    ? transitionForm.value.allowedRoles.join(',')
    : ''
  transitionTitle.value = row ? t('ticketPages.workflow.dialog.editTransition') : t('ticketPages.workflow.dialog.addTransition')
  transitionOpen.value = true
}

function handleTransitionAssigneeChange(user) {
  transitionForm.value.targetAssigneeName = user?.nickName || user?.userName || ''
  transitionAssigneeOption.value = user
}

function submitTransition() {
  proxy.$refs.transitionRef.validate(valid => {
    if (!valid) return
    const payload = {
      ...transitionForm.value,
      allowedRoles: allowedRolesText.value ? allowedRolesText.value.split(',').map(item => item.trim()).filter(Boolean) : []
    }
    saveWorkflowTransition(payload).then(() => {
      proxy.$modal.msgSuccess(payload.id ? t('ticketPages.common.updateSuccess') : t('ticketPages.common.createSuccess'))
      transitionOpen.value = false
      getWorkflow()
    })
  })
}

function handleDeleteTransition(row) {
  proxy.$modal.confirm(t('ticketPages.workflow.deleteTransitionConfirm', { from: statusName(row.fromStatus), to: statusName(row.toStatus) })).then(() => {
    return delWorkflowTransition(row.id)
  }).then(() => {
    proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'))
    getWorkflow()
  }).catch(() => {})
}

getWorkflow()
</script>

<style scoped>
.mb16 {
  margin-bottom: 16px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
</style>
