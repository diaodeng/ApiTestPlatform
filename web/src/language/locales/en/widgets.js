// 全局注册的通用组件语言包（英文）：与 zh/widgets.js 的 key 完全同构
export default {
  widgets: {
    rightToolbar: {
      hideSearch: 'Hide Search',
      showSearch: 'Show Search',
      refresh: 'Refresh',
      columnToggle: 'Column Visibility',
      show: 'Show',
      hide: 'Hide',
      showHide: 'Show/Hide'
    },
    fileUpload: {
      selectFile: 'Select File',
      uploadPrefix: 'Please upload a file',
      sizeLimit: 'no larger than',
      formatIs: 'in format',
      uploadSuffix: '',
      delete: 'Delete',
      badFormat: 'Invalid file format, please upload a {types} file!',
      sizeExceed: 'File size cannot exceed {size} MB!',
      uploading: 'Uploading file, please wait...',
      countExceed: 'Number of files cannot exceed {limit}!',
      uploadFailed: 'File upload failed'
    },
    imageUpload: {
      uploadPrefix: 'Please upload an image',
      sizeLimit: 'no larger than',
      formatIs: 'in format',
      uploadSuffix: '',
      preview: 'Preview',
      badFormat: 'Invalid file format, please upload an image in {types} format!',
      avatarSizeExceed: 'Avatar image size cannot exceed {size} MB!',
      uploading: 'Uploading image, please wait...',
      countExceed: 'Number of files cannot exceed {limit}!',
      uploadFailed: 'Image upload failed'
    },
    editor: {
      placeholder: 'Please enter content'
    },
    sizeSelect: {
      large: 'Large',
      default: 'Default',
      small: 'Small',
      setting: 'Setting layout size, please wait...'
    },
    iconSelect: {
      searchPlaceholder: 'Search icon by name',
      localIcons: 'Local Icons'
    },
    aiCallChain: {
      title: 'Call Chain Detail',
      executionId: 'Execution ID',
      emptyDesc: 'No call records for this analysis (MCP may be disabled or a cached result was hit)',
      rejectReason: 'Rejected: {reason}',
      digestTitle: 'Params / Result Digest',
      noParams: '(no params)',
      close: 'Close',
      unknownModel: 'Unknown model',
      llmRequest: 'LLM Request · {model}',
      statusSuccess: 'Success',
      statusFailed: 'Failed',
      statusRejected: 'Rejected',
      toolNames: {
        pull_pos_logs: 'Pull POS Logs',
        get_pos_log_result: 'Get POS Pull Result',
        get_module_info: 'Get Module Context',
        search_knowledge: 'Search Troubleshooting Knowledge',
        get_database_schema: 'Query Field Dictionary',
        pull_backend_logs: 'Backend Log Probe',
        list_datastore_sources: 'Datastore Source List',
        query_datastore: 'Database Read-only Query'
      }
    }
  }
}
