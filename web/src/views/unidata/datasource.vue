<template>
  <div class="app-container list-page">
    <el-card shadow="never" class="toolbar-card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="搜索编码 / 名称 / 主机"
          clearable
          style="width: 240px"
          @keyup.enter="loadPage(1)"
        />
        <el-button type="primary" icon="Search" @click="loadPage(1)">查询</el-button>
        <el-button icon="Refresh" @click="onReset">重置</el-button>
        <el-button type="primary" icon="Plus" class="add-btn" @click="openCreate">新增数据源</el-button>
        <span class="toolbar-hint">
          支持 Unidata 网关、执行节点与 MySQL / Oracle / OceanBase / Doris 直连；直连密码加密存储、接口不回显
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="table-card">
      <div class="table-wrap">
        <el-table v-loading="loading" :data="rows" stripe height="100%">
        <el-table-column label="编码" prop="sourceCode" min-width="110" show-overflow-tooltip />
        <el-table-column label="名称" prop="sourceName" min-width="130" show-overflow-tooltip />
        <el-table-column label="类型" width="150">
          <template #default="{ row }">
            <el-tag :type="typeTagMap[row.sourceType] || 'info'" effect="plain">{{ typeLabel(row.sourceType) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="连接信息" min-width="230" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="isGatewayFamily(row.sourceType)">{{ row.baseUrl }} · {{ row.workbenchCode }}</span>
            <span v-else>{{ row.host }}:{{ row.port }}/{{ row.dbName || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="账号 / 凭证" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="isGatewayFamily(row.sourceType)">凭证绑定 #{{ row.credentialBindingId }}</span>
            <span v-else>{{ row.username }}{{ row.hasPassword ? '（已设密码）' : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="走代理" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.useAgentProxy" type="success" effect="plain" size="small">代理</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="AI查询" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.aiQueryEnabled" type="warning" effect="plain" size="small">已授权</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="默认引擎" width="100">
          <template #default="{ row }">{{ row.defaultEngine || '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'danger'" effect="light">{{ row.enabled ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="更新时间" prop="updateTime" width="160" />
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!isGatewayFamily(row.sourceType)"
              link
              type="primary"
              icon="Connection"
              @click="onTestRow(row)"
            >
              测试
            </el-button>
            <el-button link type="primary" icon="Edit" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" icon="Delete" @click="onRemove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      </div>
      <!-- 分页固定在卡片底部：表格区域内部滚动，数据多少都不会让分页上下浮动 -->
      <div class="pager-bar">
        <pagination
          v-show="total > 0"
          v-model:page="query.pageNo"
          v-model:limit="query.pageSize"
          :total="total"
          @pagination="loadPage()"
        />
      </div>
    </el-card>

    <DataSourceFormDialog ref="formDialogRef" @saved="loadPage()" />
  </div>
</template>

<script setup name="UnidataDatasource">
import { reactive, ref } from 'vue'
import { listDatasources, removeDatasource, testDatasourceConnection } from '@/api/unidata'
import DataSourceFormDialog from './components/DataSourceFormDialog.vue'

const { proxy } = getCurrentInstance()

const loading = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ keyword: '', pageNo: 1, pageSize: 20 })
const formDialogRef = ref()

const typeTagMap = { unidata: 'warning', unidata_grid: 'warning', mysql: 'success', oracle: 'danger', oceanbase: 'primary', doris: 'info' }

/* 网关协议家族：unidata（服务端直连）与 unidata_grid（执行节点代执行）共用网关连接信息展示，且无测试按钮 */
function isGatewayFamily(sourceType) {
  return sourceType === 'unidata' || sourceType === 'unidata_grid'
}

function typeLabel(type) {
  const labels = {
    unidata: 'Unidata 网关',
    unidata_grid: '执行节点',
    mysql: 'MySQL',
    oracle: 'Oracle',
    oceanbase: 'OceanBase',
    doris: 'Doris',
  }
  return labels[type] || type
}

function loadPage(pageNo) {
  if (pageNo) query.pageNo = pageNo
  loading.value = true
  listDatasources({ keyword: query.keyword, pageNo: query.pageNo, pageSize: query.pageSize })
    .then(response => {
      rows.value = response.data?.rows || []
      total.value = response.data?.total || 0
    })
    .catch(error => proxy.$modal.msgError(error?.message || '加载数据源失败'))
    .finally(() => {
      loading.value = false
    })
}

function onReset() {
  query.keyword = ''
  loadPage(1)
}

function openCreate() {
  formDialogRef.value?.open()
}

function openEdit(row) {
  formDialogRef.value?.open({ ...row })
}

function onTestRow(row) {
  proxy.$modal.confirm(`测试数据源「${row.sourceName}」连通性？`).then(async () => {
    try {
      const response = await testDatasourceConnection({
        datasourceId: row.datasourceId,
        sourceCode: row.sourceCode,
        sourceName: row.sourceName,
        sourceType: row.sourceType,
        baseUrl: row.baseUrl,
        workbenchCode: row.workbenchCode,
        credentialBindingId: row.credentialBindingId,
        host: row.host,
        port: row.port,
        dbName: row.dbName,
        username: row.username,
        password: '',
        connectParams: row.connectParams || {},
        enabled: row.enabled,
        remark: row.remark,
      })
      const data = response.data || {}
      if (data.success) {
        proxy.$modal.msgSuccess(`连接成功（${data.elapsedMs ?? '-'} ms）`)
      } else {
        proxy.$modal.msgError(`连接失败：${data.message || '未知原因'}`)
      }
    } catch (error) {
      proxy.$modal.msgError(error?.message || '测试连接失败')
    }
  }).catch(() => {})
}

function onRemove(row) {
  proxy.$modal
    .confirm(`确认删除数据源「${row.sourceName}（${row.sourceCode}）」？查询页将不再出现该数据源。`)
    .then(async () => {
      await removeDatasource(row.datasourceId)
      proxy.$modal.msgSuccess('删除成功')
      loadPage()
    })
    .catch(() => {})
}

loadPage()
</script>

<style scoped>
/* 满高布局：工具栏固定 + 表格区内部滚动 + 分页固定在底部（不随数据量上下浮动）
   页面高度统一由全局 .list-page（calc(100vh - 120px)）提供，这里不再覆盖根高度 */
.toolbar-card { flex: 0 0 auto; }
.toolbar-card :deep(.el-card__body) { padding: 14px 16px; }
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.add-btn { margin-left: 12px; }
.toolbar-hint { color: var(--el-text-color-placeholder); font-size: 12px; margin-left: auto; }

.table-card { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; }
.table-card :deep(.el-card__body) { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; padding: 12px 16px 0; }
.table-wrap { flex: 1 1 auto; min-height: 0; overflow: hidden; }
/* 覆盖全局 .pagination-container 的固定高度与上外边距，避免压缩表格区 */
.pager-bar { flex: 0 0 auto; }
.pager-bar :deep(.pagination-container) { margin: 4px 0 6px; padding: 4px 0 !important; height: auto; }
.text-muted { color: var(--el-text-color-placeholder); }
</style>
