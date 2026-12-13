<template>
  <div class="app-container list-page">
    <el-card shadow="never" class="toolbar-card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="$t('unidata.datasource.searchPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="loadPage(1)"
        />
        <el-button type="primary" icon="Search" @click="loadPage(1)">{{ $t('unidata.datasource.search') }}</el-button>
        <el-button icon="Refresh" @click="onReset">{{ $t('unidata.datasource.reset') }}</el-button>
        <el-button type="primary" icon="Plus" class="add-btn" @click="openCreate">{{ $t('unidata.datasource.add') }}</el-button>
        <span class="toolbar-hint">
          {{ $t('unidata.datasource.toolbarHint') }}
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="table-card">
      <div class="table-wrap">
        <el-table v-loading="loading" :data="rows" stripe height="100%">
        <el-table-column :label="$t('unidata.datasource.colCode')" prop="sourceCode" min-width="110" show-overflow-tooltip />
        <el-table-column :label="$t('unidata.datasource.colName')" prop="sourceName" min-width="130" show-overflow-tooltip />
        <el-table-column :label="$t('unidata.datasource.colType')" width="150">
          <template #default="{ row }">
            <el-tag :type="typeTagMap[row.sourceType] || 'info'" effect="plain">{{ typeLabel(row.sourceType) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colConnection')" min-width="230" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="isGatewayFamily(row.sourceType)">{{ row.baseUrl }} · {{ row.workbenchCode }}</span>
            <span v-else>{{ row.host }}:{{ row.port }}/{{ row.dbName || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colCredential')" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="isGatewayFamily(row.sourceType)">{{ $t('unidata.datasource.credentialBinding', { id: row.credentialBindingId }) }}</span>
            <span v-else>{{ row.username }}{{ row.hasPassword ? $t('unidata.datasource.passwordSet') : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colProxy')" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.useAgentProxy" type="success" effect="plain" size="small">{{ $t('unidata.datasource.proxyOn') }}</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colAiQuery')" width="90" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.aiQueryEnabled" type="warning" effect="plain" size="small">{{ $t('unidata.datasource.aiAuthorized') }}</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colDefaultEngine')" width="100">
          <template #default="{ row }">{{ row.defaultEngine || '-' }}</template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colStatus')" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'danger'" effect="light">{{ row.enabled ? $t('unidata.datasource.enabled') : $t('unidata.datasource.disabled') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.datasource.colUpdateTime')" prop="updateTime" width="160" />
        <el-table-column :label="$t('unidata.datasource.colAction')" width="210" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!isGatewayFamily(row.sourceType)"
              link
              type="primary"
              icon="Connection"
              @click="onTestRow(row)"
            >
              {{ $t('unidata.datasource.test') }}
            </el-button>
            <el-button link type="primary" icon="Edit" @click="openEdit(row)">{{ $t('unidata.datasource.edit') }}</el-button>
            <el-button link type="danger" icon="Delete" @click="onRemove(row)">{{ $t('unidata.datasource.delete') }}</el-button>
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
import { useI18n } from 'vue-i18n'
import { listDatasources, removeDatasource, testDatasourceConnection } from '@/api/unidata'
import DataSourceFormDialog from './components/DataSourceFormDialog.vue'

const { proxy } = getCurrentInstance()
const { t } = useI18n()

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
    unidata: t('unidata.datasource.typeGateway'),
    unidata_grid: t('unidata.datasource.typeGrid'),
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
    .catch(error => proxy.$modal.msgError(error?.message || t('unidata.datasource.loadFailed')))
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
  proxy.$modal.confirm(t('unidata.datasource.testConfirm', { name: row.sourceName })).then(async () => {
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
        proxy.$modal.msgSuccess(t('unidata.datasource.connectSuccess', { ms: data.elapsedMs ?? '-' }))
      } else {
        proxy.$modal.msgError(t('unidata.datasource.connectFailed', { reason: data.message || t('unidata.datasource.connectFailedUnknown') }))
      }
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('unidata.datasource.testFailed'))
    }
  }).catch(() => {})
}

function onRemove(row) {
  proxy.$modal
    .confirm(t('unidata.datasource.deleteConfirm', { name: row.sourceName, code: row.sourceCode }))
    .then(async () => {
      await removeDatasource(row.datasourceId)
      proxy.$modal.msgSuccess(t('unidata.datasource.deleteSuccess'))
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
