// 全局注册的通用组件语言包（中文）：上传/富文本/分页工具栏/调用链弹窗等
export default {
  widgets: {
    // RightToolbar 表格右侧工具栏
    rightToolbar: {
      hideSearch: '隐藏搜索',
      showSearch: '显示搜索',
      refresh: '刷新',
      columnToggle: '显隐列',
      show: '显示',
      hide: '隐藏',
      showHide: '显示/隐藏'
    },
    // FileUpload 文件上传
    fileUpload: {
      selectFile: '选取文件',
      uploadPrefix: '请上传',
      sizeLimit: '大小不超过',
      formatIs: '格式为',
      uploadSuffix: '的文件',
      delete: '删除',
      badFormat: '文件格式不正确, 请上传{types}格式文件!',
      sizeExceed: '上传文件大小不能超过 {size} MB!',
      uploading: '正在上传文件，请稍候...',
      countExceed: '上传文件数量不能超过 {limit} 个!',
      uploadFailed: '上传文件失败'
    },
    // ImageUpload 图片上传
    imageUpload: {
      uploadPrefix: '请上传',
      sizeLimit: '大小不超过',
      formatIs: '格式为',
      uploadSuffix: '的图片',
      preview: '预览',
      badFormat: '文件格式不正确, 请上传{types}图片格式文件!',
      avatarSizeExceed: '上传头像图片大小不能超过 {size} MB!',
      uploading: '正在上传图片，请稍候...',
      countExceed: '上传文件数量不能超过 {limit} 个!',
      uploadFailed: '上传图片失败'
    },
    // Editor 富文本
    editor: {
      placeholder: '请输入内容'
    },
    // SizeSelect 布局大小
    sizeSelect: {
      large: '较大',
      default: '默认',
      small: '稍小',
      setting: '正在设置布局大小，请稍候...'
    },
    // IconSelect 图标选择
    iconSelect: {
      searchPlaceholder: '请输入图标名称搜索',
      localIcons: '本地图标'
    },
    // AiCallChainDialog 调用链明细弹窗
    aiCallChain: {
      title: '调用链明细',
      executionId: '审计执行 ID',
      emptyDesc: '该次分析未产生调用记录（可能未启用 MCP 或命中缓存结果）',
      rejectReason: '拒绝原因：{reason}',
      digestTitle: '参数 / 结果摘要',
      noParams: '（无参数）',
      close: '关闭',
      unknownModel: '未知模型',
      llmRequest: 'LLM 请求 · {model}',
      statusSuccess: '成功',
      statusFailed: '失败',
      statusRejected: '被拒',
      toolNames: {
        pull_pos_logs: '拉取POS日志',
        get_pos_log_result: '获取POS拉取结果',
        get_module_info: '获取模块上下文',
        search_knowledge: '检索排查知识',
        get_database_schema: '查询字段字典',
        pull_backend_logs: '后端日志探查',
        list_datastore_sources: '数据源清单',
        query_datastore: '数据库只读查询'
      }
    }
  }
}
