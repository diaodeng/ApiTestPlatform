<!--
  操作页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <ServiceNowManualPull />
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.operations.cardManualTrigger') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.operations.manualTriggerHint') }}</el-tag>
              </div>
            </template>

            <el-row :gutter="24">
              <el-col :xs="24" :lg="12">
                <el-form :model="groupSendForm" label-width="110px">
                  <el-form-item :label="$t('ticketSyncPanels.common.ticketNo')">
                    <el-input
                      v-model="groupSendForm.ticketNo"
                      :placeholder="$t('ticketSyncPanels.operations.ticketNoPlaceholder')"
                    />
                  </el-form-item>
                  <el-form-item :label="$t('ticketSyncPanels.operations.forcePush')">
                    <el-switch
                      v-model="groupSendForm.forcePush"
                      :active-text="$t('ticketSyncPanels.operations.forcePushYes')"
                      :inactive-text="$t('ticketSyncPanels.operations.forcePushNo')"
                    />
                  </el-form-item>
                  <el-form-item>
                    <el-button
                      type="primary"
                      :loading="groupSendLoading"
                      @click="handleSendGroupPushByTicket"
                    >
                      {{ $t('ticketSyncPanels.operations.sendGroupMessage') }}
                    </el-button>
                  </el-form-item>
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.operations.freeMessage') }}</el-divider>
                  <el-form-item>
                    <el-button @click="openGroupMessageDialog">{{ $t('ticketSyncPanels.operations.sendMessageToGroup') }}</el-button>
                  </el-form-item>
                </el-form>
              </el-col>
              <el-col :xs="24" :lg="12">
                <el-form :model="personQueryForm" label-width="110px">
                  <el-form-item :label="$t('ticketSyncPanels.operations.userId')">
                    <el-input v-model="personQueryForm.userId" :placeholder="$t('ticketSyncPanels.operations.userIdPlaceholder')" />
                  </el-form-item>
                  <el-form-item :label="$t('ticketSyncPanels.common.email')">
                    <el-input v-model="personQueryForm.email" :placeholder="$t('ticketSyncPanels.operations.emailPlaceholder')" />
                  </el-form-item>
                  <el-form-item>
                    <el-button :loading="personPreviewLoading" @click="handlePreviewPersonReminder"
                      >{{ $t('ticketSyncPanels.operations.statUser') }}</el-button
                    >
                    <el-button
                      type="primary"
                      :loading="personRunLoading"
                      @click="handleRunPersonReminder"
                    >
                      {{ $t('ticketSyncPanels.operations.sendUserUrge') }}
                    </el-button>
                  </el-form-item>
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.operations.summaryManualTrigger') }}</el-divider>
                  <el-form-item :label="$t('ticketSyncPanels.common.startTime')">
                    <el-input
                      v-model="summaryRunForm.startTime"
                      :placeholder="$t('ticketSyncPanels.operations.timePlaceholderStart')"
                    />
                  </el-form-item>
                  <el-form-item :label="$t('ticketSyncPanels.common.endTime')">
                    <el-input
                      v-model="summaryRunForm.endTime"
                      :placeholder="$t('ticketSyncPanels.operations.timePlaceholderEnd')"
                    />
                  </el-form-item>
                  <el-form-item>
                    <el-button
                      type="success"
                      :loading="summaryRunLoading"
                      @click="handleRunSummaryReport"
                    >
                      {{ $t('ticketSyncPanels.operations.sendSummary') }}
                    </el-button>
                  </el-form-item>
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.operations.versionCheckManualRun') }}</el-divider>
                  <el-form-item :label="$t('ticketSyncPanels.operations.runMode')">
                    <el-radio-group v-model="versionCheckRunForm.dryRun">
                      <el-radio :value="true">{{ $t('ticketSyncPanels.operations.dryRunMode') }}</el-radio>
                      <el-radio :value="false">{{ $t('ticketSyncPanels.operations.formalRunMode') }}</el-radio>
                    </el-radio-group>
                  </el-form-item>
                  <el-form-item>
                    <el-button
                      type="primary"
                      :loading="versionCheckRunLoading"
                      @click="handleRunVersionRegistrationCheck"
                    >
                      {{ $t('ticketSyncPanels.operations.runVersionCheck') }}
                    </el-button>
                  </el-form-item>
                  <el-form-item v-if="versionCheckRunResult && !versionCheckRunResult.skipped">
                    <el-alert
                      :closable="false"
                      :type="(versionCheckRunResult.missingCount || 0) > 0 || (versionCheckRunResult.mismatchCount || 0) > 0 ? 'warning' : 'success'"
                    >
                      <template #title>
                        {{ $t('ticketSyncPanels.operations.versionCheckSummary', { registered: versionCheckRunResult.registeredTicketNoCount || 0, missing: versionCheckRunResult.missingCount || 0, mismatch: versionCheckRunResult.mismatchCount || 0 }) }}
                        <template v-if="versionCheckRunResult.dryRun">{{ $t('ticketSyncPanels.operations.dryRunNotSent') }}</template>
                      </template>
                      <div
                        v-for="item in (versionCheckRunResult.missingTickets || []).slice(0, 20)"
                        :key="`m-${item.ticketNo}`"
                      >
                        {{ $t('ticketSyncPanels.operations.unregistered') }}：{{ item.ticketNo }}｜{{ item.versionName }}｜{{ item.title }}
                      </div>
                      <div
                        v-for="item in (versionCheckRunResult.mismatchTickets || []).slice(0, 20)"
                        :key="`x-${item.ticketNo}`"
                      >
                        {{ $t('ticketSyncPanels.operations.versionMismatchLine', { ticketNo: item.ticketNo, expected: item.versionName, registered: item.registeredVersion, title: item.title }) }}
                      </div>
                      <div
                        v-if="
                          (versionCheckRunResult.missingTickets || []).length > 20 ||
                          (versionCheckRunResult.mismatchTickets || []).length > 20
                        "
                      >
                        {{ $t('ticketSyncPanels.operations.restSeeJobLog') }}
                      </div>
                    </el-alert>
                  </el-form-item>
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.operations.customStatsManualRun') }}</el-divider>
                  <el-form-item :label="$t('ticketSyncPanels.operations.statProfile')">
                    <el-select
                      v-model="customStatisticsRunForm.profileCodes"
                      multiple
                      clearable
                      :placeholder="$t('ticketSyncPanels.operations.statProfilePlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="profile in form.customStatisticsProfiles"
                        :key="profile.profileCode"
                        :label="profile.label || profile.profileCode"
                        :value="profile.profileCode"
                        :disabled="!profile.enabled || !profile.profileCode"
                      />
                    </el-select>
                  </el-form-item>
                  <el-form-item :label="$t('ticketSyncPanels.operations.sendNotification')">
                    <el-switch
                      v-model="customStatisticsRunForm.send"
                      :active-text="$t('ticketSyncPanels.operations.sendByProfile')"
                      :inactive-text="$t('ticketSyncPanels.operations.previewOnly')"
                    />
                  </el-form-item>
                  <el-form-item>
                    <el-button
                      type="primary"
                      :loading="customStatisticsRunLoading"
                      @click="handleRunCustomStatistics"
                      >{{ $t('ticketSyncPanels.operations.runCustomStats') }}</el-button
                    >
                  </el-form-item>
                </el-form>
              </el-col>
            </el-row>

            <el-alert
              v-if="personPreviewResult"
              type="info"
              show-icon
              :closable="false"
              :title="$t('ticketSyncPanels.operations.personPreviewResult', { personCount: personPreviewResult.personCount || 0, overdueCount: personPreviewResult.overdueRecordCount || 0 })"
            />
            <el-alert
              v-for="item in customStatisticsRunResult"
              :key="item.profileCode"
              class="mt16"
              type="info"
              show-icon
              :closable="false"
              :title="$t('ticketSyncPanels.operations.customStatsResult', { profileLabel: item.profileLabel, totalCount: item.totalCount || 0, groupSummary: (item.groups || []).map((group) => `${group.label} ${group.count}`).join('；') || $t('ticketSyncPanels.operations.noGroupData') })"
            />
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.operations.manualAutomationCard') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.operations.manualAutomationHint') }}</el-tag>
                <HelpTip :width="460">
                  <p>{{ $t('ticketSyncPanels.operations.manualAutomationTip1') }}</p>
                  <p>{{ $t('ticketSyncPanels.operations.manualAutomationTip2') }}</p>
                  <p>{{ $t('ticketSyncPanels.operations.manualAutomationTip3') }}</p>
                </HelpTip>
              </div>
            </template>
            <el-form :model="manualAutomationForm" label-width="150px" style="margin-top: 16px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="10">
                  <el-form-item :label="$t('ticketSyncPanels.common.ticketNo')" required>
                    <el-input
                      v-model="manualAutomationForm.ticketNo"
                      clearable
                      :placeholder="$t('ticketSyncPanels.operations.manualTicketNoPlaceholder')"
                      @keyup.enter="handleRunManualAutomation"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="10">
                  <el-form-item :label="$t('ticketSyncPanels.operations.dataSource')">
                    <el-radio-group v-model="manualAutomationForm.source">
                      <el-radio value="bitable">{{ $t('ticketSyncPanels.operations.sourceBitable') }}</el-radio>
                      <el-radio value="database">{{ $t('ticketSyncPanels.operations.sourceDatabase') }}</el-radio>
                    </el-radio-group>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="4">
                  <el-form-item label-width="0">
                    <el-button
                      type="primary"
                      :loading="manualAutomationLoading"
                      v-hasPermi="['ticket:sync:config:edit']"
                      @click="handleRunManualAutomation"
                    >
                      {{ $t('ticketSyncPanels.operations.runAutomation') }}
                    </el-button>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.operations.autoCategoryCard') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.operations.autoCategoryHint') }}</el-tag>
              </div>
            </template>
            <el-form :model="autoCategoryForm" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.operations.classifyStrategy')">
                    <el-select v-model="autoCategoryForm.strategy" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.operations.strategyAi')" value="ai" />
                      <el-option :label="$t('ticketSyncPanels.operations.strategyRegex')" value="regex" />
                      <el-option :label="$t('ticketSyncPanels.operations.strategyMapping')" value="external_mapping" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="autoCategoryForm.strategy === 'ai'" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.aiPromptCode')">
                    <el-select
                      v-model="autoCategoryForm.aiPromptCode"
                      :placeholder="$t('ticketSyncPanels.operations.aiPromptPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="`auto-category-${item.templateCode || item.value}`"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncPanels.operations.onlyUncategorized')">
                    <el-switch
                      v-model="autoCategoryForm.onlyUncategorized"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncPanels.operations.fullScan')">
                    <el-switch
                      v-model="autoCategoryForm.allTickets"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncPanels.operations.forceReclassify')">
                    <el-switch
                      v-model="autoCategoryForm.forceReclassify"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.operations.specifyTicketNos')">
                    <el-input
                      v-model="autoCategoryForm.ticketIdsText"
                      :placeholder="$t('ticketSyncPanels.operations.specifyTicketNosPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="!autoCategoryForm.allTickets" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.operations.pageNum')">
                    <el-input-number
                      v-model="autoCategoryForm.pageNum"
                      :min="1"
                      :max="999999"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="!autoCategoryForm.allTickets" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                    <el-input-number
                      v-model="autoCategoryForm.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="autoCategoryForm.strategy === 'regex'" :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.operations.regexRulesJson')">
                    <el-input
                      v-model="autoCategoryRegexText"
                      type="textarea"
                      :rows="6"
                      :placeholder="$t('ticketSyncPanels.operations.regexRulesPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="autoCategoryForm.strategy === 'external_mapping'" :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.operations.mappingStrategyDesc')">
                    <HelpTip :width="460">
                      <p>{{ $t('ticketSyncPanels.operations.mappingStrategyTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.operations.mappingStrategyTip2') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <el-space wrap>
              <el-button :loading="autoCategoryStatsLoading" @click="handleLoadAutoCategoryStats"
                >{{ $t('ticketSyncPanels.operations.statUncategorized') }}</el-button
              >
              <el-button
                type="primary"
                :loading="autoCategoryRunLoading"
                @click="handleBatchReclassifyByConfig"
                >{{ $t('ticketSyncPanels.operations.reclassifyByConfig') }}</el-button
              >
              <el-button
                type="danger"
                plain
                :loading="autoCategoryRunLoading"
                @click="handleForceReclassifyAll"
                >{{ $t('ticketSyncPanels.operations.forceReclassifyAll') }}</el-button
              >
            </el-space>
            <el-alert
              v-if="autoCategoryStats"
              class="mt16"
              type="info"
              show-icon
              :closable="false"
              :title="$t('ticketSyncPanels.operations.autoCategoryStats', { total: autoCategoryStats.totalCount || 0, categorized: autoCategoryStats.categorizedCount || 0, uncategorized: autoCategoryStats.uncategorizedCount || 0, ratio: autoCategoryStats.uncategorizedRatio || 0 })"
            />
          </el-card>
</template>

<script setup name="TicketSyncOperations">
  import { inject } from 'vue';
import ServiceNowManualPull from '../components/ServiceNowManualPull.vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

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
