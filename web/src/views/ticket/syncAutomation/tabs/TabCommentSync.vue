<!--
  评论同步页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>工单评论同步</span>
                <el-tag type="warning" effect="plain">默认关闭</el-tag>
              </div>
            </template>

            <el-form :model="form.messageSync" label-width="170px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用评论同步">
                    <el-switch
                      v-model="form.messageSync.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="Webhook 入站">
                    <el-switch
                      v-model="form.messageSync.feishuEventEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="长连接入站">
                    <el-switch
                      v-model="form.messageSync.feishuWsEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="长连接 Token">
                    <el-input
                      v-model="form.messageSync.feishuWsVerificationToken"
                      placeholder="飞书事件订阅 Verification Token，可空"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="长连接 Encrypt Key">
                    <el-input
                      v-model="form.messageSync.feishuWsEncryptKey"
                      placeholder="飞书事件订阅 Encrypt Key，可空"
                      show-password
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="卡片快捷操作">
                    <el-switch
                      v-model="form.messageSync.cardActionEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="@机器人AI指令">
                    <el-switch
                      v-model="form.messageSync.aiCommandEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="@机器人自由问答">
                    <el-switch
                      v-model="form.messageSync.aiFreeCommandEnabled"
                      :disabled="!form.messageSync.aiCommandEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      开启后 @机器人 说任意问题（非指令消息）时，AI 结合工单上下文回答并回帖话题；指令意图（分析/统计/拉日志/帮助）不受此开关影响
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="自由问答Provider">
                    <el-select
                      v-model="form.messageSync.aiFreeCommandConfig.providerCode"
                      :disabled="!form.messageSync.aiFreeCommandEnabled"
                      filterable
                      clearable
                      placeholder="留空回退 AI 分类任务配置"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in lightProviderOptions"
                        :key="item.providerCode"
                        :label="formatProviderOptionLabel(item)"
                        :value="item.providerCode"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="自由问答模型">
                    <el-input
                      v-model="form.messageSync.aiFreeCommandConfig.modelName"
                      :disabled="!form.messageSync.aiFreeCommandEnabled"
                      placeholder="留空用 Provider 默认模型"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="自由问答超时(秒)">
                    <el-input-number
                      v-model="form.messageSync.aiFreeCommandConfig.timeoutSec"
                      :disabled="!form.messageSync.aiFreeCommandEnabled"
                      :min="10"
                      :max="600"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="允许群 chat_id">
                    <el-select
                      v-model="form.messageSync.allowedChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="留空表示不限制群"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="忽略机器人 open_id">
                    <el-select
                      v-model="form.messageSync.ignoreBotOpenIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="用于避免机器人自发消息回流"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="对账回看窗口(分钟)">
                    <el-input-number
                      v-model="form.messageSync.reconcileLookbackMinutes"
                      :min="5"
                      :max="1440"
                      :step="10"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="对账群 chat_id">
                    <el-select
                      v-model="form.messageSync.reconcileChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="留空回退使用允许群 chat_id"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <div class="mapping-desc">
                    长连接无法保证消息必达（断链、重启、队列满都可能漏消息），建议配合
                    「飞书群消息对账兜底」定时任务按上面的回看窗口定时拉取群历史消息自动补录；
                    对账群必须同时在该页"允许群 chat_id"白名单内。
                  </div>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="飞书评论写入工单">
                    <el-switch
                      v-model="form.messageSync.syncFeishuCommentToTicket"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="飞书评论写入多维">
                    <el-switch
                      v-model="form.messageSync.syncFeishuCommentToBitable"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="系统评论写入多维">
                    <el-switch
                      v-model="form.messageSync.syncTicketCommentToBitable"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="系统评论发到话题">
                    <el-switch
                      v-model="form.messageSync.syncTicketCommentToFeishuThread"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="多维新增同步话题">
                    <el-switch
                      v-model="form.messageSync.syncBitableNewStepToFeishuThread"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="排查过程字段">
                    <el-input
                      v-model="form.messageSync.bitableStepReasonField"
                      placeholder="默认 stepReason"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="工单号字段">
                    <el-input
                      v-model="form.messageSync.bitableTicketNoField"
                      placeholder="默认 ticketNo"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="追加格式">
                    <el-input
                      v-model="form.messageSync.appendStepReasonFormat"
                      placeholder="{date} {user}：{content}"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>
</template>

<script setup name="TicketSyncCommentSync">
  import { inject } from 'vue';

  // 共享上下文注入：解构出的 ref/computed/函数与父组件同一实例，跨页签共享状态不变
  const {
    personReceiversText,
    versionCheckReceiversText,
    versionCheckVersionKeysText,
    mentionFieldOptions,
    loading,
    saving,
    workflowStatusOptions,
    form,
    mappingTexts,
    posPatternsText,
    scoPatternsText,
    versionPatternsText,
    mappingSections,
    notifySendModes,
    personDataSourceOptions,
    summaryDataSourceOptions,
    personLocalTimeFieldOptions,
    summaryTimeFieldOptions,
    externalFieldModelOptions,
    rules,
    remoteRules,
    remoteCredentialOptions,
    snowCredentialOptions,
    loadConfig,
    loadRemoteCredentialOptions,
    loadSnowCredentialOptions,
    loadWorkflowStatuses,
    handleSave,
    addStatOption,
    removeStatOption,
    addCategoryCandidate,
    removeCategoryCandidate,
    addExternalFieldModel,
    removeExternalFieldModel,
    addBitablePullFieldMapping,
    removeBitablePullFieldMapping,
    addSnowPullFieldMapping,
    removeSnowPullFieldMapping,
    addTicketAssignmentRule,
    removeTicketAssignmentRule,
    handleAssignmentPersonModeChange,
    addTicketFieldRule,
    removeTicketFieldRule,
    addExternalClassificationMapping,
    removeExternalClassificationMapping,
    addCustomTrendMetric,
    removeCustomTrendMetric,
    addCustomTrendMetricGroup,
    addCustomTrendMetricCondition,
    addCustomStatisticsProfile,
    removeCustomStatisticsProfile,
    addCustomStatisticsGroup,
    addCustomStatisticsCondition,
    logPullExternalLoading,
    logPullExternalSaving,
    logPullExternalGroups,
    logPullExternalGroupKeys,
    logPullExternalEnvironmentOptions,
    logPullExternalVendorFilterOptions,
    logPullExternalCredentialBindingOptions,
    logPullExternalLoadConfig,
    logPullExternalAddGroup,
    logPullExternalRemoveGroup,
    logPullExternalAddEnvItem,
    logPullExternalRemoveEnvItem,
    logPullExternalUpdateGroupLabel,
    logPullExternalUpdateItemConfig,
    logPullExternalHandleSave,
    logPullExternalGetItemKeysForGroup,
    logPullStorageLoading,
    logPullStorageSaving,
    logPullStorage,
    logPullVersionExtractPatternsText,
    logPullStorageLoadConfig,
    logPullStorageHandleSave,
    logPullExternalUpdateGroupDefaultItem,
    allStatisticFieldOptions,
    customStatisticsFields,
    customStatisticsTimeFields,
    statisticFieldOptions,
    isCustomTrendEmptyOperator,
    getCustomTrendConditionValueOptions,
    customTrendEnumOptions,
    customTrendEnumOptionsLoaded,
    ensureCustomTrendEnumOptions,
    fieldRuleProjectOptions,
    fieldRuleModuleOptions,
    assignmentRoleSlots,
    snowFieldOptions,
    sceneMatrixScenes,
    sceneMatrixRows,
    connectionPreviewRows,
    mappingDialogVisible,
    logPullDialogVisible,
    assignmentDialogVisible,
    fieldRuleDialogVisible,
    fieldModelDialogVisible,
    groupPushDialogVisible,
    bitableMappingDialogVisible,
    snowMappingDialogVisible,
    statEnumDialogVisible,
    snowActiveMappingTable,
    snowActiveMappingTableIndex,
    openSnowMappingDialog,
    appStore,
    isMobile,
    configDialogAttrs,
    groupPushSendModeLabel,
    groupPushMentionRuleCount,
    pushOptionsLoading,
    pushOptions,
    analysisProviderOptions,
    lightProviderOptions,
    lightModelOptionsMap,
    promptOptions,
    groupSendLoading,
    memberSyncStatus,
    memberSyncRefreshing,
    groupMessageDialog,
    memberMentionOptions,
    memberSearchLoading,
    memberSearchTimer,
    memberOpenIdMap,
    personPreviewLoading,
    personRunLoading,
    summaryRunLoading,
    customStatisticsRunLoading,
    autoCategoryStatsLoading,
    autoCategoryRunLoading,
    bitablePullFieldsLoading,
    manualAutomationLoading,
    bitablePullFieldsLoaded,
    personPreviewResult,
    autoCategoryStats,
    autoCategoryRegexText,
    bitablePullFieldOptions,
    groupSendForm,
    manualAutomationForm,
    personQueryForm,
    summaryRunForm,
    customStatisticsRunForm,
    versionCheckRunLoading,
    versionCheckRunForm,
    versionCheckRunResult,
    customStatisticsRunResult,
    autoCategoryForm,
    addPriorityRoute,
    formatProviderOptionLabel,
    formatPromptOptionLabel,
    handleProviderModelChange,
    preloadModelOptions,
    loadAiOptions,
    normalizeOptionalInt,
    normalizeOptionalEmail,
    validatePersonQuery,
    handlePreviewPersonReminder,
    handleRunPersonReminder,
    handleRunSummaryReport,
    handleRunVersionRegistrationCheck,
    handleRunCustomStatistics,
    buildBitablePullPreviewPayload,
    handleRunManualAutomation,
    handlePreviewBitablePullFields,
    handleBitablePullFieldSelectVisibleChange,
    parseAutoCategoryRegexRules,
    parseAutoCategoryTicketNos,
    buildAutoCategoryPayload,
    executeBatchReclassify,
    handleLoadAutoCategoryStats,
    handleBatchReclassifyByConfig,
    handleForceReclassifyAll,
    handleSendGroupPushByTicket,
    loadMemberSyncStatus,
    handleRefreshGroupMembers,
    openGroupMessageDialog,
    handleMemberSearch,
    handleSendGroupMessage,
    loadPushOptions,
    loadedTabNames,
    tabDataLoaders,
    handleConfigTabChange,
    openFieldRuleDialog,
    logPullConfigLoaded,
    openLogPullDialog,
  } = inject('syncAutomationCtx');
</script>
