<template>
  <view class="detail-page">
    <!-- 用例概要 -->
    <view class="summary-card">
      <view class="summary-head">
        <text class="summary-name">{{ caseName || `明细${detailId}` }}</text>
        <button
          v-if="hasDebugPermi"
          class="debug-btn"
          :disabled="debugSubmitting"
          @click="openDebugDialog"
        >{{ debugSubmitting ? '调试中...' : '调试' }}</button>
      </view>
      <view class="summary-meta">
        <text class="meta-text">步骤 {{ steps.length }} 个</text>
        <text class="meta-text fail" v-if="failedCount">失败 {{ failedCount }}</text>
        <text class="meta-text" v-else>全部通过</text>
      </view>
      <view v-if="debuggedAt" class="debug-tip">
        <text class="debug-tip-text">已于 {{ debuggedAt }} 调试并回填最新结果（不影响本次执行历史）</text>
      </view>
    </view>

    <!-- 调试弹层：环境选择（调试为同步返回，结果直接回填本页步骤卡片） -->
    <view v-if="debugDialogVisible" class="popup-mask" @click="closeDebugDialog">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">调试：{{ caseName || `明细${detailId}` }}</text>
          <text class="picker-clear" @click="closeDebugDialog">取消</text>
        </view>
        <view class="form-item">
          <text class="form-label">调试环境（必填）</text>
          <picker mode="selector" :range="envLabels" @change="onDebugEnvChange">
            <view class="form-picker">
              <text :class="{ placeholder: !debugEnvName }">{{ debugEnvName || '选择调试环境' }}</text>
            </view>
          </picker>
          <text v-if="envLoading" class="form-hint">环境加载中...</text>
          <text v-else-if="envOptions.length === 0" class="form-hint">暂无可用环境（需要 hrm:env:list 权限），无法调试</text>
        </view>
        <view class="tip-box">
          <text class="tip-text">调试为同步执行并立即返回结果，结果仅回填到当前页面展示，不会生成报告或运行记录。</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="closeDebugDialog">取消</button>
          <button class="popup-btn primary" :disabled="debugSubmitting || envOptions.length === 0" @click="onDebugSubmit">
            {{ debugSubmitting ? '调试中...' : '开始调试' }}
          </button>
        </view>
      </view>
    </view>

    <!-- 步骤卡片列表 -->
    <view v-for="(step, index) in steps" :key="index" class="step-card">
      <view class="card-top" @click="toggleExpand(index)">
        <view class="step-main">
          <text class="step-name">{{ step.name }}</text>
          <text class="step-url">{{ step.method ? `${step.method} ` : '' }}{{ step.url || stepTypeLabel(step.stepType) }}</text>
        </view>
        <view class="step-right">
          <text v-if="step.duration != null" class="step-duration">{{ step.duration }}s</text>
          <view class="status-tag" :class="`tag-${statusColor(step.status)}`">
            <text>{{ statusLabel(step.status) }}</text>
          </view>
          <text class="step-arrow" :class="{ expanded: isExpanded(index) }">▾</text>
        </view>
      </view>

      <!-- 展开区：断言/异常 → 请求 → 响应 → 日志 -->
      <view v-if="isExpanded(index)" class="step-detail">
        <!-- 断言失败与异常（最关键信息，置顶） -->
        <view v-if="step.errors.length" class="section">
          <view class="section-title-box">
            <text class="section-title">断言 / 异常</text>
          </view>
          <view v-for="(err, errIndex) in step.errors" :key="errIndex" class="error-item">
            <view class="error-head">
              <text class="error-type" :class="{ 'error-type-exception': err.errorType === 'exception' }">
                {{ err.errorType === 'exception' ? '执行异常' : '断言失败' }}
              </text>
              <text v-if="err.assertName || err.checkKey" class="error-name">{{ err.assertName || err.checkKey }}</text>
            </view>
            <view v-if="err.errorType !== 'exception'" class="error-compare">
              <text class="compare-line">期望：{{ err.expected }}</text>
              <text class="compare-line actual">实际：{{ err.actual }}</text>
            </view>
            <text v-if="err.message" class="error-message" selectable>{{ err.message }}</text>
          </view>
        </view>

        <!-- 请求（执行历史保存的是变量渲染后的实际请求；Query/头/体分 Tab 展示，按钮独立于响应区） -->
        <view v-if="step.request" class="section">
          <text class="section-title">请求</text>
          <view class="kv-line">
            <text class="kv-label">Method</text>
            <text class="kv-value" selectable>{{ step.request.method || '-' }}</text>
          </view>
          <view class="kv-line">
            <text class="kv-label">URL</text>
            <text class="kv-value" selectable>{{ step.request.url || '-' }}</text>
          </view>
          <!-- 参数/头/请求体JSON/请求体Data 分页签（请求体按内容形态拆为两个同级页签） -->
          <view class="tab-bar">
            <text class="tab-item" :class="{ active: getReqTab(index) === 'params' }" @click="setReqTab(index, 'params')">Query参数</text>
            <text class="tab-item" :class="{ active: getReqTab(index) === 'headers' }" @click="setReqTab(index, 'headers')">请求头</text>
            <text class="tab-item" :class="{ active: getReqTab(index) === 'json' }" @click="setReqTab(index, 'json')">请求体JSON</text>
            <text class="tab-item" :class="{ active: getReqTab(index) === 'data' }" @click="setReqTab(index, 'data')">请求体Data</text>
          </view>
          <!-- Query 参数 -->
          <template v-if="getReqTab(index) === 'params'">
            <view v-if="step.request.params.length" v-for="(pair, pairIndex) in step.request.params" :key="`p${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
            <text v-else class="empty-hint">（无 Query 参数）</text>
          </template>
          <!-- 请求头 -->
          <template v-else-if="getReqTab(index) === 'headers'">
            <view v-if="step.request.headers.length" v-for="(pair, pairIndex) in step.request.headers" :key="`h${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
            <text v-else class="empty-hint">（无请求头；仅步骤级启用的请求头会随执行历史保存，环境/用例配置级请求头不在此展示）</text>
          </template>
          <!-- 请求体 JSON：格式化与换行按钮独立于响应区 -->
          <template v-else-if="getReqTab(index) === 'json'">
            <template v-if="step.request.jsonText">
              <view class="toolbar-row">
                <view class="head-toggles">
                  <text class="format-toggle" @click="toggleReqFormat(index)">格式化：{{ isReqFormatted(index) ? '开' : '关' }}</text>
                  <text class="format-toggle" @click="toggleReqWrap(index)">换行：{{ isReqWrapped(index) ? '开' : '关' }}</text>
                </view>
              </view>
              <text class="code-block" :class="{ 'code-block-nowrap': !isReqWrapped(index) }" selectable>{{ requestJsonDisplayText(index, step.request.jsonText) }}</text>
            </template>
            <text v-else class="empty-hint">（无请求体 JSON）</text>
          </template>
          <!-- 请求体 Data：form/text 等数据 -->
          <template v-else>
            <template v-if="step.request.dataText">
              <view class="toolbar-row">
                <text class="format-toggle" @click="toggleReqWrap(index)">换行：{{ isReqWrapped(index) ? '开' : '关' }}</text>
              </view>
              <text class="code-block" :class="{ 'code-block-nowrap': !isReqWrapped(index) }" selectable>{{ step.request.dataText }}</text>
            </template>
            <text v-else class="empty-hint">（无请求体 Data）</text>
          </template>
        </view>

        <!-- 响应：响应体/响应头分 Tab，格式化与换行按钮独立于请求区 -->
        <view v-if="step.response" class="section">
          <text class="section-title">响应{{ step.response.statusCode ? `（${step.response.statusCode}）` : '' }}</text>
          <view class="tab-bar">
            <text class="tab-item" :class="{ active: getRespTab(index) === 'body' }" @click="setRespTab(index, 'body')">响应体</text>
            <text class="tab-item" :class="{ active: getRespTab(index) === 'headers' }" @click="setRespTab(index, 'headers')">响应头</text>
          </view>
          <!-- 响应体 -->
          <template v-if="getRespTab(index) === 'body'">
            <view class="toolbar-row">
              <view class="head-toggles">
                <text v-if="responseIsJson(step.response)" class="format-toggle" @click="toggleRespFormat(index)">格式化：{{ isRespFormatted(index) ? '开' : '关' }}</text>
                <text class="format-toggle" @click="toggleRespWrap(index)">换行：{{ isRespWrapped(index) ? '开' : '关' }}</text>
              </view>
            </view>
            <text class="code-block" :class="{ 'code-block-nowrap': !isRespWrapped(index) }" selectable>{{ responseDisplayText(index, step.response) }}</text>
          </template>
          <!-- 响应头 -->
          <template v-else>
            <view v-if="step.response.headers.length" v-for="(pair, pairIndex) in step.response.headers" :key="`rh${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
            <text v-else class="empty-hint">（无响应头）</text>
          </template>
        </view>

        <!-- 日志：显示全部日志（请求前 → 响应后 → 异常按发生顺序拼接），换行按钮独立 -->
        <view v-if="step.logs && step.logs.full" class="section">
          <view class="toolbar-row">
            <text class="section-title">日志</text>
            <text class="format-toggle" @click="toggleLogWrap(index)">换行：{{ isLogWrapped(index) ? '开' : '关' }}</text>
          </view>
          <text class="code-block" :class="{ 'code-block-nowrap': !isLogWrapped(index) }" selectable>{{ step.logs.full }}</text>
        </view>

        <!-- 无任何明细 -->
        <view v-if="!step.errors.length && !step.request && !step.response && !(step.logs && step.logs.full)" class="section">
          <text class="section-title">该步骤无执行明细（未执行或无响应数据）</text>
        </view>
      </view>
    </view>

    <!-- 空态 / 加载态 -->
    <view v-if="loading" class="empty-box">
      <text class="empty-text">加载中...</text>
    </view>
    <view v-else-if="steps.length === 0" class="empty-box">
      <text class="empty-text">未获取到步骤数据</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 执行结果详情页（只读渲染）。
 * 数据：GET /hrm/runner/runHistory/{detailId} → data.request.teststeps[]（snake_case）。
 * 渲染规则（对齐 web 端 debug_result.vue）：
 * - 步骤卡片：名称 + 方法/URL（或步骤类型）+ 状态标签 + 耗时，点击展开；
 * - 展开区：断言/异常（error_events，置顶）→ 请求（渲染后的 method/url/query/头/体，
 *   请求体按内容形态拆为「请求体JSON」「请求体Data」两个同级页签）→ 响应
 *   （body||text，gzip+base64 串自动解压，JSON 可格式化）→ 日志（全量日志：
 *   请求前+响应后+异常按发生顺序拼接展示）；响应/日志支持"换行"切换，关闭换行时内容
 *   单行显示可左右滑动查看；全部文本可长按选择复制。
 * - 调试（对齐 web 端执行详情弹窗的调试按钮）：选环境后 POST /hrm/runner/debug 同步执行，
 *   返回按 step_id 键控的各步骤结果，直接回填本页步骤卡片展示；不落报告/运行记录。
 * 权限：hrm:history:detail；调试按钮需要 hrm:case:debug 或 hrm:api:debug（后端接口鉴权兜底）。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getRunHistoryDetail, debugCaseRun, listEnvAll } from '../../api/case'
import { normalizeStep, prettyJsonText } from '../../utils/run-data'
import { CASE_RUN_STATUS_OPTIONS, getCaseRunStatusColor, getCaseRunStatusLabel, getStepTypeLabel } from '../../constants'
import { hasPermi } from '../../utils/permission'

const detailId = ref(null)
const caseName = ref('')
/** 归一化后的步骤列表 */
const steps = ref([])
const loading = ref(false)
/** 当前展开的步骤下标 */
const expandedIndex = ref(null)
/**
 * 展开态的显示状态（按步骤下标记录，收起即清理）：
 * reqTab/respTab：请求/响应区当前页签；格式化与换行按区域独立：reqFormat/reqWrap/respFormat/respWrap/logWrap。
 * 缺省值统一在 getStepState 中兜底：页签默认首项、格式化开、换行开。
 */
const displayState = ref({})

/** ===== 调试功能状态 ===== */
/** 调试按钮权限：与后端 /hrm/runner/debug 鉴权（hrm:case:debug、hrm:api:debug）保持一致 */
const hasDebugPermi = hasPermi('hrm:case:debug') || hasPermi('hrm:api:debug')
/** 调试弹层显隐与环境选项（首次打开加载，与 case-run-dialog 同款交互） */
const debugDialogVisible = ref(false)
const envOptions = ref([])
const envLoading = ref(false)
const envLoaded = ref(false)
const debugEnvId = ref(null)
/** 调试提交中标记（防重复点击） */
const debugSubmitting = ref(false)
/** 最近一次调试成功的时间文案（空=本次会话未调试过） */
const debuggedAt = ref('')
/**
 * 调试取数保留的原始用例数据（runHistory 详情响应 data 的子集）：
 * { caseId, caseName, projectId, moduleId, request }，与后端 CaseModelForApi 结构一致，
 * 调试时整体作为 caseData 下发（后端 CaseInfoHandle.from_page 接受该 dict）。
 */
const rawCaseData = ref(null)

/** 失败步骤数（status 非 1 且有执行结果的步骤） */
const failedCount = computed(() =>
  steps.value.filter((step) => step.status != null && Number(step.status) !== 1).length
)

/**
 * 读取指定步骤的显示状态（含缺省兜底：格式化开、换行开）。
 * @param {number} index 步骤下标
 * @returns {object} 显示状态对象
 */
function getStepState(index) {
  return { reqTab: 'params', respTab: 'body', reqFormat: true, reqWrap: true, respFormat: true, respWrap: true, logWrap: true, ...displayState.value[index] }
}

/**
 * 更新指定步骤的显示状态（浅合并保留其余字段）。
 * @param {number} index 步骤下标
 * @param {object} patch 变更的字段
 */
function patchStepState(index, patch) {
  displayState.value = { ...displayState.value, [index]: { ...getStepState(index), ...patch } }
}

/** 请求区当前页签：params=Query参数 headers=请求头 json=请求体JSON data=请求体Data */
function getReqTab(index) {
  return getStepState(index).reqTab
}

/** 响应区当前页签：body=响应体 headers=响应头 */
function getRespTab(index) {
  return getStepState(index).respTab
}

/** 切换请求区页签 */
function setReqTab(index, tab) {
  patchStepState(index, { reqTab: tab })
}

/** 切换响应区页签 */
function setRespTab(index, tab) {
  patchStepState(index, { respTab: tab })
}

/** 请求体格式化开关（独立于响应） */
function isReqFormatted(index) {
  return getStepState(index).reqFormat
}

/** 请求体换行开关（独立于响应与日志） */
function isReqWrapped(index) {
  return getStepState(index).reqWrap
}

/** 响应格式化开关（独立于请求） */
function isRespFormatted(index) {
  return getStepState(index).respFormat
}

/** 响应换行开关（独立于请求与日志） */
function isRespWrapped(index) {
  return getStepState(index).respWrap
}

/** 日志换行开关（独立） */
function isLogWrapped(index) {
  return getStepState(index).logWrap
}

/** 切换请求体格式化 */
function toggleReqFormat(index) {
  patchStepState(index, { reqFormat: !isReqFormatted(index) })
}

/** 切换请求体换行 */
function toggleReqWrap(index) {
  patchStepState(index, { reqWrap: !isReqWrapped(index) })
}

/** 切换响应格式化 */
function toggleRespFormat(index) {
  patchStepState(index, { respFormat: !isRespFormatted(index) })
}

/** 切换响应换行 */
function toggleRespWrap(index) {
  patchStepState(index, { respWrap: !isRespWrapped(index) })
}

/** 切换日志换行 */
function toggleLogWrap(index) {
  patchStepState(index, { logWrap: !isLogWrapped(index) })
}

/**
 * 响应体原始文本（body 优先，其次 text）。
 * @param {object} response 归一化响应
 * @returns {string} 原始文本
 */
function responseRawText(response) {
  return response.body || response.text || '（空响应）'
}

/** 响应体是否为可格式化的 JSON（按 content-type 或内容首字符判断） */
function responseIsJson(response) {
  const contentType = String(response.contentType || '').toLowerCase()
  if (contentType.includes('json')) return true
  return /^\s*[{[]/.test(String(response.body || response.text || ''))
}

/**
 * 响应展示文本：格式化开关打开且内容为 JSON 时输出美化文本，否则原样。
 * @param {number} index 步骤下标
 * @param {object} response 归一化响应
 * @returns {string} 展示文本
 */
function responseDisplayText(index, response) {
  const raw = responseRawText(response)
  if (!isRespFormatted(index)) return raw
  return prettyJsonText(raw)
}

/**
 * 请求体 JSON 展示文本：格式化开=两空格缩进（归一化时已格式化），关=紧凑单行原文。
 * @param {number} index 步骤下标
 * @param {string} jsonText 归一化后的 JSON 文本（默认已格式化）
 * @returns {string} 展示文本
 */
function requestJsonDisplayText(index, jsonText) {
  if (isReqFormatted(index)) return jsonText
  try {
    return JSON.stringify(JSON.parse(jsonText))
  } catch (error) {
    return jsonText
  }
}

/** 状态标签文案（模板用） */
function statusLabel(value) {
  return getCaseRunStatusLabel(value, CASE_RUN_STATUS_OPTIONS)
}

/** 状态标签配色（模板用） */
function statusColor(value) {
  return getCaseRunStatusColor(value, CASE_RUN_STATUS_OPTIONS)
}

/** 步骤类型中文标签（模板用） */
function stepTypeLabel(value) {
  return getStepTypeLabel(value)
}

/** 当前行是否展开 */
function isExpanded(index) {
  return expandedIndex.value === index
}

/**
 * 切换步骤展开/收起。
 * @param {number} index 步骤下标
 */
function toggleExpand(index) {
  expandedIndex.value = isExpanded(index) ? null : index
}

/**
 * 拉取并归一化执行结果。
 * data.request.teststeps 为 snake_case，request 为变量渲染后的实际请求，
 * response/logs 可能是 gzip+base64 压缩串，统一经 utils/run-data.js 归一化后渲染。
 * 同时保留原始响应顶层字段（caseId/caseName/projectId/moduleId/request）供调试下发。
 */
async function fetchDetail() {
  if (!detailId.value) return
  loading.value = true
  try {
    const res = await getRunHistoryDetail(detailId.value)
    const data = res.data || {}
    caseName.value = data.caseName || (data.request && data.request.case_name) || ''
    const rawSteps = (data.request && Array.isArray(data.request.teststeps)) ? data.request.teststeps : []
    steps.value = rawSteps.map((step) => normalizeStep(step))
    displayState.value = {}
    // 保留调试所需的原始用例数据（与后端 CaseModelForApi 同构：projectId/caseId/moduleId/request）
    if (data.request) {
      rawCaseData.value = {
        projectId: data.projectId,
        caseId: data.caseId,
        moduleId: data.moduleId,
        request: data.request
      }
    } else {
      rawCaseData.value = null
    }
  } catch (error) {
    steps.value = []
    rawCaseData.value = null
  } finally {
    loading.value = false
  }
}

/** ===== 调试逻辑 ===== */

/** 环境 picker 的文案数组 */
const envLabels = computed(() => envOptions.value.map((item) => item.envName || item.envId))

/** 当前选中环境的展示名 */
const debugEnvName = computed(() => {
  const found = envOptions.value.find((item) => item.envId === debugEnvId.value)
  return found ? found.envName || found.envId : ''
})

/**
 * 打开调试弹层（首次打开时加载环境下拉，失败静默：按钮会因无环境禁用并提示）。
 */
function openDebugDialog() {
  if (!rawCaseData.value) {
    uni.showToast({ title: '未获取到用例数据，无法调试', icon: 'none' })
    return
  }
  debugDialogVisible.value = true
  if (!envLoaded.value && !envLoading.value) {
    loadEnvs()
  }
}

/** 关闭调试弹层 */
function closeDebugDialog() {
  if (debugSubmitting.value) return
  debugDialogVisible.value = false
}

/**
 * 拉取环境下拉（GET /hrm/env/all，与执行弹窗同接口）。
 */
async function loadEnvs() {
  envLoading.value = true
  try {
    const res = await listEnvAll()
    envOptions.value = Array.isArray(res.data) ? res.data : []
    envLoaded.value = true
  } catch (error) {
    envOptions.value = []
    envLoaded.value = true
  } finally {
    envLoading.value = false
  }
}

/**
 * 环境 picker 选择回调。
 * @param {object} event picker change 事件
 */
function onDebugEnvChange(event) {
  const index = Number(event.detail.value)
  const option = envOptions.value[index]
  debugEnvId.value = option ? option.envId : null
}

/**
 * 提交调试：POST /hrm/runner/debug（同步返回），
 * 载荷与 Web 端 DebugComponent 同构：{ caseData, env, runType: 32=用例调试, forwardConfig }。
 * forwardConfig 固定 { forward: true }（与 Web 端默认一致），客户机/转发规则一期不选走服务端默认。
 * 成功后按 step_id 把各步骤调试结果回填到本页步骤卡片重新渲染。
 */
function onDebugSubmit() {
  if (!debugEnvId.value) {
    uni.showToast({ title: '请选择调试环境', icon: 'none' })
    return
  }
  debugSubmitting.value = true
  debugCaseRun({
    caseData: rawCaseData.value,
    env: debugEnvId.value,
    runType: 32,
    forwardConfig: { forward: true }
  })
    .then((res) => {
      mergeDebugResult(res && res.data)
      debuggedAt.value = formatNow()
      debugDialogVisible.value = false
      uni.showToast({ title: '调试完成，结果已回填', icon: 'success' })
    })
    .catch(() => {})
    .finally(() => {
      debugSubmitting.value = false
    })
}

/**
 * 把调试结果按 step_id 回填到步骤列表：
 * 1. 调试响应 data 形如 { [step_id]: 步骤结果 }，与 runHistory 的 teststeps[].result 同构
 *    （response/logs 可能是 gzip+base64 压缩串）；
 * 2. 保留原始 teststeps（rawCaseData.request.teststeps），逐步骤把 result 替换为调试结果后重新归一化；
 * 3. 找不到匹配 step_id 的结果键跳过并记录 console.warn（对齐 Web 端 debugToRun 空值保护）。
 * @param {object} stepResultMap 按 step_id 键控的调试结果
 */
function mergeDebugResult(stepResultMap) {
  if (!stepResultMap || typeof stepResultMap !== 'object') {
    uni.showToast({ title: '调试返回数据为空', icon: 'none' })
    return
  }
  const rawSteps = (rawCaseData.value && rawCaseData.value.request && Array.isArray(rawCaseData.value.request.teststeps))
    ? rawCaseData.value.request.teststeps
    : []
  if (!rawSteps.length) {
    uni.showToast({ title: '原始步骤数据缺失，无法回填', icon: 'none' })
    return
  }
  const missingStepIds = []
  for (const stepResultKey of Object.keys(stepResultMap)) {
    const rawStep = rawSteps.find((item) => item && (item.step_id === stepResultKey || item.stepId === stepResultKey))
    if (rawStep) {
      rawStep.result = stepResultMap[stepResultKey]
    } else {
      missingStepIds.push(stepResultKey)
    }
  }
  if (missingStepIds.length) {
    console.warn('[run-detail] 调试结果存在无法匹配步骤的step_id，已跳过回填：', missingStepIds)
  }
  // 重新归一化渲染（保留展开态与显示状态）
  steps.value = rawSteps.map((step) => normalizeStep(step))
}

/**
 * 当前时间的简短文案（HH:mm:ss，用于"已于 xx 调试"提示）。
 * @returns {string} 时间文案
 */
function formatNow() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`
}

// 页面加载：解析明细 ID
onLoad((options) => {
  if (options && options.detailId) {
    detailId.value = options.detailId
  }
  if (options && options.runName) {
    caseName.value = decodeURIComponent(options.runName)
  }
  fetchDetail()
})
</script>

<style scoped>
.detail-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding: 20rpx 0 40rpx;
}
/* 概要卡 */
.summary-card {
  margin: 0 24rpx 8rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.summary-name {
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  word-break: break-all;
}
.summary-head {
  display: flex;
  align-items: flex-start;
}
.summary-head .summary-name {
  flex: 1;
  min-width: 0;
}
.debug-btn {
  flex-shrink: 0;
  margin: 0 0 0 16rpx;
  padding: 0 28rpx;
  height: 56rpx;
  line-height: 56rpx;
  font-size: 24rpx;
  border-radius: 10rpx;
  background-color: #e6a23c;
  color: #ffffff;
}
.debug-btn[disabled] {
  opacity: 0.6;
}
.debug-tip {
  margin-top: 12rpx;
}
.debug-tip-text {
  font-size: 22rpx;
  color: #e6a23c;
}
/* 调试弹层（对齐 case-run-dialog 惯例：自绘 popup-mask + picker-body） */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.picker-body {
  width: 100%;
  max-height: 80vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24rpx;
}
.picker-title {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.picker-clear {
  margin-left: 16rpx;
  font-size: 26rpx;
  color: #909399;
}
.form-item {
  margin-bottom: 20rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.form-picker {
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 28rpx;
  color: #303133;
  display: flex;
  align-items: center;
}
.form-picker .placeholder {
  color: #c0c4cc;
}
.form-hint {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #909399;
}
.tip-box {
  margin-bottom: 8rpx;
  padding: 14rpx 18rpx;
  background-color: #fdf6ec;
  border-radius: 10rpx;
}
.tip-text {
  font-size: 22rpx;
  color: #606266;
  line-height: 1.5;
}
.popup-actions {
  display: flex;
  margin-top: 16rpx;
}
.popup-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 80rpx;
  line-height: 80rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.popup-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.popup-btn[disabled] {
  opacity: 0.6;
}
.summary-meta {
  display: flex;
  align-items: center;
  margin-top: 12rpx;
}
.meta-text {
  margin-right: 24rpx;
  font-size: 26rpx;
  color: #909399;
}
.meta-text.fail {
  color: #f56c6c;
}
/* 步骤卡片 */
.step-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  align-items: center;
}
.step-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.step-name {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
  word-break: break-all;
}
.step-url {
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
}
.step-right {
  margin-left: 16rpx;
  flex-shrink: 0;
  display: flex;
  align-items: center;
}
.step-duration {
  margin-right: 12rpx;
  font-size: 22rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
}
.step-arrow {
  margin-left: 10rpx;
  font-size: 22rpx;
  color: #909399;
  transition: transform 0.2s;
}
.step-arrow.expanded {
  transform: rotate(180deg);
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.tag-running {
  background-color: #ecf5ff;
  color: #409eff;
}
/* 展开明细 */
.step-detail {
  margin-top: 18rpx;
  padding-top: 18rpx;
  border-top: 1rpx solid #f0f2f5;
}
.section {
  margin-bottom: 20rpx;
}
.section:last-child {
  margin-bottom: 0;
}
.section-title {
  display: block;
  margin-bottom: 10rpx;
  font-size: 24rpx;
  font-weight: 600;
  color: #606266;
}
/* 工具行：标题/空 + 右侧独立切换按钮 */
.toolbar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10rpx;
}
.toolbar-row .section-title,
.toolbar-row .kv-subtitle {
  margin-bottom: 0;
}
.head-toggles {
  display: flex;
  align-items: center;
}
/* 请求/响应区内的小页签（Query参数/请求头/请求体、响应体/响应头） */
.tab-bar {
  display: flex;
  align-items: center;
  margin-top: 12rpx;
  margin-bottom: 12rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.tab-item {
  position: relative;
  padding: 12rpx 20rpx;
  font-size: 24rpx;
  color: #909399;
}
.tab-item.active {
  color: #409eff;
  font-weight: 600;
}
.tab-item.active::after {
  content: '';
  position: absolute;
  left: 20rpx;
  right: 20rpx;
  bottom: 0;
  height: 4rpx;
  border-radius: 4rpx;
  background-color: #409eff;
}
/* Tab 内空态提示 */
.empty-hint {
  display: block;
  padding: 16rpx;
  background-color: #fafafa;
  border-radius: 8rpx;
  font-size: 22rpx;
  color: #c0c4cc;
}
/* 格式化/换行切换按钮 */
.format-toggle {
  flex-shrink: 0;
  margin-left: 16rpx;
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  background-color: #ecf5ff;
  color: #409eff;
  font-size: 22rpx;
}
/* 键值对行（Method/URL/Query/请求头） */
.kv-line {
  display: flex;
  align-items: flex-start;
  padding: 8rpx 16rpx;
  background-color: #f8f9fb;
  border-radius: 8rpx;
  margin-bottom: 8rpx;
}
.kv-label {
  flex-shrink: 0;
  max-width: 40%;
  margin-right: 16rpx;
  font-family: monospace;
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
}
.kv-value {
  flex: 1;
  min-width: 0;
  font-family: monospace;
  font-size: 22rpx;
  color: #606266;
  word-break: break-all;
}
.kv-subtitle {
  display: block;
  margin: 12rpx 0 8rpx;
  font-size: 22rpx;
  font-weight: 600;
  color: #909399;
}
/* 断言/异常条目 */
.error-item {
  margin-bottom: 14rpx;
  padding: 16rpx;
  background-color: #fef0f0;
  border-radius: 10rpx;
}
.error-head {
  display: flex;
  align-items: center;
}
.error-type {
  flex-shrink: 0;
  padding: 2rpx 12rpx;
  border-radius: 6rpx;
  background-color: #f56c6c;
  color: #ffffff;
  font-size: 20rpx;
}
.error-type-exception {
  background-color: #e6a23c;
}
.error-name {
  margin-left: 12rpx;
  font-size: 24rpx;
  color: #303133;
  font-weight: 600;
  word-break: break-all;
}
.error-compare {
  margin-top: 10rpx;
  display: flex;
  flex-direction: column;
}
.compare-line {
  font-size: 24rpx;
  color: #606266;
  word-break: break-all;
}
.compare-line.actual {
  color: #f56c6c;
}
.error-message {
  display: block;
  margin-top: 10rpx;
  font-size: 22rpx;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 300rpx;
  overflow-y: auto;
}
/* 响应/日志/请求体代码块 */
.code-block {
  display: block;
  padding: 16rpx;
  background-color: #f8f9fb;
  border-radius: 10rpx;
  font-family: monospace;
  font-size: 22rpx;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 480rpx;
  overflow-y: auto;
}
/* 关闭自动换行：单行横向滚动，左右滑动查看长数据 */
.code-block-nowrap {
  white-space: pre;
  word-break: normal;
  overflow-x: auto;
  overflow-y: auto;
}
.empty-box {
  padding: 120rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
</style>
