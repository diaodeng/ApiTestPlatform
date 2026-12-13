import Cookies from 'js-cookie'
import i18n from '@/language/i18n'

const useAppStore = defineStore(
  'app',
  {
    state: () => ({
      sidebar: {
        opened: Cookies.get('sidebarStatus') ? !!+Cookies.get('sidebarStatus') : true,
        withoutAnimation: false,
        hide: false
      },
      device: 'desktop',
      size: Cookies.get('size') || 'default',
      // 界面语言：zh 中文 / en 英文；初始化读取 localStorage（兼容旧键 language/lang）
      language: localStorage.getItem('language') || localStorage.getItem('lang') || 'zh'
    }),
    actions: {
      /**
       * 切换界面语言
       * 实现过程：更新 store 状态 -> 写入 localStorage 持久化 -> 联动 vue-i18n 全局 locale。
       *          Element Plus 组件语言由 App.vue 的 el-config-provider 读取本状态自动跟随。
       * @param {string} lang 语言代码（zh/en）
       */
      setLanguage(lang) {
        this.language = lang
        localStorage.setItem('language', lang)
        // 同步旧键 lang，清理历史不一致写入
        localStorage.setItem('lang', lang)
        // 直接驱动 i18n 全局 locale（store action 中不可用 useI18n 组合式 API）
        i18n.global.locale.value = lang
      },
      toggleSideBar(withoutAnimation) {
        if (this.sidebar.hide) {
          return false;
        }
        this.sidebar.opened = !this.sidebar.opened
        this.sidebar.withoutAnimation = withoutAnimation
        if (this.sidebar.opened) {
          Cookies.set('sidebarStatus', 1)
        } else {
          Cookies.set('sidebarStatus', 0)
        }
      },
      closeSideBar({ withoutAnimation }) {
        Cookies.set('sidebarStatus', 0)
        this.sidebar.opened = false
        this.sidebar.withoutAnimation = withoutAnimation
      },
      toggleDevice(device) {
        this.device = device
      },
      setSize(size) {
        this.size = size;
        Cookies.set('size', size)
      },
      toggleSideBarHide(status) {
        this.sidebar.hide = status
      }
    }
  })

export default useAppStore
