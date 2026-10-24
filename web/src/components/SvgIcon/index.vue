<template>
  <!-- el-icon- 前缀：Element Plus 图标组件渲染；未知名回退雪碧图分支 -->
  <el-icon v-if="isElement && elementComponent" :class="svgClass" :style="elementStyle">
    <component :is="elementComponent" />
  </el-icon>
  <svg v-else :class="svgClass" aria-hidden="true">
    <use :xlink:href="iconName" :fill="color" />
  </svg>
</template>

<script>
import { defineComponent, computed } from 'vue'
import { isElementIcon, resolveElementIcon } from './elementIcons'

export default defineComponent({
  name: 'SvgIcon',
  props: {
    iconClass: {
      type: String,
      required: true
    },
    className: {
      type: String,
      default: ''
    },
    color: {
      type: String,
      default: ''
    },
  },
  setup(props) {
    return {
      // 是否走 Element Plus 图标分支
      isElement: computed(() => isElementIcon(props.iconClass)),
      // el-icon-xxx 对应的组件对象；未知名为 null，模板回退雪碧图分支
      elementComponent: computed(() => resolveElementIcon(props.iconClass)),
      // color 属性对 EP 图标分支通过 style.color 传递（fill 由图标自身 currentColor 继承）
      elementStyle: computed(() => (props.color ? { color: props.color } : undefined)),
      iconName: computed(() => `#icon-${props.iconClass}`),
      svgClass: computed(() => {
        if (props.className) {
          return `svg-icon ${props.className}`
        }
        return 'svg-icon'
      })
    }
  }
})
</script>

<style scope lang="scss">
.sub-el-icon,
.nav-icon {
  display: inline-block;
  font-size: 15px;
  margin-right: 12px;
  position: relative;
}

.svg-icon {
  width: 1em;
  height: 1em;
  position: relative;
  fill: currentColor;
  vertical-align: -2px;
}
</style>
