<template>
  <el-select :model-value="modelValue" filterable allow-create default-first-option
    @update:model-value="$emit('update:modelValue', $event)">
    <el-option v-for="item in options" :key="item.value" :value="item.value" :label="item.label + ' (' + item.value + ')'" />
  </el-select>
</template>

<script setup>
defineProps({ modelValue: String, options: Array })
defineEmits(['update:modelValue'])
</script>
