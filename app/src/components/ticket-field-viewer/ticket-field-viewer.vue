<template>
  <!-- 全部字段弹层：按分组展示工单概览接口返回的全部字段，空值默认隐藏可切换 -->
  <!-- 遮罩 @touchmove.stop.prevent 拦截空白区滑动，防止穿透滚动下方详情页（详情页为页面级原生滚动） -->
  <view v-if="visible" class="tfv-mask" @click="$emit('close')" @touchmove.stop.prevent>
    <!-- 内容区 @touchmove.stop 隔离遮罩的 prevent，保证内部 scroll-view 自身可正常滚动 -->
    <view class="tfv-body" @click.stop @touchmove.stop>
      <view class="tfv-head">
        <text class="tfv-title">全部字段</text>
        <view class="tfv-head-actions">
          <text class="tfv-toggle" @click="showEmpty = !showEmpty">{{ showEmpty ? '隐藏空值' : '显示空值' }}</text>
          <text class="tfv-close" @click="$emit('close')">收起</text>
        </view>
      </view>
      <scroll-view class="tfv-scroll" scroll-y>
        <view v-for="group in visibleGroups" :key="group.key" class="tfv-group">
          <text class="tfv-group-title">{{ group.title }}</text>
          <view
            v-for="row in group.rows"
            :key="`${group.key}-${row.key}`"
            class="tfv-row"
            @click="onRowClick(row)"
          >
            <text class="tfv-row-label">{{ row.label }}</text>
            <text
              v-if="row.type === 'longtext'"
              class="tfv-row-value long"
              :class="{ expanded: expandedKeys.includes(row.key) }"
              selectable
            >{{ row.value }}</text>
            <text v-else-if="row.type === 'link'" class="tfv-row-value link" selectable>{{ row.value }}</text>
            <text v-else class="tfv-row-value" selectable>{{ row.value }}</text>
            <text v-if="row.type === 'longtext' && isOverflow(row)" class="tfv-row-action">
              {{ expandedKeys.includes(row.key) ? '收起' : '展开' }}
            </text>
          </view>
        </view>
        <view v-if="!visibleGroups.length" class="tfv-empty">
          <text class="tfv-empty-text">暂无字段数据</text>
        </view>
        <view class="tfv-scroll-padding" />
      </scroll-view>
    </view>
  </view>
</template>

<script>
/**
 * 工单详情「全部字段」查看组件（easycom：components/ticket-field-viewer/ticket-field-viewer.vue）。
 * 职责：
 * - 只读展示工单概览（GET /ticket/{id}/summary）返回的全部业务字段，按「基础/人员/时间/处理结论/根因方案」分组
 * - 数据直接来自父级已持有的 ticket 对象，零额外请求
 * - 空值字段默认隐藏，可通过头部「显示空值」切换查看全量
 * - 长文本（根因/方案）默认 3 行截断，点击行展开/收起；外部链接行点击跳转
 * Props:
 * - visible {boolean} 弹层可见性
 * - ticket {object} 工单概览数据（camelCase 字段）
 * - workflowStatusOptions {Array|null} workflow 动态状态配置（[{label,value,type}]，空时回退默认枚举）
 * Events:
 * - close 点击遮罩/收起
 */
import { TICKET_STATUS_OPTIONS, getTicketStatusLabel } from '../../constants'
import { openExternalUrl } from '../../utils/ticket-link'

/** 长文本字段截断阈值（字符数），超过出现展开/收起 */
const LONG_TEXT_THRESHOLD = 120

export default {
  name: 'TicketFieldViewer',
  props: {
    visible: { type: Boolean, default: false },
    ticket: { type: Object, default: () => ({}) },
    workflowStatusOptions: { type: Array, default: null }
  },
  emits: ['close'],
  data() {
    return {
      showEmpty: false,
      expandedKeys: []
    }
  },
  computed: {
    /**
     * 全量字段分组。
     * 行结构：{ key, label, value(展示文本), type('text'|'link'|'longtext'), raw(原始值，空值判定用) }
     */
    groups() {
      const t = this.ticket || {}
      /** 组内追加行：value 为展示文本，raw 保留原始值用于空值判定 */
      const addRow = (rows, key, label, raw, type = 'text') => {
        rows.push({ key, label, value: this.formatValue(raw), type, raw })
      }
      // —— 基础信息 ——
      const basic = []
      addRow(basic, 'ticketNo', '工单编号', t.ticketNo)
      addRow(basic, 'status', '状态', this.statusLabel(t.status))
      addRow(basic, 'projectName', '所属项目', t.projectName)
      addRow(basic, 'merchantName', '所属商家', t.merchantName)
      addRow(basic, 'moduleName', '所属模块', t.moduleName)
      addRow(basic, 'moduleCode', '模块Code', t.moduleCode)
      addRow(basic, 'categoryName', '问题分类', t.categoryName)
      addRow(basic, 'issueTypeName', '工单类型', t.issueTypeName)
      addRow(basic, 'source', '来源', t.source)
      addRow(basic, 'internalPriority', '内部优先级', t.internalPriority)
      addRow(basic, 'customerPriority', '对方优先级', t.customerPriority)
      addRow(basic, 'severity', '严重程度', t.severity)
      addRow(basic, 'isProblem', '问题性质', this.isProblemLabel(t.isProblem))
      addRow(basic, 'ticketUrl', '外部链接', t.ticketUrl, 'link')
      // —— 相关人员 ——
      const people = []
      addRow(people, 'reporterName', '提单人', t.reporterName)
      addRow(people, 'currentAssigneeName', '当前处理人', t.currentAssigneeName)
      addRow(people, 'firstLineAssigneeName', '1线人员', t.firstLineAssigneeName)
      addRow(people, 'internalOwnerName', '内部负责人', t.internalOwnerName)
      // —— 时间信息 ——
      const times = []
      addRow(times, 'submitTime', '提交时间', this.formatTime(t.submitTime))
      addRow(times, 'startedAt', '开始时间', this.formatTime(t.startedAt))
      addRow(times, 'firstResponseAt', '首次响应', this.formatTime(t.firstResponseAt))
      addRow(times, 'resolvedAt', '解决时间', this.formatTime(t.resolvedAt))
      addRow(times, 'closedAt', '关闭时间', this.formatTime(t.closedAt))
      addRow(times, 'processedAt', '处理完成时间', this.formatTime(t.processedAt))
      addRow(times, 'releasedAt', '发布时间', this.formatTime(t.releasedAt))
      addRow(times, 'verifiedAt', '验证时间', this.formatTime(t.verifiedAt))
      addRow(times, 'totalProcessSeconds', '处理总耗时', this.formatDuration(t.totalProcessSeconds))
      addRow(times, 'createTime', '创建时间', this.formatTime(t.createTime))
      addRow(times, 'updateTime', '更新时间', this.formatTime(t.updateTime))
      addRow(times, 'createBy', '创建人', t.createBy)
      addRow(times, 'updateBy', '更新人', t.updateBy)
      // —— 处理结论 ——
      const conclusion = []
      addRow(conclusion, 'processingConclusionStatus', '处理结论', this.conclusionLabel(t.processingConclusionStatus))
      addRow(conclusion, 'rootCauseType', '根因分类', t.rootCauseType)
      addRow(conclusion, 'solutionType', '解决方式', t.solutionType)
      addRow(conclusion, 'resolutionName', '关闭结果', t.resolutionName || t.resolutionCode)
      addRow(conclusion, 'problemPatternName', '细分问题', t.problemPatternName || t.problemPatternCode)
      addRow(conclusion, 'affectedVersion', '问题发生版本', t.affectedVersion)
      addRow(conclusion, 'plannedFixVersion', '计划修复版本', t.plannedFixVersion)
      addRow(conclusion, 'fixedVersion', '实际修复版本', t.fixedVersion)
      addRow(conclusion, 'releasedVersion', '实际发版版本', t.releasedVersion)
      addRow(conclusion, 'versionKey', '版本标识', t.versionKey)
      addRow(conclusion, 'tags', '标签', this.formatTags(t.tags))
      // —— 根因与方案（长文本） ——
      const longTexts = []
      addRow(longTexts, 'rootCause', '最终根因', t.rootCause, 'longtext')
      addRow(longTexts, 'solution', '最终方案', t.solution, 'longtext')
      return [
        { key: 'basic', title: '基础信息', rows: basic },
        { key: 'people', title: '相关人员', rows: people },
        { key: 'times', title: '时间信息', rows: times },
        { key: 'conclusion', title: '处理结论', rows: conclusion },
        { key: 'longTexts', title: '根因与方案', rows: longTexts }
      ]
    },
    /** 空值过滤后的分组（默认隐藏空值行，组内全空则整组隐藏） */
    visibleGroups() {
      return this.groups
        .map((group) => ({
          ...group,
          rows: group.rows.filter((row) => this.showEmpty || this.isNotEmpty(row.raw))
        }))
        .filter((group) => group.rows.length > 0)
    }
  },
  watch: {
    /** 每次打开重置展开状态（保持默认截断视图） */
    visible(val) {
      if (val) {
        this.expandedKeys = []
      }
    }
  },
  methods: {
    /** 原始值是否非空（空串/null/undefined/空数组 视为空，0 等合法值视为非空） */
    isNotEmpty(raw) {
      if (raw === null || raw === undefined) return false
      if (typeof raw === 'string') return !!raw.trim()
      if (Array.isArray(raw)) return raw.length > 0
      return true
    },
    /** 原始值转展示文本：数组转顿号连接，其余转字符串 */
    formatValue(raw) {
      if (raw === null || raw === undefined) return ''
      if (Array.isArray(raw)) {
        return raw.map((item) => (typeof item === 'string' ? item : JSON.stringify(item))).join('、')
      }
      if (typeof raw === 'object') return JSON.stringify(raw)
      return String(raw)
    },
    /** 状态编码转中文标签：优先 workflow 动态配置，回退默认枚举 */
    statusLabel(value) {
      const dynamic = this.workflowStatusOptions
      if (dynamic) {
        const found = dynamic.find((item) => item.value === value)
        if (found) return found.label
      }
      const fallback = TICKET_STATUS_OPTIONS.find((item) => item.value === value)
      return fallback ? fallback.label : getTicketStatusLabel(value)
    },
    /** 问题性质布尔转文案 */
    isProblemLabel(value) {
      if (value === true) return '真实问题'
      if (value === false) return '非问题'
      return ''
    },
    /** 处理结论编码转文案 */
    conclusionLabel(value) {
      if (value === 'processed') return '已处理'
      if (value === 'unprocessed') return '未处理'
      return value || ''
    },
    /** 标签 JSON 转展示文本 */
    formatTags(raw) {
      if (!raw) return ''
      if (Array.isArray(raw)) {
        return raw.map((item) => (typeof item === 'string' ? item : JSON.stringify(item))).join('、')
      }
      return JSON.stringify(raw)
    },
    /** 时间转 YYYY-MM-DD HH:mm（字段查看场景保留年份） */
    formatTime(value) {
      if (!value) return ''
      const date = new Date(value)
      if (Number.isNaN(date.getTime())) return String(value)
      const pad = (n) => String(n).padStart(2, '0')
      return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
    },
    /** 秒数转人话时长：x天x小时x分钟x秒，空值返回空串 */
    formatDuration(seconds) {
      if (seconds === null || seconds === undefined || seconds === '') return ''
      const total = Number(seconds)
      if (Number.isNaN(total) || total < 0) return String(seconds)
      if (total < 60) return `${total}秒`
      const days = Math.floor(total / 86400)
      const hours = Math.floor((total % 86400) / 3600)
      const minutes = Math.floor((total % 3600) / 60)
      const secs = Math.floor(total % 60)
      const parts = []
      if (days) parts.push(`${days}天`)
      if (hours) parts.push(`${hours}小时`)
      if (minutes) parts.push(`${minutes}分钟`)
      if (secs && !days) parts.push(`${secs}秒`)
      return parts.join('') || `${total}秒`
    },
    /** 长文本是否需要截断（出现展开/收起按钮） */
    isOverflow(row) {
      return String(row.raw || '').length > LONG_TEXT_THRESHOLD
    },
    /** 行点击：长文本切换展开；外链跳转 */
    onRowClick(row) {
      if (row.type === 'longtext' && this.isOverflow(row)) {
        const index = this.expandedKeys.indexOf(row.key)
        if (index >= 0) {
          this.expandedKeys.splice(index, 1)
        } else {
          this.expandedKeys.push(row.key)
        }
        return
      }
      if (row.type === 'link' && row.raw) {
        openExternalUrl(row.raw)
      }
    }
  }
}
</script>

<style scoped>
/* 遮罩与半屏弹层：样式对齐详情页弹层规格 */
.tfv-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.tfv-body {
  width: 100%;
  height: 80vh;
  display: flex;
  flex-direction: column;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.tfv-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20rpx;
}
.tfv-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.tfv-head-actions {
  display: flex;
  align-items: center;
}
.tfv-toggle {
  font-size: 26rpx;
  color: #409eff;
  margin-right: 24rpx;
}
.tfv-close {
  font-size: 26rpx;
  color: #909399;
}
/* 滚动区：必须定高才会内部滚动。裸 flex:1 时 flex 子项的 min-height:auto 会被内容撑开，
   scroll-view 自身不产生滚动、手势穿透到页面级滚动；height:0 + flex:1 让它严格占据剩余空间 */
.tfv-scroll {
  flex: 1;
  height: 0;
}
/* 阻断滚动到顶/底后的链式穿透（overscroll chaining 带动下方页面滚动）：
   只作用于弹层内部滚动器自身，不触碰页面样式，避免 page-meta 页面锁「关不掉」类回归。
   uni-app scroll-view 的实际滚动容器是组件内部 .uni-scroll-view 元素，需 :deep 命中 */
.tfv-scroll :deep(.uni-scroll-view) {
  overscroll-behavior: contain;
}
.tfv-scroll-padding {
  height: 20rpx;
}
.tfv-group {
  margin-bottom: 28rpx;
}
.tfv-group-title {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
  padding: 16rpx 0 8rpx;
  border-bottom: 1rpx solid #ebeef5;
}
.tfv-row {
  display: flex;
  align-items: flex-start;
  padding: 16rpx 0;
  border-bottom: 1rpx solid #f5f7fa;
}
.tfv-row-label {
  width: 190rpx;
  flex-shrink: 0;
  font-size: 26rpx;
  color: #909399;
}
.tfv-row-value {
  flex: 1;
  font-size: 26rpx;
  color: #303133;
  word-break: break-all;
}
/* 长文本默认 3 行截断，expanded 时放开 */
.tfv-row-value.long {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
}
.tfv-row-value.long.expanded {
  display: block;
  -webkit-line-clamp: unset;
  overflow: visible;
}
.tfv-row-value.link {
  color: #409eff;
}
.tfv-row-action {
  flex-shrink: 0;
  margin-left: 12rpx;
  font-size: 24rpx;
  color: #409eff;
}
.tfv-empty {
  padding: 120rpx 0;
  display: flex;
  justify-content: center;
}
.tfv-empty-text {
  font-size: 28rpx;
  color: #909399;
}
</style>
