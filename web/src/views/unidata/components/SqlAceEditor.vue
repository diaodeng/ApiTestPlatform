<template>
  <div class="sql-ace-wrap" :style="{ height }">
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
</template>

<script setup name="SqlAceEditor">
import { VAceEditor } from 'vue3-ace-editor'
import 'ace-builds/src-noconflict/mode-sql'
import 'ace-builds/src-noconflict/theme-github'
import { ElMessage } from 'element-plus'

const props = defineProps({
  placeholder: { type: String, default: '' },
  height: { type: String, default: '180px' },
})
const emit = defineEmits(['execute'])

// 与查询契约一致：单条 SQL 上限 20000 字符（替代原 textarea 的 maxlength 行为）
const MAX_SQL_LENGTH = 20000

const modelValue = defineModel({ type: String, default: '' })
const editorOptions = {
  showPrintMargin: false,
  highlightActiveLine: true,
  fontSize: 15,
  tabSize: 2,
  wrap: false,
  // SQL 模式无独立 worker，关闭避免控制台 worker 加载报错（关键字高亮不依赖 worker）
  useWorker: false,
}

/* 编辑器就绪：绑定 Ctrl+Enter（Mac 为 Command+Enter）触发执行，与原 textarea 快捷键行为一致。 */
let editorInstance = null
function onInit(editor) {
  editorInstance = editor
  editor.commands.addCommand({
    name: 'unidataExecuteQuery',
    bindKey: { win: 'Ctrl-Enter', mac: 'Command-Enter' },
    exec: () => emit('execute'),
  })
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

defineExpose({ getExecSql })

/* 输入同步 + 超长截断：v-model:value 已双向同步，这里负责超限截断，超限提示一次、回到限内后允许再次提示。 */
let limitWarned = false
watch(modelValue, value => {
  if (value && value.length > MAX_SQL_LENGTH) {
    modelValue.value = value.slice(0, MAX_SQL_LENGTH)
    if (!limitWarned) {
      ElMessage.warning(`SQL 最多 ${MAX_SQL_LENGTH} 字符，超出部分已截断`)
      limitWarned = true
    }
  } else {
    limitWarned = false
  }
})
</script>

<style scoped>
.sql-ace-wrap { position: relative; width: 100%; }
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
