import { login, logout, getInfo } from '@/api/login'
import { getToken, setToken, removeToken, set2FAPendingToken, remove2FAPendingToken } from '@/utils/auth'
import { applyBrand } from '@/utils/brand'
import defAva from '@/assets/images/profile-dmall.png'

const useUserStore = defineStore(
  'user',
  {
    state: () => ({
      token: getToken(),
      id: '',
      name: '',
      avatar: '',
      roles: [],
      permissions: [],
      // 站点备案展示信息（来自 /getInfo，布局页脚按 layoutIcpVisible 开关渲染）
      icpNumber: '',
      copyrightText: '',
      layoutIcpVisible: false,
      // 站点品牌展示信息（来自 /getInfo，空串表示未配置，消费方回退内置默认资源）
      brandSidebarLogo: '',
      brandSidebarLogoCollapsed: '',
      brandPageTitle: '',
      brandFavicon: '',
      brandLoadingText: ''
    }),
    actions: {
      // 登录
      // 返回结构区分两种结果：
      // 1. 需要二次认证：res.requires2fa=true，token为中间态token（存入独立Cookie），调用方应跳转验证页
      // 2. 正常登录：token为正式token（存入Admin-Token），调用方进入系统
      login(userInfo) {
        const username = userInfo.username.trim()
        const password = userInfo.password
        const code = userInfo.code
        const uuid = userInfo.uuid
        return new Promise((resolve, reject) => {
          login(username, password, code, uuid).then(res => {
            if (res.requires2fa) {
              // 二次认证中间态：仅存独立Cookie供验证页使用，不写入正式token
              set2FAPendingToken(res.token)
              this.token = ''
              removeToken()
              resolve(res)
              return
            }
            remove2FAPendingToken()
            setToken(res.token)
            this.token = res.token
            resolve(res)
          }).catch(error => {
            reject(error)
          })
        })
      },
      // 获取用户信息
      getInfo() {
        return new Promise((resolve, reject) => {
          getInfo().then(res => {
            const user = res.user
            const avatar = (user.avatar == "" || user.avatar == null) ? defAva : window.BASE_API + user.avatar;

            if (res.roles && res.roles.length > 0) { // 验证返回的roles是否是一个非空数组
              this.roles = res.roles
              this.permissions = res.permissions
            } else {
              this.roles = ['ROLE_DEFAULT']
            }
            this.id = user.userId
            this.name = user.userName
            this.avatar = avatar
            // 回填站点备案展示信息（未配置为空串/false，页脚对应内容不渲染）
            this.icpNumber = res.icpNumber || ''
            this.copyrightText = res.copyrightText || ''
            this.layoutIcpVisible = res.layoutIcpVisible === true
            // 回填站点品牌展示信息，并应用到文档（标签页标题/favicon/加载文案）与 localStorage 缓存
            this.brandSidebarLogo = res.brandSidebarLogo || ''
            this.brandSidebarLogoCollapsed = res.brandSidebarLogoCollapsed || ''
            this.brandPageTitle = res.brandPageTitle || ''
            this.brandFavicon = res.brandFavicon || ''
            this.brandLoadingText = res.brandLoadingText || ''
            applyBrand({
              brandPageTitle: this.brandPageTitle,
              brandFavicon: this.brandFavicon,
              brandLoadingText: this.brandLoadingText
            })
            resolve(res)
          }).catch(error => {
            reject(error)
          })
        })
      },
      // 退出系统
      logOut() {
        return new Promise((resolve, reject) => {
          logout(this.token).then(() => {
            this.token = ''
            this.roles = []
            this.permissions = []
            removeToken()
            remove2FAPendingToken()
            resolve()
          }).catch(error => {
            reject(error)
          })
        })
      }
    }
  })

export default useUserStore
