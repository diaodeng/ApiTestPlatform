<template>
  <div class="editor-layout">
    <ScriptSelector
      :blocks="blockList"
      :active="activeKey"
      :dirty-map="dirtyMap"
      @switch="switchBlock"
    />

    <div class="editor-container">
      <BaseAceCore ref="coreRef" />
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, nextTick, onMounted, computed } from 'vue'
import * as ace from 'ace-builds'
import { useI18n } from 'vue-i18n'
import BaseAceCore from './BaseAceCore.vue'
import ScriptSelector from './ScriptSelector.vue'

import 'ace-builds/src-noconflict/mode-python'
import 'ace-builds/src-noconflict/mode-json'
import 'ace-builds/src-noconflict/mode-javascript'

const { t } = useI18n()

/* =========================
   基础配置
========================= */

const AUTO_SAVE_DELAY = 1000 // 1秒防抖

// label 为展示文案走 i18n；key/mode/readonly 为逻辑值保持不变
const blockList = computed(() => ([
  { key: 'preScript', label: t('hrmWidgets.scriptBlocks.preScript'), mode: 'python', readonly: false },
  { key: 'requestBody', label: t('hrmWidgets.scriptBlocks.requestBody'), mode: 'json', readonly: false },
  { key: 'postScript', label: t('hrmWidgets.scriptBlocks.postScript'), mode: 'python', readonly: false },
  { key: 'responseView', label: t('hrmWidgets.scriptBlocks.responseView'), mode: 'json', readonly: true },
]))

/* =========================
   状态管理
========================= */

const coreRef = ref(null)
let editor = null

const activeKey = ref(null)
const sessionMap = reactive({})
const sessionMeta = reactive({}) // { key: { dirty, timer } }
const dirtyMap = reactive({}) // 用于UI显示

/* =========================
   Session 创建
========================= */

function createSession(block, initialValue = '') {
  const session = ace.createEditSession(initialValue, `ace/mode/${block.mode}`)
  session.setUseWrapMode(true)

  sessionMap[block.key] = session

  sessionMeta[block.key] = {
    dirty: false,
    timer: null,
  }

  dirtyMap[block.key] = false

  // 监听变更
  session.on('change', () => {
    markDirty(block.key)
    scheduleAutoSave(block.key)
  })
}

/* =========================
   Dirty 标记
========================= */

function markDirty(key) {
  sessionMeta[key].dirty = true
  dirtyMap[key] = true
}

function clearDirty(key) {
  sessionMeta[key].dirty = false
  dirtyMap[key] = false
}

/* =========================
   自动保存
========================= */

function scheduleAutoSave(key) {
  const meta = sessionMeta[key]
  if (meta.timer) {
    clearTimeout(meta.timer)
  }

  meta.timer = setTimeout(() => {
    saveBlock(key)
  }, AUTO_SAVE_DELAY)
}

/* =========================
   JSON 自动格式化
========================= */

function formatJSONIfNeeded(key) {
  const block = blockList.value.find(b => b.key === key)
  if (!block || block.mode !== 'json') return

  const session = sessionMap[key]
  const value = session.getValue()

  try {
    const parsed = JSON.parse(value)
    const formatted = JSON.stringify(parsed, null, 2)

    if (formatted !== value) {
      const cursor = editor.getCursorPosition()
      session.setValue(formatted)
      editor.moveCursorToPosition(cursor)
    }
  } catch (e) {
    // JSON 非法，不格式化
    console.warn('JSON 格式错误，未自动格式化')
  }
}

/* =========================
   保存逻辑
========================= */

function save() {
  saveBlock(activeKey.value);
}

function saveBlock(key) {
  const meta = sessionMeta[key]
  if (!meta.dirty) return

  formatJSONIfNeeded(key)

  const value = sessionMap[key].getValue()

  // 这里替换为你的API调用
  console.log('自动保存:', key, value)

  clearDirty(key)
}

function saveAll() {
  for (const key in sessionMap) {
    saveBlock(key)
  }
}

/* =========================
   切换脚本块
========================= */

function switchBlock(key) {
  activeKey.value = key

  const block = blockList.value.find(b => b.key === key)

  if (!sessionMap[key]) {
    createSession(block)
  }

  editor.setSession(sessionMap[key])
  editor.setReadOnly(block.readonly)
}

/* =========================
   对外接口
========================= */

function getAllValues() {
  const result = {}
  for (const key in sessionMap) {
    result[key] = sessionMap[key].getValue()
  }
  return result
}

function setBlockValue(key, value) {
  const block = blockList.value.find(b => b.key === key)

  if (!sessionMap[key]) {
    createSession(block, value)
  } else {
    sessionMap[key].setValue(value)
  }

  clearDirty(key)
}

function setValue(value) {
  setBlockValue(activeKey.value, value)
}

defineExpose({
  getAllValues,
  saveAll,
  switchBlock,
  setBlockValue,
  save,
  setValue,
})

/* =========================
   初始化
========================= */

onMounted(async () => {
  await nextTick()
  editor = coreRef.value.getEditor()
  switchBlock(blockList.value[0].key)
})
</script>

<style scoped>
.editor-layout {
  display: flex;
  height: 100%;
}

.editor-container {
  flex: 1;
}
</style>