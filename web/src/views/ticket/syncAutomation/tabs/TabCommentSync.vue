<!--
  评论同步页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.commentSync.cardTitle') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.commentSync.disabledByDefault') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="messageSyncDialogVisible = true"
                >
                  {{ $t('ticketSyncPanels.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.messageSync.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.commentSync.webhookInbound') }}：
                  {{ form.messageSync.feishuEventEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.wsInbound') }}：
                  {{ form.messageSync.feishuWsEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.commentSync.botCapability') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.commentSync.cardQuickAction') }}：{{ form.messageSync.cardActionEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.botAiCommand') }}：
                  {{ form.messageSync.aiCommandEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.freeQa') }}：
                  {{ form.messageSync.aiFreeCommandEnabled ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.commentSync.commentInterop') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.commentSync.feishuToTicket') }}：{{ form.messageSync.syncFeishuCommentToTicket ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.feishuToBitable') }}：{{ form.messageSync.syncFeishuCommentToBitable ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.ticketToBitable') }}：{{ form.messageSync.syncTicketCommentToBitable ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.ticketToThread') }}：{{ form.messageSync.syncTicketCommentToFeishuThread ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}{{ $t('ticketSyncPanels.commentSync.bitableNewToThread') }}：{{ form.messageSync.syncBitableNewStepToFeishuThread ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 评论同步设置弹窗：入站/机器人/互通/对账参数收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="messageSyncDialogVisible"
            :title="$t('ticketSyncPanels.commentSync.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.messageSync" label-width="170px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.enableCommentSync')">
                    <el-switch
                      v-model="form.messageSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.webhookInboundLabel')">
                    <el-switch
                      v-model="form.messageSync.feishuEventEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.wsInboundLabel')">
                    <el-switch
                      v-model="form.messageSync.feishuWsEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.wsToken')">
                    <el-input
                      v-model="form.messageSync.feishuWsVerificationToken"
                      :placeholder="$t('ticketSyncPanels.commentSync.wsTokenPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.wsEncryptKey')">
                    <el-input
                      v-model="form.messageSync.feishuWsEncryptKey"
                      :placeholder="$t('ticketSyncPanels.commentSync.wsEncryptKeyPlaceholder')"
                      show-password
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.cardQuickActionLabel')">
                    <el-switch
                      v-model="form.messageSync.cardActionEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.botAiCommandLabel')">
                    <el-switch
                      v-model="form.messageSync.aiCommandEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.freeQaBotLabel')">
                    <el-switch
                      v-model="form.messageSync.aiFreeCommandEnabled"
                      :disabled="!form.messageSync.aiCommandEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.commentSync.freeQaBotDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.freeQaProvider')">
                    <el-select
                      v-model="form.messageSync.aiFreeCommandConfig.providerCode"
                      :disabled="!form.messageSync.aiFreeCommandEnabled"
                      filterable
                      clearable
                      :placeholder="$t('ticketSyncPanels.commentSync.freeQaProviderPlaceholder')"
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
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.freeQaModel')">
                    <el-input
                      v-model="form.messageSync.aiFreeCommandConfig.modelName"
                      :disabled="!form.messageSync.aiFreeCommandEnabled"
                      :placeholder="$t('ticketSyncPanels.commentSync.freeQaModelPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.freeQaTimeout')">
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
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.allowedChatIds')">
                    <el-select
                      v-model="form.messageSync.allowedChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.commentSync.allowedChatIdsPlaceholder')"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.ignoreBotOpenIds')">
                    <el-select
                      v-model="form.messageSync.ignoreBotOpenIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.commentSync.ignoreBotOpenIdsPlaceholder')"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.reconcileLookback')">
                    <el-input-number
                      v-model="form.messageSync.reconcileLookbackMinutes"
                      :min="5"
                      :max="1440"
                      :step="10"
                      style="width: 100%"
                    />
                    <HelpTip :width="440">
                      <p>{{ $t('ticketSyncPanels.commentSync.reconcileTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.commentSync.reconcileTip2') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.reconcileChatIds')">
                    <el-select
                      v-model="form.messageSync.reconcileChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.commentSync.reconcileChatIdsPlaceholder')"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.feishuToTicketLabel')">
                    <el-switch
                      v-model="form.messageSync.syncFeishuCommentToTicket"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.feishuToBitableLabel')">
                    <el-switch
                      v-model="form.messageSync.syncFeishuCommentToBitable"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.ticketToBitableLabel')">
                    <el-switch
                      v-model="form.messageSync.syncTicketCommentToBitable"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.ticketToThreadLabel')">
                    <el-switch
                      v-model="form.messageSync.syncTicketCommentToFeishuThread"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.bitableNewToThreadLabel')">
                    <el-switch
                      v-model="form.messageSync.syncBitableNewStepToFeishuThread"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.stepReasonField')">
                    <el-input
                      v-model="form.messageSync.bitableStepReasonField"
                      :placeholder="$t('ticketSyncPanels.commentSync.stepReasonFieldPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.ticketNoField')">
                    <el-input
                      v-model="form.messageSync.bitableTicketNoField"
                      :placeholder="$t('ticketSyncPanels.commentSync.ticketNoFieldPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.commentSync.appendFormat')">
                    <el-input
                      v-model="form.messageSync.appendStepReasonFormat"
                      :placeholder="$t('ticketSyncPanels.commentSync.appendFormatPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="messageSyncDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
</template>

<script setup name="TicketSyncCommentSync">
  import { inject, ref } from 'vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：本页签弹窗可见性状态 ===
  // 弹窗 destroy-on-close 惰性渲染，表单值仍存在共享 form 对象中，弹窗开关不丢值
  const messageSyncDialogVisible = ref(false); // 工单评论同步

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
