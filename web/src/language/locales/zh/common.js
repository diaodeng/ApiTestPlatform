// 通用语言包（中文）：跨业务域共用的按钮、状态、提示、导航栏等
// key 规划：common.<分组>.<用途>，后续阶段按域扩展到各业务域文件
export default {
  common: {
    // 语言切换
    language: {
      label: '语言',
      zh: '中文',
      en: 'English',
      switchTitle: '切换语言'
    },
    // 导航栏
    navbar: {
      docs: '文档地址',
      layoutSize: '布局大小',
      layoutSetting: '布局设置',
      profile: '个人中心',
      logout: '退出登录',
      logoutConfirm: '确定注销并退出系统吗？',
      tip: '提示',
      confirm: '确定',
      cancel: '取消'
    },
    // 通用按钮（后续阶段全站替换时复用）
    button: {
      search: '搜索',
      reset: '重置',
      add: '新增',
      edit: '修改',
      delete: '删除',
      save: '保存',
      cancel: '取 消',
      confirm: '确 定',
      close: '关闭',
      refresh: '刷新',
      export: '导出',
      import: '导入',
      submit: '提交',
      run: '执行',
      detail: '详情',
      more: '更多'
    },
    // 通用状态与提示
    tip: {
      operationSuccess: '操作成功',
      deleteConfirm: '是否确认删除？',
      loading: '加载中...',
      none: '暂无数据'
    }
  },
  // 标签页导航右键菜单
  tagsView: {
    refresh: '刷新页面',
    closeCurrent: '关闭当前',
    closeOthers: '关闭其他',
    closeLeft: '关闭左侧',
    closeRight: '关闭右侧',
    closeAll: '全部关闭'
  }
}
