<template>
  <div id="tags-view-container" class="tags-view-container">
    <scroll-pane ref="scrollPaneRef" class="tags-view-wrapper" @scroll="handleScroll">
      <router-link
        v-for="tag in visibleViews"
        :key="tag.path"
        :data-path="tag.path"
        :class="isActive(tag) ? 'active' : ''"
        :to="{ path: tag.path, query: tag.query, fullPath: tag.fullPath }"
        class="tags-view-item"
        :style="activeStyle(tag)"
        @click.middle="!isAffix(tag) ? closeSelectedTag(tag) : ''"
        @contextmenu.prevent="openMenu(tag, $event)"
      >
        {{ tag.title }}
        <span v-if="!isAffix(tag)" @click.prevent.stop="closeSelectedTag(tag)">
          <close class="el-icon-close" style="width: 1em; height: 1em;vertical-align: middle;" />
        </span>
      </router-link>
    </scroll-pane>
    <!-- 标签过多时收纳溢出标签：点击"更多"下拉显示，仍可跳转/右键管理 -->
    <el-dropdown
      v-if="overflowViews.length > 0"
      trigger="click"
      class="tags-view-more"
      popper-class="tags-view-more-popper"
    >
      <span class="tags-view-more-trigger">
        更多({{ overflowViews.length }})
        <arrow-down style="width: 1em; height: 1em; vertical-align: middle;" />
      </span>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item
            v-for="tag in overflowViews"
            :key="tag.path"
            :class="{ 'is-overflow-active': isActive(tag) }"
            @click="handleMoreTagClick(tag)"
          >
            <span class="more-tag-title">{{ tag.title }}</span>
            <el-icon v-if="!isAffix(tag)" class="more-tag-close" @click.stop="closeSelectedTag(tag)"><close /></el-icon>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
    <ul v-show="visible" :style="{ left: left + 'px', top: top + 'px' }" class="contextmenu">
      <li @click="refreshSelectedTag(selectedTag)">
        <refresh-right style="width: 1em; height: 1em;" /> 刷新页面
      </li>
      <li v-if="!isAffix(selectedTag)" @click="closeSelectedTag(selectedTag)">
        <close style="width: 1em; height: 1em;" /> 关闭当前
      </li>
      <li @click="closeOthersTags">
        <circle-close style="width: 1em; height: 1em;" /> 关闭其他
      </li>
      <li v-if="!isFirstView()" @click="closeLeftTags">
        <back style="width: 1em; height: 1em;" /> 关闭左侧
      </li>
      <li v-if="!isLastView()" @click="closeRightTags">
        <right style="width: 1em; height: 1em;" /> 关闭右侧
      </li>
      <li @click="closeAllTags(selectedTag)">
        <circle-close style="width: 1em; height: 1em;" /> 全部关闭
      </li>
    </ul>
  </div>
</template>

<script setup>
import ScrollPane from './ScrollPane'
import { getNormalPath } from '@/utils/ruoyi'
import useTagsViewStore from '@/store/modules/tagsView'
import useSettingsStore from '@/store/modules/settings'
import usePermissionStore from '@/store/modules/permission'

const visible = ref(false);
const top = ref(0);
const left = ref(0);
const selectedTag = ref({});
const affixTags = ref([]);
const scrollPaneRef = ref(null);

const { proxy } = getCurrentInstance();
const route = useRoute();
const router = useRouter();

const visitedViews = computed(() => useTagsViewStore().visitedViews);
const routes = computed(() => usePermissionStore().routes);
const theme = computed(() => useSettingsStore().theme);

// ---------- 标签溢出收纳 ----------
// 原理：容器宽度有限，标签一多 scroll-pane 只能横向滚动且页面被撑宽。
// 测量方式：读取每个已渲染标签 DOM 的真实 offsetWidth（而非按字数估算，
// 估算对短标题/长标题都会留白或误收），从左往右累加，放不下的尾部标签
// 收进右侧"更多(N)"下拉；路由切换/开关标签/窗口尺寸变化时自动重算。
const MAX_VISIBLE_TAGS = 20; // 兜底上限：防止极端情况下计算异常
const MORE_BUTTON_WIDTH = 88; // "更多(N)"按钮 + 边距的预留宽度
const containerWidth = ref(0);
const renderEpoch = ref(0); // 标签集合变化时递增，驱动下一次 DOM 重测量

// 可见数量：先按估算值渲染一版（保证首屏不出坏布局），渲染完成后
// nextTick 里用真实 DOM 宽度精算并修正。computed 依赖 renderEpoch
// 使精算结果能反写触发重渲染。
const estimatedCount = computed(() => {
  if (containerWidth.value <= 0) return visitedViews.value.length;
  let width = 0;
  let count = 0;
  for (const tag of visitedViews.value) {
    // 粗估仅用于首轮渲染：中文 12px/字 + 内边距 30px
    const estimate = (tag.title || '').length * 12 + 30;
    if (width + estimate > containerWidth.value - MORE_BUTTON_WIDTH) break;
    width += estimate;
    count++;
  }
  return Math.max(count, 1);
});
const measuredCount = ref(null); // null = 尚未精算，回落到估算值
const visibleCount = computed(() => {
  if (measuredCount.value === null) return estimatedCount.value;
  return Math.min(measuredCount.value, MAX_VISIBLE_TAGS);
});
const visibleViews = computed(() => visitedViews.value.slice(0, visibleCount.value));
const overflowViews = computed(() => visitedViews.value.slice(visibleCount.value));

// 精算：遍历当前渲染出的标签 DOM，累加真实 offsetWidth（含 4px 间距），
// 求最大可容纳数量。结果与估算不同时写回 measuredCount 触发重渲染。
function measureVisibleCount() {
  const el = document.getElementById('tags-view-container');
  if (!el) return;
  containerWidth.value = el.clientWidth;
  const nodes = el.querySelectorAll('.tags-view-item');
  if (nodes.length === 0) {
    measuredCount.value = visitedViews.value.length; // 无标签无需收纳
    return;
  }
  const budget = containerWidth.value - MORE_BUTTON_WIDTH;
  let width = 0;
  let count = 0;
  for (const node of nodes) {
    const w = node.offsetWidth + 4;
    if (width + w > budget) break;
    width += w;
    count++;
  }
  // 本次渲染只画出了前 estimatedCount 个标签，若还有溢出标签，
  // 说明精算受"当前只渲染了部分标签"限制，此时以本次结果为准即可
  // （估算值偏保守时预算有富余，真实 DOM 累加不会越过预算）。
  const next = Math.max(count, 1);
  if (measuredCount.value !== next) measuredCount.value = next;
}

// 测量容器宽度：挂载/窗口尺寸变化时重算
function measureContainer() {
  const el = document.getElementById('tags-view-container');
  if (el) containerWidth.value = el.clientWidth;
  measureVisibleCount();
}
watch(renderEpoch, () => {
  nextTick(measureVisibleCount);
});
// 标签集合或路由变化：重置精算结果，先按估算渲染，随后精算修正
watch([visitedViews, () => route.fullPath], () => {
  measuredCount.value = null;
  renderEpoch.value++;
});
onMounted(() => {
  measureContainer();
  window.addEventListener('resize', measureContainer);
});
onBeforeUnmount(() => {
  window.removeEventListener('resize', measureContainer);
});

// "更多"下拉中的标签点击：跳转（若已在下拉中激活也允许重跳，保持行为一致）
function handleMoreTagClick(tag) {
  router.push({ path: tag.path, query: tag.query, fullPath: tag.fullPath }).catch(() => {});
}

watch(route, () => {
  addTags()
  moveToCurrentTag()
})
watch(visible, (value) => {
  if (value) {
    document.body.addEventListener('click', closeMenu)
  } else {
    document.body.removeEventListener('click', closeMenu)
  }
})
onMounted(() => {
  initTags()
  addTags()
})

function isActive(r) {
  return r.path === route.path
}
function activeStyle(tag) {
  if (!isActive(tag)) return {};
  return {
    "background-color": theme.value,
    "border-color": theme.value
  };
}
function isAffix(tag) {
  return tag.meta && tag.meta.affix
}
function isFirstView() {
  try {
    return selectedTag.value.fullPath === '/index' || selectedTag.value.fullPath === visitedViews.value[1].fullPath
  } catch (err) {
    return false
  }
}
function isLastView() {
  try {
    return selectedTag.value.fullPath === visitedViews.value[visitedViews.value.length - 1].fullPath
  } catch (err) {
    return false
  }
}
function filterAffixTags(routes, basePath = '') {
  let tags = []
  routes.forEach(route => {
    if (route.meta && route.meta.affix) {
      const tagPath = getNormalPath(basePath + '/' + route.path)
      tags.push({
        fullPath: tagPath,
        path: tagPath,
        name: route.name,
        meta: { ...route.meta }
      })
    }
    if (route.children) {
      const tempTags = filterAffixTags(route.children, route.path)
      if (tempTags.length >= 1) {
        tags = [...tags, ...tempTags]
      }
    }
  })
  return tags
}
function initTags() {
  const res = filterAffixTags(routes.value);
  affixTags.value = res;
  for (const tag of res) {
    // Must have tag name
    if (tag.name) {
       useTagsViewStore().addVisitedView(tag)
    }
  }
}
function addTags() {
  const { name } = route
  if (name) {
    useTagsViewStore().addView(route)
    if (route.meta.link) {
      useTagsViewStore().addIframeView(route);
    }
  }
  return false
}
function moveToCurrentTag() {
  nextTick(() => {
    for (const r of visitedViews.value) {
      if (r.path === route.path) {
        scrollPaneRef.value.moveToTarget(r);
        // when query is different then update
        if (r.fullPath !== route.fullPath) {
          useTagsViewStore().updateVisitedView(route)
        }
      }
    }
  })
}
function refreshSelectedTag(view) {
  proxy.$tab.refreshPage(view);
  if (route.meta.link) {
    useTagsViewStore().delIframeView(route);
  }
}
function closeSelectedTag(view) {
  proxy.$tab.closePage(view).then(({ visitedViews }) => {
    if (isActive(view)) {
      toLastView(visitedViews, view)
    }
  })
}
function closeRightTags() {
  proxy.$tab.closeRightPage(selectedTag.value).then(visitedViews => {
    if (!visitedViews.find(i => i.fullPath === route.fullPath)) {
      toLastView(visitedViews)
    }
  })
}
function closeLeftTags() {
  proxy.$tab.closeLeftPage(selectedTag.value).then(visitedViews => {
    if (!visitedViews.find(i => i.fullPath === route.fullPath)) {
      toLastView(visitedViews)
    }
  })
}
function closeOthersTags() {
  router.push(selectedTag.value).catch(() => { });
  proxy.$tab.closeOtherPage(selectedTag.value).then(() => {
    moveToCurrentTag()
  })
}
function closeAllTags(view) {
  proxy.$tab.closeAllPage().then(({ visitedViews }) => {
    if (affixTags.value.some(tag => tag.path === route.path)) {
      return
    }
    toLastView(visitedViews, view)
  })
}
function toLastView(visitedViews, view) {
  const latestView = visitedViews.slice(-1)[0]
  if (latestView) {
    router.push(latestView.fullPath)
  } else {
    // now the default is to redirect to the home page if there is no tags-view,
    // you can adjust it according to your needs.
    if (view.name === 'Dashboard') {
      // to reload home page
      router.replace({ path: '/redirect' + view.fullPath })
    } else {
      router.push('/')
    }
  }
}
function openMenu(tag, e) {
  const menuMinWidth = 105
  const offsetLeft = proxy.$el.getBoundingClientRect().left // container margin left
  const offsetWidth = proxy.$el.offsetWidth // container width
  const maxLeft = offsetWidth - menuMinWidth // left boundary
  const l = e.clientX - offsetLeft + 15 // 15: margin right

  if (l > maxLeft) {
    left.value = maxLeft
  } else {
    left.value = l
  }

  top.value = e.clientY
  visible.value = true
  selectedTag.value = tag
}
function closeMenu() {
  visible.value = false
}
function handleScroll() {
  closeMenu()
}
</script>

<style lang='scss' scoped>
.tags-view-container {
  height: 34px;
  width: 100%;
  background: #fff;
  border-bottom: 1px solid #d8dce5;
  box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.12), 0 0 3px 0 rgba(0, 0, 0, 0.04);
  .tags-view-wrapper {
    .tags-view-item {
      display: inline-block;
      position: relative;
      cursor: pointer;
      height: 26px;
      line-height: 26px;
      border: 1px solid #d8dce5;
      color: #495060;
      background: #fff;
      padding: 0 8px;
      font-size: 12px;
      margin-left: 5px;
      margin-top: 4px;
      &:first-of-type {
        margin-left: 15px;
      }
      &:last-of-type {
        margin-right: 15px;
      }
      &.active {
        background-color: #42b983;
        color: #fff;
        border-color: #42b983;
        &::before {
          content: "";
          background: #fff;
          display: inline-block;
          width: 8px;
          height: 8px;
          border-radius: 50%;
          position: relative;
          margin-right: 5px;
        }
      }
    }
  }
  .contextmenu {
    margin: 0;
    background: #fff;
    z-index: 3000;
    position: absolute;
    list-style-type: none;
    padding: 5px 0;
    border-radius: 4px;
    font-size: 12px;
    font-weight: 400;
    color: #333;
    box-shadow: 2px 2px 3px 0 rgba(0, 0, 0, 0.3);
    li {
      margin: 0;
      padding: 7px 16px;
      cursor: pointer;
      &:hover {
        background: #eee;
      }
    }
  }
}
</style>

<style lang="scss">
//reset element css of el-icon-close
.tags-view-wrapper {
  .tags-view-item {
    .el-icon-close {
      width: 16px;
      height: 16px;
      vertical-align: 2px;
      border-radius: 50%;
      text-align: center;
      transition: all 0.3s cubic-bezier(0.645, 0.045, 0.355, 1);
      transform-origin: 100% 50%;
      &:before {
        transform: scale(0.6);
        display: inline-block;
        vertical-align: -3px;
      }
      &:hover {
        background-color: #b4bccc;
        color: #fff;
        width: 12px !important;
        height: 12px !important;
      }
    }
  }
}

// ---------- 标签溢出"更多"按钮与下拉 ----------
.tags-view-container {
  // 让 scroll 区与更多按钮同排：容器改为 flex，滚动区吃满剩余宽度
  display: flex;
  align-items: center;

  .tags-view-wrapper {
    flex: 1;
    min-width: 0; // 关键：允许 flex 子项收缩，否则 nowrap 内容仍会撑破
  }

  .tags-view-more {
    flex-shrink: 0;
    height: 26px;
    margin: 0 8px 0 4px;

    .tags-view-more-trigger {
      display: inline-flex;
      align-items: center;
      height: 26px;
      padding: 0 10px;
      font-size: 12px;
      line-height: 26px;
      border: 1px solid #d8dce5;
      border-radius: 3px;
      color: #495060;
      background: #fff;
      cursor: pointer;
      white-space: nowrap;

      &:hover {
        color: var(--el-color-primary);
        border-color: var(--el-color-primary);
      }
    }
  }
}

// 下拉面板（挂 body，需全局样式）：标题占满、关闭按钮右置
.tags-view-more-popper {
  .more-tag-title {
    display: inline-block;
    max-width: 200px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    vertical-align: middle;
  }
  .more-tag-close {
    float: right;
    margin-left: 12px;
    margin-top: 4px;
    border-radius: 50%;
    &:hover {
      background-color: #b4bccc;
      color: #fff;
    }
  }
  .el-dropdown-menu__item.is-overflow-active {
    color: var(--el-color-primary);
    font-weight: 600;
    background-color: var(--el-color-primary-light-9);
  }
}

// 暗色模式：更多按钮与触发器跟随暗色
// 注意：dark 下 light-N 是"向背景靠拢"的暗沉色、dark-2 是提亮主色
// （handleThemeStyle 已按 EP 官方暗色语义生成），文字类高亮统一用 dark-2
html.dark {
  .tags-view-container .tags-view-more .tags-view-more-trigger {
    background: #1d1e1f;
    border-color: var(--el-border-color-lighter);
    color: #a3a6ad;
    &:hover {
      color: var(--el-color-primary-dark-2);
      border-color: var(--el-color-primary-light-7);
    }
  }
  .tags-view-more-popper {
    background-color: #1d1e1f;
    .el-dropdown-menu__item {
      color: #a3a6ad;
      &:hover {
        background-color: #262727;
        color: #e5eaf3;
      }
    }
    .el-dropdown-menu__item.is-overflow-active {
      color: var(--el-color-primary-dark-2);
      background-color: var(--el-color-primary-light-9);
    }
  }
}
</style>