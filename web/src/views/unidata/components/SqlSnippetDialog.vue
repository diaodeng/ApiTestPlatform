<template>
  <el-dialog v-model="visible" title="常用 SQL" width="72%" top="7vh" append-to-body class="snippet-dialog">
    <div class="snippet-toolbar">
      <div class="snippet-toolbar-left">
        <el-radio-group v-model="scope" size="small" @change="loadList">
          <el-radio-button value="mine">仅我的</el-radio-button>
          <el-radio-button value="all">全部用户</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="keyword"
          size="small"
          clearable
          prefix-icon="Search"
          placeholder="搜索名称 / 备注 / SQL"
          class="snippet-search"
        />
      </div>
      <div class="snippet-toolbar-right">
        <el-tooltip content="刷新列表" placement="top">
          <el-button size="small" icon="Refresh" @click="loadList" />
        </el-tooltip>
        <el-button type="primary" size="small" icon="Plus" @click="openCreate()">新增</el-button>
      </div>
    </div>
    <el-table v-loading="loading" :data="filteredList" size="small" border max-height="56vh" class="snippet-table">
      <el-table-column prop="snippetName" label="名称" width="150" show-overflow-tooltip />
      <el-table-column prop="remark" label="备注" width="160" show-overflow-tooltip>
        <template #default="{ row }">{{ row.remark || '-' }}</template>
      </el-table-column>
      <el-table-column prop="sql" label="SQL" min-width="260" show-overflow-tooltip>
        <template #default="{ row }"><span class="snippet-sql">{{ row.sql }}</span></template>
      </el-table-column>
      <el-table-column v-if="scope === 'all'" prop="creator" label="创建人" width="100" />
      <el-table-column prop="createTime" label="保存时间" width="150" />
      <el-table-column label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="apply(row)">使用</el-button>
          <el-button v-if="row.owner" link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
          <el-button v-if="row.owner" link type="danger" size="small" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-if="!loading && !filteredList.length" :description="emptyText" :image-size="70" />

    <el-dialog v-model="formVisible" :title="form.snippetId ? '编辑常用 SQL' : '新增常用 SQL'" width="58%" top="8vh" append-to-body>
      <el-form label-width="64px">
        <el-form-item label="名称" required>
          <el-input v-model="form.snippetName" maxlength="64" show-word-limit placeholder="例如：订单量日趋势" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" maxlength="256" show-word-limit placeholder="用途说明（可选）" />
        </el-form-item>
        <el-form-item label="SQL" required>
          <SqlAceEditor
            v-model="form.sql"
            height="34vh"
            :show-save="false"
            placeholder="只读 SQL；可写 ${变量名} 占位符，保存为模板后「使用」写回编辑器再填值执行"
            class="snippet-form-sql"
            @format="formatSql"
            @execute="saveForm"
          />
        </el-form-item>
        <!-- 变量提示：常用 SQL 原样保存模板，这里只做识别展示，填值仍发生在主编辑器执行时 -->
        <div v-if="formVariableNames.length" class="snippet-vars-hint">
          识别到 {{ formVariableNames.length }} 个变量：{{ formVariableNames.join('、') }}——模板原样保存，「使用」写回编辑器后会自动出现变量填值框
        </div>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveForm">保存</el-button>
      </template>
    </el-dialog>
  </el-dialog>
</template>

<script setup name="SqlSnippetDialog">
import { ElMessage, ElMessageBox } from 'element-plus'
import { format } from 'sql-formatter'
import { createUnidataSqlSnippet, listUnidataSqlSnippets, removeUnidataSqlSnippet, updateUnidataSqlSnippet } from '@/api/unidata'
import { extractSqlVariables, validateSqlTemplate } from '@/utils/unidataSqlVariables'
import SqlAceEditor from './SqlAceEditor.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  // 格式化方言跟随页面当前数据源类型（spark/mysql/oracle），由 index.vue 传入
  formatLanguage: { type: String, default: 'spark' },
})
const emit = defineEmits(['update:modelValue', 'apply'])

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const scope = ref('mine')
const list = ref([])
const keyword = ref('')
const loading = ref(false)
const formVisible = ref(false)
const saving = ref(false)
const form = ref({ snippetId: '', snippetName: '', remark: '', sql: '' })

/* 表单 SQL 里识别到的 ${变量} 名（去重），仅用于提示；模板原样入库不做替换。 */
const formVariableNames = computed(() => extractSqlVariables(form.value.sql))

/* 格式化 SQL：方言跟随页面当前数据源；解析失败只提示、不改内容（与主编辑器一致）。 */
function formatSql() {
  if (!form.value.sql.trim()) return ElMessage.warning('请输入 SQL')
  try {
    form.value.sql = format(form.value.sql, { language: props.formatLanguage || 'spark', keywordCase: 'upper', tabWidth: 2, linesBetweenQueries: 2 })
  } catch (error) {
    ElMessage.error(`格式化失败：${error?.message || '语法无法解析'}`)
  }
}

/* 列表搜索：按名称/备注/SQL/创建人做本机过滤（常用 SQL 数量小，无需服务端分页）。 */
const filteredList = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return list.value
  return list.value.filter(row =>
    [row.snippetName, row.remark, row.sql, row.creator].some(value => String(value || '').toLowerCase().includes(kw))
  )
})
const emptyText = computed(() => (keyword.value.trim() ? '没有匹配的常用 SQL' : '暂无常用 SQL，点「新增」或把编辑器里的 SQL 保存为常用'))

/* 拉取常用 SQL 列表；scope 切换或弹窗打开时都会触发。 */
function loadList() {
  loading.value = true
  listUnidataSqlSnippets(scope.value)
    .then(response => { list.value = response.data || [] })
    .catch(error => { ElMessage.error(error?.message || '加载常用 SQL 失败') })
    .finally(() => { loading.value = false })
}

/* 弹窗每次打开都拉一次列表：此前只在切换范围时加载，导致首次打开看到空列表；
   同时清空上次的搜索词。 */
watch(visible, value => {
  if (!value) return
  keyword.value = ''
  loadList()
})

/* 新增（可预填当前编辑器 SQL）或进入编辑态，打开内层表单弹窗。 */
function openCreate(prefillSql = '') {
  form.value = { snippetId: '', snippetName: '', remark: '', sql: prefillSql }
  formVisible.value = true
}

function openEdit(row) {
  form.value = { snippetId: row.snippetId, snippetName: row.snippetName, remark: row.remark, sql: row.sql }
  formVisible.value = true
}

/* 保存表单：有 snippetId 走编辑，否则新增；成功后刷新列表。
   只校验模板合法性（空占位符 ${}），不强校验只读/语法——片段是待复用模板，执行时才在主编辑器校验。 */
function saveForm() {
  if (!form.value.snippetName.trim()) return ElMessage.warning('请填写名称')
  if (!form.value.sql.trim()) return ElMessage.warning('SQL 不能为空')
  const templateError = validateSqlTemplate(form.value.sql)
  if (templateError) return ElMessage.error(templateError)
  saving.value = true
  const payload = { snippetName: form.value.snippetName.trim(), remark: form.value.remark.trim(), sql: form.value.sql }
  const requestPromise = form.value.snippetId
    ? updateUnidataSqlSnippet(form.value.snippetId, payload)
    : createUnidataSqlSnippet(payload)
  requestPromise
    .then(() => {
      ElMessage.success('保存成功')
      formVisible.value = false
      loadList()
    })
    .catch(error => { ElMessage.error(error?.message || '保存失败') })
    .finally(() => { saving.value = false })
}

/* 使用：把 SQL 写回主页面编辑器并关闭弹窗。 */
function apply(row) {
  emit('apply', row.sql)
  visible.value = false
}

/* 删除（仅创建人可见入口），二次确认后软删。 */
function remove(row) {
  ElMessageBox.confirm(`确定删除常用 SQL「${row.snippetName}」？`, '提示', { type: 'warning' })
    .then(() => removeUnidataSqlSnippet(row.snippetId))
    .then(() => {
      ElMessage.success('删除成功')
      loadList()
    })
    .catch(error => {
      if (error !== 'cancel' && error?.message) ElMessage.error(error.message)
    })
}

defineExpose({ openCreate })
</script>

<style scoped>
.snippet-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 10px; }
.snippet-toolbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.snippet-toolbar-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.snippet-toolbar-right .el-button + .el-button { margin-left: 0; }
.snippet-search { width: 220px; }
.snippet-sql { font-family: Consolas, Monaco, monospace; }
.snippet-form-sql { width: 100%; min-width: 0; }
.snippet-vars-hint { margin: 2px 0 0 64px; color: var(--el-text-color-placeholder); font-size: 12px; line-height: 1.6; }
</style>
