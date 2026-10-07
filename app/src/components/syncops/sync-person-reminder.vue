<template>
  <view class="panel">
    <!-- 表单：用户ID/邮箱（二选一或都填，全空为全量执行） -->
    <view class="form-item">
      <text class="form-label">用户ID（数字）</text>
      <input
        v-model="userId"
        class="form-input"
        type="number"
        placeholder="按用户ID定位，留空则按邮箱"
        placeholder-class="input-placeholder"
      />
    </view>
    <view class="form-item">
      <text class="form-label">用户邮箱</text>
      <input
        v-model="email"
        class="form-input"
        placeholder="按邮箱定位；两项都留空为全量催办"
        placeholder-class="input-placeholder"
      />
    </view>

    <view class="btn-row">
      <button class="panel-btn" :disabled="previewing" @click="onPreview">
        {{ previewing ? '统计中...' : '统计该用户' }}
      </button>
      <button class="panel-btn primary" :disabled="running" @click="onRun">
        {{ running ? '发送中...' : '发送该用户催办' }}
      </button>
    </view>

    <!-- 预览结果 -->
    <view v-if="previewSkipped" class="result-box warn">
      <text class="result-text">已跳过：{{ previewSkipped }}</text>
    </view>
    <view v-if="previewResult" class="result-box">
      <view class="result-summary">
        <text class="summary-line">数据源：{{ previewResult.dataSource === 'local' ? '本地工单' : '多维表格' }}</text>
        <text class="summary-line">阈值：超时 {{ previewResult.thresholdMinutes }} 分钟 · 总记录 {{ previewResult.totalRecordCount }} 条 · 超时 {{ previewResult.overdueRecordCount }} 条</text>
        <text class="summary-line strong">命中 {{ previewResult.personCount }} 人</text>
      </view>
      <view
        v-for="(person, index) in previewPeople"
        :key="index"
        class="person-box"
      >
        <view class="person-head" @click="togglePerson(index)">
          <view class="person-main">
            <text class="person-name">{{ person.personName || person.nickName || person.email || '未知用户' }}</text>
            <text class="person-meta">{{ person.email || '-' }}</text>
          </view>
          <view class="person-right">
            <text class="person-count">{{ person.overdueCount }} 条超时</text>
            <text class="person-arrow" :class="{ expanded: expandedPerson === index }">▾</text>
          </view>
        </view>
        <view v-if="expandedPerson === index" class="person-rows">
          <view v-for="(row, rowIndex) in person.rows" :key="rowIndex" class="person-row">
            <text class="row-ticket">{{ row.ticketNo }}</text>
            <text class="row-title">{{ row.title || '无标题' }}</text>
            <text class="row-meta">{{ formatTime(row.createdAt) }} · 超时 {{ row.overdueMinutes }} 分钟</text>
          </view>
          <view v-if="!person.rows || person.rows.length === 0" class="person-row">
            <text class="row-meta">该用户暂无超时记录明细</text>
          </view>
        </view>
      </view>
    </view>

    <!-- 执行结果 -->
    <view v-if="runSkipped" class="result-box warn">
      <text class="result-text">已跳过：{{ runSkipped }}</text>
    </view>
    <view v-if="runResult" class="result-box ok">
      <text class="result-text strong">催办执行完成：命中 {{ runResult.personCount }} 人，已发送推送 {{ runResult.sentPushCount }} 次 / 私信 {{ runResult.sentPrivateCount }} 次</text>
      <text v-if="runResult.sendMode" class="result-sub">发送方式：{{ sendModeLabel(runResult.sendMode) }}</text>
      <view v-for="(person, index) in runResult.personResults || []" :key="index" class="run-person-row">
        <text class="run-person-name">{{ person.personName || person.email }}</text>
        <text class="run-person-meta">超时 {{ person.overdueCount }} · 推送 {{ person.pushSuccessCount }} / 私信 {{ person.privateSuccessCount }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 按人催办面板。
 * - 预览：POST /ticket/sync/notify/person/preview，统计指定用户（用户ID/邮箱）名下超时工单，
 *   展示命中人数与每人超时记录明细（可展开），不发消息；配置缺失时展示跳过原因；
 * - 执行：POST /ticket/sync/notify/person/run，按同步配置的催办渠道真实发送；
 *   用户ID/邮箱都留空时为全量执行（弹窗二次确认），skipped 时展示跳过原因。
 * 权限：预览 ticket:sync:config:list；执行 ticket:sync:config:edit。
 */
import { ref } from 'vue'
import { previewPersonReminder, runPersonReminder } from '../../api/syncOps'

/** 表单输入 */
const userId = ref('')
const email = ref('')
/** 预览状态与结果 */
const previewing = ref(false)
const previewResult = ref(null)
const previewSkipped = ref('')
/** 当前展开明细的人（索引） */
const expandedPerson = ref(null)
/** 执行状态与结果 */
const running = ref(false)
const runResult = ref(null)
const runSkipped = ref('')

/** 预览结果的人员列表（无结果时空数组） */
const previewPeople = ref([])

/** 催办发送方式文案映射 */
const SEND_MODE_LABELS = {
  push_config: '推送配置',
  feishu_app: '飞书应用',
  hybrid: '推送+飞书应用'
}

/**
 * 发送方式编码转文案。
 * @param {string} value 发送方式编码
 * @returns {string} 中文文案
 */
function sendModeLabel(value) {
  return SEND_MODE_LABELS[value] || value || '-'
}

/**
 * 格式化时间显示（datetime 字符串截取到分钟）。
 * @param {string} value 时间字符串
 * @returns {string} 可读文本，空值返回 '-'
 */
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 16)
}

/**
 * 表单校验：用户ID/邮箱至少填一个（执行时全空允许，代表全量，但需确认）。
 * @param {boolean} allowEmpty 是否允许全空（执行场景）
 * @returns {string} 校验失败原因，通过返回空串
 */
function validateForm(allowEmpty) {
  const hasUser = !!String(userId.value || '').trim()
  const hasEmail = !!String(email.value || '').trim()
  if (!hasUser && !hasEmail && !allowEmpty) {
    return '请填写用户ID或邮箱（至少一项）'
  }
  return ''
}

/**
 * 组装请求参数（用户ID转数字，空值传 null）。
 * @returns {object} { userId, email }
 */
function buildPayload() {
  const idText = String(userId.value || '').trim()
  return {
    userId: idText ? Number(idText) : null,
    email: String(email.value || '').trim() || null
  }
}

/**
 * 切换某人明细展开。
 * @param {number} index 人员索引
 */
function togglePerson(index) {
  expandedPerson.value = expandedPerson.value === index ? null : index
}

/** 统计该用户（预览，不发送） */
async function onPreview() {
  const invalid = validateForm(false)
  if (invalid) {
    uni.showToast({ title: invalid, icon: 'none' })
    return
  }
  previewing.value = true
  previewResult.value = null
  previewSkipped.value = ''
  previewPeople.value = []
  try {
    const res = await previewPersonReminder(buildPayload())
    const data = res.data || {}
    if (data.skipped) {
      previewSkipped.value = data.skipReason || '配置缺失'
      return
    }
    previewResult.value = data
    previewPeople.value = Array.isArray(data.people) ? data.people : []
  } catch (error) {
    // 请求封装已统一 toast
  } finally {
    previewing.value = false
  }
}

/** 发送该用户催办（执行；全空时为全量执行，二次确认） */
function onRun() {
  const fullRun = !String(userId.value || '').trim() && !String(email.value || '').trim()
  const doRun = () => {
    running.value = true
    runResult.value = null
    runSkipped.value = ''
    runPersonReminder(buildPayload())
      .then((res) => {
        const data = res.data || {}
        if (data.skipped) {
          runSkipped.value = data.skipReason || '配置缺失'
          return
        }
        runResult.value = data
        uni.showToast({ title: `已发送 ${data.sentPeople ?? 0} 人`, icon: 'success' })
      })
      .catch(() => {})
      .finally(() => {
        running.value = false
      })
  }
  if (fullRun) {
    uni.showModal({
      title: '全量催办',
      content: '用户ID和邮箱均未填写，将按配置对所有命中用户执行催办，确定继续吗？',
      success: (res) => {
        if (res.confirm) doRun()
      }
    })
    return
  }
  doRun()
}
</script>

<style scoped>
.panel {
  display: block;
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
.form-input {
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
.btn-row {
  display: flex;
  margin-bottom: 8rpx;
}
.panel-btn {
  flex: 1;
  margin: 0 12rpx 0 0;
  height: 76rpx;
  line-height: 76rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.panel-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.panel-btn[disabled] {
  opacity: 0.6;
}
.panel-btn:last-child {
  margin-right: 0;
}
/* 结果展示 */
.result-box {
  margin-top: 20rpx;
  padding: 20rpx;
  background-color: #f8f9fb;
  border-radius: 12rpx;
}
.result-box.ok {
  background-color: #f0f9eb;
}
.result-box.warn {
  background-color: #fdf6ec;
}
.result-text {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
}
.result-text.strong {
  font-weight: 600;
  color: #303133;
}
.result-sub {
  display: block;
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #909399;
}
.result-summary {
  display: flex;
  flex-direction: column;
}
.summary-line {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.7;
}
.summary-line.strong {
  font-weight: 600;
  color: #303133;
}
/* 人员卡片 */
.person-box {
  margin-top: 16rpx;
  background-color: #ffffff;
  border: 1rpx solid #ebeef5;
  border-radius: 12rpx;
}
.person-head {
  display: flex;
  align-items: center;
  padding: 18rpx 20rpx;
}
.person-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.person-name {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.person-meta {
  margin-top: 4rpx;
  font-size: 24rpx;
  color: #909399;
}
.person-right {
  margin-left: 16rpx;
  display: flex;
  align-items: center;
}
.person-count {
  font-size: 24rpx;
  color: #e6a23c;
}
.person-arrow {
  margin-left: 8rpx;
  font-size: 22rpx;
  color: #909399;
  transition: transform 0.2s;
}
.person-arrow.expanded {
  transform: rotate(180deg);
}
.person-rows {
  padding: 0 20rpx 16rpx;
}
.person-row {
  padding: 12rpx 0;
  border-top: 1rpx solid #f0f2f5;
  display: flex;
  flex-direction: column;
}
.row-ticket {
  font-size: 26rpx;
  color: #409eff;
  font-weight: 500;
}
.row-title {
  margin-top: 4rpx;
  font-size: 26rpx;
  color: #303133;
}
.row-meta {
  margin-top: 4rpx;
  font-size: 24rpx;
  color: #909399;
}
/* 执行结果的人员行 */
.run-person-row {
  display: flex;
  justify-content: space-between;
  margin-top: 12rpx;
}
.run-person-name {
  font-size: 26rpx;
  color: #303133;
}
.run-person-meta {
  font-size: 24rpx;
  color: #909399;
}
</style>
