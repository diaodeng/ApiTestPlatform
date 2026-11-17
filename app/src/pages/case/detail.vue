<template>
  <view class="detail-page">
    <!-- 用例概要（对齐执行结果页 summary-card 交互） -->
    <view class="summary-card">
      <view class="summary-head">
        <text class="summary-name">{{ caseName || `用例${caseId}` }}</text>
      </view>
      <view class="summary-meta">
        <text class="meta-text">步骤 {{ steps.length }} 个</text>
        <text v-if="disabledCount" class="meta-text warn">停用 {{ disabledCount }}</text>
        <text v-if="configInfo.baseUrl" class="meta-text">基础地址 {{ configInfo.baseUrl }}</text>
      </view>
      <!-- 前置用例/配置（include 引用，只读展示） -->
      <view v-if="includeText" class="include-box">
        <text class="include-label">前置引用：</text>
        <text class="include-text" selectable>{{ includeText }}</text>
      </view>
    </view>

    <!-- 用例配置区块（基础地址/公共请求头/公共变量，有值才显示） -->
    <view v-if="hasConfigDetail" class="step-card">
      <view class="card-top" @click="configExpanded = !configExpanded">
        <view class="step-main">
          <text class="step-name">用例配置</text>
          <text class="step-url">基础地址 / 公共请求头 / 公共变量</text>
        </view>
        <view class="step-right">
          <text class="step-arrow" :class="{ expanded: configExpanded }">▾</text>
        </view>
      </view>
      <view v-if="configExpanded" class="step-detail">
        <!-- 配置区内小页签：请求头 / 变量 -->
        <view class="tab-bar">
          <text class="tab-item" :class="{ active: configTab === 'headers' }" @click="configTab = 'headers'">请求头</text>
          <text class="tab-item" :class="{ active: configTab === 'variables' }" @click="configTab = 'variables'">变量</text>
        </view>
        <!-- 公共请求头 -->
        <template v-if="configTab === 'headers'">
          <view v-if="configInfo.headers.length" v-for="(pair, pairIndex) in configInfo.headers" :key="`ch${pairIndex}`" class="kv-line">
            <text class="kv-label" selectable>{{ pair.key }}</text>
            <text class="kv-value" selectable>{{ pair.value }}</text>
          </view>
          <text v-else class="empty-hint">（无用例级公共请求头）</text>
        </template>
        <!-- 公共变量 -->
        <template v-else>
          <view v-if="configInfo.variables.length" v-for="(pair, pairIndex) in configInfo.variables" :key="`cv${pairIndex}`" class="kv-line">
            <text class="kv-label" selectable>{{ pair.key }}</text>
            <text class="kv-value" selectable>{{ pair.value }}</text>
          </view>
          <text v-else class="empty-hint">（无用例级公共变量）</text>
        </template>
      </view>
    </view>

    <!-- 步骤卡片列表（对齐执行结果页：点击展开请求定义；无执行结果区块） -->
    <view v-for="(step, index) in steps" :key="index" class="step-card">
      <view class="card-top" @click="toggleExpand(index)">
        <view class="step-main">
          <text class="step-name">
            <text v-if="!step.enable" class="disabled-mark">[停用]</text>{{ step.name }}
          </text>
          <text class="step-url">{{ step.method ? `${step.method} ` : '' }}{{ step.url || stepTypeLabel(step.stepType) }}</text>
        </view>
        <view class="step-right">
          <text class="step-arrow" :class="{ expanded: isExpanded(index) }">▾</text>
        </view>
      </view>

      <!-- 展开区：请求定义（Query参数 / 请求头 / 请求体JSON / 请求体Data 四个同级页签） -->
      <view v-if="isExpanded(index)" class="step-detail">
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
          <!-- 与执行结果页同款页签：参数/头/请求体JSON/请求体Data 同级拆分 -->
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
          <!-- 请求头（用例定义保存的是步骤级勾选启用的请求头） -->
          <template v-else-if="getReqTab(index) === 'headers'">
            <view v-if="step.request.headers.length" v-for="(pair, pairIndex) in step.request.headers" :key="`h${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
            <text v-else class="empty-hint">（无步骤级请求头）</text>
          </template>
          <!-- 请求体 JSON -->
          <template v-else-if="getReqTab(index) === 'json'">
            <text v-if="step.request.jsonText" class="code-block" selectable>{{ step.request.jsonText }}</text>
            <text v-else class="empty-hint">（无请求体 JSON）</text>
          </template>
          <!-- 请求体 Data -->
          <template v-else>
            <text v-if="step.request.dataText" class="code-block" selectable>{{ step.request.dataText }}</text>
            <text v-else class="empty-hint">（无请求体 Data）</text>
          </template>
        </view>

        <!-- 无请求定义（如 webUI 步骤缺 request 或类型未覆盖） -->
        <view v-if="!step.request" class="section">
          <text class="section-title">该步骤暂无可展示的请求定义</text>
        </view>
      </view>
    </view>

    <!-- 空态 / 加载态 -->
    <view v-if="loading" class="empty-box">
      <text class="empty-text">加载中...</text>
    </view>
    <view v-else-if="steps.length === 0" class="empty-box">
      <text class="empty-text">未获取到用例数据</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 用例详情页（只读渲染，不依赖执行历史）。
 * 数据：GET /hrm/case/{caseId} → data.request.teststeps[]（snake_case，TRequest 形态：
 * params/headers 为 dict2list 列表 [{key,value,type,enable}]）。
 * 渲染规则（交互对齐执行结果页 pages/case/run-detail）：
 * - 概要卡：用例名 + 步骤数 + 停用数 + 基础地址 + 前置引用（include）；
 * - 用例配置卡：基础地址/公共请求头/公共变量（请求头/变量小页签），有值才显示；
 * - 步骤卡片：名称 + 方法/URL（或步骤类型），点击展开请求定义——
 *   Method/URL 常驻 +「Query参数 / 请求头 / 请求体JSON / 请求体Data」四个同级页签；
 * - 不含执行结果（响应/日志/断言），需要看执行结果请走「执行历史」→ 执行结果页。
 * 权限：hrm:case:detail 或 hrm:case:edit（后端接口鉴权兜底）。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getCaseDetail } from '../../api/case'
import { normalizeCaseStep, normalizeCaseConfig } from '../../utils/run-data'
import { getStepTypeLabel } from '../../constants'

const caseId = ref(null)
const caseName = ref('')
const includeText = ref('')
const configInfo = ref({ baseUrl: '', headers: [], variables: [] })
/** 归一化后的步骤列表 */
const steps = ref([])
const loading = ref(false)
/** 当前展开的步骤下标 */
const expandedIndex = ref(null)
/** 用例配置卡展开态 */
const configExpanded = ref(false)
/** 用例配置区当前页签：headers=请求头 variables=变量 */
const configTab = ref('headers')
/**
 * 展开态的显示状态（按步骤下标记录，收起即清理）。
 * reqTab：请求区当前页签（params/headers/json/data 四个同级页签）。
 */
const displayState = ref({})

/** 停用步骤数 */
const disabledCount = computed(() => steps.value.filter((step) => !step.enable).length)

/** 是否有可展示的配置明细（基础地址/请求头/变量任一有值） */
const hasConfigDetail = computed(() =>
  !!(configInfo.value.baseUrl || configInfo.value.headers.length || configInfo.value.variables.length)
)

/**
 * 读取指定步骤的显示状态（缺省兜底：页签默认首项）。
 * @param {number} index 步骤下标
 * @returns {object} 显示状态对象
 */
function getStepState(index) {
  return { reqTab: 'params', ...displayState.value[index] }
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

/** 切换请求区页签 */
function setReqTab(index, tab) {
  patchStepState(index, { reqTab: tab })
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
 * 拉取并归一化用例详情。
 * data.request.teststeps 为 snake_case（与执行历史同构但无 result），
 * params/headers 为列表形态，统一经 utils/run-data.js 归一化后渲染。
 * include 为前置引用（JSON 数组 [{type, id, name}] 或其他形态），转可读文本展示。
 */
async function fetchDetail() {
  if (!caseId.value) return
  loading.value = true
  try {
    const res = await getCaseDetail(caseId.value)
    const data = res.data || {}
    caseName.value = data.caseName || (data.request && data.request.case_name) || ''
    const rawSteps = (data.request && Array.isArray(data.request.teststeps)) ? data.request.teststeps : []
    steps.value = rawSteps.map((step) => normalizeCaseStep(step))
    configInfo.value = normalizeCaseConfig(data.request && data.request.config)
    displayState.value = {}
    includeText.value = formatInclude(data.include)
  } catch (error) {
    steps.value = []
    configInfo.value = { baseUrl: '', headers: [], variables: [] }
    includeText.value = ''
  } finally {
    loading.value = false
  }
}

/**
 * 前置引用格式化为可读文本（"配置名/用例名 · 顿号分隔"）。
 * include 兼容三种形态：JSON 数组 [{type, id, name}]、纯字符串、空值。
 * @param {*} include 原始 include 值
 * @returns {string} 可读文本，无引用返回空串
 */
function formatInclude(include) {
  if (!include) return ''
  let list = include
  if (typeof list === 'string') {
    try {
      list = JSON.parse(list)
    } catch (error) {
      return list
    }
  }
  if (!Array.isArray(list)) return ''
  const names = list
    .map((item) => (item && typeof item === 'object' ? item.name || item.id : String(item)))
    .filter(Boolean)
  return names.join('、')
}

// 页面加载：解析用例 ID
onLoad((options) => {
  if (options && options.caseId) {
    caseId.value = options.caseId
  }
  if (options && options.caseName) {
    caseName.value = decodeURIComponent(options.caseName)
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
/* 概要卡（对齐执行结果页） */
.summary-card {
  margin: 0 24rpx 8rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.summary-head {
  display: flex;
  align-items: flex-start;
}
.summary-name {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  word-break: break-all;
}
.summary-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 12rpx;
}
.meta-text {
  margin-right: 24rpx;
  font-size: 26rpx;
  color: #909399;
}
.meta-text.warn {
  color: #c0c4cc;
}
.include-box {
  margin-top: 12rpx;
  display: flex;
  align-items: flex-start;
}
.include-label {
  flex-shrink: 0;
  font-size: 22rpx;
  color: #909399;
}
.include-text {
  flex: 1;
  min-width: 0;
  font-size: 22rpx;
  color: #606266;
  word-break: break-all;
}
/* 步骤卡片（样式与执行结果页一致） */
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
.disabled-mark {
  color: #c0c4cc;
  font-weight: 400;
  margin-right: 8rpx;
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
.step-arrow {
  font-size: 22rpx;
  color: #909399;
  transition: transform 0.2s;
}
.step-arrow.expanded {
  transform: rotate(180deg);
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
/* 页签（Query参数/请求头/请求体JSON/请求体Data、配置区请求头/变量） */
.tab-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  margin-top: 12rpx;
  margin-bottom: 12rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.tab-item {
  position: relative;
  padding: 12rpx 16rpx;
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
  left: 16rpx;
  right: 16rpx;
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
/* 键值对行（Method/URL/Query/请求头/变量） */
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
/* 请求体 JSON/Data 代码块 */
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
