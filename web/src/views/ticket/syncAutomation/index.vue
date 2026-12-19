<template>
  <div class="app-container ticket-sync-automation-page" v-loading="loading">
    <section class="sync-page-intro">
      <div class="sync-page-intro__eyebrow">{{ $t('ticketSyncInbound.page.eyebrow') }}</div>
      <h2 class="sync-page-intro__title">{{ $t('ticketSyncInbound.page.title') }}</h2>
      <p class="sync-page-intro__desc">
        {{ $t('ticketSyncInbound.page.desc') }}
      </p>
    </section>

    <div class="config-tabs-wrap">
      <el-tabs v-model="activeConfigTab" @tab-change="handleConfigTabChange">
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.inboundFlow')" name="入库流程" lazy>
          <TabInboundFlow />
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.sourcePull')" name="来源与拉取" lazy>
          <TabSourcePull />
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.commentSync')" name="评论同步" lazy>
          <TabCommentSync />
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.notifyTasks')" name="通知任务" lazy>
          <TabNotifyTasks />
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.statsClassify')" name="统计与分类" lazy>
          <TabStatsClassify />
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketSyncInbound.tabs.operations')" name="操作" lazy>
          <TabOperations />
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- ① 字段识别与映射设置弹窗：内容较多，收进弹窗维护；映射文本与正则跟随页面底部"保存配置"一起保存 -->
    <el-dialog
      v-model="mappingDialogVisible"
      :title="$t('ticketSyncInbound.mappingDialog.title')"
      width="80%"
      top="6vh"
      destroy-on-close
      class="config-dialog"
      append-to-body
    >
      <el-divider content-position="left">{{ $t('ticketSyncInbound.mappingDialog.regexRules') }}</el-divider>

      <el-form ref="patternFormRef" :model="form" label-width="150px">
        <el-form-item :label="$t('ticketSyncInbound.mappingDialog.posRule')">
          <el-input
            v-model="posPatternsText"
            type="textarea"
            :rows="6"
            :placeholder="$t('ticketSyncInbound.common.jsonArrayPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncInbound.mappingDialog.scoRule')">
          <el-input
            v-model="scoPatternsText"
            type="textarea"
            :rows="6"
            :placeholder="$t('ticketSyncInbound.common.jsonArrayPlaceholder')"
          />
        </el-form-item>
        <el-form-item :label="$t('ticketSyncInbound.mappingDialog.versionRule')">
          <el-input
            v-model="versionPatternsText"
            type="textarea"
            :rows="6"
            :placeholder="$t('ticketSyncInbound.common.jsonArrayPlaceholder')"
          />
        </el-form-item>
      </el-form>

      <el-divider content-position="left">{{ $t('ticketSyncInbound.mappingDialog.mappingConfig') }}</el-divider>

      <div class="mapping-blocks">
        <div v-for="item in mappingSections" :key="item.key" class="mapping-section">
          <div class="mapping-title">{{ item.label }}</div>
          <div class="mapping-desc">{{ item.description }}</div>
          <el-input
            v-model="mappingTexts[item.key]"
            type="textarea"
            :rows="item.rows"
            :placeholder="$t('ticketSyncInbound.common.jsonMappingPlaceholder')"
          />
          <!-- 模块映射专属：未命中是否保留原始文本开关（默认开启=现状行为，关闭后留空待人工/回填补齐） -->
          <div v-if="item.key === 'moduleMappings'" class="mapping-switch-row">
            <el-checkbox v-model="form.moduleNameKeepRawOnMiss">
              {{ $t('ticketSyncInbound.mappingDialog.moduleKeepRaw') }}
            </el-checkbox>
          </div>
        </div>
      </div>
      <template #footer>
        <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
        <el-button type="primary" @click="mappingDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
      </template>
    </el-dialog>

    <!-- ⑦ 日志拉取设置弹窗：拉日志默认值跟随主保存；存储与外部接口配置保持各自独立保存按钮 -->
    <el-dialog
      v-model="logPullDialogVisible"
      :title="$t('ticketSyncInbound.logPull.title')"
      width="80%"
      top="4vh"
      destroy-on-close
      class="config-dialog"
      append-to-body
    >
      <el-alert
        type="info"
        show-icon
        :closable="false"
        :title="$t('ticketSyncInbound.logPull.saveMethodTitle')"
        :description="$t('ticketSyncInbound.logPull.saveMethodDesc')"
      />
      <el-card shadow="never" class="sync-config-card mt16">
        <template #header>
          <div class="sync-card-header">
            <span>{{ $t('ticketSyncInbound.logPull.defaultsCard') }}</span>
            <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.logPull.defaultsTag') }}</el-tag>
          </div>
        </template>
        <el-form :model="form.logPullDefaults" label-width="150px">
          <el-row :gutter="16">
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.defaultEnv')">
                <el-select
                  v-model="form.logPullDefaults.environment"
                  filterable
                  clearable
                  :placeholder="$t('ticketSyncInbound.logPull.envPlaceholder')"
                  style="width: 100%"
                >
                  <el-option
                    v-for="item in logPullExternalEnvironmentOptions"
                    :key="item.value"
                    :label="item.label"
                    :value="item.value"
                  />
                </el-select>
                <div class="form-tip">{{ $t('ticketSyncInbound.logPull.envTip') }}</div>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.commandType')">
                <el-input-number
                  v-model="form.logPullDefaults.commandDataType"
                  :min="1"
                  :max="10"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.fileMaxSize')">
                <el-input-number
                  v-model="form.logPullDefaults.fileMaxSize"
                  :min="1"
                  :max="2000"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.zipMaxSize')">
                <el-input-number
                  v-model="form.logPullDefaults.zipMaxSize"
                  :min="1"
                  :max="2000"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.storageMode')">
                <el-select
                  v-model="form.logPullDefaults.storageMode"
                  :placeholder="$t('ticketSyncInbound.common.selectPlaceholder')"
                  style="width: 100%"
                >
                  <el-option :label="$t('ticketSyncInbound.logPull.storageLocal')" value="local" />
                  <el-option label="FTP" value="ftp" />
                  <el-option :label="$t('ticketSyncInbound.logPull.storageOss')" value="oss" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.rangeBefore')">
                <el-input-number
                  v-model="form.logPullDefaults.rangeBeforeMinutes"
                  :min="0"
                  :max="120"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.rangeAfter')">
                <el-input-number
                  v-model="form.logPullDefaults.rangeAfterMinutes"
                  :min="0"
                  :max="120"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-divider content-position="left">{{ $t('ticketSyncInbound.logPull.autoAiSection') }}</el-divider>
              <div class="form-help-text form-help-text--section">
                {{ $t('ticketSyncInbound.logPull.autoAiSectionDesc') }}
              </div>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.autoAiEnabled')">
                <el-switch
                  v-model="form.logPullDefaults.autoAiEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.common.agentCode')">
                <AgentSelect
                  v-model="form.logPullDefaults.aiAgentCode"
                  value-type="agentCode"
                  :placeholder="$t('ticketSyncInbound.common.agentPlaceholder')"
                  clearable
                />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                <el-select
                  v-model="form.logPullDefaults.aiProviderCode"
                  :placeholder="$t('ticketSyncInbound.common.providerPlaceholder')"
                  filterable
                  clearable
                  style="width: 100%"
                >
                  <el-option
                    v-for="item in analysisProviderOptions"
                    :key="item.providerCode"
                    :label="`${item.providerName || item.providerCode} [${item.providerCode}] ${item.defaultModel ? '- ' + item.defaultModel : ''}`"
                    :value="item.providerCode"
                  />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoAiEnabled" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.mcpSelfService')">
                <el-switch
                  v-model="form.logPullDefaults.aiMcpEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.mcpSelfServiceTip') }}
                </div>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoAiEnabled && form.logPullDefaults.aiMcpEnabled" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.mcpBudget')">
                <el-input-number
                  v-model="form.logPullDefaults.mcpPosPullMaxPerTask"
                  :min="1"
                  :max="100"
                  :step="5"
                  controls-position="right"
                  style="width: 100%"
                />
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.mcpBudgetTip') }}
                </div>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.autoDeriveMapping')">
                <el-switch
                  v-model="form.logPullDefaults.autoCreateRepoMapping"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.autoDeriveTip') }}
                </div>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoCreateRepoMapping" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.deriveLimit')">
                <el-input-number
                  v-model="form.logPullDefaults.autoCreateRepoMappingMaxPerProject"
                  :min="1"
                  :max="50"
                  :step="1"
                  controls-position="right"
                  style="width: 100%"
                />
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.deriveLimitTip') }}
                </div>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoAiEnabled" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.analysisCondition')">
                <el-radio-group v-model="form.logPullDefaults.autoAiAnalysisCondition.analysisMode">
                  <el-radio-button label="always">{{ $t('ticketSyncInbound.logPull.conditionAlways') }}</el-radio-button>
                  <el-radio-button label="not_successful">{{ $t('ticketSyncInbound.logPull.conditionNotSuccessful') }}</el-radio-button>
                </el-radio-group>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoAiEnabled" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.statusFilter')">
                <el-switch
                  v-model="form.logPullDefaults.autoAiAnalysisCondition.statusFilterEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
                <div class="form-help-text">{{ $t('ticketSyncInbound.logPull.statusFilterTip') }}</div>
              </el-form-item>
            </el-col>
            <el-col
              v-if="
                form.logPullDefaults.autoAiEnabled &&
                form.logPullDefaults.autoAiAnalysisCondition.statusFilterEnabled
              "
              :span="24"
            >
              <el-form-item :label="$t('ticketSyncInbound.logPull.allowedStatuses')" required>
                <el-select
                  v-model="form.logPullDefaults.autoAiAnalysisCondition.statusCodes"
                  multiple
                  filterable
                  collapse-tags
                  collapse-tags-tooltip
                  :placeholder="$t('ticketSyncInbound.logPull.statusPlaceholder')"
                  style="width: 100%"
                >
                  <el-option
                    v-for="item in workflowStatusOptions"
                    :key="`auto-ai-status-${item.value}`"
                    :label="`${item.label} [${item.value}]`"
                    :value="item.value"
                  />
                </el-select>
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.statusTip') }}
                </div>
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-divider content-position="left">{{ $t('ticketSyncInbound.logPull.stopSection') }}</el-divider>
              <div class="form-help-text form-help-text--section">
                {{ $t('ticketSyncInbound.logPull.stopSectionDesc') }}
              </div>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.stopCondition')">
                <el-switch
                  v-model="form.logPullDefaults.autoLogPullStopCondition.enabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
                <div class="form-help-text">{{ $t('ticketSyncInbound.logPull.stopConditionTip') }}</div>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoLogPullStopCondition.enabled" :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.cancelActive')">
                <el-switch
                  v-model="form.logPullDefaults.autoLogPullStopCondition.cancelActiveRecords"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
                <div class="form-help-text">{{ $t('ticketSyncInbound.logPull.cancelActiveTip') }}</div>
              </el-form-item>
            </el-col>
            <el-col v-if="form.logPullDefaults.autoLogPullStopCondition.enabled" :span="24">
              <el-form-item :label="$t('ticketSyncInbound.logPull.stopStatuses')" required>
                <el-select
                  v-model="form.logPullDefaults.autoLogPullStopCondition.statusCodes"
                  multiple
                  filterable
                  collapse-tags
                  collapse-tags-tooltip
                  :placeholder="$t('ticketSyncInbound.logPull.stopStatusPlaceholder')"
                  style="width: 100%"
                >
                  <el-option
                    v-for="item in workflowStatusOptions"
                    :key="`auto-log-stop-status-${item.value}`"
                    :label="`${item.label} [${item.value}]`"
                    :value="item.value"
                  />
                </el-select>
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.stopStatusTip') }}
                </div>
              </el-form-item>
            </el-col>
          </el-row>
        </el-form>
      </el-card>
      <el-card shadow="never" class="sync-config-card mt16">
        <template #header>
          <div class="sync-card-header">
            <span>{{ $t('ticketSyncInbound.logPull.storageCard') }}</span>
            <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.logPull.storageTag') }}</el-tag>
          </div>
        </template>
        <el-form :model="logPullStorage" label-width="170px">
          <el-row :gutter="16">
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.maxWorkers')">
                <el-input-number
                  v-model="logPullStorage.maxWorkers"
                  :min="1"
                  :max="20"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.pollInterval')">
                <el-input-number
                  v-model="logPullStorage.pollIntervalSec"
                  :min="3"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.pollTimeout')">
                <el-input-number
                  v-model="logPullStorage.pollTimeoutSec"
                  :min="60"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.downloadTimeout')">
                <el-input-number
                  v-model="logPullStorage.downloadTimeoutSec"
                  :min="30"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.maxContentChars')">
                <el-input-number
                  v-model="logPullStorage.maxContentChars"
                  :min="10000"
                  :step="10000"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.extractSeconds')">
                <el-input-number
                  v-model="logPullStorage.maxExtractSeconds"
                  :min="30"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.extractFileCount')">
                <el-input-number
                  v-model="logPullStorage.maxExtractFileCount"
                  :min="100"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.extractTotalBytes')">
                <el-input-number
                  v-model="logPullStorage.maxExtractTotalBytes"
                  :min="10485760"
                  :step="10485760"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.searchSeconds')">
                <el-input-number
                  v-model="logPullStorage.maxSearchSeconds"
                  :min="3"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.searchFileCount')">
                <el-input-number
                  v-model="logPullStorage.maxSearchFileCount"
                  :min="10"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.searchFallbackBytes')">
                <el-input-number
                  v-model="logPullStorage.maxPythonSearchBytes"
                  :min="10485760"
                  :step="10485760"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.searchConcurrency')">
                <el-input-number
                  v-model="logPullStorage.maxConcurrentSearches"
                  :min="1"
                  :max="8"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.searchLineBytes')">
                <el-input-number
                  v-model="logPullStorage.maxSearchLineBytes"
                  :min="256"
                  :max="4194304"
                  :step="65536"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12">
              <el-form-item :label="$t('ticketSyncInbound.logPull.storageMode')">
                <el-select v-model="logPullStorage.mode" :placeholder="$t('ticketSyncInbound.common.selectPlaceholder')" style="width: 100%">
                  <el-option :label="$t('ticketSyncInbound.logPull.storageLocal')" value="local" />
                  <el-option label="FTP" value="ftp" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="12" v-if="logPullStorage.mode === 'local'">
              <el-form-item :label="$t('ticketSyncInbound.logPull.localDirectory')">
                <el-input
                  v-model="logPullStorage.localDirectory"
                  :placeholder="$t('ticketSyncInbound.logPull.localDirPlaceholder')"
                />
              </el-form-item>
            </el-col>
            <el-col :span="24" v-if="logPullStorage.mode === 'ftp'">
              <el-form-item :label="$t('ticketSyncInbound.logPull.ftpConfig')">
                <div class="ftp-config-grid">
                  <el-input v-model="logPullStorage.ftp.host" :placeholder="$t('ticketSyncInbound.logPull.ftpHost')" class="ftp-item" />
                  <el-input-number
                    v-model="logPullStorage.ftp.port"
                    :min="1"
                    :placeholder="$t('ticketSyncInbound.logPull.ftpPort')"
                    class="ftp-item"
                  />
                  <el-input
                    v-model="logPullStorage.ftp.username"
                    :placeholder="$t('ticketSyncInbound.logPull.ftpUsername')"
                    class="ftp-item"
                  />
                  <el-input
                    v-model="logPullStorage.ftp.password"
                    type="password"
                    show-password
                    :placeholder="$t('ticketSyncInbound.logPull.ftpPassword')"
                    class="ftp-item"
                  />
                  <el-input
                    v-model="logPullStorage.ftp.baseDir"
                    :placeholder="$t('ticketSyncInbound.logPull.ftpBaseDir')"
                    class="ftp-item"
                  />
                  <el-input-number
                    v-model="logPullStorage.ftp.timeoutSec"
                    :min="1"
                    :placeholder="$t('ticketSyncInbound.logPull.ftpTimeout')"
                    class="ftp-item"
                  />
                  <el-input
                    v-model="logPullStorage.ftp.encoding"
                    :placeholder="$t('ticketSyncInbound.logPull.ftpEncoding')"
                    class="ftp-item"
                  />
                </div>
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-divider content-position="left">{{ $t('ticketSyncInbound.logPull.postDownloadSection') }}</el-divider>
            </el-col>
            <el-col :xs="24" :md="8">
              <el-form-item :label="$t('ticketSyncInbound.logPull.postExtract')">
                <el-switch
                  v-model="logPullStorage.postDownloadExtractEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="8">
              <el-form-item :label="$t('ticketSyncInbound.logPull.postVersionExtract')">
                <el-switch
                  v-model="logPullStorage.postDownloadVersionExtractEnabled"
                  :disabled="!logPullStorage.postDownloadExtractEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :md="8">
              <el-form-item :label="$t('ticketSyncInbound.logPull.postIndex')">
                <el-switch
                  v-model="logPullStorage.postDownloadIndexEnabled"
                  :disabled="!logPullStorage.postDownloadExtractEnabled"
                  inline-prompt
                  :active-text="$t('ticketSyncInbound.common.on')"
                  :inactive-text="$t('ticketSyncInbound.common.off')"
                />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item :label="$t('ticketSyncInbound.logPull.versionPatterns')">
                <el-input
                  v-model="logPullVersionExtractPatternsText"
                  type="textarea"
                  :rows="4"
                  :placeholder="$t('ticketSyncInbound.logPull.versionPatternsPlaceholder')"
                />
                <div class="form-help-text">
                  {{ $t('ticketSyncInbound.logPull.versionPatternsTip') }}
                </div>
              </el-form-item>
            </el-col>
          </el-row>
        </el-form>
        <div class="mt16">
          <el-button
            type="success"
            :loading="logPullStorageSaving"
            @click="logPullStorageHandleSave"
            >{{ $t('ticketSyncInbound.logPull.saveStorage') }}</el-button
          >
        </div>
      </el-card>
      <el-card shadow="never" class="sync-config-card mt16">
        <template #header>
          <div class="sync-card-header">
            <span>{{ $t('ticketSyncInbound.logPull.externalCard') }}</span>
            <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.logPull.externalTag') }}</el-tag>
          </div>
        </template>
        <el-alert
          class="mb16"
          :title="$t('ticketSyncInbound.logPull.externalAlertTitle')"
          type="info"
          :closable="false"
          show-icon
          :description="$t('ticketSyncInbound.logPull.externalAlertDesc')"
        />
        <div v-loading="logPullExternalLoading" class="env-groups-container">
          <el-empty
            v-if="!logPullExternalGroupKeys.length && !logPullExternalLoading"
            :description="$t('ticketSyncInbound.logPull.emptyGroups')"
          />
          <div v-for="groupKey in logPullExternalGroupKeys" :key="groupKey" class="env-group-card">
            <div class="env-group-header">
              <el-input
                :model-value="logPullExternalGroups[groupKey].label"
                :placeholder="$t('ticketSyncInbound.logPull.groupNamePlaceholder')"
                style="width: 260px"
                @update:model-value="(val) => logPullExternalUpdateGroupLabel(groupKey, val)"
              />
              <el-tag type="info" size="small" class="ml8">{{ groupKey }}</el-tag>
              <div class="env-group-actions">
                <el-button
                  type="danger"
                  link
                  icon="Delete"
                  @click="logPullExternalRemoveGroup(groupKey)"
                  >{{ $t('ticketSyncInbound.logPull.deleteGroup') }}</el-button
                >
              </div>
            </div>
            <el-table
              :data="Object.entries(logPullExternalGroups[groupKey].items)"
              border
              size="small"
              class="env-items-table"
            >
              <el-table-column :label="$t('ticketSyncInbound.logPull.colSubEnvKey')" width="130">
                <template #default="{ row }">
                  <el-tag size="small">{{ row[0] }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column :label="$t('ticketSyncInbound.logPull.colName')" width="150">
                <template #default="{ row }">
                  <el-input
                    :model-value="row[1].label"
                    placeholder="UAT1"
                    size="small"
                    @update:model-value="
                      (val) => logPullExternalUpdateItemConfig(groupKey, row[0], 'label', val)
                    "
                  />
                </template>
              </el-table-column>
              <el-table-column label="insertUrl" min-width="200">
                <template #default="{ row }">
                  <el-input
                    :model-value="row[1].insertUrl"
                    placeholder="https://..."
                    size="small"
                    @update:model-value="
                      (val) => logPullExternalUpdateItemConfig(groupKey, row[0], 'insertUrl', val)
                    "
                  />
                </template>
              </el-table-column>
              <el-table-column label="pageUrl" min-width="200">
                <template #default="{ row }">
                  <el-input
                    :model-value="row[1].pageUrl"
                    placeholder="https://..."
                    size="small"
                    @update:model-value="
                      (val) => logPullExternalUpdateItemConfig(groupKey, row[0], 'pageUrl', val)
                    "
                  />
                </template>
              </el-table-column>
              <el-table-column :label="$t('ticketSyncInbound.logPull.colCredential')" width="220">
                <template #default="{ row }">
                  <el-select
                    :model-value="row[1].credentialBindingId"
                    :placeholder="$t('ticketSyncInbound.logPull.credentialPlaceholder')"
                    filterable
                    clearable
                    size="small"
                    style="width: 100%"
                    @update:model-value="
                      (val) =>
                        logPullExternalUpdateItemConfig(
                          groupKey,
                          row[0],
                          'credentialBindingId',
                          val
                        )
                    "
                  >
                    <el-option
                      v-for="opt in logPullExternalCredentialBindingOptions"
                      :key="opt.bindingId"
                      :label="opt.label"
                      :value="String(opt.bindingId)"
                    />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column label="origin" min-width="200">
                <template #default="{ row }">
                  <el-input
                    :model-value="row[1].origin"
                    placeholder="https://..."
                    size="small"
                    @update:model-value="
                      (val) => logPullExternalUpdateItemConfig(groupKey, row[0], 'origin', val)
                    "
                  />
                </template>
              </el-table-column>
              <el-table-column :label="$t('ticketSyncInbound.logPull.colVendorFilter')" width="280">
                <template #default="{ row }">
                  <el-select
                    :model-value="row[1].vendorFilter"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    :placeholder="$t('ticketSyncInbound.logPull.vendorPlaceholder')"
                    size="small"
                    style="width: 100%"
                    @update:model-value="
                      (val) =>
                        logPullExternalUpdateItemConfig(groupKey, row[0], 'vendorFilter', val)
                    "
                  >
                    <el-option :label="$t('ticketSyncInbound.logPull.vendorAll')" value="*" />
                    <el-option
                      v-for="opt in logPullExternalVendorFilterOptions"
                      :key="opt.value"
                      :label="opt.label"
                      :value="opt.value"
                      :disabled="row[1].vendorFilter.includes('*')"
                    />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column :label="$t('ticketSyncInbound.common.actions')" width="70" align="center">
                <template #default="{ row }">
                  <el-button
                    link
                    type="danger"
                    icon="Delete"
                    size="small"
                    @click="logPullExternalRemoveEnvItem(groupKey, row[0])"
                  />
                </template>
              </el-table-column>
            </el-table>
            <div class="env-group-footer">
              <el-button
                type="primary"
                link
                icon="Plus"
                @click="logPullExternalAddEnvItem(groupKey)"
                >{{ $t('ticketSyncInbound.logPull.addSubEnv') }}</el-button
              >
              <el-form-item :label="$t('ticketSyncInbound.logPull.defaultSubEnv')" label-width="100px" class="env-default-item">
                <el-select
                  :model-value="logPullExternalGroups[groupKey].defaultItem"
                  :placeholder="$t('ticketSyncInbound.logPull.defaultSubEnvPlaceholder')"
                  clearable
                  size="small"
                  style="width: 200px"
                  @update:model-value="
                    (val) => logPullExternalUpdateGroupDefaultItem(groupKey, val)
                  "
                >
                  <el-option
                    v-for="itemKey in logPullExternalGetItemKeysForGroup(groupKey)"
                    :key="itemKey"
                    :label="`${logPullExternalGroups[groupKey].items[itemKey]?.label || itemKey} (${itemKey})`"
                    :value="itemKey"
                  />
                </el-select>
              </el-form-item>
            </div>
          </div>
        </div>
        <div class="mt16">
          <el-button type="primary" icon="Plus" @click="logPullExternalAddGroup"
            >{{ $t('ticketSyncInbound.logPull.addGroup') }}</el-button
          >
          <el-button
            type="success"
            :loading="logPullExternalSaving"
            @click="logPullExternalHandleSave"
            class="ml8"
            >{{ $t('ticketSyncInbound.logPull.saveExternal') }}</el-button
          >
        </div>
      </el-card>
      <template #footer>
        <el-button @click="logPullDialogVisible = false">{{ $t('ticketSyncInbound.common.close') }}</el-button>
        <el-button type="primary" :loading="saving" @click="handleSave">{{ $t('ticketSyncInbound.logPull.saveDefaults') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="groupMessageDialog.visible"
      :title="$t('ticketSyncInbound.groupMessage.title')"
      width="720px"
      append-to-body
      destroy-on-close
    >
      <el-form label-width="110px">
        <el-form-item :label="$t('ticketSyncInbound.groupMessage.targetGroup')" required>
          <el-select
            v-model="groupMessageDialog.chatIds"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('ticketSyncInbound.groupMessage.chatPlaceholder')"
            style="width: 100%"
          />
          <div class="mapping-desc">
            {{ $t('ticketSyncInbound.groupMessage.optionsHint') }}
          </div>
        </el-form-item>
        <el-form-item :label="$t('ticketSyncInbound.groupMessage.contentLabel')" required>
          <el-mention
            v-model="groupMessageDialog.content"
            type="textarea"
            :rows="6"
            :options="memberMentionOptions"
            :loading="memberSearchLoading"
            :placeholder="$t('ticketSyncInbound.groupMessage.contentPlaceholder')"
            style="width: 100%"
            @search="handleMemberSearch"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="groupMessageDialog.visible = false">{{ $t('ticketSyncInbound.common.cancel') }}</el-button>
        <el-button type="primary" :loading="groupMessageDialog.sending" @click="handleSendGroupMessage">
          {{ $t('ticketSyncInbound.common.send') }}
        </el-button>
      </template>
    </el-dialog>

    <div class="sync-action-bar">
      <el-button
        type="primary"
        :loading="saving"
        @click="handleSave"
        v-hasPermi="['ticket:sync:config:edit']"
        >{{ $t('ticketSyncInbound.common.saveConfig') }}</el-button
      >
      <el-button @click="loadConfig">{{ $t('ticketSyncInbound.common.refreshData') }}</el-button>
    </div>
  </div>
</template>

<script setup name="TicketSyncAutomation">
  import {
    batchReclassifyTicketSync,
    getTicketSyncAutoCategoryStats,
    getTicketSyncSnowWritebackTicketFields,
    listTicketSyncNotifyPushOptions,
    listTicketProjectOptions,
    listTicketModuleOptions,
    previewTicketSyncBitablePullFields,
    previewTicketSyncPersonReminder,
    previewTicketSyncSnowWritebackFields,
    runTicketManualAutomation,
    runTicketSyncPersonReminder,
    runTicketSyncSummaryReport,
    runTicketSyncVersionRegistrationCheck,
    runTicketCustomStatistics,
    sendTicketSyncGroupPushByTicket,
  } from '@/api/ticket/ticket';
  import {
    getTicketGroupMembersStatus,
    refreshTicketGroupMembers,
    searchTicketGroupMembers,
    sendTicketGroupMessage,
  } from '@/api/ticket/sync';
  import { listAiProviderOptions, listAiProviderModelOptions } from '@/api/system/aiprovider';
  import { listAiPromptTemplateOptions } from '@/api/system/aiprompt';
  import { ticketStatusOptions, priorityOptions, sourceOptions } from '@/views/ticket/constants';
  import { useSyncConfig } from './hooks/useSyncConfig';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import { useLogPullExternalConfig } from './hooks/useLogPullExternalConfig';
  import { useLogPullStorageConfig } from './hooks/useLogPullStorageConfig';
  import MentionRuleEditor from './components/MentionRuleEditor.vue';
  import BackendLogConfigCard from './components/BackendLogConfigCard.vue';
  import UserSelect from '@/views/ticket/components/UserSelect.vue';
  import HelpTip from '@/views/ticket/components/HelpTip.vue';
  import useAppStore from '@/store/modules/app';
  import { useI18n } from 'vue-i18n';
  import { QuestionFilled } from '@element-plus/icons-vue';
  import './tabs/sync-automation.css';
  import TabInboundFlow from './tabs/TabInboundFlow.vue';
  import TabSourcePull from './tabs/TabSourcePull.vue';
  import TabCommentSync from './tabs/TabCommentSync.vue';
  import TabNotifyTasks from './tabs/TabNotifyTasks.vue';
  import TabStatsClassify from './tabs/TabStatsClassify.vue';
  import TabOperations from './tabs/TabOperations.vue';

  /** 圈人规则"工单字段"目标的常用候选（下拉可自由输入其他 Ticket 字段名）。 */
  /** 固定收件人文本双向绑定：与 form.personReminder.receivers 数组互转（逗号分隔）。 */
  const personReceiversText = computed({
    get: () => (form.personReminder?.receivers || []).join(','),
    set: (text) => {
      form.personReminder.receivers = String(text || '')
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean);
    },
  });

  /** 版本登记对账固定收件人文本双向绑定：与 form.versionRegistrationCheck.receivers 数组互转。 */
  const versionCheckReceiversText = computed({
    get: () => (form.versionRegistrationCheck?.receivers || []).join(','),
    set: (text) => {
      form.versionRegistrationCheck.receivers = String(text || '')
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean);
    },
  });

  /** 版本登记对账版本键文本双向绑定：与 form.versionRegistrationCheck.versionKeys 数组互转。 */
  const versionCheckVersionKeysText = computed({
    get: () => (form.versionRegistrationCheck?.versionKeys || []).join(','),
    set: (text) => {
      form.versionRegistrationCheck.versionKeys = String(text || '')
        .split(/[,，]/)
        .map((item) => item.trim())
        .filter(Boolean);
    },
  });

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();

  // 圈人规则"工单字段"下拉候选：computed 求值（响应语言切换；模块级静态数组只求值一次不跟随语言）
  const mentionFieldOptions = computed(() => [
    { label: t('ticketSyncInbound.fieldOptions.internalOwner'), value: 'internal_owner_name' },
    { label: t('ticketSyncInbound.fieldOptions.currentAssignee'), value: 'current_assignee_name' },
    { label: t('ticketSyncInbound.fieldOptions.firstLine'), value: 'first_line_assignee_name' },
    { label: t('ticketSyncInbound.fieldOptions.reporter'), value: 'reporter_name' },
    { label: t('ticketSyncInbound.fieldOptions.moduleName'), value: 'module_name' },
    { label: t('ticketSyncInbound.fieldOptions.categoryName'), value: 'category_name' },
  ]);

  // 配置管理已提取到 hooks/useSyncConfig.js
  const {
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
    snowWriteCredentialOptions,
    sgCredentialOptions,
    loadConfig,
    loadRemoteCredentialOptions,
    loadSnowCredentialOptions,
    loadSnowWriteCredentialOptions,
    loadSgCredentialOptions,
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
    addSnowWritebackMapping,
    removeSnowWritebackMapping,
    addSgWritebackMapping,
    removeSgWritebackMapping,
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
  } = useSyncConfig(proxy);

  // 日志拉取外部接口（环境分组+子环境+商家映射）配置管理
  const {
    loading: logPullExternalLoading,
    saving: logPullExternalSaving,
    groups: logPullExternalGroups,
    groupKeys: logPullExternalGroupKeys,
    environmentOptions: logPullExternalEnvironmentOptions,
    vendorFilterOptions: logPullExternalVendorFilterOptions,
    credentialBindingOptions: logPullExternalCredentialBindingOptions,
    loadConfig: logPullExternalLoadConfig,
    addGroup: logPullExternalAddGroup,
    removeGroup: logPullExternalRemoveGroup,
    addEnvItem: logPullExternalAddEnvItem,
    removeEnvItem: logPullExternalRemoveEnvItem,
    updateGroupLabel: logPullExternalUpdateGroupLabel,
    updateItemConfig: logPullExternalUpdateItemConfig,
    handleSave: logPullExternalHandleSave,
    getItemKeysForGroup: logPullExternalGetItemKeysForGroup,
  } = useLogPullExternalConfig(proxy);

  // 日志拉取存储与资源限制配置管理
  const {
    loading: logPullStorageLoading,
    saving: logPullStorageSaving,
    storage: logPullStorage,
    versionExtractPatternsText: logPullVersionExtractPatternsText,
    loadConfig: logPullStorageLoadConfig,
    handleSave: logPullStorageHandleSave,
  } = useLogPullStorageConfig(proxy);

  /**
   * 更新分组的 defaultItem。
   */
  function logPullExternalUpdateGroupDefaultItem(groupKey, val) {
    if (logPullExternalGroups[groupKey]) {
      logPullExternalGroups[groupKey].defaultItem = val || null;
    }
  }
  const allStatisticFieldOptions = [
    { value: 'issueTypeId', label: t('ticketSyncInbound.statFields.issueTypeId') },
    { value: 'isProblem', label: t('ticketSyncInbound.statFields.isProblem') },
    { value: 'status', label: t('ticketSyncInbound.statFields.status') },
    { value: 'source', label: t('ticketSyncInbound.statFields.source') },
    { value: 'rootCauseType', label: t('ticketSyncInbound.statFields.rootCauseType') },
    { value: 'solutionType', label: t('ticketSyncInbound.statFields.solutionType') },
    { value: 'resolutionCode', label: t('ticketSyncInbound.statFields.resolutionCode') },
    { value: 'internalPriority', label: t('ticketSyncInbound.statFields.internalPriority') },
    { value: 'projectId', label: t('ticketSyncInbound.statFields.projectId') },
    { value: 'moduleId', label: t('ticketSyncInbound.statFields.moduleId') },
    { value: 'moduleCode', label: t('ticketSyncInbound.statFields.moduleCode') },
  ];
  const customStatisticsFields = [
    ...allStatisticFieldOptions,
    { value: 'moduleName', label: t('ticketSyncInbound.statFields.moduleName') },
    { value: 'problemPatternCode', label: t('ticketSyncInbound.statFields.problemPatternCode') },
    { value: 'processedAt', label: t('ticketSyncInbound.statFields.processedAt') },
    { value: 'hasConclusion', label: t('ticketSyncInbound.statFields.hasConclusion') },
  ];
  const customStatisticsTimeFields = [
    { value: 'submitTime', label: t('ticketSyncInbound.timeFields.submitTime') },
    { value: 'createTime', label: t('ticketSyncInbound.timeFields.createTime') },
    { value: 'firstResponseAt', label: t('ticketSyncInbound.timeFields.firstResponseAt') },
    { value: 'processedAt', label: t('ticketSyncInbound.timeFields.processedAt') },
    { value: 'resolvedAt', label: t('ticketSyncInbound.timeFields.resolvedAt') },
    { value: 'closedAt', label: t('ticketSyncInbound.timeFields.closedAt') },
  ];
  const statisticFieldOptions = computed(() =>
    allStatisticFieldOptions.filter((item) => form.statisticFieldKeys.includes(item.value))
  );
  function isCustomTrendEmptyOperator(operator) {
    return ['is_empty', 'is_not_empty'].includes(operator);
  }
  function getCustomTrendConditionValueOptions(sourceField) {
    if (sourceField === 'issueTypeId') {
      return (form.statClassification.issueTypes || []).map((item) => ({
        value: item.value,
        label: item.label ? `${item.label} (${item.value})` : item.value,
      }));
    }
    // 枚举字段联动：项目/模块取选项接口（value 存稳定ID/编码，label 显示名称），状态/优先级/来源取本地常量
    return customTrendEnumOptions[sourceField]?.value || [];
  }

  // ===== 趋势指标条件枚举选项 =====
  // 仅覆盖"值有固定枚举或字典来源"的字段；无枚举来源的文本字段（根因分类等）保持手工输入。
  // value 均为匹配用的稳定值（项目/模块为内部ID，改名不受影响），label 为展示名称。
  const customTrendEnumOptions = {
    projectId: ref([]),
    moduleId: ref([]),
    moduleCode: ref([]),
    status: ref(ticketStatusOptions.map((item) => ({ value: item.value, label: item.label }))),
    internalPriority: ref(priorityOptions.map((item) => ({ value: item.value, label: item.label }))),
    source: ref(sourceOptions.map((item) => ({ value: item.value, label: item.label }))),
  };

  const customTrendEnumOptionsLoaded = ref(false);
  /** 懒加载项目/模块选项：仅在配置页首次渲染趋势指标条件时请求一次 */
  function ensureCustomTrendEnumOptions() {
    if (customTrendEnumOptionsLoaded.value) {
      return;
    }
    customTrendEnumOptionsLoaded.value = true;
    listTicketProjectOptions()
      .then((response) => {
        const rows = Array.isArray(response.data) ? response.data : [];
        customTrendEnumOptions.projectId.value = rows.map((item) => ({
          value: String(item.projectId ?? ''),
          label: item.projectName || String(item.projectId ?? ''),
        }));
      })
      .catch(() => {
        customTrendEnumOptionsLoaded.value = false;
      });
    listTicketModuleOptions({})
      .then((response) => {
        const rows = Array.isArray(response.data) ? response.data : [];
        const seenIds = new Set();
        const idRows = [];
        const seenCodes = new Set();
        const codeRows = [];
        rows.forEach((item) => {
          const idValue = String(item.moduleId ?? '');
          if (idValue && !seenIds.has(idValue)) {
            seenIds.add(idValue);
            idRows.push({ value: idValue, label: item.moduleName || idValue });
          }
          const code = String(item.moduleCode || '').trim();
          if (code && !seenCodes.has(code)) {
            seenCodes.add(code);
            codeRows.push({ value: code, label: item.moduleName ? `${item.moduleName} (${code})` : code });
          }
        });
        customTrendEnumOptions.moduleId.value = idRows;
        customTrendEnumOptions.moduleCode.value = codeRows;
      })
      .catch(() => {
        customTrendEnumOptionsLoaded.value = false;
      });
  }

  // ===== ①.6 字段归属规则的项目/模块下拉选项 =====
  // 复用趋势指标的项目/模块字典（onMounted 已加载）；值统一转数字，与规则行 projectId/moduleId 的数字模型对齐，
  // 回显时按 ID 匹配显示"名称 (ID)"；首项 0=不写 兜住存量规则行 projectId=0 的回显，clearable 清空后保存归一化为 0。
  const fieldRuleProjectOptions = computed(() => [
    { value: 0, label: t('ticketSyncInbound.common.noWrite') },
    ...customTrendEnumOptions.projectId.value
      .filter((item) => Number(item.value) > 0)
      .map((item) => ({ value: Number(item.value), label: `${item.label} (${item.value})` })),
  ]);
  const fieldRuleModuleOptions = computed(() => [
    { value: 0, label: t('ticketSyncInbound.common.noWrite') },
    ...customTrendEnumOptions.moduleId.value
      .filter((item) => Number(item.value) > 0)
      .map((item) => ({ value: Number(item.value), label: `${item.label} (${item.value})` })),
  ]);
  // 工单→人员映射卡片的角色槽位定义（与后端 ticketAssignments 规则键一一对应）
  const assignmentRoleSlots = [
    { key: 'currentAssignee', label: t('ticketSyncInbound.assignmentRoles.currentAssignee') },
    { key: 'firstLine', label: t('ticketSyncInbound.assignmentRoles.firstLine') },
    { key: 'internalOwner', label: t('ticketSyncInbound.assignmentRoles.internalOwner') },
  ];

  // ===== 场景 × 步骤 开关总表 =====
  // 仅调整展示位置：字段与后端 ticket.sync.automation 的
  // aiSyncExtract / translateConfig / aiClassification / automationConfig / groupPush 配置键一一对应，不改存储结构。
  // ServiceNow 拉取卡片字段下拉候选：display_value 模式下的常用字段（支持手动输入扩展）。
  // 与后端拉取白名单（TicketServiceNowPullService 的 sysparm_fields）保持一致：
  // requested_for(.email)=incident 报障人 / sc_task 经父单 dot-walk 的申请人；u_site/location=门店识别来源；
  // request_item.requested_for(.email)=sc_task 申请人在父 RITM 单上的 dot-walk 字段；u_rich_description=富文本描述。
  const snowFieldOptions = [
    'number',
    'task_effective_number',
    'short_description',
    'description',
    'state',
    'priority',
    'sys_created_on',
    'sys_updated_on',
    'sys_updated_by',
    'caller_id',
    'caller_id.email',
    'assigned_to',
    'assigned_to.email',
    'assignment_group',
    'u_dfi_subcategory',
    'category',
    'subcategory',
    'contact_type',
    'opened_by',
    'requested_for',
    'requested_for.email',
    'request_item.requested_for',
    'request_item.requested_for.email',
    'u_site',
    'location',
    'u_rich_description',
  ];
  // SG（OTRS/Znuny）字段映射下拉候选：sourceField 与后端 TicketSgPullService 抓取结果键一致
  // （Ticket Information 页面 label 原文 + 少量 Customer Information 合成键），支持手动输入扩展。
  // Solution Time 三键：原样文本 + 拆分的绝对时间/倒计时（后端合成键）；
  // Remaining Seconds 为按绝对时刻对抓取时刻计算的剩余秒（超期负数）。
  const sgFieldOptions = [
    'Ticket No',
    'Title',
    'Email Content',
    'Created',
    'Queue',
    'Site',
    'State',
    'Service',
    'Priority',
    'Type',
    'Service Level Agreement',
    'Solution Time',
    'Solution Time Due',
    'Solution Time Countdown',
    'Solution Time Remaining Seconds',
    'Customer Email',
    'Customer Name',
    'Customer City',
    'Customer Country',
  ];
  // 场景含义：外部推送=第三方系统直推；远端拉取=内网定时拉取公网工单；多维表格拉取=飞书多维表格定时拉取；
  // ServiceNow拉取=ServiceNow 实例定时拉取；手动创建=页面手工新增工单。
  const sceneMatrixScenes = [
    t('ticketSyncInbound.scene.externalPush'),
    t('ticketSyncInbound.scene.remotePull'),
    t('ticketSyncInbound.scene.bitablePull'),
    t('ticketSyncInbound.scene.snowPull'),
    t('ticketSyncInbound.scene.sgPull'),
    t('ticketSyncInbound.scene.manualCreate'),
  ];
  const sceneMatrixRows = [
    {
      section: 'aiSyncExtract',
      label: t('ticketSyncInbound.step.aiSyncExtract'),
      hint: t('ticketSyncInbound.stepHint.aiSyncExtract'),
      fields: [
        'externalPushEnabled',
        'remotePullEnabled',
        'bitablePullEnabled',
        'snowPullEnabled',
        'sgPullEnabled',
        'manualCreateEnabled',
      ],
    },
    {
      section: 'translateConfig',
      label: t('ticketSyncInbound.step.translate'),
      hint: t('ticketSyncInbound.stepHint.translate'),
      master: 'enabled',
      fields: [
        'translateOnExternalSync',
        'translateOnRemotePull',
        'translateOnBitablePull',
        'translateOnSnowPull',
        'translateOnSgPull',
        'translateOnManualCreate',
      ],
    },
    {
      section: 'aiClassification',
      label: t('ticketSyncInbound.step.aiClassify'),
      hint: t('ticketSyncInbound.stepHint.aiClassify'),
      master: 'enabled',
      fields: ['runOnExternalSync', 'runOnRemotePull', 'runOnBitablePull', 'runOnSnowPull', 'runOnSgPull', 'runOnManualCreate'],
    },
    {
      section: 'automationConfig',
      label: t('ticketSyncInbound.step.autoIdentify'),
      hint: t('ticketSyncInbound.stepHint.autoIdentify'),
      fields: [
        'autoIdentifyOnExternalSync',
        'autoIdentifyOnRemotePull',
        'autoIdentifyOnBitablePull',
        'autoIdentifyOnSnowPull',
        'autoIdentifyOnSgPull',
        'autoIdentifyOnManualCreate',
      ],
    },
    {
      section: 'automationConfig',
      label: t('ticketSyncInbound.step.autoLogPull'),
      hint: t('ticketSyncInbound.stepHint.autoLogPull'),
      fields: [
        'autoLogPullOnExternalSync',
        'autoLogPullOnRemotePull',
        'autoLogPullOnBitablePull',
        'autoLogPullOnSnowPull',
        'autoLogPullOnSgPull',
        'autoLogPullOnManualCreate',
      ],
    },
    {
      section: 'automationConfig',
      label: t('ticketSyncInbound.step.autoAiAnalysis'),
      hint: t('ticketSyncInbound.stepHint.autoAiAnalysis'),
      fields: [
        'autoAiAnalysisOnExternalSync',
        'autoAiAnalysisOnRemotePull',
        'autoAiAnalysisOnBitablePull',
        'autoAiAnalysisOnSnowPull',
        'autoAiAnalysisOnSgPull',
        'autoAiAnalysisOnManualCreate',
      ],
    },
    {
      section: 'groupPush',
      label: t('ticketSyncInbound.step.groupPush'),
      hint: t('ticketSyncInbound.stepHint.groupPush'),
      master: 'enabled',
      fields: [
        'sendAfterExternalSync',
        'sendAfterRemotePull',
        'sendAfterBitablePull',
        'sendAfterSnowPull',
        'sendAfterSgPull',
        'sendAfterManualCreate',
      ],
    },
  ];

  // ===== 连接解析预览 =====
  // 只读模拟后端 resolve_bitable_runtime_config 的继承顺序：模块自身 → bitableCommon → feishuAuth（appId/appSecret）。
  const connectionPreviewRows = computed(() => {
    const resolveWithAuth = (moduleValue, commonValue, authValue) => {
      const moduleText = String(moduleValue || '').trim();
      if (moduleText) return { value: moduleText, source: t('ticketSyncInbound.connPreview.moduleOverride') };
      const commonText = String(commonValue || '').trim();
      if (commonText) return { value: commonText, source: t('ticketSyncInbound.connPreview.commonConfig') };
      const authText = String(authValue || '').trim();
      if (authText) return { value: authText, source: t('ticketSyncInbound.connPreview.unifiedCredential') };
      return { value: '—', source: t('ticketSyncInbound.common.notConfigured') };
    };
    const resolveCommon = (moduleValue, commonValue) => {
      const moduleText = String(moduleValue || '').trim();
      if (moduleText) return { value: moduleText, source: t('ticketSyncInbound.connPreview.moduleOverride') };
      const commonText = String(commonValue || '').trim();
      if (commonText) return { value: commonText, source: t('ticketSyncInbound.connPreview.commonConfig') };
      return { value: '—', source: t('ticketSyncInbound.common.notConfigured') };
    };
    const consumers = [
      { name: t('ticketSyncInbound.connPreview.externalPushEmail'), section: form.externalSyncBitable },
      { name: t('ticketSyncInbound.connPreview.bitablePull'), section: form.bitablePull },
      { name: t('ticketSyncInbound.connPreview.summaryNotify'), section: form.summaryReport },
      { name: t('ticketSyncInbound.connPreview.personReminder'), section: form.personReminder },
    ];
    return consumers.map((consumer) => ({
      name: consumer.name,
      appId: resolveWithAuth(
        consumer.section.appId,
        form.bitableCommon.appId,
        form.feishuAuth.appId
      ),
      appToken: resolveCommon(consumer.section.appToken, form.bitableCommon.appToken),
      tableId: resolveCommon(consumer.section.tableId, form.bitableCommon.tableId),
    }));
  });

  // 弹窗可见性：字段识别与映射 / 日志拉取设置
  const mappingDialogVisible = ref(false);
  const logPullDialogVisible = ref(false);

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：弹窗可见性状态 ===
  const assignmentDialogVisible = ref(false); // ①.5 人员映射
  const fieldRuleDialogVisible = ref(false); // ①.6 字段归属规则
  const fieldModelDialogVisible = ref(false); // ② 外部字段模型
  const groupPushDialogVisible = ref(false); // ⑧ 群消息推送
  const bitableMappingDialogVisible = ref(false); // 多维表格拉取-字段映射
  const snowMappingDialogVisible = ref(false); // SN 拉取-字段映射
  const statEnumDialogVisible = ref(false); // 统计枚举配置
  // SN 字段映射弹窗当前编辑的表对象与下标（form.snowPull.tables 的元素引用，直接双向绑定）
  const snowActiveMappingTable = ref(null);
  const snowActiveMappingTableIndex = ref(-1);
  /** 打开指定 SN 表的字段映射弹窗 */
  function openSnowMappingDialog(snowTable, snowTableIndex) {
    snowActiveMappingTable.value = snowTable;
    snowActiveMappingTableIndex.value = snowTableIndex;
    snowMappingDialogVisible.value = true;
  }

  // 弹窗宽度适配：PC 90%，移动端全屏（与项目内其他配置弹窗口径一致）
  const appStore = useAppStore();
  const isMobile = computed(() => appStore.device === 'mobile');
  const configDialogAttrs = computed(() =>
    isMobile.value ? { fullscreen: true } : { width: '90%', top: '5vh' }
  );

  // === 摘要卡展示用计算属性 ===
  // ⑧ 发送模式显示名（notifySendModes 是 hooks 导出的普通数组）
  const groupPushSendModeLabel = computed(() => {
    const current = form.groupPush?.sendMode;
    const modes = Array.isArray(notifySendModes) ? notifySendModes : notifySendModes?.value || [];
    const hit = modes.find((item) => item.value === current);
    return hit?.label || current || t('ticketSyncInbound.common.notConfigured');
  });
  // ⑧ 圈人规则数量
  const groupPushMentionRuleCount = computed(
    () => (form.groupPush?.mentionRules || []).length
  );

  const pushOptionsLoading = ref(false);
  const pushOptions = ref([]);
  const analysisProviderOptions = ref([]);
  const lightProviderOptions = ref([]);
  // 图片识别 Provider 候选（usage=ticket_image_recognize + direct_http 过滤）
  const imageProviderOptions = ref([]);
  const lightModelOptionsMap = ref({});
  const promptOptions = ref([]);
  const groupSendLoading = ref(false);
  // === 群成员同步（@ 人联系人缓存）状态 ===
  const memberSyncStatus = ref({ chats: [], totalMembers: 0 });
  const memberSyncRefreshing = ref(false);
  // === 手动发消息弹窗状态 ===
  const groupMessageDialog = reactive({
    visible: false,
    sending: false,
    chatIds: [],
    content: '',
  });
  // @ 人搜索：选项列表与已选 mention 的 openId 映射（提交时按 name 反查 openId）
  const memberMentionOptions = ref([]);
  const memberSearchLoading = ref(false);
  const memberSearchTimer = ref(null);
  // name → openId 映射，随每次搜索结果更新，发送时构建 mentions 列表
  const memberOpenIdMap = ref({});
  const personPreviewLoading = ref(false);
  const personRunLoading = ref(false);
  const summaryRunLoading = ref(false);
  const customStatisticsRunLoading = ref(false);
  const autoCategoryStatsLoading = ref(false);
  const autoCategoryRunLoading = ref(false);
  const bitablePullFieldsLoading = ref(false);
  const manualAutomationLoading = ref(false);
  const bitablePullFieldsLoaded = ref(false);
  const personPreviewResult = ref(null);
  const autoCategoryStats = ref(null);
  const autoCategoryRegexText = ref('[]');
  const bitablePullFieldOptions = ref([]);
  // SN 回写目标表字段下拉选项：[{name,type,valueTypeSuggestion}]（按回写段配置实时预览）
  const snowWritebackFieldOptions = ref([]);
  // SN 回写目标表字段名集合（快速判断选中的列名是否在选项内）
  const snowWritebackFieldNameSet = ref(new Set());
  const snowWritebackFieldsLoading = ref(false);
  const snowWritebackFieldsLoaded = ref(false);
  // SN 回写内部工单字段分组选项：[{key,label,options:[{value,label,isDatetime}]}]
  const snowWritebackTicketFieldGroups = ref([]);
  const snowWritebackTicketFieldMap = ref({});
  const snowWritebackTicketFieldsLoading = ref(false);
  const snowWritebackTicketFieldsLoaded = ref(false);
  // SN 模块回填数据源表字段选项：[{name,type,valueTypeSuggestion}]（按回填段配置实时预览）
  const snowModuleBackfillFieldOptions = ref([]);
  const snowModuleBackfillFieldsLoading = ref(false);
  const snowModuleBackfillFieldsLoaded = ref(false);
  // SG 回写目标表字段下拉选项：[{name,type,valueTypeSuggestion}]（按 sgPull 回写段配置实时预览）
  const sgWritebackFieldOptions = ref([]);
  const sgWritebackFieldsLoading = ref(false);
  const sgWritebackFieldsLoaded = ref(false);
  // SG 模块回填数据源表字段选项：[{name,type,valueTypeSuggestion}]（按 sgPull 回填段配置实时预览）
  const sgModuleBackfillFieldOptions = ref([]);
  const sgModuleBackfillFieldsLoading = ref(false);
  const sgModuleBackfillFieldsLoaded = ref(false);
  const groupSendForm = reactive({
    ticketNo: '',
    forcePush: false,
  });
  const manualAutomationForm = reactive({
    ticketNo: '',
    source: 'bitable',
  });
  const personQueryForm = reactive({
    userId: '',
    email: '',
  });
  const summaryRunForm = reactive({
    startTime: '',
    endTime: '',
  });
  const customStatisticsRunForm = reactive({
    profileCodes: [],
    send: true,
  });
  // 版本登记对账手动执行状态：dryRun 试运行只对比不发送。
  const versionCheckRunLoading = ref(false);
  const versionCheckRunForm = reactive({
    dryRun: true,
  });
  const versionCheckRunResult = ref(null);
  const customStatisticsRunResult = ref([]);
  const autoCategoryForm = reactive({
    strategy: 'ai',
    aiPromptCode: '',
    onlyUncategorized: true,
    allTickets: true,
    forceReclassify: true,
    pageNum: 1,
    pageSize: 100,
    ticketIdsText: '',
  });
  // mappingTexts 已通过 useSyncConfig() 提供

  /**
   * 新增一条空的优先级/条件路由。
   * 实现过程：向 form.groupPush.priorityRoutes 追加一条 condition/priorities 均为空的
   * 路由对象，用户可只填条件表达式或只选优先级；condition 与 priorities 都留空时
   * 作为兜底路由（匹配所有工单）。
   */
  const addPriorityRoute = () => {
    form.groupPush.priorityRoutes.push({ condition: '', priorities: [], pushIds: [], chatIds: [] });
  };

  /**
   * 创建远端同步字段的条件必填校验器。
   * 仅在启用远端同步时校验字段是否为空。
   * @param {string} message 校验失败提示文案。
   * @returns {(rule: any, value: any, callback: (error?: Error) => void) => void} Element Plus 表单校验回调。
   */

  /**
   * 归一化日期时间字符串，统一为 `YYYY-MM-DD HH:mm:ss`，不做时区换算。
   * @param {any} value 原始值。
   * @returns {string} 归一化后的时间文本。
   */

  watch(
    () => form.remoteSync.enabled,
    (enabled) => {
      if (enabled) {
        return;
      }
    // 模板 ref 已随页签拆入子组件，通过 ctx 传入的 ref 获取（保持父组件保存前校验能力）
    const remoteFormEl = remoteFormRef.value;
      if (!remoteFormEl || typeof remoteFormEl.clearValidate !== 'function') {
        return;
      }
      remoteFormEl.clearValidate(['pullUrl', 'ackUrl', 'consumer']);
    }
  );

  watch(
    () => [
      form.bitablePull.appId,
      form.bitablePull.appSecret,
      form.bitablePull.appToken,
      form.bitablePull.tableId,
      form.bitablePull.viewId,
      form.bitablePull.filterFormula,
      form.bitableCommon.appId,
      form.bitableCommon.appSecret,
      form.bitableCommon.appToken,
      form.bitableCommon.tableId,
      form.bitableCommon.viewId,
      form.bitableCommon.filterFormula,
      form.feishuAuth.appId,
      form.feishuAuth.appSecret,
    ],
    () => {
      bitablePullFieldsLoaded.value = false;
      bitablePullFieldOptions.value = [];
    }
  );

  /**
   * 加载 AI Provider 和提示词模板选项。
   * 页面仍允许手工输入编码，选项加载失败时不阻塞配置保存。
   */
  function formatProviderOptionLabel(item = {}) {
    const code = item.providerCode || '';
    const name = item.providerName || code || '-';
    const modelName = item.defaultModel || '';
    return `${name}${code && name !== code ? ` [${code}]` : ''}${modelName ? ` - ${modelName}` : ''}`;
  }

  function formatPromptOptionLabel(item = {}) {
    const code = item.promptCode || item.templateCode || item.value || '';
    const name = item.promptName || item.templateName || item.label || code || '-';
    return `${name}${code && name !== code ? ` [${code}]` : ''}`;
  }

  /**
   * Provider 变更时加载该 Provider 的可用模型列表。
   * @param {string} sectionName 配置段名称
   * @param {string} providerCode Provider 编码
   */
  function handleProviderModelChange(sectionName, providerCode) {
    if (!providerCode) {
      lightModelOptionsMap.value[providerCode] = [];
      return;
    }
    if (lightModelOptionsMap.value[providerCode]) return;
    listAiProviderModelOptions(providerCode)
      .then((response) => {
        lightModelOptionsMap.value[providerCode] = Array.isArray(response.data)
          ? response.data
          : [];
      })
      .catch(() => {
        lightModelOptionsMap.value[providerCode] = [];
      });
  }

  /**
   * 预加载所有已配置 Provider 的模型列表。
   */
  function preloadModelOptions() {
    const sections = [
      'aiSyncExtract',
      'translateConfig',
      'titleSummaryConfig',
      'statusSummaryConfig',
      'knowledgeConfig',
      'imageRecognizeConfig',
      'aiClassification',
      'summaryReport',
    ];
    sections.forEach((section) => {
      const providerCode = form[section]?.providerCode || form[section]?.aiProviderCode;
      if (providerCode) {
        handleProviderModelChange(section, providerCode);
      }
    });
  }

  function loadAiOptions() {
    // Agent 列表改由公共 AgentSelect 组件内部加载，这里只拉 Provider 选项。
    listAiProviderOptions({ usage: 'ticket_analysis_worker' })
      .then((response) => {
        analysisProviderOptions.value = Array.isArray(response.data) ? response.data : [];
      })
      .catch(() => {
        analysisProviderOptions.value = [];
      });
    listAiProviderOptions({ usage: 'ticket_light_text', executor: 'direct_http' })
      .then((response) => {
        lightProviderOptions.value = Array.isArray(response.data) ? response.data : [];
      })
      .catch(() => {
        lightProviderOptions.value = [];
      });
    // 图片识别 Provider：按"工单图片识别"用途+直连执行器过滤（视觉能力专用候选，
    // 与轻量文本候选分离——responses 协议网关即使配了轻量文本也不该出现在这里）。
    listAiProviderOptions({ usage: 'ticket_image_recognize', executor: 'direct_http' })
      .then((response) => {
        imageProviderOptions.value = Array.isArray(response.data) ? response.data : [];
      })
      .catch(() => {
        imageProviderOptions.value = [];
      });
    listAiPromptTemplateOptions({
      template_category: 'translate,knowledge,classification,analysis,common',
      enabled_only: true,
    })
      .then((response) => {
        promptOptions.value = Array.isArray(response.data) ? response.data : [];
      })
      .catch(() => {
        promptOptions.value = [];
      });
  }

  function normalizeOptionalInt(value) {
    if (value === null || value === undefined || value === '') {
      return null;
    }
    const parsed = Number(value);
    if (!Number.isFinite(parsed)) {
      return null;
    }
    return Math.trunc(parsed);
  }

  function normalizeOptionalEmail(value) {
    const text = String(value || '').trim();
    return text || null;
  }

  function validatePersonQuery() {
    const hasUserId = normalizeOptionalInt(personQueryForm.userId);
    const hasEmail = normalizeOptionalEmail(personQueryForm.email);
    if (!hasUserId && !hasEmail) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.inputUserIdOrEmail'));
      return null;
    }
    return {
      userId: hasUserId,
      email: hasEmail,
    };
  }

  function handlePreviewPersonReminder() {
    const payload = validatePersonQuery();
    if (!payload) {
      return;
    }
    personPreviewLoading.value = true;
    previewTicketSyncPersonReminder(payload)
      .then((response) => {
        personPreviewResult.value = response.data || null;
        if (response.data?.skipped) {
          proxy.$modal.msgWarning(response.data?.skipReason || t('ticketSyncInbound.msgs.statsSkipped'));
        } else {
          proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.statsDone'));
        }
      })
      .catch((error) => {
        personPreviewResult.value = null;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.statsFailed'));
      })
      .finally(() => {
        personPreviewLoading.value = false;
      });
  }

  function handleRunPersonReminder() {
    personRunLoading.value = true;
    const payload = {
      userId: normalizeOptionalInt(personQueryForm.userId),
      email: normalizeOptionalEmail(personQueryForm.email),
    };
    runTicketSyncPersonReminder(payload)
      .then((response) => {
        if (response.data?.skipped) {
          proxy.$modal.msgWarning(response.data?.skipReason || t('ticketSyncInbound.msgs.reminderSkipped'));
        } else {
          proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.reminderDone', { n: response.data?.sentPeople || 0 }));
        }
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.reminderFailed'));
      })
      .finally(() => {
        personRunLoading.value = false;
      });
  }

  function handleRunSummaryReport() {
    const payload = {
      startTime: summaryRunForm.startTime || null,
      endTime: summaryRunForm.endTime || null,
    };
    summaryRunLoading.value = true;
    runTicketSyncSummaryReport(payload)
      .then((response) => {
        const totalCount = response.data?.statSummary?.totalCount || 0;
        proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.summaryDone', { n: totalCount }));
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.summaryFailed'));
      })
      .finally(() => {
        summaryRunLoading.value = false;
      });
  }

  /**
   * 手动执行工单版本登记对账。
   * 实现过程：dryRun=true 只对比返回缺失明细（展示在表单下方），false 时直接发送通知。
   */
  function handleRunVersionRegistrationCheck() {
    versionCheckRunLoading.value = true;
    runTicketSyncVersionRegistrationCheck({
      dryRun: Boolean(versionCheckRunForm.dryRun),
    })
      .then((response) => {
        versionCheckRunResult.value = response.data || {};
        if (response.data?.skipped) {
          proxy.$modal.msgWarning(
            t('ticketSyncInbound.msgs.versionCheckSkipped', {
              reason: response.data.skipReason || t('ticketSyncInbound.msgs.versionCheckSkippedDefault'),
            })
          );
          return;
        }
        const missing = response.data?.missingCount ?? 0;
        const mismatch = response.data?.mismatchCount ?? 0;
        if (versionCheckRunForm.dryRun) {
          proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.versionCheckDryRun', { missing, mismatch }));
        } else {
          proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.versionCheckDone', { missing, mismatch }));
        }
      })
      .catch((error) => {
        versionCheckRunResult.value = null;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.versionCheckFailed'));
      })
      .finally(() => {
        versionCheckRunLoading.value = false;
      });
  }

  function handleRunCustomStatistics() {
    customStatisticsRunLoading.value = true;
    runTicketCustomStatistics({
      profileCodes: customStatisticsRunForm.profileCodes.length
        ? customStatisticsRunForm.profileCodes
        : null,
      send: customStatisticsRunForm.send,
    })
      .then((response) => {
        customStatisticsRunResult.value = Array.isArray(response.data) ? response.data : [];
        proxy.$modal.msgSuccess(
          t('ticketSyncInbound.msgs.customStatsDone', { n: customStatisticsRunResult.value.length })
        );
      })
      .catch((error) => {
        customStatisticsRunResult.value = [];
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.customStatsFailed'));
      })
      .finally(() => {
        customStatisticsRunLoading.value = false;
      });
  }

  function buildBitablePullPreviewPayload() {
    return {
      bitablePull: {
        enabled: Boolean(form.bitablePull.enabled),
        appId: String(form.bitablePull.appId || '').trim(),
        appSecret: String(form.bitablePull.appSecret || '').trim(),
        appToken: String(form.bitablePull.appToken || '').trim(),
        tableId: String(form.bitablePull.tableId || '').trim(),
        viewId: String(form.bitablePull.viewId || '').trim(),
        pageSize: Math.min(Math.max(Number(form.bitablePull.pageSize || 1), 1), 500),
        filterFormula: String(form.bitablePull.filterFormula || '').trim(),
        sourceSystem: String(form.bitablePull.sourceSystem || '').trim(),
      },
      bitableCommon: {
        appId: String(form.bitableCommon.appId || '').trim(),
        appSecret: String(form.bitableCommon.appSecret || '').trim(),
        appToken: String(form.bitableCommon.appToken || '').trim(),
        tableId: String(form.bitableCommon.tableId || '').trim(),
        viewId: String(form.bitableCommon.viewId || '').trim(),
        pageSize: Math.min(Math.max(Number(form.bitableCommon.pageSize || 1), 1), 500),
        filterFormula: String(form.bitableCommon.filterFormula || '').trim(),
      },
      feishuAuth: {
        appId: String(form.feishuAuth.appId || '').trim(),
        appSecret: String(form.feishuAuth.appSecret || '').trim(),
      },
    };
  }

  /**
   * 按输入工单号手动执行多维表格拉取后的自动化流程。
   */
  function handleRunManualAutomation() {
    const ticketNo = String(manualAutomationForm.ticketNo || '').trim();
    if (!ticketNo) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.inputTicketNo'));
      return;
    }
    manualAutomationLoading.value = true;
    runTicketManualAutomation({
      ticketNo,
      source: manualAutomationForm.source,
    })
      .then((response) => {
        const sourceLabel = manualAutomationForm.source === 'database'
          ? t('ticketSyncInbound.msgs.sourceDatabase')
          : t('ticketSyncInbound.msgs.sourceBitable');
        proxy.$modal.msgSuccess(
          t('ticketSyncInbound.msgs.manualAutomationDone', {
            source: sourceLabel,
            ticketNo: response.data?.ticketNo || ticketNo,
          })
        );
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.manualAutomationFailed'));
      })
      .finally(() => {
        manualAutomationLoading.value = false;
      });
  }

  function handlePreviewBitablePullFields() {
    bitablePullFieldsLoading.value = true;
    previewTicketSyncBitablePullFields(buildBitablePullPreviewPayload())
      .then((response) => {
        bitablePullFieldOptions.value = Array.isArray(response.data?.fieldNames)
          ? response.data.fieldNames
          : [];
        bitablePullFieldsLoaded.value = true;
        proxy.$modal.msgSuccess(
          bitablePullFieldOptions.value.length
            ? t('ticketSyncInbound.msgs.fieldsRead', { n: bitablePullFieldOptions.value.length })
            : t('ticketSyncInbound.msgs.fieldsNotFoundBitable')
        );
      })
      .catch((error) => {
        bitablePullFieldOptions.value = [];
        bitablePullFieldsLoaded.value = false;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readFieldsFailed'));
      })
      .finally(() => {
        bitablePullFieldsLoading.value = false;
      });
  }

  function handleBitablePullFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (bitablePullFieldsLoading.value || bitablePullFieldsLoaded.value) {
      return;
    }
    handlePreviewBitablePullFields();
  }

  /**
   * 构建目标表字段预览请求载荷（sectionKey 区分回写段/模块回填段；空值由后端回退库内配置）。
   *
   * @param {string} sectionKey 业务段：bitableWriteback（默认）或 bitableModuleBackfill。
   * @param {string} pullSection 拉取主段：snowPull（默认，读 snowPull.<sectionKey>）或 sgPull（读 sgPull.<sectionKey>）。
   */
  function buildSnowWritebackPreviewPayload(sectionKey = 'bitableWriteback', pullSection = 'snowPull') {
    const payload = {
      bitableCommon: {
        appId: String(form.bitableCommon?.appId || '').trim(),
        appSecret: String(form.bitableCommon?.appSecret || '').trim(),
        appToken: String(form.bitableCommon?.appToken || '').trim(),
        tableId: String(form.bitableCommon?.tableId || '').trim(),
      },
      feishuAuth: {
        appId: String(form.feishuAuth?.appId || '').trim(),
        appSecret: String(form.feishuAuth?.appSecret || '').trim(),
      },
    };
    // SG 主段取 sgPull 下的业务段；SN 主段取 snowPull 下的业务段
    const sectionSource = pullSection === 'sgPull' ? form.sgPull : form.snowPull;
    if (sectionKey === 'bitableModuleBackfill') {
      payload.sectionKey = sectionKey;
      payload.pullSection = pullSection;
      payload.bitableModuleBackfill = {
        appToken: String(sectionSource?.bitableModuleBackfill?.appToken || '').trim(),
        tableId: String(sectionSource?.bitableModuleBackfill?.tableId || '').trim(),
      };
    } else {
      payload.pullSection = pullSection;
      payload.bitableWriteback = {
        appToken: String(sectionSource?.bitableWriteback?.appToken || '').trim(),
        tableId: String(sectionSource?.bitableWriteback?.tableId || '').trim(),
      };
    }
    return payload;
  }

  /**
   * 读取回写目标表字段（「读取表格字段」按钮 + 下拉展开自动加载共用）。
   */
  function handlePreviewSnowWritebackFields() {
    snowWritebackFieldsLoading.value = true;
    previewTicketSyncSnowWritebackFields(buildSnowWritebackPreviewPayload())
      .then((response) => {
        const fields = Array.isArray(response.data?.fields) ? response.data.fields : [];
        snowWritebackFieldOptions.value = fields;
        snowWritebackFieldNameSet.value = new Set(fields.map((item) => item.name));
        // 手输列名后再加载元数据时，也补齐新行的类型建议。
        form.snowPull.bitableWriteback.fieldMappings.forEach((row) => applyWritebackValueTypeSuggestion(row, 'snowPull'));
        snowWritebackFieldsLoaded.value = true;
        proxy.$modal.msgSuccess(
          fields.length
            ? t('ticketSyncInbound.msgs.fieldsRead', { n: fields.length })
            : t('ticketSyncInbound.msgs.fieldsNotFoundWriteback')
        );
      })
      .catch((error) => {
        snowWritebackFieldOptions.value = [];
        snowWritebackFieldNameSet.value = new Set();
        snowWritebackFieldsLoaded.value = false;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readWritebackFieldsFailed'));
      })
      .finally(() => {
        snowWritebackFieldsLoading.value = false;
      });
  }

  /**
   * 回写字段映射「表格列名」下拉展开时自动加载目标表字段（首次展开拉一次，之后缓存）。
   */
  function handleSnowWritebackFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (snowWritebackFieldsLoading.value || snowWritebackFieldsLoaded.value) {
      return;
    }
    handlePreviewSnowWritebackFields();
  }

  /**
   * 读取内部工单字段分组选项（首次展开拉一次，之后缓存；纯反射接口无数据库访问）。
   */
  function handleSnowWritebackTicketFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (snowWritebackTicketFieldsLoading.value || snowWritebackTicketFieldsLoaded.value) {
      return;
    }
    snowWritebackTicketFieldsLoading.value = true;
    getTicketSyncSnowWritebackTicketFields()
      .then((response) => {
        const groups = Array.isArray(response.data?.groups) ? response.data.groups : [];
        snowWritebackTicketFieldGroups.value = groups;
        const valueMap = {};
        groups.forEach((group) => {
          (group.options || []).forEach((option) => {
            valueMap[option.value] = option;
          });
        });
        snowWritebackTicketFieldMap.value = valueMap;
        // 内部字段元数据异步到达后重算新行，目标列的非文本类型仍优先。
        for (const sourceKey of ['snowPull', 'sgPull']) {
          form[sourceKey].bitableWriteback.fieldMappings.forEach((row) => applyWritebackValueTypeSuggestion(row, sourceKey));
        }
        snowWritebackTicketFieldsLoaded.value = true;
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readInternalFieldsFailed'));
      })
      .finally(() => {
        snowWritebackTicketFieldsLoading.value = false;
      });
  }

  /**
   * 新行按目标列元数据建议类型；文本列再参考内部时间字段，已保存或手选的类型保持原值。
   */
  function applyWritebackValueTypeSuggestion(row, sourceKey) {
    if (!row.valueTypeAuto && row.valueType) return;
    const options = sourceKey === 'sgPull' ? sgWritebackFieldOptions.value : snowWritebackFieldOptions.value;
    const targetMeta = options.find((item) => item.name === row.bitableField);
    const sourceMeta = snowWritebackTicketFieldMap.value?.[row.ticketField];
    // 附件、人员、单选和日期列以目标类型为准；未知列或文本列可参考内部字段。
    const suggestion = targetMeta?.valueTypeSuggestion;
    row.valueType = suggestion && suggestion !== 'text'
      ? suggestion
      : sourceMeta?.isDatetime ? 'date' : 'text';
  }

  /**
   * SN/SG 回写映射行内部字段变更：附件不消费内部字段，其余类型复用同一建议规则。
   */
  function handleSnowWritebackTicketFieldChange(row, fieldName, sourceKey = 'snowPull') {
    if (row.valueType === 'attachment') return;
    applyWritebackValueTypeSuggestion(row, sourceKey);
  }

  /**
   * SN 回写目标列变更：允许默认文本类型联动，保留用户手选类型。
   */
  function handleSnowWritebackBitableFieldChange(row, fieldName) {
    applyWritebackValueTypeSuggestion(row, 'snowPull');
  }

  /**
   * 读取模块回填数据源表字段（回填段下拉展开自动加载；首次拉一次，之后缓存）。
   */
  function handleSnowModuleBackfillFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (snowModuleBackfillFieldsLoading.value || snowModuleBackfillFieldsLoaded.value) {
      return;
    }
    snowModuleBackfillFieldsLoading.value = true;
    previewTicketSyncSnowWritebackFields(buildSnowWritebackPreviewPayload('bitableModuleBackfill'))
      .then((response) => {
        const fields = Array.isArray(response.data?.fields) ? response.data.fields : [];
        snowModuleBackfillFieldOptions.value = fields;
        snowModuleBackfillFieldsLoaded.value = true;
        proxy.$modal.msgSuccess(
          fields.length
            ? t('ticketSyncInbound.msgs.fieldsRead', { n: fields.length })
            : t('ticketSyncInbound.msgs.fieldsNotFoundBackfill')
        );
      })
      .catch((error) => {
        snowModuleBackfillFieldOptions.value = [];
        snowModuleBackfillFieldsLoaded.value = false;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readBackfillFieldsFailed'));
      })
      .finally(() => {
        snowModuleBackfillFieldsLoading.value = false;
      });
  }

  /**
   * 读取 SG 回写目标表字段（sgPull.bitableWriteback 段；「读取表格字段」按钮 + 下拉展开自动加载共用）。
   */
  function handlePreviewSgWritebackFields() {
    sgWritebackFieldsLoading.value = true;
    previewTicketSyncSnowWritebackFields(buildSnowWritebackPreviewPayload('bitableWriteback', 'sgPull'))
      .then((response) => {
        const fields = Array.isArray(response.data?.fields) ? response.data.fields : [];
        sgWritebackFieldOptions.value = fields;
        form.sgPull.bitableWriteback.fieldMappings.forEach((row) => applyWritebackValueTypeSuggestion(row, 'sgPull'));
        sgWritebackFieldsLoaded.value = true;
        proxy.$modal.msgSuccess(
          fields.length
            ? t('ticketSyncInbound.msgs.fieldsRead', { n: fields.length })
            : t('ticketSyncInbound.msgs.fieldsNotFoundWriteback')
        );
      })
      .catch((error) => {
        sgWritebackFieldOptions.value = [];
        sgWritebackFieldsLoaded.value = false;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readWritebackFieldsFailed'));
      })
      .finally(() => {
        sgWritebackFieldsLoading.value = false;
      });
  }

  /**
   * SG 回写字段映射「表格列名」下拉展开时自动加载目标表字段（首次展开拉一次，之后缓存）。
   */
  function handleSgWritebackFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (sgWritebackFieldsLoading.value || sgWritebackFieldsLoaded.value) {
      return;
    }
    handlePreviewSgWritebackFields();
  }

  /**
   * SG 回写目标列变更：与 SN 共用建议规则，手选类型不再随字段变化。
   */
  function handleSgWritebackBitableFieldChange(row, fieldName) {
    applyWritebackValueTypeSuggestion(row, 'sgPull');
  }

  /**
   * 读取 SG 模块回填数据源表字段（sgPull.bitableModuleBackfill 段；下拉展开自动加载；首次拉一次，之后缓存）。
   */
  function handleSgModuleBackfillFieldSelectVisibleChange(visible) {
    if (!visible) {
      return;
    }
    if (sgModuleBackfillFieldsLoading.value || sgModuleBackfillFieldsLoaded.value) {
      return;
    }
    sgModuleBackfillFieldsLoading.value = true;
    previewTicketSyncSnowWritebackFields(buildSnowWritebackPreviewPayload('bitableModuleBackfill', 'sgPull'))
      .then((response) => {
        const fields = Array.isArray(response.data?.fields) ? response.data.fields : [];
        sgModuleBackfillFieldOptions.value = fields;
        sgModuleBackfillFieldsLoaded.value = true;
        proxy.$modal.msgSuccess(
          fields.length
            ? t('ticketSyncInbound.msgs.fieldsRead', { n: fields.length })
            : t('ticketSyncInbound.msgs.fieldsNotFoundBackfill')
        );
      })
      .catch((error) => {
        sgModuleBackfillFieldOptions.value = [];
        sgModuleBackfillFieldsLoaded.value = false;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.readBackfillFieldsFailed'));
      })
      .finally(() => {
        sgModuleBackfillFieldsLoading.value = false;
      });
  }

  function parseAutoCategoryRegexRules() {
    if (autoCategoryForm.strategy !== 'regex') {
      return null;
    }
    const text = String(autoCategoryRegexText.value || '').trim();
    if (!text) {
      return null;
    }
    try {
      const parsed = JSON.parse(text);
      if (!Array.isArray(parsed)) {
        throw new Error(t('ticketSyncInbound.msgs.regexMustBeArray'));
      }
      return parsed;
    } catch (error) {
      throw new Error(error?.message || t('ticketSyncInbound.msgs.regexJsonError'));
    }
  }

  function parseAutoCategoryTicketNos() {
    const text = String(autoCategoryForm.ticketIdsText || '').trim();
    if (!text) {
      return null;
    }
    const nos = Array.from(
      new Set(
        text
          .split(/[\s,，;；]+/)
          .map((item) => String(item).trim())
          .filter((item) => item.length > 0)
      )
    );
    if (!nos.length) {
      throw new Error(t('ticketSyncInbound.msgs.ticketNosError'));
    }
    return nos;
  }

  function buildAutoCategoryPayload(overrides = {}) {
    const ticketNos = parseAutoCategoryTicketNos();
    const payload = {
      ticketNos,
      strategy: autoCategoryForm.strategy,
      aiPromptCode:
        autoCategoryForm.strategy === 'ai'
          ? String(
              autoCategoryForm.aiPromptCode || form.aiClassification.promptCode || ''
            ).trim() || null
          : null,
      onlyUncategorized: Boolean(autoCategoryForm.onlyUncategorized),
      allTickets: Boolean(autoCategoryForm.allTickets),
      forceReclassify: Boolean(autoCategoryForm.forceReclassify),
      pageNum: Math.max(Number(autoCategoryForm.pageNum || 1), 1),
      pageSize: Math.min(Math.max(Number(autoCategoryForm.pageSize || 100), 1), 500),
      regexRules: parseAutoCategoryRegexRules(),
    };
    return { ...payload, ...overrides };
  }

  function executeBatchReclassify(payload, successPrefix = null) {
    autoCategoryRunLoading.value = true;
    batchReclassifyTicketSync(payload)
      .then((response) => {
        const data = response.data || {};
        const successCount = Number(data.successCount || 0);
        const skippedCount = Number(data.skippedCount || 0);
        const failedCount = Number(data.failedCount || 0);
        proxy.$modal.msgSuccess(
          t('ticketSyncInbound.msgs.reclassifyResult', {
            prefix: successPrefix || t('ticketSyncInbound.msgs.reclassifyDonePrefix'),
            success: successCount,
            skipped: skippedCount,
            failed: failedCount,
          })
        );
        handleLoadAutoCategoryStats();
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.reclassifyFailed'));
      })
      .finally(() => {
        autoCategoryRunLoading.value = false;
      });
  }

  function handleLoadAutoCategoryStats() {
    autoCategoryStatsLoading.value = true;
    getTicketSyncAutoCategoryStats()
      .then((response) => {
        autoCategoryStats.value = response.data || null;
        proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.uncategorizedStatsDone'));
      })
      .catch((error) => {
        autoCategoryStats.value = null;
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.uncategorizedStatsFailed'));
      })
      .finally(() => {
        autoCategoryStatsLoading.value = false;
      });
  }

  function handleBatchReclassifyByConfig() {
    try {
      const payload = buildAutoCategoryPayload();
      executeBatchReclassify(payload);
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.reclassifyParamError'));
    }
  }

  function handleForceReclassifyAll() {
    try {
      const payload = buildAutoCategoryPayload({
        allTickets: true,
        onlyUncategorized: false,
        forceReclassify: true,
      });
      executeBatchReclassify(payload, t('ticketSyncInbound.msgs.forceReclassifyDone'));
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.forceReclassifyParamError'));
    }
  }

  function handleSendGroupPushByTicket() {
    const ticketNo = String(groupSendForm.ticketNo || '').trim();
    if (!ticketNo) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.inputTicketNoForPush'));
      return;
    }
    groupSendLoading.value = true;
    sendTicketSyncGroupPushByTicket({
      ticketNo,
      forcePush: Boolean(groupSendForm.forcePush),
    })
      .then((response) => {
        if (response.data?.skipped) {
          proxy.$modal.msgWarning(response.data?.skipReason || t('ticketSyncInbound.msgs.pushSkipped'));
          return;
        }
        const successCount = response.data?.pushSuccessCount || 0;
        const stateUpdated = response.data?.groupPushSentOnceUpdated ? t('ticketSyncInbound.msgs.pushDedupUpdated') : '';
        proxy.$modal.msgSuccess(t('ticketSyncInbound.msgs.pushDone', { n: successCount, suffix: stateUpdated }));
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.sendFailed'));
      })
      .finally(() => {
        groupSendLoading.value = false;
      });
  }

  // === 群成员同步与手动发消息 ===

  /** 查询群成员缓存状态（各群人数与最近同步时间）。 */
  function loadMemberSyncStatus() {
    getTicketGroupMembersStatus()
      .then((response) => {
        const data = response.data || {};
        memberSyncStatus.value = {
          chats: Array.isArray(data.chats) ? data.chats : [],
          totalMembers: Number(data.totalMembers || 0),
        };
      })
      .catch(() => {
        memberSyncStatus.value = { chats: [], totalMembers: 0 };
      });
  }

  /** 手动触发群成员同步（按已保存配置的群列表），完成后刷新状态展示。 */
  function handleRefreshGroupMembers() {
    memberSyncRefreshing.value = true;
    refreshTicketGroupMembers({})
      .then((response) => {
        const data = response.data || {};
        if (data.skipped) {
          proxy.$modal.msgWarning(data.skipReason || t('ticketSyncInbound.msgs.syncSkipped'));
          return;
        }
        const failed = Array.isArray(data.failedChats) ? data.failedChats.length : 0;
        const base = t('ticketSyncInbound.msgs.memberSyncDone', {
          chats: data.chatCount || 0,
          members: data.memberCount || 0,
        });
        proxy.$modal.msgSuccess(failed ? base + t('ticketSyncInbound.msgs.memberSyncPartFailed', { n: failed }) : base);
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.memberSyncFailed'));
      })
      .finally(() => {
        memberSyncRefreshing.value = false;
        loadMemberSyncStatus();
      });
  }

  /** 打开手动发消息弹窗，目标群预填群成员同步配置（已保存值）。 */
  function openGroupMessageDialog() {
    groupMessageDialog.visible = true;
    groupMessageDialog.sending = false;
    if (!groupMessageDialog.chatIds.length) {
      const saved = Array.isArray(form.groupMemberSync?.chatIds) ? form.groupMemberSync.chatIds : [];
      groupMessageDialog.chatIds = saved.slice(0, 1);
    }
  }

  /**
   * @ 人搜索回调（el-mention）。
   * 300ms 防抖后调用本地缓存搜索接口，支持姓名/拼音全拼/拼音首字母/邮箱模糊。
   * @param {string} keyword @ 后的搜索串。
   */
  function handleMemberSearch(keyword) {
    const query = String(keyword || '').trim();
    if (memberSearchTimer.value) {
      clearTimeout(memberSearchTimer.value);
    }
    if (!query) {
      memberMentionOptions.value = [];
      return;
    }
    memberSearchTimer.value = setTimeout(() => {
      memberSearchLoading.value = true;
      searchTicketGroupMembers({ keyword: query, limit: 20 })
        .then((response) => {
          const rows = Array.isArray(response.data?.rows) ? response.data.rows : [];
          const map = { ...memberOpenIdMap.value };
          memberMentionOptions.value = rows.map((row) => {
            map[row.name] = row.openId;
            return {
              value: row.name,
              label: `${row.name}${row.email ? `（${row.email}）` : ''}`,
            };
          });
          memberOpenIdMap.value = map;
        })
        .catch(() => {
          memberMentionOptions.value = [];
        })
        .finally(() => {
          memberSearchLoading.value = false;
        });
    }, 300);
  }

  /** 发送手动群消息：从正文提取 @显示名，按缓存映射构建 mentions 后提交。 */
  function handleSendGroupMessage() {
    const chatIds = (groupMessageDialog.chatIds || []).map((item) => String(item || '').trim()).filter(Boolean);
    const content = String(groupMessageDialog.content || '').trim();
    if (!chatIds.length) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.selectTargetGroup'));
      return;
    }
    if (!content) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.inputMessageContent'));
      return;
    }
    // 从正文提取 @xxx 占位，映射到 openId；映射不上的占位提示用户重新搜索选择
    const mentionNames = [...new Set([...content.matchAll(/@([^\s@，,。；;:：!！?？]+)/g)].map((m) => m[1]))];
    const mentions = [];
    const unknownNames = [];
    mentionNames.forEach((name) => {
      const openId = memberOpenIdMap.value[name];
      if (openId) {
        mentions.push({ openId, name });
      } else {
        unknownNames.push(name);
      }
    });
    if (unknownNames.length) {
      proxy.$modal.msgWarning(t('ticketSyncInbound.msgs.mentionUnknown', { names: unknownNames.join('、') }));
      return;
    }
    groupMessageDialog.sending = true;
    sendTicketGroupMessage({ chatIds, content, mentions })
      .then((response) => {
        const data = response.data || {};
        proxy.$modal.msgSuccess(
          t('ticketSyncInbound.msgs.groupMsgDone', {
            success: data.successCount || 0,
            total: data.chatCount || chatIds.length,
          })
        );
        groupMessageDialog.visible = false;
        groupMessageDialog.content = '';
      })
      .catch((error) => {
        proxy.$modal.msgError(error?.message || t('ticketSyncInbound.msgs.sendFailed'));
      })
      .finally(() => {
        groupMessageDialog.sending = false;
      });
  }

  function loadPushOptions() {
    pushOptionsLoading.value = true;
    listTicketSyncNotifyPushOptions()
      .then((response) => {
        pushOptions.value = Array.isArray(response.data) ? response.data : [];
      })
      .finally(() => {
        pushOptionsLoading.value = false;
      });
  }

  // === 页签数据懒加载（二期优化）===
  // 首屏只加载"入库流程"页签必需的数据；其余页签的数据在首次激活该页签时再拉，
  // 记录页签是否已加载过，避免重复请求（各加载函数自身幂等，双保险）。
  const loadedTabNames = ref({});
  // 当前激活页签：显式 v-model 固定初始页签（三期拆分后 pane 内容为子组件，
  // 依赖 EP 内部"默认选第一个 pane"的隐式行为在首屏不稳定，显式声明保证确定性）
  const activeConfigTab = ref('入库流程');
  // 页签名 → 数据加载动作映射
  const tabDataLoaders = {
    // 来源与拉取：远端同步链接凭证 + SN 拉取凭证 + SN 接单回写凭据 + SG 提取凭据
    来源与拉取: () => {
      loadRemoteCredentialOptions();
      loadSnowCredentialOptions();
      loadSnowWriteCredentialOptions();
      loadSgCredentialOptions();
    },
    评论同步: () => {},
    通知任务: () => {
      loadMemberSyncStatus();
    },
    // 统计与分类：自定义趋势指标条件枚举（项目/模块字典；①.6 弹窗打开时也会按需加载，函数自带幂等守卫）
    统计与分类: () => {
      ensureCustomTrendEnumOptions();
    },
    操作: () => {
      handleLoadAutoCategoryStats();
    },
  };
  /** 页签切换：首次激活时拉取该页签专属数据（el-tabs tab-change 事件） */
  function handleConfigTabChange(tabName) {
    if (!tabName || loadedTabNames.value[tabName]) return;
    loadedTabNames.value[tabName] = true;
    const loader = tabDataLoaders[tabName];
    if (loader) loader();
  }

  // === 惰性打开需要按需加载数据的弹窗（二期优化：非首屏必需的请求不在 onMounted 发） ===
  // ①.6 字段归属规则弹窗：项目/模块字典按需加载（ensureCustomTrendEnumOptions 自带幂等守卫，失败可重试）
  function openFieldRuleDialog() {
    ensureCustomTrendEnumOptions();
    fieldRuleDialogVisible.value = true;
  }
  // ⑦ 日志拉取设置弹窗：存储/外部接口两套独立配置按需加载（只拉一次）；这两套配置有各自独立保存按钮，主"保存配置"不依赖
  const logPullConfigLoaded = ref(false);
  function openLogPullDialog() {
    if (!logPullConfigLoaded.value) {
      logPullConfigLoaded.value = true;
      logPullExternalLoadConfig();
      logPullStorageLoadConfig();
    }
    logPullDialogVisible.value = true;
  }

  // === 页签子组件共享上下文（三期拆分）：状态与方法一次性 provide，子组件 inject 后按名解构 ===
  // 远端同步链接表单的模板 ref 随页签拆入子组件，经 ctx 传回父组件供保存前校验使用
  const remoteFormRef = ref(null);
  provide('syncAutomationCtx', {
    personReceiversText,
    versionCheckReceiversText,
    versionCheckVersionKeysText,
    mentionFieldOptions,
    loading,
    saving,
    workflowStatusOptions,
    // 工单状态基础枚举（页签拆分前 index.vue 直接 import 的裸常量，拆分后须显式 provide，
    // 否则子页签模板里 v-for="item in ticketStatusOptions" 解析为 undefined 渲染空下拉）
    ticketStatusOptions,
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
    snowWriteCredentialOptions,
    sgCredentialOptions,
    loadConfig,
    loadRemoteCredentialOptions,
    loadSnowCredentialOptions,
    loadSnowWriteCredentialOptions,
    loadSgCredentialOptions,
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
    // SN/SG 回写映射行增删：useSyncConfig 返回后必须同时进 provide 列表，
    // 否则子页签 inject 解构为 undefined，@click 绑 undefined 直接抛 a(...) is not a function
    addSnowWritebackMapping,
    removeSnowWritebackMapping,
    addSgWritebackMapping,
    removeSgWritebackMapping,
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
    imageProviderOptions,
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
    snowWritebackFieldOptions,
    snowWritebackFieldsLoading,
    snowWritebackTicketFieldGroups,
    snowWritebackTicketFieldsLoading,
    snowModuleBackfillFieldOptions,
    snowModuleBackfillFieldsLoading,
    sgWritebackFieldOptions,
    sgWritebackFieldsLoading,
    sgModuleBackfillFieldOptions,
    sgModuleBackfillFieldsLoading,
    sgFieldOptions,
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
    handlePreviewSnowWritebackFields,
    handleSnowWritebackFieldSelectVisibleChange,
    handleSnowWritebackTicketFieldSelectVisibleChange,
    handleSnowWritebackTicketFieldChange,
    handleSnowWritebackBitableFieldChange,
    handleSnowModuleBackfillFieldSelectVisibleChange,
    handlePreviewSgWritebackFields,
    handleSgWritebackFieldSelectVisibleChange,
    handleSgWritebackBitableFieldChange,
    handleSgModuleBackfillFieldSelectVisibleChange,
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
    remoteFormRef,
  });

  onMounted(() => {
    // 首屏仅保留"入库流程"页签必需请求：主配置、推送选项（⑦ 卡片通知渠道）、AI 选项（③④⑤⑥ 卡片）、工作流状态（④b/⑧ 触发状态）
    loadedTabNames.value['入库流程'] = true;
    loadConfig().then(() => {
      preloadModelOptions();
    });
    loadPushOptions();
    loadAiOptions();
    loadWorkflowStatuses();
  });
</script>

<style scoped>
  .ticket-sync-automation-page {
    background: linear-gradient(180deg, rgba(248, 250, 252, 0.96), rgba(255, 255, 255, 1));
    padding-bottom: 72px;
    display: block;
    width: 100%;
    max-width: 100%;
    align-self: stretch;
    box-sizing: border-box;
    /* 必须用 clip 而不是 hidden：hidden 会把 overflow-y 变成 auto，本元素变成滚动容器，
       导致底部 sync-action-bar 的 position: sticky 失效（按钮悬在内容末尾而非吸附视口底部）；
       clip 只做裁剪、不产生滚动容器，横向滚动防护与 sticky 吸底两者兼得。 */
    overflow-x: clip;
  }

  /* 页签容器：块级 + 允许收缩，避免 flex 主轴撑出横向滚动 */
  .config-tabs-wrap {
    width: 100%;
    min-width: 0;
    display: block;
  }

  .config-tabs-wrap :deep(.el-tabs__content) {
    overflow: hidden;
  }

  .config-tabs-wrap :deep(.el-tab-pane) {
    min-width: 0;
  }

  .ticket-sync-automation-page :deep(.el-form),
  .ticket-sync-automation-page :deep(.el-row),
  .ticket-sync-automation-page :deep(.el-col),
  .ticket-sync-automation-page :deep(.el-card),
  .ticket-sync-automation-page :deep(.el-card__body) {
    width: 100%;
    min-width: 0;
    box-sizing: border-box;
  }

  .ticket-sync-automation-page :deep(.el-form-item) {
    width: 100%;
    margin-bottom: 18px;
  }

  .ticket-sync-automation-page :deep(.el-form-item__content) {
    min-width: 0;
    width: 100%;
  }

  .ticket-sync-automation-page :deep(.el-input),
  .ticket-sync-automation-page :deep(.el-select),
  .ticket-sync-automation-page :deep(.el-input-number),
  .ticket-sync-automation-page :deep(.el-date-editor),
  .ticket-sync-automation-page :deep(.el-textarea) {
    width: 100%;
  }

  /* ---- 自适应与紧凑化 ---- */

  /* 表格撑宽根治：表格本体宽度受限，超宽列由 el-table 内部横向滚动，不再把页面撑宽 */
  .ticket-sync-automation-page :deep(.el-table),
  .config-dialog :deep(.el-table) {
    width: 100% !important;
    max-width: 100%;
  }

  .ticket-sync-automation-page :deep(.el-table__inner-wrapper),
  .config-dialog :deep(.el-table__inner-wrapper) {
    max-width: 100%;
  }

  /* 页签导航紧凑 */
  .config-tabs-wrap :deep(.el-tabs__nav-wrap)::after {
    height: 1px;
  }

  /* 卡片间距紧凑：mt16 → 视觉 12px */
  .ticket-sync-automation-page :deep(.sync-config-card) {
    border-radius: 10px;
  }

  .ticket-sync-automation-page :deep(.sync-config-card .el-card__body) {
    padding: 14px 16px;
  }

  /* 表单项间距紧凑 */
  .ticket-sync-automation-page :deep(.el-form-item) {
    margin-bottom: 12px;
  }

  .ticket-sync-automation-page :deep(.el-form-item__label) {
    padding-bottom: 2px;
  }

  /* 分隔线上下间距紧凑 */
  .ticket-sync-automation-page :deep(.el-divider--horizontal) {
    margin: 14px 0 12px;
  }

  /* 提示条紧凑 */
  .ticket-sync-automation-page :deep(.el-alert) {
    padding: 6px 12px;
  }

  .ticket-sync-automation-page :deep(.el-alert__description) {
    margin-top: 2px;
  }

  /* mt16 在本页统一收紧为 12px */
  .ticket-sync-automation-page .mt16,
  .ticket-sync-automation-page :deep(.mt16) {
    margin-top: 12px;
  }

  /* 弹窗内表单：窄屏降为单列（覆盖 Element Plus 的百分比列宽，需同时覆盖 width） */
  @media (max-width: 768px) {
    .config-dialog :deep(.el-col) {
      max-width: 100%;
      flex: 0 0 100%;
      width: 100%;
    }

    .config-dialog :deep(.el-form-item) {
      margin-bottom: 10px;
    }
  }

  /* 弹窗遮罩下页面禁止滚动 */
  .config-dialog :deep(.el-dialog) {
    margin-bottom: 4vh;
  }

  .sync-page-intro {
    border: 1px solid rgba(148, 163, 184, 0.35);
    border-radius: 16px;
    background: linear-gradient(135deg, rgba(255, 255, 255, 0.96), rgba(241, 245, 249, 0.92));
    padding: 18px 20px;
    margin-bottom: 16px;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.04);
  }

  .sync-page-intro__eyebrow {
    font-size: 12px;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: var(--el-color-primary);
    margin-bottom: 8px;
    font-weight: 700;
  }

  .sync-page-intro__title {
    margin: 0;
    font-size: 22px;
    line-height: 1.35;
    color: var(--el-text-color-primary);
  }

  .sync-page-intro__desc {
    margin: 10px 0 0;
    font-size: 14px;
    line-height: 1.8;
    color: var(--el-text-color-secondary);
    max-width: 100%;
  }

  .sync-config-card {
    border-radius: 12px;
    width: 100%;
  }

  .sync-card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px 12px;
    font-weight: 600;
  }

  .sync-card-header .el-tag {
    max-width: 100%;
    white-space: normal;
    height: auto;
    padding-top: 2px;
    padding-bottom: 2px;
  }

  .mapping-blocks {
    display: grid;
    gap: 12px;
  }

  .stat-config-grid {
    display: grid;
    gap: 16px;
  }

  .stat-config-section {
    border: 1px solid var(--el-border-color-lighter);
    border-radius: 8px;
    padding: 12px;
    background: #fff;
  }

  .stat-config-section__head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 12px;
    margin-bottom: 10px;
    font-weight: 600;
  }

  /* 旧分类候选清单编辑区 */
  .category-candidate-tip {
    font-size: 12px;
    color: var(--el-text-color-secondary);
    margin-bottom: 8px;
    line-height: 1.5;
  }

  .category-candidate-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
    min-height: 24px;
  }

  .category-candidate-tag {
    /* 标签由列表统一控制间距，去除 el-tag 默认外边距 */
    margin-right: 0;
  }

  .category-candidate-empty {
    font-size: 12px;
    color: var(--el-text-color-placeholder);
  }

  .category-expand-switch {
    display: flex;
    align-items: center;
  }

  .category-expand-help {
    margin-left: 4px;
    color: var(--el-text-color-secondary);
    cursor: help;
  }

  /* ①.5 人员映射「工单条件」表头问号提示：表头内联对齐，tooltip 内容限宽防止超长撑屏 */
  .condition-help-icon {
    margin-left: 4px;
    color: var(--el-text-color-secondary);
    cursor: help;
    vertical-align: middle;
  }

  .condition-help-tip {
    max-width: 360px;
    line-height: 1.6;

    p {
      margin: 0 0 4px;
    }
  }

  /* ①.5 人员映射规则拖动排序：行首把手光标与悬浮态；弹窗 append-to-body，scoped 样式经 :global 穿透 */
  :global(.rule-drag-handle) {
    cursor: grab;
    color: var(--el-text-color-secondary);

    &:hover {
      color: var(--el-color-primary);
    }

    &:active {
      cursor: grabbing;
    }
  }

  :global(.drag-sort-column .cell) {
    padding: 0;
  }

  .priority-route-list {
    display: grid;
    gap: 10px;
    width: 100%;
  }

  .priority-route-item {
    border: 1px dashed var(--el-border-color);
    border-radius: 10px;
    padding: 10px;
    background: var(--el-fill-color-blank);
  }

  /* 条件路由表达式行：与上方渠道选择行留出间距 */
  .priority-route-condition-row {
    margin-top: 8px;
  }

  .mention-rule-block {
    width: 100%;
  }

  .mention-rule-block__desc {
    color: var(--el-text-color-secondary);
    margin-bottom: 10px;
    line-height: 1.5;
  }

  .mapping-section {
    border: 1px solid var(--el-border-color-lighter);
    border-radius: 10px;
    padding: 14px;
    background: #fff;
  }

  .mapping-title {
    font-weight: 600;
    margin-bottom: 6px;
  }

  .mapping-desc {
    color: var(--el-text-color-secondary);
    margin-bottom: 10px;
    line-height: 1.5;
  }

  .mapping-switch-row {
    margin-top: 8px;

    :deep(.el-checkbox__label) {
      font-size: 12px;
      color: var(--el-text-color-secondary);
      line-height: 1.5;
      white-space: normal;
    }
  }

  .switch-inline-desc {
    margin-bottom: 0;
  }

  .switch-inline-desc__text {
    margin-top: 8px;
    font-size: 12px;
    line-height: 1.5;
    color: var(--el-text-color-secondary);
  }

  .form-help-text--section {
    margin-top: -6px;
    margin-bottom: 8px;
  }

  .sync-action-bar {
    display: flex;
    gap: 12px;
    justify-content: flex-end;
    margin-top: 16px;
    position: sticky;
    bottom: 0;
    z-index: 20;
    padding: 14px 0 4px;
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.18), rgba(255, 255, 255, 0.96));
    backdrop-filter: blur(8px);
  }

  .mt16 {
    margin-top: 16px;
  }

  .condition-help-popover {
    max-width: 680px;
    max-height: 520px;
    overflow-y: auto;
    font-size: 13px;
    line-height: 1.6;
    padding-right: 4px;
  }

  .condition-help-title {
    font-weight: 600;
    font-size: 14px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid var(--el-border-color-lighter);
  }

  .condition-help-subtitle {
    font-weight: 600;
    font-size: 13px;
    margin-top: 12px;
    margin-bottom: 6px;
  }

  .condition-help-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }

  .condition-help-table th,
  .condition-help-table td {
    padding: 4px 8px;
    border: 1px solid var(--el-border-color-lighter);
    text-align: left;
    vertical-align: top;
  }

  .condition-help-table th {
    background: var(--el-fill-color-light);
    font-weight: 500;
  }

  .condition-help-table code {
    background: var(--el-fill-color);
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 11px;
    white-space: nowrap;
  }

  .condition-help-fields td code {
    margin: 0 2px;
    display: inline-block;
  }

  .condition-help-fields td {
    line-height: 2;
  }

  .condition-help-note {
    margin-top: 10px;
    padding: 6px 8px;
    background: var(--el-color-warning-light-9);
    border-radius: 4px;
    font-size: 12px;
    color: var(--el-color-warning-dark-2);
    line-height: 1.5;
  }

  /* 日志拉取外部接口配置样式 */
  .env-groups-container {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }

  .env-group-card {
    border: 1px solid var(--el-border-color-light);
    border-radius: 8px;
    padding: 16px;
    background: var(--el-bg-color);
  }

  .env-group-header {
    display: flex;
    align-items: center;
    margin-bottom: 12px;
  }

  .env-group-actions {
    margin-left: auto;
  }

  .env-items-table {
    margin-bottom: 0;
  }

  .env-group-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-top: 12px;
    padding-top: 12px;
    border-top: 1px dashed var(--el-border-color-lighter);
  }

  .env-default-item {
    margin-bottom: 0;
  }

  .env-default-item :deep(.el-form-item__label) {
    font-weight: normal;
    color: var(--el-text-color-regular);
  }

  .ftp-config-grid {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
    width: 100%;
  }
  /* 场景 × 步骤 开关总表 */
  .scene-matrix-table {
    width: 100%;
  }

  .scene-matrix-step {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 600;
  }

  .scene-matrix-hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
    line-height: 1.4;
    margin-top: 2px;
  }

  /* 连接覆盖折叠区与解析预览 */
  .override-collapse {
    width: 100%;
    border: 1px dashed var(--el-border-color);
    border-radius: 8px;
    padding: 0 12px;
    box-sizing: border-box;
  }

  .override-collapse :deep(.el-collapse-item__header) {
    height: 40px;
  }

  .override-collapse__title {
    font-weight: 600;
    margin-right: 12px;
  }

  .override-collapse__hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }

  .connection-preview-table {
    width: 100%;
  }

  .connection-preview-cell {
    word-break: break-all;
    line-height: 1.4;
  }

  /* 卡片头部设置按钮（靠右） */
  .card-setting-btn {
    margin-left: auto;
  }

  /* 摘要卡片（设置入口卡片的内容概览） */
  .card-summary-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 12px;
    margin-bottom: 12px;
  }

  .card-summary-item {
    border: 1px dashed var(--el-border-color);
    border-radius: 8px;
    padding: 10px 12px;
    background: var(--el-fill-color-blank);
  }

  .card-summary-item__label {
    font-weight: 600;
    margin-bottom: 4px;
  }

  .card-summary-item__value {
    font-size: 13px;
    color: var(--el-text-color-secondary);
    line-height: 1.5;
  }

  /* 配置弹窗：内容区限宽滚动，避免撑出横向滚动 */
  .config-dialog {
    max-width: 96vw;
  }

  .config-dialog .el-dialog__body {
    max-height: 72vh;
    overflow-y: auto;
    padding-top: 10px;
  }

  .config-dialog__tip {
    margin-right: 12px;
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
</style>
