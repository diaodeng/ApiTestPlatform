<template>
  <view class="applog-page">
    <!-- 统计与操作条 -->
    <view class="toolbar">
      <text class="stats">{{ statsText }}</text>
      <view class="actions">
        <text class="action-link" :class="{ loading: loading }" @click="loadLogs">{{ loading ? '加载中…' : '刷新' }}</text>
        <text class="action-link" @click="copyAll">复制全部</text>
        <text class="action-link" :class="{ loading: uploading }" @click="confirmUpload">{{ uploading ? '上传中…' : '上传到服务端' }}</text>
        <text class="action-link danger" @click="confirmClear">清空</text>
      </view>
    </view>

    <!-- 关键字过滤 -->
    <view class="search-row">
      <input
        v-model="keyword"
        class="search-input"
        placeholder="关键字过滤（如：ERROR、工单编号）"
        placeholder-class="search-placeholder"
        confirm-type="search"
      />
    </view>

    <!-- 日志内容 -->
    <scroll-view class="log-scroll" scroll-y>
      <view v-if="filteredLines.length" class="log-list">
        <view v-for="(item, index) in filteredLines" :key="index" class="log-line" :class="lineClass(item)">
          <text class="log-text" selectable>{{ item }}</text>
        </view>
        <view v-if="truncated" class="log-tip">
          <text>仅显示最近 {{ displayLimit }} 条，可用关键字过滤缩小范围</text>
        </view>
      </view>
      <view v-else class="empty">
        <text>{{ loading ? '加载中…' : (keyword ? '没有匹配的日志' : '暂无日志') }}</text>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
/**
 * 运行日志查看页（个人中心入口）。
 * 展示 App 客户端本地运行日志：接口调用失败、全局 JS 异常、关键事件等；
 * 数据来自 utils/logger.js（App 端读落盘文件，H5 端读内存缓冲）。
 * 功能：关键字过滤、错误行高亮、复制全部、清空日志。
 * 注意：与工单详情里的「查看日志」（服务器端日志文件）无关。
 */
import { ref, computed } from 'vue'
import { onShow, onHide, onPullDownRefresh } from '@dcloudio/uni-app'
import { readLoggerText, clearLogger, getLoggerStats, flushLogger, uploadLoggerText } from '../../utils/logger'
import { copyText } from '../../utils/clipboard'
import { getCurrentUserConfig } from '../../api/userConfig'
import { getServerUrl, getToken } from '../../utils/storage'

/** 日志全文（按行数组） */
const lines = ref([])
/** 加载中标记 */
const loading = ref(false)
/** 关键字过滤词 */
const keyword = ref('')
/** 统计信息（内存条数与文件大小） */
const stats = ref(null)
/** 最多渲染条数：日志可能上千行，全部渲染会卡滚动，超出部分提示用关键字过滤 */
const displayLimit = 500

/** 统计文案：内存条数 + 文件大小 */
const statsText = computed(() => {
  if (!stats.value) return ''
  const sizeText = stats.value.fileBytes >= 1024
    ? `${(stats.value.fileBytes / 1024).toFixed(1)}KB`
    : `${stats.value.fileBytes}B`
  return `内存 ${stats.value.memoryCount} 条 · 文件 ${sizeText}`
})

/**
 * 过滤后的日志行（关键字不区分大小写）。
 */
const filteredLines = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  let result = kw ? lines.value.filter((line) => line.toLowerCase().includes(kw)) : lines.value
  // 超出渲染上限时保留最近的行（最新的日志在最下面，排查时最关心）
  if (result.length > displayLimit) {
    result = result.slice(result.length - displayLimit)
  }
  return result
})

/** 是否触发了渲染上限截断（用过滤后的完整结果判断） */
const truncated = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const total = kw ? lines.value.filter((line) => line.toLowerCase().includes(kw)).length : lines.value.length
  return total > displayLimit
})

/**
 * 按行内容决定样式类：错误红色、警告橙色，便于扫一眼定位异常。
 * @param {string} line 日志行
 * @returns {string} 样式类名
 */
function lineClass(line) {
  if (line.includes('[ERROR]')) return 'line-error'
  if (line.includes('[WARN]')) return 'line-warn'
  return ''
}

/**
 * 加载日志（刷新时先 flush 一次保证最新内容落盘/入内存）。
 */
async function loadLogs() {
  if (loading.value) return
  loading.value = true
  try {
    const text = await readLoggerText()
    lines.value = text ? text.split('\n').filter((line) => line.trim()) : []
    stats.value = await getLoggerStats()
  } catch (e) {
    uni.showToast({ title: e.message || '读取日志失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/** 页面显示时刷新（从其他页面返回也保持最新） */
onShow(() => {
  loadLogs()
})

/** 下拉刷新 */
onPullDownRefresh(async () => {
  try {
    await loadLogs()
  } finally {
    uni.stopPullDownRefresh()
  }
})

/** 复制全部日志（按当前过滤结果），便于粘贴到聊天求助 */
function copyAll() {
  const text = filteredLines.value.join('\n')
  if (!text) {
    uni.showToast({ title: '暂无日志可复制', icon: 'none' })
    return
  }
  copyText(text)
}

/** 上传中标记（防重复点击） */
const uploading = ref(false)
/** 日志上传授权配置（与个人中心开关同一份云端配置） */
const CONFIG_TYPE_LOG_PERM = 'app'
const CONFIG_KEY_LOG_PERM = 'log_upload_enabled'

/**
 * 上传日志到服务端：先校验授权开关（云端 app/log_upload_enabled），确认后上传全文。
 * 服务端按登录用户落盘，管理员在 Web「App日志」页面查看。
 */
function confirmUpload() {
  // 校验授权：开关未开启时阻断并提示先去个人中心开启
  getCurrentUserConfig(CONFIG_TYPE_LOG_PERM, CONFIG_KEY_LOG_PERM)
    .then((res) => {
      const value = res && res.data ? res.data.configValue : null
      if (!(value && value.enabled)) {
        uni.showToast({ title: '请先在个人中心开启「允许服务端查看运行日志」', icon: 'none' })
        return
      }
      uni.showModal({
        title: '上传运行日志',
        content: '将把本机全部运行日志上传到服务端供管理员查看（不含请求体与 token），确定继续吗？',
        success: async (modalRes) => {
          if (!modalRes.confirm) return
          await doUpload()
        }
      })
    })
    .catch((e) => {
      uni.showToast({ title: e.message || '校验授权失败', icon: 'none' })
    })
}

/**
 * 执行上传：读全文后 POST /app/log/upload。
 */
async function doUpload() {
  if (uploading.value) return
  uploading.value = true
  try {
    const result = await uploadLoggerText(getServerUrl(), getToken(), '')
    uni.showToast({ title: `已上传（${(result.size / 1024).toFixed(1)}KB）`, icon: 'none' })
  } catch (e) {
    uni.showToast({ title: e.message || '上传失败', icon: 'none' })
  } finally {
    uploading.value = false
  }
}

/**
 * 清空日志：二次确认后删除文件与内存缓冲。
 */
function confirmClear() {
  uni.showModal({
    title: '清空运行日志',
    content: '将删除本机记录的全部运行日志，确定继续吗？',
    success: async (res) => {
      if (!res.confirm) return
      try {
        await clearLogger()
        lines.value = []
        stats.value = await getLoggerStats()
        uni.showToast({ title: '已清空', icon: 'none' })
      } catch (e) {
        uni.showToast({ title: e.message || '清空失败', icon: 'none' })
      }
    }
  })
}

// 离开页面前强制落盘一次（页面级 onHide 兜底，App 级 onHide 已在 App.vue 处理）
onHide(() => {
  flushLogger()
})
</script>

<style scoped>
.applog-page {
  height: 100vh;
  display: flex;
  flex-direction: column;
  background-color: #f5f6fa;
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 20rpx 24rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #f0f2f5;
}
.stats {
  font-size: 24rpx;
  color: #909399;
}
.actions {
  display: flex;
  align-items: center;
}
.action-link {
  margin-left: 28rpx;
  font-size: 26rpx;
  color: #409eff;
}
.action-link.loading {
  color: #a0cfff;
}
.action-link.danger {
  color: #f56c6c;
}
.search-row {
  padding: 16rpx 24rpx;
  background-color: #ffffff;
}
.search-input {
  height: 68rpx;
  padding: 0 24rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 26rpx;
}
.search-placeholder {
  color: #c0c4cc;
}
.log-scroll {
  flex: 1;
  min-height: 0;
}
.log-list {
  padding: 16rpx;
}
.log-line {
  padding: 10rpx 16rpx;
  margin-bottom: 8rpx;
  background-color: #ffffff;
  border-radius: 8rpx;
}
.log-text {
  font-size: 22rpx;
  line-height: 1.6;
  color: #606266;
  word-break: break-all;
}
.line-error .log-text {
  color: #f56c6c;
}
.line-warn .log-text {
  color: #e6a23c;
}
.log-tip {
  padding: 16rpx;
  text-align: center;
}
.log-tip text {
  font-size: 22rpx;
  color: #c0c4cc;
}
.empty {
  padding: 120rpx 0;
  text-align: center;
}
.empty text {
  font-size: 26rpx;
  color: #909399;
}
</style>
