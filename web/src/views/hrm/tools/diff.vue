<script lang="ts" setup>
import DiffEditor from "@/components/hrm/common/ace-editor-plug/DiffEditor.vue"
import {ref} from "vue";
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const diffInstance = ref(null);

function clear() {
  diffInstance.value.clearContent();
}

</script>

<template>
  <div class="app-container">
    <div class="diff-header">
      <el-button @click="clear">{{ $t('hrmViews.tools.clear') }}</el-button>
    </div>
    <DiffEditor ref="diffInstance"></DiffEditor>
  </div>

</template>

<style scoped lang="scss">

</style>