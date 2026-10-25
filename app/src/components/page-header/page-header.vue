<template>
  <!-- 顶部导航头：左侧菜单按钮（下拉展开菜单列表）+ 标题 + 右侧头像（进个人中心） -->
  <view class="page-header">
    <view class="header-left">
      <view class="icon-btn" @click="toggleMenu">
        <view class="menu-icon">
          <view class="menu-line" />
          <view class="menu-line" />
          <view class="menu-line" />
        </view>
      </view>

      <!-- 下拉菜单列表：菜单按钮正下方浮层；展开时全屏透明遮罩用于点击任意区域收起 -->
      <view v-if="menuVisible" class="menu-mask" @click="menuVisible = false" />
      <view v-if="menuVisible" class="menu-pop">
        <view
          v-for="item in menuItems"
          :key="item.key"
          class="menu-pop-item"
          @click="onMenuClick(item)"
        >
          <text>{{ item.label }}</text>
        </view>
      </view>
    </view>

    <text class="header-title">{{ title }}</text>

    <view class="header-right">
      <view class="avatar-btn" @click="onAvatarClick">
        <!-- 有头像 URL 时显示图片（加载失败回退首字符），否则显示用户名首字符 -->
        <image
          v-if="userAvatar && !avatarLoadFailed"
          class="avatar-img"
          :src="userAvatar"
          mode="aspectFill"
          @error="avatarLoadFailed = true"
        />
        <text v-else class="avatar-char">{{ avatarChar }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 页面顶部导航头（自绘，替代系统导航栏）。
 * 组成与行为：
 * - 左侧菜单按钮（三横线图标）：点击展开/收起下拉菜单列表，
 *   菜单项由 menuItems 配置（label + key），点击菜单项 emit menu-select(key)；
 * - 中间标题：title 属性传入；
 * - 右侧头像：优先显示用户头像图片（userAvatar，加载失败自动回退），
 *   否则显示用户名首字符（userName），未登录显示 ?；
 *   点击 emit avatar-click，由页面决定跳转个人中心。
 * 用户信息由宿主通过 props 传入（宿主在 onShow/切换服务时刷新）：
 * 组件自身读 storage 做成 computed 是非响应式的，登录/切服后不会重算，
 * 会一直显示首挂载时的值（历史问号问题的根因）。
 * 菜单展开时生成全屏透明遮罩，点击页面任意区域即可收起（不阻断下层点击）。
 */
import { ref, computed, watch } from 'vue'

const props = defineProps({
  /** 中间标题文案 */
  title: { type: String, default: '' },
  /** 菜单项配置：[{ key, label }] */
  menuItems: { type: Array, default: () => [] },
  /** 当前登录用户名（未登录传空串，头像显示 ?） */
  userName: { type: String, default: '' },
  /** 用户头像图片完整 URL（空串表示无头像，显示首字符兜底） */
  userAvatar: { type: String, default: '' }
})

const emit = defineEmits(['menu-select', 'avatar-click'])

/** 菜单是否展开 */
const menuVisible = ref(false)

/** 头像图片是否加载失败（失败回退首字符；URL 变化时重置重试） */
const avatarLoadFailed = ref(false)

watch(
  () => props.userAvatar,
  () => {
    avatarLoadFailed.value = false
  }
)

/** 头像字符：取用户名首字符（未登录显示 ?） */
const avatarChar = computed(() => {
  const name = String(props.userName || '')
  return name ? name.charAt(0).toUpperCase() : '?'
})

/** 切换菜单展开/收起 */
function toggleMenu() {
  menuVisible.value = !menuVisible.value
}

/**
 * 菜单项点击：收起菜单并上报选中的 key。
 * @param {object} item { key, label }
 */
function onMenuClick(item) {
  menuVisible.value = false
  emit('menu-select', item.key)
}

/** 头像点击：收起菜单并上报 */
function onAvatarClick() {
  menuVisible.value = false
  emit('avatar-click')
}
</script>

<style scoped>
.page-header {
  position: relative;
  display: flex;
  align-items: center;
  height: 88rpx;
  /* 顶部让出系统状态栏（custom 导航时内容顶到屏幕最上沿） */
  padding-top: var(--status-bar-height, 0px);
  box-sizing: content-box;
  background-color: #409eff;
  z-index: 100;
}
.header-left {
  position: relative;
  width: 72rpx;
  height: 88rpx;
  display: flex;
  align-items: center;
}
/* 菜单按钮：三横线图标 */
.icon-btn {
  width: 72rpx;
  height: 64rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.menu-icon {
  display: flex;
  flex-direction: column;
  justify-content: center;
  width: 40rpx;
}
.menu-line {
  height: 4rpx;
  border-radius: 2rpx;
  background-color: #ffffff;
  margin: 6rpx 0;
}
.header-title {
  flex: 1;
  text-align: center;
  font-size: 32rpx;
  font-weight: 600;
  color: #ffffff;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.header-right {
  width: 72rpx;
  height: 88rpx;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  /* 头像按钮向左收，不贴屏幕右缘 */
  padding-right: 20rpx;
  box-sizing: content-box;
}
/* 头像按钮：圆形、用户头像图片或用户名首字符 */
.avatar-btn {
  width: 60rpx;
  height: 60rpx;
  border-radius: 30rpx;
  background-color: rgba(255, 255, 255, 0.3);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
}
.avatar-img {
  width: 60rpx;
  height: 60rpx;
  border-radius: 30rpx;
}
.avatar-char {
  font-size: 28rpx;
  color: #ffffff;
  font-weight: 600;
}
/* 下拉菜单展开时的全屏透明遮罩（捕获点击收起，不阻断视觉） */
.menu-mask {
  position: fixed;
  inset: 0;
  z-index: 100;
}
/* 下拉菜单浮层（相对 header 定位；padding-top 撑出的状态栏高度不占弹性布局，需一并偏移） */
.menu-pop {
  position: absolute;
  /* 状态栏高度 + 菜单按钮底沿附近 */
  top: calc(var(--status-bar-height, 0px) + 76rpx);
  left: 0;
  min-width: 240rpx;
  background-color: #ffffff;
  border-radius: 12rpx;
  box-shadow: 0 8rpx 32rpx rgba(0, 0, 0, 0.15);
  overflow: hidden;
  z-index: 101;
}
.menu-pop-item {
  padding: 26rpx 36rpx;
  font-size: 28rpx;
  color: #303133;
  border-bottom: 1rpx solid #f0f2f5;
}
.menu-pop-item:last-child {
  border-bottom: none;
}
.menu-pop-item:active {
  background-color: #f5f6fa;
}
</style>
