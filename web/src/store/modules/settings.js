import defaultSettings from '@/settings'
import { useDynamicTitle } from '@/utils/dynamicTitle'

const { sideTheme, showSettings, topNav, tagsView, fixedHeader, sidebarLogo, dynamicTitle } = defaultSettings

const storageSetting = JSON.parse(localStorage.getItem('layout-setting')) || ''

const useSettingsStore = defineStore(
  'settings',
  {
    state: () => ({
      title: '',
      theme: storageSetting.theme || '#409EFF',
      sideTheme: storageSetting.sideTheme || sideTheme,
      showSettings: showSettings,
      topNav: storageSetting.topNav === undefined ? topNav : storageSetting.topNav,
      tagsView: storageSetting.tagsView === undefined ? tagsView : storageSetting.tagsView,
      fixedHeader: storageSetting.fixedHeader === undefined ? fixedHeader : storageSetting.fixedHeader,
      sidebarLogo: storageSetting.sidebarLogo === undefined ? sidebarLogo : storageSetting.sidebarLogo,
      dynamicTitle: storageSetting.dynamicTitle === undefined ? dynamicTitle : storageSetting.dynamicTitle,
      // 暗色模式开关（默认关闭；与其他布局设置共用 layout-setting 存储，刷新后保持）
      darkMode: storageSetting.darkMode === undefined ? false : storageSetting.darkMode
    }),
    actions: {
      // 修改布局设置
      changeSetting(data) {
        const { key, value } = data
        if (this.hasOwnProperty(key)) {
          this[key] = value
          // 暗色模式变更时同步 html.dark class 与持久化存储，保证状态、DOM、localStorage 三者一致
          if (key === 'darkMode') {
            import('@/utils/theme').then(({ handleDarkMode }) => {
              handleDarkMode(value)
            })
            const storage = JSON.parse(localStorage.getItem('layout-setting')) || {}
            storage.darkMode = value
            localStorage.setItem('layout-setting', JSON.stringify(storage))
          }
        }
      },
      // 设置网页标题
      setTitle(title) {
        this.title = title
        useDynamicTitle();
      }
    }
  })

export default useSettingsStore
