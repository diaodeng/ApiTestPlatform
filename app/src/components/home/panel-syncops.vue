<template>
  <view class="syncops-page">
    <!-- 页面说明 -->
    <view class="page-tip">
      <text class="tip-text">工单同步链路的手动操作入口（与 web 端「工单同步配置-操作」页签同源）。点击卡片展开对应操作；执行类操作需要「工单同步配置编辑」权限。</text>
    </view>

    <!-- 按人催办 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('person')">
        <view class="op-title-box">
          <text class="op-title">按人催办</text>
          <text class="op-desc">统计/提醒指定用户名下超时未处理的工单</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('person') }">▾</text>
      </view>
      <view v-show="isOpen('person')" class="op-body">
        <sync-person-reminder :active="isOpen('person')" />
      </view>
    </view>

    <!-- 汇总统计通知 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('summary')">
        <view class="op-title-box">
          <text class="op-title">汇总统计通知</text>
          <text class="op-desc">按时间范围手动触发工单汇总统计并推送</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('summary') }">▾</text>
      </view>
      <view v-show="isOpen('summary')" class="op-body">
        <sync-summary-report :active="isOpen('summary')" />
      </view>
    </view>

    <!-- 自定义统计执行 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('customStats')">
        <view class="op-title-box">
          <text class="op-title">自定义统计</text>
          <text class="op-desc">手动执行统计方案，可选是否同时发送通知</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('customStats') }">▾</text>
      </view>
      <view v-show="isOpen('customStats')" class="op-body">
        <sync-custom-statistics :active="isOpen('customStats')" />
      </view>
    </view>

    <!-- 手动发群消息 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('groupPush')">
        <view class="op-title-box">
          <text class="op-title">手动发群消息</text>
          <text class="op-desc">按工单号把工单信息推送到配置的飞书群</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('groupPush') }">▾</text>
      </view>
      <view v-show="isOpen('groupPush')" class="op-body">
        <sync-group-push :active="isOpen('groupPush')" />
      </view>
    </view>

    <!-- 补跑同步自动化 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('manualAutomation')">
        <view class="op-title-box">
          <text class="op-title">补跑同步自动化</text>
          <text class="op-desc">按工单号重放多维表格拉取或本地快照自动化</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('manualAutomation') }">▾</text>
      </view>
      <view v-show="isOpen('manualAutomation')" class="op-body">
        <sync-manual-automation :active="isOpen('manualAutomation')" />
      </view>
    </view>

    <!-- 自动分类管理 -->
    <view class="op-card">
      <view class="op-head" @click="toggle('autoCategory')">
        <view class="op-title-box">
          <text class="op-title">自动分类管理</text>
          <text class="op-desc">未归类工单统计与批量重归类</text>
        </view>
        <text class="op-arrow" :class="{ expanded: isOpen('autoCategory') }">▾</text>
      </view>
      <view v-show="isOpen('autoCategory')" class="op-body">
        <sync-auto-category :active="isOpen('autoCategory')" />
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 工单同步手动操作面板（宿主页 pages/index/index 的模块面板之一；
 * web 端同步配置页「操作」页签的移动端版）。
 * 结构：
 * - 六张可折叠操作卡片，每张卡片对应一个独立面板组件（components/syncops/ 下 sync-* 前缀，
 *   经 pages.json 自定义 easycom 规则自动注册）；
 * - 面板内容 v-show 保持挂载（收起不丢表单与结果状态），通过 active 属性通知面板
 *   首次展开时才拉取下拉数据源（同步配置、AI 提示词选项等），避免进页就发请求。
 * 权限：读/预览类 ticket:sync:config:list；执行类 ticket:sync:config:edit；
 * 无权限时由后端 403 统一提示。
 * 生命周期约定：纯静态卡片结构，无数据初始化诉求，宿主懒加载渲染即可（无 init 方法）。
 */
import { ref } from 'vue'

/** 当前展开的卡片 key 集合（默认全部收起） */
const expandedKeys = ref({})

/**
 * 切换卡片展开/收起。
 * @param {string} key 卡片标识
 */
function toggle(key) {
  expandedKeys.value[key] = !expandedKeys.value[key]
}

/**
 * 判断卡片是否展开。
 * @param {string} key 卡片标识
 * @returns {boolean} 是否展开
 */
function isOpen(key) {
  return !!expandedKeys.value[key]
}
</script>

<style scoped>
.syncops-page {
  /* 面板高度由宿主内容区约束；内容超出走页面级滚动（宿主页滚动容器） */
  min-height: 100%;
  background-color: #f5f6fa;
  padding: 20rpx 24rpx 60rpx;
  box-sizing: border-box;
}
.page-tip {
  margin-bottom: 20rpx;
  padding: 16rpx 20rpx;
  background-color: #ecf5ff;
  border-radius: 12rpx;
}
.tip-text {
  font-size: 24rpx;
  color: #606266;
  line-height: 1.6;
}
.op-card {
  margin-bottom: 20rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
}
.op-head {
  display: flex;
  align-items: center;
  padding: 26rpx 24rpx;
}
.op-title-box {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.op-title {
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
}
.op-desc {
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #909399;
}
.op-arrow {
  margin-left: 16rpx;
  font-size: 26rpx;
  color: #909399;
  transition: transform 0.2s;
}
.op-arrow.expanded {
  transform: rotate(180deg);
}
.op-body {
  padding: 8rpx 24rpx 28rpx;
  border-top: 1rpx solid #f0f2f5;
}
</style>
