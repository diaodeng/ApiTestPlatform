<template>
  <view class="uq-page" :class="{ 'uq-fullscreen-editor': editorFullscreen, 'uq-fullscreen-result': resultFullscreen }">
    <!-- ===== 顶部工具栏：数据源 / 引擎 / 设置 ===== -->
    <view class="toolbar">
      <picker class="toolbar-picker" :range="sourceLabels" :value="sourceIndex" @change="handleSourceChange">
        <text class="picker-value">{{ activeSourceLabel }} ▾</text>
      </picker>
      <picker class="toolbar-picker" :range="engineLabels" :value="engineIndex" @change="handleEngineChange">
        <text class="picker-value" :class="{ disabled: !engineLabels.length }">{{ engineLabel }} ▾</text>
      </picker>
      <text class="toolbar-link" @click="settingsVisible = !settingsVisible">设置</text>
      <text class="toolbar-link" @click="openBrowser">库表</text>
      <text class="toolbar-link" @click="openHistory">历史</text>
      <text class="toolbar-link" @click="openSnippets">常用SQL</text>
    </view>

    <!-- 设置面板（折叠式）：最大行数 / 超时秒数 -->
    <view v-if="settingsVisible" class="settings-panel">
      <view class="setting-row">
        <text class="setting-label">最大行数</text>
        <slider class="setting-slider" :min="10" :max="10000" :step="10" :value="maxRows" show-value activeColor="#3b82f6" @change="handleMaxRowsChange" />
      </view>
      <view class="setting-row">
        <text class="setting-label">超时(秒)</text>
        <slider class="setting-slider" :min="10" :max="600" :step="10" :value="timeoutSeconds" show-value activeColor="#3b82f6" @change="handleTimeoutChange" />
      </view>
      <text class="setting-tip">最大行数上限 10000；超时上限 600 秒</text>
    </view>

    <!-- ===== SQL 编辑区（结果全屏时隐藏） ===== -->
    <view v-show="!resultFullscreen" class="editor-section">
      <view class="section-head">
        <text class="section-title">SQL（支持 ${变量} 占位符，自动识别）</text>
        <view class="section-actions">
          <text class="action-link" @click="fontSizeDown('editor')">A−</text>
          <text class="action-link" @click="fontSizeUp('editor')">A+</text>
          <text class="action-link" @click="toggleEditorFullscreen">{{ editorFullscreen ? '收起' : '放大' }}</text>
        </view>
      </view>
      <textarea
        v-model="sqlText"
        class="sql-textarea"
        :class="`font-${editorFontLevel}`"
        :maxlength="-1"
        :disabled="executing"
        :style="{ height: editorFullscreen ? editorFullscreenHeight : editorHeight }"
        placeholder="输入只读 SQL，支持变量占位符，例如：&#10;SELECT * FROM dim_dm.dim_store WHERE dt = '20261011' LIMIT 10"
        placeholder-class="sql-placeholder"
        :adjust-position="true"
        :show-confirm-bar="false"
        :disable-default-padding="true"
      />
      <!-- 变量区：SQL 中识别到占位符时出现，一行一变量 -->
      <view v-if="variableNames.length" class="vars-panel">
        <view class="vars-title">
          <text class="vars-title-text">识别到 {{ variableNames.length }} 个变量，填入后点「执行查询」</text>
        </view>
        <view v-for="name in variableNames" :key="name" class="var-row">
          <text class="var-name">{{ name }}</text>
          <input
            v-model="variableValues[name]"
            class="var-input"
            :placeholder="`填入 ${name} 的值（字符串含引号请自行包含）`"
            placeholder-class="var-placeholder"
            :disabled="executing"
          />
        </view>
      </view>
      <!-- 编辑区操作条 -->
      <view class="editor-actions">
        <text class="action-btn primary" :class="{ loading: executing }" @click="runQuery">{{ executing ? `执行中 ${elapsedText}` : '执行查询' }}</text>
        <text class="action-btn" @click="clearSql">清空</text>
        <text class="action-btn" @click="copySql">复制SQL</text>
        <text class="action-btn" @click="saveSnippet">存为常用</text>
      </view>
    </view>

    <!-- ===== 错误面板（执行失败时）：中文结论 + 建议，原始错误可展开 ===== -->
    <view v-if="errorInfo" class="error-panel">
      <view class="error-head">
        <text class="error-summary">{{ errorInfo.summary }}</text>
        <text class="action-link" @click="errorRawVisible = !errorRawVisible">{{ errorRawVisible ? '收起原始' : '原始错误' }}</text>
      </view>
      <text v-if="errorInfo.advice" class="error-advice">建议：{{ errorInfo.advice }}</text>
      <text v-if="errorRawVisible" class="error-raw" selectable>{{ queryError }}</text>
    </view>

    <!-- ===== 结果区（编辑器全屏时隐藏） ===== -->
    <view v-show="!editorFullscreen" class="result-section">
      <view class="section-head">
        <text class="section-title">{{ resultMetaText }}</text>
        <view class="section-actions">
          <text v-if="queryResult && queryResult.columns.length" class="action-link" @click="copyResult">复制结果</text>
          <text class="action-link" @click="fontSizeDown('result')">A−</text>
          <text class="action-link" @click="fontSizeUp('result')">A+</text>
          <text class="action-link" @click="toggleResultFullscreen">{{ resultFullscreen ? '收起' : '放大' }}</text>
        </view>
      </view>
      <scroll-view class="result-scroll" scroll-y>
        <!-- 空态 -->
        <view v-if="!queryResult && !executing" class="result-empty">
          <text>执行查询后在这里查看结果；长 SQL 可点「放大」专注编辑</text>
        </view>
        <!-- 执行中提示 -->
        <view v-if="executing" class="result-empty">
          <text>查询执行中…（{{ elapsedText }}）kyuubi 冷启动可能需要数十秒</text>
        </view>
        <!-- 结果表：表头 + 数据横滚（左右滑动看宽表） -->
        <view v-if="queryResult && queryResult.columns.length" class="result-table">
          <view v-if="queryResult.truncated" class="result-truncated">
            <text>结果已达最大行数上限（{{ maxRows }}），可调大后重新查询</text>
          </view>
          <scroll-view class="table-hscroll" scroll-x>
            <view class="table-inner" :style="{ minWidth: tableMinWidth }">
              <!-- 表头行 -->
              <view class="table-row table-head">
                <text class="table-cell cell-index">#</text>
                <text
                  v-for="col in visibleColumns"
                  :key="col.name"
                  class="table-cell cell-head"
                  :class="`font-${resultFontLevel}`"
                  @click="copyCell(col.name)"
                >{{ col.name }}<text class="cell-type">{{ col.type ? ` ${col.type}` : '' }}</text></text>
              </view>
              <!-- 数据行（分批渲染：首批 50 行，触底点加载更多）；单元格单行截断，点行弹出完整内容 -->
              <view v-for="(row, rowIndex) in visibleRows" :key="rowIndex" class="table-row" :class="{ 'row-odd': rowIndex % 2 === 1 }" @click="openRowDetail(row, rowIndex)">
                <text class="table-cell cell-index">{{ rowIndex + 1 }}</text>
                <text
                  v-for="col in visibleColumns"
                  :key="col.name"
                  class="table-cell cell-ellipsis"
                  :class="`font-${resultFontLevel}`"
                >{{ formatCell(row[col.name]) }}</text>
              </view>
            </view>
          </scroll-view>
          <view v-if="hasMoreRows" class="result-more" @click="loadMoreRows">
            <text>已显示 {{ visibleRows.length }} / {{ queryResult.rowCount }} 行，点击加载更多</text>
          </view>
        </view>
        <!-- 无列但有结果（如 EXPLAIN） -->
        <view v-if="queryResult && !queryResult.columns.length" class="result-empty">
          <text>本次查询无返回列（行数 {{ queryResult.rowCount }}）</text>
        </view>
      </scroll-view>
    </view>

    <!-- ===== 库/表 浏览抽屉（两级懒加载：库→表分块；点表插入查询模板） ===== -->
    <view v-if="browserVisible" class="drawer-mask" @click="browserVisible = false">
      <view class="drawer" @click.stop>
        <view class="drawer-head">
          <text class="drawer-title">库 / 表浏览</text>
          <view class="drawer-head-actions">
            <text class="scope-toggle" @click="reloadDatabases">刷新</text>
            <text class="action-link" @click="browserVisible = false">关闭</text>
          </view>
        </view>
        <view class="browser-filter-row">
          <input
            v-model="dbKeyword"
            class="form-input"
            placeholder="过滤库名"
            placeholder-class="var-placeholder"
          />
        </view>
        <scroll-view class="drawer-scroll" scroll-y>
          <view v-if="databasesLoading" class="drawer-empty"><text>库清单加载中…</text></view>
          <view v-else-if="!filteredDatabases.length" class="drawer-empty"><text>无权限库（或过滤后无匹配）</text></view>
          <view v-for="db in filteredDatabases" :key="db.name" class="db-node">
            <!-- 库节点：点击展开/收起表清单 -->
            <view class="db-row" @click="toggleDatabase(db)">
              <text class="db-arrow">{{ expandedDb === db.name ? '▾' : '▸' }}</text>
              <text class="db-name">{{ db.name }}</text>
              <text v-if="db.layer && db.layer !== 'stable'" class="db-layer">{{ db.layer }}</text>
            </view>
            <!-- 表清单（懒加载）：点表插入 SELECT 模板 -->
            <view v-if="expandedDb === db.name" class="table-list">
              <view v-if="tablesLoading" class="table-loading"><text>表清单加载中…</text></view>
              <view v-else-if="!tables.length" class="table-loading"><text>该库下无表（或无权限）</text></view>
              <view v-for="table in tables" :key="table.name" class="table-row-item" @click="insertTableTemplate(table)">
                <view class="table-item-main">
                  <text class="table-item-name">{{ table.tableName || table.name }}</text>
                  <text v-if="table.chineseName" class="table-item-cn">{{ table.chineseName }}</text>
                </view>
                <text class="table-item-insert">插入模板</text>
              </view>
              <view v-if="hasMoreTables" class="table-more" @click="loadMoreTables">
                <text>{{ tablesLoadingMore ? '加载中…' : `加载更多表（剩 ${totalTables - tables.length}）` }}</text>
              </view>
            </view>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- ===== 执行历史抽屉（本机最近 200 条；点条目回填 SQL） ===== -->
    <view v-if="historyVisible" class="drawer-mask" @click="historyVisible = false">
      <view class="drawer" @click.stop>
        <view class="drawer-head">
          <text class="drawer-title">执行历史（本机）</text>
          <view class="drawer-head-actions">
            <text v-if="queryHistory.length" class="action-link danger" @click="clearHistory">清空</text>
            <text class="action-link" @click="historyVisible = false">关闭</text>
          </view>
        </view>
        <scroll-view class="drawer-scroll" scroll-y>
          <view v-if="!queryHistory.length" class="drawer-empty"><text>暂无执行历史，执行一次查询后自动记录（仅保存在本机）</text></view>
          <view v-for="(item, index) in queryHistory" :key="index" class="history-item" @click="applyHistorySql(item)">
            <view class="history-head">
              <text class="history-status" :class="item.ok ? 'ok' : 'fail'">{{ item.ok ? '成功' : '失败' }}</text>
              <text class="history-time">{{ item.time }}</text>
            </view>
            <text class="history-meta">
              {{ [item.rowCount != null ? `行数 ${item.rowCount}` : '', item.elapsedMs != null ? `${item.elapsedMs}ms` : '', item.source, item.engine].filter(Boolean).join(' · ') }}
            </text>
            <text class="history-sql">{{ item.sql }}</text>
            <text v-if="item.error" class="history-error">{{ item.error }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- ===== 常用 SQL 抽屉 ===== -->
    <view v-if="snippetsVisible" class="drawer-mask" @click="snippetsVisible = false">
      <view class="drawer" @click.stop>
        <view class="drawer-head">
          <text class="drawer-title">常用 SQL</text>
          <view class="drawer-head-actions">
            <text class="scope-toggle" @click="toggleSnippetScope">{{ snippetScope === 'mine' ? '看全部用户' : '只看我的' }}</text>
            <text class="action-link" @click="snippetsVisible = false">关闭</text>
          </view>
        </view>
        <scroll-view class="drawer-scroll" scroll-y>
          <view v-if="snippetsLoading" class="drawer-empty"><text>加载中…</text></view>
          <view v-else-if="!snippets.length" class="drawer-empty"><text>暂无常用 SQL，编辑器写好后点「存为常用」保存</text></view>
          <view v-for="item in snippets" :key="item.snippetId" class="snippet-item">
            <view class="snippet-head" @click="applySnippet(item)">
              <text class="snippet-name">{{ item.snippetName }}</text>
              <text class="snippet-use">使用</text>
            </view>
            <text v-if="item.remark" class="snippet-remark">{{ item.remark }}</text>
            <text class="snippet-sql">{{ item.sql }}</text>
            <view v-if="item.owner" class="snippet-foot">
              <text class="action-link" @click="editSnippet(item)">编辑</text>
              <text class="action-link danger" @click="removeSnippet(item)">删除</text>
            </view>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- ===== 行详情弹层（点结果行弹出：字段名 + 完整值列表，值可复制） ===== -->
    <view v-if="rowDetailVisible" class="drawer-mask" @click="rowDetailVisible = false">
      <view class="drawer drawer-row-detail" @click.stop>
        <view class="drawer-head">
          <text class="drawer-title">第 {{ rowDetail.rowIndex + 1 }} 行 · {{ rowDetail.rows.length }} 个字段</text>
          <view class="drawer-head-actions">
            <text class="scope-toggle" @click="copyRowDetail">复制整行</text>
            <text class="action-link" @click="rowDetailVisible = false">关闭</text>
          </view>
        </view>
        <scroll-view class="drawer-scroll" scroll-y>
          <view v-for="item in rowDetail.rows" :key="item.name" class="rowdetail-item" @click="copyCell(item.value)">
            <view class="rowdetail-head">
              <text class="rowdetail-name">{{ item.name }}</text>
              <text v-if="item.type" class="rowdetail-type">{{ item.type }}</text>
            </view>
            <text class="rowdetail-value" selectable>{{ item.display }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- ===== 常用 SQL 保存/编辑弹层 ===== -->
    <view v-if="snippetFormVisible" class="drawer-mask" @click="snippetFormVisible = false">
      <view class="drawer drawer-form" @click.stop>
        <view class="drawer-head">
          <text class="drawer-title">{{ snippetForm.snippetId ? '编辑常用 SQL' : '保存为常用 SQL' }}</text>
          <text class="action-link" @click="snippetFormVisible = false">取消</text>
        </view>
        <view class="form-row">
          <text class="form-label">名称</text>
          <input v-model="snippetForm.snippetName" class="form-input" placeholder="如：门店日活跃查询" placeholder-class="var-placeholder" :maxlength="64" />
        </view>
        <view class="form-row">
          <text class="form-label">备注</text>
          <input v-model="snippetForm.remark" class="form-input" placeholder="可选，不超过256字" placeholder-class="var-placeholder" :maxlength="256" />
        </view>
        <view class="form-row">
          <text class="form-label">SQL</text>
          <text class="form-sql-preview">{{ snippetForm.sql || '（空）' }}</text>
        </view>
        <text class="action-btn primary form-save" @click="submitSnippet">保存</text>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 大数据查询页（个人中心入口，对应 web 端「大数据 → 大数据查询」/unidata/index.vue 的移动版）。
 *
 * 一期能力（与 web 端同一套后端接口，零后端改动）：
 * - 数据源切换 + 引擎动态探测（探测可用项才入下拉）；
 * - SQL 编辑：textarea 等宽字体 + 变量占位符（自动识别、逐变量填值、执行前全量替换、
 *   变量值本地记忆）+ 字号档位 + 编辑区/结果区全屏互斥切换；
 * - 只读执行：本地预校验（与 web/unidataSqlGuard 同规则）→ 后端强校验兜底 → 结果横滚表格
 *   （分批渲染防大结果卡顿）+ 单元格点击复制 + 整表复制（TSV）；
 * - 错误转译：中文结论 + 建议（与 web/unidataErrorTips 同规则），原始错误可展开复制；
 * - 常用 SQL：列表（我的/全部用户）、使用（回填编辑器，模板变量保留）、保存/编辑/删除。
 *
 * 二期能力：
 * - 库/表浏览抽屉：权限库清单（按库名过滤）→ 库下表分块懒加载（每块 200），
 *   点表把 `SELECT * FROM 库.表 LIMIT 10` 模板插入编辑器（字段级浏览在移动端不做，
 *   表全名复制走长按/点击单元格复制的既有交互）；
 * - 执行历史抽屉：本机最近 200 条（服务作用域隔离），点条目回填 SQL（不自动执行）。
 *
 * 与 web 端的有意差异（移动场景裁剪）：字段级树浏览、SQL 补全/格式化、Excel/CSV 导出、
 * 大批量导出任务不做——写 SQL 以「存为常用 → 填变量 → 执行」的模板复用为主。
 */
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import {
  listUnidataSources,
  listUnidataEngines,
  listUnidataDatabases,
  listUnidataTables,
  listUnidataTableColumns,
  executeUnidataQuery,
  listUnidataSqlSnippets,
  createUnidataSqlSnippet,
  updateUnidataSqlSnippet,
  removeUnidataSqlSnippet
} from '../../api/unidata'
import { extractSqlVariables, validateSqlTemplate, applySqlVariables, validateReadonlySql } from '../../utils/unidata-sql'
import { describeUnidataError } from '../../utils/unidata-error-tips'
import { loadQueryHistory, pushQueryHistory, clearQueryHistory } from '../../utils/unidata-history'
import { copyText } from '../../utils/clipboard'
import { getScopedStorageObject, setScopedStorageObject } from '../../utils/storage'
import { logError } from '../../utils/logger'

// ===== 本地存储键（服务作用域：换服务互不串） =====
/** SQL 模板与变量值的本地记忆（{ sql, variableValues }） */
const DRAFT_KEY = 'unidata_query_draft'
/** 字号档位与查询设置记忆（{ editorFontLevel, resultFontLevel, maxRows, timeoutSeconds }） */
const PREFS_KEY = 'unidata_query_prefs'

// ===== 数据源与引擎 =====
/** 数据源选项列表 */
const sources = ref([])
/** 当前选中的数据源编码 */
const activeSource = ref('')
const sourcesLoading = ref(false)

/** 引擎探测结果（全部候选含不可用项） */
const engineStatuses = ref([])
/** 当前选中引擎（空 = 数据源默认） */
const activeEngine = ref('')
const enginesLoading = ref(false)

const sourceLabels = computed(() => sources.value.map((item) => item.name || item.code))
const sourceIndex = computed(() => {
  const idx = sources.value.findIndex((item) => item.code === activeSource.value)
  return idx >= 0 ? idx : 0
})
const activeSourceLabel = computed(() => {
  const found = sources.value.find((item) => item.code === activeSource.value)
  return found ? found.name || found.code : '选择数据源'
})

/** 可用引擎（探测 available 才展示） */
const availableEngines = computed(() => engineStatuses.value.filter((item) => item.available))
const engineLabels = computed(() => availableEngines.value.map((item) => engineLabelOf(item.engine)))
const engineIndex = computed(() => availableEngines.value.findIndex((item) => item.engine === activeEngine.value))
const engineLabel = computed(() => {
  if (!availableEngines.value.length) return '无可用引擎'
  const found = availableEngines.value.find((item) => item.engine === activeEngine.value)
  return found ? engineLabelOf(found.engine) : '选择引擎'
})

/**
 * 引擎显示名。
 * @param {string} engine 引擎标识
 * @returns {string} 显示名
 */
function engineLabelOf(engine) {
  if (engine === 'kyuubi') return 'kyuubi（Spark SQL）'
  if (engine === 'starrocks') return 'starrocks'
  return String(engine || '')
}

/**
 * 切换数据源：重置引擎并重新探测。
 * @param {object} e picker change 事件
 */
function handleSourceChange(e) {
  const idx = Number(e.detail && e.detail.value) || 0
  const target = sources.value[idx]
  if (!target || target.code === activeSource.value) return
  activeSource.value = target.code
  activeEngine.value = ''
  loadEngines()
}

/**
 * 切换引擎。
 * @param {object} e picker change 事件
 */
function handleEngineChange(e) {
  const idx = Number(e.detail && e.detail.value) || 0
  const target = availableEngines.value[idx]
  if (target) activeEngine.value = target.engine
}

/**
 * 加载数据源列表；已有选中项保持，否则默认第一个并联动探测引擎。
 */
async function loadSources() {
  if (sourcesLoading.value) return
  sourcesLoading.value = true
  try {
    const res = await listUnidataSources()
    sources.value = (res && res.data) || []
    if (sources.value.length && !sources.value.some((item) => item.code === activeSource.value)) {
      activeSource.value = sources.value[0].code
      loadEngines()
    }
    if (!sources.value.length) {
      uni.showToast({ title: '未配置大数据查询数据源，请联系管理员', icon: 'none', duration: 3000 })
    }
  } catch (err) {
    // request 封装已 toast 错误信息，这里保留空态即可
  } finally {
    sourcesLoading.value = false
  }
}

/**
 * 探测当前数据源可用引擎：默认选中数据源配置的 defaultEngine，否则第一个可用项。
 */
async function loadEngines() {
  if (!activeSource.value || enginesLoading.value) return
  enginesLoading.value = true
  try {
    const res = await listUnidataEngines(activeSource.value)
    engineStatuses.value = (res && res.data) || []
    const available = availableEngines.value.map((item) => item.engine)
    if (!available.includes(activeEngine.value)) {
      const source = sources.value.find((item) => item.code === activeSource.value)
      const preferred = source && source.defaultEngine
      activeEngine.value = available.includes(preferred) ? preferred : available[0] || ''
    }
    if (!available.length) {
      uni.showToast({ title: '当前数据源暂无可用查询引擎', icon: 'none' })
    }
  } catch (err) {
    // 静默：引擎下拉为空态；切换数据源会再次触发探测
  } finally {
    enginesLoading.value = false
  }
}

// ===== 查询设置 =====
const settingsVisible = ref(false)
/** 最大返回行数（10~10000） */
const maxRows = ref(200)
/** 查询超时秒数（10~600） */
const timeoutSeconds = ref(180)

/**
 * 调整最大行数。
 * @param {object} e slider change 事件
 */
function handleMaxRowsChange(e) {
  maxRows.value = Number(e.detail && e.detail.value) || 200
}

/**
 * 调整超时秒数。
 * @param {object} e slider change 事件
 */
function handleTimeoutChange(e) {
  timeoutSeconds.value = Number(e.detail && e.detail.value) || 180
}

// ===== SQL 编辑与变量 =====
/** SQL 模板文本（可含变量占位符） */
const sqlText = ref('')
/** 识别出的变量名列表（按出现顺序去重） */
const variableNames = ref([])
/** 变量值映射（本地记忆，跨会话保持） */
const variableValues = ref({})

/**
 * SQL 内容变化时重新识别变量：新变量自动出现输入框，删除占位符对应输入框消失；
 * 变量值按名字保留（曾填过的值回填）。
 */
watch(sqlText, (text) => {
  variableNames.value = extractSqlVariables(text)
  const next = {}
  for (const name of variableNames.value) {
    next[name] = variableValues.value[name] || ''
  }
  variableValues.value = next
})

/** 草稿本地记忆防抖定时器 */
let draftTimer = null

/**
 * 保存草稿与偏好到本地存储（服务作用域）。
 */
function saveDraft() {
  try {
    setScopedStorageObject(DRAFT_KEY, {
      sql: sqlText.value,
      variableValues: variableValues.value
    })
    setScopedStorageObject(PREFS_KEY, {
      editorFontLevel: editorFontLevel.value,
      resultFontLevel: resultFontLevel.value,
      maxRows: maxRows.value,
      timeoutSeconds: timeoutSeconds.value
    })
  } catch (err) {
    // 存储失败不影响编辑
  }
}

/**
 * 恢复草稿与偏好（页面初始化时调用一次）。
 */
function restoreDraft() {
  try {
    const prefs = getScopedStorageObject(PREFS_KEY)
    if (prefs) {
      if ([0, 1, 2, 3].includes(prefs.editorFontLevel)) editorFontLevel.value = prefs.editorFontLevel
      if ([0, 1, 2, 3].includes(prefs.resultFontLevel)) resultFontLevel.value = prefs.resultFontLevel
      if (prefs.maxRows >= 10 && prefs.maxRows <= 10000) maxRows.value = prefs.maxRows
      if (prefs.timeoutSeconds >= 10 && prefs.timeoutSeconds <= 600) timeoutSeconds.value = prefs.timeoutSeconds
    }
    const draft = getScopedStorageObject(DRAFT_KEY)
    if (draft) {
      sqlText.value = String(draft.sql || '')
      variableValues.value = draft.variableValues || {}
    }
  } catch (err) {
    // 读取失败从空态开始
  }
}

// ===== 执行查询 =====
/** 执行中标记（防重复提交 + 按钮态） */
const executing = ref(false)
/** 最近一次原始错误文本（转译前的） */
const queryError = ref('')
/** 转译后的错误信息 { summary, advice } */
const errorInfo = ref(null)
/** 原始错误展开标记 */
const errorRawVisible = ref(false)
/** 查询结果 { sqlType, columns, rows, rowCount, truncated, elapsedMs } */
const queryResult = ref(null)
/** 执行计时器句柄 */
const elapsedTimer = ref(null)
/** 已等待秒数（执行中显示） */
const elapsedSeconds = ref(0)

const elapsedText = computed(() => (elapsedSeconds.value ? `${elapsedSeconds.value}s` : ''))

/**
 * 启动执行计时（每秒刷新，执行中按钮与结果区显示已等待时长）。
 */
function startElapsed() {
  stopElapsed()
  elapsedSeconds.value = 0
  elapsedTimer.value = setInterval(() => {
    elapsedSeconds.value += 1
  }, 1000)
}

/**
 * 停止执行计时。
 */
function stopElapsed() {
  if (elapsedTimer.value) {
    clearInterval(elapsedTimer.value)
    elapsedTimer.value = null
  }
}

/**
 * 执行查询主流程：变量检查 → 全量替换 → 本地只读预校验 → 提交后端。
 */
async function runQuery() {
  if (executing.value) return
  if (!activeSource.value) {
    uni.showToast({ title: '请先选择数据源', icon: 'none' })
    return
  }
  const template = sqlText.value
  // 模板合法性：空占位符检查
  const templateError = validateSqlTemplate(template)
  if (templateError) {
    uni.showToast({ title: templateError, icon: 'none' })
    return
  }
  // 变量检查：识别到的变量必须全部填写
  const missing = variableNames.value.find((name) => !String(variableValues.value[name] || '').trim())
  if (missing) {
    uni.showToast({ title: `请填写变量 ${missing} 的值`, icon: 'none' })
    return
  }
  // 全量替换变量后本地只读预校验（后端仍会兜底）
  const finalSql = applySqlVariables(template, variableValues.value)
  const readonlyError = validateReadonlySql(finalSql)
  if (readonlyError) {
    uni.showToast({ title: readonlyError, icon: 'none', duration: 3000 })
    return
  }

  executing.value = true
  queryError.value = ''
  errorInfo.value = null
  errorRawVisible.value = false
  queryResult.value = null
  startElapsed()
  const startedAt = Date.now()
  try {
    const res = await executeUnidataQuery(activeSource.value, {
      sql: finalSql,
      maxRows: maxRows.value,
      timeoutSeconds: timeoutSeconds.value,
      engine: activeEngine.value || null
    })
    const result = (res && res.data) || {}
    queryResult.value = result
    visibleRowCount.value = Math.min(FIRST_BATCH_ROWS, result.rowCount || 0)
    if (!result.columns || !result.columns.length) {
      uni.showToast({ title: `执行完成，无返回列（行数 ${result.rowCount || 0}）`, icon: 'none' })
    }
    // 记录成功历史（SQL 存最终执行文本，便于回填复跑）
    pushQueryHistory({
      ok: true,
      sql: finalSql,
      source: activeSource.value,
      engine: activeEngine.value || '',
      rowCount: result.rowCount ?? null,
      elapsedMs: result.elapsedMs ?? Date.now() - startedAt
    })
  } catch (err) {
    queryError.value = (err && err.message) || '查询失败'
    errorInfo.value = describeUnidataError(queryError.value)
    logError('unidata', `SQL 执行失败：${queryError.value.slice(0, 200)}`)
    // 记录失败历史（错误摘要 200 字，与本地存储条目口径一致）
    pushQueryHistory({
      ok: false,
      sql: finalSql,
      source: activeSource.value,
      engine: activeEngine.value || '',
      rowCount: null,
      elapsedMs: Date.now() - startedAt,
      error: queryError.value
    })
  } finally {
    stopElapsed()
    executing.value = false
  }
}

// ===== 结果展示 =====
/** 首批渲染行数：大结果全量渲染会卡滚动，分批加载 */
const FIRST_BATCH_ROWS = 50
/** 当前已渲染行数 */
const visibleRowCount = ref(0)

/** 结果元信息（行数/耗时/截断） */
const resultMetaText = computed(() => {
  if (!queryResult.value) return '查询结果'
  const parts = [`行数 ${queryResult.value.rowCount ?? 0}`]
  if (queryResult.value.elapsedMs) parts.push(`${(queryResult.value.elapsedMs / 1000).toFixed(1)}s`)
  if (queryResult.value.truncated) parts.push('已截断')
  return parts.join(' · ')
})

/** 实际渲染的列（过滤空名列） */
const visibleColumns = computed(() => {
  if (!queryResult.value) return []
  return (queryResult.value.columns || []).filter((col) => col && col.name)
})

/** 宽表横向最小宽度：按列数估算（索引列 64 + 每数据列 240），驱动横向滚动 */
const tableMinWidth = computed(() => `${64 + visibleColumns.value.length * 240}rpx`)

/** 当前渲染的数据行切片 */
const visibleRows = computed(() => {
  if (!queryResult.value) return []
  return (queryResult.value.rows || []).slice(0, visibleRowCount.value)
})

/** 是否还有未渲染的行 */
const hasMoreRows = computed(() => {
  if (!queryResult.value) return false
  return visibleRowCount.value < (queryResult.value.rowCount || 0)
})

/**
 * 加载更多结果行（每批 +100）。
 */
function loadMoreRows() {
  visibleRowCount.value = Math.min(visibleRowCount.value + 100, queryResult.value ? queryResult.value.rowCount || 0 : 0)
}

/**
 * 单元格格式化：对象/数组序列化为 JSON 文本（与 web 端展示口径一致），null 显示 (null)。
 * @param {*} value 单元格原始值
 * @returns {string} 展示文本
 */
function formatCell(value) {
  if (value === null || value === undefined) return '(null)'
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value)
    } catch (err) {
      return String(value)
    }
  }
  return String(value)
}

/**
 * 复制单元格内容（点击表头复制列名，点击数据格复制原始值）。
 * @param {*} value 单元格值或列名
 */
function copyCell(value) {
  copyText(value === null || value === undefined ? '' : formatCell(value))
}

/**
 * 复制全部结果（TSV 格式，可直接粘贴到 Excel；与 web 端复制口径一致）。
 */
function copyResult() {
  if (!queryResult.value || !visibleColumns.value.length) return
  const header = visibleColumns.value.map((col) => col.name).join('\t')
  const lines = visibleRows.value.map((row) => visibleColumns.value.map((col) => formatCell(row[col.name])).join('\t'))
  copyText([header, ...lines].join('\n'))
}

// ===== 字号档位与全屏 =====
/** 字号档位（0~3，CSS font-0~font-3） */
const editorFontLevel = ref(1)
const resultFontLevel = ref(1)
/** 编辑区/结果区全屏（互斥：同一时间只有一个区域占满屏幕） */
const editorFullscreen = ref(false)
const resultFullscreen = ref(false)

// 草稿/设置本地记忆：变更停顿 800ms 后写入（服务作用域键，切服务互不串）。
// 放在全部 ref 声明之后，避免 watch 源数组引用到尚未初始化的变量（TDZ）
watch([sqlText, variableValues, maxRows, timeoutSeconds, editorFontLevel, resultFontLevel], () => {
  if (draftTimer) clearTimeout(draftTimer)
  draftTimer = setTimeout(saveDraft, 800)
}, { deep: true })

/** 编辑区默认高度（非全屏态，自适应三行左右） */
const editorHeight = ref('220px')
/** 编辑区全屏高度（全屏时撑满视口剩余空间） */
const editorFullscreenHeight = ref('60vh')

/**
 * 计算全屏编辑高度：窗口高度 - 顶部导航与工具区（约 120px）。
 */
function calcEditorFullscreenHeight() {
  try {
    const info = uni.getSystemInfoSync()
    const heightPx = Math.max(info.windowHeight - 120, 300)
    editorFullscreenHeight.value = `${heightPx}px`
  } catch (err) {
    editorFullscreenHeight.value = '60vh'
  }
}

/**
 * 切换编辑区全屏（进入时隐藏结果区，退出恢复）。
 */
function toggleEditorFullscreen() {
  editorFullscreen.value = !editorFullscreen.value
  if (editorFullscreen.value) resultFullscreen.value = false
  calcEditorFullscreenHeight()
}

/**
 * 切换结果区全屏（进入时隐藏编辑区，退出恢复）。
 */
function toggleResultFullscreen() {
  resultFullscreen.value = !resultFullscreen.value
  if (resultFullscreen.value) editorFullscreen.value = false
}

/**
 * 字号调大（0~3 档边界钳制）。
 * @param {string} area 'editor' | 'result'
 */
function fontSizeUp(area) {
  if (area === 'editor') editorFontLevel.value = Math.min(editorFontLevel.value + 1, 3)
  else resultFontLevel.value = Math.min(resultFontLevel.value + 1, 3)
}

/**
 * 字号调小（0~3 档边界钳制）。
 * @param {string} area 'editor' | 'result'
 */
function fontSizeDown(area) {
  if (area === 'editor') editorFontLevel.value = Math.max(editorFontLevel.value - 1, 0)
  else resultFontLevel.value = Math.max(resultFontLevel.value - 1, 0)
}

// ===== SQL 编辑区辅助操作 =====
/**
 * 清空 SQL（模板与结果一并清理；变量值保留便于重填）。
 */
function clearSql() {
  if (!sqlText.value) return
  uni.showModal({
    title: '清空 SQL',
    content: '将清空编辑器内容与当前结果，变量值保留，确定继续吗？',
    success: (res) => {
      if (!res.confirm) return
      sqlText.value = ''
      queryResult.value = null
      queryError.value = ''
      errorInfo.value = null
    }
  })
}

/**
 * 复制当前 SQL 模板（变量占位符原样复制）。
 */
function copySql() {
  copyText(sqlText.value)
}

// ===== 常用 SQL =====
const snippetsVisible = ref(false)
const snippetsLoading = ref(false)
const snippets = ref([])
/** 可见范围：mine（仅自己，默认）/ all（全部用户） */
const snippetScope = ref('mine')
/** 保存/编辑表单弹层 */
const snippetFormVisible = ref(false)
const snippetForm = ref({ snippetId: '', snippetName: '', remark: '', sql: '' })

/**
 * 打开常用 SQL 抽屉并加载列表。
 */
function openSnippets() {
  snippetsVisible.value = true
  loadSnippets()
}

/**
 * 切换可见范围（我的 / 全部用户）并重新加载。
 */
function toggleSnippetScope() {
  snippetScope.value = snippetScope.value === 'mine' ? 'all' : 'mine'
  loadSnippets()
}

/**
 * 加载常用 SQL 列表。
 */
async function loadSnippets() {
  if (snippetsLoading.value) return
  snippetsLoading.value = true
  try {
    const res = await listUnidataSqlSnippets(snippetScope.value)
    snippets.value = (res && res.data) || []
  } catch (err) {
    // request 封装已 toast
  } finally {
    snippetsLoading.value = false
  }
}

/**
 * 使用片段：SQL 回填编辑器（变量占位符原样带回，变量值按名字自动回填记忆值）。
 * @param {object} item 片段条目
 */
function applySnippet(item) {
  if (!item || !item.sql) return
  sqlText.value = item.sql
  snippetsVisible.value = false
  uni.showToast({ title: '已填入编辑器', icon: 'none' })
}

/**
 * 打开保存表单（新增：带入当前编辑器 SQL）。
 */
function saveSnippet() {
  if (!sqlText.value.trim()) {
    uni.showToast({ title: '编辑器为空，先写好 SQL 再保存', icon: 'none' })
    return
  }
  snippetForm.value = { snippetId: '', snippetName: '', remark: '', sql: sqlText.value }
  snippetFormVisible.value = true
}

/**
 * 打开编辑表单（回填片段内容）。
 * @param {object} item 片段条目
 */
function editSnippet(item) {
  snippetForm.value = { snippetId: item.snippetId, snippetName: item.snippetName, remark: item.remark || '', sql: item.sql }
  snippetFormVisible.value = true
}

/**
 * 提交保存/编辑常用 SQL（snippetId 有值走编辑，否则新增）。
 */
async function submitSnippet() {
  const form = snippetForm.value
  if (!form.snippetName.trim()) {
    uni.showToast({ title: '请填写名称', icon: 'none' })
    return
  }
  if (!form.sql.trim()) {
    uni.showToast({ title: 'SQL 不能为空', icon: 'none' })
    return
  }
  try {
    if (form.snippetId) {
      await updateUnidataSqlSnippet(form.snippetId, {
        snippetName: form.snippetName.trim(),
        remark: form.remark.trim(),
        sql: form.sql
      })
    } else {
      await createUnidataSqlSnippet({
        snippetName: form.snippetName.trim(),
        remark: form.remark.trim(),
        sql: form.sql
      })
    }
    snippetFormVisible.value = false
    uni.showToast({ title: '已保存', icon: 'none' })
    loadSnippets()
  } catch (err) {
    // request 封装已 toast
  }
}

/**
 * 删除常用 SQL（二次确认；仅自己的片段展示删除按钮）。
 * @param {object} item 片段条目
 */
function removeSnippet(item) {
  uni.showModal({
    title: '删除常用 SQL',
    content: `确定删除「${item.snippetName}」吗？删除后不可恢复。`,
    success: async (res) => {
      if (!res.confirm) return
      try {
        await removeUnidataSqlSnippet(item.snippetId)
        uni.showToast({ title: '已删除', icon: 'none' })
        loadSnippets()
      } catch (err) {
        // request 封装已 toast
      }
    }
  })
}

// ===== 库/表浏览抽屉（二期） =====
/** 抽屉可见性 */
const browserVisible = ref(false)
/** 权限库清单（全部，过滤在本地做） */
const databases = ref([])
const databasesLoading = ref(false)
/** 库名过滤关键字 */
const dbKeyword = ref('')
/** 当前展开的库名（单开：同一时间只展开一个库，避免长清单全展开卡顿） */
const expandedDb = ref('')
/** 展开库下的表清单（分块） */
const tables = ref([])
const tablesLoading = ref(false)
const tablesLoadingMore = ref(false)
/** 展开库下的表总数（判断还有没有下一块） */
const totalTables = ref(0)
/** 表分块大小（与 web 端 TABLE_CHUNK 一致；后端分页上限 1000） */
const TABLE_CHUNK = 200

/** 按关键字过滤后的库清单（库名包含即命中，不区分大小写） */
const filteredDatabases = computed(() => {
  const kw = dbKeyword.value.trim().toLowerCase()
  if (!kw) return databases.value
  return databases.value.filter((db) => String(db.name || '').toLowerCase().includes(kw))
})

/** 展开库是否还有未加载的表 */
const hasMoreTables = computed(() => tables.value.length < totalTables.value)

/**
 * 打开库表浏览抽屉并加载库清单。
 */
function openBrowser() {
  browserVisible.value = true
  if (!databases.value.length) {
    loadDatabases()
  }
}

/**
 * 重新加载库清单（顶部刷新按钮；清空展开态与表清单）。
 */
function reloadDatabases() {
  expandedDb.value = ''
  tables.value = []
  totalTables.value = 0
  loadDatabases()
}

/**
 * 加载权限库清单（切换数据源后首次打开时重新拉取）。
 */
async function loadDatabases() {
  if (!activeSource.value) {
    uni.showToast({ title: '请先选择数据源', icon: 'none' })
    return
  }
  if (databasesLoading.value) return
  databasesLoading.value = true
  try {
    const res = await listUnidataDatabases(activeSource.value)
    databases.value = (res && res.data) || []
    // 数据源变化后旧库表清单不再适用，清空
    tables.value = []
    totalTables.value = 0
  } catch (err) {
    // request 封装已 toast
  } finally {
    databasesLoading.value = false
  }
}

/**
 * 展开/收起库节点：展开时懒加载该库下第一块表清单。
 * @param {object} db 库条目 { name, layer }
 */
function toggleDatabase(db) {
  if (expandedDb.value === db.name) {
    expandedDb.value = ''
    return
  }
  expandedDb.value = db.name
  tables.value = []
  totalTables.value = 0
  loadTables(db.name, 1)
}

/**
 * 拉取指定库的表清单分页并填充（pageNo 从 1 开始）。
 * @param {string} dbName 库名
 * @param {number} pageNo 页码
 */
async function loadTables(dbName, pageNo) {
  const loadingRef = pageNo === 1 ? tablesLoading : tablesLoadingMore
  if (loadingRef.value) return
  loadingRef.value = true
  try {
    const res = await listUnidataTables(activeSource.value, {
      dbName,
      pageNo,
      pageSize: TABLE_CHUNK
    })
    const data = (res && res.data) || {}
    const rows = data.rows || []
    tables.value = pageNo === 1 ? rows : [...tables.value, ...rows]
    totalTables.value = data.total || tables.value.length
  } catch (err) {
    // request 封装已 toast
  } finally {
    if (pageNo === 1) tablesLoading.value = false
    else tablesLoadingMore.value = false
  }
}

/**
 * 加载更多表（下一块追加）。
 */
function loadMoreTables() {
  if (!expandedDb.value || tablesLoadingMore.value) return
  const pageNo = Math.floor(tables.value.length / TABLE_CHUNK) + 1
  loadTables(expandedDb.value, pageNo)
}

/**
 * 把表查询模板插入编辑器（与 web 端 insertTableToSql 同语义）：
 * 编辑器为空直接替换，否则追加到末尾（空一行分隔）。
 * @param {object} table 表条目 { name(db.table), tableName }
 */
function insertTableTemplate(table) {
  const template = `SELECT *\nFROM ${table.name}\nLIMIT 10`
  if (!sqlText.value.trim()) {
    sqlText.value = template
  } else {
    sqlText.value = `${sqlText.value.replace(/\s+$/, '')}\n\n${template}\n`
  }
  browserVisible.value = false
  uni.showToast({ title: '已插入查询模板', icon: 'none' })
}

// ===== 执行历史抽屉（二期） =====
/** 抽屉可见性 */
const historyVisible = ref(false)
/** 执行历史（新的在前，最多 200 条） */
const queryHistory = ref([])

/**
 * 打开执行历史抽屉并加载本地记录。
 */
function openHistory() {
  historyVisible.value = true
  queryHistory.value = loadQueryHistory()
}

/**
 * 回填历史 SQL 到编辑器（不自动执行）；变量值若曾有记忆会自动带回。
 * @param {object} item 历史条目
 */
function applyHistorySql(item) {
  if (!item || !item.sql) return
  sqlText.value = item.sql
  historyVisible.value = false
  uni.showToast({ title: '已回填编辑器', icon: 'none' })
}

/**
 * 清空执行历史（二次确认）。
 */
function clearHistory() {
  uni.showModal({
    title: '清空执行历史',
    content: '将删除本机保存的全部执行记录，确定继续吗？',
    success: (res) => {
      if (!res.confirm) return
      clearQueryHistory()
      queryHistory.value = []
      uni.showToast({ title: '已清空', icon: 'none' })
    }
  })
}

// ===== 行详情弹层（点结果行查看字段完整内容） =====
/** 弹层可见性 */
const rowDetailVisible = ref(false)
/** 当前查看的行：{ rowIndex, rows: [{ name, type, value, display }] } */
const rowDetail = ref({ rowIndex: 0, rows: [] })

/**
 * 打开行详情弹层：把该行每个字段整理成 名称/类型/原始值/展示文本 结构。
 * 大内容（扩展字段 JSON、长文本）在弹层里完整可读（可滚动），点单字段复制。
 * @param {object} row 行数据对象（key=列名）
 * @param {number} rowIndex 行号（0 起，展示 +1）
 */
function openRowDetail(row, rowIndex) {
  const rows = visibleColumns.value.map((col) => {
    const raw = row[col.name]
    return {
      name: col.name,
      type: col.type || '',
      value: raw,
      display: formatCell(raw)
    }
  })
  rowDetail.value = { rowIndex, rows }
  rowDetailVisible.value = true
}

/**
 * 复制整行（TSV：表头 + 该行值，与「复制结果」单行口径一致）。
 */
function copyRowDetail() {
  const { rows } = rowDetail.value
  if (!rows.length) return
  copyText(`${rows.map((item) => item.name).join('\t')}\n${rows.map((item) => item.display).join('\t')}`)
}

// ===== 生命周期 =====
onMounted(() => {
  restoreDraft()
  loadSources()
  // #ifdef APP-PLUS
  // App 端键盘弹出压缩窗口时，全屏编辑高度需跟随窗口重算
  if (uni.onWindowResize) {
    uni.onWindowResize(() => {
      if (editorFullscreen.value) calcEditorFullscreenHeight()
    })
  }
  // #endif
})

onUnmounted(() => {
  stopElapsed()
  if (draftTimer) clearTimeout(draftTimer)
})
</script>

<style scoped>
.uq-page {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background-color: #f5f6fa;
}

/* ===== 顶部工具栏 ===== */
.toolbar {
  display: flex;
  align-items: center;
  padding: 16rpx 24rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #f0f2f5;
}
.toolbar-picker {
  margin-right: 20rpx;
  max-width: 320rpx;
}
.picker-value {
  font-size: 26rpx;
  color: #303133;
  padding: 10rpx 20rpx;
  background-color: #f5f6fa;
  border-radius: 8rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  display: block;
}
.picker-value.disabled {
  color: #c0c4cc;
}
.toolbar-link {
  margin-left: auto;
  font-size: 26rpx;
  color: #409eff;
  padding: 8rpx 12rpx;
}
.toolbar-link + .toolbar-link {
  margin-left: 12rpx;
}

/* ===== 设置面板 ===== */
.settings-panel {
  padding: 8rpx 24rpx 16rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #f0f2f5;
}
.setting-row {
  display: flex;
  align-items: center;
}
.setting-label {
  width: 140rpx;
  font-size: 24rpx;
  color: #606266;
}
.setting-slider {
  flex: 1;
  margin: 0 16rpx;
}
.setting-tip {
  font-size: 22rpx;
  color: #c0c4cc;
  margin-top: 8rpx;
}

/* ===== SQL 编辑区 ===== */
.editor-section {
  display: flex;
  flex-direction: column;
  background-color: #ffffff;
  border-bottom: 1rpx solid #f0f2f5;
}
.uq-fullscreen-editor .editor-section {
  flex: 1;
  min-height: 0;
  border-bottom: none;
}
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12rpx 24rpx 4rpx;
}
.section-title {
  font-size: 24rpx;
  color: #909399;
}
.section-actions {
  display: flex;
  align-items: center;
}
.action-link {
  font-size: 26rpx;
  color: #409eff;
  padding: 8rpx 14rpx;
}
.action-link.danger {
  color: #f56c6c;
}
.sql-textarea {
  margin: 8rpx 24rpx;
  padding: 16rpx;
  width: auto;
  min-height: 160rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-family: 'Courier New', Courier, monospace;
  line-height: 1.5;
  font-size: 24rpx;
  color: #303133;
}
/* 字号档位（编辑区与结果区共用 0~3 档） */
.font-0 { font-size: 20rpx; }
.font-1 { font-size: 24rpx; }
.font-2 { font-size: 28rpx; }
.font-3 { font-size: 34rpx; }

/* ===== 变量区 ===== */
.vars-panel {
  margin: 4rpx 24rpx 8rpx;
  padding: 8rpx 0;
  background-color: #f0f7ff;
  border-radius: 12rpx;
}
.vars-title {
  padding: 4rpx 20rpx 8rpx;
}
.vars-title-text {
  font-size: 22rpx;
  color: #409eff;
}
.var-row {
  display: flex;
  align-items: center;
  padding: 6rpx 20rpx;
}
.var-name {
  width: 200rpx;
  font-size: 26rpx;
  color: #303133;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.var-input {
  flex: 1;
  height: 64rpx;
  padding: 0 20rpx;
  background-color: #ffffff;
  border-radius: 10rpx;
  font-size: 26rpx;
  color: #303133;
}
.var-placeholder {
  color: #c0c4cc;
}

/* ===== 编辑区操作条 ===== */
.editor-actions {
  display: flex;
  align-items: center;
  padding: 8rpx 24rpx 16rpx;
}
.action-btn {
  padding: 14rpx 30rpx;
  margin-right: 20rpx;
  font-size: 26rpx;
  color: #606266;
  background-color: #f5f6fa;
  border-radius: 10rpx;
}
.action-btn.primary {
  color: #ffffff;
  background-color: #3b82f6;
  font-weight: 600;
}
.action-btn.loading {
  opacity: 0.7;
}

/* ===== 错误面板 ===== */
.error-panel {
  margin: 12rpx 24rpx;
  padding: 16rpx 20rpx;
  background-color: #fef0f0;
  border-radius: 12rpx;
}
.error-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
}
.error-summary {
  flex: 1;
  font-size: 26rpx;
  color: #f56c6c;
  font-weight: 600;
}
.error-advice {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #e6a23c;
}
.error-raw {
  display: block;
  margin-top: 12rpx;
  max-height: 300rpx;
  overflow: hidden;
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
}

/* ===== 结果区 ===== */
.result-section {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background-color: #ffffff;
}
.uq-fullscreen-result .result-section {
  flex: 1;
}
.result-scroll {
  flex: 1;
  min-height: 0;
}
.result-empty {
  padding: 100rpx 40rpx;
  text-align: center;
}
.result-empty text {
  font-size: 26rpx;
  color: #c0c4cc;
}
.result-truncated {
  padding: 12rpx 24rpx;
  background-color: #fdf6ec;
}
.result-truncated text {
  font-size: 22rpx;
  color: #e6a23c;
}
.table-hscroll {
  width: 100%;
}
.table-inner {
  display: flex;
  flex-direction: column;
}
.table-row {
  display: flex;
  flex-direction: row;
  border-bottom: 1rpx solid #f0f2f5;
}
.row-odd {
  background-color: #fafbfc;
}
.table-head {
  position: sticky;
  top: 0;
  z-index: 2;
  background-color: #f5f6fa;
}
.table-cell {
  flex-shrink: 0;
  width: 240rpx;
  padding: 14rpx 16rpx;
  font-size: 24rpx;
  color: #606266;
  /* 单行截断：扩展字段/长 JSON 不换行撑高行，完整内容点行弹详情查看 */
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  line-height: 1.4;
}
.cell-index {
  width: 64rpx;
  color: #c0c4cc;
  text-align: center;
}
.cell-head {
  color: #303133;
  font-weight: 600;
}
.cell-type {
  font-size: 20rpx;
  color: #909399;
  font-weight: 400;
}
.result-more {
  padding: 20rpx;
  text-align: center;
}
.result-more text {
  font-size: 24rpx;
  color: #409eff;
}

/* ===== 常用 SQL 抽屉 ===== */
.drawer-mask {
  position: fixed;
  left: 0;
  top: 0;
  right: 0;
  bottom: 0;
  background-color: rgba(0, 0, 0, 0.45);
  z-index: 100;
  display: flex;
  align-items: flex-end;
}
.drawer {
  width: 100%;
  height: 72vh;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  display: flex;
  flex-direction: column;
  padding-bottom: env(safe-area-inset-bottom);
}
.drawer-form {
  height: auto;
  max-height: 80vh;
}
.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24rpx 28rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.drawer-title {
  font-size: 30rpx;
  color: #303133;
  font-weight: 600;
}
.drawer-head-actions {
  display: flex;
  align-items: center;
}
.scope-toggle {
  font-size: 26rpx;
  color: #409eff;
  margin-right: 20rpx;
}
.drawer-scroll {
  flex: 1;
  min-height: 0;
}
.drawer-empty {
  padding: 100rpx 40rpx;
  text-align: center;
}
.drawer-empty text {
  font-size: 26rpx;
  color: #c0c4cc;
}
.snippet-item {
  padding: 20rpx 28rpx;
  border-bottom: 1rpx solid #f5f6fa;
}
.snippet-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.snippet-name {
  font-size: 28rpx;
  color: #303133;
  font-weight: 600;
  flex: 1;
}
.snippet-use {
  font-size: 26rpx;
  color: #409eff;
  padding: 6rpx 20rpx;
  background-color: #f0f7ff;
  border-radius: 8rpx;
}
.snippet-remark {
  display: block;
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #909399;
}
.snippet-sql {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #606266;
  font-family: 'Courier New', Courier, monospace;
  word-break: break-all;
  max-lines: 3;
  overflow: hidden;
  text-overflow: ellipsis;
}
.snippet-foot {
  display: flex;
  margin-top: 8rpx;
}

/* ===== 保存/编辑表单 ===== */
.form-row {
  display: flex;
  align-items: flex-start;
  padding: 16rpx 28rpx 0;
}
.form-label {
  width: 110rpx;
  font-size: 26rpx;
  color: #606266;
  padding-top: 14rpx;
}
.form-input {
  flex: 1;
  height: 68rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
  color: #303133;
}
.form-sql-preview {
  flex: 1;
  max-height: 240rpx;
  overflow: hidden;
  padding: 14rpx 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 22rpx;
  color: #606266;
  font-family: 'Courier New', Courier, monospace;
  word-break: break-all;
}
.form-save {
  display: block;
  text-align: center;
  margin: 28rpx;
}

/* ===== 库/表浏览抽屉（二期） ===== */
.browser-filter-row {
  padding: 16rpx 28rpx 8rpx;
}
.db-node {
  border-bottom: 1rpx solid #f5f6fa;
}
.db-row {
  display: flex;
  align-items: center;
  padding: 20rpx 28rpx;
}
.db-arrow {
  width: 40rpx;
  font-size: 24rpx;
  color: #909399;
}
.db-name {
  flex: 1;
  font-size: 28rpx;
  color: #303133;
  font-weight: 600;
  word-break: break-all;
}
.db-layer {
  font-size: 20rpx;
  color: #e6a23c;
  padding: 2rpx 10rpx;
  background-color: #fdf6ec;
  border-radius: 6rpx;
  margin-left: 12rpx;
}
.table-list {
  padding: 0 28rpx 12rpx 68rpx;
  background-color: #fafbfc;
}
.table-loading {
  padding: 16rpx 0;
}
.table-loading text {
  font-size: 24rpx;
  color: #c0c4cc;
}
.table-row-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16rpx 20rpx;
  margin-bottom: 8rpx;
  background-color: #ffffff;
  border-radius: 10rpx;
}
.table-item-main {
  flex: 1;
  min-width: 0;
}
.table-item-name {
  display: block;
  font-size: 26rpx;
  color: #303133;
  word-break: break-all;
}
.table-item-cn {
  display: block;
  margin-top: 4rpx;
  font-size: 22rpx;
  color: #909399;
}
.table-item-insert {
  flex-shrink: 0;
  margin-left: 16rpx;
  font-size: 24rpx;
  color: #409eff;
  padding: 8rpx 18rpx;
  background-color: #f0f7ff;
  border-radius: 8rpx;
}
.table-more {
  padding: 16rpx 0;
  text-align: center;
}
.table-more text {
  font-size: 24rpx;
  color: #409eff;
}

/* ===== 执行历史抽屉（二期） ===== */
.history-item {
  padding: 20rpx 28rpx;
  border-bottom: 1rpx solid #f5f6fa;
}
.history-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.history-status {
  font-size: 24rpx;
  font-weight: 600;
  padding: 2rpx 14rpx;
  border-radius: 6rpx;
}
.history-status.ok {
  color: #67c23a;
  background-color: #f0f9eb;
}
.history-status.fail {
  color: #f56c6c;
  background-color: #fef0f0;
}
.history-time {
  font-size: 22rpx;
  color: #909399;
}
.history-meta {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #909399;
}
.history-sql {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #606266;
  font-family: 'Courier New', Courier, monospace;
  word-break: break-all;
  overflow: hidden;
  text-overflow: ellipsis;
  max-lines: 3;
}
.history-error {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #f56c6c;
  word-break: break-all;
  overflow: hidden;
  text-overflow: ellipsis;
  max-lines: 2;
}

/* ===== 行详情弹层（二期增补：字段完整内容查看） ===== */
.drawer-row-detail {
  height: 80vh;
}
.rowdetail-item {
  padding: 18rpx 28rpx;
  border-bottom: 1rpx solid #f5f6fa;
}
.rowdetail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.rowdetail-name {
  font-size: 26rpx;
  color: #303133;
  font-weight: 600;
  word-break: break-all;
}
.rowdetail-type {
  flex-shrink: 0;
  margin-left: 16rpx;
  font-size: 20rpx;
  color: #909399;
}
.rowdetail-value {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #606266;
  font-family: 'Courier New', Courier, monospace;
  word-break: break-all;
  line-height: 1.5;
}
</style>
