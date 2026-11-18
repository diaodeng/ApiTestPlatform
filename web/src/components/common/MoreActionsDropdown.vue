<template>
  <!--
    响应式操作列收纳组件（窄屏模式下把表格行内多个操作按钮收为一个"三点"下拉）
    宽屏（>= 断点）：直接渲染各操作按钮，与原写法一致
    窄屏（< 断点）：渲染一个 MoreFilled 三点按钮，点击弹出下拉列表（含图标+文字）

    使用示例：
      <more-actions-dropdown :actions="rowActions(scope.row)">
        <template #action="{ action }">
          ...
        </template>
      </more-actions-dropdown>
    或最简用法（actions 每项含 label/icon/click/type/confirm）：
      <more-actions-dropdown :actions="[...]" />
  -->
  <template v-if="!isNarrow">
    <!-- 宽屏：平铺按钮 -->
    <el-button
      v-for="action in actions"
      :key="action.label"
      link
      :type="action.type || 'primary'"
      :icon="action.icon"
      :disabled="action.disabled"
      @click="action.click"
    >
      {{ action.label }}
    </el-button>
  </template>
  <template v-else>
    <!-- 窄屏：三点按钮 + 下拉 -->
    <el-dropdown trigger="click" popper-class="more-actions-dropdown-popper" @command="handleCommand">
      <el-button link :type="triggerType" :icon="MoreFilled" class="more-actions-trigger" />
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item
            v-for="action in actions"
            :key="action.label"
            :command="action.label"
            :disabled="action.disabled"
            :divided="action.divided"
          >
            <el-icon v-if="action.icon"><component :is="action.icon" /></el-icon>
            <span :class="`more-action-text--${action.type || 'primary'}`">{{ action.label }}</span>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </template>
</template>

<script setup>
/**
 * 响应式操作列收纳组件
 * 实现过程：
 * 1. 断点判定复用全局 app store 的 device（layout/index.vue 已按 992px 维护 desktop/mobile），
 *   与现有移动端侧边栏抽屉行为共用同一判定源，避免两套断点不一致；
 * 2. actions 为纯数据描述（label/icon/type/click/disabled/divided），
 *   由调用方在行 template 里组装，组件只负责"平铺 or 收纳"的形态切换；
 * 3. 窄屏下拉用 el-dropdown command 模式回调 action.click。
 */
import { MoreFilled } from '@element-plus/icons-vue'
import useAppStore from '@/store/modules/app'

const props = defineProps({
  // 操作描述数组：{ label, icon, type, click, disabled, divided }
  actions: {
    type: Array,
    required: true
  },
  // 触发三点按钮的颜色类型，默认与首个操作一致（多数场景是 primary）
  triggerType: {
    type: String,
    default: 'primary'
  }
})

const appStore = useAppStore()
// device 由 layout 按 992px 断点维护：mobile 即窄屏收纳模式
const isNarrow = computed(() => appStore.device === 'mobile')

// command 用 label 作 key（同一行内 label 唯一）；回调对应 action 的 click
function handleCommand(label) {
  const action = props.actions.find(item => item.label === label)
  if (action && !action.disabled && typeof action.click === 'function') {
    action.click()
  }
}
</script>

<style lang="scss">
// 下拉面板（挂 body）：图标与文字间距、危险色文字
.more-actions-dropdown-popper {
  .el-dropdown-menu__item {
    .el-icon {
      margin-right: 6px;
    }
    .more-action-text--danger {
      color: var(--el-color-danger);
    }
    .more-action-text--warning {
      color: var(--el-color-warning);
    }
    .more-action-text--success {
      color: var(--el-color-success);
    }
    .more-action-text--info {
      color: var(--el-color-info);
    }
    .more-action-text--primary {
      color: var(--el-color-primary);
    }
  }
}

// 暗色模式跟随（dark 下 light-N 为暗沉色，dark-2 为提亮色，见 utils/theme.js）
html.dark {
  .more-actions-dropdown-popper .el-dropdown-menu__item {
    .more-action-text--primary {
      color: var(--el-color-primary-dark-2);
    }
    .more-action-text--danger {
      color: var(--el-color-danger-dark-2);
    }
  }
}
</style>
