<template>
  <div style="padding: 0 15px;" @click="toggleClick">
    <!-- 侧边栏折叠开关：展开态显示收起(Fold)、收起态显示展开(Expand)，与 Element Plus 图标体系统一 -->
    <el-icon class="hamburger">
      <fold v-if="isActive" />
      <expand v-else />
    </el-icon>
  </div>
</template>

<script setup>
import { Fold, Expand } from '@element-plus/icons-vue'

defineProps({
  isActive: {
    type: Boolean,
    default: false
  }
})

const emit = defineEmits()
const toggleClick = () => {
  emit('toggleClick');
}
</script>

<style scoped>
.hamburger {
  display: inline-block;
  vertical-align: middle;
  font-size: 20px;
  width: 20px;
  height: 20px;
}
</style>
