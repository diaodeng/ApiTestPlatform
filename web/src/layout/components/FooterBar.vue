<template>
  <!-- 登录后系统内页底部页脚：仅当「登录后页脚展示备案信息」开关开启且至少配置了一项内容时渲染 -->
  <div v-if="visible" class="footer-bar">
    <span v-if="copyrightText">{{ copyrightText }}</span>
    <template v-if="icpNumber">
      <span v-if="copyrightText" class="footer-divider">|</span>
      <!-- 备案号按合规要求链接至工信部备案网站 -->
      <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener nofollow" class="beian-link">{{ icpNumber }}</a>
    </template>
  </div>
</template>

<script setup name="FooterBar">
/**
 * 布局底部页脚组件：展示版权文案与 ICP 备案号。
 * 数据来自 user store（/getInfo 顺带下发的站点备案展示信息），
 * 是否展示由系统配置「登录后页脚展示备案信息」开关控制，未配置内容时不渲染。
 */
import { computed } from 'vue'
import useUserStore from '@/store/modules/user'

const userStore = useUserStore()

/** ICP 备案号（空串表示未配置） */
const icpNumber = computed(() => userStore.icpNumber || '')
/** 版权文案（空串表示未配置） */
const copyrightText = computed(() => userStore.copyrightText || '')
/** 开关开启且至少配置了一项内容才展示页脚 */
const visible = computed(() => userStore.layoutIcpVisible && (!!icpNumber.value || !!copyrightText.value))
</script>

<style lang="scss" scoped>
.footer-bar {
  height: 32px;
  line-height: 32px;
  text-align: center;
  font-size: 12px;
  color: #909399;
  background: #fff;
  border-top: 1px solid #f0f0f0;

  .footer-divider {
    margin: 0 8px;
    opacity: 0.6;
  }

  .beian-link {
    color: #909399;
    text-decoration: none;

    &:hover {
      color: #409eff;
      text-decoration: underline;
    }
  }
}
</style>
