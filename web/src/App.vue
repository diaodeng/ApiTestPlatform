<template>
  <!-- el-config-provider：Element Plus 内置文案（分页/日期选择/弹窗按钮等）跟随界面语言 -->
  <el-config-provider :locale="elementLocale">
    <router-view />
  </el-config-provider>
</template>

<script setup>
import { computed } from 'vue'
import enLocale from 'element-plus/es/locale/lang/en'
import zhLocale from 'element-plus/es/locale/lang/zh-cn'
import useAppStore from '@/store/modules/app'
import useSettingsStore from '@/store/modules/settings'
import { handleThemeStyle } from '@/utils/theme'

const appStore = useAppStore()

// 根据 app store 的 language 状态选择 Element Plus 语言包
const elementLocale = computed(() => (appStore.language === 'en' ? enLocale : zhLocale))

onMounted(() => {
  nextTick(() => {
    // 初始化主题样式
    handleThemeStyle(useSettingsStore().theme)
  })
})
</script>
