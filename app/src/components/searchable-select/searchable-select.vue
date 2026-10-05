<template>
  <!-- 收起态：展示当前选中项 label（无匹配时展示原始值，保留手输 allow-create 语义） -->
  <view class="ss-wrap">
    <view
      class="ss-trigger"
      :class="[triggerClass, { 'ss-trigger-open': visible, 'ss-trigger-disabled': disabled }]"
      @click="toggleVisible"
    >
      <text v-if="displayLabel" class="ss-trigger-text">{{ displayLabel }}</text>
      <text v-else class="ss-trigger-placeholder">{{ placeholder }}</text>
      <text class="ss-trigger-arrow" :class="{ 'ss-trigger-arrow-open': visible }">▾</text>
    </view>

    <!-- 展开态：底部弹层（搜索框 + 选项列表），点击遮罩收起。
         键盘避让由宿主页面的 softinputMode=adjustResize 原生完成（键盘弹出时视口整体缩小，
         fixed 面板自然落在键盘上方），组件自身不做任何位移，两种键盘时序下行为一致 -->
    <view v-if="visible" class="ss-mask" @click="close">
      <view class="ss-panel" @click.stop>
        <view class="ss-panel-header">
          <text class="ss-panel-title">{{ panelTitle }}</text>
          <text class="ss-panel-close" @click="close">收起</text>
        </view>
        <input
          v-model="keyword"
          class="ss-search"
          :placeholder="searchPlaceholder"
          placeholder-class="ss-search-placeholder"
          :focus="focusSearch"
        />
        <view class="ss-options">
          <view
            v-for="item in filteredOptions"
            :key="item.value"
            class="ss-option"
            :class="{ 'ss-option-selected': String(item.value) === String(modelValue).trim() }"
            @click="onSelect(item)"
          >
            <text>{{ item.label }}</text>
          </view>
          <!-- 过滤无结果：allow-create 时提供"使用 xxx"按钮承接手输语义 -->
          <view v-if="!filteredOptions.length" class="ss-empty">
            <text class="ss-empty-text">{{ emptyText }}</text>
            <view v-if="allowCreate && trimmedKeyword" class="ss-create-btn" @click="onCreate">
              <text>使用「{{ trimmedKeyword }}」</text>
            </view>
          </view>
        </view>
      </view>
    </view>
  </view>
</template>

<script>
/**
 * 通用可搜索下拉选择组件（App 端，对齐 web el-select filterable + allow-create 交互）：
 * - 收起态展示选中项 label（内部维护 value→label 映射，options/回填异步就绪后自动刷新）；
 * - 点击展开底部弹层，顶部搜索框输入即过滤（无独立过滤输入框）；
 * - allow-create 开启时，选项无匹配可手输任意值（"使用 xxx"）；
 * - 统一按字符串比较 value，兼容 BIGINT 主键不做 Number 转换的项目规则。
 * Props:
 * - modelValue {string}  当前选中值（v-model）
 * - options {Array<{value: string, label: string}>} 选项列表
 * - placeholder {string} 收起态占位文案
 * - panelTitle {string} 弹层标题
 * - searchPlaceholder {string} 搜索框占位文案
 * - allowCreate {boolean} 是否允许手输选项外的值（默认 true，对齐 web allow-create）
 * - disabled {boolean} 是否禁用（如门店在未选商家时禁用）
 * - triggerClass {string} 收起态描边扩展类（如门店命中 matched/unmatched 状态描边）
 * - emptyText {string} 选项为空时的提示文案
 * - maxCount {number} 列表最大渲染条数（默认 50，防止全量渲染卡顿）
 * Events:
 * - update:modelValue 选中/手输值变化
 * - change(value) 值变化（含手输创建）
 */
export default {
  name: 'SearchableSelect',
  props: {
    modelValue: { type: [String, Number], default: '' },
    options: { type: Array, default: () => [] },
    placeholder: { type: String, default: '请选择' },
    panelTitle: { type: String, default: '请选择' },
    searchPlaceholder: { type: String, default: '输入关键字过滤' },
    allowCreate: { type: Boolean, default: true },
    disabled: { type: Boolean, default: false },
    triggerClass: { type: String, default: '' },
    emptyText: { type: String, default: '无匹配选项' },
    maxCount: { type: Number, default: 50 }
  },
  emits: ['update:modelValue', 'change'],
  data() {
    return {
      visible: false,
      keyword: '',
      focusSearch: false
    }
  },
  computed: {
    /** 规范化为字符串的选项列表（统一比较空间） */
    normalizedOptions() {
      return (this.options || []).map((item) => ({
        value: String(item.value == null ? '' : item.value).trim(),
        label: String(item.label == null ? '' : item.label).trim() || String(item.value ?? '')
      }))
    },
    trimmedKeyword() {
      return String(this.keyword || '').trim()
    },
    /** 按关键字过滤（label/value 双空间包含匹配，大小写不敏感），最多渲染 maxCount 条 */
    filteredOptions() {
      const kw = this.trimmedKeyword.toLowerCase()
      let rows = this.normalizedOptions
      if (kw) {
        rows = rows.filter(
          (item) =>
            item.label.toLowerCase().includes(kw) || item.value.toLowerCase().includes(kw)
        )
      }
      return rows.slice(0, this.maxCount)
    },
    /** 收起态回显：命中选项展示 label，未命中（手输值/选项未加载完）展示原始值 */
    displayLabel() {
      const value = String(this.modelValue == null ? '' : this.modelValue).trim()
      if (!value) return ''
      const hit = this.normalizedOptions.find((item) => item.value === value)
      return hit ? hit.label : value
    }
  },
  methods: {
    /** 点击收起态展开弹层（禁用时忽略）；每次展开清空上次关键字并聚焦搜索框（键盘避让由页面级 mask padding 完成） */
    toggleVisible() {
      if (this.disabled) return
      this.visible = true
      this.keyword = ''
      this.focusSearch = false
      this.$nextTick(() => {
        this.focusSearch = true
      })
    },
    close() {
      this.visible = false
      this.keyword = ''
    },
    /** 选中选项：回填 value 并收起 */
    onSelect(item) {
      this.emitValue(item.value)
      this.close()
    },
    /** 手输创建：把关键字作为值提交（allow-create 语义） */
    onCreate() {
      this.emitValue(this.trimmedKeyword)
      this.close()
    },
    emitValue(value) {
      this.$emit('update:modelValue', value)
      this.$emit('change', value)
    }
  }
}
</script>

<style scoped>
/* 收起态触发框：样式对齐 detail.vue 的 popup-input 视觉规格 */
.ss-wrap {
  width: 100%;
}
.ss-trigger {
  display: flex;
  align-items: center;
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border: 2rpx solid transparent;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.ss-trigger-open {
  border-color: #409eff;
}
.ss-trigger-disabled {
  opacity: 0.6;
}
.ss-trigger-text {
  flex: 1;
  color: #303133;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ss-trigger-placeholder {
  flex: 1;
  color: #c0c4cc;
}
.ss-trigger-arrow {
  margin-left: 12rpx;
  color: #909399;
  font-size: 24rpx;
  transition: transform 0.2s;
}
.ss-trigger-arrow-open {
  transform: rotate(180deg);
}
/* 展开态弹层 */
.ss-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 1200;
}
.ss-panel {
  width: 100%;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
}
.ss-panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20rpx;
}
.ss-panel-title {
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
}
.ss-panel-close {
  font-size: 26rpx;
  color: #409eff;
}
.ss-search {
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
  margin-bottom: 16rpx;
}
.ss-search-placeholder {
  color: #c0c4cc;
}
/* 选项列表：固定最大高度内滚动（view + overflow，App 端 WebView 渲染稳定） */
.ss-options {
  max-height: 640rpx;
  overflow-y: auto;
}
.ss-option {
  padding: 20rpx 16rpx;
  font-size: 26rpx;
  color: #606266;
  border-bottom: 1rpx solid #f5f7fa;
}
.ss-option-selected {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.ss-empty {
  padding: 32rpx 16rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.ss-empty-text {
  font-size: 26rpx;
  color: #909399;
  margin-bottom: 16rpx;
}
.ss-create-btn {
  padding: 14rpx 32rpx;
  background-color: #ecf5ff;
  color: #409eff;
  border-radius: 12rpx;
  font-size: 26rpx;
}
</style>
