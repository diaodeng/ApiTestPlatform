<template>
  <router-view />
</template>

<script setup>
import useSettingsStore from '@/store/modules/settings'
import { handleThemeStyle, handleDarkMode } from '@/utils/theme'

onMounted(() => {
  nextTick(() => {
    // 初始化主题样式（主色衍生变量）
    handleThemeStyle(useSettingsStore().theme)
    // 恢复用户上次的暗色模式选择
    handleDarkMode(useSettingsStore().darkMode)
  })
})
</script>
