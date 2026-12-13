<template>
  <div class="app-container unidata-page">
    <!-- 顶部工具栏：数据源 / 引擎 / 行数 / 超时 -->
    <el-card shadow="never" class="toolbar-card">
      <el-alert
        v-if="!sources.length && !sourcesLoading"
        :title="$t('unidata.index.noSourceTitle')"
        :description="$t('unidata.index.noSourceDesc')"
        type="warning"
        show-icon
        :closable="false"
        class="source-alert"
      />
      <div class="toolbar">
        <div class="toolbar-item">
          <span class="toolbar-label">{{ $t('unidata.index.labelSource') }}</span>
          <el-select v-model="activeSource" size="small" style="width: 200px" @change="onSourceChange">
            <el-option v-for="item in sources" :key="item.code" :label="`${item.name}（${sourceTypeLabel(item.sourceType)}）`" :value="item.code" />
          </el-select>
          <!-- 开启代理的数据源：展示在线节点数，并可选「自动选择」或指定某台节点 -->
          <el-tooltip v-if="isProxySource" :content="$t('unidata.index.agentTooltipOffline')" placement="top">
            <el-tag size="small" :type="gridOnlineWorkers > 0 ? 'success' : 'danger'" class="grid-badge">
              {{ $t('unidata.index.gridBadge', { n: gridOnlineWorkers }) }}
            </el-tag>
          </el-tooltip>
          <template v-if="isProxySource">
            <span class="toolbar-label">{{ $t('unidata.index.labelAgent') }}</span>
            <el-select
              v-model="selectedAgent"
              size="small"
              style="width: 220px"
              :loading="agentNodesLoading"
              :placeholder="agentPlaceholder"
              @change="onAgentChange"
            >
              <el-option :label="$t('unidata.index.agentAutoOption')" value="" />
              <el-option v-for="node in agentNodes" :key="node.agentCode" :label="node.label" :value="node.agentCode" />
            </el-select>
            <!-- 无可用节点时把原因说清楚：没客户端在线 vs 在线但版本过旧 -->
            <el-tooltip v-if="!agentNodes.length && !agentNodesLoading" :content="unregisteredWorkers > 0 ? $t('unidata.index.agentTooltipUnregistered') : $t('unidata.index.agentTooltipOffline')" placement="top">
              <el-tag size="small" type="danger" effect="plain">
                {{ unregisteredWorkers > 0 ? $t('unidata.index.agentTagUpgrade', { n: unregisteredWorkers }) : $t('unidata.index.agentTagStartClient') }}
              </el-tag>
            </el-tooltip>
          </template>
        </div>
        <div v-if="isUnidataSource" class="toolbar-item">
          <span class="toolbar-label">{{ $t('unidata.index.labelEngine') }}</span>
          <el-select v-model="engine" size="small" style="width: 150px" :disabled="engineLoading || !engineOptions.length" :loading="engineLoading">
            <el-option v-for="option in engineOptions" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
        </div>
        <!-- 查询设置：最大行数/超时收进 Popover，顶部只保留高频项 -->
        <el-popover trigger="click" width="300" placement="bottom-start">
          <template #reference>
            <el-button size="small" icon="Setting">{{ $t('unidata.index.querySetting') }}</el-button>
          </template>
          <div class="query-setting-row">
            <span class="toolbar-label">{{ $t('unidata.index.maxRows') }}</span>
            <el-input-number v-model="maxRows" size="small" :min="1" :max="10000" :step="100" :controls="false" style="width: 110px" />
          </div>
          <div class="query-setting-row">
            <span class="toolbar-label">{{ $t('unidata.index.timeoutSeconds') }}</span>
            <el-input-number v-model="timeoutSeconds" size="small" :min="1" :max="600" :step="30" :controls="false" style="width: 110px" />
          </div>
          <div class="query-setting-tip">{{ $t('unidata.index.querySettingTip') }}</div>
        </el-popover>
      </div>
    </el-card>

    <div class="main-layout">
      <!-- 左侧：库 / 表 / 字段 懒加载树 -->
      <el-card shadow="never" class="browser-card">
        <template #header>
          <div class="browser-header">
            <span>{{ $t('unidata.index.treeHeader') }}</span>
            <span class="browser-header-actions">
              <el-tooltip :content="$t('unidata.index.collapseAll')" placement="top">
                <el-button link type="primary" icon="Fold" @click="collapseAllNodes" />
              </el-tooltip>
              <el-tooltip :content="$t('unidata.index.reloadDatabases')" placement="top">
                <el-button link type="primary" icon="Refresh" @click="refreshTree" />
              </el-tooltip>
            </span>
          </div>
        </template>
        <el-input v-model="dbFilter" :placeholder="$t('unidata.index.filterDbPlaceholder')" clearable size="small" class="db-filter" />
        <div v-loading="dbLoading" class="tree-wrap">
          <el-tree
            ref="treeRef"
            :key="treeKey"
            :props="treeProps"
            lazy
            :load="loadNode"
            node-key="key"
            :filter-node-method="filterNode"
            @node-click="onNodeClick"
            @node-contextmenu="onTreeContextmenu"
            class="db-tree"
          >
            <template #default="{ data }">
              <span v-if="data.type === 'db'" class="node-line">
                <span class="node-main" :title="data.label">{{ data.label }}</span>
                <!-- 标签降噪：stable 是常态不加标签，仅 gray 等非常规分层突出显示 -->
                <el-tag v-if="data.layer && data.layer !== 'stable'" size="small" type="warning">{{ data.layer }}</el-tag>
              </span>
              <span v-else-if="data.type === 'table'" class="node-line">
                <span class="node-main" :title="data.fullName">{{ data.label }}</span>
                <span class="node-extra">{{ data.chineseName }}</span>
                <el-button class="node-action" link type="primary" size="small" icon="Plus" :title="$t('unidata.index.insertTemplateTitle')" @click.stop="insertTableToSql(data)" />
              </span>
              <span v-else-if="data.type === 'more'" class="node-line node-more-line">
                <span v-if="data.loading" class="node-extra">{{ $t('unidata.index.loadingMore') }}</span>
                <span v-else class="node-more">{{ data.label }}</span>
              </span>
              <span v-else class="node-line">
                <span class="node-main">{{ data.label }}</span>
                <span class="node-extra node-type">{{ data.colType }}</span>
                <span class="node-extra node-comment" :title="data.comment">{{ data.comment }}</span>
              </span>
            </template>
          </el-tree>
        </div>
      </el-card>

      <!-- 右侧：SQL 编辑 + 结果（编辑器高度可拖动调整、可折叠，布局记忆在本地） -->
      <el-card ref="sqlCardRef" shadow="never" class="sql-card">
        <!-- 编辑器多标签：多个 SQL 会话并行，编辑区始终编辑当前标签页（双击标签任意区域重命名，+ 新建，× 关闭） -->
        <div class="editor-tabs-wrap" @dblclick="onEditorTabBarDblclick">
          <el-tabs
            v-model="activeEditorTabId"
            type="card"
            editable
            class="editor-tabs"
            @tab-add="addEditorTab"
            @tab-remove="removeEditorTab"
          >
            <el-tab-pane v-for="tab in editorTabs" :key="tab.id" :name="tab.id" :closable="editorTabs.length > 1">
              <template #label>
                <span class="editor-tab-label" :title="$t('unidata.index.editorTabRenameTitle')">{{ tab.name }}</span>
              </template>
            </el-tab-pane>
          </el-tabs>
        </div>
        <SqlAceEditor
          v-if="!editorCollapsed"
          ref="sqlEditorRef"
          v-model="sqlText"
          :height="`${editorHeight}px`"
          :words="editorWords"
          :placeholder="$t('unidata.index.editorPlaceholder')"
          @execute="runQuery"
          @format="formatSql"
          @save="saveCurrentSqlAsSnippet"
        />
        <!-- 变量区：SQL 中识别到 ${变量} 占位符时出现，一行一个变量；执行前全量替换 -->
        <div v-if="variableNames.length" class="sql-vars-panel">
          <span class="sql-vars-title">{{ $t('unidata.index.sqlVarsTitle', { n: variableNames.length }) }}</span>
          <div class="sql-vars-list">
            <el-input
              v-for="name in variableNames"
              :key="name"
              v-model="variableValues[name]"
              size="small"
              class="sql-var-input"
              :placeholder="$t('unidata.index.sqlVarPlaceholder', { name })"
              @keydown.enter="onVariableEnter"
            >
              <template #prepend>{{ name }}</template>
            </el-input>
          </div>
        </div>
        <div class="sql-actions">
          <el-tooltip :content="$t('unidata.index.executeTooltip')" placement="top">
            <el-button type="primary" icon="CaretRight" :loading="queryLoading" @click="runQuery">{{ $t('unidata.index.runQuery') }}</el-button>
          </el-tooltip>
          <el-tooltip :content="$t('unidata.index.clearSqlTooltip')" placement="top">
            <el-button icon="Delete" @click="sqlText = ''" />
          </el-tooltip>
          <!-- 执行历史/常用 SQL 独立按钮：高频入口直接外显，不再藏进「查询记录」下拉 -->
          <el-tooltip :content="$t('unidata.index.historyTooltip')" placement="top">
            <el-button icon="Clock" @click="historyDialogVisible = true">{{ $t('unidata.index.historyButton') }}</el-button>
          </el-tooltip>
          <el-tooltip :content="$t('unidata.index.snippetTooltip')" placement="top">
            <el-button icon="Collection" @click="snippetDialogVisible = true">{{ $t('unidata.index.snippetButton') }}</el-button>
          </el-tooltip>
          <!-- 大批量导出常驻入口：与服务端任务相关、与是否查询出结果无关，不执行查询也能发起/查看任务 -->
          <el-dropdown trigger="click" @command="onBatchExportCommand">
            <el-button icon="FolderOpened">{{ $t('unidata.index.batchExportButton') }}</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="batch" icon="Download">{{ $t('unidata.index.batchExportCreate') }}</el-dropdown-item>
                <el-dropdown-item command="tasks" icon="Tickets">{{ $t('unidata.index.batchExportTasks') }}</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <span class="shortcut-hint">{{ $t('unidata.index.shortcutHint') }}</span>
        </div>
        <!-- 查询错误面板：中文结论+建议置顶，原始堆栈默认折叠、可展开滚动、可复制 -->
        <div v-if="queryError" class="query-error-panel">
          <div class="query-error-head">
            <el-icon class="query-error-icon"><WarningFilled /></el-icon>
            <div class="query-error-main">
              <div class="query-error-summary">{{ errorInfo.summary }}</div>
              <div v-if="errorInfo.advice" class="query-error-advice">{{ $t('unidata.index.errorAdvice', { advice: errorInfo.advice }) }}</div>
            </div>
            <div class="query-error-tools">
              <el-button link size="small" icon="CopyDocument" @click="copyError">{{ $t('unidata.index.copyError') }}</el-button>
              <el-button link size="small" @click="errorRawVisible = !errorRawVisible">
                {{ errorRawVisible ? $t('unidata.index.collapseRawError') : $t('unidata.index.showRawError') }}
              </el-button>
            </div>
          </div>
          <pre v-if="errorRawVisible" class="query-error-raw">{{ queryError }}</pre>
        </div>
        <!-- 拖动分隔条：上下拖动调整编辑器高度，双击或点箭头折叠/展开 -->
        <div
          class="split-bar"
          :class="{ 'split-bar-collapsed': editorCollapsed }"
          :title="$t('unidata.index.splitBarTitle')"
          @mousedown="startEditorResize"
          @dblclick="toggleEditorCollapsed"
        >
          <span class="split-grip" />
          <el-button
            class="split-toggle"
            link
            size="small"
            :icon="editorCollapsed ? 'CaretBottom' : 'CaretTop'"
            :title="editorCollapsed ? $t('unidata.index.expandEditor') : $t('unidata.index.collapseEditor')"
            @click.stop="toggleEditorCollapsed"
          />
        </div>
        <div class="result-container">
          <QueryResultTable
            v-if="queryResult"
            :result="queryResult"
            :can-export="hasExportableResult"
            @export="onResultExport"
          />
          <div v-else-if="!queryLoading && !queryError" class="empty-tip">{{ $t('unidata.index.emptyTip') }}</div>
        </div>
      </el-card>
    </div>
    <SqlSnippetDialog ref="snippetDialogRef" v-model="snippetDialogVisible" :format-language="formatLanguage" @apply="applySnippet" />
    <QueryHistoryDialog v-model="historyDialogVisible" :history="queryHistory" @apply="applyHistorySql" @clear="clearHistory" />
    <BatchExportDialog
      ref="batchDialogRef"
      v-model="batchDialogVisible"
      :default-sql="exportDefaultSql"
      :default-variable-values="variableValues"
      :source-code="activeSource"
      :engine="engine"
      :agent-code="selectedAgent"
      :agent-label="selectedAgentLabel"
      @apply="applySnippet"
      @variables-change="updateVariableValues"
    />
    <!-- 表结构弹窗：右键表节点「查看表结构」时展示字段清单 -->
    <el-dialog v-model="structureDialogVisible" :title="$t('unidata.index.structureDialogTitle', { table: structureTable.label || '' })" width="55%" append-to-body>
      <div class="structure-head">
        <span class="structure-fullname">{{ structureTable.fullName }}</span>
        <span class="structure-count">{{ $t('unidata.index.structureColumnCount', { n: structureColumns.length }) }}</span>
      </div>
      <el-table v-loading="structureLoading" :data="structureColumns" size="small" border max-height="56vh">
        <el-table-column type="index" label="#" width="50" />
        <el-table-column prop="name" :label="$t('unidata.index.structureColName')" min-width="180" show-overflow-tooltip />
        <el-table-column prop="type" :label="$t('unidata.index.structureColType')" width="150" show-overflow-tooltip />
        <el-table-column prop="comment" :label="$t('unidata.index.structureColComment')" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">{{ row.comment || '-' }}</template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!structureLoading && !structureColumns.length" :description="$t('unidata.index.structureEmpty')" :image-size="70" />
    </el-dialog>
    <!-- 树节点右键菜单：跟随鼠标定位，点击任意处关闭。
         Teleport 到 body：app-main 带 contain: layout，会让 position: fixed 相对内容区偏移 -->
    <Teleport to="body">
      <div
        v-if="contextMenu.visible"
        class="tree-context-menu"
        :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
      >
        <div class="ctx-item" @click="onCtxCopyName">{{ $t('unidata.index.ctxCopyName') }}</div>
        <div v-if="contextMenu.data?.type === 'table'" class="ctx-item" @click="onCtxInsertTemplate">{{ $t('unidata.index.ctxInsertTemplate') }}</div>
        <div v-if="contextMenu.data?.type === 'table'" class="ctx-item" @click="onCtxCopyTableFullName">{{ $t('unidata.index.ctxCopyTableFullName') }}</div>
        <div v-if="contextMenu.data?.type === 'table'" class="ctx-item" @click="onCtxViewStructure">{{ $t('unidata.index.ctxViewStructure') }}</div>
        <div v-if="contextMenu.data?.type === 'column'" class="ctx-item" @click="onCtxCopyColumnWithTable">{{ $t('unidata.index.ctxCopyColumnWithTable') }}</div>
      </div>
    </Teleport>
  </div>
</template>

<script setup name="Unidata">
import { format } from 'sql-formatter'
import { saveAs } from 'file-saver'
import { useI18n } from 'vue-i18n'
import { executeUnidataQuery, exportUnidataResult, listGridNodes, listUnidataColumns, listUnidataDatabases, listUnidataEngines, listUnidataSources, listUnidataTables } from '@/api/unidata'
import { validateReadonlySql } from '@/utils/unidataSqlGuard'
import { applySqlVariables, extractSqlVariables, validateSqlTemplate } from '@/utils/unidataSqlVariables'
import { describeUnidataError } from '@/utils/unidataErrorTips'
import { ElMessageBox } from 'element-plus'
import QueryResultTable from './components/QueryResultTable.vue'
import SqlAceEditor from './components/SqlAceEditor.vue'
import SqlSnippetDialog from './components/SqlSnippetDialog.vue'
import QueryHistoryDialog from './components/QueryHistoryDialog.vue'
import BatchExportDialog from './components/BatchExportDialog.vue'

const { proxy } = getCurrentInstance()
const { t } = useI18n()

const sources = ref([])
const sourcesLoading = ref(false)
const activeSource = ref('')
const engine = ref('')
const engineLoading = ref(false)
const engineStatuses = ref([])
const maxRows = ref(200)
const timeoutSeconds = ref(180)

/* 当前数据源类型：网关家族（unidata/unidata_grid）走网关协议（引擎选择/权限库树）；
   是否走执行节点代理由数据源的「走代理」开关决定（unidata_grid 类型恒为开启） */
const activeSourceMeta = computed(() => sources.value.find(item => item.code === activeSource.value) || {})
const isUnidataSource = computed(() => ['unidata', 'unidata_grid'].includes(activeSourceMeta.value.sourceType || 'unidata'))
/* 是否走代理：后台已按「类型或开关」归一好（unidata_grid 恒 true），前端直接用 */
const isProxySource = computed(() => Boolean(activeSourceMeta.value.useAgentProxy))

/* 执行节点：在线数 + 节点清单（手动选择执行节点）。开代理的数据源才展示与加载 */
const gridOnlineWorkers = ref(0)
const agentNodes = ref([])
const agentNodesLoading = ref(false)
/* 在线但未注册执行节点能力的客户端数（>0 说明客户端版本过旧，需升级） */
const unregisteredWorkers = ref(0)
/* 用户手动选择的执行节点编码；空串表示自动随机选择 */
const selectedAgent = ref('')
let gridOnlineTimer = null

/* 执行节点下拉占位文案：把「没有节点」的原因直接说清楚（是否有客户端在线） */
const agentPlaceholder = computed(() => {
  if (agentNodesLoading.value) return t('unidata.index.agentPlaceholderLoading')
  if (agentNodes.value.length) return t('unidata.index.agentPlaceholderAuto')
  if (unregisteredWorkers.value > 0) {
    return t('unidata.index.agentPlaceholderUnregistered', { n: unregisteredWorkers.value })
  }
  return t('unidata.index.agentPlaceholderEmpty')
})

function loadAgentNodes() {
  if (!isProxySource.value) {
    agentNodes.value = []
    unregisteredWorkers.value = 0
    gridOnlineWorkers.value = 0
    return Promise.resolve()
  }
  agentNodesLoading.value = true
  return listGridNodes()
    .then(response => {
      const data = response.data || {}
      agentNodes.value = data.nodes || []
      unregisteredWorkers.value = data.unregisteredCount || 0
      gridOnlineWorkers.value = agentNodes.value.length
      // 已选节点离线时清空选择，回落到自动模式，避免后续请求反复报「节点不可用」
      if (selectedAgent.value && !agentNodes.value.some(node => node.agentCode === selectedAgent.value)) {
        selectedAgent.value = ''
      }
    })
    .catch(() => {
      agentNodes.value = []
      unregisteredWorkers.value = 0
      gridOnlineWorkers.value = 0
    })
    .finally(() => { agentNodesLoading.value = false })
}

watch(
  () => [activeSource.value, isProxySource.value],
  () => {
    if (gridOnlineTimer) { clearInterval(gridOnlineTimer); gridOnlineTimer = null }
    selectedAgent.value = ''
    loadAgentNodes()
    if (isProxySource.value) gridOnlineTimer = setInterval(loadAgentNodes, 30000)
  },
  { immediate: true }
)

onBeforeUnmount(() => { if (gridOnlineTimer) clearInterval(gridOnlineTimer) })

/* 切换执行节点：库表树与引擎探测结果都依赖具体节点的网络可达性，需整体重建 */
function onAgentChange() {
  engineStatuses.value = []
  engine.value = ''
  if (isUnidataSource.value) {
    // 手动指定节点时强制重新探测（不同节点的网关可达性可能不同，缓存会掩盖真实结果）
    loadEngines(true)
  }
  refreshTree()
}

function sourceTypeLabel(type) {
  const labels = { unidata: t('unidata.index.sourceTypeGateway'), unidata_grid: t('unidata.index.sourceTypeGrid'), mysql: 'MySQL', oracle: 'Oracle', oceanbase: 'OB', doris: 'Doris' }
  return labels[type] || type || t('unidata.index.sourceTypeGateway')
}

const databases = ref([])
const dbLoading = ref(false)
const dbFilter = ref('')
const treeRef = ref()
const treeKey = ref(0)
const treeProps = { label: 'label', children: 'children', isLeaf: 'isLeaf' }
/* 表清单分块大小：展开库先加载 200 张，滑到底部点「加载更多表」继续，避免一次渲染上千节点 */
const TABLE_CHUNK = 200

/* 编辑器多标签：每个标签是一个独立 SQL 会话（名称 + 内容），编辑区始终编辑当前标签页。
   标签清单与激活项持久化到本地存储（刷新恢复，等同草稿保留）；变量值仍按名字全局记忆、跨标签共用。 */
const EDITOR_TABS_KEY = 'unidata.editorTabs'

function makeEditorTabId() {
  return `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
}

function defaultEditorTab(name) {
  return { id: makeEditorTabId(), name, sql: '' }
}

/* 读取本地标签草稿：结构不符或为空时回退单个默认标签（兼容首次使用与旧版本无草稿）。 */
function loadEditorTabs() {
  const saved = loadLocalJson(EDITOR_TABS_KEY, null)
  const tabs = Array.isArray(saved?.tabs)
    ? saved.tabs
        .filter(tab => tab && tab.id && typeof tab.sql === 'string')
        .map(tab => ({ id: String(tab.id), name: String(tab.name || 'SQL'), sql: tab.sql }))
    : []
  if (!tabs.length) {
    const first = defaultEditorTab('SQL 1')
    return { tabs: [first], activeId: first.id }
  }
  const activeId = tabs.some(tab => tab.id === saved.activeId) ? String(saved.activeId) : tabs[0].id
  return { tabs, activeId }
}

const initialEditorTabs = loadEditorTabs()
const editorTabs = ref(initialEditorTabs.tabs)
const activeEditorTabId = ref(initialEditorTabs.activeId)

function currentEditorTab() {
  return editorTabs.value.find(tab => tab.id === activeEditorTabId.value) || editorTabs.value[0]
}

/* sqlText 改为可写 computed 代理当前标签页：编辑器 v-model、格式化、清空、回填、导出默认 SQL 等读写点行为不变 */
const sqlText = computed({
  get: () => currentEditorTab()?.sql ?? '',
  set: value => {
    const tab = currentEditorTab()
    if (tab) tab.sql = value
  },
})

/* 新建标签：名称自动取「SQL N」（跳过已有名称，避免删除后再建出现同名） */
function addEditorTab() {
  const used = new Set(editorTabs.value.map(tab => tab.name))
  let index = editorTabs.value.length + 1
  while (used.has(`SQL ${index}`)) index += 1
  const tab = defaultEditorTab(`SQL ${index}`)
  editorTabs.value.push(tab)
  activeEditorTabId.value = tab.id
}

/* 关闭标签：内容非空先确认防误删；关掉最后一个时重置为新空标签（末标签已隐藏关闭按钮，此处兜底） */
function removeEditorTab(tabId) {
  const tab = editorTabs.value.find(item => item.id === tabId)
  if (!tab) return undefined
  const doRemove = () => {
    const index = editorTabs.value.findIndex(item => item.id === tabId)
    editorTabs.value.splice(index, 1)
    // 关标签同步清掉该标签的结果/错误内存态，避免残留占内存
    tabResultStates.value.delete(tabId)
    if (!editorTabs.value.length) {
      const fresh = defaultEditorTab('SQL 1')
      editorTabs.value.push(fresh)
      activeEditorTabId.value = fresh.id
      return
    }
    if (activeEditorTabId.value === tabId) {
      activeEditorTabId.value = editorTabs.value[Math.min(index, editorTabs.value.length - 1)].id
    }
  }
  if (!tab.sql.trim()) {
    doRemove()
    return undefined
  }
  return proxy.$modal.confirm(t('unidata.index.closeTabConfirm', { name: tab.name })).then(doRemove).catch(() => {})
}

/* 双击标签重命名：名称去空格、限 32 字符，避免超长名称撑爆标签栏 */
function renameEditorTab(tab) {
  ElMessageBox.prompt(t('unidata.index.renameTabPrompt'), t('unidata.index.renameTabTitle'), {
    inputValue: tab.name,
    inputValidator: value => (String(value || '').trim() ? true : t('unidata.index.tabNameRequired')),
  })
    .then(({ value }) => { tab.name = String(value).trim().slice(0, 32) })
    .catch(() => {})
}

/* 双击标签栏任意区域重命名：事件委托到容器，经 el-tabs 的 DOM id（tab-{标签id}）反查标签——
   此前把 dblclick 只挂在标签文字 span 上，点在标签内边距（文字两侧空白）没有反应 */
function onEditorTabBarDblclick(event) {
  const item = event.target?.closest?.('.el-tabs__item')
  if (!item) return
  const domId = String(item.id || '')
  if (!domId.startsWith('tab-')) return
  const tab = editorTabs.value.find(tabItem => tabItem.id === domId.slice(4))
  if (tab) renameEditorTab(tab)
}
/* SQL 模板变量：编辑器里写 ${name} 占位符，自动识别后逐变量填值，执行前全量替换成普通 SQL
   （与 App 端 app/src/utils/unidata-sql.js 同规则；后端收到的仍是普通只读 SQL）。
   变量值按名字记忆在本机 localStorage，刷新后回填。 */
const VARIABLE_VALUES_KEY = 'unidata.queryVariables'
const variableNames = computed(() => extractSqlVariables(sqlText.value))
const storedVariableValues = loadLocalJson(VARIABLE_VALUES_KEY, {})
const variableValues = ref(
  storedVariableValues && typeof storedVariableValues === 'object' && !Array.isArray(storedVariableValues) ? storedVariableValues : {}
)
watch(variableValues, values => { localStorage.setItem(VARIABLE_VALUES_KEY, JSON.stringify(values)) }, { deep: true })
/* 批量导出弹窗保留 SQL 模板，变量沿用查询页记忆值并在弹窗提交前替换。 */
const exportDefaultSql = computed(() => sqlText.value)

/* 将批量导出弹窗编辑的变量值写回查询页，继续使用本机 localStorage 记忆。 */
function updateVariableValues(values) {
  variableValues.value = { ...variableValues.value, ...(values || {}) }
}
const queryLoading = ref(false)
/* 查询结果与编辑器标签绑定：每个标签各自持有结果/错误（含原始堆栈折叠态），切回标签时恢复各自视图。
   结果只存内存、不写 localStorage——单次结果最多 1 万行远超草稿存储量级，刷新即清、关标签即删。 */
const tabResultStates = ref(new Map())

function tabResultState(tabId) {
  let state = tabResultStates.value.get(tabId)
  if (!state) {
    state = { result: null, error: '', rawVisible: false }
    tabResultStates.value.set(tabId, state)
  }
  return state
}

/* queryResult/queryError/errorRawVisible 改为可写 computed 代理当前标签：模板与其他读写点（导出、错误面板）用法不变 */
const queryResult = computed({
  get: () => tabResultStates.value.get(activeEditorTabId.value)?.result ?? null,
  set: value => { tabResultState(activeEditorTabId.value).result = value },
})
const queryError = computed({
  get: () => tabResultStates.value.get(activeEditorTabId.value)?.error ?? '',
  set: value => {
    const state = tabResultState(activeEditorTabId.value)
    state.error = value
    // 与原全局行为一致：错误内容变化时默认收起原始堆栈
    state.rawVisible = false
  },
})
const errorRawVisible = computed({
  get: () => tabResultStates.value.get(activeEditorTabId.value)?.rawVisible ?? false,
  set: value => { tabResultState(activeEditorTabId.value).rawVisible = value },
})
const exporting = ref(false)

/* 错误转译：从原始报错提取中文结论与下一步建议（分区超限/引擎/超时/权限等已知模式）。 */
const errorInfo = computed(() => describeUnidataError(queryError.value))

function copyError() {
  navigator.clipboard
    .writeText(queryError.value)
    .then(() => proxy.$modal.msgSuccess(t('unidata.index.copiedRawError')))
    .catch(() => proxy.$modal.msgError(t('unidata.index.copyFailed')))
}

/* 是否存在可导出的结果：有列且有数据行时才允许导出。 */
const hasExportableResult = computed(() => Boolean(queryResult.value && (queryResult.value.columns || []).length && (queryResult.value.rows || []).length))

/* 常用 SQL 弹窗状态与「把当前编辑器 SQL 保存为常用」入口。 */
const snippetDialogRef = ref()
const snippetDialogVisible = ref(false)
const sqlEditorRef = ref()

/* 标签内容/激活项写回本地：500ms 防抖，避免打字期间频繁写 localStorage；存储异常不阻断编辑 */
let editorTabsSaveTimer = null
watch(
  [editorTabs, activeEditorTabId],
  () => {
    if (editorTabsSaveTimer) clearTimeout(editorTabsSaveTimer)
    editorTabsSaveTimer = setTimeout(() => {
      try {
        localStorage.setItem(EDITOR_TABS_KEY, JSON.stringify({ tabs: editorTabs.value, activeId: activeEditorTabId.value }))
      } catch (error) {
        console.warn('保存 SQL 标签草稿失败（可能存储已满）', error)
      }
    }, 500)
  },
  { deep: true }
)

/* 切换标签时清掉上一个标签遗留的语法错误标注，避免红标误导 */
watch(activeEditorTabId, () => sqlEditorRef.value?.clearErrorMarkers?.())

/* 查询历史（本机 localStorage）：记录 SQL/时间/状态/行数/耗时，支持回填。 */
const historyDialogVisible = ref(false)
const HISTORY_KEY = 'unidata.queryHistory'
const HISTORY_LIMIT = 200
const queryHistory = ref(loadLocalJson(HISTORY_KEY, []))

function loadLocalJson(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) || fallback
  } catch (error) {
    return fallback
  }
}

function pushHistory(ok, sql, result, errorMessage) {
  queryHistory.value = [
    {
      time: new Date().toLocaleString('zh-CN', { hour12: false }),
      ok,
      sql,
      source: activeSource.value,
      engine: engine.value,
      rowCount: result?.rowCount ?? null,
      elapsedMs: result?.elapsedMs ?? null,
      error: errorMessage ? String(errorMessage).slice(0, 200) : '',
    },
    ...queryHistory.value,
  ].slice(0, HISTORY_LIMIT)
  localStorage.setItem(HISTORY_KEY, JSON.stringify(queryHistory.value))
}

function clearHistory() {
  queryHistory.value = []
  localStorage.removeItem(HISTORY_KEY)
}

/* 从历史回填 SQL 到编辑器（不自动执行）。 */
function applyHistorySql(sql) {
  sqlText.value = sql
}

/* 导出：结果区「导出 ▾」（已加载结果即时导出 / 大批量导出任务 / 任务列表）。 */
const batchDialogRef = ref()
const batchDialogVisible = ref(false)

/* 指定执行节点展示名（编码兜底），批量导出弹窗用于提示导出期间固定使用该节点 */
const selectedAgentLabel = computed(() => {
  if (!selectedAgent.value) return ''
  return agentNodes.value.find(node => node.agentCode === selectedAgent.value)?.label || selectedAgent.value
})

/* 结果区导出下拉：只保留与已加载结果相关的 Excel/CSV（大批量导出入口已移到编辑器操作行） */
function onResultExport(command) {
  if (command === 'xlsx' || command === 'csv') return exportResult(command)
  return undefined
}

/* 大批量导出入口（编辑器操作行常驻）：
   发起任务需要网关家族数据源 + 编辑器有 SQL；任务列表/下载与当前数据源无关，随时可看。 */
function onBatchExportCommand(command) {
  if (command === 'batch') {
    if (!isUnidataSource.value) {
      return proxy.$modal.msgWarning(t('unidata.index.batchExportOnlyGateway'))
    }
    if (!sqlText.value.trim()) return proxy.$modal.msgWarning(t('unidata.index.batchExportNeedSql'))
    batchDialogVisible.value = true
    batchDialogRef.value?.open('create')
    return undefined
  }
  if (command === 'tasks') {
    batchDialogVisible.value = true
    batchDialogRef.value?.open('tasks')
  }
  return undefined
}

/* 折叠全部树节点（已加载部分）。 */
function collapseAllNodes() {
  const walk = treeNode => {
    treeNode.expanded = false
    ;(treeNode.childNodes || []).forEach(walk)
  }
  const root = treeRef.value?.store?.root
  if (root) walk(root)
}

/* 格式化 SQL：按数据源类型选方言美化（unidata 为 Spark，MySQL 系为 mysql，Oracle 为 oracle），
   解析失败给出提示。 */
const formatLanguages = { unidata: 'spark', unidata_grid: 'spark', mysql: 'mysql', doris: 'mysql', oceanbase: 'mysql', oracle: 'oracle' }
const formatLanguage = computed(() => {
  const source = sources.value.find(item => item.code === activeSource.value)
  return formatLanguages[source?.sourceType] || 'spark'
})

function formatSql() {
  if (!sqlText.value.trim()) return proxy.$modal.msgWarning(t('unidata.index.formatNeedSql'))
  try {
    sqlText.value = format(sqlText.value, { language: formatLanguage.value, keywordCase: 'upper', tabWidth: 2, linesBetweenQueries: 2 })
  } catch (error) {
    proxy.$modal.msgError(t('unidata.index.formatFailed', { reason: error?.message || t('unidata.index.formatFailedUnknown') }))
  }
}

/* 编辑器补全词（库/表/字段）：从已加载的树节点收集，懒加载展开后刷新。 */
const editorWords = ref([])

function collectTreeWords() {
  const words = []
  const walk = treeNode => {
    const data = treeNode.data || {}
    if (data.type === 'db') {
      words.push({ caption: data.label, value: data.label, meta: t('unidata.index.metaDb') })
    } else if (data.type === 'table') {
      words.push({ caption: data.fullName || data.label, value: data.fullName || data.label, meta: t('unidata.index.metaTable') })
    } else if (data.type === 'column') {
      words.push({ caption: data.label, value: data.label, meta: data.colType ? t('unidata.index.metaColumnType', { type: data.colType }) : t('unidata.index.metaColumn') })
    }
    ;(treeNode.childNodes || []).forEach(walk)
  }
  const root = treeRef.value?.store?.root
  if (root) walk(root)
  editorWords.value = words
}

/* 树右键菜单：复制名称/表全名/表.字段、插入查询模板、查看表结构。 */
const contextMenu = reactive({ visible: false, x: 0, y: 0, data: null, treeNode: null })
/* 菜单尺寸估算：贴近窗口右下角时上移/左移，避免菜单被裁掉（项高约 32px + 上下 padding） */
const CONTEXT_MENU_WIDTH = 170
function contextMenuHeight(data) {
  const itemCount = data?.type === 'table' ? 4 : data?.type === 'column' ? 2 : 1
  return itemCount * 32 + 10
}

function onTreeContextmenu(event, data, treeNode) {
  event.preventDefault()
  contextMenu.visible = false
  nextTick(() => {
    contextMenu.data = data
    contextMenu.treeNode = treeNode
    contextMenu.x = Math.max(4, Math.min(event.clientX, window.innerWidth - CONTEXT_MENU_WIDTH - 8))
    contextMenu.y = Math.max(4, Math.min(event.clientY, window.innerHeight - contextMenuHeight(data) - 8))
    contextMenu.visible = true
  })
}

function closeContextMenu() {
  contextMenu.visible = false
}

function findTableFullName(treeNode) {
  let current = treeNode
  while (current) {
    if (current.data?.type === 'table') return current.data.fullName || current.data.label || ''
    current = current.parent
  }
  return ''
}

function copyText(text, tip) {
  navigator.clipboard
    .writeText(text)
    .then(() => proxy.$modal.msgSuccess(tip || t('unidata.index.copied')))
    .catch(() => proxy.$modal.msgError(t('unidata.index.copyFailed')))
}

function onCtxCopyName() {
  copyText(contextMenu.data?.label || '', t('unidata.index.copiedName'))
  closeContextMenu()
}

function onCtxInsertTemplate() {
  if (contextMenu.data) insertTableToSql(contextMenu.data)
  closeContextMenu()
}

function onCtxCopyTableFullName() {
  copyText(contextMenu.data?.fullName || findTableFullName(contextMenu.treeNode), t('unidata.index.copiedTableFullName'))
  closeContextMenu()
}

function onCtxCopyColumnWithTable() {
  const tableFullName = findTableFullName(contextMenu.treeNode)
  copyText(tableFullName ? `${tableFullName}.${contextMenu.data?.label || ''}` : contextMenu.data?.label || '', t('unidata.index.copiedColumnWithTable'))
  closeContextMenu()
}

/* 表结构弹窗：右键表节点时按需拉取字段清单（不依赖该表节点是否已在树里展开）。 */
const structureDialogVisible = ref(false)
const structureLoading = ref(false)
const structureTable = ref({ label: '', fullName: '' })
const structureColumns = ref([])

function onCtxViewStructure() {
  const data = contextMenu.data
  if (!data) return
  const fullName = data.fullName || findTableFullName(contextMenu.treeNode)
  structureTable.value = { label: data.label || fullName, fullName }
  structureColumns.value = []
  structureDialogVisible.value = true
  closeContextMenu()
  if (!fullName || !activeSource.value) return
  structureLoading.value = true
  listUnidataColumns(activeSource.value, fullName, selectedAgent.value || undefined)
    .then(response => { structureColumns.value = response.data || [] })
    .catch(error => { proxy.$modal.msgError(error?.message || t('unidata.index.loadStructureFailed')) })
    .finally(() => { structureLoading.value = false })
}

onMounted(() => { document.addEventListener('click', closeContextMenu) })
onBeforeUnmount(() => { document.removeEventListener('click', closeContextMenu) })

/* 编辑器布局：高度可拖动、可折叠，记忆在 localStorage，刷新后保持。 */
const EDITOR_HEIGHT_KEY = 'unidata.sqlEditor.height'
const EDITOR_COLLAPSED_KEY = 'unidata.sqlEditor.collapsed'
const sqlCardRef = ref()
const editorHeight = ref(Number(localStorage.getItem(EDITOR_HEIGHT_KEY)) || 180)
const editorCollapsed = ref(localStorage.getItem(EDITOR_COLLAPSED_KEY) === '1')

function persistEditorLayout() {
  localStorage.setItem(EDITOR_HEIGHT_KEY, String(editorHeight.value))
  localStorage.setItem(EDITOR_COLLAPSED_KEY, editorCollapsed.value ? '1' : '0')
}

function toggleEditorCollapsed() {
  editorCollapsed.value = !editorCollapsed.value
  persistEditorLayout()
}

/* 拖动分隔条调整编辑器高度：分隔条跟随鼠标——向下拖增大编辑器、结果区随之压缩，向上拖反之；
   下限 120px，上限留出结果区最小可读空间。 */
function startEditorResize(event) {
  if (editorCollapsed.value) return
  event.preventDefault()
  const startY = event.clientY
  const startHeight = editorHeight.value
  const maxEditorHeight = () => {
    const body = sqlCardRef.value?.$el?.querySelector('.el-card__body')
    // 预留操作按钮行 + 分隔条 + 结果区最小可读空间
    return body ? body.clientHeight - 170 : 480
  }
  const onMove = moveEvent => {
    // 位移量取「鼠标当前 Y - 起始 Y」：向下为正，编辑器高度随之增大，保证分隔条与鼠标同向移动
    const next = startHeight + (moveEvent.clientY - startY)
    editorHeight.value = Math.round(Math.min(Math.max(next, 120), Math.max(200, maxEditorHeight())))
  }
  const onUp = () => {
    persistEditorLayout()
    document.body.style.userSelect = ''
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
  }
  // 拖动期间锁定文本选择，避免快速拖动时误选中编辑器/表格内容
  document.body.style.userSelect = 'none'
  document.addEventListener('mousemove', onMove)
  document.addEventListener('mouseup', onUp)
}

function saveCurrentSqlAsSnippet() {
  if (!sqlText.value.trim()) return proxy.$modal.msgWarning(t('unidata.index.saveSnippetNeedSql'))
  snippetDialogVisible.value = true
  snippetDialogRef.value?.openCreate(sqlText.value)
}

/* 从常用 SQL 列表点「使用」：把 SQL 写回编辑器。 */
function applySnippet(sql) {
  sqlText.value = sql
}

/* 引擎标签映射：kyuubi 是 SQL 网关，实际执行引擎为 Spark SQL。 */
const engineLabels = computed(() => ({ kyuubi: t('unidata.index.engineKyuubiLabel'), starrocks: 'starrocks' }))

/* 引擎下拉只展示探测可用的引擎，不可用（如 UAT 的 starrocks）不出现。 */
const engineOptions = computed(() => engineStatuses.value
  .filter(item => item.available)
  .map(item => ({ value: item.engine, label: engineLabels.value[item.engine] || item.engine })))

/* 库名过滤：el-tree filter 只作用于已加载的库根节点，未展开的子树跟随父节点隐藏。 */
watch(dbFilter, value => { treeRef.value?.filter(value) })

/* 库名过滤增强：库/表/字段都参与匹配（懒加载树里已加载的部分），父节点随命中子节点保持可见。 */
function filterNode(value, data) {
  if (!value) return true
  const keyword = String(value).trim().toLowerCase()
  if (!keyword) return true
  if (data.type === 'table') {
    return (data.label || '').toLowerCase().includes(keyword) || (data.fullName || '').toLowerCase().includes(keyword)
  }
  if (data.type === 'column') {
    return (data.label || '').toLowerCase().includes(keyword) || (data.colType || '').toLowerCase().includes(keyword)
  }
  return (data.label || '').toLowerCase().includes(keyword)
}

/* 加载启用的大数据数据源，默认选中第一个并联动加载引擎与库树。 */
function loadSources() {
  sourcesLoading.value = true
  return listUnidataSources().then(response => {
    sources.value = response.data || []
    if (sources.value.length && !activeSource.value) {
      activeSource.value = sources.value[0].code
      loadEngines()
      refreshTree()
    }
  }).catch(error => {
    proxy.$modal.msgError(error?.message || t('unidata.index.loadSourcesFailed'))
  }).finally(() => { sourcesLoading.value = false })
}

function onSourceChange(code) {
  engineStatuses.value = []
  engine.value = ''
  // 仅 Unidata 网关类型需要引擎探测；直连类型直接刷新库树
  if (isUnidataSource.value) loadEngines()
  refreshTree()
}

/* 动态探测当前数据源可用的引擎：只展示可用项，默认选中数据源配置的 defaultEngine。
   直连类型无引擎概念，不发起探测请求；forceRefresh 用于切换执行节点后强制重新探测。 */
function loadEngines(forceRefresh = false) {
  if (!activeSource.value || !isUnidataSource.value) return
  engineLoading.value = true
  listUnidataEngines(activeSource.value, forceRefresh || undefined, selectedAgent.value || undefined)
    .then(response => {
      engineStatuses.value = response.data || []
      const available = engineStatuses.value.filter(item => item.available).map(item => item.engine)
      if (!available.includes(engine.value)) {
        const source = sources.value.find(item => item.code === activeSource.value)
        const preferred = source?.defaultEngine
        engine.value = available.includes(preferred) ? preferred : (available[0] || '')
      }
      if (!available.length) proxy.$modal.msgWarning(t('unidata.index.noAvailableEngine', { source: activeSource.value }))
    })
    .finally(() => { engineLoading.value = false })
}

/* 重建懒加载树：首次加载与切换数据源时触发，根节点为权限库清单。 */
function refreshTree() {
  if (!activeSource.value) return
  treeKey.value++
}

/* el-tree 懒加载：第 0 层库 -> 第 1 层表（分块）-> 第 2 层字段（名称/类型/备注）。 */
function loadNode(node, resolve) {
  if (node.level === 0) {
    // 数据源未就绪时直接返回空，避免拼出 /unidata/sources//databases 的 404 请求
    if (!activeSource.value) { resolve([]); return }
    dbLoading.value = true
    listUnidataDatabases(activeSource.value, selectedAgent.value || undefined)
      .then(response => {
        databases.value = response.data || []
        resolve(databases.value.map(d => ({ key: `db:${d.name}`, type: 'db', label: d.name, layer: d.layer, isLeaf: false })))
        nextTick(collectTreeWords)
      })
      .catch(() => resolve([]))
      .finally(() => { dbLoading.value = false })
    return
  }
  if (node.data.type === 'db') {
    listUnidataTables(activeSource.value, { dbName: node.data.label, pageNo: 1, pageSize: TABLE_CHUNK }, selectedAgent.value || undefined)
      .then(response => {
        const data = response.data || {}
        const rows = data.rows || []
        const children = rows.map(toTableNode)
        if ((data.total || 0) > rows.length) children.push(moreTablesNode(node.data.label, rows.length, data.total))
        resolve(children)
        nextTick(collectTreeWords)
      })
      .catch(() => resolve([]))
    return
  }
  if (node.data.type === 'table') {
    listUnidataColumns(activeSource.value, node.data.fullName, selectedAgent.value || undefined)
      .then(response => {
        const columns = response.data || []
        resolve(columns.map(c => ({ key: `col:${node.data.fullName}.${c.name}`, type: 'column', label: c.name, colType: c.type, comment: c.comment, isLeaf: true })))
        nextTick(collectTreeWords)
      })
      .catch(() => resolve([]))
    return
  }
  resolve([])
}

function toTableNode(table) {
  return { key: `tb:${table.name}`, type: 'table', label: table.tableName, fullName: table.name, chineseName: table.chineseName, isLeaf: false }
}

function moreTablesNode(dbName, loaded, total) {
  return { key: `more:tb:${dbName}`, type: 'more', dbName, loaded, total, label: t('unidata.index.loadMoreTables', { n: total - loaded }), isLeaf: true }
}

/* 点击「加载更多表」：拉取下一块并追加到该库节点下，保持已展开子树与滚动位置。 */
function onNodeClick(data) {
  if (data.type !== 'more' || data.loading) return
  const dbKey = `db:${data.dbName}`
  const dbNode = treeRef.value?.getNode(dbKey)
  if (!dbNode) return
  data.loading = true
  const pageNo = Math.floor(data.loaded / TABLE_CHUNK) + 1
  listUnidataTables(activeSource.value, { dbName: data.dbName, pageNo, pageSize: TABLE_CHUNK }, selectedAgent.value || undefined)
    .then(response => {
      const result = response.data || {}
      const rows = result.rows || []
      treeRef.value.remove(data.key)
      rows.forEach(row => treeRef.value.append(toTableNode(row), dbKey))
      const loaded = data.loaded + rows.length
      const total = result.total || data.total
      if (loaded < total) treeRef.value.append(moreTablesNode(data.dbName, loaded, total), dbKey)
      nextTick(collectTreeWords)
    })
    .catch(error => {
      data.loading = false
      proxy.$modal.msgError(error?.message || t('unidata.index.loadMoreTablesFailed'))
    })
}

/* 点击表节点上的按钮把查询模板写入 SQL 编辑器：编辑器为空时填模板，否则追加。 */
function insertTableToSql(data) {
  const template = `SELECT *\nFROM ${data.fullName}\nLIMIT 10`
  if (!sqlText.value.trim()) {
    sqlText.value = template
    return
  }
  sqlText.value = `${sqlText.value.replace(/\s+$/, '')}\n\n${template}\n`
}

/* 变量输入框回车执行：IME 组合期（中文输入法选词）的回车不触发查询，避免选词即执行。 */
function onVariableEnter(event) {
  if (event?.isComposing || event?.keyCode === 229) return
  runQuery()
}

/* 执行只读 SQL；Ctrl+Enter 亦可触发。先做模板变量校验与替换，再本地校验格式（单条只读白名单+语法），
   不合法直接报错不发请求。有选区时只执行选中部分（编辑器组件负责取选区），否则执行全部内容；
   本机查询历史保存实际提交的 SQL，便于确认当时的变量值。 */
function runQuery() {
  if (!activeSource.value) return proxy.$modal.msgWarning(t('unidata.index.needSource'))
  const templateSql = sqlEditorRef.value?.getExecSql() ?? sqlText.value.trim()
  if (!templateSql) return proxy.$modal.msgWarning(t('unidata.index.needSql'))
  // 模板合法性：空占位符（${}）直接拦下
  const templateMessage = validateSqlTemplate(templateSql)
  if (templateMessage) return proxy.$modal.msgError(templateMessage)
  // 变量必填：只校验本次要执行的 SQL（有选区时可能不包含编辑器里的全部变量）
  const missing = extractSqlVariables(templateSql).filter(name => !String(variableValues.value[name] ?? '').trim())
  if (missing.length) return proxy.$modal.msgWarning(t('unidata.index.needVariables', { names: missing.join('、') }))
  // 全量替换后本地只读预校验（后端仍会兜底）
  const sql = applySqlVariables(templateSql, variableValues.value)
  const validationMessage = validateReadonlySql(sql)
  if (validationMessage) return proxy.$modal.msgError(validationMessage)
  sqlEditorRef.value?.clearErrorMarkers?.()
  queryLoading.value = true
  /* 结果按发起本次请求的标签回写：执行期间即使切到其他标签，结果/错误也只会落到发起标签 */
  const requestTabId = activeEditorTabId.value
  const requestState = tabResultState(requestTabId)
  requestState.result = null
  requestState.error = ''
  requestState.rawVisible = false
  executeUnidataQuery(
    activeSource.value,
    {
      sql,
      maxRows: maxRows.value,
      timeoutSeconds: timeoutSeconds.value,
      engine: engine.value || null,
    },
    selectedAgent.value || undefined
  )
    .then(response => {
      requestState.result = response.data
      pushHistory(true, sql, response.data)
    })
    .catch(error => {
      requestState.error = error?.message || t('unidata.index.queryFailed')
      pushHistory(false, sql, null, requestState.error)
      // 全局 toast 已禁用（msg 可能是整段引擎堆栈）：这里只弹一句简要结论，完整错误看下方错误面板
      const brief = describeUnidataError(requestState.error)
      proxy.$modal.msgWarning(brief.summary || t('unidata.index.queryFailed'))
      // sqlglot 语法错误带 Line/Col：仅发起标签仍是当前标签时才跳转标注（Ace 实例共享，编辑的是当前标签内容）
      const match = /Line (\d+),\s*Col:?\s*(\d+)/.exec(requestState.error)
      if (match && activeEditorTabId.value === requestTabId) sqlEditorRef.value?.markError?.(Number(match[1]), Number(match[2]), requestState.error)
    })
    .finally(() => { queryLoading.value = false })
}

/* 生成导出文件名时间戳，如 20260930_171500。 */
function exportTimestamp() {
  const now = new Date()
  const pad = value => String(value).padStart(2, '0')
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
}

/* 导出当前查询结果为 Excel/CSV：blob 响应直接保存，异常响应（JSON Blob）解析 msg 后提示。 */
function exportResult(format) {
  const result = queryResult.value
  if (!hasExportableResult.value) return proxy.$modal.msgWarning(t('unidata.index.noExportableResult'))
  exporting.value = true
  exportUnidataResult({ format, columns: result.columns || [], rows: result.rows || [] })
    .then(response => {
      // request.js 对 Blob 响应会直接返回 Blob，不再是 Axios response
      // 注意：CSV 的响应类型是 text/csv（text/ 开头）是合法文件，判错只认 application/json
      const fallbackType = format === 'csv'
        ? 'text/csv;charset=utf-8'
        : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
      const blob = response instanceof Blob ? response : new Blob([response], { type: fallbackType })
      if (blob.type.includes('application/json')) {
        // 后端业务错误在 Blob 请求下也会被封装成 JSON Blob，先解析错误再提示
        return blob.text().then(text => {
          let message = t('unidata.index.exportFailed')
          try { message = JSON.parse(text).msg || message } catch (ignore) { /* 非 JSON 错误体保持默认提示 */ }
          throw new Error(message)
        })
      }
      const extension = format === 'xlsx' ? 'xlsx' : 'csv'
      saveAs(blob, `${t('unidata.index.exportFileName', { timestamp: exportTimestamp() })}.${extension}`)
      proxy.$modal.msgSuccess(t('unidata.index.exportSuccess'))
    })
    .catch(error => { proxy.$modal.msgError(error?.message || t('unidata.index.exportFailed')) })
    .finally(() => { exporting.value = false })
}

loadSources()
</script>

<style scoped>
/* 页面高度交给 flex 拉伸：app-main 是 grid 1fr + display:flex，.app-container 自带 flex:1 会自动撑满剩余高度，
   不再用 calc(100vh - 120px) 猜顶栏高度，避免差几像素就把整页挤出外层滚动条；
   横向溢出用 overflow-x: clip 直接裁掉（不产生滚动容器），保证页面上只剩表格自己那一条横向滚动条 */
.unidata-page { display: flex; flex-direction: column; gap: 12px; min-height: 0; min-width: 0; overflow-x: clip; }
.toolbar-card :deep(.el-card__body) { padding: 12px 16px; }
.source-alert { margin-bottom: 10px; }
.toolbar { display: flex; align-items: center; gap: 20px; flex-wrap: wrap; }
.toolbar-item { display: flex; align-items: center; gap: 8px; }
.grid-badge { margin-left: 4px; cursor: default; }
.toolbar-label { color: var(--el-text-color-secondary); font-size: 13px; }
.toolbar-hint { color: var(--el-text-color-placeholder); font-size: 12px; }
.query-setting-row { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.query-setting-tip { color: var(--el-text-color-placeholder); font-size: 12px; line-height: 1.6; }
.shortcut-hint { margin-left: auto; color: var(--el-text-color-placeholder); font-size: 12px; }

/* 编辑器/结果区拖动分隔条 */
.split-bar {
  height: 8px;
  margin: 2px 0;
  border-radius: 4px;
  cursor: row-resize;
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
}
.split-bar:hover { background: var(--el-fill-color-light); }
.split-bar-collapsed { cursor: pointer; }
.split-grip { width: 32px; height: 3px; border-radius: 2px; background: var(--el-border-color); }
.split-bar:hover .split-grip { background: var(--el-color-primary-light-5); }
.split-toggle { position: absolute; right: 4px; padding: 0 2px; color: var(--el-text-color-placeholder); }

/* 树节点右键菜单（fixed 定位在 body 坐标系） */
.tree-context-menu {
  position: fixed;
  z-index: 3000;
  min-width: 150px;
  background: var(--el-bg-color-overlay);
  border: 1px solid var(--el-border-color-light);
  border-radius: 4px;
  padding: 4px 0;
  box-shadow: var(--el-box-shadow-light);
}
.ctx-item { padding: 6px 14px; font-size: 13px; cursor: pointer; color: var(--el-text-color-primary); }
.ctx-item:hover { background: var(--el-fill-color-light); color: var(--el-color-primary); }

/* 视觉统一：操作按钮间距交给 flex gap，去掉 el-button 默认级联 margin */
.sql-actions .el-button + .el-button { margin-left: 0; }
.main-layout { display: flex; gap: 12px; flex: 1; min-height: 0; min-width: 0; }
.browser-card { width: 320px; flex-shrink: 0; display: flex; flex-direction: column; }
.browser-card :deep(.el-card__body) { flex: 1; overflow: auto; display: flex; flex-direction: column; }
.browser-header { display: flex; align-items: center; justify-content: space-between; }
.browser-header-actions { display: flex; align-items: center; gap: 2px; }
.db-filter { margin-bottom: 8px; }
.tree-wrap { flex: 1; overflow: auto; }
/* 横向可滚动：树按内容最大宽度展开，长字段名/类型/备注不再用省略号截断 */
.db-tree { background: transparent; width: max-content; min-width: 100%; }
.db-tree :deep(.el-tree-node__content) { height: 28px; border-radius: 4px; }
.node-line { display: flex; align-items: center; gap: 6px; padding-right: 4px; }
.node-main { flex-shrink: 0; white-space: nowrap; }
.node-extra { color: var(--el-text-color-secondary); font-size: 12px; white-space: nowrap; flex-shrink: 0; }
.node-type { color: var(--el-color-primary); flex-shrink: 0; }
.node-comment { color: var(--el-text-color-placeholder); }
.node-action { visibility: hidden; flex-shrink: 0; }
.el-tree-node__content:hover .node-action { visibility: visible; }
.node-more-line { color: var(--el-color-primary); cursor: pointer; }
.node-more { font-size: 13px; }
.sql-card { flex: 1; display: flex; flex-direction: column; min-width: 0; }
/* min-width/min-height: 0 + overflow:hidden：编辑器与结果区任何一处变宽都只在自己的框里滚动，不会撑宽页面 */
.sql-card :deep(.el-card__body) { flex: 1; display: flex; flex-direction: column; gap: 10px; overflow: hidden; min-width: 0; min-height: 0; }
.sql-actions { display: flex; gap: 8px; }
/* 编辑器多标签栏：紧凑卡片式，标签名超长省略（双击标签任意区域重命名） */
.editor-tabs-wrap { min-width: 0; }
.editor-tabs { margin-bottom: 6px; }
.editor-tabs :deep(.el-tabs__header) { margin: 0; }
.editor-tab-label { display: inline-block; max-width: 180px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom; }
/* 变量区：识别到 ${变量} 占位符后出现在编辑器下方，变量名作为输入框前置标签 */
.sql-vars-panel { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sql-vars-title { color: var(--el-text-color-secondary); font-size: 12px; flex-shrink: 0; }
.sql-vars-list { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sql-var-input { width: 240px; }
.sql-var-input :deep(.el-input-group__prepend) { padding: 0 10px; }
/* 查询错误面板：结论+建议置顶，原始堆栈折叠可滚动（不再整面糊屏） */
.query-error-panel {
  border: 1px solid var(--el-color-danger-light-5);
  background: var(--el-color-danger-light-9);
  border-radius: 4px;
  padding: 8px 12px;
}
.query-error-head { display: flex; align-items: flex-start; gap: 8px; }
.query-error-icon { color: var(--el-color-danger); margin-top: 2px; }
.query-error-main { flex: 1; min-width: 0; }
.query-error-summary { color: var(--el-color-danger); font-size: 13px; font-weight: 600; }
.query-error-advice { color: var(--el-text-color-primary); font-size: 13px; margin-top: 2px; }
.query-error-tools { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.query-error-raw {
  margin: 8px 0 0;
  max-height: 180px;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: Consolas, Monaco, monospace;
  font-size: 12px;
  color: var(--el-text-color-regular);
  background: var(--el-fill-color-lighter);
  border-radius: 4px;
  padding: 8px;
}
/* 表结构弹窗头部：表全名 + 字段数 */
.structure-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 8px; }
.structure-fullname { font-family: Consolas, Monaco, monospace; font-size: 12px; color: var(--el-text-color-secondary); }
.structure-count { font-size: 12px; color: var(--el-text-color-placeholder); flex-shrink: 0; }

/* 结果区只在这里裁剪：表格自身的横向滚动条保留，多余的溢出不再传导到页面 */
.result-container { flex: 1; min-height: 0; min-width: 0; overflow: hidden; }
.empty-tip { color: var(--el-text-color-placeholder); font-size: 13px; text-align: center; padding: 16px 0; }
</style>
