<template>
  <el-dialog v-model="visible" title="常用 SQL" width="880px" append-to-body class="snippet-dialog">
    <div class="snippet-toolbar">
      <el-radio-group v-model="scope" size="small" @change="loadList">
        <el-radio-button value="mine">仅我的</el-radio-button>
        <el-radio-button value="all">全部用户</el-radio-button>
      </el-radio-group>
      <el-button type="primary" size="small" icon="Plus" @click="openCreate()">新增</el-button>
    </div>
    <el-table v-loading="loading" :data="list" size="small" border max-height="380" class="snippet-table">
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
    <el-empty v-if="!loading && !list.length" description="暂无常用 SQL，点「新增」或把编辑器里的 SQL 保存为常用" :image-size="70" />

    <el-dialog v-model="formVisible" :title="form.snippetId ? '编辑常用 SQL' : '新增常用 SQL'" width="600px" append-to-body>
      <el-form label-width="64px">
        <el-form-item label="名称" required>
          <el-input v-model="form.snippetName" maxlength="64" show-word-limit placeholder="例如：订单量日趋势" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" maxlength="256" show-word-limit placeholder="用途说明（可选）" />
        </el-form-item>
        <el-form-item label="SQL" required>
          <el-input
            v-model="form.sql"
            type="textarea"
            :rows="8"
            maxlength="20000"
            show-word-limit
            class="snippet-form-sql"
            placeholder="只读 SQL"
          />
        </el-form-item>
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
import { createUnidataSqlSnippet, listUnidataSqlSnippets, removeUnidataSqlSnippet, updateUnidataSqlSnippet } from '@/api/unidata'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'apply'])

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const scope = ref('mine')
const list = ref([])
const loading = ref(false)
const formVisible = ref(false)
const saving = ref(false)
const form = ref({ snippetId: '', snippetName: '', remark: '', sql: '' })

/* 拉取常用 SQL 列表；scope 切换或弹窗打开时都会触发。 */
function loadList() {
  loading.value = true
  listUnidataSqlSnippets(scope.value)
    .then(response => { list.value = response.data || [] })
    .catch(error => { ElMessage.error(error?.message || '加载常用 SQL 失败') })
    .finally(() => { loading.value = false })
}

/* 新增（可预填当前编辑器 SQL）或进入编辑态，打开内层表单弹窗。 */
function openCreate(prefillSql = '') {
  form.value = { snippetId: '', snippetName: '', remark: '', sql: prefillSql }
  formVisible.value = true
}

function openEdit(row) {
  form.value = { snippetId: row.snippetId, snippetName: row.snippetName, remark: row.remark, sql: row.sql }
  formVisible.value = true
}

/* 保存表单：有 snippetId 走编辑，否则新增；成功后刷新列表。 */
function saveForm() {
  if (!form.value.snippetName.trim()) return ElMessage.warning('请填写名称')
  if (!form.value.sql.trim()) return ElMessage.warning('SQL 不能为空')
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
.snippet-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.snippet-sql { font-family: Consolas, Monaco, monospace; }
.snippet-form-sql :deep(textarea) { font-family: Consolas, Monaco, monospace; }
</style>
