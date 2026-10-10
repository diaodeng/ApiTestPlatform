<template>
  <view v-if="visible" class="popup-mask" @click="close">
    <view class="picker-body" @click.stop>
      <view class="picker-head">
        <text class="picker-title">执行{{ target.runType === 4 ? '套件' : '用例' }}：{{ target.name }}</text>
        <text class="picker-clear" @click="close">取消</text>
      </view>

      <!-- 环境（必填）：API 用例执行以此为 base_url -->
      <view class="form-item">
        <text class="form-label">执行环境（必填）</text>
        <picker mode="selector" :range="envLabels" @change="onEnvChange">
          <view class="form-picker">
            <text :class="{ placeholder: !selectedEnvName }">{{ selectedEnvName || '选择执行环境' }}</text>
          </view>
        </picker>
        <text v-if="envLoading" class="form-hint">环境加载中...</text>
        <text v-else-if="envOptions.length === 0" class="form-hint">暂无可用环境（需要 hrm:env:list 权限），无法执行</text>
      </view>

      <!-- 报告名称（可选） -->
      <view class="form-item">
        <text class="form-label">报告名称（可选，留空按执行时间命名）</text>
        <input
          v-model="reportName"
          class="form-input"
          placeholder="便于在报告列表识别本次执行"
          placeholder-class="input-placeholder"
        />
      </view>

      <!-- 执行次数 / 并发数 -->
      <view class="form-row">
        <view class="form-item half">
          <text class="form-label">执行次数</text>
          <input v-model="repeatNum" class="form-input" type="number" placeholder="1" />
        </view>
        <view class="form-item half">
          <text class="form-label">并发数</text>
          <input v-model="concurrent" class="form-input" type="number" placeholder="1" />
        </view>
      </view>

      <view class="tip-box">
        <text class="tip-text">移动端固定以异步方式提交：提交成功后立即返回，结果在「报告」Tab 查看（执行中状态每 3 秒自动刷新）。</text>
      </view>

      <view class="popup-actions">
        <button class="popup-btn" @click="close">取消</button>
        <button class="popup-btn primary" :disabled="submitting || envOptions.length === 0" @click="onSubmit">
          {{ submitting ? '提交中...' : '提交执行' }}
        </button>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 用例/套件执行弹窗（一期裁剪版）。
 * - 数据源：环境 GET /hrm/env/all（首次打开加载，isSelf 优先已由后端排序）；
 * - 提交：POST /hrm/runner/test，固定 isAsync=true（移动端不做同步等待），
 *   logLevel 固定 20（INFO，web 端默认值）；转发/推送/顺序执行等高级参数不搬（web 端完成）；
 * - 提交成功 emit('submitted')，由父页面切到报告 Tab（本次报告需在报告列表中识别）。
 * 权限：hrm:case:run；环境下拉需要 hrm:env:list。
 */
import { ref, computed, watch } from 'vue'
import { listEnvAll, submitCaseRun } from '../../api/case'

const props = defineProps({
  /** 弹窗是否可见 */
  visible: { type: Boolean, default: false },
  /** 执行目标：{ runType: 1用例|4套件, ids: [id], name: 展示名 } */
  target: { type: Object, default: () => ({ runType: 1, ids: [], name: '' }) }
})

const emit = defineEmits(['update:visible', 'submitted'])

/** 环境选项与加载状态 */
const envOptions = ref([])
const envLoading = ref(false)
const envLoaded = ref(false)
const envId = ref(null)

/** 表单字段 */
const reportName = ref('')
const repeatNum = ref('1')
const concurrent = ref('1')
const submitting = ref(false)

/** 环境 picker 的文案数组 */
const envLabels = computed(() => envOptions.value.map((item) => item.envName || item.envId))

/** 当前选中环境展示名 */
const selectedEnvName = computed(() => {
  const found = envOptions.value.find((item) => item.envId === envId.value)
  return found ? found.envName || found.envId : ''
})

// 首次打开时加载环境选项
watch(
  () => props.visible,
  (val) => {
    if (val && !envLoaded.value && !envLoading.value) {
      loadEnvs()
    }
  },
  { immediate: true }
)

/** 拉取环境下拉（失败静默，按钮会因无环境禁用并提示） */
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
 * 环境下拉选择回调。
 * @param {object} event picker change 事件
 */
function onEnvChange(event) {
  const index = Number(event.detail.value)
  const option = envOptions.value[index]
  envId.value = option ? option.envId : null
}

/** 关闭弹窗 */
function close() {
  emit('update:visible', false)
}

/** 提交执行（异步模式，成功后通知父页面） */
function onSubmit() {
  if (!envId.value) {
    uni.showToast({ title: '请选择执行环境', icon: 'none' })
    return
  }
  const repeat = Math.max(Number(repeatNum.value) || 1, 1)
  const concurrentCount = Math.max(Number(concurrent.value) || 1, 1)
  submitting.value = true
  submitCaseRun({
    ids: props.target.ids,
    runType: props.target.runType,
    env: envId.value,
    reportName: String(reportName.value || '').trim() || undefined,
    repeatNum: repeat,
    concurrent: concurrentCount,
    logLevel: 20,
    isAsync: true
  })
    .then((res) => {
      uni.showToast({ title: '已提交执行', icon: 'success' })
      emit('submitted')
      close()
    })
    .catch(() => {})
    .finally(() => {
      submitting.value = false
    })
}
</script>

<style scoped>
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
.form-item.half {
  flex: 1;
  min-width: 0;
}
.form-row {
  display: flex;
  gap: 20rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.form-input {
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 28rpx;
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
.input-placeholder {
  color: #c0c4cc;
}
.tip-box {
  margin-bottom: 8rpx;
  padding: 14rpx 18rpx;
  background-color: #ecf5ff;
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
</style>
