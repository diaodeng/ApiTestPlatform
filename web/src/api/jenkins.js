import request from '@/utils/request'

// Jenkins 构建管理（Web 端「Jenkins账号」设置页 + 后续扩展）
// 实例概念已合并进绑定：业务类型=jenkins 的启用绑定即实例（shared=共享/personal=个人）

// 查询当前用户可见的 Jenkins 连接列表（共享 + 本人个人，含默认项标记）
export const listJenkinsBindings = () => request({ url: '/jenkins/bindings', method: 'get' })

// 查询当前用户的默认连接（bindingId 或 null）
export const getDefaultJenkinsBinding = () => request({ url: '/jenkins/default-binding', method: 'get' })

// 设置当前用户的默认连接（共享/个人均可）
export const saveDefaultJenkinsBinding = (bindingId) => request({ url: '/jenkins/default-binding', method: 'put', data: { bindingId } })

// 新增/更新本人个人 Jenkins 连接（保存时实时验证，失败整体回滚；token 留空沿用原值）
export const saveMyJenkins = (data) => request({ url: '/jenkins/my-jenkins', method: 'put', data })

// 删除本人个人 Jenkins 连接
export const delMyJenkins = (bindingId) => request({ url: `/jenkins/my-jenkins/${bindingId}`, method: 'delete' })

// 个人自填地址白名单（管理员配置卡，需 jenkins:instance:edit 权限）
export const getPersonalHostsConfig = () => request({ url: '/jenkins/personal-hosts-config', method: 'get' })
export const savePersonalHostsConfig = (patterns) => request({ url: '/jenkins/personal-hosts-config', method: 'put', data: { patterns } })
