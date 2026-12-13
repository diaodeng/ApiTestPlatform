<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item :label="$t('sysAdmin.aiPrompt.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('sysAdmin.aiPrompt.keywordPlaceholder')"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.aiPrompt.category')" prop="templateCategory">
        <el-select v-model="queryParams.templateCategory" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 180px">
          <el-option v-for="item in categoryOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.common.status')" prop="enabled">
        <el-select v-model="queryParams.enabled" :placeholder="$t('sysAdmin.aiPrompt.allStatus')" clearable style="width: 160px">
          <el-option :label="$t('sysAdmin.common.enable')" :value="true" />
          <el-option :label="$t('sysAdmin.common.disable')" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('sysAdmin.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('sysAdmin.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['system:aiprompt:add']">
          {{ $t('sysAdmin.common.add') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="templateList">
      <el-table-column label="ID" align="center" prop="templateId" width="90" />
      <el-table-column :label="$t('sysAdmin.aiPrompt.code')" align="center" prop="templateCode" min-width="170" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiPrompt.name')" align="center" prop="templateName" min-width="170" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiPrompt.category')" align="center" prop="templateCategory" width="140">
        <template #default="scope">{{ formatCategory(scope.row.templateCategory) }}</template>
      </el-table-column>
      <el-table-column label="Provider" align="center" prop="providerCode" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiPrompt.model')" align="center" prop="modelName" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.common.sort')" align="center" prop="sort" width="90" />
      <el-table-column :label="$t('sysAdmin.common.status')" align="center" width="100">
        <template #default="scope">
          <el-tag v-if="scope.row.enabled" type="success">{{ $t('sysAdmin.common.enable') }}</el-tag>
          <el-tag v-else type="info">{{ $t('sysAdmin.common.disable') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiPrompt.content')" align="left" prop="promptContent" min-width="320" show-overflow-tooltip />
      <el-table-column :label="$t('sysAdmin.common.createTime')" align="center" prop="createTime" min-width="180">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.remark')" align="center" prop="remark" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.common.operation')" align="center" width="160" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['system:aiprompt:edit']">
            {{ $t('sysAdmin.common.edit') }}
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['system:aiprompt:remove']">
            {{ $t('sysAdmin.common.delete') }}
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

    <el-dialog :title="dialogTitle" v-model="formOpen" width="860px" append-to-body @closed="resetForm">
      <el-form ref="templateRef" :model="form" :rules="rules" label-width="120px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.code')" prop="templateCode">
              <el-input v-model="form.templateCode" :placeholder="$t('sysAdmin.aiPrompt.codePlaceholder')" :disabled="Boolean(form.templateId)" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.name')" prop="templateName">
              <el-input v-model="form.templateName" :placeholder="$t('sysAdmin.aiPrompt.namePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.category')" prop="templateCategory">
              <el-select v-model="form.templateCategory" :placeholder="$t('sysAdmin.aiPrompt.selectCategory')" style="width: 100%">
                <el-option v-for="item in categoryOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.defaultProvider')" prop="providerCode">
              <el-select v-model="form.providerCode" :placeholder="$t('sysAdmin.aiPrompt.providerPlaceholder')" filterable clearable style="width: 100%">
                <el-option v-for="item in promptProviderOptions" :key="item.providerCode" :label="`${item.providerName || item.providerCode} [${item.defaultModel || '-'}]`" :value="item.providerCode" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.defaultModel')" prop="modelName">
              <el-input v-model="form.modelName" :placeholder="$t('sysAdmin.aiPrompt.optional')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.common.sort')" prop="sort">
              <el-input-number v-model="form.sort" :min="0" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiPrompt.content')" prop="promptContent">
              <MarkdownEditor v-model="form.promptContent" :rows="14" :placeholder="$t('sysAdmin.aiPrompt.contentPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.enabledStatus')" prop="enabled">
              <el-switch v-model="form.enabled" inline-prompt :active-text="$t('sysAdmin.common.enable')" :inactive-text="$t('sysAdmin.common.disable')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.common.remark')" prop="remark">
              <el-input v-model="form.remark" type="textarea" :rows="3" :placeholder="$t('sysAdmin.common.inputPlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('sysAdmin.common.confirm') }}</el-button>
          <el-button @click="formOpen = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="AiPromptTemplate">
import { addAiPromptTemplate, delAiPromptTemplate, getAiPromptTemplate, listAiPromptTemplate, updateAiPromptTemplate } from '@/api/system/aiprompt'
import { listAiProviderOptions } from '@/api/system/aiprovider'
import MarkdownEditor from '@/components/common/MarkdownEditor.vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { proxy } = getCurrentInstance()

// 分类选项（label 为展示文案走 i18n，value 为后端枚举保持原样）
const categoryOptions = computed(() => [
  { label: t('sysAdmin.aiPrompt.catTranslate'), value: 'translate' },
  { label: t('sysAdmin.aiPrompt.catVersionExtract'), value: 'version_extract' },
  { label: t('sysAdmin.aiPrompt.catAnalysis'), value: 'analysis' },
  { label: t('sysAdmin.aiPrompt.catCommon'), value: 'common' },
  { label: t('sysAdmin.aiPrompt.catKnowledge'), value: 'knowledge' }
])

const templateList = ref([])
const loading = ref(false)
const showSearch = ref(true)
const total = ref(0)
const formOpen = ref(false)
const dialogTitle = ref('')
const promptProviderOptions = ref([])

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    keyword: undefined,
    templateCategory: undefined,
    enabled: undefined
  },
  form: {},
  rules: {
    templateCode: [{ required: true, message: t('sysAdmin.aiPrompt.codeRequired'), trigger: 'blur' }],
    templateName: [{ required: true, message: t('sysAdmin.aiPrompt.nameRequired'), trigger: 'blur' }],
    templateCategory: [{ required: true, message: t('sysAdmin.aiPrompt.categoryRequired'), trigger: 'change' }],
    promptContent: [{ required: true, message: t('sysAdmin.aiPrompt.contentRequired'), trigger: 'blur' }]
  }
})

const { queryParams, form, rules } = toRefs(data)

function formatCategory(category) {
  const item = categoryOptions.value.find(row => row.value === category)
  return item ? item.label : category || '-'
}

function getList() {
  loading.value = true
  listAiPromptTemplate(queryParams.value)
    .then(response => {
      templateList.value = response.rows || []
      total.value = response.total || 0
    })
    .finally(() => {
      loading.value = false
    })
}

function resetForm() {
  form.value = {
    templateId: undefined,
    templateCode: '',
    templateName: '',
    templateCategory: 'analysis',
    providerCode: '',
    modelName: '',
    promptContent: '',
    enabled: true,
    sort: 0,
    remark: ''
  }
  proxy.resetForm('templateRef')
}

function getPromptProviderUsage(category) {
  return ['analysis', 'common'].includes(String(category || '').trim())
    ? { usage: 'ticket_analysis_worker' }
    : { usage: 'ticket_light_text', executor: 'direct_http' }
}

function loadPromptProviderOptions(category) {
  return listAiProviderOptions(getPromptProviderUsage(category)).then(response => {
    promptProviderOptions.value = Array.isArray(response.data) ? response.data : []
  })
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
  loadPromptProviderOptions(form.value.templateCategory)
  dialogTitle.value = t('sysAdmin.aiPrompt.addTitle')
  formOpen.value = true
}

function handleUpdate(row) {
  resetForm()
  getAiPromptTemplate(row.templateId).then(response => {
    form.value = {
      ...form.value,
      ...(response.data || {})
    }
    loadPromptProviderOptions(form.value.templateCategory)
    dialogTitle.value = t('sysAdmin.aiPrompt.editTitle')
    formOpen.value = true
  })
}

function submitForm() {
  proxy.$refs.templateRef.validate(valid => {
    if (!valid) return
    const payload = {
      ...form.value,
      sort: Number(form.value.sort || 0)
    }
    const request = payload.templateId ? updateAiPromptTemplate(payload) : addAiPromptTemplate(payload)
    request.then(() => {
      proxy.$modal.msgSuccess(payload.templateId ? t('sysAdmin.common.modifySuccess') : t('sysAdmin.common.addSuccess'))
      formOpen.value = false
      getList()
    })
  })
}

function handleDelete(row) {
  proxy.$modal.confirm(t('sysAdmin.aiPrompt.deleteConfirm', { name: row.templateName || row.templateCode })).then(() => delAiPromptTemplate(row.templateId)).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.common.deleteSuccess'))
    getList()
  }).catch(() => {})
}

watch(() => form.value.templateCategory, category => {
  if (formOpen.value) loadPromptProviderOptions(category)
})

getList()
</script>
