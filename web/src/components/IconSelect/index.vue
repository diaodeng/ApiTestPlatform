<template>
  <div class="icon-body">
    <el-input
      v-model="iconName"
      class="icon-search"
      clearable
      :placeholder="$t('widgets.iconSelect.searchPlaceholder')"
    >
      <template #suffix><el-icon class="el-input__icon"><search /></el-icon></template>
    </el-input>
    <!-- 双 Tab：Element Plus 图标为默认推荐源，本地图标保留兼容历史菜单 -->
    <el-tabs v-model="activeTab" class="icon-tabs">
      <el-tab-pane label="Element Plus" name="element">
        <div class="icon-list">
          <div class="list-container">
            <div v-for="item in elementList" :key="'ep-' + item" class="icon-item-wrapper" @click="selectElementIcon(item)">
              <div :class="['icon-item', { active: activeIcon === ELEMENT_ICON_PREFIX + item }]">
                <el-icon class="icon" style="height: 25px;width: 16px;">
                  <component :is="elementIconMap[item]" />
                </el-icon>
                <span>{{ ELEMENT_ICON_PREFIX + item }}</span>
              </div>
            </div>
          </div>
        </div>
      </el-tab-pane>
      <el-tab-pane :label="$t('widgets.iconSelect.localIcons')" name="local">
        <div class="icon-list">
          <div class="list-container">
            <div v-for="(item, index) in localList" :key="'local-' + index" class="icon-item-wrapper" @click="selectedIcon(item)">
              <div :class="['icon-item', { active: activeIcon === item }]">
                <svg-icon :icon-class="item" class-name="icon" style="height: 25px;width: 16px;"/>
                <span>{{ item }}</span>
              </div>
            </div>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
import icons from './requireIcons'
import { elementIconMap, elementIconNames, ELEMENT_ICON_PREFIX } from '@/components/SvgIcon/elementIcons'

const props = defineProps({
  activeIcon: {
    type: String
  }
});

// 当前激活的图标来源 Tab，默认展示 Element Plus 图标全集
const activeTab = ref('element');
const iconName = ref('');

// 搜索过滤：两个 Tab 共用同一个关键字，忽略大小写，列表由计算属性响应式过滤
const elementList = computed(() => {
  const keyword = iconName.value ? iconName.value.toLowerCase() : '';
  if (!keyword) return elementIconNames;
  return elementIconNames.filter(item => item.indexOf(keyword) !== -1);
});

const localList = computed(() => {
  const keyword = iconName.value || '';
  if (!keyword) return icons;
  return icons.filter(item => item.indexOf(keyword) !== -1);
});

const emit = defineEmits(['selected']);

// 选中本地图标：直接回传原名（雪碧图渲染）
function selectedIcon(name) {
  emit('selected', name);
  document.body.click();
}

// 选中 Element Plus 图标：回传 el-icon- 前缀全名（SvgIcon 按前缀分流渲染）
function selectElementIcon(name) {
  emit('selected', ELEMENT_ICON_PREFIX + name);
  document.body.click();
}

// 对外暴露重置：清空搜索关键字（与原实现契约一致，由菜单管理弹窗打开时调用）
function reset() {
  iconName.value = '';
}

defineExpose({
  reset
})
</script>

<style lang='scss' scoped>
   .icon-body {
    width: 100%;
    padding: 10px;
    .icon-search {
      position: relative;
      margin-bottom: 5px;
    }
    .icon-tabs {
      :deep(.el-tabs__header) {
        margin-bottom: 5px;
      }
      :deep(.el-tabs__nav-next),
      :deep(.el-tabs__nav-prev) {
        line-height: 32px;
      }
    }
    .icon-list {
      height: 200px;
      overflow: auto;
      .list-container {
        display: flex;
        flex-wrap: wrap;
        .icon-item-wrapper {
          width: calc(100% / 3);
          height: 25px;
          line-height: 25px;
          cursor: pointer;
          display: flex;
          .icon-item {
            display: flex;
            max-width: 100%;
            height: 100%;
            padding: 0 5px;
            &:hover {
              background: #ececec;
              border-radius: 5px;
            }
            .icon {
              flex-shrink: 0;
            }
            span {
              display: inline-block;
              vertical-align: -0.15em;
              fill: currentColor;
              padding-left: 2px;
              overflow: hidden;
              text-overflow: ellipsis;
              white-space: nowrap;
            }
          }
          .icon-item.active {
            background: #ececec;
            border-radius: 5px;
          }
        }
      }
    }
  }
</style>
