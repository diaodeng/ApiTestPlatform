<!--
  通知任务页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.notify.summaryCard') }}</span>
                <el-tag type="success" effect="plain">{{ $t('ticketSyncPanels.notify.pushConfigTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="summaryReportDialogVisible = true"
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
                    v-model="form.summaryReport.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.notify.sendModeSummary') }}{{ form.summaryReport.sendMode || $t('ticketSyncPanels.notify.notConfigured') }}{{ $t('ticketSyncPanels.notify.dataSourceSummary') }}
                  {{ form.summaryReport.dataSource || $t('ticketSyncPanels.notify.notConfigured') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.statWindow') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.notify.windowMinutesSummary', { window: form.summaryReport.windowMinutes || '-' }) }}{{ $t('ticketSyncPanels.notify.endDelaySummary', { delay: form.summaryReport.endDelayMinutes || 0 }) }}{{ $t('ticketSyncPanels.notify.includeClosed') }}：
                  {{ form.summaryReport.includeClosed ? $t('ticketSyncPanels.common.yes') : $t('ticketSyncPanels.common.no') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.aiInterpret') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.summaryReport.aiEnabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />；{{ form.summaryReport.aiProviderCode || $t('ticketSyncPanels.notify.noProvider') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 汇总统计通知设置弹窗：数据源/窗口/连接覆盖/AI解读/模板收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="summaryReportDialogVisible"
            :title="$t('ticketSyncPanels.notify.summaryDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.summaryReport" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.enableSummaryNotify')">
                    <el-switch
                      v-model="form.summaryReport.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.sendMode')">
                    <el-select v-model="form.summaryReport.sendMode" style="width: 100%">
                      <el-option
                        v-for="item in notifySendModes"
                        :key="`summary-mode-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.statDataSource')">
                    <el-select v-model="form.summaryReport.dataSource" style="width: 100%">
                      <el-option
                        v-for="item in summaryDataSourceOptions"
                        :key="`summary-source-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.pushChannel')">
                    <el-select
                      v-model="form.summaryReport.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      :placeholder="$t('ticketSyncPanels.notify.pushChannelPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in pushOptions"
                        :key="`summary-push-${item.pushId}`"
                        :label="item.label"
                        :value="item.pushId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.appChatIds')">
                    <el-select
                      v-model="form.summaryReport.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.notify.appChatIdsPlaceholder')"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.summaryReport.dataSource === 'local'" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.localTimeField')">
                    <el-select v-model="form.summaryReport.timeField" style="width: 100%">
                      <el-option
                        v-for="item in summaryTimeFieldOptions"
                        :key="`summary-time-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="connection">
                      <template #title>
                        <span class="override-collapse__title"
                          >{{ $t('ticketSyncPanels.notify.bitableOverrideTitle') }}</span
                        >
                        <span class="override-collapse__hint"
                          >{{ $t('ticketSyncPanels.notify.bitableOverrideHint') }}</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.bitableAppToken')">
                            <el-input
                              v-model="form.summaryReport.appToken"
                              :placeholder="$t('ticketSyncPanels.notify.bitableAppTokenPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.bitableTableId')">
                            <el-input
                              v-model="form.summaryReport.tableId"
                              :placeholder="$t('ticketSyncPanels.notify.bitableTableIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.viewId')">
                            <el-input
                              v-model="form.summaryReport.viewId"
                              :placeholder="$t('ticketSyncPanels.notify.viewIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.bitableTimeField')">
                            <el-input
                              v-model="form.summaryReport.bitableTimeField"
                              :placeholder="$t('ticketSyncPanels.notify.bitableTimeFieldPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item :label="$t('ticketSyncPanels.notify.statusField')">
                            <el-input
                              v-model="form.summaryReport.statusField"
                              :placeholder="$t('ticketSyncPanels.notify.statusFieldPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item :label="$t('ticketSyncPanels.notify.categoryField')">
                            <el-input
                              v-model="form.summaryReport.categoryField"
                              :placeholder="$t('ticketSyncPanels.notify.categoryFieldPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item :label="$t('ticketSyncPanels.notify.priorityField')">
                            <el-input
                              v-model="form.summaryReport.priorityField"
                              :placeholder="$t('ticketSyncPanels.notify.priorityFieldPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                            <el-input-number
                              v-model="form.summaryReport.pageSize"
                              :min="1"
                              :max="500"
                              style="width: 100%"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :span="24">
                          <el-form-item :label="$t('ticketSyncPanels.notify.filterJson')">
                            <el-input
                              v-model="form.summaryReport.filterFormula"
                              type="textarea"
                              :rows="3"
                              :placeholder="$t('ticketSyncPanels.notify.filterJsonPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')">
                            <el-input
                              v-model="form.summaryReport.appId"
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')">
                            <el-input
                              v-model="form.summaryReport.appSecret"
                              show-password
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.windowMinutes')">
                    <el-input-number
                      v-model="form.summaryReport.windowMinutes"
                      :min="1"
                      :max="10080"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.endDelayMinutes')">
                    <el-input-number
                      v-model="form.summaryReport.endDelayMinutes"
                      :min="0"
                      :max="1440"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.includeClosed')">
                    <el-switch
                      v-model="form.summaryReport.includeClosed"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.enableAiInterpret')">
                    <el-switch
                      v-model="form.summaryReport.aiEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.aiProviderCode')">
                    <el-select
                      v-model="form.summaryReport.aiProviderCode"
                      :placeholder="$t('ticketSyncPanels.notify.aiProviderPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('summaryReport', $event)"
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
                  <el-form-item :label="$t('ticketSyncPanels.notify.aiModel')">
                    <el-select
                      v-model="form.summaryReport.aiModelName"
                      :placeholder="$t('ticketSyncPanels.notify.aiModelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.summaryReport.aiProviderCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.summaryReport.aiProviderCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.aiPromptCode')">
                    <el-input
                      v-model="form.summaryReport.aiPromptCode"
                      :placeholder="$t('ticketSyncPanels.notify.aiPromptPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.fixedStartTime')">
                    <el-input
                      v-model="form.summaryReport.startTime"
                      :placeholder="$t('ticketSyncPanels.operations.timePlaceholderStart')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.fixedEndTime')">
                    <el-input
                      v-model="form.summaryReport.endTime"
                      :placeholder="$t('ticketSyncPanels.operations.timePlaceholderEnd')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.summaryTemplate')">
                    <el-input
                      v-model="form.summaryReport.messageTemplate"
                      type="textarea"
                      :rows="6"
                      :placeholder="$t('ticketSyncPanels.notify.summaryTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="summaryReportDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.notify.personUrgeCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.notify.personUrgeTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="personReminderDialogVisible = true"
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
                    v-model="form.personReminder.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.notify.sendModeSummary') }}{{ form.personReminder.sendMode || $t('ticketSyncPanels.notify.notConfigured') }}{{ $t('ticketSyncPanels.notify.dataSourceSummary') }}
                  {{ form.personReminder.dataSource || $t('ticketSyncPanels.notify.notConfigured') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.urgeCriteria') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.notify.thresholdSummary', { threshold: form.personReminder.thresholdMinutes || '-' }) }}{{ $t('ticketSyncPanels.notify.circleModeSummary') }}{{ form.personReminder.circleMode === 'rule' ? $t('ticketSyncPanels.notify.circleByRule') : $t('ticketSyncPanels.notify.circleByPersonField') }}{{ $t('ticketSyncPanels.notify.maxRowsSummary', { maxRows: form.personReminder.maxRowsPerPerson || '-' }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.circleRules') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.notify.urgeRuleCount', { count: (form.personReminder.receiverRules || []).length }) }}{{ $t('ticketSyncPanels.notify.fixedReceiverCount', { count: (form.personReminder.receivers || []).length }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 按人催办设置弹窗：数据源/阈值/圈人规则/模板收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="personReminderDialogVisible"
            :title="$t('ticketSyncPanels.notify.personUrgeDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.personReminder" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.enablePersonUrge')">
                    <el-switch
                      v-model="form.personReminder.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.sendMode')">
                    <el-select v-model="form.personReminder.sendMode" style="width: 100%">
                      <el-option
                        v-for="item in notifySendModes"
                        :key="`person-mode-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.statDataSource')">
                    <el-select v-model="form.personReminder.dataSource" style="width: 100%">
                      <el-option
                        v-for="item in personDataSourceOptions"
                        :key="`person-source-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.urgePushChannel')">
                    <el-select
                      v-model="form.personReminder.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      :placeholder="$t('ticketSyncPanels.notify.pushConfigPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in pushOptions"
                        :key="`person-${item.pushId}`"
                        :label="item.label"
                        :value="item.pushId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="connection">
                      <template #title>
                        <span class="override-collapse__title">{{ $t('ticketSyncPanels.notify.credentialOverrideTitleLong') }}</span>
                        <span class="override-collapse__hint"
                          >{{ $t('ticketSyncPanels.notify.bitableOverrideHint') }}</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')">
                            <el-input
                              v-model="form.personReminder.appId"
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')">
                            <el-input
                              v-model="form.personReminder.appSecret"
                              show-password
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.bitableAppToken')">
                            <el-input
                              v-model="form.personReminder.appToken"
                              :placeholder="$t('ticketSyncPanels.notify.bitableAppTokenPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.bitableTableId')">
                            <el-input
                              v-model="form.personReminder.tableId"
                              :placeholder="$t('ticketSyncPanels.notify.bitableTableIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.notify.viewId')">
                            <el-input
                              v-model="form.personReminder.viewId"
                              :placeholder="$t('ticketSyncPanels.notify.viewIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                            <el-input-number
                              v-model="form.personReminder.pageSize"
                              :min="1"
                              :max="500"
                              style="width: 100%"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.personReminder.dataSource === 'bitable'" :span="24">
                          <el-form-item :label="$t('ticketSyncPanels.notify.filterJson')">
                            <el-input
                              v-model="form.personReminder.filterFormula"
                              type="textarea"
                              :rows="3"
                              :placeholder="$t('ticketSyncPanels.notify.filterJsonPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.thresholdMinutes')">
                    <el-input-number
                      v-model="form.personReminder.thresholdMinutes"
                      :min="1"
                      :max="10080"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.receiverCircle')">
                    <el-radio-group v-model="form.personReminder.circleMode">
                      <el-radio value="person">{{ $t('ticketSyncPanels.notify.circleByPersonField') }}</el-radio>
                      <el-radio value="rule">{{ $t('ticketSyncPanels.notify.circleByRule') }}</el-radio>
                    </el-radio-group>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.fixedReceivers')">
                    <el-input
                      v-model="personReceiversText"
                      :placeholder="$t('ticketSyncPanels.notify.fixedReceiversPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.circleMode === 'rule'" :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.urgeCircleRules')">
                    <div class="mention-rule-block">
                      <div class="mention-rule-block__desc">
                        {{ $t('ticketSyncPanels.notify.urgeRuleDesc') }}
                      </div>
                      <MentionRuleEditor
                        v-model="form.personReminder.receiverRules"
                        :targets-title="$t('ticketSyncPanels.notify.urgeTargetsTitle')"
                        :fallbacks-title="$t('ticketSyncPanels.notify.urgeFallbacksTitle')"
                        :empty-text="$t('ticketSyncPanels.notify.urgeEmptyText')"
                        :field-options="mentionFieldOptions"
                      />
                    </div>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.dataSource === 'bitable'" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.personFieldName')">
                    <el-input
                      v-model="form.personReminder.personField"
                      :placeholder="$t('ticketSyncPanels.notify.personFieldNamePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.dataSource === 'bitable'" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.timeFieldName')">
                    <el-input
                      v-model="form.personReminder.timeField"
                      :placeholder="$t('ticketSyncPanels.notify.timeFieldNamePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.localTimeField')">
                    <el-select v-model="form.personReminder.timeField" style="width: 100%">
                      <el-option
                        v-for="item in personLocalTimeFieldOptions"
                        :key="`person-local-time-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.maxRowsPerPerson')">
                    <el-input-number
                      v-model="form.personReminder.maxRowsPerPerson"
                      :min="1"
                      :max="200"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.rowsTemplate')">
                    <el-input
                      v-model="form.personReminder.rowsMarkdownTemplate"
                      type="textarea"
                      :rows="5"
                      :placeholder="$t('ticketSyncPanels.notify.rowsTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.urgeMessageTemplate')">
                    <el-input
                      v-model="form.personReminder.messageTemplate"
                      type="textarea"
                      :rows="6"
                      :placeholder="$t('ticketSyncPanels.notify.urgeMessageTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="personReminderDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.notify.versionCheckCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.notify.unregisteredRemindTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="versionCheckDialogVisible = true"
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
                    v-model="form.versionRegistrationCheck.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.notify.sendModeSummary') }}{{ form.versionRegistrationCheck.sendMode || $t('ticketSyncPanels.notify.notConfigured') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.sheetConfig') }}</div>
                <div class="card-summary-item__value">
                  {{ form.versionRegistrationCheck.spaceUrl ? $t('ticketSyncPanels.notify.sheetLinkConfigured') : $t('ticketSyncPanels.notify.sheetLinkNotConfigured') }}；tableId
                  {{ form.versionRegistrationCheck.tableId ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.notify.notConfigured') }}{{ $t('ticketSyncPanels.notify.crFieldSummary') }}
                  {{ form.versionRegistrationCheck.crField || $t('ticketSyncPanels.notify.notConfigured') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.notify.versionCriteria') }}</div>
                <div class="card-summary-item__value">
                  {{ form.versionRegistrationCheck.versionField ? $t('ticketSyncPanels.notify.versionFieldSummary', { field: form.versionRegistrationCheck.versionField }) : $t('ticketSyncPanels.notify.onlyRegistrationCompare') }}{{ $t('ticketSyncPanels.notify.compareRange') }}
                  {{ form.versionRegistrationCheck.minVersion || $t('ticketSyncPanels.notify.unlimited') }} ~ {{ form.versionRegistrationCheck.maxVersion || $t('ticketSyncPanels.notify.unlimited') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 版本登记对账设置弹窗：表格/字段/版本范围/模板/连接覆盖收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="versionCheckDialogVisible"
            :title="$t('ticketSyncPanels.notify.versionCheckDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.versionRegistrationCheck" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.enableVersionCheck')">
                    <el-switch
                      v-model="form.versionRegistrationCheck.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.sendMode')">
                    <el-select v-model="form.versionRegistrationCheck.sendMode" style="width: 100%">
                      <el-option
                        v-for="item in notifySendModes"
                        :key="`version-check-mode-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="['push_config', 'hybrid'].includes(form.versionRegistrationCheck.sendMode)" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.pushChannel')">
                    <el-select
                      v-model="form.versionRegistrationCheck.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      :placeholder="$t('ticketSyncPanels.notify.pushChannelPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in pushOptions"
                        :key="`version-check-push-${item.pushId}`"
                        :label="item.label"
                        :value="item.pushId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.fixedReceivers')">
                    <el-input
                      v-model="versionCheckReceiversText"
                      :placeholder="$t('ticketSyncPanels.notify.versionCheckReceiversPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.sheetLink')">
                    <el-input
                      v-model="form.versionRegistrationCheck.spaceUrl"
                      :placeholder="$t('ticketSyncPanels.notify.sheetLinkPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.sheetTableId')">
                    <el-input
                      v-model="form.versionRegistrationCheck.tableId"
                      :placeholder="$t('ticketSyncPanels.notify.sheetTableIdPlaceholder')"
                    />
                    <HelpTip :width="460">
                      <p>{{ $t('ticketSyncPanels.notify.sheetTableIdTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.notify.sheetTableIdTip2') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.crFieldName')">
                    <el-input
                      v-model="form.versionRegistrationCheck.crField"
                      :placeholder="$t('ticketSyncPanels.notify.crFieldNamePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.versionFieldName')">
                    <el-input
                      v-model="form.versionRegistrationCheck.versionField"
                      :placeholder="$t('ticketSyncPanels.notify.versionFieldNamePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.minVersion')">
                    <el-input
                      v-model="form.versionRegistrationCheck.minVersion"
                      :placeholder="$t('ticketSyncPanels.notify.minVersionPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.maxVersion')">
                    <el-input
                      v-model="form.versionRegistrationCheck.maxVersion"
                      :placeholder="$t('ticketSyncPanels.notify.maxVersionPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                    <el-input-number
                      v-model="form.versionRegistrationCheck.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.compareVersionList')">
                    <el-input
                      v-model="versionCheckVersionKeysText"
                      :placeholder="$t('ticketSyncPanels.notify.compareVersionListPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.excludedStatuses')">
                    <el-select
                      v-model="form.versionRegistrationCheck.excludedStatuses"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      clearable
                      :placeholder="$t('ticketSyncPanels.notify.excludedStatusesPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in workflowStatusOptions"
                        :key="`version-check-status-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.maxRowsInMessage')">
                    <el-input-number
                      v-model="form.versionRegistrationCheck.maxRowsInMessage"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="version-check-override">
                      <template #title>
                        <span class="override-collapse__title">{{ $t('ticketSyncPanels.notify.credentialOverrideTitle') }}</span>
                        <span class="override-collapse__hint"
                          >{{ $t('ticketSyncPanels.notify.inheritPublicConfigHint') }}</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')">
                            <el-input
                              v-model="form.versionRegistrationCheck.appId"
                              :placeholder="$t('ticketSyncPanels.notify.inheritPublicPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')">
                            <el-input
                              v-model="form.versionRegistrationCheck.appSecret"
                              type="password"
                              show-password
                              :placeholder="$t('ticketSyncPanels.notify.inheritPublicPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.rowTemplate')">
                    <el-input
                      v-model="form.versionRegistrationCheck.rowTemplate"
                      type="textarea"
                      :rows="3"
                      :placeholder="$t('ticketSyncPanels.notify.rowTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.mismatchRowTemplate')">
                    <el-input
                      v-model="form.versionRegistrationCheck.mismatchRowTemplate"
                      type="textarea"
                      :rows="3"
                      :placeholder="$t('ticketSyncPanels.notify.mismatchRowTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.messageTemplate')">
                    <el-input
                      v-model="form.versionRegistrationCheck.messageTemplate"
                      type="textarea"
                      :rows="6"
                      :placeholder="$t('ticketSyncPanels.notify.messageTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="versionCheckDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.notify.groupMemberSyncCard') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.notify.groupMemberSyncTag') }}</el-tag>
              </div>
            </template>
            <el-form label-width="110px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncPanels.notify.enableScheduledSync')">
                    <el-switch
                      v-model="form.groupMemberSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <HelpTip :width="440">
                      <p>{{ $t('ticketSyncPanels.notify.groupSyncTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.notify.groupSyncTip2') }}</p>
                      <p>{{ $t('ticketSyncPanels.notify.groupSyncTip3') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="16">
                  <el-form-item :label="$t('ticketSyncPanels.notify.syncChatList')">
                    <el-select
                      v-model="form.groupMemberSync.chatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.notify.syncChatListPlaceholder')"
                      style="width: 100%"
                    />
                    <HelpTip :width="440">
                      <p>{{ $t('ticketSyncPanels.notify.syncChatListTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.notify.syncChatListTip2') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.standaloneCredential')">
                    <el-col :span="11">
                      <el-input
                        v-model="form.groupMemberSync.appId"
                        :placeholder="$t('ticketSyncPanels.notify.appIdPlaceholder')"
                      />
                    </el-col>
                    <el-col :span="12" :offset="1">
                      <el-input
                        v-model="form.groupMemberSync.appSecret"
                        type="password"
                        show-password
                        autocomplete="new-password"
                        :placeholder="$t('ticketSyncPanels.notify.appSecretPlaceholder')"
                      />
                    </el-col>
                    <HelpTip :width="440">
                      <p>{{ $t('ticketSyncPanels.notify.standaloneCredentialTip1') }}</p>
                      <p>{{ $t('ticketSyncPanels.notify.standaloneCredentialTip2') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.notify.cacheStatus')">
                    <div class="member-sync-status">
                      <template v-if="memberSyncStatus.chats.length">
                        <el-tag
                          v-for="chat in memberSyncStatus.chats"
                          :key="chat.chatId"
                          class="member-sync-tag"
                          type="info"
                          effect="plain"
                        >
                          {{ chat.chatId }}：{{ $t('ticketSyncPanels.notify.memberCount', { count: chat.memberCount }) }} / {{ chat.lastSyncTime || $t('ticketSyncPanels.notify.notSynced') }}
                        </el-tag>
                      </template>
                      <span v-else class="mapping-desc">{{ $t('ticketSyncPanels.notify.noCacheYet') }}</span>
                      <span v-if="memberSyncStatus.totalMembers" class="mapping-desc">
                        {{ $t('ticketSyncPanels.notify.totalMembers', { count: memberSyncStatus.totalMembers }) }}
                      </span>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label-width="110px">
                    <el-button :loading="memberSyncRefreshing" @click="handleRefreshGroupMembers">
                      {{ $t('ticketSyncPanels.notify.refreshNow') }}
                    </el-button>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>
</template>

<script setup name="TicketSyncNotifyTasks">
  import { inject, ref } from 'vue';
import MentionRuleEditor from '../components/MentionRuleEditor.vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：本页签弹窗可见性状态 ===
  // 弹窗 destroy-on-close 惰性渲染，表单值仍存在共享 form 对象中，弹窗开关不丢值
  const summaryReportDialogVisible = ref(false); // 工单汇总统计通知
  const personReminderDialogVisible = ref(false); // 按人催办通知
  const versionCheckDialogVisible = ref(false); // 工单版本登记对账
  const groupMemberSyncDialogVisible = ref(false); // 群成员同步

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
