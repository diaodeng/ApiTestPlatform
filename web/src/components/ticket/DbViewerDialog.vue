<template>
  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    fullscreen
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    class="ticket-db-viewer-dialog"
    @closed="handleClosed"
  >
    <div class="db-viewer-content" v-loading="exporting" :element-loading-text="$t('ticketMain.dbViewer.exporting')">
      <!-- 顶部工具栏：数据库文件选择 + 基本信息 + 刷新 -->
      <div class="db-viewer-toolbar">
        <span class="db-viewer-label">{{ $t('ticketMain.dbViewer.database') }}</span>
        <el-select
          v-model="activeFile"
          size="small"
          class="db-file-select"
          :disabled="preparing || !dbFiles.length"
          :placeholder="$t('ticketMain.dbViewer.noDbFiles')"
          @change="handleFileChange"
        >
          <el-option v-for="item in dbFiles" :key="item.file" :label="item.label" :value="item.file" />
        </el-select>
        <el-tag v-if="activeFileMeta" size="small" type="info">{{ activeFileMeta.sizeText }}</el-tag>
        <el-tag v-if="activeFileMeta" size="small" type="info">{{ $t('ticketMain.dbViewer.objectCount', { n: activeFileMeta.tableCount }) }}</el-tag>
        <el-button size="small" icon="Refresh" :disabled="!activeFile || catalogLoading" @click="reloadCatalog">
          {{ $t('ticketMain.common.refresh') }}
        </el-button>
        <span class="db-viewer-hint">{{ $t('ticketMain.dbViewer.toolbarHint') }}</span>
      </div>

      <el-alert
        v-if="!preparing && !dbFiles.length"
        class="db-viewer-alert"
        type="warning"
        show-icon
        :closable="false"
        :title="$t('ticketMain.dbViewer.noDbAlertTitle')"
        :description="$t('ticketMain.dbViewer.noDbAlertDesc')"
      />

      <div class="db-viewer-body">
        <!-- 左侧：表 / 字段树 -->
        <div class="db-viewer-tree-pane">
          <div class="db-tree-header">
            <el-input v-model="treeFilter" size="small" :placeholder="$t('ticketMain.dbViewer.treeFilterPlaceholder')" clearable />
            <el-button link type="primary" size="small" :disabled="!treeData.length" @click="toggleExpandAll">
              {{ expandAll ? $t('ticketMain.common.collapse') : $t('ticketMain.common.expand') }}
            </el-button>
          </div>
          <div class="db-tree-scroll" v-loading="catalogLoading">
            <el-tree
              ref="treeRef"
              :key="treeKey"
              :data="treeData"
              :props="treeProps"
              node-key="key"
              highlight-current
              :default-expand-all="expandAll"
              :expand-on-click-node="false"
              :filter-node-method="filterNode"
              @node-click="handleNodeClick"
            >
              <template #default="{ data }">
                <span v-if="data.type === 'column'" class="db-node db-node-column" :title="`${data.name} ${data.columnType}`">
                  <span class="db-node-icon">•</span>
                  <span class="db-node-name">{{ data.name }}</span>
                  <span class="db-node-type">{{ data.columnType }}</span>
                  <el-tag v-if="data.primaryKey" size="small" type="warning" effect="plain">PK</el-tag>
                </span>
                <span v-else class="db-node" :title="data.name" @dblclick.stop="handleNodeDblClick(data)">
                  <el-icon class="db-node-icon"><Grid /></el-icon>
                  <span class="db-node-name">{{ data.name }}</span>
                  <el-tag v-if="data.type === 'view'" size="small" type="success" effect="plain">{{ $t('ticketMain.dbViewer.viewTag') }}</el-tag>
                  <span class="db-node-extra">{{ data.rowCountText }}</span>
                </span>
              </template>
            </el-tree>
            <el-empty
              v-if="!catalogLoading && !treeData.length && activeFile"
              :description="$t('ticketMain.dbViewer.emptyCatalog')"
              :image-size="70"
            />
          </div>
        </div>

        <!-- 右侧：数据浏览 / SQL 查询 -->
        <div class="db-viewer-main">
          <el-tabs v-model="activeTab" class="db-viewer-tabs">
            <el-tab-pane :label="$t('ticketMain.dbViewer.tabDataBrowse')" name="data">
              <div class="db-data-pane">
                <div class="db-data-toolbar">
                  <span class="db-table-name" :title="activeTable">{{ activeTable || $t('ticketMain.dbViewer.noTableSelected') }}</span>
                  <el-tag v-if="activeTable" size="small" type="info">{{ totalText }}</el-tag>
                  <el-button size="small" icon="Refresh" :disabled="!activeTable || tableLoading" @click="loadRows">
                    {{ $t('ticketMain.common.refresh') }}
                  </el-button>
                </div>
                <DbResultGrid
                  class="db-data-grid"
                  :columns="tableColumns"
                  :rows="tableRows"
                  :loading="tableLoading"
                  :sortable="true"
                  :meta-text="rowsMetaText"
                  :cell-context="tableCellContext"
                  @sort-change="handleSortChange"
                  @export="format => handleExport(format, 'table')"
                />
                <pagination
                  v-show="activeTable && paginationTotal > 0"
                  v-model:page="page"
                  v-model:limit="pageSize"
                  :page-sizes="[20, 50, 100, 200]"
                  :total="paginationTotal"
                  @pagination="loadRows"
                />
              </div>
            </el-tab-pane>

            <el-tab-pane :label="$t('ticketMain.dbViewer.tabSqlQuery')" name="sql">
              <div class="db-sql-pane">
                <div class="db-sql-toolbar">
                  <el-button type="primary" size="small" :loading="sqlLoading" @click="runSql">{{ $t('ticketMain.dbViewer.runQuery') }}</el-button>
                  <el-button size="small" icon="MagicStick" :disabled="!activeTable" @click="fillTableSql">
                    {{ $t('ticketMain.dbViewer.generateTemplate') }}
                  </el-button>
                  <el-button size="small" icon="Delete" @click="clearSql">{{ $t('ticketMain.dbViewer.clear') }}</el-button>
                  <el-input-number
                    v-model="sqlMaxRows"
                    size="small"
                    :min="1"
                    :max="5000"
                    :step="100"
                    :controls="false"
                    class="db-sql-limit"
                  />
                  <span class="db-sql-hint">{{ $t('ticketMain.dbViewer.sqlHint') }}</span>
                </div>
                <el-input
                  v-model="sqlText"
                  type="textarea"
                  class="db-sql-editor"
                  :placeholder="$t('ticketMain.dbViewer.sqlEditorPlaceholder')"
                  resize="none"
                  @keydown.ctrl.enter.prevent="runSql"
                />
                <el-alert
                  v-if="sqlError"
                  class="db-sql-error"
                  type="error"
                  show-icon
                  :closable="false"
                  :title="sqlError"
                />
                <DbResultGrid
                  class="db-sql-grid"
                  :columns="sqlColumns"
                  :rows="sqlRows"
                  :loading="sqlLoading"
                  :truncated="Boolean(sqlResult?.truncated)"
                  :meta-text="sqlMetaText"
                  :cell-context="sqlCellContext"
                  @export="format => handleExport(format, 'sql')"
                />
              </div>
            </el-tab-pane>
          </el-tabs>
        </div>
      </div>

      <!-- 准备中遮罩：远程下载与解压阶段 -->
      <div v-if="preparing" class="db-viewer-overlay">
        <div class="db-viewer-overlay-content">
          <el-icon class="db-viewer-overlay-spinner" :size="42"><Loading /></el-icon>
          <span class="db-viewer-overlay-title">{{ $t('ticketMain.dbViewer.preparingTitle') }}</span>
          <el-progress :percentage="prepareProgress" :stroke-width="8" class="db-viewer-overlay-progress" />
          <span class="db-viewer-overlay-hint">{{ prepareMessage || $t('ticketMain.dbViewer.preparingHint') }}</span>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup name="DbViewerDialog">
import { saveAs } from 'file-saver'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { prepareTicketLogs } from '@/api/ticket/logPull'
import {
  exportTicketDb,
  getTicketDbCatalog,
  listTicketDbFiles,
  listTicketDbRows,
  queryTicketDb
} from '@/api/ticket/ticketDb'
import { useLogPrepareProgress } from '@/views/ticket/hooks/useLogPrepareProgress'
import DbResultGrid from './DbResultGrid.vue'

const { t } = useI18n()

const props = defineProps({
  /** 弹窗显隐 */
  modelValue: { type: Boolean, default: false },
  /** 日志拉取记录：{ id, ticketId, ticketNo } */
  record: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['update:modelValue'])

const { prepareWithDownloadProgress, getDownloadProgress } = useLogPrepareProgress()

const treeRef = ref(null)
const treeFilter = ref('')
// 表树默认折叠：只展示表/视图清单，字段按需点箭头展开，避免几百张表时一次性铺满
const expandAll = ref(false)
const treeKey = ref(0)
const treeProps = { label: 'name', children: 'children' }

const preparing = ref(false)
const prepareProgress = ref(0)
const prepareMessage = ref('')
const dbFiles = ref([])
const activeFile = ref('')
const catalog = ref({ tables: [] })
const catalogLoading = ref(false)

const activeTab = ref('data')
const activeTable = ref('')
const tableColumns = ref([])
const tableRows = ref([])
const tableTotal = ref(null)
const tableHasNext = ref(false)
// 后端返回的行标识键（表有 rowid 时非空），双击单元格补全完整内容时使用
const tableRowIdKey = ref('')
const tableLoading = ref(false)
const page = ref(1)
const pageSize = ref(50)
const orderBy = ref('')
const order = ref('asc')
const rowsElapsedMs = ref(0)

const sqlText = ref('')
const sqlLoading = ref(false)
const sqlError = ref('')
const sqlResult = ref(null)
const sqlMaxRows = ref(500)
const exporting = ref(false)

let progressTimer = null

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value)
})

const dialogTitle = computed(() => {
  const ticketNo = String(props.record?.ticketNo || '').trim()
  return ticketNo ? `${t('ticketMain.dbViewer.dialogTitle')} · ${ticketNo}` : t('ticketMain.dbViewer.dialogTitle')
})

const activeFileMeta = computed(() => dbFiles.value.find(item => item.file === activeFile.value) || null)

/**
 * 表/视图/字段树数据：表在前、视图在后，字段挂在表节点下。
 * @returns {Array<object>} el-tree 数据
 */
const treeData = computed(() =>
  (catalog.value?.tables || []).map(table => ({
    key: `${table.type}:${table.name}`,
    type: table.type === 'view' ? 'view' : 'table',
    name: table.name,
    rowCountText: table.rowCount === null || table.rowCount === undefined ? t('ticketMain.dbViewer.rowCountUnknown') : t('ticketMain.dbViewer.rowCount', { n: table.rowCount }),
    children: (table.columns || []).map(column => ({
      key: `${table.type}:${table.name}:${column.name}`,
      type: 'column',
      name: column.name,
      columnType: column.type || '-',
      primaryKey: Boolean(column.primaryKey)
    }))
  }))
)

/**
 * 分页总数：后端行数统计超时（null）时按当前页与是否有下一页估算，保证翻页可用。
 * @returns {number} 分页组件使用的总数
 */
const paginationTotal = computed(() => {
  if (tableTotal.value !== null && tableTotal.value !== undefined) return tableTotal.value
  const base = (page.value - 1) * pageSize.value + tableRows.value.length
  return tableHasNext.value ? base + 1 : base
})

const totalText = computed(() => {
  if (tableTotal.value === null || tableTotal.value === undefined) return t('ticketMain.dbViewer.totalUnknown')
  return t('ticketMain.dbViewer.totalRows', { n: tableTotal.value })
})

const rowsMetaText = computed(() => {
  if (!activeTable.value) return ''
  const parts = [t('ticketMain.dbViewer.pageRows', { n: tableRows.value.length })]
  if (rowsElapsedMs.value) parts.push(t('ticketMain.dbViewer.elapsedMs', { n: rowsElapsedMs.value }))
  parts.push(t('ticketMain.dbViewer.sortHint'))
  parts.push(t('ticketMain.dbViewer.dblClickHint'))
  return parts.join(' · ')
})

/**
 * 表数据页的单元格补全上下文（含行标识键，供双击时按行拉取完整内容）。
 */
const tableCellContext = computed(() => ({
  ticketId: Number(props.record?.ticketId || 0),
  recordId: props.record?.id,
  file: activeFile.value,
  table: activeTable.value,
  rowIdKey: tableRowIdKey.value
}))

/**
 * SQL 结果页没有来源表与行标识，仅支持查看已有值（双击会提示原因）。
 */
const sqlCellContext = computed(() => ({
  ticketId: Number(props.record?.ticketId || 0),
  recordId: props.record?.id,
  file: activeFile.value,
  table: '',
  rowIdKey: ''
}))

const sqlColumns = computed(() => sqlResult.value?.columns || [])
const sqlRows = computed(() => sqlResult.value?.rows || [])

const sqlMetaText = computed(() => {
  if (!sqlResult.value) return t('ticketMain.dbViewer.sqlResultEmpty')
  const parts = []
  if (sqlResult.value.sqlType) parts.push(sqlResult.value.sqlType)
  parts.push(t('ticketMain.dbViewer.rowCount', { n: sqlResult.value.rowCount }))
  parts.push(t('ticketMain.dbViewer.elapsedMs', { n: sqlResult.value.elapsedMs }))
  if (sqlResult.value.truncated) parts.push(t('ticketMain.dbViewer.sqlTruncated'))
  parts.push(t('ticketMain.dbViewer.dblClickHint'))
  return parts.join(' · ')
})

/**
 * 打开弹窗：先复用日志准备链路下载并解压归档，再加载 DB 文件与目录。
 */
watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    startSession()
  }
)

/**
 * 监听表树过滤输入，实时过滤表名与字段名。
 */
watch(treeFilter, (value) => {
  treeRef.value?.filter(String(value || ''))
})

/**
 * 启动一次 DB 查看会话：准备目录 -> 文件列表 -> 目录 -> 默认表数据。
 * @returns {Promise<void>} 完成后的 Promise
 */
async function startSession() {
  const ticketId = Number(props.record?.ticketId || 0)
  const recordId = props.record?.id
  resetState()
  if (!recordId) {
    ElMessage.warning(t('ticketMain.dbViewer.msgMissingRecordId'))
    return
  }
  preparing.value = true
  prepareProgress.value = 0
  prepareMessage.value = t('ticketMain.dbViewer.preparingTitle')
  startProgressTimer(ticketId, recordId)
  try {
    await prepareWithDownloadProgress(ticketId, recordId, () => prepareTicketLogs(ticketId, recordId))
    if (!visible.value) return
    await loadDbFiles(ticketId, recordId)
  } catch (error) {
    ElMessage.error(error?.message || t('ticketMain.dbViewer.msgPrepareFailed'))
  } finally {
    stopProgressTimer()
    preparing.value = false
  }
}

/**
 * 轮询日志准备进度，把远程下载百分比同步到遮罩进度条。
 * @param {number} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {void} 无返回值
 */
function startProgressTimer(ticketId, recordId) {
  stopProgressTimer()
  progressTimer = window.setInterval(() => {
    const progress = getDownloadProgress(ticketId, recordId)
    if (!progress) return
    prepareProgress.value = Number(progress.percentage || 0)
    prepareMessage.value = progress.message || t('ticketMain.dbViewer.downloadingArchive')
  }, 400)
}

/**
 * 停止进度轮询。
 * @returns {void} 无返回值
 */
function stopProgressTimer() {
  if (progressTimer) {
    window.clearInterval(progressTimer)
    progressTimer = null
  }
}

/**
 * 加载解析目录中的数据库文件，默认选中第一个并读取目录。
 * @param {number} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {Promise<void>} 完成后的 Promise
 */
async function loadDbFiles(ticketId, recordId) {
  const response = await listTicketDbFiles(ticketId, recordId)
  if (!visible.value) return
  const files = response?.data || []
  dbFiles.value = files.map(item => ({
    ...item,
    label: `${item.file}（${formatSize(item.size)}，${item.tableCount ?? 0} ${t('ticketMain.dbViewer.objectsUnit')}）`
  }))
  if (!dbFiles.value.length) {
    activeFile.value = ''
    catalog.value = { tables: [] }
    return
  }
  activeFile.value = dbFiles.value[0].file
  await loadCatalog()
}

/**
 * 读取当前数据库文件的表/字段目录，并加载目标表（默认第一张表）的数据。
 * @param {string} preferredTable 优先保留的表名，空值时取第一张表
 * @returns {Promise<void>} 完成后的 Promise
 */
async function loadCatalog(preferredTable = '') {
  if (!activeFile.value) return
  catalogLoading.value = true
  try {
    const response = await getTicketDbCatalog(buildBaseParams())
    if (!visible.value) return
    catalog.value = response?.data || { tables: [] }
    const tables = catalog.value.tables || []
    const target = preferredTable && tables.some(table => table.name === preferredTable)
      ? preferredTable
      : tables[0]?.name || ''
    if (target) {
      activeTable.value = target
      page.value = 1
      orderBy.value = ''
      await loadRows()
    } else {
      activeTable.value = ''
      tableColumns.value = []
      tableRows.value = []
      tableTotal.value = null
      tableRowIdKey.value = ''
    }
  } catch (error) {
    catalog.value = { tables: [] }
    ElMessage.error(error?.message || t('ticketMain.dbViewer.msgLoadCatalogFailed'))
  } finally {
    catalogLoading.value = false
  }
}

/**
 * 刷新目录（保留当前选中的表）。
 * @returns {Promise<void>} 完成后的 Promise
 */
async function reloadCatalog() {
  await loadCatalog(activeTable.value)
}

/**
 * 数据库文件切换：重新读取目录并清空 SQL 结果。
 * @returns {Promise<void>} 完成后的 Promise
 */
async function handleFileChange() {
  activeTable.value = ''
  tableColumns.value = []
  tableRows.value = []
  tableTotal.value = null
  tableRowIdKey.value = ''
  sqlResult.value = null
  sqlError.value = ''
  await loadCatalog()
}

/**
 * 分页读取当前表数据。
 * @returns {Promise<void>} 完成后的 Promise
 */
async function loadRows() {
  if (!activeTable.value || !activeFile.value) return
  tableLoading.value = true
  try {
    const response = await listTicketDbRows({
      ...buildBaseParams(),
      table: activeTable.value,
      page: page.value,
      pageSize: pageSize.value,
      orderBy: orderBy.value || undefined,
      order: order.value
    })
    if (!visible.value) return
    const data = response?.data || {}
    tableColumns.value = (data.columns || []).map(column => ({ name: column.name, type: column.type }))
    tableRows.value = data.rows || []
    tableTotal.value = data.total ?? null
    tableHasNext.value = Boolean(data.hasNext)
    tableRowIdKey.value = data.rowIdKey || ''
    rowsElapsedMs.value = data.elapsedMs || 0
  } catch (error) {
    ElMessage.error(error?.message || t('ticketMain.dbViewer.msgLoadRowsFailed'))
  } finally {
    tableLoading.value = false
  }
}

/**
 * 点击表节点：仅高亮，不加载数据（双击才加载，避免误触发大表查询）。
 * @param {object} data 树节点数据
 * @returns {void} 无返回值
 */
function handleNodeClick(data) {
  if (data?.type === 'column') return
}

/**
 * 双击表/视图节点：切换到数据浏览并加载第一页。
 * @param {object} data 树节点数据
 * @returns {Promise<void>} 完成后的 Promise
 */
async function handleNodeDblClick(data) {
  if (!data || data.type === 'column') return
  activeTab.value = 'data'
  activeTable.value = data.name
  page.value = 1
  orderBy.value = ''
  order.value = 'asc'
  await loadRows()
}

/**
 * 表头排序：交给后端按字段排序（避免只排当前页）。
 * @param {object} payload Element Plus 排序事件参数
 * @returns {void} 无返回值
 */
function handleSortChange(payload) {
  const { prop, order: sortOrder } = payload || {}
  if (!sortOrder) {
    orderBy.value = ''
    order.value = 'asc'
  } else {
    orderBy.value = prop || ''
    order.value = sortOrder === 'descending' ? 'desc' : 'asc'
  }
  page.value = 1
  loadRows()
}

/**
 * 展开/折叠全部表节点。
 * @returns {void} 无返回值
 */
function toggleExpandAll() {
  expandAll.value = !expandAll.value
  treeKey.value += 1
}

/**
 * 表树过滤：同时匹配表名与字段名。
 * @param {string} value 过滤关键字
 * @param {object} data 节点数据
 * @returns {boolean} 是否命中
 */
function filterNode(value, data) {
  const keyword = String(value || '').trim().toLowerCase()
  if (!keyword) return true
  return String(data?.name || '').toLowerCase().includes(keyword)
}

/**
 * 执行只读 SQL。
 * @returns {Promise<void>} 完成后的 Promise
 */
async function runSql() {
  const sql = String(sqlText.value || '').trim()
  if (!activeFile.value) {
    ElMessage.warning(t('ticketMain.dbViewer.msgSelectDbFile'))
    return
  }
  if (!sql) {
    ElMessage.warning(t('ticketMain.dbViewer.msgInputSql'))
    return
  }
  sqlLoading.value = true
  sqlError.value = ''
  try {
    const response = await queryTicketDb({
      ...buildBaseParams(),
      sql,
      maxRows: sqlMaxRows.value,
      timeoutSeconds: 15
    })
    const data = response?.data || {}
    sqlResult.value = {
      columns: (data.columns || []).map((name, index) => ({
        name,
        type: (data.columnTypes || [])[index] || ''
      })),
      rows: data.rows || [],
      rowCount: data.rowCount || 0,
      truncated: Boolean(data.truncated),
      elapsedMs: data.elapsedMs || 0,
      sqlType: data.sqlType || ''
    }
  } catch (error) {
    sqlResult.value = null
    sqlError.value = error?.message || t('ticketMain.dbViewer.msgSqlFailed')
  } finally {
    sqlLoading.value = false
  }
}

/**
 * 用当前选中表生成一条 SELECT 模板，降低手写 SQL 成本。
 * @returns {void} 无返回值
 */
function fillTableSql() {
  if (!activeTable.value) return
  sqlText.value = `SELECT * FROM "${String(activeTable.value).replace(/"/g, '""')}" LIMIT 200;`
  activeTab.value = 'sql'
}

/**
 * 清空 SQL 与结果。
 * @returns {void} 无返回值
 */
function clearSql() {
  sqlText.value = ''
  sqlResult.value = null
  sqlError.value = ''
}

/**
 * 导出当前表数据或 SQL 结果。
 * @param {string} format 导出格式：xlsx / csv
 * @param {string} source 数据来源：table / sql
 * @returns {Promise<void>} 完成后的 Promise
 */
async function handleExport(format, source) {
  if (!activeFile.value) return
  const payload = { ...buildBaseParams(), fileFormat: format }
  if (source === 'table') {
    if (!activeTable.value) {
      ElMessage.warning(t('ticketMain.dbViewer.msgSelectExportTable'))
      return
    }
    payload.table = activeTable.value
    payload.orderBy = orderBy.value || undefined
    payload.order = order.value
  } else {
    const sql = String(sqlText.value || '').trim()
    if (!sql) {
      ElMessage.warning(t('ticketMain.dbViewer.msgInputExportSql'))
      return
    }
    payload.sql = sql
  }
  exporting.value = true
  try {
    const response = await exportTicketDb(payload)
    const blob = response instanceof Blob
      ? response
      : new Blob([response], { type: format === 'csv' ? 'text/csv' : 'application/octet-stream' })
    // 后端业务错误会以 JSON 返回，Blob 请求下需要先解析出可读原因
    if ((blob.type || '').includes('json')) {
      const body = JSON.parse(await blob.text())
      throw new Error(body.msg || t('ticketMain.dbViewer.msgExportFailed'))
    }
    saveAs(blob, buildFileName(format, source))
  } catch (error) {
    ElMessage.error(error?.message || t('ticketMain.dbViewer.msgExportFailedRetry'))
  } finally {
    exporting.value = false
  }
}

/**
 * 构造所有接口共用的 ticketId/recordId/file 参数。
 * @returns {object} 基础参数
 */
function buildBaseParams() {
  return {
    ticketId: Number(props.record?.ticketId || 0),
    recordId: props.record?.id,
    file: activeFile.value
  }
}

/**
 * 生成下载文件名：库名_表名或 query_时间戳.扩展名。
 * @param {string} format 导出格式
 * @param {string} source 数据来源
 * @returns {string} 文件名
 */
function buildFileName(format, source) {
  const rawStem = String(activeFile.value || 'db').split('/').pop()
  const stem = rawStem.replace(/\.(db|sqlite3?|db3|s3db|sl3)$/i, '')
  const subject = source === 'table' ? activeTable.value || 'table' : 'query'
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:T]/g, '')
  return `${sanitizeFileName(stem)}_${sanitizeFileName(subject)}_${stamp}.${format}`
}

/**
 * 清洗文件名中的非法字符。
 * @param {string} value 原始片段
 * @returns {string} 安全片段
 */
function sanitizeFileName(value) {
  return String(value || '').replace(/[\\/:*?"<>|\s]+/g, '_') || 'db'
}

/**
 * 字节数格式化。
 * @param {number} size 字节数
 * @returns {string} 易读文本
 */
function formatSize(size) {
  const value = Number(size || 0)
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  if (value < 1024 * 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  return `${(value / 1024 / 1024 / 1024).toFixed(2)} GB`
}

/**
 * 重置弹窗内的全部查看状态。
 * @returns {void} 无返回值
 */
function resetState() {
  stopProgressTimer()
  prepareProgress.value = 0
  prepareMessage.value = ''
  dbFiles.value = []
  activeFile.value = ''
  catalog.value = { tables: [] }
  activeTab.value = 'data'
  activeTable.value = ''
  tableColumns.value = []
  tableRows.value = []
  tableTotal.value = null
  tableHasNext.value = false
  tableRowIdKey.value = ''
  page.value = 1
  pageSize.value = 50
  orderBy.value = ''
  order.value = 'asc'
  rowsElapsedMs.value = 0
  sqlText.value = ''
  sqlError.value = ''
  sqlResult.value = null
  sqlMaxRows.value = 500
  treeFilter.value = ''
  // 与打开时保持一致：下次打开仍默认折叠
  expandAll.value = false
}

/**
 * 弹窗关闭：停止轮询并清理状态。
 * @returns {void} 无返回值
 */
function handleClosed() {
  resetState()
}

onBeforeUnmount(() => {
  stopProgressTimer()
})
</script>

<style scoped>
.db-viewer-content {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 10px;
  /* 高度由弹窗 body（flex 1 1 auto）分配，不再用 calc(100vh - 140px) 估算，避免多出十几像素顶出滚动条 */
  height: 100%;
  min-height: 0;
  /* 内容宽度必须收敛在弹窗内：否则宽表会把整页撑出横向滚动条 */
  width: 100%;
  max-width: 100%;
  overflow: hidden;
}
.db-viewer-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.db-viewer-label {
  color: var(--el-text-color-secondary);
  font-size: 13px;
}
.db-file-select {
  width: 360px;
}
.db-viewer-hint {
  margin-left: auto;
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}
.db-viewer-alert {
  flex: none;
}
.db-viewer-body {
  flex: 1;
  min-height: 0;
  /* 网格列的最小宽度必须为 0，否则 1fr 列会被宽表按内容撑开（横向滚动跑到页面级） */
  min-width: 0;
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 12px;
}
.db-viewer-tree-pane {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}
.db-tree-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.db-tree-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 4px 6px 8px;
}
.db-node {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 13px;
}
.db-node-column {
  font-size: 12px;
  color: var(--el-text-color-regular);
}
.db-node-icon {
  color: var(--el-color-primary);
  font-size: 12px;
}
.db-node-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.db-node-type {
  color: var(--el-text-color-placeholder);
  font-size: 11px;
}
.db-node-extra {
  margin-left: auto;
  color: var(--el-text-color-placeholder);
  font-size: 11px;
  white-space: nowrap;
}
.db-viewer-main {
  display: flex;
  flex-direction: column;
  min-height: 0;
  /* 宽表横向滚动收敛在表格内部，主区域不允许被内容撑宽 */
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  padding: 0 10px;
}
.db-viewer-tabs {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  min-width: 0;
}
.db-viewer-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}
.db-viewer-tabs :deep(.el-tab-pane) {
  height: 100%;
  min-width: 0;
}
.db-data-pane,
.db-sql-pane {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-height: 0;
  min-width: 0;
}
.db-data-toolbar,
.db-sql-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.db-table-name {
  font-weight: 600;
  font-size: 13px;
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.db-data-grid,
.db-sql-grid {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}
.db-sql-editor {
  flex: none;
}
.db-sql-editor :deep(textarea) {
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.6;
  min-height: 120px;
}
.db-sql-limit {
  width: 90px;
}
.db-sql-hint {
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}
.db-sql-error {
  flex: none;
}
.db-viewer-overlay {
  position: absolute;
  inset: 0;
  z-index: 10;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.92);
}
.db-viewer-overlay-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  min-width: 320px;
}
.db-viewer-overlay-spinner {
  color: var(--el-color-primary);
  animation: db-viewer-spin 1s linear infinite;
}
@keyframes db-viewer-spin {
  to {
    transform: rotate(360deg);
  }
}
.db-viewer-overlay-title {
  font-size: 14px;
  font-weight: 600;
}
.db-viewer-overlay-progress {
  width: 280px;
}
.db-viewer-overlay-hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  max-width: 420px;
  text-align: center;
  word-break: break-all;
}
</style>

<style>
/*
 * DB 查看弹窗：全屏弹窗改为「头部固定 + body 撑满剩余高度」的 flex 列布局，同时解决两个弹窗级滚动条问题：
 * 1）横向：.el-dialog__body 默认 overflow:auto，宽表把内容撑宽后会出现弹窗级横向滚动条（落在窗口底部而不是表格上）；
 * 2）纵向：原先用 height: calc(100vh - 56px) 猜 body 高度，比真实可用高度多出约 16px
 *    （.el-dialog 上下内边距 32px + 头部约 40px），于是全屏弹窗右侧会多出一条只能滚十几像素的整列滚动条
 *    （2026-10-29 用户反馈"右侧怎么有个滚动条"）。改由 flex 分配高度后不再需要估算 magic number。
 * 与 LogViewerDialog 的 .ticket-log-viewer-dialog 处理方式保持一致。
 */
.el-dialog.is-fullscreen.ticket-db-viewer-dialog {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.el-dialog.is-fullscreen.ticket-db-viewer-dialog .el-dialog__header {
  flex: none;
}
.el-dialog.is-fullscreen.ticket-db-viewer-dialog .el-dialog__body {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
}
</style>