<template>
  <div class="sql-ace-shell" :class="{ 'is-fullscreen': isFullscreen }" :style="shellStyle">
    <!-- 标题栏：格式化/保存/全屏只作用于编辑器本身，按操作分组放在编辑器右上角 -->
    <div class="sql-ace-header">
      <span class="sql-ace-title">{{ $t('unidata.sqlEditor.title') }}</span>
      <span class="sql-ace-header-actions">
        <el-tooltip :content="$t('unidata.sqlEditor.formatTooltip')" placement="top">
          <el-button link size="small" icon="MagicStick" @click="emit('format')" />
        </el-tooltip>
        <el-tooltip v-if="showSave" :content="$t('unidata.sqlEditor.saveTooltip')" placement="top">
          <el-button link size="small" icon="Star" @click="emit('save')" />
        </el-tooltip>
        <el-tooltip :content="isFullscreen ? $t('unidata.sqlEditor.exitFullscreen') : $t('unidata.sqlEditor.fullscreen')" placement="top">
          <el-button link size="small" :icon="isFullscreen ? 'Close' : 'FullScreen'" @click="toggleFullscreen" />
        </el-tooltip>
      </span>
    </div>
    <div class="sql-ace-wrap">
      <v-ace-editor
        v-model:value="modelValue"
        lang="sql"
        theme="github"
        :options="editorOptions"
        class="sql-ace"
        @init="onInit"
      />
      <div v-if="!modelValue" class="sql-ace-placeholder">{{ placeholder }}</div>
    </div>
  </div>
</template>

<script setup name="SqlAceEditor">
import { VAceEditor } from 'vue3-ace-editor'
import 'ace-builds/src-noconflict/mode-sql'
import 'ace-builds/src-noconflict/theme-github'
import 'ace-builds/src-noconflict/ext-language_tools'
import 'ace-builds/src-noconflict/snippets/sql'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  placeholder: { type: String, default: '' },
  height: { type: String, default: '180px' },
  // 补全候选词（库/表/字段，来自已加载树节点）：[{ caption, value, meta }]
  words: { type: Array, default: () => [] },
  // 批量导出等复用场景不需要把 SQL 保存回常用片段库
  showSave: { type: Boolean, default: true },
})
const emit = defineEmits(['execute', 'format', 'save'])
const { t } = useI18n()

// 与查询契约一致：单条 SQL 上限 20000 字符（替代原 textarea 的 maxlength 行为）
const MAX_SQL_LENGTH = 20000

// 常用只读 SQL 关键字/函数补全（配合 mode-sql 高亮）
const SQL_KEYWORDS = [
  'SELECT', 'FROM', 'WHERE', 'GROUP BY', 'ORDER BY', 'HAVING', 'LIMIT', 'JOIN', 'LEFT JOIN', 'RIGHT JOIN',
  'INNER JOIN', 'ON', 'AS', 'AND', 'OR', 'NOT', 'NULL', 'IS NULL', 'IS NOT NULL', 'LIKE', 'IN', 'BETWEEN',
  'DISTINCT', 'UNION', 'UNION ALL', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'DESC', 'ASC', 'EXPLAIN',
  'SHOW CREATE TABLE', 'COUNT', 'SUM', 'AVG', 'MAX', 'MIN', 'CAST', 'COALESCE', 'IF', 'IFNULL',
  'ROW_NUMBER()', 'RANK()', 'OVER', 'PARTITION BY', 'WITH',
]

const modelValue = defineModel({ type: String, default: '' })
const isFullscreen = ref(false)
const editorOptions = {
  showPrintMargin: false,
  highlightActiveLine: true,
  fontSize: 15,
  tabSize: 2,
  wrap: false,
  enableBasicAutocompletion: true,
  enableLiveAutocompletion: true,
  enableSnippets: true,
  // SQL 模式无独立 worker，关闭避免控制台 worker 加载报错（关键字高亮不依赖 worker）
  useWorker: false,
}

/* 非全屏：外壳高度 = 编辑器高度 + 标题栏 36px；全屏：fixed 铺满视口留边距。 */
const shellStyle = computed(() => (isFullscreen.value ? {} : { height: `calc(${props.height} + 36px)` }))

function toggleFullscreen() {
  isFullscreen.value = !isFullscreen.value
  // fixed 切换后容器尺寸变化，ace 需要重新计算布局
  nextTick(() => editorInstance?.resize())
}

/* 编辑器就绪：绑定 Ctrl+Enter（Mac 为 Command+Enter）触发执行；装配 SQL 补全器（库表字段词 + 关键字）。 */
let editorInstance = null
function onInit(editor) {
  editorInstance = editor
  editor.commands.addCommand({
    name: 'unidataExecuteQuery',
    bindKey: { win: 'Ctrl-Enter', mac: 'Command-Enter' },
    exec: () => emit('execute'),
  })
  // 业务词（库/表/字段）与关键字排前，language_tools 默认补全器（文档词/关键字/片段）保留在后
  editor.completers = [
    {
      getCompletions: (editorRef, session, pos, prefix, callback) => {
        const wordItems = (props.words || []).map(item => ({
          caption: item.caption,
          value: item.value,
          meta: item.meta || t('unidata.sqlEditor.metaObject'),
          score: 600,
        }))
        const keywordItems = SQL_KEYWORDS.map(keyword => ({
          caption: keyword,
          value: keyword,
          meta: t('unidata.sqlEditor.metaKeyword'),
          score: 500,
        }))
        callback(null, [...wordItems, ...keywordItems])
      },
    },
    ...(editor.completers || []),
  ]
}

/* 获取本次要执行的 SQL：有选区时执行选中部分（去掉误选的前导分号），否则执行全部内容。 */
function getExecSql() {
  const selected = (editorInstance?.getSelectedText() || '')
    .trim()
    .replace(/^;+/, '')
    .trim()
  if (selected) return selected
  return (modelValue.value || '').trim()
}

/* 语法错误定位：把 sqlglot 返回的 Line/Col 映射为行标注 + 光标跳转。 */
function markError(line, column, text) {
  if (!editorInstance) return
  const row = Math.max(0, (Number(line) || 1) - 1)
  const col = Math.max(0, (Number(column) || 1) - 1)
  editorInstance.getSession().setAnnotations([{ row, column: col, type: 'error', text: String(text || '').slice(0, 200) }])
  editorInstance.gotoLine(row + 1, col, true)
}

/* 清除错误标注（每次发起新查询前调用）。 */
function clearErrorMarkers() {
  editorInstance?.getSession().setAnnotations([])
}

defineExpose({ getExecSql, markError, clearErrorMarkers })

/* 输入同步 + 超长截断：v-model:value 已双向同步，这里负责超限截断，超限提示一次、回到限内后允许再次提示。 */
let limitWarned = false
watch(modelValue, value => {
  if (value && value.length > MAX_SQL_LENGTH) {
    modelValue.value = value.slice(0, MAX_SQL_LENGTH)
    if (!limitWarned) {
      ElMessage.warning(t('unidata.sqlEditor.truncatedWarning', { n: MAX_SQL_LENGTH }))
      limitWarned = true
    }
  } else {
    limitWarned = false
  }
})
</script>

<style scoped>
.sql-ace-shell { display: flex; flex-direction: column; width: 100%; }
.sql-ace-shell.is-fullscreen { position: fixed; inset: 10px; z-index: 3000; height: auto !important; background: var(--el-bg-color); border: 1px solid var(--el-border-color-light); border-radius: 4px; padding: 8px 10px; box-shadow: var(--el-box-shadow-light); }
.sql-ace-header { display: flex; align-items: center; justify-content: space-between; height: 32px; }
.sql-ace-title { color: var(--el-text-color-secondary); font-size: 13px; }
.sql-ace-header-actions { display: flex; align-items: center; gap: 4px; }
.sql-ace-wrap { position: relative; flex: 1; min-height: 0; width: 100%; }
.sql-ace { width: 100%; height: 100%; border: 1px solid var(--el-border-color); border-radius: 4px; }
.sql-ace-placeholder {
  /* 居中悬浮：不依赖行号栏宽度，避免左对齐时压到 gutter、叠在当前行底色上显突兀 */
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  max-width: calc(100% - 32px);
  color: var(--el-text-color-placeholder);
  font-size: 14px;
  text-align: center;
  pointer-events: none;
  white-space: pre-wrap;
}

/* github 主题对 SQL 关键字仅加粗黑字、当前行是淡黄底，观感不明显；
   这里按主流数据库 IDE（DataGrip/VS）配色覆盖 token 颜色。
   选择器 .sql-ace[data-v] .ace_xxx 比主题的 .ace-github .ace_xxx 多一级属性选择器，可稳定覆盖。 */
.sql-ace :deep(.ace_keyword) { color: #0033b3; font-weight: 600; }
.sql-ace :deep(.ace_string) { color: #a31515; }
.sql-ace :deep(.ace_numeric) { color: #098658; }
.sql-ace :deep(.ace_comment) { color: #8c8c8c; font-style: italic; }
.sql-ace :deep(.ace_function) { color: #6f42c1; }
.sql-ace :deep(.ace_active-line) { background: rgba(64, 158, 255, 0.06); }
</style>
