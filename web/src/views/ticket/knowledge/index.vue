<template>
  <div class="app-container list-page">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('ticketPages.knowledge.filter.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('ticketPages.knowledge.filter.keywordPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.knowledge.filter.category')" prop="category">
        <el-input
          v-model="queryParams.category"
          :placeholder="$t('ticketPages.knowledge.filter.categoryPlaceholder')"
          clearable
          style="width: 180px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['ticket:knowledge:add']">
          {{ $t('common.button.add') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <div class="list-page__table">
      <el-table v-loading="loading" :data="articleList" row-key="articleId" height="100%">
      <el-table-column :label="$t('ticketPages.knowledge.table.articleId')" prop="articleId" width="190" />
      <el-table-column :label="$t('diagConfig.entryForm.title')" prop="title" min-width="260" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.knowledge.filter.category')" prop="category" width="140" />
      <el-table-column :label="$t('ticketPages.knowledge.table.embeddingStatus')" prop="embeddingStatus" width="120" align="center">
        <template #default="scope">
          <el-tag :type="scope.row.embeddingStatus === 'done' ? 'success' : 'info'">
            {{ scope.row.embeddingStatus || 'pending' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.knowledge.table.createdBy')" prop="createdByName" width="130" />
      <el-table-column :label="$t('ticketPages.columns.updateTime')" prop="updateTime" width="170">
        <template #default="scope">{{ parseTime(scope.row.updateTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.common.actions')" align="center" width="240" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleDetail(scope.row)" v-hasPermi="['ticket:knowledge:query']">
            {{ $t('ticketPages.common.detail') }}
          </el-button>
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['ticket:knowledge:edit']">
            {{ $t('common.button.edit') }}
          </el-button>
          <el-button
            link
            type="danger"
            icon="Delete"
            @click="handleDelete(scope.row)"
            v-hasPermi="['ticket:knowledge:remove']"
          >
            {{ $t('common.button.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    </div>

    <div class="list-page__pager">
      <pagination
        v-show="total > 0"
        :total="total"
        v-model:page="queryParams.pageNum"
        v-model:limit="queryParams.pageSize"
        @pagination="getList"
      />
    </div>

    <el-dialog :title="title" v-model="open" width="920px" append-to-body>
      <el-form ref="articleRef" :model="form" :rules="rules" label-width="100px">
        <el-row :gutter="16">
          <el-col :span="16">
            <el-form-item :label="$t('diagConfig.entryForm.title')" prop="title">
              <el-input v-model="form.title" :placeholder="$t('ticketPages.knowledge.form.titlePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('ticketPages.knowledge.filter.category')" prop="category">
              <el-input v-model="form.category" :placeholder="$t('ticketPages.knowledge.form.categoryPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.entryForm.tags')">
              <el-input v-model="tagText" :placeholder="$t('ticketPages.knowledge.form.tagsPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.knowledge.form.relatedTickets')">
              <el-input v-model="ticketIdsText" :placeholder="$t('ticketPages.knowledge.form.relatedTicketsPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.knowledge.form.content')" prop="content">
              <el-input
                v-model="form.content"
                type="textarea"
                :rows="14"
                :placeholder="$t('ticketPages.knowledge.form.contentPlaceholder')"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitForm">{{ $t('common.button.confirm') }}</el-button>
        <el-button @click="cancel">{{ $t('common.button.cancel') }}</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailOpen" :title="detail.title || $t('ticketPages.knowledge.detailTitle')" size="60%" append-to-body>
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="$t('ticketPages.knowledge.table.articleId')">{{ detail.articleId }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketPages.knowledge.filter.category')">{{ detail.category || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('diagConfig.entryForm.tags')" :span="2">{{ formatArray(detail.tags) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketPages.knowledge.form.relatedTickets')" :span="2">{{ formatArray(detail.relatedTicketIds) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketPages.knowledge.table.embeddingStatus')">{{ detail.embeddingStatus || 'pending' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketPages.columns.updateTime')">{{ parseTime(detail.updateTime) }}</el-descriptions-item>
      </el-descriptions>
      <el-card shadow="never" class="content-card">
        <pre class="article-content">{{ detail.content || '-' }}</pre>
      </el-card>
    </el-drawer>
  </div>
</template>

<script setup name="TicketKnowledge">
import { useI18n } from 'vue-i18n'
import {
  addKnowledge,
  delKnowledge,
  getKnowledge,
  listKnowledge,
  updateKnowledge
} from '@/api/ticket/ticket'

const { proxy } = getCurrentInstance()
// 组合式 API 取 t 函数：script 内的提示语、确认框文案走翻译
const { t } = useI18n()

const loading = ref(false)
const showSearch = ref(true)
const articleList = ref([])
const total = ref(0)
const open = ref(false)
const detailOpen = ref(false)
const title = ref('')
const tagText = ref('')
const ticketIdsText = ref('')
const detail = ref({})

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    keyword: undefined,
    category: undefined
  },
  form: {},
  rules: {
    title: [{ required: true, message: () => t('ticketPages.knowledge.rule.titleRequired'), trigger: 'blur' }],
    content: [{ required: true, message: () => t('ticketPages.knowledge.rule.contentRequired'), trigger: 'blur' }]
  }
})

const { queryParams, form, rules } = toRefs(data)

function getList() {
  loading.value = true
  listKnowledge(queryParams.value).then(response => {
    articleList.value = response.rows || []
    total.value = response.total || 0
  }).finally(() => {
    loading.value = false
  })
}

function reset() {
  form.value = {
    articleId: undefined,
    title: undefined,
    content: undefined,
    category: undefined,
    embeddingStatus: 'pending'
  }
  tagText.value = ''
  ticketIdsText.value = ''
  proxy.resetForm('articleRef')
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
  reset()
  title.value = t('ticketPages.knowledge.addTitle')
  open.value = true
}

function handleUpdate(row) {
  reset()
  getKnowledge(row.articleId).then(response => {
    form.value = response.data || {}
    tagText.value = Array.isArray(form.value.tags) ? form.value.tags.join(',') : ''
    ticketIdsText.value = Array.isArray(form.value.relatedTicketIds) ? form.value.relatedTicketIds.join(',') : ''
    title.value = t('ticketPages.knowledge.editTitle')
    open.value = true
  })
}

function handleDetail(row) {
  getKnowledge(row.articleId).then(response => {
    detail.value = response.data || {}
    detailOpen.value = true
  })
}

function submitForm() {
  proxy.$refs.articleRef.validate(valid => {
    if (!valid) return
    const payload = {
      ...form.value,
      tags: splitText(tagText.value),
      relatedTicketIds: splitText(ticketIdsText.value).map(item => Number(item)).filter(Boolean)
    }
    const request = payload.articleId ? updateKnowledge(payload) : addKnowledge(payload)
    request.then(() => {
      proxy.$modal.msgSuccess(payload.articleId ? t('ticketPages.common.updateSuccess') : t('ticketPages.common.createSuccess'))
      open.value = false
      getList()
    })
  })
}

function handleDelete(row) {
  proxy.$modal.confirm(t('ticketPages.knowledge.deleteConfirm', { title: row.title })).then(() => delKnowledge(row.articleId)).then(() => {
    proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'))
    getList()
  }).catch(() => {})
}

function cancel() {
  open.value = false
  reset()
}

function splitText(value) {
  return value ? value.split(',').map(item => item.trim()).filter(Boolean) : []
}

function formatArray(value) {
  return Array.isArray(value) ? value.join(', ') : '-'
}

getList()
</script>

<style scoped>
.mb8 {
  margin-bottom: 8px;
}

.content-card {
  margin-top: 16px;
}

.article-content {
  margin: 0;
  white-space: pre-wrap;
  line-height: 1.7;
  font-family: inherit;
}
</style>
