<template>
  <div>
    <el-dropdown trigger="click" @command="handleSetSize">
      <div class="size-icon--style">
        <svg-icon class-name="size-icon" icon-class="el-icon-operation" />
      </div>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="item of sizeOptions" :key="item.value" :disabled="size === item.value" :command="item.value">
            {{ item.label }}
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </div>
</template>

<script setup>
import useAppStore from "@/store/modules/app";
import { useI18n } from "vue-i18n";

const { t } = useI18n();
const appStore = useAppStore();
const size = computed(() => appStore.size);
const route = useRoute();
const router = useRouter();
const { proxy } = getCurrentInstance();
// 布局大小选项：label 用计算属性随语言切换
const sizeOptions = computed(() => [
  { label: t("widgets.sizeSelect.large"), value: "large" },
  { label: t("widgets.sizeSelect.default"), value: "default" },
  { label: t("widgets.sizeSelect.small"), value: "small" },
]);

function handleSetSize(size) {
  proxy.$modal.loading(t("widgets.sizeSelect.setting"));
  appStore.setSize(size);
  setTimeout("window.location.reload()", 1000);
}
</script>

<style lang='scss' scoped>
.size-icon--style {
  font-size: 18px;
  line-height: 50px;
  padding-right: 7px;
}
</style>