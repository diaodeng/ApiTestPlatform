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
  fontSize: 14,
  tabSize: 2,
  wrap: false,
  // SQL 模式无独立 worker，关闭避免控制台 worker 加载报错（关键字高亮不依赖 worker）
  useWorker: false,
}

/* 编辑器就绪：绑定 Ctrl+Enter（Mac 为 Command+Enter）触发执行，与原 textarea 快捷键行为一致。 */
function onInit(editor) {
  editor.commands.addCommand({
    name: 'unidataExecuteQuery',
    bindKey: { win: 'Ctrl-Enter', mac: 'Command-Enter' },
    exec: () => emit('execute'),
  })
}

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
  position: absolute;
  top: 4px;
  left: 8px;
  color: var(--el-text-color-placeholder);
  font-size: 13px;
  pointer-events: none;
  white-space: pre-wrap;
}
</style>
