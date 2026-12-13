<template>
  <div class="app-container">
    <el-form ref="queryRef" :model="queryParams" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item :label="$t('hrmViews.module.code')" prop="moduleCode">
        <el-input
          v-model="queryParams.moduleCode"
          :placeholder="$t('hrmViews.module.codePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.commonPrompt.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('hrmViews.commonPrompt.keywordPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.common.status')" prop="enabled">
        <el-select v-model="queryParams.enabled" :placeholder="$t('hrmViews.commonPrompt.allStatus')" clearable style="width: 140px">
          <el-option :label="$t('hrmViews.common.enabled')" :value="true" />
          <el-option :label="$t('hrmViews.common.disabled')" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('hrmViews.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['hrm:moduleCommonPrompt:add']">
          {{ $t('hrmViews.common.add') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="promptList">
      <el-table-column label="ID" prop="promptId" width="180" align="center" />
      <el-table-column :label="$t('hrmViews.module.code')" prop="moduleCode" min-width="180" show-overflow-tooltip />
      <el-table-column :label="$t('hrmViews.commonPrompt.moduleCount')" prop="moduleCount" width="110" align="center" />
      <el-table-column :label="$t('hrmViews.commonPrompt.projectCount')" prop="projectCount" width="110" align="center" />
      <el-table-column :label="$t('hrmViews.commonPrompt.promptContent')" prop="promptContent" min-width="360" show-overflow-tooltip />
      <el-table-column :label="$t('hrmViews.common.status')" width="90" align="center">
        <template #default="scope">
          <el-tag v-if="scope.row.enabled" type="success">{{ $t('hrmViews.common.enabled') }}</el-tag>
          <el-tag v-else type="info">{{ $t('hrmViews.common.disabled') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.updateTime')" prop="updateTime" width="180" align="center">
        <template #default="scope">{{ parseTime(scope.row.updateTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.remark')" prop="remark" min-width="160" show-overflow-tooltip />
      <el-table-column :label="$t('hrmViews.common.operate')" width="150" fixed="right" align="center">
        <template #default="scope">
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['hrm:moduleCommonPrompt:edit']">
            {{ $t('hrmViews.common.edit') }}
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['hrm:moduleCommonPrompt:remove']">
            {{ $t('hrmViews.common.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />

    <el-dialog :title="dialogTitle" v-model="formOpen" width="800px" append-to-body @closed="resetForm">
      <el-alert
        :title="$t('hrmViews.commonPrompt.editWarning')"
        type="warning"
        :closable="false"
        show-icon
        class="mb16"
      />
      <el-form ref="promptRef" :model="form" :rules="rules" label-width="110px">
        <el-form-item :label="$t('hrmViews.module.code')" prop="moduleCode">
          <el-select
            v-if="!form.promptId"
            v-model="form.moduleCode"
            filterable
            allow-create
            default-first-option
            clearable
            :placeholder="$t('hrmViews.commonPrompt.moduleCodePlaceholder')"
            style="width: 100%"
          >
            <el-option
              v-for="item in moduleCodeOptions"
              :key="item.moduleCode"
              :label="`${item.moduleCode}（${item.projectCount} ${$t('hrmViews.commonPrompt.projectsUnit')}）`"
              :value="item.moduleCode"
            />
          </el-select>
          <el-input v-else v-model="form.moduleCode" disabled />
          <div class="form-item-tip">{{ $t('hrmViews.commonPrompt.moduleCodeTip') }}</div>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.commonPrompt.promptContent')" prop="promptContent">
          <el-input
            v-model="form.promptContent"
            type="textarea"
            :rows="12"
            maxlength="10000"
            show-word-limit
            :placeholder="$t('hrmViews.commonPrompt.contentPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.commonPrompt.enableStatus')" prop="enabled">
          <el-switch v-model="form.enabled" inline-prompt :active-text="$t('hrmViews.common.enabled')" :inactive-text="$t('hrmViews.common.disabled')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.common.remark')" prop="remark">
          <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="500" :placeholder="$t('hrmViews.common.remarkPlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitForm">{{ $t('hrmViews.common.confirm') }}</el-button>
        <el-button @click="formOpen = false">{{ $t('hrmViews.common.cancel') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ModuleCommonPrompt">
import {
  addModuleCommonPrompt,
  delModuleCommonPrompt,
  getModuleCommonPrompt,
  listModuleCommonPrompt,
  listModuleCommonPromptOptions,
  updateModuleCommonPrompt
} from '@/api/hrm/moduleCommonPrompt'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

const { proxy } = getCurrentInstance()
const promptList = ref([])
const moduleCodeOptions = ref([])
const loading = ref(false)
const showSearch = ref(true)
const total = ref(0)
const formOpen = ref(false)
const dialogTitle = ref('')

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    keyword: undefined,
    moduleCode: undefined,
    enabled: undefined
  },
  form: {},
  rules: {
    moduleCode: [{ required: true, message: t('hrmViews.commonPrompt.codeRequired'), trigger: 'change' }],
    promptContent: [{ required: true, message: t('hrmViews.commonPrompt.contentRequired'), trigger: 'blur' }]
  }
})
const { queryParams, form, rules } = toRefs(data)

function getList() {
  loading.value = true
  listModuleCommonPrompt(queryParams.value)
    .then(response => {
      promptList.value = response.rows || []
      total.value = response.total || 0
    })
    .finally(() => {
      loading.value = false
    })
}

function getModuleCodeOptions() {
  listModuleCommonPromptOptions().then(response => {
    moduleCodeOptions.value = response.data || []
  })
}

function resetForm() {
  form.value = {
    promptId: undefined,
    moduleCode: '',
    promptContent: '',
    enabled: true,
    remark: ''
  }
  proxy.resetForm('promptRef')
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function resetQuery() {
  proxy.resetForm('queryRef')
  handleQuery()
}

function handleAdd() {
  resetForm()
  getModuleCodeOptions()
  dialogTitle.value = t('hrmViews.commonPrompt.addTitle')
  formOpen.value = true
}

function handleUpdate(row) {
  resetForm()
  getModuleCommonPrompt(row.promptId).then(response => {
    form.value = response.data || {}
    dialogTitle.value = t('hrmViews.commonPrompt.editTitle')
    formOpen.value = true
  })
}

function submitForm() {
  proxy.$refs.promptRef.validate(valid => {
    if (!valid) return
    const payload = { ...form.value }
    const action = payload.promptId ? updateModuleCommonPrompt(payload) : addModuleCommonPrompt(payload)
    action.then(() => {
      proxy.$modal.msgSuccess(payload.promptId ? t('hrmViews.common.updateSuccess') : t('hrmViews.common.addSuccess'))
      formOpen.value = false
      getList()
      getModuleCodeOptions()
    })
  })
}

function handleDelete(row) {
  proxy.$modal.confirm(t('hrmViews.commonPrompt.deleteConfirm', { code: row.moduleCode })).then(() => {
    return delModuleCommonPrompt(row.promptId)
  }).then(() => {
    proxy.$modal.msgSuccess(t('hrmViews.common.deleteSuccess'))
    getList()
    getModuleCodeOptions()
  }).catch(() => {})
}

getList()
getModuleCodeOptions()
</script>
