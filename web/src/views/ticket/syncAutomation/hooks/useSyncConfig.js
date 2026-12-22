/**
 * syncAutomation 配置管理 composable。
 * 包含：form 状态、load/save、配置规范化、映射文本管理。
 *
 * NOTE: 此文件从 index.vue <script> 中提取，拆分后需保持与原逻辑完全一致。
 */
import { ref, reactive, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getTicketSyncAutomationConfig,
  saveTicketSyncAutomationConfig,
  getTicketWorkflow
} from '@/api/ticket/ticket'
import { listCredentialBindingOptions } from '@/api/system/credential'
import { validateRulesSyntax, validateConditionSyntax } from '../utils/conditionSyntax'
// i18n：本文件为纯 js composable，统一走 i18n.global.t 取当前语言文案
import i18n from '@/language/i18n'

// 拉取、回显和保存走同一规则，显式清空名单时不要补默认选项。
function handlingSettings(source = {}) {
  return {
    handlingMode: source.handlingMode === 'external' ? 'external' : 'mapped',
    requiredExternalStatuses: [...(source.requiredExternalStatuses ?? [])],
    resolvedExternalStatuses: [...(source.resolvedExternalStatuses ?? ['transfered'])]
  }
}

// 每个直连角色独立选择自动分派方式。
function assignmentPolicies(source = {}) {
  return Object.fromEntries(['currentAssignee', 'firstLine', 'internalOwner'].map(
    role => [role, source.rolePolicies?.[role] || 'fill_empty']
  ))
}

export function useSyncConfig(proxy) {
  const loading = ref(false)
  const saving = ref(false)
  const workflowStatusOptions = ref([])
  const remoteCredentialOptions = ref([])

  const mappingTexts = reactive({
    projectMappings: '[]', moduleMappings: '[]', vendorMappings: '[]',
    storeMappings: '[]', statusMappings: '[]', assigneeMappings: '[]',
  })
  const posPatternsText = ref('[]')
  const scoPatternsText = ref('[]')
  const versionPatternsText = ref('[]')

  const mappingSections = [
    {
      key: 'projectMappings', label: i18n.global.t('ticketSyncPanels.config.projectMapping'),
      description: i18n.global.t('ticketSyncPanels.config.projectMappingDesc'),
      rows: 6,
    },
    {
      key: 'moduleMappings', label: i18n.global.t('ticketSyncPanels.config.moduleMapping'),
      description: i18n.global.t('ticketSyncPanels.config.moduleMappingDesc'),
      rows: 6,
    },
    {
      key: 'vendorMappings', label: i18n.global.t('ticketSyncPanels.config.vendorMapping'),
      description: i18n.global.t('ticketSyncPanels.config.vendorMappingDesc'),
      rows: 6,
    },
    {
      key: 'storeMappings', label: i18n.global.t('ticketSyncPanels.config.storeMapping'),
      description: i18n.global.t('ticketSyncPanels.config.storeMappingDesc'),
      rows: 6,
    },
    {
      key: 'statusMappings', label: i18n.global.t('ticketSyncPanels.config.statusMapping'),
      description: i18n.global.t('ticketSyncPanels.config.statusMappingDesc'),
      rows: 6,
    },
    {
      key: 'assigneeMappings', label: i18n.global.t('ticketSyncPanels.config.assigneeMapping'),
      description: i18n.global.t('ticketSyncPanels.config.assigneeMappingDesc'),
      rows: 6,
    },
  ]

  // 发送模式下拉选项：label 走 i18n，value 为后端枚举值不可翻译
  const notifySendModes = [
    { label: i18n.global.t('ticketSyncPanels.config.sendModePushConfig'), value: 'push_config' },
    { label: i18n.global.t('ticketSyncPanels.config.sendModeFeishuApp'), value: 'feishu_app' },
    { label: i18n.global.t('ticketSyncPanels.config.sendModeHybrid'), value: 'hybrid' },
  ]

  // 外部同步必填字段选项：label 中的中文名走 i18n，value 为字段名逻辑值不可翻译
  const externalSyncRequiredFieldOptions = [
    { label: `ticketNo - ${i18n.global.t('ticketSyncPanels.config.fieldTicketNo')}`, value: 'ticketNo' },
    { label: `description - ${i18n.global.t('ticketSyncPanels.config.fieldDescription')}`, value: 'description' },
    { label: `customerPriority - ${i18n.global.t('ticketSyncPanels.config.fieldCustomerPriority')}`, value: 'customerPriority' },
    { label: `internalPriority - ${i18n.global.t('ticketSyncPanels.config.fieldInternalPriority')}`, value: 'internalPriority' },
    { label: `ticketVender - ${i18n.global.t('ticketSyncPanels.config.fieldTicketVender')}`, value: 'ticketVender' },
    { label: `ticketModle - ${i18n.global.t('ticketSyncPanels.config.fieldModule')}`, value: 'ticketModle' },
    { label: `createTime - ${i18n.global.t('ticketSyncPanels.config.fieldCreateTime')}`, value: 'createTime' },
    { label: `reporterName - ${i18n.global.t('ticketSyncPanels.config.fieldReporterName')}`, value: 'reporterName' },
    { label: `reporterEmail - ${i18n.global.t('ticketSyncPanels.config.fieldReporterEmail')}`, value: 'reporterEmail' },
    { label: `firstLineAssigneeName - ${i18n.global.t('ticketSyncPanels.config.fieldFirstLineAssignee')}`, value: 'firstLineAssigneeName' },
    { label: `firstLineAssigneeEmail - ${i18n.global.t('ticketSyncPanels.config.fieldFirstLineAssigneeEmail')}`, value: 'firstLineAssigneeEmail' },
    { label: `currentAssigneeName - ${i18n.global.t('ticketSyncPanels.config.fieldCurrentAssignee')}`, value: 'currentAssigneeName' },
    { label: `currentAssigneeEmail - ${i18n.global.t('ticketSyncPanels.config.fieldCurrentAssigneeEmail')}`, value: 'currentAssigneeEmail' },
    { label: `internalOwner - ${i18n.global.t('ticketSyncPanels.config.fieldInternalOwner')}`, value: 'internalOwner' },
    { label: `internalOwnerEmail - ${i18n.global.t('ticketSyncPanels.config.fieldInternalOwnerEmail')}`, value: 'internalOwnerEmail' },
    { label: `recordId - ${i18n.global.t('ticketSyncPanels.config.fieldRecordId')}`, value: 'recordId' },
  ]

  /** 外部字段模型选项：基于 form.externalFieldModel.fields 派生，用于接口字段下拉。 */
  const externalFieldModelOptions = computed(() =>
    Array.isArray(form.externalFieldModel?.fields)
      ? form.externalFieldModel.fields
          .map((item) => ({
            label: `${String(item?.fieldName || '').trim()} - ${String(item?.label || '').trim() || String(item?.fieldName || '').trim()}`,
            value: String(item?.fieldName || '').trim(),
          }))
          .filter((item) => item.value)
      : []
  )

  // 数据源/时间字段下拉选项：label 走 i18n，value 为逻辑值不可翻译
  const personDataSourceOptions = [
    { label: i18n.global.t('ticketSyncPanels.config.bitableStat'), value: 'bitable' },
    { label: i18n.global.t('ticketSyncPanels.config.localStat'), value: 'local' },
  ]

  const summaryDataSourceOptions = [
    { label: i18n.global.t('ticketSyncPanels.config.localStat'), value: 'local' },
    { label: i18n.global.t('ticketSyncPanels.config.bitableStat'), value: 'bitable' },
  ]

  const personLocalTimeFieldOptions = [
    { label: i18n.global.t('ticketSyncPanels.config.timeUpdateTime'), value: 'update_time' },
    { label: i18n.global.t('ticketSyncPanels.config.timeCreateTime'), value: 'create_time' },
    { label: i18n.global.t('ticketSyncPanels.config.timeStartedAt'), value: 'started_at' },
    { label: i18n.global.t('ticketSyncPanels.config.timeResolvedAt'), value: 'resolved_at' },
    { label: i18n.global.t('ticketSyncPanels.config.timeClosedAt'), value: 'closed_at' },
  ]

  const summaryTimeFieldOptions = [
    { label: i18n.global.t('ticketSyncPanels.config.timeCreateTimeShort'), value: 'create_time' },
    { label: i18n.global.t('ticketSyncPanels.config.timeUpdateTimeShort'), value: 'update_time' },
    { label: i18n.global.t('ticketSyncPanels.config.timeClosedAtShort'), value: 'closed_at' },
    { label: i18n.global.t('ticketSyncPanels.config.timeResolvedAtShort'), value: 'resolved_at' },
  ]

  const rules = {
    defaultPullLimit: [{ required: true, message: i18n.global.t('ticketSyncPanels.config.defaultPullLimitRequired'), trigger: 'change' }],
  }

  // AI 模块回填置信度阈值归一化：0~1 保留两位小数；空/非法/0/负数统一为 0（=不限制），
  // 与后端口径一致（后端未配置或 <=0 视为不限制）。
  function normalizeModuleConfidenceThreshold(value) {
    const num = Number(value)
    if (!Number.isFinite(num) || num <= 0) return 0
    return Math.min(Math.round(num * 100) / 100, 1)
  }

  function createRemoteRequiredValidator(message) {
    return (_rule, value, callback) => {
      if (!form.remoteSync.enabled) {
        callback()
        return
      }
      if (String(value ?? '').trim()) {
        callback()
        return
      }
      callback(new Error(message))
    }
  }

  const remoteRules = {
    pullUrl: [{ validator: createRemoteRequiredValidator(i18n.global.t('ticketSyncPanels.config.pullUrlRequired')), trigger: 'blur' }],
    ackUrl: [{ validator: createRemoteRequiredValidator(i18n.global.t('ticketSyncPanels.config.ackUrlRequired')), trigger: 'blur' }],
    consumer: [{ validator: createRemoteRequiredValidator(i18n.global.t('ticketSyncPanels.config.consumerRequired')), trigger: 'blur' }],
    limit: [{ required: true, message: i18n.global.t('ticketSyncPanels.config.limitRequired'), trigger: 'change' }],
    timeoutSec: [{ required: true, message: i18n.global.t('ticketSyncPanels.config.timeoutRequired'), trigger: 'change' }],
  }

  const defaultStatClassification = {
    issueTypes: [
      { value: 'system_bug', label: '系统Bug', isProblem: true },
      { value: 'data_error', label: '数据错误', isProblem: true },
      { value: 'config_issue', label: '配置问题', isProblem: true },
      { value: 'performance_issue', label: '性能问题', isProblem: true },
      { value: 'support_consulting', label: '支持咨询', isProblem: false },
      { value: 'requirement_consulting', label: '需求咨询', isProblem: false },
      { value: 'user_operation', label: '用户操作问题', isProblem: false },
      { value: 'api_exception', label: '接口异常', isProblem: true },
    ],
    rootCauseTypes: [
      { value: 'code_defect', label: '代码缺陷' },
      { value: 'config_error', label: '配置错误' },
      { value: 'data_exception', label: '数据异常' },
      { value: 'third_party', label: '第三方问题' },
      { value: 'network_issue', label: '网络问题' },
      { value: 'environment_issue', label: '环境问题' },
      { value: 'operation_mistake', label: '操作失误' },
      { value: 'requirement_design', label: '需求设计问题' },
      { value: 'unknown', label: '未知' },
    ],
    solutionTypes: [
      { value: 'code_fix', label: '代码修复' },
      { value: 'config_fix', label: '配置修复' },
      { value: 'data_fix', label: '数据修复' },
      { value: 'temporary_workaround', label: '临时处理' },
      { value: 'manual_process', label: '人工处理' },
      { value: 'no_action', label: '无需处理' },
    ],
    resolutions: [
      { value: 'fixed', label: '已修复', isProblem: true },
      { value: 'non_problem', label: '非问题', isProblem: false },
      { value: 'data_processed', label: '数据已处理', isProblem: true },
      { value: 'config_fixed', label: '配置已修复', isProblem: true },
      { value: 'user_canceled', label: '用户撤销', isProblem: false },
      { value: 'duplicated', label: '重复工单', isProblem: false },
      { value: 'cannot_reproduce', label: '无法复现', isProblem: null },
      { value: 'as_designed', label: '需求如此', isProblem: false },
      { value: 'transferred', label: '已转其他团队', isProblem: null },
    ],
    problemPatterns: [
      {
        value: 'memory_leak',
        label: '内存泄露',
        moduleCode: '',
        issueTypeId: 'performance_issue',
        isProblem: true,
        rootCauseType: 'code_defect',
        resolutionCode: 'fixed',
        description: '进程内存持续增长、未释放或最终 OOM 的问题模式。',
        positiveExamples: ['内存泄露', '内存泄漏', 'memory leak', 'OOM'],
        negativeExamples: ['单次内存高峰', '磁盘空间不足'],
        enabled: true,
      },
      {
        value: 'coupon_280_paper_rule',
        label: '280开头券为纸质券规则说明',
        moduleCode: 'coupon',
        issueTypeId: 'support_consulting',
        isProblem: false,
        rootCauseType: 'requirement_design',
        resolutionCode: 'as_designed',
        description: '用户反馈280开头券不能按电子券处理，实际业务规则定义为纸质券。',
        positiveExamples: ['280开头券', '纸质券', '券规则说明'],
        negativeExamples: ['电子券接口报错', '券配置错误'],
        enabled: true,
      },
    ],
    // 旧分类（category_name）候选清单：AI 分类统计与同步统一提取共用；后端默认值见
    // TicketSyncConfigService.DEFAULT_TICKET_CATEGORY_CANDIDATES（历史硬编码 11 项）。
    categories: [
      '促销', '券', '会员', '取单挂单', 'eservice', 'POS卡死',
      'POS客户端', '现金管理', '销售回传', '日结', '支持类',
    ],
    // AI 返回预设外分类时是否自动加入候选清单（默认否：留空处理，不污染分类维度）。
    autoExpandCategory: false,
  }

  function createDefaultForm() {
    return {
      defaultPullLimit: 50,
      feishuAuth: { appId: '', appSecret: '' },
      bitableCommon: {
        appId: '', appSecret: '', appToken: '', tableId: '', viewId: '',
        pageSize: 500, filterFormula: '',
      },
      externalFieldModel: {
        fields: externalSyncRequiredFieldOptions.map((item) => ({
          fieldName: item.value,
          label: item.label.split(' - ')[1] || item.value,
          required: ['ticketNo', 'description', 'internalPriority', 'ticketVender', 'ticketModle', 'createTime', 'reporterName'].includes(item.value),
          category: 'basic',
          description: '',
        })),
      },
      remoteSync: {
        enabled: false, pullUrl: '', ackUrl: '', consumer: '',
        sourceSystem: 'public', limit: 50, includeClosed: true,
        timeoutSec: 30,
        credentialBindingId: '', origin: '',
      },
      groupPush: {
        enabled: false, sendMode: 'push_config', pushIds: [], appChatIds: [],
        autoPushCondition: '',
        // 圈人规则列表：条件表达式 → targets（固定邮箱/字段）→ fallbacks（兜底），留空走四角色解析。
        mentionRules: [],
        mentionRuleHitStrategy: 'first',
        priorityRoutes: [
          { priorities: ['P1'], pushIds: [], chatIds: [] },
          { priorities: ['P2'], pushIds: [], chatIds: [] },
          { priorities: ['P3', 'P4'], pushIds: [], chatIds: [] },
        ],
        sendAfterExternalSync: false, sendAfterRemotePull: false,
        sendAfterBitablePull: false, sendAfterManualCreate: false,
        sendAfterSnowPull: false, sendAfterSgPull: false,
        template: '', manualTemplate: '',
        aiResultFollowUp: {
          enabled: false, sendOn: 'none', replyInThread: true, template: '',
          noAnchorStrategy: 'skip', oncePerTicket: false,
          messageStyle: 'card', cardFields: [],
        },
      },
      // 群成员同步：定时拉取指定群的成员到本地缓存表，供手动发消息 @ 人下拉查询。
      groupMemberSync: {
        enabled: true,
        chatIds: [],
        detailFetchIntervalSec: 0.05,
        appId: '',
        appSecret: '',
      },
      messageSync: {
        enabled: false, feishuEventEnabled: false, feishuWsEnabled: false,
        feishuWsEncryptKey: '', feishuWsVerificationToken: '',
        allowedChatIds: [], ignoreBotOpenIds: [],
        reconcileLookbackMinutes: 120, reconcileChatIds: [],
        syncFeishuCommentToTicket: true, syncFeishuCommentToBitable: false,
        syncTicketCommentToBitable: false, syncTicketCommentToFeishuThread: false,
        syncBitableNewStepToFeishuThread: false,
        bitableStepReasonField: 'stepReason', bitableTicketNoField: 'ticketNo',
        appendStepReasonFormat: '{date} {user}：{content}',
        cardActionEnabled: false,
        aiCommandEnabled: false,
        aiFreeCommandEnabled: false,
        aiFreeCommandConfig: { providerCode: '', modelName: '', timeoutSec: 60 },
      },
      externalSyncBitable: {
        enabled: false, appId: '', appSecret: '', appToken: '', tableId: '', viewId: '',
      },
      bitablePull: {
        enabled: false, appId: '', appSecret: '', appToken: '', tableId: '', viewId: '',
        pageSize: 200, filterFormula: '',
        sourceSystem: 'feishu_bitable_pull',
        ticketNoField: 'ticketNo', updatedAtField: '', sortField: '',
        includeRecordUrl: true, forceSync: false, fieldMappings: [],
        conflictPolicy: 'skip', skipNumberPrefixes: ['INC', 'SCTASK'],
      },
      // ServiceNow 拉取（snowPull）：tables 与后端 normalize_service_now_pull_tables 保持同构（incident/sc_task 顺序）。
      snowPull: {
        enabled: false, instanceUrl: '', credentialBindingId: '',
        windowMinutes: 30, windowOverlapMultiplier: 3, pageSize: 200,
        conflictPolicy: 'skip', forceSync: false,
        overrideApplyWindow: true,
        priorityMappings: [],
        // 解决时间（resolved_at）终态名单：状态映射结果落在名单内=无需处理补解决时间，
        // 不在名单内清空（reopen）；置空数组=关闭能力（与后端 default_resolved_statuses 同构）
        ...handlingSettings(),
        resolvedStatuses: ['resolved', 'closed', 'rejected', 'non_problem', 'design_as_expected', 'user_misoperation', 'duplicated'],
      commentSync: { enabled: false, includeWorkNotes: false },
      // 附件同步段：SN 附件上传飞书位表附件列（与后端 default_service_now_pull_config.attachmentSync 同构）
      attachmentSync: { enabled: false, bitableField: '(IT)工单附件' },
      // 接单回写段：新建工单把 assigned_to 写回 SN 表示已接单（与后端 default_service_now_ack_write_config 同构）
      // 独立 SLA 刷新及未指派状态事件：默认、回显、保存均显式保留完整键。
      resolutionSla: {
        enabled: false, dryRun: true, batchSize: 50, maxTickets: 500,
        slaNameKeywords: ['Resolution'], bitableField: 'Resolution Business Time Left',
        dueAtBitableField: '',
        // 字段→位表列映射清单（旧 bitableField/dueAtBitableField 仍兼容生效）
        writebackFields: [],
      },
      ackWrite: {
        enabled: false,
        dryRun: true,
        writeCredentialBindingId: '',
        assignTo: '',
        assignToIsDisplayValue: false,
        retryAttempts: 2,
        recoveryEnabled: true,
        recoveryBatchSize: 50,
        recoveryMaxAttempts: 5,
        recoveryIntervalSeconds: 300,
      },
      // 对账段：按工单号反查 SN 真实状态回刷失联工单（与后端 default_service_now_reconcile_config 同构）
      reconcile: {
        enabled: false,
        dryRun: true,
        candidateStatuses: [
          'pending', 'processing', 'handle_one', 'pending_one', 'processing_one',
          'processing_two', 'wait_dev', 'dev_done', 'wait_release', 'wait_verify', 'wait_user',
        ],
        missingStatus: 'wait_user',
        batchSize: 50,
        terminalStatuses: ['closed', 'rejected'],
        maxCandidates: 500,
        terminalRecheckHours: 24,
        minAgeMinutes: 30,
        legacyEnabled: true,
        legacyFinalStatuses: ['closed'],
      },
      // 回写段：SN 同步变更反向回写多维表格，查到更新/查不到新增（与后端 default_service_now_bitable_writeback_config 同构）
      bitableWriteback: {
        enabled: false,
        dryRun: true,
        appId: '',
        appSecret: '',
        appToken: '',
        tableId: '',
        condition: '',
        lookup: { mode: 'field_match', bitableField: '工单编号', ticketField: 'ticket_no' },
        createWhenMissing: true,
        fieldMappings: [],
      },
      // 模块回填段：定时任务从多维表格反查"系统模块"列回填 SN 单（与后端 default_service_now_bitable_module_backfill_config 同构）；
      // overrideExisting 覆盖模式（默认关）：开启后表格模块覆盖系统已有模块（旧值留痕），关闭只补空；
      // pushAfterBackfill（默认关）：模块实际变化后联动自动群推送（沿用现有推送条件与发送一次去重）
      bitableModuleBackfill: {
        enabled: false,
        dryRun: true,
        appToken: '',
        tableId: '',
        ticketNoField: '(IT)SNow工单号_TICKET_NO',
        moduleField: '系统模块',
        maxTicketsPerRun: 100,
        replayAssignment: true,
        overrideExisting: false,
        pushAfterBackfill: false,
      },
      tables: [
          { table: 'incident', enabled: true, queryOverride: '', fieldMappings: [], requiredFields: [] },
          { table: 'sc_task', enabled: false, queryOverride: '', fieldMappings: [], requiredFields: [] },
        ],
      },
      // SG 工单拉取（sgPull）：与后端 default_sg_otrs_pull_config 同构；字段映射/回写与 SN 拉取同模式。
      sgPull: {
        enabled: false,
        dryRun: true,
        host: 'helpdesk.css1983.com',
        credentialBindingId: '',
        timeoutSec: 30,
        maxTickets: 50,
        windowMinutes: 30,
        windowOverlapMultiplier: 3,
        disableTimeWindow: false,
        reconcileEnabled: false,
        reconcileLimit: 50,
        searchStates: [],
        // 队列白名单（逗号分隔输入框文本 + 数组两形态）：空=全部队列；与后端 searchQueues 同构
        searchQueues: [],
        searchQueuesText: '',
        maxRetries: 3,
        retryDelaySec: 2,
        conflictPolicy: 'skip',
        fieldMappings: [],
        attachmentMode: 'auto',
        // 解决时间（resolved_at）终态名单：与 snowPull.resolvedStatuses 同构，SG 侧独立可配
        ...handlingSettings(),
        resolvedStatuses: ['resolved', 'closed', 'rejected', 'non_problem', 'design_as_expected', 'user_misoperation', 'duplicated'],
        bitableWriteback: {
          enabled: false,
          dryRun: true,
          appId: '',
          appSecret: '',
          appToken: '',
          tableId: '',
          condition: '',
          lookup: { mode: 'field_match', bitableField: '工单编号', ticketField: 'ticket_no' },
          createWhenMissing: true,
          fieldMappings: [],
        },
      },
      // 工单→人员映射（ticketAssignments）：规则行含 UI 辅助字段 mode（user/email），保存时剥离。
      internalStatusPolicy: {
        snow_pull: 'event_driven', sg_pull: 'event_driven', initialMode: 'map',
        defaultStatus: 'handle_one', reentryEnabled: true, reentryStatus: 'handle_one', rules: []
      },
      ticketAssignments: {
        enabled: false,
        rolePolicies: assignmentPolicies(),
        notifyOnAssign: false,
        createThreadIfMissing: false,
        notificationChatIds: [],
        template: '',
        rules: [],
      },
      // 工单字段归属规则（ticketFieldRules）：条件命中写 projectId/moduleId/ticketStore，优先于关键词映射链。
      ticketFieldRules: {
        enabled: false,
        rules: [],
      },
      personReminder: {
        enabled: false, sendMode: 'push_config', dataSource: 'bitable',
        pushIds: [], appId: '', appSecret: '',
        feishuAppId: '', feishuAppSecret: '',
        appToken: '', tableId: '', viewId: '', filterFormula: '',
        personField: '', timeField: '', thresholdMinutes: 30,
        messageTemplate: '', maxRowsPerPerson: 20, rowsMarkdownTemplate: '', pageSize: 500,
        // 收件人圈定模式：person=按数据人员字段聚合；rule=按 receiverRules 条件圈收件人。
        circleMode: 'person',
        receiverRules: [],
        receivers: [],
      },
      summaryReport: {
        enabled: false, sendMode: 'push_config', dataSource: 'local',
        pushIds: [], appChatIds: [], appId: '', appSecret: '',
        timeField: 'create_time', appToken: '', tableId: '', viewId: '', filterFormula: '',
        statusField: '状态', categoryField: '分类', priorityField: '优先级',
        bitableTimeField: '', pageSize: 500,
        aiEnabled: false, aiProviderCode: '', aiModelName: '', aiPromptCode: '',
        windowMinutes: 60, endDelayMinutes: 0,
        startTime: '', endTime: '', includeClosed: true, messageTemplate: '',
      },
      // 版本登记对账：对比工单预计修复版本与多维表格 CR/IN/Jira 登记列，未登记则通知收件人。
      versionRegistrationCheck: {
        enabled: false, sendMode: 'feishu_app', pushIds: [], appId: '', appSecret: '',
        spaceUrl: '', tableId: '', viewId: '', crField: '', versionField: '',
        versionKeys: [], excludedStatuses: [],
        minVersion: '', maxVersion: '', pageSize: 500,
        receivers: [], messageTemplate: '', rowTemplate: '', mismatchRowTemplate: '', maxRowsInMessage: 100,
      },
      projectMappings: [],
      moduleMappings: [],
      // 模块映射未命中时保留原始文本（默认 true=现状行为；false 留空待人工/回填补齐）
      moduleNameKeepRawOnMiss: true,
      vendorMappings: [],
      storeMappings: [],
      statusMappings: [],
      assigneeMappings: [],
      posPatterns: [],
      scoPatterns: [],
      versionPatterns: [],
      logPullDefaults: {
        environment: '',
        commandDataType: 1, fileMaxSize: 500, zipMaxSize: 500,
        storageMode: 'local', rangeBeforeMinutes: 10, rangeAfterMinutes: 10,
        autoAiEnabled: false, aiAgentCode: '', aiProviderCode: '',
        aiMcpEnabled: false,
        mcpPosPullMaxPerTask: 20,
        autoCreateRepoMapping: false,
        autoCreateRepoMappingMaxPerProject: 3,
        autoAiAnalysisCondition: { analysisMode: 'always', statusFilterEnabled: false, statusCodes: [] },
        autoLogPullStopCondition: { enabled: false, statusCodes: [], cancelActiveRecords: true },
      },
      promptTemplates: { classificationHint: '' },
      aiClassification: {
        enabled: false,
        runOnExternalSync: false,
        runOnRemotePull: false,
        runOnManualCreate: false,
      runOnBitablePull: false,
      runOnSnowPull: false,
      runOnSgPull: false,
      runOnStatusChange: false,
        statusChangeTriggerStatuses: [],
        statusChangeForceReclassify: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_stat_classify_default',
        timeoutSec: 90,
        moduleOptions: [],
        // AI 模块回填置信度阈值默认 0.8（低于该值 AI moduleName 不回填，0=不限制）
        moduleConfidenceThreshold: 0.8,
      },
      aiSyncExtract: {
        externalPushEnabled: false,
        remotePullEnabled: false,
        bitablePullEnabled: false,
        snowPullEnabled: false,
        sgPullEnabled: false,
        manualCreateEnabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_sync_extract_default',
        extractFields: ['storeName', 'posNo', 'scoNo', 'logDate', 'versionKey'],
        timeoutSec: 90,
      },
      translateConfig: {
        enabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_translate_default',
        translateOnExternalSync: true,
        translateOnRemotePull: true,
        translateOnBitablePull: true,
        translateOnManualCreate: false,
        translateOnSnowPull: false,
        translateOnSgPull: false,
        timeoutSec: 90,
      },
      titleSummaryConfig: {
        enabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_title_summary_default',
        timeoutSec: 90,
      },
      statusSummaryConfig: {
        enabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_status_summary_default',
        runOnStatusChange: true,
        statusChangeTriggerStatuses: ['closed'],
        regenerateOnReTrigger: true,
        maxInputChars: 12000,
        timeoutSec: 90,
      },
      knowledgeConfig: {
        enabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_knowledge_extract_default',
        timeoutSec: 90,
      },
      // 工单附件识别（AI图片信息识别一期）：主开关/Provider/注入三开关/上限与MIME白名单
      imageRecognizeConfig: {
        enabled: false,
        providerCode: '',
        modelName: '',
        promptCode: 'ticket_image_recognize_default',
        timeoutSec: 120,
        recognizeOnIngest: false,
        injectIntoSyncExtract: true,
        injectIntoClassification: true,
        injectIntoAnalysis: true,
        maxImagesPerTicket: 5,
        maxImageBytes: 5242880,
        allowedMimeTypes: ['image/png', 'image/jpeg', 'image/webp', 'image/gif'],
      },
      // 门店级联提取（2026-12-03 松绑定案）：精确查表未命中时按四级联口径补位
      storeExtractionConfig: {
        enabled: false,
        tail3Enabled: true,
        reporterCandidatesEnabled: true,
        imageStoreCandidatesEnabled: true,
        maxCandidates: 8,
      },
      automationConfig: {
        autoIdentifyOnExternalSync: false,
        autoIdentifyOnRemotePull: false,
        autoIdentifyOnBitablePull: true,
        autoIdentifyOnManualCreate: false,
        autoIdentifyOnSnowPull: false,
        autoIdentifyOnSgPull: false,
        autoLogPullOnExternalSync: false,
        autoLogPullOnRemotePull: false,
        autoLogPullOnBitablePull: false,
        autoLogPullOnManualCreate: false,
        autoLogPullOnSnowPull: false,
        autoLogPullOnSgPull: false,
        autoAiAnalysisOnExternalSync: false,
        autoAiAnalysisOnRemotePull: false,
        autoAiAnalysisOnBitablePull: false,
        autoAiAnalysisOnManualCreate: false,
        autoAiAnalysisOnSnowPull: false,
        autoAiAnalysisOnSgPull: false,
      },
      automationNotification: {
        enabled: false,
        pushIds: [],
        success: { push: true },
        failed: { push: true },
        messageTemplate: '',
      },
      automationScope: {
        enabled: false,
        moduleIds: [],
        moduleCodes: [],
        moduleNameIncludes: [],
        applyToStatisticsDefault: true,
      },
      statClassification: normalizeStatClassificationConfig(),
      externalClassificationMappings: [],
      statisticFieldKeys: ['issueTypeId', 'isProblem', 'status', 'rootCauseType', 'resolutionCode'],
      customTrendMetrics: [],
      customStatisticsProfiles: [],
      externalSyncRequiredFields: [
        'ticketNo', 'description', 'internalPriority', 'ticketVender',
        'ticketModle', 'createTime', 'reporterName',
      ],
    }
  }

  const form = reactive(createDefaultForm())

  // === 规范化辅助函数 ===

  function normalizeArray(value, fallback = []) {
    if (Array.isArray(value)) return value
    if (typeof value === 'string' && value.trim()) {
      try { const parsed = JSON.parse(value); return Array.isArray(parsed) ? parsed : fallback }
      catch (e) { return fallback }
    }
    return fallback
  }

  function normalizeDateTimeText(value) {
    const text = String(value || '').trim()
    if (!text) {
      return ''
    }
    const normalized = text.replace('T', ' ')
    const fullMatch = normalized.match(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/)
    if (fullMatch?.[0]) {
      return fullMatch[0]
    }
    const minuteMatch = normalized.match(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}/)
    if (minuteMatch?.[0]) {
      return `${minuteMatch[0]}:00`
    }
    return text
  }

  function applyLogPullDefaultsConfig(payload = {}) {
    const logPullDefaults = payload || {}
    form.logPullDefaults = {
      environment: String(logPullDefaults.environment || '').trim(),
      commandDataType: Number(logPullDefaults.commandDataType || 1),
      fileMaxSize: Number(logPullDefaults.fileMaxSize || 500),
      zipMaxSize: Number(logPullDefaults.zipMaxSize || 500),
      storageMode: logPullDefaults.storageMode || 'local',
      rangeBeforeMinutes: Number(logPullDefaults.rangeBeforeMinutes || 10),
      rangeAfterMinutes: Number(logPullDefaults.rangeAfterMinutes || 10),
      autoAiEnabled: Boolean(logPullDefaults.autoAiEnabled),
      aiMcpEnabled: Boolean(logPullDefaults.aiMcpEnabled),
      mcpPosPullMaxPerTask: Number(logPullDefaults.mcpPosPullMaxPerTask || 20),
      autoCreateRepoMapping: Boolean(logPullDefaults.autoCreateRepoMapping),
      autoCreateRepoMappingMaxPerProject: Number(logPullDefaults.autoCreateRepoMappingMaxPerProject || 3),
      aiAgentCode: logPullDefaults.aiAgentCode || '',
      aiProviderCode: logPullDefaults.aiProviderCode || '',
      autoAiAnalysisCondition: {
        analysisMode: ['always', 'not_successful'].includes(
          String(logPullDefaults.autoAiAnalysisCondition?.analysisMode || '').trim()
        )
          ? String(logPullDefaults.autoAiAnalysisCondition.analysisMode).trim()
          : 'always',
        statusFilterEnabled: Boolean(logPullDefaults.autoAiAnalysisCondition?.statusFilterEnabled),
        statusCodes: Array.isArray(logPullDefaults.autoAiAnalysisCondition?.statusCodes)
          ? Array.from(
              new Set(
                logPullDefaults.autoAiAnalysisCondition.statusCodes
                  .map((item) => String(item || '').trim())
                  .filter(Boolean)
              )
            )
          : [],
      },
      autoLogPullStopCondition: {
        enabled: Boolean(logPullDefaults.autoLogPullStopCondition?.enabled),
        statusCodes: Array.isArray(logPullDefaults.autoLogPullStopCondition?.statusCodes)
          ? Array.from(
              new Set(
                logPullDefaults.autoLogPullStopCondition.statusCodes
                  .map((item) => String(item || '').trim())
                  .filter(Boolean)
              )
            )
          : [],
        cancelActiveRecords: Boolean(logPullDefaults.autoLogPullStopCondition?.cancelActiveRecords ?? true),
      },
    }
  }

  function normalizeWorkflowStatusOptions(statuses = []) {
    if (!Array.isArray(statuses)) return []
    return statuses
      .map((item) => {
        const value = String(item.code || item.value || '').trim()
        const label = String(item.name || item.label || value).trim()
        return value ? { value, label: label || value } : null
      })
      .filter(Boolean)
  }

  function normalizeStatOptionRows(value, fallback = [], allowProblemFlag = false) {
    const sourceRows = Array.isArray(value) ? value : fallback
    const seenValues = new Set()
    const rows = []
    sourceRows.forEach((item) => {
      const optionValue = String(item?.value || item?.code || item?.id || '').trim()
      const optionLabel = String(item?.label || item?.name || optionValue).trim()
      if (!optionValue || seenValues.has(optionValue)) return
      const row = { value: optionValue, label: optionLabel || optionValue }
      if (allowProblemFlag) {
        row.isProblem = typeof item?.isProblem === 'boolean' ? item.isProblem : null
      }
      const remark = String(item?.remark || '').trim()
      if (remark) row.remark = remark
      ;[
        'moduleCode', 'issueTypeId', 'rootCauseType', 'resolutionCode',
        'description', 'positiveExamples', 'negativeExamples', 'enabled',
      ].forEach((key) => {
        if (Object.prototype.hasOwnProperty.call(item || {}, key)) {
          row[key] = item[key]
        }
      })
      rows.push(row)
      seenValues.add(optionValue)
    })
    return rows.length ? rows : fallback.map((item) => ({ ...item }))
  }

  function normalizeStatClassificationConfig(value = {}) {
    const source = value && typeof value === 'object' ? value : {}
    return {
      issueTypes: normalizeStatOptionRows(source.issueTypes, defaultStatClassification.issueTypes, true),
      rootCauseTypes: normalizeStatOptionRows(source.rootCauseTypes, defaultStatClassification.rootCauseTypes),
      solutionTypes: normalizeStatOptionRows(source.solutionTypes, defaultStatClassification.solutionTypes),
      resolutions: normalizeStatOptionRows(source.resolutions, defaultStatClassification.resolutions, true),
      problemPatterns: normalizeStatOptionRows(source.problemPatterns, defaultStatClassification.problemPatterns, true),
      // 旧分类候选清单：纯字符串数组，去空保序；空/非法时回退默认清单（与后端归一化口径一致）。
      categories: normalizeCategoryCandidates(source.categories),
      autoExpandCategory: Boolean(source.autoExpandCategory),
    }
  }

  function normalizeCategoryCandidates(value) {
    if (!Array.isArray(value)) {
      return [...defaultStatClassification.categories]
    }
    const seen = new Set()
    const result = []
    for (const item of value) {
      const text = String(item || '').trim()
      if (!text || seen.has(text)) continue
      seen.add(text)
      result.push(text)
    }
    return result.length ? result : [...defaultStatClassification.categories]
  }

  function parseJsonArray(text, fallback = []) {
    if (!String(text || '').trim()) {
      return fallback
    }
    try {
      const parsed = JSON.parse(text)
      return Array.isArray(parsed) ? parsed : fallback
    } catch (error) {
      throw new Error(i18n.global.t('ticketSyncPanels.config.jsonArrayInvalid'))
    }
  }

  // === Config load ===

  function applyConfig(payload) {
    form.defaultPullLimit = Number(payload.defaultPullLimit || 50)
    form.statClassification = normalizeStatClassificationConfig(payload.statClassification)
    form.externalClassificationMappings = Array.isArray(payload.externalClassificationMappings) ? payload.externalClassificationMappings : []
    form.statisticFieldKeys = Array.isArray(payload.statisticFieldKeys) ? payload.statisticFieldKeys : []
    form.customTrendMetrics = Array.isArray(payload.customTrendMetrics) ? payload.customTrendMetrics : []
    form.customStatisticsProfiles = Array.isArray(payload.customStatisticsProfiles)
      ? payload.customStatisticsProfiles.map((profile) => ({
          profileCode: String(profile?.profileCode || ''),
          label: String(profile?.label || ''),
          enabled: profile?.enabled !== false,
          timeField: profile?.timeField || 'submitTime',
          timeRange: {
            mode: profile?.timeRange?.mode || 'today',
            rollingDays: Number(profile?.timeRange?.rollingDays || 1),
            startTime: profile?.timeRange?.startTime || '',
            endTime: profile?.timeRange?.endTime || '',
          },
          scope: {
            projectIds: Array.isArray(profile?.scope?.projectIds) ? profile.scope.projectIds.map(String) : [],
            moduleIds: Array.isArray(profile?.scope?.moduleIds) ? profile.scope.moduleIds.map(String) : [],
            moduleCodes: Array.isArray(profile?.scope?.moduleCodes) ? profile.scope.moduleCodes : [],
            issueTypeIds: Array.isArray(profile?.scope?.issueTypeIds) ? profile.scope.issueTypeIds : [],
            problemPatternCodes: Array.isArray(profile?.scope?.problemPatternCodes) ? profile.scope.problemPatternCodes : [],
          },
          grouping: {
            mode: profile?.grouping?.mode === 'rules' ? 'rules' : 'field',
            sourceField: profile?.grouping?.sourceField || 'status',
            overlapMode: profile?.grouping?.overlapMode || 'allow',
            includeUnmatched: profile?.grouping?.includeUnmatched !== false,
            groups: Array.isArray(profile?.grouping?.groups) ? profile.grouping.groups : [],
          },
          notification: {
            enabled: Boolean(profile?.notification?.enabled),
            sendMode: profile?.notification?.sendMode || 'push_config',
            pushIds: Array.isArray(profile?.notification?.pushIds) ? profile.notification.pushIds.map(Number) : [],
            appChatIds: Array.isArray(profile?.notification?.appChatIds) ? profile.notification.appChatIds : [],
            appId: profile?.notification?.appId || '',
            appSecret: profile?.notification?.appSecret || '',
            messageFormat: profile?.notification?.messageFormat || 'text',
            messageTemplate: profile?.notification?.messageTemplate || '',
            includeTopTickets: Boolean(profile?.notification?.includeTopTickets),
            topTicketLimit: Number(profile?.notification?.topTicketLimit || 10),
          },
        }))
      : []

    const feishuAuth = payload.feishuAuth || {}
    form.feishuAuth = {
      appId: feishuAuth.appId || '',
      appSecret: feishuAuth.appSecret || '',
    }

    const bitableCommon = payload.bitableCommon || {}
    form.bitableCommon = {
      appId: bitableCommon.appId || '',
      appSecret: bitableCommon.appSecret || '',
      appToken: bitableCommon.appToken || '',
      tableId: bitableCommon.tableId || '',
      viewId: bitableCommon.viewId || '',
      pageSize: Number(bitableCommon.pageSize || 500),
      filterFormula: bitableCommon.filterFormula || '',
    }

    const externalFieldModel = payload.externalFieldModel || {}
    form.externalFieldModel = {
      fields: Array.isArray(externalFieldModel.fields)
        ? externalFieldModel.fields.map((item) => ({
            fieldName: String(item?.fieldName || '').trim(),
            label: String(item?.label || '').trim(),
            required: Boolean(item?.required),
            snowRequired: Boolean(item?.snowRequired),
            sgRequired: Boolean(item?.sgRequired),
            category: String(item?.category || 'custom').trim(),
            description: String(item?.description || '').trim(),
          }))
        : createDefaultForm().externalFieldModel.fields,
    }

    const remoteSync = payload.remoteSync || {}
    form.remoteSync = {
      enabled: Boolean(remoteSync.enabled),
      pullUrl: remoteSync.pullUrl || '',
      ackUrl: remoteSync.ackUrl || '',
      consumer: remoteSync.consumer || '',
      sourceSystem: remoteSync.sourceSystem || 'public',
      limit: Number(remoteSync.limit || 50),
      includeClosed: remoteSync.includeClosed !== false,
      timeoutSec: Number(remoteSync.timeoutSec || 30),
      credentialBindingId: String(remoteSync.credentialBindingId || ''),
      origin: remoteSync.origin || '',
    }

    const externalSyncBitable = payload.externalSyncBitable || {}
    form.externalSyncBitable = {
      enabled: Boolean(externalSyncBitable.enabled),
      appId: externalSyncBitable.appId || '',
      appSecret: externalSyncBitable.appSecret || '',
      appToken: externalSyncBitable.appToken || '',
      tableId: externalSyncBitable.tableId || '',
      viewId: externalSyncBitable.viewId || '',
    }

    const bitablePull = payload.bitablePull || {}
    form.bitablePull = {
      enabled: Boolean(bitablePull.enabled),
      appId: bitablePull.appId || '',
      appSecret: bitablePull.appSecret || '',
      appToken: bitablePull.appToken || '',
      tableId: bitablePull.tableId || '',
      viewId: bitablePull.viewId || '',
      pageSize: Number(bitablePull.pageSize || 200),
      filterFormula: bitablePull.filterFormula || '',
      sourceSystem: bitablePull.sourceSystem || 'feishu_bitable_pull',
      ticketNoField: bitablePull.ticketNoField || 'ticketNo',
      updatedAtField: bitablePull.updatedAtField || '',
      sortField: bitablePull.sortField || '',
      includeRecordUrl: bitablePull.includeRecordUrl !== false,
      forceSync: Boolean(bitablePull.forceSync),
      conflictPolicy: bitablePull.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
      skipNumberPrefixes: Array.isArray(bitablePull.skipNumberPrefixes)
        ? bitablePull.skipNumberPrefixes
            .map((item) => String(item || '').trim().toUpperCase())
            .filter(Boolean)
        : ['INC', 'SCTASK'],
      fieldMappings: Array.isArray(bitablePull.fieldMappings)
        ? bitablePull.fieldMappings.map((item) => ({
            sourceField: String(item?.sourceField || '').trim(),
            targetField: String(item?.targetField || '').trim(),
            defaultValue: item?.defaultValue ?? '',
            joinSeparator: String(item?.joinSeparator || ',').trim() || ',',
          }))
        : [],
    }

    // ServiceNow 拉取配置回填：优先级映射对象转数组行供表格编辑，tables 按表名对位。
    const snowPull = payload.snowPull || {}
    const snowPriorityRows = Object.entries(snowPull.priorityMappings || {}).map(([code, internal]) => ({
      priorityCode: String(code),
      internalPriority: String(internal || ''),
    }))
    const defaultSnowTables = [
      { table: 'incident', enabled: true, queryOverride: '', fieldMappings: [], requiredFields: [] },
      { table: 'sc_task', enabled: false, queryOverride: '', fieldMappings: [], requiredFields: [] },
    ]
    const snowTablesByTable = {}
    if (Array.isArray(snowPull.tables)) {
      snowPull.tables.forEach((table) => {
        const tableName = String(table?.table || '').trim()
        if (tableName) snowTablesByTable[tableName] = table
      })
    }
    form.snowPull = {
      enabled: Boolean(snowPull.enabled),
      instanceUrl: snowPull.instanceUrl || '',
      credentialBindingId: snowPull.credentialBindingId || '',
      windowMinutes: Number(snowPull.windowMinutes || 30),
      windowOverlapMultiplier: Number(snowPull.windowOverlapMultiplier || 3),
      pageSize: Number(snowPull.pageSize || 200),
      conflictPolicy: snowPull.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
      forceSync: Boolean(snowPull.forceSync),
      overrideApplyWindow: snowPull.overrideApplyWindow !== false,
      priorityMappings: snowPriorityRows,
      // 解决时间终态名单回显（后端归一化后的数组；缺失时按默认终态兜底防旧配置误关能力）
      ...handlingSettings(snowPull),
      resolvedStatuses: Array.isArray(snowPull.resolvedStatuses)
        ? snowPull.resolvedStatuses.map(item => String(item || '').trim()).filter(Boolean)
        : ['resolved', 'closed', 'rejected', 'non_problem', 'design_as_expected', 'user_misoperation', 'duplicated'],
      commentSync: {
        enabled: Boolean(snowPull.commentSync?.enabled),
        includeWorkNotes: Boolean(snowPull.commentSync?.includeWorkNotes),
      },
      // 附件同步段回填：与后端 normalize_service_now_pull_config.attachmentSync 同构
      attachmentSync: {
        enabled: Boolean(snowPull.attachmentSync?.enabled),
        bitableField: String(snowPull.attachmentSync?.bitableField || '(IT)工单附件'),
      },
      resolutionSla: {
        enabled: Boolean(snowPull.resolutionSla?.enabled),
        dryRun: snowPull.resolutionSla?.dryRun !== false,
        batchSize: Number(snowPull.resolutionSla?.batchSize ?? 50),
        maxTickets: Number(snowPull.resolutionSla?.maxTickets ?? 500),
        slaNameKeywords: Array.isArray(snowPull.resolutionSla?.slaNameKeywords)
          ? [...snowPull.resolutionSla.slaNameKeywords] : ['Resolution'],
        bitableField: String(snowPull.resolutionSla?.bitableField ?? 'Resolution Business Time Left'),
        dueAtBitableField: String(snowPull.resolutionSla?.dueAtBitableField ?? ''),
        // 字段→位表列映射清单回显（行结构 {field, bitableField}）
        writebackFields: Array.isArray(snowPull.resolutionSla?.writebackFields)
          ? snowPull.resolutionSla.writebackFields.map(item => ({
              field: String(item?.field ?? '').trim(),
              bitableField: String(item?.bitableField ?? '').trim(),
            })) : [],
      },
      // 接单回写段回填：与后端 normalize_service_now_ack_write_config 同构
      ackWrite: {
        enabled: Boolean(snowPull.ackWrite?.enabled),
        dryRun: snowPull.ackWrite?.dryRun !== false,
        writeCredentialBindingId: String(snowPull.ackWrite?.writeCredentialBindingId || ''),
        assignTo: String(snowPull.ackWrite?.assignTo || ''),
        assignToIsDisplayValue: Boolean(snowPull.ackWrite?.assignToIsDisplayValue),
        retryAttempts: Number(snowPull.ackWrite?.retryAttempts ?? 2),
        recoveryEnabled: snowPull.ackWrite?.recoveryEnabled !== false,
        recoveryBatchSize: Number(snowPull.ackWrite?.recoveryBatchSize ?? 50),
        recoveryMaxAttempts: Number(snowPull.ackWrite?.recoveryMaxAttempts ?? 5),
        recoveryIntervalSeconds: Number(snowPull.ackWrite?.recoveryIntervalSeconds ?? 300),
      },
      // 对账段回填：候选状态/终态名单是字符串码列表（支持扩展状态码，不在基础枚举内）
      reconcile: {
        enabled: Boolean(snowPull.reconcile?.enabled),
        dryRun: snowPull.reconcile?.dryRun !== false,
        candidateStatuses: Array.isArray(snowPull.reconcile?.candidateStatuses)
          ? snowPull.reconcile.candidateStatuses.map((item) => String(item || '').trim()).filter(Boolean)
          : [],
        missingStatus: String(snowPull.reconcile?.missingStatus || '').trim(),
        batchSize: Number(snowPull.reconcile?.batchSize || 50),
        terminalStatuses: Array.isArray(snowPull.reconcile?.terminalStatuses)
          ? [...snowPull.reconcile.terminalStatuses] : ['closed', 'rejected'],
        maxCandidates: Number(snowPull.reconcile?.maxCandidates ?? 500),
        terminalRecheckHours: Number(snowPull.reconcile?.terminalRecheckHours ?? 24),
        minAgeMinutes: Number(snowPull.reconcile?.minAgeMinutes ?? 30),
        legacyEnabled: snowPull.reconcile?.legacyEnabled !== false,
        legacyFinalStatuses: Array.isArray(snowPull.reconcile?.legacyFinalStatuses)
          ? snowPull.reconcile.legacyFinalStatuses.map((item) => String(item || '').trim()).filter(Boolean)
          : [],
      },
      // 回写段回填：lookup/fieldMappings 与后端归一化同构
      bitableWriteback: {
        enabled: Boolean(snowPull.bitableWriteback?.enabled),
        dryRun: snowPull.bitableWriteback?.dryRun !== false,
        appId: String(snowPull.bitableWriteback?.appId || ''),
        appSecret: String(snowPull.bitableWriteback?.appSecret || ''),
        appToken: String(snowPull.bitableWriteback?.appToken || ''),
        tableId: String(snowPull.bitableWriteback?.tableId || ''),
        condition: String(snowPull.bitableWriteback?.condition || ''),
        lookup: {
          mode: snowPull.bitableWriteback?.lookup?.mode === 'record_id' ? 'record_id' : 'field_match',
          bitableField: String(snowPull.bitableWriteback?.lookup?.bitableField || '工单编号'),
          ticketField: String(snowPull.bitableWriteback?.lookup?.ticketField || 'ticket_no'),
        },
        createWhenMissing: snowPull.bitableWriteback?.createWhenMissing !== false,
        fieldMappings: Array.isArray(snowPull.bitableWriteback?.fieldMappings)
          ? snowPull.bitableWriteback.fieldMappings.map((item) => {
              // 后端 valueMap 对象 {内部值: 选项文本} 转 UI 行数组 + 便捷文本列
              const valueMapEntries = Object.entries(item?.valueMap || {}).map(([sourceValue, displayText]) => ({
                sourceValue: String(sourceValue || ''),
                displayText: String(displayText || ''),
              }))
              return {
                bitableField: String(item?.bitableField || '').trim(),
                ticketField: String(item?.ticketField || '').trim(),
                valueType: String(item?.valueType || 'text'),
                valueTypeAuto: false,
                valueMap: valueMapEntries,
                valueMapText: valueMapEntries.map((row) => `${row.sourceValue}=${row.displayText}`).join(','),
                emailField: String(item?.emailField || '').trim(),
                // 超链接显示文本来源内部字段（url 类型专用，如 ticket_no 显示工单号）
                linkText: String(item?.linkText || '').trim(),
                // 仅填空开关（模块列等对端人工维护口径）：目标列已有值时跳过写入
                fillIfEmpty: item?.ticketField === 'resolved_at' || Boolean(item?.fillIfEmpty),
                // 空值清空开关：内部字段无值且目标列有值时清空表格单元格（解决时间 reopen 撤回口径）
                clearWhenEmpty: Boolean(item?.clearWhenEmpty),
              }
            })
          : [],
      },
      // 模块回填段回填：与后端 normalize_service_now_bitable_module_backfill_config 同构（覆盖/推送联动默认关）
      bitableModuleBackfill: {
        enabled: Boolean(snowPull.bitableModuleBackfill?.enabled),
        dryRun: snowPull.bitableModuleBackfill?.dryRun !== false,
        appToken: String(snowPull.bitableModuleBackfill?.appToken || ''),
        tableId: String(snowPull.bitableModuleBackfill?.tableId || ''),
        ticketNoField: String(snowPull.bitableModuleBackfill?.ticketNoField || '(IT)SNow工单号_TICKET_NO'),
        moduleField: String(snowPull.bitableModuleBackfill?.moduleField || '系统模块'),
        maxTicketsPerRun: Number(snowPull.bitableModuleBackfill?.maxTicketsPerRun ?? 100),
        replayAssignment: snowPull.bitableModuleBackfill?.replayAssignment !== false,
        overrideExisting: Boolean(snowPull.bitableModuleBackfill?.overrideExisting),
        pushAfterBackfill: Boolean(snowPull.bitableModuleBackfill?.pushAfterBackfill),
      },
      tables: defaultSnowTables.map((defaultRow) => {
        const row = snowTablesByTable[defaultRow.table] || {}
        return {
          table: defaultRow.table,
          enabled: row.enabled !== undefined ? Boolean(row.enabled) : defaultRow.enabled,
          // 查询覆盖支持多条：后端存列表，UI 用多行文本（一行一条）
          queryOverride: Array.isArray(row.queryOverride)
            ? row.queryOverride.map((item) => String(item || '').trim()).filter(Boolean).join('\n')
            : String(row.queryOverride || '').trim(),
          fieldMappings: Array.isArray(row.fieldMappings)
            ? row.fieldMappings.map((item) => ({
                sourceField: String(item?.sourceField || '').trim(),
                targetField: String(item?.targetField || '').trim(),
              }))
            : [],
          requiredFields: Array.isArray(row.requiredFields) ? row.requiredFields.map((item) => String(item || '').trim()).filter(Boolean) : [],
        }
      }),
    }

    // SG 工单提取回填：与后端 normalize_sg_otrs_pull_config 同构（嵌套段兜底默认值）。
    const sgPull = payload.sgPull || {}
    form.sgPull = {
      enabled: Boolean(sgPull.enabled),
      dryRun: sgPull.dryRun !== false,
      host: String(sgPull.host || 'helpdesk.css1983.com').trim(),
      credentialBindingId: String(sgPull.credentialBindingId || '').trim(),
      timeoutSec: Number(sgPull.timeoutSec || 30),
      maxTickets: Number(sgPull.maxTickets || 50),
      windowMinutes: Number(sgPull.windowMinutes || 30),
      windowOverlapMultiplier: Number(sgPull.windowOverlapMultiplier || 3),
      disableTimeWindow: Boolean(sgPull.disableTimeWindow),
      searchStates: Array.isArray(sgPull.searchStates)
        ? sgPull.searchStates.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      // 便捷文本列（一行一条逗号分隔），保存层解析回数组
      searchStatesText: Array.isArray(sgPull.searchStates)
        ? sgPull.searchStates.map((item) => String(item || '').trim()).filter(Boolean).join(',')
        : '',
      // 队列白名单回显（数组 + 便捷文本双形态，与 searchStates 同口径）
      searchQueues: Array.isArray(sgPull.searchQueues)
        ? sgPull.searchQueues.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      searchQueuesText: Array.isArray(sgPull.searchQueues)
        ? sgPull.searchQueues.map((item) => String(item || '').trim()).filter(Boolean).join(',')
        : '',
      maxRetries: Number(sgPull.maxRetries || 3),
      retryDelaySec: Number(sgPull.retryDelaySec || 2),
      conflictPolicy: sgPull.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
      fieldMappings: Array.isArray(sgPull.fieldMappings)
        ? sgPull.fieldMappings.map((item) => ({
            sourceField: String(item?.sourceField || '').trim(),
            targetField: String(item?.targetField || '').trim(),
          }))
        : [],
      attachmentMode: sgPull.attachmentMode === 'always_upload' ? 'always_upload' : 'auto',
      // 解决时间终态名单回显（后端归一化后的数组；缺失时按默认终态兜底防旧配置误关能力）
      ...handlingSettings(sgPull),
      reconcileEnabled: Boolean(sgPull?.reconcileEnabled),
      reconcileLimit: Number(sgPull?.reconcileLimit || 50),
      resolvedStatuses: Array.isArray(sgPull.resolvedStatuses)
        ? sgPull.resolvedStatuses.map(item => String(item || '').trim()).filter(Boolean)
        : ['resolved', 'closed', 'rejected', 'non_problem', 'design_as_expected', 'user_misoperation', 'duplicated'],
      bitableWriteback: {
        enabled: Boolean(sgPull.bitableWriteback?.enabled),
        dryRun: sgPull.bitableWriteback?.dryRun !== false,
        appId: String(sgPull.bitableWriteback?.appId || ''),
        appSecret: String(sgPull.bitableWriteback?.appSecret || ''),
        appToken: String(sgPull.bitableWriteback?.appToken || ''),
        tableId: String(sgPull.bitableWriteback?.tableId || ''),
        condition: String(sgPull.bitableWriteback?.condition || ''),
        lookup: {
          mode: sgPull.bitableWriteback?.lookup?.mode === 'record_id' ? 'record_id' : 'field_match',
          bitableField: String(sgPull.bitableWriteback?.lookup?.bitableField || '工单编号'),
          ticketField: String(sgPull.bitableWriteback?.lookup?.ticketField || 'ticket_no'),
        },
        createWhenMissing: sgPull.bitableWriteback?.createWhenMissing !== false,
        // 后端 valueMap 对象 {内部值: 选项文本} 转 UI 行数组 + 便捷文本列（SN 回写同款）
        fieldMappings: Array.isArray(sgPull.bitableWriteback?.fieldMappings)
          ? sgPull.bitableWriteback.fieldMappings.map((item) => {
              const valueMapEntries = Object.entries(item?.valueMap || {}).map(([sourceValue, displayText]) => ({
                sourceValue: String(sourceValue || ''),
                displayText: String(displayText || ''),
              }))
              return {
                bitableField: String(item?.bitableField || '').trim(),
                ticketField: String(item?.ticketField || '').trim(),
                valueType: String(item?.valueType || 'text'),
                valueTypeAuto: false,
                valueMap: valueMapEntries,
                valueMapText: valueMapEntries.map((row) => `${row.sourceValue}=${row.displayText}`).join(','),
                emailField: String(item?.emailField || '').trim(),
                // 超链接显示文本来源内部字段（url 类型专用，如 ticket_no 显示工单号）
                linkText: String(item?.linkText || '').trim(),
                // 仅填空开关（模块列等对端人工维护口径）：目标列已有值时跳过写入
                fillIfEmpty: item?.ticketField === 'resolved_at' || Boolean(item?.fillIfEmpty),
                // 空值清空开关：内部字段无值且目标列有值时清空表格单元格（解决时间 reopen 撤回口径）
                clearWhenEmpty: Boolean(item?.clearWhenEmpty),
              }
            })
          : [],
      },
      // SG 模块回填段：复用 SN 模块回填模式（覆盖/推送联动默认关）
      bitableModuleBackfill: {
        enabled: Boolean(sgPull.bitableModuleBackfill?.enabled),
        dryRun: sgPull.bitableModuleBackfill?.dryRun !== false,
        appToken: String(sgPull.bitableModuleBackfill?.appToken || ''),
        tableId: String(sgPull.bitableModuleBackfill?.tableId || ''),
        ticketNoField: String(sgPull.bitableModuleBackfill?.ticketNoField || ''),
        moduleField: String(sgPull.bitableModuleBackfill?.moduleField || '系统模块'),
        maxTicketsPerRun: Number(sgPull.bitableModuleBackfill?.maxTicketsPerRun ?? 100),
        replayAssignment: sgPull.bitableModuleBackfill?.replayAssignment !== false,
        overrideExisting: Boolean(sgPull.bitableModuleBackfill?.overrideExisting),
        pushAfterBackfill: Boolean(sgPull.bitableModuleBackfill?.pushAfterBackfill),
      },
    }

    // 工单→人员映射回填：三角色槽位补 UI 辅助字段 mode（pool=人员池，有 userId 用人员库，否则邮箱模式）。
    form.internalStatusPolicy = payload.internalStatusPolicy || createDefaultForm().internalStatusPolicy
    const ticketAssignments = payload.ticketAssignments || {}
    const normalizeAssignmentSlot = (slot) => {
      // 池形态：展开 members + 阈值/cap/兜底人，另加客户工单状态清单文本列（保存层解析回数组）
      if (slot?.mode === 'pool') {
        const fallbackSlot = slot.fallback && typeof slot.fallback === 'object' ? slot.fallback : {}
        const fallbackUserId = Number(fallbackSlot.userId) || 0
        return {
          mode: 'pool',
          poolMembers: Array.isArray(slot.members) ? slot.members.map((id) => Number(id) || 0).filter(Boolean) : [],
          lowThreshold: Number(slot.lowThreshold) || 0,
          highThreshold: Number(slot.highThreshold) || 0,
          cap: Number(slot.cap) || 0,
          sharedSelection: Boolean(slot.sharedSelection),
          nonTerminalStatuses: Array.isArray(slot.nonTerminalStatuses) ? slot.nonTerminalStatuses.map((item) => String(item || '').trim()).filter(Boolean) : [],
          customerStatusesText: Array.isArray(slot.customerStatuses)
            ? slot.customerStatuses.map((item) => String(item || '').trim()).filter(Boolean).join(',')
            : '',
          fallback: {
            mode: fallbackUserId ? 'user' : 'email',
            userId: fallbackUserId || undefined,
            email: String(fallbackSlot.email || '').trim(),
          },
        }
      }
      const userId = Number(slot?.userId) || 0
      const email = String(slot?.email || '').trim()
      // 静态形态（user/email）也带全池结构 UI 辅助字段：用户切"人员池"时渲染先于 @change 兜底，
      // 槽位缺 fallback/poolMembers 等键会读 undefined 崩渲染（单元格消失），故回填层统一补全
      return {
        ...buildAssignmentSlotDefaults(),
        mode: userId ? 'user' : 'email',
        userId: userId || undefined,
        email,
      }
    }
    form.ticketAssignments = {
      enabled: Boolean(ticketAssignments.enabled),
      rolePolicies: assignmentPolicies(ticketAssignments),
      notifyOnAssign: Boolean(ticketAssignments.notifyOnAssign),
      createThreadIfMissing: Boolean(ticketAssignments.createThreadIfMissing),
      notificationChatIds: Array.isArray(ticketAssignments.notificationChatIds)
        ? ticketAssignments.notificationChatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      template: ticketAssignments.template || '',
      rules: Array.isArray(ticketAssignments.rules)
        ? ticketAssignments.rules.map((rule) => ({
            name: String(rule?.name || '').trim(),
            condition: String(rule?.condition || '').trim(),
            ...(rule?.identitySalt ? { identitySalt: rule.identitySalt } : {}),
            currentAssignee: normalizeAssignmentSlot(rule?.currentAssignee),
            firstLine: normalizeAssignmentSlot(rule?.firstLine),
            internalOwner: normalizeAssignmentSlot(rule?.internalOwner),
          }))
        : [],
    }

    // 工单字段归属规则回填。
    const ticketFieldRules = payload.ticketFieldRules || {}
    form.ticketFieldRules = {
      enabled: Boolean(ticketFieldRules.enabled),
      rules: Array.isArray(ticketFieldRules.rules)
        ? ticketFieldRules.rules.map((rule) => ({
            name: String(rule?.name || '').trim(),
            condition: String(rule?.condition || '').trim(),
            projectId: Number(rule?.assignments?.projectId) || 0,
            moduleId: Number(rule?.assignments?.moduleId) || 0,
            ticketStore: String(rule?.assignments?.ticketStore || '').trim(),
          }))
        : [],
    }

    const groupPush = payload.groupPush || {}
    form.groupPush = {
      enabled: Boolean(groupPush.enabled),
      sendMode: groupPush.sendMode || 'push_config',
      pushIds: Array.isArray(groupPush.pushIds)
        ? groupPush.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
        : [],
      appChatIds: Array.isArray(groupPush.appChatIds)
        ? groupPush.appChatIds.map((item) => String(item).trim()).filter(Boolean)
        : [],
      autoPushCondition: groupPush.autoPushCondition || '',
      // 圈人规则：结构 { name, condition, targets: [{type,value}], fallbacks: [{type,value}] }。
      mentionRules: Array.isArray(groupPush.mentionRules)
        ? groupPush.mentionRules.map((rule) => ({
            name: rule?.name || '',
            condition: rule?.condition || '',
            targets: Array.isArray(rule?.targets)
              ? rule.targets.map((item) => ({ type: item?.type || 'fixed', value: Array.isArray(item?.value) ? item.value : [] }))
              : [],
            fallbacks: Array.isArray(rule?.fallbacks)
              ? rule.fallbacks.map((item) => ({ type: item?.type || 'fixed', value: Array.isArray(item?.value) ? item.value : [] }))
              : [],
          }))
        : [],
      mentionRuleHitStrategy: groupPush.mentionRuleHitStrategy === 'all' ? 'all' : 'first',
      priorityRoutes: Array.isArray(groupPush.priorityRoutes)
        ? groupPush.priorityRoutes.map((route) => ({
            // 条件路由：condition 非空时优先按表达式匹配，priorities 仅作存量兼容。
            condition: route?.condition || '',
            priorities: Array.isArray(route?.priorities)
              ? route.priorities.map((item) => String(item).trim()).filter(Boolean)
              : [],
            pushIds: Array.isArray(route?.pushIds)
              ? route.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
              : [],
            chatIds: Array.isArray(route?.chatIds)
              ? route.chatIds.map((item) => String(item).trim()).filter(Boolean)
              : [],
          }))
        : [],
      sendAfterExternalSync: Boolean(groupPush.sendAfterExternalSync),
      sendAfterRemotePull: Boolean(groupPush.sendAfterRemotePull),
      sendAfterBitablePull: Boolean(groupPush.sendAfterBitablePull),
      sendAfterManualCreate: Boolean(groupPush.sendAfterManualCreate),
      sendAfterSnowPull: Boolean(groupPush.sendAfterSnowPull),
      sendAfterSgPull: Boolean(groupPush.sendAfterSgPull),
      autoPushCondition: groupPush.autoPushCondition || '',
      template: groupPush.template || '',
      manualTemplate: groupPush.manualTemplate || '',
      aiResultFollowUp: {
        enabled: Boolean(groupPush.aiResultFollowUp?.enabled),
        sendOn: groupPush.aiResultFollowUp?.sendOn || 'none',
        replyInThread: groupPush.aiResultFollowUp?.replyInThread !== false,
        template: groupPush.aiResultFollowUp?.template || '',
        noAnchorStrategy: groupPush.aiResultFollowUp?.noAnchorStrategy || 'skip',
        oncePerTicket: Boolean(groupPush.aiResultFollowUp?.oncePerTicket),
        messageStyle: groupPush.aiResultFollowUp?.messageStyle === 'text' ? 'text' : 'card',
        cardFields: Array.isArray(groupPush.aiResultFollowUp?.cardFields)
          ? groupPush.aiResultFollowUp.cardFields
          : [],
      },
    }
    if (!form.groupPush.priorityRoutes.length) {
      form.groupPush.priorityRoutes = [
        { priorities: ['P1'], pushIds: [], chatIds: [] },
        { priorities: ['P2'], pushIds: [], chatIds: [] },
        { priorities: ['P3', 'P4'], pushIds: [], chatIds: [] },
      ]
    }

    const groupMemberSync = payload.groupMemberSync || {}
    form.groupMemberSync = {
      enabled: groupMemberSync.enabled !== false,
      chatIds: Array.isArray(groupMemberSync.chatIds)
        ? groupMemberSync.chatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      detailFetchIntervalSec: Number(groupMemberSync.detailFetchIntervalSec) || 0.05,
      appId: groupMemberSync.appId || '',
      appSecret: groupMemberSync.appSecret || '',
    }

    const messageSync = payload.messageSync || {}
    form.messageSync = {
      enabled: Boolean(messageSync.enabled),
      feishuEventEnabled: Boolean(messageSync.feishuEventEnabled),
      feishuWsEnabled: Boolean(messageSync.feishuWsEnabled),
      feishuWsEncryptKey: messageSync.feishuWsEncryptKey || '',
      feishuWsVerificationToken: messageSync.feishuWsVerificationToken || '',
      allowedChatIds: Array.isArray(messageSync.allowedChatIds)
        ? messageSync.allowedChatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      ignoreBotOpenIds: Array.isArray(messageSync.ignoreBotOpenIds)
        ? messageSync.ignoreBotOpenIds.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      reconcileLookbackMinutes: Number(messageSync.reconcileLookbackMinutes) || 120,
      reconcileChatIds: Array.isArray(messageSync.reconcileChatIds)
        ? messageSync.reconcileChatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      syncFeishuCommentToTicket: messageSync.syncFeishuCommentToTicket !== false,
      syncFeishuCommentToBitable: Boolean(messageSync.syncFeishuCommentToBitable),
      syncTicketCommentToBitable: Boolean(messageSync.syncTicketCommentToBitable),
      syncTicketCommentToFeishuThread: Boolean(messageSync.syncTicketCommentToFeishuThread),
      syncBitableNewStepToFeishuThread: Boolean(messageSync.syncBitableNewStepToFeishuThread),
      bitableStepReasonField: messageSync.bitableStepReasonField || 'stepReason',
      bitableTicketNoField: messageSync.bitableTicketNoField || 'ticketNo',
      appendStepReasonFormat: messageSync.appendStepReasonFormat || '{date} {user}：{content}',
      cardActionEnabled: Boolean(messageSync.cardActionEnabled),
      aiCommandEnabled: Boolean(messageSync.aiCommandEnabled),
      aiFreeCommandEnabled: Boolean(messageSync.aiFreeCommandEnabled),
      aiFreeCommandConfig: {
        providerCode: String(messageSync.aiFreeCommandConfig?.providerCode || '').trim(),
        modelName: String(messageSync.aiFreeCommandConfig?.modelName || '').trim(),
        timeoutSec: Number(messageSync.aiFreeCommandConfig?.timeoutSec) || 60,
      },
    }

    const personReminder = payload.personReminder || {}
    form.personReminder = {
      enabled: Boolean(personReminder.enabled),
      sendMode: personReminder.sendMode || 'push_config',
      dataSource: ['bitable', 'local'].includes(String(personReminder.dataSource || '').trim().toLowerCase())
        ? String(personReminder.dataSource || '').trim().toLowerCase()
        : 'bitable',
      pushIds: Array.isArray(personReminder.pushIds)
        ? personReminder.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
        : [],
      appId: personReminder.appId || '',
      appSecret: personReminder.appSecret || '',
      feishuAppId: personReminder.feishuAppId || '',
      feishuAppSecret: personReminder.feishuAppSecret || '',
      appToken: personReminder.appToken || '',
      tableId: personReminder.tableId || '',
      viewId: personReminder.viewId || '',
      filterFormula: personReminder.filterFormula || '',
      personField: personReminder.personField || '',
      timeField: personReminder.timeField || '',
      thresholdMinutes: Number(personReminder.thresholdMinutes || 30),
      messageTemplate: personReminder.messageTemplate || '',
      rowsMarkdownTemplate: personReminder.rowsMarkdownTemplate || '',
      maxRowsPerPerson: Number(personReminder.maxRowsPerPerson || 20),
      pageSize: Number(personReminder.pageSize || 500),
      // 收件人圈定：person=按数据人员字段聚合（默认）；rule=按 receiverRules 条件圈收件人。
      circleMode: personReminder.circleMode === 'rule' ? 'rule' : 'person',
      receiverRules: Array.isArray(personReminder.receiverRules)
        ? personReminder.receiverRules.map((rule) => ({
            name: rule?.name || '',
            condition: rule?.condition || '',
            targets: Array.isArray(rule?.targets)
              ? rule.targets.map((item) => ({ type: item?.type || 'fixed', value: Array.isArray(item?.value) ? item.value : [] }))
              : [],
            fallbacks: Array.isArray(rule?.fallbacks)
              ? rule.fallbacks.map((item) => ({ type: item?.type || 'fixed', value: Array.isArray(item?.value) ? item.value : [] }))
              : [],
          }))
        : [],
      receivers: Array.isArray(personReminder.receivers)
        ? personReminder.receivers.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
    }

    const summaryReport = payload.summaryReport || {}
    form.summaryReport = {
      enabled: Boolean(summaryReport.enabled),
      sendMode: summaryReport.sendMode || 'push_config',
      dataSource: ['bitable', 'local'].includes(String(summaryReport.dataSource || '').trim().toLowerCase())
        ? String(summaryReport.dataSource || '').trim().toLowerCase()
        : 'local',
      pushIds: Array.isArray(summaryReport.pushIds)
        ? summaryReport.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
        : [],
      appChatIds: Array.isArray(summaryReport.appChatIds)
        ? summaryReport.appChatIds.map((item) => String(item).trim()).filter(Boolean)
        : [],
      appId: summaryReport.appId || '',
      appSecret: summaryReport.appSecret || '',
      timeField: summaryReport.timeField || 'create_time',
      appToken: summaryReport.appToken || '',
      tableId: summaryReport.tableId || '',
      viewId: summaryReport.viewId || '',
      filterFormula: summaryReport.filterFormula || '',
      statusField: summaryReport.statusField || '状态',
      categoryField: summaryReport.categoryField || '分类',
      priorityField: summaryReport.priorityField || '优先级',
      bitableTimeField: summaryReport.bitableTimeField || '',
      pageSize: Number(summaryReport.pageSize || 500),
      aiEnabled: Boolean(summaryReport.aiEnabled),
      aiProviderCode: summaryReport.aiProviderCode || '',
      aiModelName: summaryReport.aiModelName || '',
      aiPromptCode: summaryReport.aiPromptCode || '',
      windowMinutes: Number(summaryReport.windowMinutes || 60),
      endDelayMinutes: Number(summaryReport.endDelayMinutes || 0),
      startTime: summaryReport.startTime || '',
      endTime: summaryReport.endTime || '',
      includeClosed: summaryReport.includeClosed !== false,
      messageTemplate: summaryReport.messageTemplate || '',
    }

    const versionRegistrationCheck = payload.versionRegistrationCheck || {}
    form.versionRegistrationCheck = {
      enabled: Boolean(versionRegistrationCheck.enabled),
      sendMode: versionRegistrationCheck.sendMode || 'feishu_app',
      pushIds: Array.isArray(versionRegistrationCheck.pushIds)
        ? versionRegistrationCheck.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
        : [],
      appId: versionRegistrationCheck.appId || '',
      appSecret: versionRegistrationCheck.appSecret || '',
      spaceUrl: versionRegistrationCheck.spaceUrl || '',
      tableId: versionRegistrationCheck.tableId || '',
      viewId: versionRegistrationCheck.viewId || '',
      crField: versionRegistrationCheck.crField || '',
      versionField: versionRegistrationCheck.versionField || '',
      versionKeys: Array.isArray(versionRegistrationCheck.versionKeys)
        ? versionRegistrationCheck.versionKeys.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      excludedStatuses: Array.isArray(versionRegistrationCheck.excludedStatuses)
        ? versionRegistrationCheck.excludedStatuses.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      minVersion: versionRegistrationCheck.minVersion || '',
      maxVersion: versionRegistrationCheck.maxVersion || '',
      pageSize: Number(versionRegistrationCheck.pageSize || 500),
      receivers: Array.isArray(versionRegistrationCheck.receivers)
        ? versionRegistrationCheck.receivers.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      messageTemplate: versionRegistrationCheck.messageTemplate || '',
      rowTemplate: versionRegistrationCheck.rowTemplate || '',
      mismatchRowTemplate: versionRegistrationCheck.mismatchRowTemplate || '',
      maxRowsInMessage: Number(versionRegistrationCheck.maxRowsInMessage || 100),
    }

    const aiClassification = payload.aiClassification || {}
    form.aiClassification = {
      enabled: Boolean(aiClassification.enabled),
      runOnExternalSync: Boolean(aiClassification.runOnExternalSync),
      runOnRemotePull: Boolean(aiClassification.runOnRemotePull),
      runOnManualCreate: Boolean(aiClassification.runOnManualCreate),
      runOnBitablePull: Boolean(aiClassification.runOnBitablePull),
      runOnSnowPull: Boolean(aiClassification.runOnSnowPull),
      runOnSgPull: Boolean(aiClassification.runOnSgPull),
      runOnStatusChange: Boolean(aiClassification.runOnStatusChange),
      statusChangeTriggerStatuses: Array.isArray(aiClassification.statusChangeTriggerStatuses)
        ? aiClassification.statusChangeTriggerStatuses.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      statusChangeForceReclassify: Boolean(aiClassification.statusChangeForceReclassify),
      providerCode: aiClassification.providerCode || '',
      modelName: aiClassification.modelName || '',
      promptCode: aiClassification.promptCode || 'ticket_stat_classify_default',
      timeoutSec: Number(aiClassification.timeoutSec) > 0 ? Number(aiClassification.timeoutSec) : 90,
      moduleOptions: Array.isArray(aiClassification.moduleOptions)
        ? aiClassification.moduleOptions.map((item) => String(item || '').trim()).filter(Boolean)
        : [],
      // AI 模块回填置信度阈值（0~1）：低于阈值的 AI moduleName 不回填；0/空=不限制
      moduleConfidenceThreshold: normalizeModuleConfidenceThreshold(aiClassification.moduleConfidenceThreshold),
    }

    const aiSyncExtract = payload.aiSyncExtract || {}
    form.aiSyncExtract = {
      externalPushEnabled: Boolean(aiSyncExtract.externalPushEnabled),
      remotePullEnabled: Boolean(aiSyncExtract.remotePullEnabled),
      bitablePullEnabled: Boolean(aiSyncExtract.bitablePullEnabled),
      snowPullEnabled: Boolean(aiSyncExtract.snowPullEnabled),
      sgPullEnabled: Boolean(aiSyncExtract.sgPullEnabled),
      manualCreateEnabled: Boolean(aiSyncExtract.manualCreateEnabled),
      providerCode: aiSyncExtract.providerCode || '',
      modelName: aiSyncExtract.modelName || '',
      promptCode: aiSyncExtract.promptCode || 'ticket_sync_extract_default',
      extractFields: Array.isArray(aiSyncExtract.extractFields)
        ? aiSyncExtract.extractFields.map((item) => String(item || '').trim()).filter(Boolean)
        : ['storeName', 'posNo', 'scoNo', 'logDate', 'versionKey'],
      timeoutSec: Number(aiSyncExtract.timeoutSec) > 0 ? Number(aiSyncExtract.timeoutSec) : 90,
    }

    const translateConfig = payload.translateConfig || {}
    form.translateConfig = {
      enabled: Boolean(translateConfig.enabled),
      providerCode: translateConfig.providerCode || '',
      modelName: translateConfig.modelName || '',
      promptCode: translateConfig.promptCode || 'ticket_translate_default',
      translateOnExternalSync: translateConfig.translateOnExternalSync !== false,
      translateOnRemotePull: translateConfig.translateOnRemotePull !== false,
      translateOnBitablePull: translateConfig.translateOnBitablePull !== false,
      translateOnManualCreate: Boolean(translateConfig.translateOnManualCreate),
      translateOnSnowPull: Boolean(translateConfig.translateOnSnowPull),
      translateOnSgPull: Boolean(translateConfig.translateOnSgPull),
      timeoutSec: Number(translateConfig.timeoutSec) > 0 ? Number(translateConfig.timeoutSec) : 90,
    }

    const titleSummaryConfig = payload.titleSummaryConfig || {}
    form.titleSummaryConfig = {
      enabled: Boolean(titleSummaryConfig.enabled),
      providerCode: titleSummaryConfig.providerCode || '',
      modelName: titleSummaryConfig.modelName || '',
      promptCode: titleSummaryConfig.promptCode || 'ticket_title_summary_default',
      timeoutSec: Number(titleSummaryConfig.timeoutSec) > 0 ? Number(titleSummaryConfig.timeoutSec) : 90,
    }

    const knowledgeConfig = payload.knowledgeConfig || {}
    form.knowledgeConfig = {
      enabled: Boolean(knowledgeConfig.enabled),
      providerCode: knowledgeConfig.providerCode || '',
      modelName: knowledgeConfig.modelName || '',
      promptCode: knowledgeConfig.promptCode || 'ticket_knowledge_extract_default',
      timeoutSec: Number(knowledgeConfig.timeoutSec) > 0 ? Number(knowledgeConfig.timeoutSec) : 90,
    }

    const imageRecognizeConfig = payload.imageRecognizeConfig || {}
    form.imageRecognizeConfig = {
      enabled: Boolean(imageRecognizeConfig.enabled),
      providerCode: imageRecognizeConfig.providerCode || '',
      modelName: imageRecognizeConfig.modelName || '',
      promptCode: imageRecognizeConfig.promptCode || 'ticket_image_recognize_default',
      timeoutSec: Number(imageRecognizeConfig.timeoutSec) > 0 ? Number(imageRecognizeConfig.timeoutSec) : 120,
      recognizeOnIngest: Boolean(imageRecognizeConfig.recognizeOnIngest),
      injectIntoSyncExtract: imageRecognizeConfig.injectIntoSyncExtract !== false,
      injectIntoClassification: imageRecognizeConfig.injectIntoClassification !== false,
      injectIntoAnalysis: imageRecognizeConfig.injectIntoAnalysis !== false,
      maxImagesPerTicket: Number(imageRecognizeConfig.maxImagesPerTicket) > 0 ? Number(imageRecognizeConfig.maxImagesPerTicket) : 5,
      maxImageBytes: Number(imageRecognizeConfig.maxImageBytes) > 0 ? Number(imageRecognizeConfig.maxImageBytes) : 5242880,
      allowedMimeTypes: Array.isArray(imageRecognizeConfig.allowedMimeTypes) && imageRecognizeConfig.allowedMimeTypes.length
        ? imageRecognizeConfig.allowedMimeTypes.map((item) => String(item || '').trim().toLowerCase()).filter(Boolean)
        : ['image/png', 'image/jpeg', 'image/webp', 'image/gif'],
    }

    const storeExtractionConfig = payload.storeExtractionConfig || {}
    form.storeExtractionConfig = {
      enabled: Boolean(storeExtractionConfig.enabled),
      tail3Enabled: storeExtractionConfig.tail3Enabled !== false,
      reporterCandidatesEnabled: storeExtractionConfig.reporterCandidatesEnabled !== false,
      imageStoreCandidatesEnabled: storeExtractionConfig.imageStoreCandidatesEnabled !== false,
      maxCandidates: Number(storeExtractionConfig.maxCandidates) > 0 ? Number(storeExtractionConfig.maxCandidates) : 8,
    }

    const statusSummaryConfig = payload.statusSummaryConfig || {}
    form.statusSummaryConfig = {
      enabled: Boolean(statusSummaryConfig.enabled),
      providerCode: statusSummaryConfig.providerCode || '',
      modelName: statusSummaryConfig.modelName || '',
      promptCode: statusSummaryConfig.promptCode || 'ticket_status_summary_default',
      runOnStatusChange: statusSummaryConfig.runOnStatusChange !== false,
      statusChangeTriggerStatuses: Array.isArray(statusSummaryConfig.statusChangeTriggerStatuses)
        ? statusSummaryConfig.statusChangeTriggerStatuses.map((item) => String(item || '').trim()).filter(Boolean)
        : ['closed'],
      regenerateOnReTrigger: statusSummaryConfig.regenerateOnReTrigger !== false,
      maxInputChars: Number(statusSummaryConfig.maxInputChars) > 0 ? Number(statusSummaryConfig.maxInputChars) : 12000,
      timeoutSec: Number(statusSummaryConfig.timeoutSec) > 0 ? Number(statusSummaryConfig.timeoutSec) : 90,
    }

    const automationConfig = payload.automationConfig || {}
    form.automationConfig = {
      autoIdentifyOnExternalSync: Boolean(automationConfig.autoIdentifyOnExternalSync),
      autoIdentifyOnRemotePull: Boolean(automationConfig.autoIdentifyOnRemotePull),
      autoIdentifyOnBitablePull: automationConfig.autoIdentifyOnBitablePull !== false,
      autoIdentifyOnManualCreate: Boolean(automationConfig.autoIdentifyOnManualCreate),
      autoIdentifyOnSnowPull: Boolean(automationConfig.autoIdentifyOnSnowPull),
      autoIdentifyOnSgPull: Boolean(automationConfig.autoIdentifyOnSgPull),
      autoLogPullOnExternalSync: Boolean(automationConfig.autoLogPullOnExternalSync),
      autoLogPullOnRemotePull: Boolean(automationConfig.autoLogPullOnRemotePull),
      autoLogPullOnBitablePull: Boolean(automationConfig.autoLogPullOnBitablePull),
      autoLogPullOnManualCreate: Boolean(automationConfig.autoLogPullOnManualCreate),
      autoLogPullOnSnowPull: Boolean(automationConfig.autoLogPullOnSnowPull),
      autoLogPullOnSgPull: Boolean(automationConfig.autoLogPullOnSgPull),
      autoAiAnalysisOnExternalSync: Boolean(automationConfig.autoAiAnalysisOnExternalSync),
      autoAiAnalysisOnRemotePull: Boolean(automationConfig.autoAiAnalysisOnRemotePull),
      autoAiAnalysisOnBitablePull: Boolean(automationConfig.autoAiAnalysisOnBitablePull),
      autoAiAnalysisOnManualCreate: Boolean(automationConfig.autoAiAnalysisOnManualCreate),
      autoAiAnalysisOnSnowPull: Boolean(automationConfig.autoAiAnalysisOnSnowPull),
      autoAiAnalysisOnSgPull: Boolean(automationConfig.autoAiAnalysisOnSgPull),
    }

    const automationNotification = payload.automationNotification || {}
    form.automationNotification = {
      enabled: Boolean(automationNotification.enabled),
      pushIds: Array.isArray(automationNotification.pushIds)
        ? automationNotification.pushIds.map(Number).filter((item) => Number.isFinite(item) && item > 0)
        : [],
      success: { push: automationNotification.success?.push !== false },
      failed: { push: automationNotification.failed?.push !== false },
      messageTemplate: String(automationNotification.messageTemplate || ''),
    }

    const automationScope = payload.automationScope || {}
    form.automationScope = {
      enabled: Boolean(automationScope.enabled),
      moduleIds: Array.isArray(automationScope.moduleIds)
        ? Array.from(new Set(automationScope.moduleIds.map((item) => String(item || '').trim()).filter(Boolean)))
        : [],
      moduleCodes: Array.isArray(automationScope.moduleCodes)
        ? Array.from(new Set(automationScope.moduleCodes.map((item) => String(item || '').trim()).filter(Boolean)))
        : [],
      moduleNameIncludes: Array.isArray(automationScope.moduleNameIncludes)
        ? Array.from(new Set(automationScope.moduleNameIncludes.map((item) => String(item || '').trim()).filter(Boolean)))
        : [],
      applyToStatisticsDefault: automationScope.applyToStatisticsDefault !== false,
    }

    form.projectMappings = normalizeArray(payload.projectMappings)
    form.moduleMappings = normalizeArray(payload.moduleMappings)
    // 模块未命中保留原始文本开关：后端缺省 true，显式 false 才关闭
    form.moduleNameKeepRawOnMiss = payload.moduleNameKeepRawOnMiss !== false
    form.vendorMappings = normalizeArray(payload.vendorMappings)
    form.storeMappings = normalizeArray(payload.storeMappings)
    form.statusMappings = normalizeArray(payload.statusMappings)
    form.assigneeMappings = normalizeArray(payload.assigneeMappings)
    form.posPatterns = normalizeArray(payload.posPatterns)
    form.scoPatterns = normalizeArray(payload.scoPatterns)
    form.versionPatterns = normalizeArray(payload.versionPatterns)

    mappingTexts.projectMappings = JSON.stringify(normalizeArray(payload.projectMappings), null, 2)
    mappingTexts.moduleMappings = JSON.stringify(normalizeArray(payload.moduleMappings), null, 2)
    mappingTexts.vendorMappings = JSON.stringify(normalizeArray(payload.vendorMappings), null, 2)
    mappingTexts.storeMappings = JSON.stringify(normalizeArray(payload.storeMappings), null, 2)
    mappingTexts.statusMappings = JSON.stringify(normalizeArray(payload.statusMappings), null, 2)
    mappingTexts.assigneeMappings = JSON.stringify(normalizeArray(payload.assigneeMappings), null, 2)
    posPatternsText.value = JSON.stringify(normalizeArray(payload.posPatterns), null, 2)
    scoPatternsText.value = JSON.stringify(normalizeArray(payload.scoPatterns), null, 2)
    versionPatternsText.value = JSON.stringify(normalizeArray(payload.versionPatterns), null, 2)

    applyLogPullDefaultsConfig(payload.logPullDefaults || {})

    const promptTemplates = payload.promptTemplates || {}
    form.promptTemplates = {
      classificationHint: promptTemplates.classificationHint || '',
    }

    form.externalSyncRequiredFields = normalizeArray(
      payload.externalSyncRequiredFields,
      ['ticketNo', 'description', 'internalPriority', 'ticketVender', 'ticketModle', 'createTime', 'reporterName']
    )
  }

  function loadConfig() {
    loading.value = true
    return getTicketSyncAutomationConfig()
      .then(syncRes => {
        applyConfig((syncRes.data && syncRes.data.configValue) || syncRes.data || {})
      })
      .finally(() => { loading.value = false })
  }

  function loadWorkflowStatuses() {
    return getTicketWorkflow().then(res => {
      workflowStatusOptions.value = normalizeWorkflowStatusOptions(res.data?.statuses || [])
    }).catch(() => {
      workflowStatusOptions.value = []
    })
  }

  // === Save ===

  function validateElForm(refName) {
    return new Promise((resolve) => {
      const formRef = proxy.$refs[refName]
      if (!formRef || typeof formRef.validate !== 'function') {
        resolve(true)
        return
      }
      formRef.validate((valid) => resolve(valid))
    })
  }

  async function handleSave() {
    const [basicValid, remoteValid] = await Promise.all([
      validateElForm('formRef'),
      validateElForm('remoteFormRef'),
    ])
    if (!basicValid || !remoteValid) return

    const condition = form.logPullDefaults?.autoAiAnalysisCondition || {}
    if (
      form.logPullDefaults?.autoAiEnabled &&
      condition.statusFilterEnabled &&
      (!Array.isArray(condition.statusCodes) || condition.statusCodes.length === 0)
    ) {
      proxy.$modal.msgWarning(i18n.global.t('ticketSyncPanels.config.statusFilterWarning'))
      return
    }

    const stopCondition = form.logPullDefaults?.autoLogPullStopCondition || {}
    if (
      stopCondition.enabled &&
      (!Array.isArray(stopCondition.statusCodes) || stopCondition.statusCodes.length === 0)
    ) {
      proxy.$modal.msgWarning(i18n.global.t('ticketSyncPanels.config.stopConditionWarning'))
      return
    }

    // 圈人规则/催办规则条件语法预校验：有错误时逐条列出，阻断保存（页面数据原样保留）。
    const conditionErrors = [
      ...validateRulesSyntax(form.groupPush?.mentionRules, i18n.global.t('ticketSyncPanels.config.mentionRulesLabel')),
      ...validateRulesSyntax(form.personReminder?.receiverRules, i18n.global.t('ticketSyncPanels.config.urgeReceiverRulesLabel')),
    ]
    const autoPushConditionText = String(form.groupPush?.autoPushCondition || '').trim()
    if (autoPushConditionText) {
      for (const issue of validateConditionSyntax(autoPushConditionText)) {
        conditionErrors.push(`${i18n.global.t('ticketSyncPanels.config.groupPushConditionError')}${issue}`)
      }
    }
    if (conditionErrors.length > 0) {
      // 换行显示每条错误（alertWarningHtml 渲染 <br/>），弹窗关闭后表单数据原样保留可修改。
      proxy.$modal.alertWarningHtml(conditionErrors.join('<br/><br/>'))
      return
    }

    saving.value = true
    try {
      const payload = JSON.parse(JSON.stringify(form))
      mappingSections.forEach((item) => {
        payload[item.key] = parseJsonArray(mappingTexts[item.key])
      })
      payload.posPatterns = parseJsonArray(posPatternsText.value)
      payload.scoPatterns = parseJsonArray(scoPatternsText.value)
      payload.versionPatterns = parseJsonArray(versionPatternsText.value)
      // 模块未命中保留原始文本开关：布尔归一（undefined 按默认 true 提交，与后端归一化同口径）
      payload.moduleNameKeepRawOnMiss = payload.moduleNameKeepRawOnMiss !== false

      payload.feishuAuth = {
        appId: String(payload.feishuAuth?.appId || '').trim(),
        appSecret: String(payload.feishuAuth?.appSecret || '').trim(),
      }
      payload.bitableCommon = {
        appId: String(payload.bitableCommon?.appId || '').trim(),
        appSecret: String(payload.bitableCommon?.appSecret || '').trim(),
        appToken: String(payload.bitableCommon?.appToken || '').trim(),
        tableId: String(payload.bitableCommon?.tableId || '').trim(),
        viewId: String(payload.bitableCommon?.viewId || '').trim(),
        pageSize: Math.min(Math.max(Number(payload.bitableCommon?.pageSize || 500), 1), 500),
        filterFormula: String(payload.bitableCommon?.filterFormula || '').trim(),
      }
      payload.externalFieldModel = {
        fields: Array.isArray(payload.externalFieldModel?.fields)
          ? payload.externalFieldModel.fields
              .map((item) => ({
                fieldName: String(item?.fieldName || '').trim(),
                label: String(item?.label || '').trim(),
                required: Boolean(item?.required),
                snowRequired: Boolean(item?.snowRequired),
                sgRequired: Boolean(item?.sgRequired),
                category: String(item?.category || 'custom').trim(),
                description: String(item?.description || '').trim(),
              }))
              .filter((item) => item.fieldName)
          : [],
      }
      payload.groupPush.appChatIds = Array.isArray(payload.groupPush?.appChatIds)
        ? payload.groupPush.appChatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : []
      payload.groupPush.autoPushCondition = (payload.groupPush?.autoPushCondition || '').trim()
      // 圈人规则归一化：条件去空白、目标值 trim 去空、无目标无兜底的规则丢弃。
      payload.groupPush.mentionRules = Array.isArray(payload.groupPush?.mentionRules)
        ? payload.groupPush.mentionRules
            .map((rule) => ({
              name: String(rule?.name || '').trim(),
              condition: String(rule?.condition || '').trim(),
              targets: Array.isArray(rule?.targets)
                ? rule.targets
                    .map((item) => ({
                      type: ['fixed', 'field'].includes(String(item?.type || '')) ? String(item.type) : 'fixed',
                      value: Array.isArray(item?.value)
                        ? item.value.map((v) => String(v || '').trim()).filter(Boolean)
                        : String(item?.value || '')
                            .split(',')
                            .map((v) => v.trim())
                            .filter(Boolean),
                    }))
                    .filter((item) => item.value.length > 0)
                : [],
              fallbacks: Array.isArray(rule?.fallbacks)
                ? rule.fallbacks
                    .map((item) => ({
                      type: ['fixed', 'field'].includes(String(item?.type || '')) ? String(item.type) : 'fixed',
                      value: Array.isArray(item?.value)
                        ? item.value.map((v) => String(v || '').trim()).filter(Boolean)
                        : String(item?.value || '')
                            .split(',')
                            .map((v) => v.trim())
                            .filter(Boolean),
                    }))
                    .filter((item) => item.value.length > 0)
                : [],
            }))
            .filter((rule) => rule.targets.length > 0 || rule.fallbacks.length > 0)
        : []
      payload.groupPush.mentionRuleHitStrategy =
        payload.groupPush?.mentionRuleHitStrategy === 'all' ? 'all' : 'first'
      payload.groupPush.aiResultFollowUp = {
        enabled: Boolean(payload.groupPush?.aiResultFollowUp?.enabled),
        sendOn: payload.groupPush?.aiResultFollowUp?.sendOn || 'none',
        replyInThread: payload.groupPush?.aiResultFollowUp?.replyInThread !== false,
        template: (payload.groupPush?.aiResultFollowUp?.template || '').trim(),
        noAnchorStrategy: payload.groupPush?.aiResultFollowUp?.noAnchorStrategy || 'skip',
        oncePerTicket: Boolean(payload.groupPush?.aiResultFollowUp?.oncePerTicket),
        messageStyle: payload.groupPush?.aiResultFollowUp?.messageStyle === 'text' ? 'text' : 'card',
        cardFields: Array.isArray(payload.groupPush?.aiResultFollowUp?.cardFields)
          ? payload.groupPush.aiResultFollowUp.cardFields
              .map((item) => String(item || '').trim())
              .filter(Boolean)
          : [],
      }
      payload.groupPush.priorityRoutes = Array.isArray(payload.groupPush?.priorityRoutes)
        ? payload.groupPush.priorityRoutes
            .map((route) => ({
              // 条件路由：condition 非空时后端按表达式匹配，priorities 可为空。
              condition: (route?.condition || '').trim(),
              priorities: Array.isArray(route?.priorities)
                ? route.priorities.map((item) => String(item || '').trim().toUpperCase()).filter(Boolean)
                : [],
              pushIds: Array.isArray(route?.pushIds)
                ? route.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
                : [],
              chatIds: Array.isArray(route?.chatIds)
                ? route.chatIds.map((item) => String(item || '').trim()).filter(Boolean)
                : [],
            }))
            .filter((route) => route.condition || route.priorities.length > 0)
        : []
      // 群成员同步归一化：chat_id 去空去重、间隔夹取到 [0, 2] 秒、凭证 trim。
      payload.groupMemberSync = {
        enabled: payload.groupMemberSync?.enabled !== false,
        chatIds: Array.isArray(payload.groupMemberSync?.chatIds)
          ? Array.from(
              new Set(
                payload.groupMemberSync.chatIds
                  .map((item) => String(item || '').trim())
                  .filter(Boolean)
              )
            )
          : [],
        detailFetchIntervalSec: Math.max(
          0,
          Math.min(Number(payload.groupMemberSync?.detailFetchIntervalSec) || 0.05, 2)
        ),
        appId: String(payload.groupMemberSync?.appId || '').trim(),
        appSecret: String(payload.groupMemberSync?.appSecret || '').trim(),
      }
      payload.messageSync = {
        enabled: Boolean(payload.messageSync?.enabled),
        feishuEventEnabled: Boolean(payload.messageSync?.feishuEventEnabled),
        feishuWsEnabled: Boolean(payload.messageSync?.feishuWsEnabled),
        feishuWsEncryptKey: String(payload.messageSync?.feishuWsEncryptKey || '').trim(),
        feishuWsVerificationToken: String(payload.messageSync?.feishuWsVerificationToken || '').trim(),
        allowedChatIds: Array.isArray(payload.messageSync?.allowedChatIds)
          ? payload.messageSync.allowedChatIds.map((item) => String(item || '').trim()).filter(Boolean)
          : [],
        ignoreBotOpenIds: Array.isArray(payload.messageSync?.ignoreBotOpenIds)
          ? payload.messageSync.ignoreBotOpenIds.map((item) => String(item || '').trim()).filter(Boolean)
          : [],
        reconcileLookbackMinutes: Number(payload.messageSync?.reconcileLookbackMinutes) || 120,
        reconcileChatIds: Array.isArray(payload.messageSync?.reconcileChatIds)
          ? payload.messageSync.reconcileChatIds.map((item) => String(item || '').trim()).filter(Boolean)
          : [],
        syncFeishuCommentToTicket: payload.messageSync?.syncFeishuCommentToTicket !== false,
        syncFeishuCommentToBitable: Boolean(payload.messageSync?.syncFeishuCommentToBitable),
        syncTicketCommentToBitable: Boolean(payload.messageSync?.syncTicketCommentToBitable),
        syncTicketCommentToFeishuThread: Boolean(payload.messageSync?.syncTicketCommentToFeishuThread),
        syncBitableNewStepToFeishuThread: Boolean(payload.messageSync?.syncBitableNewStepToFeishuThread),
        bitableStepReasonField: String(payload.messageSync?.bitableStepReasonField || 'stepReason').trim(),
        bitableTicketNoField: String(payload.messageSync?.bitableTicketNoField || 'ticketNo').trim(),
        appendStepReasonFormat: String(payload.messageSync?.appendStepReasonFormat || '{date} {user}：{content}').trim(),
        cardActionEnabled: Boolean(payload.messageSync?.cardActionEnabled),
        aiCommandEnabled: Boolean(payload.messageSync?.aiCommandEnabled),
        aiFreeCommandEnabled: Boolean(payload.messageSync?.aiFreeCommandEnabled),
        aiFreeCommandConfig: {
          providerCode: String(payload.messageSync?.aiFreeCommandConfig?.providerCode || '').trim(),
          modelName: String(payload.messageSync?.aiFreeCommandConfig?.modelName || '').trim(),
          timeoutSec: Math.min(Math.max(Number(payload.messageSync?.aiFreeCommandConfig?.timeoutSec) || 60, 10), 600),
        },
      }
      payload.externalSyncBitable = {
        enabled: Boolean(payload.externalSyncBitable?.enabled),
        appId: String(payload.externalSyncBitable?.appId || '').trim(),
        appSecret: String(payload.externalSyncBitable?.appSecret || '').trim(),
        appToken: String(payload.externalSyncBitable?.appToken || '').trim(),
        tableId: String(payload.externalSyncBitable?.tableId || '').trim(),
        viewId: String(payload.externalSyncBitable?.viewId || '').trim(),
      }
      payload.bitablePull = {
        enabled: Boolean(payload.bitablePull?.enabled),
        appId: String(payload.bitablePull?.appId || '').trim(),
        appSecret: String(payload.bitablePull?.appSecret || '').trim(),
        appToken: String(payload.bitablePull?.appToken || '').trim(),
        tableId: String(payload.bitablePull?.tableId || '').trim(),
        viewId: String(payload.bitablePull?.viewId || '').trim(),
        pageSize: Math.min(Math.max(Number(payload.bitablePull?.pageSize || 200), 1), 500),
        filterFormula: String(payload.bitablePull?.filterFormula || '').trim(),
        sourceSystem: String(payload.bitablePull?.sourceSystem || 'feishu_bitable_pull').trim(),
        ticketNoField: String(payload.bitablePull?.ticketNoField || 'ticketNo').trim(),
        updatedAtField: String(payload.bitablePull?.updatedAtField || '').trim(),
        sortField: String(payload.bitablePull?.sortField || '').trim(),
        includeRecordUrl: Boolean(payload.bitablePull?.includeRecordUrl),
        forceSync: Boolean(payload.bitablePull?.forceSync),
        conflictPolicy: payload.bitablePull?.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
        skipNumberPrefixes: Array.isArray(payload.bitablePull?.skipNumberPrefixes)
          ? payload.bitablePull.skipNumberPrefixes
              .map((item) => String(item || '').trim().toUpperCase())
              .filter(Boolean)
          : ['INC', 'SCTASK'],
        fieldMappings: Array.isArray(payload.bitablePull?.fieldMappings)
          ? payload.bitablePull.fieldMappings
              .map((item) => ({
                sourceField: String(item?.sourceField || '').trim(),
                targetField: String(item?.targetField || '').trim(),
                defaultValue: item?.defaultValue ?? '',
                joinSeparator: String(item?.joinSeparator || ',').trim() || ',',
              }))
              .filter((item) => item.sourceField && item.targetField)
          : [],
      }
      // ServiceNow 拉取段归一化：优先级映射行转对象、表配置按表名对位补默认（与后端 normalize 同口径）。
      const snowPriorityMappings = {}
      if (Array.isArray(payload.snowPull?.priorityMappings)) {
        payload.snowPull.priorityMappings.forEach((row) => {
          const code = String(row?.priorityCode || '').trim()
          const internal = String(row?.internalPriority || '').trim()
          if (code && internal) snowPriorityMappings[code] = internal
        })
      }
      const snowDefaultTables = {
        incident: { enabled: true },
        sc_task: { enabled: false },
      }
      const snowTableRows = {}
      if (Array.isArray(payload.snowPull?.tables)) {
        payload.snowPull.tables.forEach((table) => {
          const tableName = String(table?.table || '').trim()
          if (tableName) snowTableRows[tableName] = table
        })
      }
      payload.snowPull = {
        enabled: Boolean(payload.snowPull?.enabled),
        instanceUrl: String(payload.snowPull?.instanceUrl || '').trim().replace(/\/+$/, ''),
        credentialBindingId: String(payload.snowPull?.credentialBindingId || '').trim(),
        windowMinutes: Math.min(Math.max(Number(payload.snowPull?.windowMinutes || 30), 5), 1440),
        windowOverlapMultiplier: Math.min(Math.max(Number(payload.snowPull?.windowOverlapMultiplier || 3), 1), 10),
        pageSize: Math.min(Math.max(Number(payload.snowPull?.pageSize || 200), 1), 1000),
        conflictPolicy: payload.snowPull?.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
        overrideApplyWindow: payload.snowPull?.overrideApplyWindow !== false,
        priorityMappings: snowPriorityMappings,
        // 解决时间终态名单保存：仅保留非空状态码（空数组=关闭能力，与后端归一化同口径）
        ...handlingSettings(payload.snowPull),
        resolvedStatuses: Array.isArray(payload.snowPull?.resolvedStatuses)
          ? payload.snowPull.resolvedStatuses.map(item => String(item || '').trim()).filter(Boolean)
          : [],
        tables: Object.keys(snowDefaultTables)
          .map((tableName) => {
            const row = snowTableRows[tableName] || {}
            // 查询覆盖多行文本拆成列表（每行一条编码查询）
            const overrideLines = String(row.queryOverride || '')
              .split('\n')
              .map((item) => item.trim())
              .filter(Boolean)
            return {
              table: tableName,
              enabled: row.enabled !== undefined ? Boolean(row.enabled) : snowDefaultTables[tableName].enabled,
              queryOverride: overrideLines,
              fieldMappings: Array.isArray(row.fieldMappings)
                ? row.fieldMappings
                    .map((item) => ({
                      sourceField: String(item?.sourceField || '').trim(),
                      targetField: String(item?.targetField || '').trim(),
                    }))
                    .filter((item) => item.sourceField && item.targetField)
                : [],
              requiredFields: Array.isArray(row.requiredFields)
                ? row.requiredFields.map((item) => String(item || '').trim()).filter(Boolean)
                : [],
            }
          })
          .concat(
            // 自定义表（不在 incident/sc_task 清单中）追加在尾部
            Object.keys(snowTableRows)
              .filter((tableName) => !snowDefaultTables[tableName])
              .map((tableName) => ({ table: tableName, enabled: Boolean(snowTableRows[tableName].enabled) }))
          ),
        forceSync: Boolean(payload.snowPull?.forceSync),
        commentSync: {
          enabled: Boolean(payload.snowPull?.commentSync?.enabled),
          includeWorkNotes: Boolean(payload.snowPull?.commentSync?.includeWorkNotes),
        },
        // 附件同步段归一化：列名 strip 非空（与后端 normalize_service_now_pull_config.attachmentSync 同口径）
        attachmentSync: {
          enabled: Boolean(payload.snowPull?.attachmentSync?.enabled),
          bitableField: String(payload.snowPull?.attachmentSync?.bitableField || '').trim() || '(IT)工单附件',
        },
        resolutionSla: {
          enabled: Boolean(payload.snowPull?.resolutionSla?.enabled),
          dryRun: payload.snowPull?.resolutionSla?.dryRun !== false,
          batchSize: Math.min(Math.max(Number(payload.snowPull?.resolutionSla?.batchSize ?? 50), 1), 200),
          maxTickets: Math.min(Math.max(Number(payload.snowPull?.resolutionSla?.maxTickets ?? 500), 1), 5000),
          slaNameKeywords: Array.isArray(payload.snowPull?.resolutionSla?.slaNameKeywords)
            ? [...new Set(payload.snowPull.resolutionSla.slaNameKeywords.map(item => String(item).trim()).filter(Boolean))]
            : ['Resolution'],
          bitableField: String(payload.snowPull?.resolutionSla?.bitableField ?? '').trim() || 'Resolution Business Time Left',
          dueAtBitableField: String(payload.snowPull?.resolutionSla?.dueAtBitableField ?? '').trim(),
          // 字段→位表列映射清单保存（两键均非空才保留，与后端归一化白名单过滤同口径）
          writebackFields: Array.isArray(payload.snowPull?.resolutionSla?.writebackFields)
            ? payload.snowPull.resolutionSla.writebackFields
              .map(item => ({ field: String(item?.field ?? '').trim(), bitableField: String(item?.bitableField ?? '').trim() }))
              .filter(item => item.field && item.bitableField)
            : [],
        },
        // 接单回写段归一化：重试次数夹取 0~5（与后端 normalize_service_now_ack_write_config 同口径）
        ackWrite: {
          enabled: Boolean(payload.snowPull?.ackWrite?.enabled),
          dryRun: payload.snowPull?.ackWrite?.dryRun !== false,
          writeCredentialBindingId: String(payload.snowPull?.ackWrite?.writeCredentialBindingId || '').trim(),
          assignTo: String(payload.snowPull?.ackWrite?.assignTo || '').trim(),
          assignToIsDisplayValue: Boolean(payload.snowPull?.ackWrite?.assignToIsDisplayValue),
          retryAttempts: Math.min(Math.max(Number(payload.snowPull?.ackWrite?.retryAttempts ?? 2), 0), 5),
          recoveryEnabled: payload.snowPull?.ackWrite?.recoveryEnabled !== false,
          recoveryBatchSize: Math.min(Math.max(Number(payload.snowPull?.ackWrite?.recoveryBatchSize ?? 50), 1), 200),
          recoveryMaxAttempts: Math.min(Math.max(Number(payload.snowPull?.ackWrite?.recoveryMaxAttempts ?? 5), 1), 20),
          recoveryIntervalSeconds: Math.min(Math.max(Number(payload.snowPull?.ackWrite?.recoveryIntervalSeconds ?? 300), 60), 86400),
        },
        // 对账段归一化：候选/终态状态码去重、数值夹取（与后端 normalize_service_now_reconcile_config 同口径）
        reconcile: {
          enabled: Boolean(payload.snowPull?.reconcile?.enabled),
          dryRun: payload.snowPull?.reconcile?.dryRun !== false,
          candidateStatuses: Array.isArray(payload.snowPull?.reconcile?.candidateStatuses)
            ? Array.from(new Set(payload.snowPull.reconcile.candidateStatuses.map((item) => String(item || '').trim()).filter(Boolean)))
            : [],
          missingStatus: String(payload.snowPull?.reconcile?.missingStatus || '').trim(),
          batchSize: Math.min(Math.max(Number(payload.snowPull?.reconcile?.batchSize || 50), 1), 200),
          terminalStatuses: Array.isArray(payload.snowPull?.reconcile?.terminalStatuses)
            ? [...new Set(payload.snowPull.reconcile.terminalStatuses.map(item => String(item).trim()).filter(Boolean))]
            : ['closed', 'rejected'],
          maxCandidates: Number(payload.snowPull?.reconcile?.maxCandidates ?? 500),
          terminalRecheckHours: Number(payload.snowPull?.reconcile?.terminalRecheckHours ?? 24),
          minAgeMinutes: Math.min(Math.max(Number(payload.snowPull?.reconcile?.minAgeMinutes ?? 30), 0), 1440),
          legacyEnabled: payload.snowPull?.reconcile?.legacyEnabled !== false,
          legacyFinalStatuses: Array.isArray(payload.snowPull?.reconcile?.legacyFinalStatuses)
            ? Array.from(new Set(payload.snowPull.reconcile.legacyFinalStatuses.map((item) => String(item || '').trim()).filter(Boolean)))
            : [],
        },
        // 回写段归一化：valueMap 行数组转对象（与后端 normalize_service_now_bitable_writeback_config 同口径）
        bitableWriteback: {
          enabled: Boolean(payload.snowPull?.bitableWriteback?.enabled),
          dryRun: payload.snowPull?.bitableWriteback?.dryRun !== false,
          appId: String(payload.snowPull?.bitableWriteback?.appId || '').trim(),
          appSecret: String(payload.snowPull?.bitableWriteback?.appSecret || '').trim(),
          appToken: String(payload.snowPull?.bitableWriteback?.appToken || '').trim(),
          tableId: String(payload.snowPull?.bitableWriteback?.tableId || '').trim(),
          condition: String(payload.snowPull?.bitableWriteback?.condition || '').trim(),
          lookup: {
            mode: payload.snowPull?.bitableWriteback?.lookup?.mode === 'record_id' ? 'record_id' : 'field_match',
            bitableField: String(payload.snowPull?.bitableWriteback?.lookup?.bitableField || '工单编号').trim(),
            ticketField: String(payload.snowPull?.bitableWriteback?.lookup?.ticketField || 'ticket_no').trim(),
          },
          createWhenMissing: payload.snowPull?.bitableWriteback?.createWhenMissing !== false,
          fieldMappings: Array.isArray(payload.snowPull?.bitableWriteback?.fieldMappings)
            ? payload.snowPull.bitableWriteback.fieldMappings
                .map((item) => {
                  // valueMap 以 valueMapText 文本列为准（UI 编辑的临时真值），"内部值=选项文本"逗号分隔；
                  // 解析回后端对象 {内部值: 选项文本}（与 normalize_service_now_bitable_writeback_config 同口径）
                  const valueMap = {}
                  String(item?.valueMapText || '')
                    .split(',')
                    .forEach((pair) => {
                      const [source, ...rest] = pair.split('=')
                      const sourceValue = String(source || '').trim()
                      const displayText = rest.join('=').trim()
                      if (sourceValue && displayText) valueMap[sourceValue] = displayText
                    })
                  return {
                    bitableField: String(item?.bitableField || '').trim(),
                    ticketField: String(item?.ticketField || '').trim(),
                    valueType: String(item?.valueType || 'text'),
                    valueMap,
                    emailField: String(item?.emailField || '').trim(),
                    // 超链接显示文本来源内部字段（url 类型专用，保存透传后端归一化）
                    linkText: String(item?.linkText || '').trim(),
                    // 仅填空开关：目标列已有值时跳过写入（模块列等对端人工维护口径）
                    fillIfEmpty: item?.ticketField === 'resolved_at' || Boolean(item?.fillIfEmpty),
                    // 空值清空开关：内部字段无值且目标列有值时写 null 清空（解决时间 reopen 撤回口径）
                    clearWhenEmpty: Boolean(item?.clearWhenEmpty),
                  }
                })
                // 附件从专用附件来源取值，不要求配置内部字段。
                .filter((item) => item.bitableField && (item.valueType === 'attachment' || item.ticketField))
            : [],
        },
        // 模块回填段归一化：数值夹取与后端 normalize_service_now_bitable_module_backfill_config 同口径
        bitableModuleBackfill: {
          enabled: Boolean(payload.snowPull?.bitableModuleBackfill?.enabled),
          dryRun: payload.snowPull?.bitableModuleBackfill?.dryRun !== false,
          appToken: String(payload.snowPull?.bitableModuleBackfill?.appToken || '').trim(),
          tableId: String(payload.snowPull?.bitableModuleBackfill?.tableId || '').trim(),
          ticketNoField: String(payload.snowPull?.bitableModuleBackfill?.ticketNoField || '').trim(),
          moduleField: String(payload.snowPull?.bitableModuleBackfill?.moduleField || '').trim(),
          maxTicketsPerRun: Math.min(Math.max(Number(payload.snowPull?.bitableModuleBackfill?.maxTicketsPerRun ?? 100) || 0, 0), 500),
          replayAssignment: payload.snowPull?.bitableModuleBackfill?.replayAssignment !== false,
          overrideExisting: Boolean(payload.snowPull?.bitableModuleBackfill?.overrideExisting),
          pushAfterBackfill: Boolean(payload.snowPull?.bitableModuleBackfill?.pushAfterBackfill),
        },
      }
      // SG 工单拉取段归一化：数值夹取 + 字段映射行 + 回写段（与后端 normalize_sg_otrs_pull_config 同口径）。
      payload.sgPull = {
        enabled: Boolean(payload.sgPull?.enabled),
        dryRun: payload.sgPull?.dryRun !== false,
        host: String(payload.sgPull?.host || '').trim().replace(/^https?:\/\//, '').replace(/\/+$/, ''),
        credentialBindingId: String(payload.sgPull?.credentialBindingId || '').trim(),
        timeoutSec: Math.min(Math.max(Number(payload.sgPull?.timeoutSec || 30), 5), 120),
        maxTickets: Math.min(Math.max(Number(payload.sgPull?.maxTickets || 50), 1), 500),
        windowMinutes: Math.min(Math.max(Number(payload.sgPull?.windowMinutes || 30), 5), 1440),
        windowOverlapMultiplier: Math.min(Math.max(Number(payload.sgPull?.windowOverlapMultiplier || 3), 1), 10),
        disableTimeWindow: Boolean(payload.sgPull?.disableTimeWindow),
        // 状态过滤以文本列为准（UI 编辑的临时真值），解析回数组去重
        searchStates: Array.from(
          new Set(
            String(payload.sgPull?.searchStatesText ?? (Array.isArray(payload.sgPull?.searchStates) ? payload.sgPull.searchStates.join(',') : ''))
              .split(',')
              .map((item) => item.trim())
              .filter(Boolean),
          ),
        ),
        // 队列白名单以文本列为准（UI 编辑的临时真值），解析回数组去重（空=全部队列）
        searchQueues: Array.from(
          new Set(
            String(payload.sgPull?.searchQueuesText ?? (Array.isArray(payload.sgPull?.searchQueues) ? payload.sgPull.searchQueues.join(',') : ''))
              .split(',')
              .map((item) => item.trim())
              .filter(Boolean),
          ),
        ),
        maxRetries: Math.min(Math.max(Number(payload.sgPull?.maxRetries || 3), 1), 10),
        retryDelaySec: Math.min(Math.max(Number(payload.sgPull?.retryDelaySec || 2), 1), 30),
        conflictPolicy: payload.sgPull?.conflictPolicy === 'overwrite' ? 'overwrite' : 'skip',
        attachmentMode: payload.sgPull?.attachmentMode === 'always_upload' ? 'always_upload' : 'auto',
        fieldMappings: Array.isArray(payload.sgPull?.fieldMappings)
          ? payload.sgPull.fieldMappings
              .map((item) => ({
                sourceField: String(item?.sourceField || '').trim(),
                targetField: String(item?.targetField || '').trim(),
              }))
              .filter((item) => item.sourceField && item.targetField)
          : [],
        // 解决时间终态名单保存：仅保留非空状态码（空数组=关闭能力，与后端归一化同口径）
        ...handlingSettings(payload.sgPull),
        reconcileEnabled: Boolean(payload.sgPull?.reconcileEnabled),
        reconcileLimit: Number(payload.sgPull?.reconcileLimit || 50),
        resolvedStatuses: Array.isArray(payload.sgPull?.resolvedStatuses)
          ? payload.sgPull.resolvedStatuses.map(item => String(item || '').trim()).filter(Boolean)
          : [],
        bitableWriteback: {
          enabled: Boolean(payload.sgPull?.bitableWriteback?.enabled),
          dryRun: payload.sgPull?.bitableWriteback?.dryRun !== false,
          appId: String(payload.sgPull?.bitableWriteback?.appId || '').trim(),
          appSecret: String(payload.sgPull?.bitableWriteback?.appSecret || '').trim(),
          appToken: String(payload.sgPull?.bitableWriteback?.appToken || '').trim(),
          tableId: String(payload.sgPull?.bitableWriteback?.tableId || '').trim(),
          condition: String(payload.sgPull?.bitableWriteback?.condition || '').trim(),
          lookup: {
            mode: payload.sgPull?.bitableWriteback?.lookup?.mode === 'record_id' ? 'record_id' : 'field_match',
            bitableField: String(payload.sgPull?.bitableWriteback?.lookup?.bitableField || '').trim(),
            ticketField: String(payload.sgPull?.bitableWriteback?.lookup?.ticketField || '').trim(),
          },
          createWhenMissing: payload.sgPull?.bitableWriteback?.createWhenMissing !== false,
          fieldMappings: Array.isArray(payload.sgPull?.bitableWriteback?.fieldMappings)
            ? payload.sgPull.bitableWriteback.fieldMappings
                .map((item) => {
                  // valueMap 以 valueMapText 文本列为准（UI 编辑的临时真值），"内部值=选项文本"逗号分隔；
                  // 解析回后端对象 {内部值: 选项文本}（与 SN 回写保存口径一致）
                  const valueMap = {}
                  String(item?.valueMapText || '')
                    .split(',')
                    .forEach((pair) => {
                      const [source, ...rest] = pair.split('=')
                      const sourceValue = String(source || '').trim()
                      const displayText = rest.join('=').trim()
                      if (sourceValue && displayText) valueMap[sourceValue] = displayText
                    })
                  return {
                    bitableField: String(item?.bitableField || '').trim(),
                    ticketField: String(item?.ticketField || '').trim(),
                    valueType: String(item?.valueType || 'text'),
                    valueMap,
                    emailField: String(item?.emailField || '').trim(),
                    // 超链接显示文本来源内部字段（url 类型专用，保存透传后端归一化）
                    linkText: String(item?.linkText || '').trim(),
                    // 仅填空开关：目标列已有值时跳过写入（模块列等对端人工维护口径）
                    fillIfEmpty: item?.ticketField === 'resolved_at' || Boolean(item?.fillIfEmpty),
                    // 空值清空开关：内部字段无值且目标列有值时写 null 清空（解决时间 reopen 撤回口径）
                    clearWhenEmpty: Boolean(item?.clearWhenEmpty),
                  }
                })
                // 附件从专用附件来源取值，不要求配置内部字段。
                .filter((item) => item.bitableField && (item.valueType === 'attachment' || item.ticketField))
            : [],
        },
        // SG 模块回填段归一化：数值夹取与后端 normalize_service_now_bitable_module_backfill_config 同口径
        bitableModuleBackfill: {
          enabled: Boolean(payload.sgPull?.bitableModuleBackfill?.enabled),
          dryRun: payload.sgPull?.bitableModuleBackfill?.dryRun !== false,
          appToken: String(payload.sgPull?.bitableModuleBackfill?.appToken || '').trim(),
          tableId: String(payload.sgPull?.bitableModuleBackfill?.tableId || '').trim(),
          ticketNoField: String(payload.sgPull?.bitableModuleBackfill?.ticketNoField || '').trim(),
          moduleField: String(payload.sgPull?.bitableModuleBackfill?.moduleField || '').trim(),
          maxTicketsPerRun: Math.min(Math.max(Number(payload.sgPull?.bitableModuleBackfill?.maxTicketsPerRun ?? 100) || 0, 0), 500),
          replayAssignment: payload.sgPull?.bitableModuleBackfill?.replayAssignment !== false,
          overrideExisting: Boolean(payload.sgPull?.bitableModuleBackfill?.overrideExisting),
          pushAfterBackfill: Boolean(payload.sgPull?.bitableModuleBackfill?.pushAfterBackfill),
        },
      }
      // 工单→人员映射归一化：池形态提交 {mode:pool,...} 完整结构（文本列解析回数组），
      // 静态形态剥离 UI 辅助字段 mode 仅保留 {userId, email}（与后端归一化同口径）。
      const normalizeAssignmentSlotPayload = (slot) => {
        if (slot?.mode === 'pool') {
          const fallbackUserId = Number(slot.fallback?.userId) || 0
          return {
            mode: 'pool',
            members: Array.isArray(slot.poolMembers) ? slot.poolMembers.map((id) => Number(id) || 0).filter(Boolean) : [],
            lowThreshold: Math.max(Number(slot.lowThreshold) || 0, 0),
            highThreshold: Math.max(Number(slot.highThreshold) || 0, 0),
            cap: Math.max(Number(slot.cap) || 0, 0),
            // 统一选人开关：开启时同一规则内多个池槽位只做一次真实池选，三槽位人员一致
            sharedSelection: Boolean(slot.sharedSelection),
            // 旧内部状态仅保留规则摘要，计数使用独立的客户工单状态清单。
            nonTerminalStatuses: slot.nonTerminalStatuses || [],
            customerStatuses: Array.from(
              new Set(
                String(slot.customerStatusesText || '')
                  .split(/[,，]/)
                  .map((item) => item.trim())
                  .filter(Boolean),
              ),
            ),
            fallback: { userId: fallbackUserId, email: String(slot.fallback?.email || '').trim() },
          }
        }
        return {
          userId: Number(slot?.userId) || 0,
          email: String(slot?.email || '').trim(),
        }
      }
      // 工单→人员映射归一化：池形态提交 {mode:pool,...} 完整结构（文本列解析回数组），
      // 静态形态剥离 UI 辅助字段 mode 仅保留 {userId, email}（与后端归一化同口径）。
      // 槽位是否配置了有效人员（与后端 _slot_has_value 同口径：池形态看成员数，静态形态看 userId/email）。
      const assignmentSlotHasPerson = (slot) => {
        if (!slot) return false
        if (slot.mode === 'pool') {
          return Array.isArray(slot.members) && slot.members.length > 0
        }
        return Boolean(slot.userId) || Boolean(String(slot.email || '').trim())
      }
      payload.ticketAssignments = {
        enabled: Boolean(payload.ticketAssignments?.enabled),
        rolePolicies: assignmentPolicies(payload.ticketAssignments),
        notifyOnAssign: Boolean(payload.ticketAssignments?.notifyOnAssign),
        createThreadIfMissing: Boolean(payload.ticketAssignments?.createThreadIfMissing),
        notificationChatIds: Array.isArray(payload.ticketAssignments?.notificationChatIds)
          ? Array.from(new Set(payload.ticketAssignments.notificationChatIds.map((item) => String(item || '').trim()).filter(Boolean)))
          : [],
        template: String(payload.ticketAssignments?.template || '').trim(),
        rules: Array.isArray(payload.ticketAssignments?.rules)
          ? payload.ticketAssignments.rules
              .map((rule) => ({
                name: String(rule?.name || '').trim(),
                condition: String(rule?.condition || '').trim(),
                ...(rule?.identitySalt ? { identitySalt: rule.identitySalt } : {}),
                currentAssignee: normalizeAssignmentSlotPayload(rule?.currentAssignee),
                firstLine: normalizeAssignmentSlotPayload(rule?.firstLine),
                internalOwner: normalizeAssignmentSlotPayload(rule?.internalOwner),
              }))
              .filter((rule) => assignmentSlotHasPerson(rule.currentAssignee) || assignmentSlotHasPerson(rule.firstLine) || assignmentSlotHasPerson(rule.internalOwner))
          : [],
      }
      // 工单字段归属规则归一化：规则行平铺 assignments（与后端 normalize 同口径），全空规则剔除。
      payload.ticketFieldRules = {
        enabled: Boolean(payload.ticketFieldRules?.enabled),
        rules: Array.isArray(payload.ticketFieldRules?.rules)
          ? payload.ticketFieldRules.rules
              .map((rule) => ({
                name: String(rule?.name || '').trim(),
                condition: String(rule?.condition || '').trim(),
                assignments: {
                  projectId: Number(rule?.projectId) || 0,
                  moduleId: Number(rule?.moduleId) || 0,
                  ticketStore: String(rule?.ticketStore || '').trim(),
                },
              }))
              .filter((rule) => rule.assignments.projectId || rule.assignments.moduleId || rule.assignments.ticketStore)
          : [],
      }
      payload.logPullDefaults = {
        ...payload.logPullDefaults,
        autoAiEnabled: Boolean(payload.logPullDefaults?.autoAiEnabled),
        aiAgentCode: String(payload.logPullDefaults?.aiAgentCode || '').trim(),
        aiProviderCode: String(payload.logPullDefaults?.aiProviderCode || '').trim(),
        aiMcpEnabled: Boolean(payload.logPullDefaults?.aiMcpEnabled),
        // MCP POS 拉取预算与后端归一化同口径：1~100，非法回退 20
        mcpPosPullMaxPerTask: Math.min(Math.max(Number(payload.logPullDefaults?.mcpPosPullMaxPerTask) || 20, 1), 100),
        // 映射缺失自动派生：布尔开关 + 单项目上限 1~50（与后端归一化同口径）
        autoCreateRepoMapping: Boolean(payload.logPullDefaults?.autoCreateRepoMapping),
        autoCreateRepoMappingMaxPerProject: Math.min(
          Math.max(Number(payload.logPullDefaults?.autoCreateRepoMappingMaxPerProject) || 3, 1), 50
        ),
        autoAiAnalysisCondition: {
          analysisMode: ['always', 'not_successful'].includes(
            String(payload.logPullDefaults?.autoAiAnalysisCondition?.analysisMode || '').trim()
          )
            ? String(payload.logPullDefaults.autoAiAnalysisCondition.analysisMode).trim()
            : 'always',
          statusFilterEnabled: Boolean(payload.logPullDefaults?.autoAiAnalysisCondition?.statusFilterEnabled),
          statusCodes: Array.isArray(payload.logPullDefaults?.autoAiAnalysisCondition?.statusCodes)
            ? Array.from(
                new Set(
                  payload.logPullDefaults.autoAiAnalysisCondition.statusCodes
                    .map((item) => String(item || '').trim())
                    .filter(Boolean)
                )
              )
            : [],
        },
        autoLogPullStopCondition: {
          enabled: Boolean(payload.logPullDefaults?.autoLogPullStopCondition?.enabled),
          statusCodes: Array.isArray(payload.logPullDefaults?.autoLogPullStopCondition?.statusCodes)
            ? Array.from(
                new Set(
                  payload.logPullDefaults.autoLogPullStopCondition.statusCodes
                    .map((item) => String(item || '').trim())
                    .filter(Boolean)
                )
              )
            : [],
          cancelActiveRecords: Boolean(
            payload.logPullDefaults?.autoLogPullStopCondition?.cancelActiveRecords ?? true
          ),
        },
      }
      payload.personReminder.appId = String(payload.personReminder?.appId || '').trim()
      payload.personReminder.appSecret = String(payload.personReminder?.appSecret || '').trim()
      payload.personReminder.rowsMarkdownTemplate = String(payload.personReminder?.rowsMarkdownTemplate || '').trim()
      payload.personReminder.dataSource = ['bitable', 'local'].includes(
        String(payload.personReminder?.dataSource || '').trim().toLowerCase()
      )
        ? String(payload.personReminder?.dataSource || '').trim().toLowerCase()
        : 'bitable'
      payload.personReminder.feishuAppId = payload.personReminder.appId
      payload.personReminder.feishuAppSecret = payload.personReminder.appSecret
      // 圈人相关字段归一化：模式合法值、规则列表结构、收件人去重。
      payload.personReminder.circleMode = ['person', 'rule'].includes(
        String(payload.personReminder?.circleMode || '').trim().toLowerCase()
      )
        ? String(payload.personReminder.circleMode).trim().toLowerCase()
        : 'person'
      payload.personReminder.receiverRules = Array.isArray(payload.personReminder?.receiverRules)
        ? payload.personReminder.receiverRules
            .map((rule) => ({
              name: String(rule?.name || '').trim(),
              condition: String(rule?.condition || '').trim(),
              targets: Array.isArray(rule?.targets)
                ? rule.targets
                    .map((item) => ({
                      type: ['fixed', 'field'].includes(String(item?.type || '')) ? String(item.type) : 'fixed',
                      value: Array.isArray(item?.value)
                        ? item.value.map((v) => String(v || '').trim()).filter(Boolean)
                        : String(item?.value || '')
                            .split(',')
                            .map((v) => v.trim())
                            .filter(Boolean),
                    }))
                    .filter((item) => item.value.length > 0)
                : [],
              fallbacks: Array.isArray(rule?.fallbacks)
                ? rule.fallbacks
                    .map((item) => ({
                      type: ['fixed', 'field'].includes(String(item?.type || '')) ? String(item.type) : 'fixed',
                      value: Array.isArray(item?.value)
                        ? item.value.map((v) => String(v || '').trim()).filter(Boolean)
                        : String(item?.value || '')
                            .split(',')
                            .map((v) => v.trim())
                            .filter(Boolean),
                    }))
                    .filter((item) => item.value.length > 0)
                : [],
            }))
            .filter((rule) => rule.targets.length > 0 || rule.fallbacks.length > 0)
        : []
      payload.personReminder.receivers = Array.isArray(payload.personReminder?.receivers)
        ? Array.from(
            new Set(
              payload.personReminder.receivers
                .flatMap((item) => String(item || '').split(','))
                .map((item) => item.trim())
                .filter(Boolean)
            )
          )
        : []
      payload.summaryReport.appChatIds = Array.isArray(payload.summaryReport?.appChatIds)
        ? payload.summaryReport.appChatIds.map((item) => String(item || '').trim()).filter(Boolean)
        : []
      payload.summaryReport.dataSource = ['bitable', 'local'].includes(
        String(payload.summaryReport?.dataSource || '').trim().toLowerCase()
      )
        ? String(payload.summaryReport?.dataSource || '').trim().toLowerCase()
        : 'local'
      payload.summaryReport.appId = String(payload.summaryReport?.appId || '').trim()
      payload.summaryReport.appSecret = String(payload.summaryReport?.appSecret || '').trim()
      payload.summaryReport.appToken = String(payload.summaryReport?.appToken || '').trim()
      payload.summaryReport.tableId = String(payload.summaryReport?.tableId || '').trim()
      payload.summaryReport.viewId = String(payload.summaryReport?.viewId || '').trim()
      payload.summaryReport.filterFormula = String(payload.summaryReport?.filterFormula || '').trim()
      payload.summaryReport.statusField = String(payload.summaryReport?.statusField || '状态').trim() || '状态'
      payload.summaryReport.categoryField = String(payload.summaryReport?.categoryField || '分类').trim() || '分类'
      payload.summaryReport.priorityField = String(payload.summaryReport?.priorityField || '优先级').trim() || '优先级'
      payload.summaryReport.bitableTimeField = String(payload.summaryReport?.bitableTimeField || '').trim()
      payload.summaryReport.pageSize = Math.min(Math.max(Number(payload.summaryReport?.pageSize || 500), 1), 500)
      payload.summaryReport.aiEnabled = Boolean(payload.summaryReport?.aiEnabled)
      payload.summaryReport.aiProviderCode = String(payload.summaryReport?.aiProviderCode || '').trim()
      payload.summaryReport.aiModelName = String(payload.summaryReport?.aiModelName || '').trim()
      payload.summaryReport.aiPromptCode = String(payload.summaryReport?.aiPromptCode || '').trim()
      // 版本登记对账段归一化：连接字段 trim、列表字段去空去重、数值字段夹取范围。
      payload.versionRegistrationCheck = {
        enabled: Boolean(payload.versionRegistrationCheck?.enabled),
        sendMode: payload.versionRegistrationCheck?.sendMode || 'feishu_app',
        pushIds: Array.isArray(payload.versionRegistrationCheck?.pushIds)
          ? payload.versionRegistrationCheck.pushIds.map((item) => Number(item)).filter((item) => Number.isFinite(item))
          : [],
        appId: String(payload.versionRegistrationCheck?.appId || '').trim(),
        appSecret: String(payload.versionRegistrationCheck?.appSecret || '').trim(),
        spaceUrl: String(payload.versionRegistrationCheck?.spaceUrl || '').trim(),
        tableId: String(payload.versionRegistrationCheck?.tableId || '').trim(),
        viewId: String(payload.versionRegistrationCheck?.viewId || '').trim(),
        crField: String(payload.versionRegistrationCheck?.crField || '').trim(),
        versionField: String(payload.versionRegistrationCheck?.versionField || '').trim(),
        versionKeys: Array.isArray(payload.versionRegistrationCheck?.versionKeys)
          ? Array.from(new Set(payload.versionRegistrationCheck.versionKeys.map((item) => String(item || '').trim()).filter(Boolean)))
          : [],
        // 状态过滤默认关闭：留空=不过滤任何状态（含已关闭工单都参与对账）。
        excludedStatuses: Array.isArray(payload.versionRegistrationCheck?.excludedStatuses)
          ? Array.from(new Set(payload.versionRegistrationCheck.excludedStatuses.map((item) => String(item || '').trim()).filter(Boolean)))
          : [],
        minVersion: String(payload.versionRegistrationCheck?.minVersion || '').trim(),
        maxVersion: String(payload.versionRegistrationCheck?.maxVersion || '').trim(),
        pageSize: Math.min(Math.max(Number(payload.versionRegistrationCheck?.pageSize || 500), 1), 500),
        receivers: Array.isArray(payload.versionRegistrationCheck?.receivers)
          ? Array.from(new Set(payload.versionRegistrationCheck.receivers.flatMap((item) => String(item || '').split(',')).map((item) => item.trim()).filter(Boolean)))
          : [],
        messageTemplate: String(payload.versionRegistrationCheck?.messageTemplate || '').trim(),
        rowTemplate: String(payload.versionRegistrationCheck?.rowTemplate || '').trim(),
        mismatchRowTemplate: String(payload.versionRegistrationCheck?.mismatchRowTemplate || '').trim(),
        maxRowsInMessage: Math.max(Number(payload.versionRegistrationCheck?.maxRowsInMessage || 100), 1),
      }
      payload.aiClassification = {
        enabled: Boolean(payload.aiClassification?.enabled),
        runOnExternalSync: Boolean(payload.aiClassification?.runOnExternalSync),
        runOnRemotePull: Boolean(payload.aiClassification?.runOnRemotePull),
        runOnManualCreate: Boolean(payload.aiClassification?.runOnManualCreate),
        runOnBitablePull: Boolean(payload.aiClassification?.runOnBitablePull),
        runOnSnowPull: Boolean(payload.aiClassification?.runOnSnowPull),
        runOnSgPull: Boolean(payload.aiClassification?.runOnSgPull),
        runOnStatusChange: Boolean(payload.aiClassification?.runOnStatusChange),
        statusChangeTriggerStatuses: Array.isArray(payload.aiClassification?.statusChangeTriggerStatuses)
          ? Array.from(new Set(payload.aiClassification.statusChangeTriggerStatuses.map((item) => String(item || '').trim()).filter(Boolean)))
          : [],
        statusChangeForceReclassify: Boolean(payload.aiClassification?.statusChangeForceReclassify),
        providerCode: String(payload.aiClassification?.providerCode || '').trim(),
        modelName: String(payload.aiClassification?.modelName || '').trim(),
        promptCode: String(payload.aiClassification?.promptCode || '').trim() || 'ticket_stat_classify_default',
        timeoutSec: Math.min(Math.max(Number(payload.aiClassification?.timeoutSec) || 90, 10), 600),
        moduleOptions: Array.isArray(payload.aiClassification?.moduleOptions)
          ? Array.from(new Set(payload.aiClassification.moduleOptions.map((item) => String(item || '').trim()).filter(Boolean)))
          : [],
        // AI 模块回填置信度阈值：保存口径与加载归一化一致（0~1，0=不限制）
        moduleConfidenceThreshold: normalizeModuleConfidenceThreshold(payload.aiClassification?.moduleConfidenceThreshold),
      }
      payload.aiSyncExtract = {
        externalPushEnabled: Boolean(payload.aiSyncExtract?.externalPushEnabled),
        remotePullEnabled: Boolean(payload.aiSyncExtract?.remotePullEnabled),
        bitablePullEnabled: Boolean(payload.aiSyncExtract?.bitablePullEnabled),
        snowPullEnabled: Boolean(payload.aiSyncExtract?.snowPullEnabled),
        sgPullEnabled: Boolean(payload.aiSyncExtract?.sgPullEnabled),
        manualCreateEnabled: Boolean(payload.aiSyncExtract?.manualCreateEnabled),
        providerCode: String(payload.aiSyncExtract?.providerCode || '').trim(),
        modelName: String(payload.aiSyncExtract?.modelName || '').trim(),
        promptCode: String(payload.aiSyncExtract?.promptCode || '').trim() || 'ticket_sync_extract_default',
        extractFields: Array.isArray(payload.aiSyncExtract?.extractFields)
          ? Array.from(new Set(payload.aiSyncExtract.extractFields.map((item) => String(item || '').trim()).filter(Boolean)))
          : ['storeName', 'posNo', 'scoNo', 'logDate', 'versionKey'],
        timeoutSec: Math.min(Math.max(Number(payload.aiSyncExtract?.timeoutSec) || 90, 10), 600),
      }
      payload.translateConfig = {
        enabled: Boolean(payload.translateConfig?.enabled),
        providerCode: String(payload.translateConfig?.providerCode || '').trim(),
        modelName: String(payload.translateConfig?.modelName || '').trim(),
        promptCode: String(payload.translateConfig?.promptCode || '').trim() || 'ticket_translate_default',
        translateOnExternalSync: payload.translateConfig?.translateOnExternalSync !== false,
        translateOnRemotePull: payload.translateConfig?.translateOnRemotePull !== false,
        translateOnBitablePull: payload.translateConfig?.translateOnBitablePull !== false,
        translateOnManualCreate: Boolean(payload.translateConfig?.translateOnManualCreate),
        translateOnSnowPull: Boolean(payload.translateConfig?.translateOnSnowPull),
        translateOnSgPull: Boolean(payload.translateConfig?.translateOnSgPull),
        timeoutSec: Math.min(Math.max(Number(payload.translateConfig?.timeoutSec) || 90, 10), 600),
      }
      payload.titleSummaryConfig = {
        enabled: Boolean(payload.titleSummaryConfig?.enabled),
        providerCode: String(payload.titleSummaryConfig?.providerCode || '').trim(),
        modelName: String(payload.titleSummaryConfig?.modelName || '').trim(),
        promptCode: String(payload.titleSummaryConfig?.promptCode || '').trim() || 'ticket_title_summary_default',
        timeoutSec: Math.min(Math.max(Number(payload.titleSummaryConfig?.timeoutSec) || 90, 10), 600),
      }
      payload.knowledgeConfig = {
        enabled: Boolean(payload.knowledgeConfig?.enabled),
        providerCode: String(payload.knowledgeConfig?.providerCode || '').trim(),
        modelName: String(payload.knowledgeConfig?.modelName || '').trim(),
        promptCode: String(payload.knowledgeConfig?.promptCode || '').trim() || 'ticket_knowledge_extract_default',
        timeoutSec: Math.min(Math.max(Number(payload.knowledgeConfig?.timeoutSec) || 90, 10), 600),
      }
      payload.statusSummaryConfig = {
        enabled: Boolean(payload.statusSummaryConfig?.enabled),
        providerCode: String(payload.statusSummaryConfig?.providerCode || '').trim(),
        modelName: String(payload.statusSummaryConfig?.modelName || '').trim(),
        promptCode: String(payload.statusSummaryConfig?.promptCode || '').trim() || 'ticket_status_summary_default',
        runOnStatusChange: payload.statusSummaryConfig?.runOnStatusChange !== false,
        statusChangeTriggerStatuses: Array.isArray(payload.statusSummaryConfig?.statusChangeTriggerStatuses)
          ? Array.from(new Set(payload.statusSummaryConfig.statusChangeTriggerStatuses.map((item) => String(item || '').trim()).filter(Boolean)))
          : ['closed'],
        regenerateOnReTrigger: payload.statusSummaryConfig?.regenerateOnReTrigger !== false,
        maxInputChars: Math.max(Number(payload.statusSummaryConfig?.maxInputChars) || 12000, 2000),
        timeoutSec: Math.min(Math.max(Number(payload.statusSummaryConfig?.timeoutSec) || 90, 10), 600),
      }
      // 附件识别段保存映射：与后端归一化口径一致（数量上限下限1、字节10KB~50MB、MIME小写去重）
      payload.imageRecognizeConfig = {
        enabled: Boolean(payload.imageRecognizeConfig?.enabled),
        providerCode: String(payload.imageRecognizeConfig?.providerCode || '').trim(),
        modelName: String(payload.imageRecognizeConfig?.modelName || '').trim(),
        promptCode: String(payload.imageRecognizeConfig?.promptCode || '').trim() || 'ticket_image_recognize_default',
        timeoutSec: Math.min(Math.max(Number(payload.imageRecognizeConfig?.timeoutSec) || 120, 10), 600),
        recognizeOnIngest: Boolean(payload.imageRecognizeConfig?.recognizeOnIngest),
        injectIntoSyncExtract: payload.imageRecognizeConfig?.injectIntoSyncExtract !== false,
        injectIntoClassification: payload.imageRecognizeConfig?.injectIntoClassification !== false,
        injectIntoAnalysis: payload.imageRecognizeConfig?.injectIntoAnalysis !== false,
        maxImagesPerTicket: Math.max(Number(payload.imageRecognizeConfig?.maxImagesPerTicket) || 5, 1),
        maxImageBytes: Math.min(Math.max(Number(payload.imageRecognizeConfig?.maxImageBytes) || 5242880, 10240), 52428800),
        allowedMimeTypes: Array.from(
          new Set(
            (Array.isArray(payload.imageRecognizeConfig?.allowedMimeTypes) ? payload.imageRecognizeConfig.allowedMimeTypes : [])
              .map((item) => String(item || '').trim().toLowerCase())
              .filter((item) => /^[\w.+-]+\/[\w.+-]+$/.test(item))
          )
        ),
      }
      // 门店级联提取段保存映射：与后端归一化口径一致（候选上限1~20）
      payload.storeExtractionConfig = {
        enabled: Boolean(payload.storeExtractionConfig?.enabled),
        tail3Enabled: payload.storeExtractionConfig?.tail3Enabled !== false,
        reporterCandidatesEnabled: payload.storeExtractionConfig?.reporterCandidatesEnabled !== false,
        imageStoreCandidatesEnabled: payload.storeExtractionConfig?.imageStoreCandidatesEnabled !== false,
        maxCandidates: Math.min(Math.max(Number(payload.storeExtractionConfig?.maxCandidates) || 8, 1), 20),
      }
      // automationConfig 重建必须覆盖全部 21 个开关键（含 SnowPull/SgPull 各三键），
      // 漏键会被后端默认值兜底为 false，导致场景×步骤总表中 ServiceNow/SG 列开关保存后回弹关闭。
      payload.automationConfig = {
        autoIdentifyOnExternalSync: Boolean(payload.automationConfig?.autoIdentifyOnExternalSync),
        autoIdentifyOnRemotePull: Boolean(payload.automationConfig?.autoIdentifyOnRemotePull),
        autoIdentifyOnBitablePull: payload.automationConfig?.autoIdentifyOnBitablePull !== false,
        autoIdentifyOnManualCreate: Boolean(payload.automationConfig?.autoIdentifyOnManualCreate),
        autoIdentifyOnSnowPull: Boolean(payload.automationConfig?.autoIdentifyOnSnowPull),
        autoIdentifyOnSgPull: Boolean(payload.automationConfig?.autoIdentifyOnSgPull),
        autoLogPullOnExternalSync: Boolean(payload.automationConfig?.autoLogPullOnExternalSync),
        autoLogPullOnRemotePull: Boolean(payload.automationConfig?.autoLogPullOnRemotePull),
        autoLogPullOnBitablePull: Boolean(payload.automationConfig?.autoLogPullOnBitablePull),
        autoLogPullOnManualCreate: Boolean(payload.automationConfig?.autoLogPullOnManualCreate),
        autoLogPullOnSnowPull: Boolean(payload.automationConfig?.autoLogPullOnSnowPull),
        autoLogPullOnSgPull: Boolean(payload.automationConfig?.autoLogPullOnSgPull),
        autoAiAnalysisOnExternalSync: Boolean(payload.automationConfig?.autoAiAnalysisOnExternalSync),
        autoAiAnalysisOnRemotePull: Boolean(payload.automationConfig?.autoAiAnalysisOnRemotePull),
        autoAiAnalysisOnBitablePull: Boolean(payload.automationConfig?.autoAiAnalysisOnBitablePull),
        autoAiAnalysisOnManualCreate: Boolean(payload.automationConfig?.autoAiAnalysisOnManualCreate),
        autoAiAnalysisOnSnowPull: Boolean(payload.automationConfig?.autoAiAnalysisOnSnowPull),
        autoAiAnalysisOnSgPull: Boolean(payload.automationConfig?.autoAiAnalysisOnSgPull),
      }
      payload.automationNotification = {
        enabled: Boolean(payload.automationNotification?.enabled),
        pushIds: Array.from(
          new Set(
            (Array.isArray(payload.automationNotification?.pushIds)
              ? payload.automationNotification.pushIds
              : [])
              .map(Number)
              .filter((item) => Number.isFinite(item) && item > 0)
          )
        ),
        success: { push: payload.automationNotification?.success?.push !== false },
        failed: { push: payload.automationNotification?.failed?.push !== false },
        messageTemplate: String(payload.automationNotification?.messageTemplate || '').trim(),
      }
      payload.automationScope = {
        enabled: Boolean(payload.automationScope?.enabled),
        moduleIds: Array.from(
          new Set(
            (Array.isArray(payload.automationScope?.moduleIds) ? payload.automationScope.moduleIds : [])
              .map((item) => String(item || '').trim())
              .filter((item) => /^\d+$/.test(item) && Number(item) > 0)
          )
        ),
        moduleCodes: Array.from(
          new Set(
            (Array.isArray(payload.automationScope?.moduleCodes) ? payload.automationScope.moduleCodes : [])
              .map((item) => String(item || '').trim())
              .filter(Boolean)
          )
        ),
        moduleNameIncludes: Array.from(
          new Set(
            (Array.isArray(payload.automationScope?.moduleNameIncludes)
              ? payload.automationScope.moduleNameIncludes
              : [])
              .map((item) => String(item || '').trim())
              .filter(Boolean)
          )
        ),
        applyToStatisticsDefault: payload.automationScope?.applyToStatisticsDefault !== false,
      }
      payload.externalSyncRequiredFields = Array.isArray(payload.externalSyncRequiredFields)
        ? Array.from(new Set(payload.externalSyncRequiredFields.map((item) => String(item || '').trim()).filter(Boolean)))
        : payload.externalFieldModel.fields.filter((item) => item.required).map((item) => item.fieldName)
      payload.statClassification = normalizeStatClassificationConfig(payload.statClassification)

      await saveTicketSyncAutomationConfig(payload)
      proxy.$modal.msgSuccess(i18n.global.t('ticketSyncPanels.config.saveSuccess'))
      loadConfig()
    } catch (error) {
      proxy.$modal.msgError(error?.message || i18n.global.t('ticketSyncPanels.config.saveFailed'))
    } finally {
      saving.value = false
    }
  }

  // === Stat option management ===
  function addStatOption(groupKey) {
    if (!Array.isArray(form.statClassification[groupKey])) {
      form.statClassification[groupKey] = []
    }
    form.statClassification[groupKey].push({
      value: '',
      label: '',
      remark: '',
      ...(groupKey === 'issueTypes' || groupKey === 'resolutions' || groupKey === 'problemPatterns' ? { isProblem: null } : {}),
      ...(groupKey === 'problemPatterns'
        ? {
            moduleCode: '',
            issueTypeId: '',
            rootCauseType: '',
            resolutionCode: '',
            description: '',
            positiveExamples: [],
            negativeExamples: [],
            enabled: true,
          }
        : {}),
    })
  }

  function removeStatOption(groupKey, index) {
    if (!Array.isArray(form.statClassification[groupKey])) return
    form.statClassification[groupKey].splice(index, 1)
  }

  /** 新增一个旧分类候选：弹输入框，非空且不重复时加入清单。 */
  function addCategoryCandidate() {
    ElMessageBox.prompt(i18n.global.t('ticketSyncPanels.config.categoryNamePrompt'), i18n.global.t('ticketSyncPanels.config.addCategoryTitle'), {
      confirmButtonText: i18n.global.t('ticketSyncPanels.common.confirm'),
      cancelButtonText: i18n.global.t('ticketSyncPanels.common.cancel'),
      inputPattern: /\S+/,
      inputErrorMessage: i18n.global.t('ticketSyncPanels.config.categoryNameRequired'),
    })
      .then(({ value }) => {
        const text = String(value || '').trim()
        if (!text) return
        if (!Array.isArray(form.statClassification.categories)) {
          form.statClassification.categories = []
        }
        if (form.statClassification.categories.includes(text)) {
          ElMessage.warning(i18n.global.t('ticketSyncPanels.config.categoryExists', { text }))
          return
        }
        form.statClassification.categories.push(text)
      })
      .catch(() => {})
  }

  /** 删除指定下标的旧分类候选。 */
  function removeCategoryCandidate(index) {
    if (!Array.isArray(form.statClassification.categories)) return
    form.statClassification.categories.splice(index, 1)
  }

  function addExternalClassificationMapping() {
    form.externalClassificationMappings.push({ ruleId: '', enabled: true, priority: 100, sourceField: '', operator: 'equals', matchValues: [], issueTypeId: '' })
  }

  function removeExternalClassificationMapping(index) {
    form.externalClassificationMappings.splice(index, 1)
  }

  function addCustomTrendMetric() {
    form.customTrendMetrics.push({ metricCode: '', label: '', enabled: true, overlapMode: 'allow', groups: [] })
  }

  function removeCustomTrendMetric(index) {
    form.customTrendMetrics.splice(index, 1)
  }

  function addCustomTrendMetricGroup(metric) {
    metric.groups.push({ groupCode: '', label: '', priority: 100, conditionMode: 'all', conditions: [] })
  }

  function addCustomTrendMetricCondition(group) {
    group.conditions.push({ sourceField: 'issueTypeId', operator: 'in', matchValues: [] })
  }

  function loadRemoteCredentialOptions() {
    return listCredentialBindingOptions('ticket_remote_sync').then((res) => { remoteCredentialOptions.value = res.data || [] }).catch(() => { remoteCredentialOptions.value = [] })
  }

  const snowCredentialOptions = ref([])

  function loadSnowCredentialOptions() {
    return listCredentialBindingOptions('ticket_servicenow_pull')
      .then((res) => { snowCredentialOptions.value = res.data || [] })
      .catch(() => { snowCredentialOptions.value = [] })
  }

  // 接单回写写凭据选项：业务类型 ticket_servicenow_write（选配，留空复用拉取凭据）
  const snowWriteCredentialOptions = ref([])

  function loadSnowWriteCredentialOptions() {
    return listCredentialBindingOptions('ticket_servicenow_write')
      .then((res) => { snowWriteCredentialOptions.value = res.data || [] })
      .catch(() => { snowWriteCredentialOptions.value = [] })
  }

  // SG 提取凭证选项：业务类型 ticket_sg_otrs_pull
  const sgCredentialOptions = ref([])

  function loadSgCredentialOptions() {
    return listCredentialBindingOptions('ticket_sg_otrs_pull')
      .then((res) => { sgCredentialOptions.value = res.data || [] })
      .catch(() => { sgCredentialOptions.value = [] })
  }

  function addSnowPullFieldMapping(tableIndex) {
    const table = form.snowPull.tables[tableIndex]
    if (!table) return
    if (!Array.isArray(table.fieldMappings)) {
      table.fieldMappings = []
    }
    table.fieldMappings.push({ sourceField: '', targetField: '' })
  }

  function removeSnowPullFieldMapping(tableIndex, rowIndex) {
    const table = form.snowPull.tables[tableIndex]
    if (!table || !Array.isArray(table.fieldMappings)) return
    table.fieldMappings.splice(rowIndex, 1)
  }

  // === SN 回写字段映射行辅助 ===
  // 行内 valueMapText（"内部值=选项文本"逗号分隔文本）是 UI 便捷形态，
  // 保存时在 payload 构建处解析回 valueMap 对象；回填时反向生成该文本列。
  function addSnowWritebackMapping() {
    if (!Array.isArray(form.snowPull.bitableWriteback.fieldMappings)) {
      form.snowPull.bitableWriteback.fieldMappings = []
    }
    form.snowPull.bitableWriteback.fieldMappings.push({
      bitableField: '',
      ticketField: '',
      valueType: '',
      // 新行允许字段元数据联动；用户手选后关闭自动建议，此标记不参与保存。
      valueTypeAuto: true,
      valueMap: [],
      valueMapText: '',
      emailField: '',
      // 超链接显示文本来源内部字段（url 类型专用，新增行默认空=显示链接本身）
      linkText: '',
      // 仅填空开关（模块列等对端人工维护口径）：目标列已有值时跳过写入
      fillIfEmpty: false,
      // 空值清空开关（默认关）：内部字段无值且目标列有值时清空表格单元格
      clearWhenEmpty: false,
    })
  }

  function removeSnowWritebackMapping(rowIndex) {
    if (!Array.isArray(form.snowPull.bitableWriteback.fieldMappings)) return
    form.snowPull.bitableWriteback.fieldMappings.splice(rowIndex, 1)
  }

  // === SG 回写字段映射行辅助（复用 SN 回写模式，valueMapText 便捷文本列口径一致） ===
  function addSgWritebackMapping() {
    if (!Array.isArray(form.sgPull.bitableWriteback.fieldMappings)) {
      form.sgPull.bitableWriteback.fieldMappings = []
    }
    form.sgPull.bitableWriteback.fieldMappings.push({
      bitableField: '',
      ticketField: '',
      valueType: '',
      // 新行允许字段元数据联动；用户手选后关闭自动建议，此标记不参与保存。
      valueTypeAuto: true,
      valueMap: [],
      valueMapText: '',
      emailField: '',
      // 超链接显示文本来源内部字段（url 类型专用，新增行默认空=显示链接本身）
      linkText: '',
      // 仅填空开关（模块列等对端人工维护口径）：目标列已有值时跳过写入
      fillIfEmpty: false,
      // 空值清空开关（默认关）：内部字段无值且目标列有值时清空表格单元格
      clearWhenEmpty: false,
    })
  }

  function removeSgWritebackMapping(rowIndex) {
    if (!Array.isArray(form.sgPull.bitableWriteback.fieldMappings)) return
    form.sgPull.bitableWriteback.fieldMappings.splice(rowIndex, 1)
  }

  // 人员槽位的池形态 UI 辅助字段默认值（新增/回填统一补全，保证切"人员池"时渲染不缺键）
  function buildAssignmentSlotDefaults() {
    return {
      mode: 'user',
      userId: undefined,
      email: '',
      poolMembers: [],
      lowThreshold: 3,
      highThreshold: 10,
      cap: 0,
      sharedSelection: false,
      customerStatusesText: '',
      fallback: { mode: 'user', userId: undefined, email: '' },
    }
  }

  function addTicketAssignmentRule() {
    form.ticketAssignments.rules.push({
      name: '',
      condition: '',
      currentAssignee: buildAssignmentSlotDefaults(),
      firstLine: buildAssignmentSlotDefaults(),
      internalOwner: buildAssignmentSlotDefaults(),
    })
  }

  function removeTicketAssignmentRule(index) {
    if (!Array.isArray(form.ticketAssignments.rules)) return
    form.ticketAssignments.rules.splice(index, 1)
  }

  function handleAssignmentPersonModeChange(slot) {
    // 模式切换时清空另一来源的值：user/email 互斥清空；pool 保留池配置独立编辑（保存层按形态分流提交）。
    // 注意：el-radio-group 的 change 事件在 nextTick 后触发（晚于渲染），切池所需的池结构
    // 不能依赖此处补齐——新增/回填层统一用 buildAssignmentSlotDefaults 带全字段，这里仅兜底。
    if (slot.mode === 'user') {
      slot.email = ''
    } else if (slot.mode === 'email') {
      slot.userId = undefined
    }
    if (slot.mode === 'pool') {
      if (!Array.isArray(slot.poolMembers)) slot.poolMembers = []
      if (slot.lowThreshold === undefined) slot.lowThreshold = 3
      if (slot.highThreshold === undefined) slot.highThreshold = 10
      if (slot.cap === undefined) slot.cap = 0
      if (slot.sharedSelection === undefined) slot.sharedSelection = false
      if (slot.customerStatusesText === undefined) slot.customerStatusesText = ''
      if (!slot.fallback || typeof slot.fallback !== 'object') slot.fallback = { mode: 'user', userId: undefined, email: '' }
    }
  }

  function addTicketFieldRule() {
    form.ticketFieldRules.rules.push({ name: '', condition: '', projectId: 0, moduleId: 0, ticketStore: '' })
  }

  function removeTicketFieldRule(index) {
    if (!Array.isArray(form.ticketFieldRules.rules)) return
    form.ticketFieldRules.rules.splice(index, 1)
  }

  function addCustomStatisticsProfile() {
    form.customStatisticsProfiles.push({
      profileCode: '', label: '', enabled: true, timeField: 'submitTime',
      timeRange: { mode: 'today', rollingDays: 1, startTime: '', endTime: '' },
      scope: { projectIds: [], moduleIds: [], moduleCodes: [], issueTypeIds: [], problemPatternCodes: [] },
      grouping: { mode: 'field', sourceField: 'status', overlapMode: 'allow', includeUnmatched: true, groups: [] },
      notification: {
        enabled: false, sendMode: 'push_config', pushIds: [], appChatIds: [], appId: '', appSecret: '',
        messageFormat: 'text', messageTemplate: '', includeTopTickets: false, topTicketLimit: 10,
      },
    })
  }

  function removeCustomStatisticsProfile(index) {
    form.customStatisticsProfiles.splice(index, 1)
  }

  function addCustomStatisticsGroup(profile) {
    profile.grouping.groups.push({ groupCode: '', label: '', priority: 100, conditionMode: 'all', conditions: [] })
  }

  function addCustomStatisticsCondition(group) {
    group.conditions.push({ sourceField: 'status', operator: 'in', matchValues: [] })
  }

  function addExternalFieldModel() {
    if (!Array.isArray(form.externalFieldModel.fields)) {
      form.externalFieldModel.fields = []
    }
    form.externalFieldModel.fields.push({
      fieldName: '',
      label: '',
      required: false,
      snowRequired: false,
      category: 'custom',
      description: '',
    })
  }

  function removeExternalFieldModel(index) {
    if (!Array.isArray(form.externalFieldModel.fields)) return
    form.externalFieldModel.fields.splice(index, 1)
  }

  function addBitablePullFieldMapping() {
    if (!Array.isArray(form.bitablePull.fieldMappings)) {
      form.bitablePull.fieldMappings = []
    }
    form.bitablePull.fieldMappings.push({ sourceField: '', targetField: '', defaultValue: '', joinSeparator: ',' })
  }

  function removeBitablePullFieldMapping(index) {
    if (!Array.isArray(form.bitablePull.fieldMappings)) {
      return
    }
    form.bitablePull.fieldMappings.splice(index, 1)
  }

  return {
    loading, saving, workflowStatusOptions, remoteCredentialOptions, snowCredentialOptions, snowWriteCredentialOptions, sgCredentialOptions,
    mappingTexts, posPatternsText, scoPatternsText, versionPatternsText,
    mappingSections, notifySendModes,
    externalSyncRequiredFieldOptions, personDataSourceOptions,
    summaryDataSourceOptions, personLocalTimeFieldOptions,
    summaryTimeFieldOptions, externalFieldModelOptions,
    rules, remoteRules, defaultStatClassification,
    form, createDefaultForm,
    normalizeArray, normalizeStatOptionRows, normalizeStatClassificationConfig,
    normalizeDateTimeText, normalizeWorkflowStatusOptions, parseJsonArray,
    applyConfig, loadConfig, loadWorkflowStatuses, loadRemoteCredentialOptions, loadSnowCredentialOptions, loadSnowWriteCredentialOptions, loadSgCredentialOptions,
    validateElForm, handleSave,
    addStatOption, removeStatOption, addCategoryCandidate, removeCategoryCandidate, addExternalFieldModel,
    addExternalClassificationMapping, removeExternalClassificationMapping,
    addCustomTrendMetric, removeCustomTrendMetric, addCustomTrendMetricGroup, addCustomTrendMetricCondition,
    addCustomStatisticsProfile, removeCustomStatisticsProfile, addCustomStatisticsGroup, addCustomStatisticsCondition,
    removeExternalFieldModel, addBitablePullFieldMapping, removeBitablePullFieldMapping,
    addSnowPullFieldMapping, removeSnowPullFieldMapping,
    addSnowWritebackMapping, removeSnowWritebackMapping,
    addSgWritebackMapping, removeSgWritebackMapping,
    addTicketAssignmentRule, removeTicketAssignmentRule, handleAssignmentPersonModeChange,
    addTicketFieldRule, removeTicketFieldRule,
  }
}
