<!--
  入库流程页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.scope.cardTitle') }}</span>
                <el-tag type="warning" effect="plain"
                  >{{ $t('ticketSyncInbound.inbound.scope.cardTag') }}</el-tag
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="scopeDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.automationScope.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.scope.statsDefaultLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.scope.summaryCounts', {
                    moduleIds: (form.automationScope.moduleIds || []).length,
                    moduleCodes: (form.automationScope.moduleCodes || []).length,
                    nameIncludes: (form.automationScope.moduleNameIncludes || []).length,
                  }) }}<el-switch
                    v-model="form.automationScope.applyToStatisticsDefault"
                    :disabled="!form.automationScope.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.yes')"
                    :inactive-text="$t('ticketSyncInbound.common.no')"
                    size="small"
                  />
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⓪ 关注范围设置弹窗：条件配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="scopeDialogVisible"
            :title="$t('ticketSyncInbound.inbound.scope.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.automationScope" label-width="180px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.enabledLabel')">
                    <el-switch
                      v-model="form.automationScope.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="8">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.statsDefaultLabel')">
                    <el-switch
                      v-model="form.automationScope.applyToStatisticsDefault"
                      :disabled="!form.automationScope.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.yes')"
                      :inactive-text="$t('ticketSyncInbound.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.moduleIdsLabel')">
                    <el-select
                      v-model="form.automationScope.moduleIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncInbound.inbound.scope.moduleIdsPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.moduleCodesLabel')">
                    <el-select
                      v-model="form.automationScope.moduleCodes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncInbound.inbound.scope.moduleCodesPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.nameKeywordsLabel')">
                    <el-select
                      v-model="form.automationScope.moduleNameIncludes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncInbound.inbound.scope.nameKeywordsPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.scope.orderLabel')">
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.scope.orderDesc') }}
                      <HelpTip :width="480">
                        <p>{{ $t('ticketSyncInbound.inbound.scope.help1') }}</p>
                        <p>{{ $t('ticketSyncInbound.inbound.scope.help2') }}</p>
                        <p>{{ $t('ticketSyncInbound.inbound.scope.help3') }}</p>
                      </HelpTip>
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="scopeDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
            <div class="sync-card-header">
              <span>{{ $t('ticketSyncInbound.inbound.matrix.cardTitle') }}</span>
              <el-tag type="danger" effect="plain"
                >{{ $t('ticketSyncInbound.inbound.matrix.cardTag') }}</el-tag
              >
              <HelpTip :width="480">
                <p>{{ $t('ticketSyncInbound.inbound.matrix.help1') }}</p>
                <p>
                  {{ $t('ticketSyncInbound.inbound.matrix.help2') }}
                </p>
                <p>{{ $t('ticketSyncInbound.inbound.matrix.help3') }}</p>
              </HelpTip>
            </div>
          </template>
          <el-table :data="sceneMatrixRows" border size="small" class="scene-matrix-table mt8">
              <el-table-column :label="$t('ticketSyncInbound.inbound.matrix.colStep')" min-width="240">
                <template #default="{ row }">
                  <div class="scene-matrix-step">
                    <span>{{ row.label }}</span>
                    <el-switch
                      v-if="row.master"
                      v-model="form[row.section][row.master]"
                      size="small"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.inbound.matrix.masterOn')"
                      :inactive-text="$t('ticketSyncInbound.inbound.matrix.masterOff')"
                    />
                  </div>
                  <div class="scene-matrix-hint">{{ row.hint }}</div>
                </template>
              </el-table-column>
              <el-table-column
                v-for="(scene, sceneIndex) in sceneMatrixScenes"
                :key="`scene-col-${scene}`"
                :label="scene"
                align="center"
                width="130"
              >
                <template #default="{ row }">
                  <el-switch
                    v-model="form[row.section][row.fields[sceneIndex]]"
                    :disabled="Boolean(row.master) && !form[row.section][row.master]"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </template>
              </el-table-column>
            </el-table>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.fieldMapping.cardTitle') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncInbound.inbound.fieldMapping.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="mappingDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.fieldMapping.summaryRegexLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.fieldMapping.summaryRegexValue') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.fieldMapping.summaryMappingLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.fieldMapping.summaryMappingValue', { n: mappingSections.length }) }}
                </div>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.assignment.cardTitle') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.inbound.assignment.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="assignmentDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.ticketAssignments.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.assignment.rulesLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.assignment.summaryRulesValue', { n: form.ticketAssignments.rules.length }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ①.5 人员映射设置弹窗：规则表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="assignmentDialogVisible"
            :title="$t('ticketSyncInbound.inbound.assignment.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
            @opened="initAssignmentRulesSortable"
            @closed="destroyAssignmentRulesSortable"
          >
            <el-form :model="form.ticketAssignments" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.assignment.enabledLabel')">
                    <el-switch
                      v-model="form.ticketAssignments.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncInbound.inbound.assignment.enabledDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.ticketAssignments.enabled" :span="24">
                  <el-form-item v-for="role in ['currentAssignee', 'firstLine', 'internalOwner']" :key="role">
                    <template #label>
                      {{ $t('ticketSyncPanels.source.policy_' + role) }}
                      <HelpTip :width="400"><p>{{ $t('ticketSyncPanels.source.rolePolicyHelp') }}</p></HelpTip>
                    </template>
                    <el-select v-model="form.ticketAssignments.rolePolicies[role]">
                      <el-option
                        v-for="mode in ['fill_empty', 'create_only', 'rule_changed', 'always', 'disabled']"
                        :key="mode" :label="$t('ticketSyncPanels.source.policy_' + mode)" :value="mode"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.assignment.notifyLabel')">
                    <el-switch
                      v-model="form.ticketAssignments.notifyOnAssign"
                      :disabled="!form.ticketAssignments.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncInbound.inbound.assignment.notifyDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.assignment.createThreadLabel')">
                    <el-switch
                      v-model="form.ticketAssignments.createThreadIfMissing"
                      :disabled="!form.ticketAssignments.notifyOnAssign"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncInbound.inbound.assignment.createThreadDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.assignment.notifyGroupsLabel')">
                    <el-select
                      v-model="form.ticketAssignments.notificationChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      clearable
                      style="width: 100%"
                      :placeholder="$t('ticketSyncInbound.inbound.assignment.notifyGroupsPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item prop="template">
                    <template #label>
                      {{ $t('ticketSyncInbound.inbound.assignment.templateLabel') }}
                      <PromptButton placement="top" width="700" :button-text="$t('ticketSyncInbound.common.availableVars')">
                        <div class="condition-help-popover">
                          <div class="condition-help-title">{{ $t('ticketSyncInbound.inbound.assignment.varsTitle') }}</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thVar') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thMeaning') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thExampleDesc') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td><code>{ticketNo}</code> / <code>{title}</code> / <code>{ruleName}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varTicketNoMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varTicketNoExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>{mentions}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varMentionsMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varMentionsExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>{currentAssigneeMention}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varCurrentAssigneeMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varRoleMentionExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>{firstLineMention}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varFirstLineMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varRoleMentionExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>{internalOwnerMention}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varInternalOwnerMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varRoleMentionExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>{feishuRecordUrl}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varFeishuRecordUrlMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.assignment.varFeishuRecordUrlExample') }}</td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-note">
                            {{ $t('ticketSyncInbound.inbound.assignment.templateNote') }}
                          </div>
                        </div>
                      </PromptButton>
                    </template>
                    <el-input
                      v-model="form.ticketAssignments.template"
                      type="textarea"
                      :rows="2"
                      :placeholder="$t('ticketSyncInbound.inbound.assignment.templatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.assignment.rulesLabel')">
                    <!-- 规则按数组顺序从上到下首条命中即生效：行首拖拽把手支持拖动排序，便于在中间插入规则 -->
                    <el-table
                      ref="assignmentRulesTableRef"
                      :data="form.ticketAssignments.rules"
                      border
                      size="small"
                      :row-key="getAssignmentRuleKey"
                    >
                      <el-table-column :label="$t('ticketSyncInbound.common.dragSort')" width="44" align="center" class-name="drag-sort-column">
                        <template #default>
                          <el-icon class="rule-drag-handle" :title="$t('ticketSyncInbound.common.dragSortTip')"><Rank /></el-icon>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.common.ruleName')" width="120">
                        <template #default="scope">
                          <el-input v-model="scope.row.name" :placeholder="$t('ticketSyncInbound.common.optional')" />
                        </template>
                      </el-table-column>
                      <el-table-column min-width="220">
                        <template #header>
                          <span>{{ $t('ticketSyncInbound.inbound.assignment.colCondition') }}</span>
                          <el-tooltip placement="top" :persistent="false">
                            <template #content>
                              <div class="condition-help-tip">
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.condHelp1') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.condHelp2') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.condHelp3') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.condHelp4') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.condHelp5') }}</p>
                              </div>
                            </template>
                            <el-icon class="condition-help-icon"><QuestionFilled /></el-icon>
                          </el-tooltip>
                        </template>
                        <template #default="scope">
                          <el-input
                            v-model="scope.row.condition"
                            :placeholder="$t('ticketSyncInbound.inbound.assignment.conditionPlaceholder')"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column width="160">
                        <template #header>
                          <span>{{ $t('ticketSyncInbound.inbound.assignment.colStatusSlot') }}</span>
                          <el-tooltip placement="top" :persistent="false">
                            <template #content>
                              <div class="condition-help-tip">
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.statusHelp1') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.statusHelp2') }}</p>
                                <p>{{ $t('ticketSyncInbound.inbound.assignment.statusHelp3') }}</p>
                              </div>
                            </template>
                            <el-icon class="condition-help-icon"><QuestionFilled /></el-icon>
                          </el-tooltip>
                        </template>
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.status"
                            :placeholder="$t('ticketSyncInbound.inbound.assignment.statusPlaceholder')"
                            clearable
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                          >
                            <el-option
                              v-for="item in ticketStatusOptions"
                              :key="item.value"
                              :value="item.value"
                              :label="`${item.label} (${item.value})`"
                            />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column
                        v-for="role in assignmentRoleSlots"
                        :key="`assignment-role-${role.key}`"
                        :label="role.label"
                        min-width="200"
                      >
                        <template #default="scope">
                          <div class="assignment-person-slot">
                            <el-radio-group
                              v-model="scope.row[role.key].mode"
                              size="small"
                              @change="handleAssignmentPersonModeChange(scope.row[role.key])"
                            >
                              <el-radio-button value="user">{{ $t('ticketSyncInbound.inbound.assignment.modeUser') }}</el-radio-button>
                              <el-radio-button value="email">{{ $t('ticketSyncInbound.inbound.assignment.modeEmail') }}</el-radio-button>
                              <el-radio-button value="pool">{{ $t('ticketSyncInbound.inbound.assignment.modePool') }}</el-radio-button>
                            </el-radio-group>
                            <UserSelect
                              v-if="scope.row[role.key].mode === 'user'"
                              v-model="scope.row[role.key].userId"
                              style="width: 100%; margin-top: 4px"
                              :placeholder="$t('ticketSyncInbound.inbound.assignment.userPlaceholder')"
                            />
                            <el-input
                              v-else-if="scope.row[role.key].mode === 'email'"
                              v-model="scope.row[role.key].email"
                              :placeholder="$t('ticketSyncInbound.inbound.assignment.emailPlaceholder')"
                              style="margin-top: 4px"
                            />
                            <!-- 人员池（负载均衡）：多选成员 + 阈值/cap/兜底人紧凑配置 -->
                            <div v-else class="assignment-pool-slot">
                              <UserSelect
                                v-model="scope.row[role.key].poolMembers"
                                multiple
                                style="width: 100%; margin-top: 4px"
                                :placeholder="$t('ticketSyncInbound.inbound.assignment.poolMembersPlaceholder')"
                              />
                              <div class="assignment-pool-row">
                                <el-input-number
                                  v-model="scope.row[role.key].lowThreshold"
                                  :min="0"
                                  :max="999"
                                  size="small"
                                  controls-position="right"
                                  style="width: 90px"
                                />
                                <span class="assignment-pool-label">{{ $t('ticketSyncInbound.inbound.assignment.lowThreshold') }}</span>
                                <el-input-number
                                  v-model="scope.row[role.key].highThreshold"
                                  :min="0"
                                  :max="999"
                                  size="small"
                                  controls-position="right"
                                  style="width: 90px"
                                />
                                <span class="assignment-pool-label">{{ $t('ticketSyncInbound.inbound.assignment.highThreshold') }}</span>
                                <el-input-number
                                  v-model="scope.row[role.key].cap"
                                  :min="0"
                                  :max="999"
                                  size="small"
                                  controls-position="right"
                                  style="width: 90px"
                                />
                                <span class="assignment-pool-label">{{ $t('ticketSyncInbound.inbound.assignment.cap') }}</span>
                                <el-checkbox
                                  v-model="scope.row[role.key].sharedSelection"
                                  size="small"
                                >
                                  {{ $t('ticketSyncInbound.inbound.assignment.sharedSelection') }}
                                </el-checkbox>
                                <HelpTip :width="480">
                                  <p>{{ $t('ticketSyncInbound.inbound.assignment.poolHint') }}</p>
                                  <p>{{ $t('ticketSyncInbound.inbound.assignment.sharedSelectionHelp') }}</p>
                                </HelpTip>
                              </div>
                              <div class="assignment-pool-row">
                                <el-input
                                  v-model="scope.row[role.key].nonTerminalStatusesText"
                                  size="small"
                                  :placeholder="$t('ticketSyncInbound.inbound.assignment.nonTerminalPlaceholder')"
                                />
                              </div>
                              <div class="assignment-pool-row">
                                <span class="assignment-pool-label">{{ $t('ticketSyncInbound.inbound.assignment.fallbackLabel') }}</span>
                                <el-radio-group
                                  v-model="scope.row[role.key].fallback.mode"
                                  size="small"
                                >
                                  <el-radio-button value="user">{{ $t('ticketSyncInbound.inbound.assignment.modeUser') }}</el-radio-button>
                                  <el-radio-button value="email">{{ $t('ticketSyncInbound.inbound.assignment.modeEmail') }}</el-radio-button>
                                </el-radio-group>
                                <UserSelect
                                  v-if="scope.row[role.key].fallback.mode === 'user'"
                                  v-model="scope.row[role.key].fallback.userId"
                                  size="small"
                                  style="width: 140px"
                                  :placeholder="$t('ticketSyncInbound.inbound.assignment.fallbackUserPlaceholder')"
                                />
                                <el-input
                                  v-else
                                  v-model="scope.row[role.key].fallback.email"
                                  size="small"
                                  style="width: 170px"
                                  :placeholder="$t('ticketSyncInbound.inbound.assignment.fallbackEmailPlaceholder')"
                                />
                              </div>
                            </div>
                          </div>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.common.actions')" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            icon="Delete"
                            @click="removeTicketAssignmentRule(scope.$index)"
                          />
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="mt8">
                      <el-button type="primary" link icon="Plus" @click="addTicketAssignmentRule"
                        >{{ $t('ticketSyncInbound.common.addRule') }}</el-button
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="assignmentDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.fieldRules.cardTitle') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.inbound.fieldRules.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="openFieldRuleDialog"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.ticketFieldRules.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.fieldRules.rulesLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.fieldRules.summaryRulesValue', { n: form.ticketFieldRules.rules.length }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ①.6 字段归属规则设置弹窗：规则表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="fieldRuleDialogVisible"
            :title="$t('ticketSyncInbound.inbound.fieldRules.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.ticketFieldRules" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.fieldRules.enabledLabel')">
                    <el-switch
                      v-model="form.ticketFieldRules.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncInbound.inbound.fieldRules.enabledDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.fieldRules.rulesLabel')">
                    <el-table :data="form.ticketFieldRules.rules" border size="small">
                      <el-table-column :label="$t('ticketSyncInbound.common.ruleName')" width="120">
                        <template #default="scope">
                          <el-input v-model="scope.row.name" :placeholder="$t('ticketSyncInbound.common.optional')" />
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.inbound.assignment.colCondition')" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-model="scope.row.condition"
                            :placeholder="$t('ticketSyncInbound.inbound.fieldRules.conditionPlaceholder')"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.inbound.fieldRules.colProject')" width="180">
                        <template #default="scope">
                          <!-- 项目字典量较大，用虚拟滚动 select-v2（支持 filterable+allow-create），避免每行挂载全量 option -->
                          <el-select-v2
                            v-model="scope.row.projectId"
                            :options="fieldRuleProjectOptions"
                            filterable
                            allow-create
                            default-first-option
                            clearable
                            :placeholder="$t('ticketSyncInbound.common.noWrite')"
                            style="width: 100%"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.inbound.fieldRules.colModule')" width="180">
                        <template #default="scope">
                          <!-- 模块字典数百条，用虚拟滚动 select-v2，避免每行挂载全量 option -->
                          <el-select-v2
                            v-model="scope.row.moduleId"
                            :options="fieldRuleModuleOptions"
                            filterable
                            allow-create
                            default-first-option
                            clearable
                            :placeholder="$t('ticketSyncInbound.common.noWrite')"
                            style="width: 100%"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.inbound.fieldRules.colStore')" min-width="160">
                        <template #default="scope">
                          <el-input v-model="scope.row.ticketStore" :placeholder="$t('ticketSyncInbound.inbound.fieldRules.storePlaceholder')" />
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncInbound.common.actions')" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            icon="Delete"
                            @click="removeTicketFieldRule(scope.$index)"
                          />
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="mt8">
                      <el-button type="primary" link icon="Plus" @click="addTicketFieldRule"
                        >{{ $t('ticketSyncInbound.common.addRule') }}</el-button
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="fieldRuleDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.fieldModel.cardTitle') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.inbound.fieldModel.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="fieldModelDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.fieldModel.summaryFieldsLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.fieldModel.summaryFieldsValue', { n: form.externalFieldModel.fields.length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.fieldModel.summaryRequiredLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.fieldModel.summaryRequiredValue') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ② 外部工单字段模型设置弹窗：字段表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="fieldModelDialogVisible"
            :title="$t('ticketSyncInbound.inbound.fieldModel.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.externalFieldModel" label-width="150px">
              <el-form-item :label="$t('ticketSyncInbound.inbound.fieldModel.descLabel')">
                <div class="mapping-desc">
                  {{ $t('ticketSyncInbound.inbound.fieldModel.descText') }}
                </div>
              </el-form-item>
              <el-form-item :label="$t('ticketSyncInbound.inbound.fieldModel.fieldsLabel')">
                <el-table :data="form.externalFieldModel.fields" border size="small">
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colFieldName')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.fieldName" :placeholder="$t('ticketSyncInbound.inbound.fieldModel.fieldNamePlaceholder')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colDisplayName')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncInbound.inbound.fieldModel.displayNamePlaceholder')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colCategory')" min-width="120">
                    <template #default="scope">
                      <el-input v-model="scope.row.category" placeholder="basic/person/mapping" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colDefaultRequired')" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.required" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colSnowRequired')" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.snowRequired" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colSgRequired')" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.sgRequired" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.inbound.fieldModel.colDescription')" min-width="200">
                    <template #default="scope">
                      <el-input v-model="scope.row.description" :placeholder="$t('ticketSyncInbound.inbound.fieldModel.descriptionPlaceholder')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncInbound.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeExternalFieldModel(scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
                <div class="mt8">
                  <el-button type="primary" link icon="Plus" @click="addExternalFieldModel"
                    >{{ $t('ticketSyncInbound.inbound.fieldModel.addField') }}</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="fieldModelDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.aiExtract.cardTitle') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.common.sceneSwitchTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="aiSyncExtractDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummaryTimeout', {
                    provider: form.aiSyncExtract.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.aiSyncExtract.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                    timeout: form.aiSyncExtract.timeoutSec || 90,
                  }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.aiExtract.summaryFieldsLabel') }}</div>
                <div class="card-summary-item__value">
                  {{
                    (form.aiSyncExtract.extractFields || [])
                      .map((key) => aiSyncExtractFieldLabels[key] || key)
                      .join($t('ticketSyncInbound.inbound.aiExtract.fieldsSeparator')) || $t('ticketSyncInbound.inbound.aiExtract.noFieldsSelected')
                  }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ③ AI 提取设置弹窗：Provider/模型/提示词/提取字段收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="aiSyncExtractDialogVisible"
            :title="$t('ticketSyncInbound.inbound.aiExtract.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.aiSyncExtract" label-width="150px">
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.aiExtract.dialogDesc') }}
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.aiSyncExtract.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.aiExtract.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('aiSyncExtract', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.aiSyncExtract.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.aiSyncExtract.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.aiSyncExtract.providerCode] || []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.aiSyncExtract.promptCode"
                      :placeholder="$t('ticketSyncInbound.common.promptTemplatePlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.aiSyncExtract.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.aiExtract.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>

              <el-divider content-position="left">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldsSection') }}</el-divider>
              <el-row :gutter="16">
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.aiExtract.fieldsLabel')">
                    <el-checkbox-group v-model="form.aiSyncExtract.extractFields">
                      <el-checkbox label="storeName">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldStoreName') }}</el-checkbox>
                      <el-checkbox label="posNo">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldPosNo') }}</el-checkbox>
                      <el-checkbox label="scoNo">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldScoNo') }}</el-checkbox>
                      <el-checkbox label="logDate">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldLogDate') }}</el-checkbox>
                      <el-checkbox label="versionKey">{{ $t('ticketSyncInbound.inbound.aiExtract.fieldVersionKey') }}</el-checkbox>
                    </el-checkbox-group>
                    <div class="mapping-desc" style="margin-top: 4px; font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.aiExtract.fieldsDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="aiSyncExtractDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.titleSummary.cardTitle') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.inbound.titleSummary.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="titleSummaryDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.titleSummaryConfig.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummary', {
                    provider: form.titleSummaryConfig.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.titleSummaryConfig.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                  }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ④ 标题总结设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="titleSummaryDialogVisible"
            :title="$t('ticketSyncInbound.inbound.titleSummary.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.titleSummaryConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.titleSummary.enabledLabel')">
                    <el-switch
                      v-model="form.titleSummaryConfig.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.titleSummaryConfig.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.titleSummary.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('titleSummaryConfig', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.titleSummaryConfig.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.titleSummaryConfig.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.titleSummaryConfig.providerCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.titleSummaryConfig.promptCode"
                      :placeholder="$t('ticketSyncInbound.inbound.titleSummary.promptPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.titleSummaryConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.titleSummary.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="titleSummaryDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.statusSummary.cardTitle') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.inbound.statusSummary.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statusSummaryDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.statusSummaryConfig.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.statusSummary.summaryTriggerLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.statusSummary.triggerOnLabel') }}<el-switch
                    v-model="form.statusSummaryConfig.runOnStatusChange"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncInbound.inbound.statusSummary.triggerCount', { n: (form.statusSummaryConfig.statusChangeTriggerStatuses || []).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummary', {
                    provider: form.statusSummaryConfig.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.statusSummaryConfig.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                  }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ④b 状态总结设置弹窗：触发条件/Provider/模型/提示词收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statusSummaryDialogVisible"
            :title="$t('ticketSyncInbound.inbound.statusSummary.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.statusSummaryConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.statusSummary.enabledLabel')">
                    <el-switch
                      v-model="form.statusSummaryConfig.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.statusSummary.runOnStatusChangeLabel')">
                    <el-switch
                      v-model="form.statusSummaryConfig.runOnStatusChange"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.statusSummary.triggerStatusesLabel')">
                    <el-select
                      v-model="form.statusSummaryConfig.statusChangeTriggerStatuses"
                      :placeholder="$t('ticketSyncInbound.inbound.statusSummary.triggerStatusesPlaceholder')"
                      multiple
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in workflowStatusOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.statusSummary.regenerateLabel')">
                    <el-switch
                      v-model="form.statusSummaryConfig.regenerateOnReTrigger"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.inbound.statusSummary.regenerateOn')"
                      :inactive-text="$t('ticketSyncInbound.inbound.statusSummary.regenerateOff')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.statusSummary.regenerateDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.statusSummary.maxInputLabel')">
                    <el-input-number
                      v-model="form.statusSummaryConfig.maxInputChars"
                      :min="2000"
                      :max="100000"
                      :step="1000"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.statusSummary.maxInputDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.statusSummaryConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.statusSummary.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.statusSummaryConfig.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.statusSummary.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('statusSummaryConfig', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.statusSummaryConfig.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.statusSummaryConfig.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.statusSummaryConfig.providerCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.statusSummaryConfig.promptCode"
                      :placeholder="$t('ticketSyncInbound.inbound.statusSummary.promptPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="statusSummaryDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.translate.cardTitle') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncInbound.common.sceneSwitchTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="translateDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummaryTimeout', {
                    provider: form.translateConfig.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.translateConfig.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                    timeout: form.translateConfig.timeoutSec || 90,
                  }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.translate.summaryDescLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.translate.summaryDescValue') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑤ 翻译设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="translateDialogVisible"
            :title="$t('ticketSyncInbound.inbound.translate.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.translateConfig" label-width="150px">
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.translate.dialogDesc') }}
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.translateConfig.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.translate.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('translateConfig', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.translateConfig.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.translateConfig.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.translateConfig.providerCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.translateConfig.promptCode"
                      :placeholder="$t('ticketSyncInbound.inbound.translate.promptPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.translateConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.translate.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="translateDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.classification.cardTitle') }}</span>
                <el-tag type="warning" effect="plain"
                  >{{ $t('ticketSyncInbound.inbound.classification.cardTag') }}</el-tag
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="classificationDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummary', {
                    provider: form.aiClassification.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.aiClassification.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                  }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.classification.summaryStatusTriggerLabel') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.aiClassification.runOnStatusChange"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncInbound.inbound.classification.forcePrefix') }}
                  <el-switch
                    v-model="form.aiClassification.statusChangeForceReclassify"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.yes')"
                    :inactive-text="$t('ticketSyncInbound.common.no')"
                    size="small"
                  />
                  {{ $t('ticketSyncInbound.inbound.classification.triggerCount', { n: (form.aiClassification.statusChangeTriggerStatuses || []).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.classification.summaryCandidatesLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.classification.summaryCandidatesValue', { n: (form.aiClassification.moduleOptions || []).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.classification.summaryModuleConfidenceLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ form.aiClassification.moduleConfidenceThreshold > 0
                    ? $t('ticketSyncInbound.inbound.classification.summaryModuleConfidenceValue', { n: form.aiClassification.moduleConfidenceThreshold })
                    : $t('ticketSyncInbound.inbound.classification.summaryModuleConfidenceOff') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑥ AI 分类设置弹窗：状态触发/Provider/模型/提示词/候选名单收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="classificationDialogVisible"
            :title="$t('ticketSyncInbound.inbound.classification.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.aiClassification" label-width="150px">
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.classification.dialogDesc') }}
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.classification.runOnStatusChangeLabel')">
                    <el-switch
                      v-model="form.aiClassification.runOnStatusChange"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.classification.forceLabel')">
                    <el-switch
                      v-model="form.aiClassification.statusChangeForceReclassify"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.yes')"
                      :inactive-text="$t('ticketSyncInbound.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.classification.triggerConditionLabel')">
                    <el-select
                      v-model="form.aiClassification.statusChangeTriggerStatuses"
                      :placeholder="$t('ticketSyncInbound.inbound.classification.triggerPlaceholder')"
                      multiple
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in workflowStatusOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.aiClassification.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.classification.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('aiClassification', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.aiClassification.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.aiClassification.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.aiClassification.providerCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.aiClassification.promptCode"
                      :placeholder="$t('ticketSyncInbound.common.promptTemplatePlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.aiClassification.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.classification.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item>
                    <template #label>
                      <span>{{ $t('ticketSyncInbound.inbound.classification.moduleConfidenceThresholdLabel') }}</span>
                      <HelpTip :width="480">
                        <p>{{ $t('ticketSyncInbound.inbound.classification.moduleConfidenceThresholdDesc') }}</p>
                      </HelpTip>
                    </template>
                    <el-input-number
                      v-model="form.aiClassification.moduleConfidenceThreshold"
                      :min="0"
                      :max="1"
                      :step="0.05"
                      :precision="2"
                      controls-position="right"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.classification.candidatesLabel')">
                    <el-select
                      v-model="form.aiClassification.moduleOptions"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :no-data-text="$t('ticketSyncInbound.inbound.classification.noDataText')"
                      :placeholder="$t('ticketSyncInbound.inbound.classification.candidatesPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in form.aiClassification.moduleOptions"
                        :key="item"
                        :label="item"
                        :value="item"
                      />
                    </el-select>
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.classification.candidatesDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="classificationDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.automationPost.cardTitle') }}</span>
                <el-tag type="danger" effect="plain">{{ $t('ticketSyncInbound.inbound.automationPost.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="openLogPullDialog"
                >
                  {{ $t('ticketSyncInbound.inbound.automationPost.logPullBtn') }}
                </el-button>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  style="margin-left: 8px"
                  @click="automationPostDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.automationPost.summaryCascadeLabel') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.storeExtractionConfig.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncInbound.inbound.automationPost.summaryCascadeSuffix') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.automationPost.summaryNotifyLabel') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.automationNotification.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncInbound.inbound.automationPost.summaryNotifySuffix', { n: (form.automationNotification.pushIds || []).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.automationPost.summaryAutoLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.automationPost.summaryAutoValue') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑦ 同步后自动化设置弹窗：门店级联提取与结果通知参数收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="automationPostDialogVisible"
            :title="$t('ticketSyncInbound.inbound.automationPost.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.automationConfig" label-width="180px">
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.automationPost.dialogDesc') }}
              </div>

              <el-divider content-position="left">{{ $t('ticketSyncInbound.inbound.automationPost.cascadeSection') }}</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="6">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.cascadeEnabledLabel')" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <HelpTip :width="480">
                      <p>{{ $t('ticketSyncInbound.inbound.automationPost.cascadeHelp1') }}</p>
                      <p>{{ $t('ticketSyncInbound.inbound.automationPost.cascadeHelp2') }}</p>
                      <p>{{ $t('ticketSyncInbound.inbound.automationPost.cascadeHelp3') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.storeExtractionConfig.enabled" :xs="24" :md="9">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.tail3Label')" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.tail3Enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.automationPost.tail3Desc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-row v-if="form.storeExtractionConfig.enabled" :gutter="16">
                <el-col :xs="24" :md="9">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.reporterLabel')" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.reporterCandidatesEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.automationPost.reporterDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="9">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.imageStoreLabel')" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.imageStoreCandidatesEnabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.automationPost.imageStoreDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="6">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.maxCandidatesLabel')" label-width="150px">
                    <el-input-number
                      v-model="form.storeExtractionConfig.maxCandidates"
                      :min="1"
                      :max="20"
                      :step="1"
                      controls-position="right"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
              </el-row>

              <el-divider content-position="left">{{ $t('ticketSyncInbound.inbound.automationPost.notifySection') }}</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="6">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.notifyEnabledLabel')" label-width="150px">
                    <el-switch
                      v-model="form.automationNotification.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <HelpTip :width="440">
                      <p>{{ $t('ticketSyncInbound.inbound.automationPost.notifyHelp') }}</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :xs="24" :md="9">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.pushConfigLabel')" label-width="150px">
                    <el-select
                      v-model="form.automationNotification.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      :placeholder="$t('ticketSyncInbound.common.pushConfigPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in pushOptions"
                        :key="item.pushId || item.value"
                        :label="item.pushName || item.label || item.name"
                        :value="item.pushId || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :xs="12" :md="4">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.successPushLabel')" label-width="110px">
                    <el-switch v-model="form.automationNotification.success.push" />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :xs="12" :md="4">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.failedPushLabel')" label-width="110px">
                    <el-switch v-model="form.automationNotification.failed.push" />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.automationPost.templateLabel')" label-width="150px">
                    <el-input
                      v-model="form.automationNotification.messageTemplate"
                      type="textarea"
                      :rows="6"
                      :placeholder="$t('ticketSyncInbound.inbound.automationPost.templatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
              <el-descriptions
                v-if="form.automationNotification.enabled"
                :column="3"
                border
                size="small"
                class="automation-notify-variables"
              >
                <el-descriptions-item label="${ticket_no}">{{ $t('ticketSyncInbound.inbound.automationPost.varTicketNo') }}</el-descriptions-item>
                <el-descriptions-item label="${ticket_title}">{{ $t('ticketSyncInbound.inbound.automationPost.varTicketTitle') }}</el-descriptions-item>
                <el-descriptions-item label="${merchant_name}">{{ $t('ticketSyncInbound.inbound.automationPost.varMerchantName') }}</el-descriptions-item>
                <el-descriptions-item label="${store_name}"
                  >{{ $t('ticketSyncInbound.inbound.automationPost.varStoreName') }}</el-descriptions-item
                >
                <el-descriptions-item label="${stage_label}"
                  >{{ $t('ticketSyncInbound.inbound.automationPost.varStageLabel') }}</el-descriptions-item
                >
                <el-descriptions-item label="${status_label}">{{ $t('ticketSyncInbound.inbound.automationPost.varStatusLabel') }}</el-descriptions-item>
                <el-descriptions-item label="${reason}">{{ $t('ticketSyncInbound.inbound.automationPost.varReason') }}</el-descriptions-item>
                <el-descriptions-item label="${detail}">{{ $t('ticketSyncInbound.inbound.automationPost.varDetail') }}</el-descriptions-item>
                <el-descriptions-item label="${ticket_url}">{{ $t('ticketSyncInbound.inbound.automationPost.varTicketUrl') }}</el-descriptions-item>
                <el-descriptions-item label="${platformTicketUrl}"
                  >{{ $t('ticketSyncInbound.inbound.automationPost.varPlatformUrl') }}</el-descriptions-item
                >
              </el-descriptions>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="automationPostDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.groupPush.cardTitle') }}</span>
                <el-tag type="success" effect="plain">{{ $t('ticketSyncInbound.common.sceneSwitchTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="groupPushDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.groupPush.summarySendModeLabel') }}</div>
                <div class="card-summary-item__value">{{ groupPushSendModeLabel }}</div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.groupPush.summaryConditionLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ form.groupPush.autoPushCondition ? $t('ticketSyncInbound.inbound.groupPush.conditionSet') : $t('ticketSyncInbound.inbound.groupPush.conditionEmpty') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.groupPush.summaryRoutesLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.groupPush.summaryRoutesValue', { n: (form.groupPush.priorityRoutes || []).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.groupPush.summaryMentionLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.groupPush.summaryMentionValue', { n: groupPushMentionRuleCount }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑧ 工单群消息推送设置弹窗：推送条件/优先级路由/圈人规则/模板内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="groupPushDialogVisible"
            :title="$t('ticketSyncInbound.inbound.groupPush.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.groupPush" label-width="150px">
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.groupPush.dialogDesc') }}
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.sendModeLabel')">
                    <el-select v-model="form.groupPush.sendMode" style="width: 100%">
                      <el-option
                        v-for="item in notifySendModes"
                        :key="`group-mode-${item.value}`"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.channelLabel')">
                    <el-select
                      v-model="form.groupPush.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      :placeholder="$t('ticketSyncInbound.common.pushConfigPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in pushOptions"
                        :key="item.pushId"
                        :label="item.label"
                        :value="item.pushId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.appChatIdsLabel')">
                    <el-select
                      v-model="form.groupPush.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.appChatIdsPlaceholder')"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item prop="autoPushCondition">
                    <template #label>
                      {{ $t('ticketSyncInbound.inbound.groupPush.conditionLabel') }}
                      <PromptButton placement="top" width="700">
                        <div class="condition-help-popover">
                          <div class="condition-help-title">{{ $t('ticketSyncInbound.inbound.groupPush.syntaxTitle') }}</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thType') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thWrite') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxCompare') }}</td>
                                <td>
                                  <code>status_name == '3. 待产研处理'</code>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxCompareSuffix') }}
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxMember') }}</td>
                                <td>
                                  <code>status_name in ['2. 1.5线处理', '3. 待产研处理']</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxExclude') }}</td>
                                <td><code>status_name not in ['5. 已关闭', '6. 已取消']</code></td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxHasValue') }}</td>
                                <td><code>has(module_id)</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxHasValueSuffix') }}</td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxEmpty') }}</td>
                                <td><code>module_id is None</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxEmptySuffix') }}</td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxNotNull') }}</td>
                                <td><code>module_id is not None</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxNotNullSuffix') }}</td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxLogic') }}</td>
                                <td>
                                  <code>and</code> / <code>or</code> / <code>not</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxLogicSuffix') }}
                                  <code>( )</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.syntaxTimeCompare') }}</td>
                                <td>
                                  <code>submit_time &gt;= '2026-01-01'</code
                                  >{{ $t('ticketSyncInbound.inbound.groupPush.syntaxTimeSuffix') }}
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-subtitle">{{ $t('ticketSyncInbound.inbound.groupPush.examplesTitle') }}</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thScene') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thExpression') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exSpecificStatus') }}</td>
                                <td>
                                  <code
                                    >status_name in ['3. 待产研处理', '4. 产研处理中'] and
                                    internal_priority in ['P0', 'P1']</code
                                  >
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exModuleRequired') }}</td>
                                <td>
                                  <code
                                    >status_name in ['2. 1.5线处理', '3. 待产研处理'] and
                                    has(module_id)</code
                                  >
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exProjectSeverity') }}</td>
                                <td><code>has(project_id) and severity in ['S1', 'S2']</code></td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exMerchantP1') }}</td>
                                <td>
                                  <code>has(merchant_name) and internal_priority == 'P1'</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exTimeAfter') }}</td>
                                <td><code>submit_time &gt;= '2026-07-01 00:00:00'</code></td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.exExcludeClosed') }}</td>
                                <td>
                                  <code
                                    >status_name not in ['5. 已关闭', '6. 已取消'] and
                                    has(module_id)</code
                                  >
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-subtitle">{{ $t('ticketSyncInbound.inbound.groupPush.fieldsTitle') }}</div>
                          <table class="condition-help-table condition-help-fields">
                            <thead>
                              <tr>
                                <th style="width: 30%">{{ $t('ticketSyncInbound.inbound.groupPush.thCategory') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thFieldName') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catBasic') }}</td>
                                <td>
                                  <code>ticket_id</code> <code>ticket_no</code>
                                  <code>ticket_url</code> <code>title</code>
                                  <code>status</code>{{ $t('ticketSyncInbound.inbound.groupPush.fieldStatusCode') }} <code>status_name</code>{{ $t('ticketSyncInbound.inbound.groupPush.fieldStatusDisplay') }}
                                  <code>source</code> <code>del_flag</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catProjectModule') }}</td>
                                <td>
                                  <code>project_id</code> <code>module_id</code>
                                  <code>module_name</code> <code>category_id</code>
                                  <code>category_name</code> <code>issue_type_id</code>
                                  <code>issue_type_name</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catPriority') }}</td>
                                <td>
                                  <code>customer_priority</code> <code>internal_priority</code>
                                  <code>severity</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catPerson') }}</td>
                                <td>
                                  <code>reporter_id</code> <code>reporter_name</code>
                                  <code>current_assignee_id</code>
                                  <code>current_assignee_name</code>
                                  <code>first_line_assignee_id</code>
                                  <code>first_line_assignee_name</code>
                                  <code>internal_owner_id</code> <code>internal_owner_name</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catMerchantVersion') }}</td>
                                <td>
                                  <code>merchant_name</code> <code>affected_version</code>
                                  <code>planned_fix_version</code> <code>fixed_version</code>
                                  <code>released_version</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catAnalysis') }}</td>
                                <td>
                                  <code>is_problem</code> <code>root_cause_type</code>
                                  <code>solution_type</code> <code>resolution_code</code>
                                  <code>resolution_name</code> <code>problem_pattern_code</code>
                                  <code>problem_pattern_name</code>
                                  <code>problem_pattern_confidence</code>
                                  <code>problem_pattern_source</code>
                                  <code>problem_pattern_verified</code> <code>issue_id</code>
                                  <code>issue_relation_type</code> <code>issue_confirmed</code>
                                  <code>root_cause</code> <code>solution</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catTime') }}</td>
                                <td>
                                  <code>submit_time</code> <code>started_at</code>
                                  <code>resolved_at</code> <code>closed_at</code>
                                  <code>first_response_at</code> <code>processed_at</code>
                                  <code>released_at</code> <code>verified_at</code>
                                  <code>total_process_seconds</code>
                                </td>
                              </tr>
                              <tr>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.catOther') }}</td>
                                <td>
                                  <code>description</code> <code>tags</code> <code>create_by</code>
                                  <code>update_by</code>
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-note">
                            {{ $t('ticketSyncInbound.inbound.groupPush.syntaxNote') }}
                          </div>
                        </div>
                      </PromptButton>
                    </template>
                    <el-input
                      v-model="form.groupPush.autoPushCondition"
                      type="textarea"
                      :rows="2"
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.conditionPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.priorityLabelRoute')">
                    <div class="priority-route-list">
                      <div
                        v-for="(route, idx) in form.groupPush.priorityRoutes"
                        :key="`route-${idx}`"
                        class="priority-route-item"
                      >
                        <el-row :gutter="12">
                          <el-col :xs="24" :md="6">
                            <el-select
                              v-model="route.priorities"
                              multiple
                              :placeholder="route.condition ? $t('ticketSyncInbound.inbound.groupPush.routeCondSet') : $t('ticketSyncInbound.inbound.groupPush.priorityLabel')"
                              style="width: 100%"
                            >
                              <el-option label="P1" value="P1" />
                              <el-option label="P2" value="P2" />
                              <el-option label="P3" value="P3" />
                              <el-option label="P4" value="P4" />
                            </el-select>
                          </el-col>
                          <el-col :xs="24" :md="9">
                            <el-select
                              v-model="route.pushIds"
                              multiple
                              filterable
                              collapse-tags
                              :loading="pushOptionsLoading"
                              :placeholder="$t('ticketSyncInbound.inbound.groupPush.routePushPlaceholder')"
                              style="width: 100%"
                            >
                              <el-option
                                v-for="item in pushOptions"
                                :key="`route-push-${idx}-${item.pushId}`"
                                :label="item.label"
                                :value="item.pushId"
                              />
                            </el-select>
                          </el-col>
                          <el-col :xs="24" :md="9">
                            <el-select
                              v-model="route.chatIds"
                              multiple
                              filterable
                              allow-create
                              default-first-option
                              :placeholder="$t('ticketSyncInbound.inbound.groupPush.routeChatPlaceholder')"
                              style="width: 100%"
                            />
                          </el-col>
                        </el-row>
                        <el-row :gutter="12" class="priority-route-condition-row">
                          <el-col :span="24">
                            <el-input
                              v-model="route.condition"
                              type="textarea"
                              :rows="1"
                              autosize
                              :placeholder="$t('ticketSyncInbound.inbound.groupPush.routeConditionPlaceholder')"
                            />
                            <PromptButton placement="top" width="700" :button-text="$t('ticketSyncInbound.common.availableFields')">
                              <div class="condition-help-popover">
                                <div class="condition-help-subtitle" style="margin-top: 0">{{ $t('ticketSyncInbound.inbound.groupPush.syntaxQuickTitle') }}</div>
                                <table class="condition-help-table">
                                  <thead>
                                    <tr>
                                      <th>{{ $t('ticketSyncInbound.inbound.groupPush.thWrite') }}</th>
                                      <th>{{ $t('ticketSyncInbound.inbound.groupPush.thDesc') }}</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    <tr>
                                      <td><code>contains(module_name, 'POS')</code></td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickContains') }}</td>
                                    </tr>
                                    <tr>
                                      <td><code>internal_priority in ['P0','P1']</code></td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickMember') }}</td>
                                    </tr>
                                    <tr>
                                      <td><code>module_name == 'POS'</code></td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEqual') }}</td>
                                    </tr>
                                    <tr>
                                      <td><code>has(internal_owner_name)</code></td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickHasValue') }}</td>
                                    </tr>
                                    <tr>
                                      <td><code>and / or / not</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxLogicSuffix') }}</td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickLogic') }}</td>
                                    </tr>
                                    <tr>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEmptyCond') }}</td>
                                      <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEmptyRoute') }}</td>
                                    </tr>
                                  </tbody>
                                </table>
                                <div class="condition-help-note">
                                  {{ $t('ticketSyncInbound.inbound.groupPush.routeNote') }}
                                </div>
                              </div>
                            </PromptButton>
                          </el-col>
                        </el-row>
                      </div>
                      <div>
                        <el-button size="small" plain @click="addPriorityRoute()">{{ $t('ticketSyncInbound.inbound.groupPush.addRouteBtn') }}</el-button>
                      </div>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.mentionLabel')">
                    <div class="mention-rule-block">
                      <div class="mention-rule-block__desc">
                        {{ $t('ticketSyncInbound.inbound.groupPush.mentionDesc') }}
                        {{ $t('ticketSyncInbound.inbound.groupPush.mentionDescUse') }} <code>${'{'}mention_at{'}'}</code> {{ $t('ticketSyncInbound.inbound.groupPush.mentionDescRef') }}
                      </div>
                      <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.hitStrategyLabel')" label-width="90px">
                        <el-radio-group v-model="form.groupPush.mentionRuleHitStrategy">
                          <el-radio value="first">{{ $t('ticketSyncInbound.inbound.groupPush.strategyFirst') }}</el-radio>
                          <el-radio value="all">{{ $t('ticketSyncInbound.inbound.groupPush.strategyAll') }}</el-radio>
                        </el-radio-group>
                      </el-form-item>
                      <MentionRuleEditor
                        v-model="form.groupPush.mentionRules"
                        :targets-title="$t('ticketSyncInbound.inbound.groupPush.targetsTitle')"
                        :fallbacks-title="$t('ticketSyncInbound.inbound.groupPush.fallbacksTitle')"
                        :empty-text="$t('ticketSyncInbound.inbound.groupPush.emptyText')"
                        :field-options="mentionFieldOptions"
                      >
                        <template #condition-help>
                          <PromptButton placement="top" width="700" :button-text="$t('ticketSyncInbound.common.availableFields')">
                            <div class="condition-help-popover">
                              <div class="condition-help-subtitle" style="margin-top: 0">{{ $t('ticketSyncInbound.inbound.groupPush.commonFieldsTitle') }}</div>
                              <table class="condition-help-table">
                                <thead>
                                  <tr>
                                    <th>{{ $t('ticketSyncInbound.inbound.groupPush.thFieldName') }}</th>
                                    <th>{{ $t('ticketSyncInbound.inbound.groupPush.thMeaning') }}</th>
                                    <th>{{ $t('ticketSyncInbound.inbound.groupPush.thExample') }}</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  <tr>
                                    <td><code>internal_priority</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fInternalPriority') }}</td>
                                    <td>P0 / P1 / P2 / P3 / P4</td>
                                  </tr>
                                  <tr>
                                    <td><code>customer_priority</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fCustomerPriority') }}</td>
                                    <td>P1 / P2 ...</td>
                                  </tr>
                                  <tr>
                                    <td><code>severity</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fSeverity') }}</td>
                                    <td>S1 / S2 / S3 / S4</td>
                                  </tr>
                                  <tr>
                                    <td><code>status_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fStatusName') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fStatusNameExample') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>module_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fModuleName') }}</td>
                                    <td>POS / SCO</td>
                                  </tr>
                                  <tr>
                                    <td><code>category_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fCategoryName') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fCategoryExample') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>merchant_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fMerchantName') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fMerchantExample') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>internal_owner_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fInternalOwnerName') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fInternalOwnerExample') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>current_assignee_name</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fCurrentAssignee') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fHasExample') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>source</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fSource') }}</td>
                                    <td>external_sync / manual_create ...</td>
                                  </tr>
                                  <tr>
                                    <td><code>is_problem</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fIsProblem') }}</td>
                                    <td>true / false / null</td>
                                  </tr>
                                  <tr>
                                    <td><code>root_cause_type</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fRootCauseType') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.fHasExample') }}</td>
                                  </tr>
                                </tbody>
                              </table>
                              <div class="condition-help-subtitle">{{ $t('ticketSyncInbound.inbound.groupPush.syntaxQuickTitle') }}</div>
                              <table class="condition-help-table">
                                <thead>
                                  <tr>
                                    <th>{{ $t('ticketSyncInbound.inbound.groupPush.thWrite') }}</th>
                                    <th>{{ $t('ticketSyncInbound.inbound.groupPush.thDesc') }}</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  <tr>
                                    <td><code>internal_priority in ['P0','P1']</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickMemberMost') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>module_name == 'POS'</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEqual') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>has(internal_owner_name)</code></td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickHasValue') }}</td>
                                  </tr>
                                  <tr>
                                    <td><code>and / or / not</code> {{ $t('ticketSyncInbound.inbound.groupPush.syntaxLogicSuffix') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickLogic') }}</td>
                                  </tr>
                                  <tr>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEmptyCond') }}</td>
                                    <td>{{ $t('ticketSyncInbound.inbound.groupPush.quickEmptyAll') }}</td>
                                  </tr>
                                </tbody>
                              </table>
                              <div class="condition-help-note">
                                {{ $t('ticketSyncInbound.inbound.groupPush.mentionNote') }}
                              </div>
                            </div>
                          </PromptButton>
                        </template>
                      </MentionRuleEditor>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item prop="template">
                    <template #label>
                      {{ $t('ticketSyncInbound.inbound.groupPush.autoTemplateLabel') }}
                      <PromptButton placement="top" width="700" :button-text="$t('ticketSyncInbound.common.availableVars')">
                        <div class="condition-help-popover">
                          <div class="condition-help-title">{{ $t('ticketSyncInbound.inbound.groupPush.varsTitle') }}</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thVar') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thMeaning') }}</th>
                                <th>{{ $t('ticketSyncInbound.inbound.groupPush.thExampleDesc') }}</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td><code>${ticket_no}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketNoMeaning') }}</td>
                                <td>INC0000123456</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_title}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketTitleMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varExampleTitle') }}</td>
                              </tr>
                              <tr>
                                <td><code>${project_name}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varProjectNameMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varProjectNameExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${module_name}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varModuleNameMeaning') }}</td>
                                <td>POS / SCO</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_status}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketStatusMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketStatusExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${reporter_at}</code> / <code>${report_at}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varReporterAtMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varReporterAtExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${first_line_at}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varFirstLineAtMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varFirstLineAtExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${assignee_at}</code> / <code>${current_assignee_at}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varAssigneeAtMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varAssigneeAtExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${internal_owner_at}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varInternalOwnerAtMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varInternalOwnerAtExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${mention_at}</code> / <code>${mention_all_at}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionAtMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionAtExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${mention_rule_name}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionRuleNameMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionRuleNameExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${mention_names}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionNamesMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varMentionNamesExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_url}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketUrlMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varTicketUrlExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${feishuRecordUrl}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varFeishuRecordUrlMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varFeishuRecordUrlExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${platformTicketUrl}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varPlatformUrlMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varPlatformUrlExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${description}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varDescriptionMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varDescriptionExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${store_info}</code> / <code>${store_id}</code> / <code>${store_name}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varStoreInfoMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varStoreInfoExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${customer_priority}</code> / <code>${internal_priority}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varPriorityMeaning') }}</td>
                                <td>P1 / P2 ...</td>
                              </tr>
                              <tr>
                                <td><code>${sync_source_system}</code> / <code>${sync_revision}</code> / <code>${sync_status}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varSyncSourceMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varSyncSourceExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${sync_source_record_url}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varSyncRecordUrlMeaning') }}</td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varSyncRecordUrlExample') }}</td>
                              </tr>
                              <tr>
                                <td><code>${update_time}</code></td>
                                <td>{{ $t('ticketSyncInbound.inbound.groupPush.varUpdateTimeMeaning') }}</td>
                                <td>yyyy-MM-dd HH:mm:ss</td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-note">
                            {{ $t('ticketSyncInbound.inbound.groupPush.templateNote') }}
                          </div>
                        </div>
                      </PromptButton>
                    </template>
                    <el-input
                      v-model="form.groupPush.template"
                      type="textarea"
                      :rows="5"
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.templatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.manualTemplateLabel')">
                    <el-input
                      v-model="form.groupPush.manualTemplate"
                      type="textarea"
                      :rows="4"
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.manualTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>

              <el-divider content-position="left">{{ $t('ticketSyncInbound.inbound.groupPush.aiReplySection') }}</el-divider>
              <div class="mapping-desc">
                {{ $t('ticketSyncInbound.inbound.groupPush.aiReplyDesc') }}
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.replyEnabledLabel')">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.sendOnLabel')">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.sendOn"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.sendOnNone')" value="none" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.sendOnSuccess')" value="success" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.sendOnFailed')" value="failed" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.sendOnAlways')" value="always" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.replyInThreadLabel')">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.replyInThread"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.groupPush.replyInThreadDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.noAnchorLabel')">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.noAnchorStrategy"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option
                        :label="$t('ticketSyncInbound.inbound.groupPush.noAnchorSkip')"
                        value="skip"
                      />
                      <el-option
                        :label="$t('ticketSyncInbound.inbound.groupPush.noAnchorSendThenReply')"
                        value="send_then_reply"
                      />
                    </el-select>
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.groupPush.noAnchorDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.oncePerTicketLabel')">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.oncePerTicket"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.groupPush.oncePerTicketDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.messageStyleLabel')">
                    <el-radio-group
                      v-model="form.groupPush.aiResultFollowUp.messageStyle"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-radio value="card">{{ $t('ticketSyncInbound.inbound.groupPush.styleCard') }}</el-radio>
                      <el-radio value="text">{{ $t('ticketSyncInbound.inbound.groupPush.styleText') }}</el-radio>
                    </el-radio-group>
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.groupPush.messageStyleDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.groupPush.aiResultFollowUp.messageStyle === 'card'" :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldsLabel')">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.cardFields"
                      multiple
                      collapse-tags
                      collapse-tags-tooltip
                      clearable
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.cardFieldsPlaceholder')"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldTicketInfo')" value="ticket_info" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldSummary')" value="analysis_summary" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldRootCause')" value="root_cause" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldFixSuggestion')" value="fix_suggestion" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldEvidence')" value="evidence" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldRiskItems')" value="risk_items" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldNextSteps')" value="next_steps" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldConfidence')" value="confidence" />
                      <el-option :label="$t('ticketSyncInbound.inbound.groupPush.cardFieldTicketLink')" value="ticket_link" />
                    </el-select>
                    <div class="mapping-desc">
                      {{ $t('ticketSyncInbound.inbound.groupPush.cardFieldsDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.groupPush.replyTemplateLabel')">
                    <el-input
                      v-model="form.groupPush.aiResultFollowUp.template"
                      type="textarea"
                      :rows="5"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                      :placeholder="$t('ticketSyncInbound.inbound.groupPush.replyTemplatePlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="groupPushDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>



          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.knowledge.cardTitle') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.inbound.knowledge.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="knowledgeDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.knowledgeConfig.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummary', {
                    provider: form.knowledgeConfig.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.knowledgeConfig.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                  }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 旁路·知识提炼设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="knowledgeDialogVisible"
            :title="$t('ticketSyncInbound.inbound.knowledge.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.knowledgeConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.knowledge.enabledLabel')">
                    <el-switch
                      v-model="form.knowledgeConfig.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                    <el-select
                      v-model="form.knowledgeConfig.providerCode"
                      :placeholder="$t('ticketSyncInbound.inbound.knowledge.providerPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      @change="handleProviderModelChange('knowledgeConfig', $event)"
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
                  <el-form-item :label="$t('ticketSyncInbound.common.model')">
                    <el-select
                      v-model="form.knowledgeConfig.modelName"
                      :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                      :disabled="!form.knowledgeConfig.providerCode"
                    >
                      <el-option
                        v-for="item in lightModelOptionsMap[form.knowledgeConfig.providerCode] ||
                        []"
                        :key="item.modelId"
                        :label="item.displayName || item.modelId"
                        :value="item.modelId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                    <el-select
                      v-model="form.knowledgeConfig.promptCode"
                      :placeholder="$t('ticketSyncInbound.inbound.knowledge.promptPlaceholder')"
                      filterable
                      clearable
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in promptOptions"
                        :key="item.templateCode || item.value"
                        :label="formatPromptOptionLabel(item)"
                        :value="item.templateCode || item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                    <el-input-number
                      v-model="form.knowledgeConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.knowledge.timeoutDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="knowledgeDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.image.cardTitle') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncInbound.inbound.image.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="imageRecognizeDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.enabledStatus') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.imageRecognizeConfig.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.common.providerModel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.common.providerSummary', {
                    provider: form.imageRecognizeConfig.providerCode || $t('ticketSyncInbound.common.notConfigured'),
                    model: form.imageRecognizeConfig.modelName || $t('ticketSyncInbound.common.providerDefaultModel'),
                  }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.image.summaryInjectLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncInbound.inbound.image.injectExtractPrefix') }}<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoSyncExtract"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                    :disabled="!form.imageRecognizeConfig.enabled"
                  />
                  {{ $t('ticketSyncInbound.inbound.image.injectClassifyPrefix') }}<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoClassification"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                    :disabled="!form.imageRecognizeConfig.enabled"
                  />
                  {{ $t('ticketSyncInbound.inbound.image.injectAnalysisPrefix') }}<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoAnalysis"
                    inline-prompt
                    :active-text="$t('ticketSyncInbound.common.on')"
                    :inactive-text="$t('ticketSyncInbound.common.off')"
                    size="small"
                    :disabled="!form.imageRecognizeConfig.enabled"
                  />
                </div>
              </div>
            </div>
          </el-card>

          <!-- 旁路·图片识别设置弹窗：Provider/模型/注入链路/限额收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="imageRecognizeDialogVisible"
            :title="$t('ticketSyncInbound.inbound.image.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.imageRecognizeConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.image.enabledLabel')">
                    <el-switch
                      v-model="form.imageRecognizeConfig.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.image.enabledDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncInbound.inbound.image.ingestLabel')">
                    <el-switch
                      v-model="form.imageRecognizeConfig.recognizeOnIngest"
                      inline-prompt
                      :active-text="$t('ticketSyncInbound.common.on')"
                      :inactive-text="$t('ticketSyncInbound.common.off')"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      {{ $t('ticketSyncInbound.inbound.image.ingestDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
              <template v-if="form.imageRecognizeConfig.enabled">
                <el-row :gutter="16">
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.common.providerCode')">
                      <el-select
                        v-model="form.imageRecognizeConfig.providerCode"
                        :placeholder="$t('ticketSyncInbound.inbound.image.providerPlaceholder')"
                        filterable
                        clearable
                        style="width: 100%"
                        @change="handleProviderModelChange('imageRecognizeConfig', $event)"
                      >
                        <el-option
                          v-for="item in imageProviderOptions.length
                            ? imageProviderOptions
                            : lightProviderOptions"
                          :key="item.providerCode"
                          :label="formatProviderOptionLabel(item)"
                          :value="item.providerCode"
                        />
                      </el-select>
                      <HelpTip :width="480">
                        <p>{{ $t('ticketSyncInbound.inbound.image.providerHelp1') }}</p>
                        <p>{{ $t('ticketSyncInbound.inbound.image.providerHelp2') }}</p>
                      </HelpTip>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.common.model')">
                      <el-select
                        v-model="form.imageRecognizeConfig.modelName"
                        :placeholder="$t('ticketSyncInbound.common.modelPlaceholder')"
                        filterable
                        clearable
                        style="width: 100%"
                        :disabled="!form.imageRecognizeConfig.providerCode"
                      >
                        <el-option
                          v-for="item in lightModelOptionsMap[form.imageRecognizeConfig.providerCode] ||
                          []"
                          :key="item.modelId"
                          :label="item.displayName || item.modelId"
                          :value="item.modelId"
                        />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.common.promptCode')">
                      <el-select
                        v-model="form.imageRecognizeConfig.promptCode"
                        :placeholder="$t('ticketSyncInbound.inbound.image.promptPlaceholder')"
                        filterable
                        clearable
                        style="width: 100%"
                      >
                        <el-option
                          v-for="item in promptOptions"
                          :key="item.templateCode || item.value"
                          :label="formatPromptOptionLabel(item)"
                          :value="item.templateCode || item.value"
                        />
                      </el-select>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.common.timeoutSec')">
                      <el-input-number
                        v-model="form.imageRecognizeConfig.timeoutSec"
                        :min="10"
                        :max="600"
                        :step="10"
                        controls-position="right"
                        style="width: 100%"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.timeoutDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.injectExtractLabel')">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoSyncExtract"
                        inline-prompt
                        :active-text="$t('ticketSyncInbound.common.on')"
                        :inactive-text="$t('ticketSyncInbound.common.off')"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.injectExtractDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.injectClassifyLabel')">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoClassification"
                        inline-prompt
                        :active-text="$t('ticketSyncInbound.common.on')"
                        :inactive-text="$t('ticketSyncInbound.common.off')"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.injectClassifyDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.injectAnalysisLabel')">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoAnalysis"
                        inline-prompt
                        :active-text="$t('ticketSyncInbound.common.on')"
                        :inactive-text="$t('ticketSyncInbound.common.off')"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.injectAnalysisDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.maxPerTicketLabel')">
                      <el-input-number
                        v-model="form.imageRecognizeConfig.maxImagesPerTicket"
                        :min="1"
                        :max="20"
                        :step="1"
                        controls-position="right"
                        style="width: 100%"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.maxPerTicketDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.maxBytesLabel')">
                      <el-select
                        v-model="form.imageRecognizeConfig.maxImageBytes"
                        style="width: 100%"
                      >
                        <el-option label="1 MB" :value="1048576" />
                        <el-option label="2 MB" :value="2097152" />
                        <el-option :label="$t('ticketSyncInbound.inbound.image.maxBytesDefault')" :value="5242880" />
                        <el-option label="10 MB" :value="10485760" />
                        <el-option label="20 MB" :value="20971520" />
                        <el-option label="50 MB" :value="52428800" />
                      </el-select>
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.maxBytesDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24">
                    <el-form-item :label="$t('ticketSyncInbound.inbound.image.allowedTypesLabel')">
                      <el-checkbox-group v-model="form.imageRecognizeConfig.allowedMimeTypes">
                        <el-checkbox value="image/png">{{ $t('ticketSyncInbound.inbound.image.typePng') }}</el-checkbox>
                        <el-checkbox value="image/jpeg">{{ $t('ticketSyncInbound.inbound.image.typeJpg') }}</el-checkbox>
                        <el-checkbox value="image/webp">{{ $t('ticketSyncInbound.inbound.image.typeWebp') }}</el-checkbox>
                        <el-checkbox value="image/gif">{{ $t('ticketSyncInbound.inbound.image.typeGif') }}</el-checkbox>
                      </el-checkbox-group>
                      <div class="mapping-desc" style="font-size: 12px">
                        {{ $t('ticketSyncInbound.inbound.image.allowedTypesDesc') }}
                      </div>
                    </el-form-item>
                  </el-col>
                </el-row>
              </template>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="imageRecognizeDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncInbound.inbound.prompt.cardTitle') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncInbound.inbound.prompt.cardTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="promptTemplateDialogVisible = true"
                >
                  {{ $t('ticketSyncInbound.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncInbound.inbound.prompt.summaryLabel') }}</div>
                <div class="card-summary-item__value">
                  {{ form.promptTemplates.classificationHint ? $t('ticketSyncInbound.inbound.prompt.customized', { n: form.promptTemplates.classificationHint.length }) : $t('ticketSyncInbound.inbound.prompt.useDefault') }}{{ $t('ticketSyncInbound.inbound.prompt.usage') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 提示词模板设置弹窗：正文较长收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="promptTemplateDialogVisible"
            :title="$t('ticketSyncInbound.inbound.prompt.dialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form label-width="150px">
              <el-form-item :label="$t('ticketSyncInbound.inbound.prompt.summaryLabel')">
                <el-input
                  v-model="form.promptTemplates.classificationHint"
                  type="textarea"
                  :rows="10"
                  :placeholder="$t('ticketSyncInbound.inbound.prompt.placeholder')"
                />
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncInbound.common.saveTip') }}</span>
              <el-button type="primary" @click="promptTemplateDialogVisible = false">{{ $t('ticketSyncInbound.common.done') }}</el-button>
            </template>
          </el-dialog>
</template>

<script setup name="TicketSyncInboundFlow">
  import { inject, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import Sortable from 'sortablejs';
import { Rank } from '@element-plus/icons-vue';
import UserSelect from '@/views/ticket/components/UserSelect.vue';
import MentionRuleEditor from '../components/MentionRuleEditor.vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

  // === ①.5 人员映射规则拖动排序：行首拖拽把手（Sortable 绑定规则表 tbody，拖动即改 rules 数组顺序） ===
  // 规则引擎按数组顺序从上到下首条命中即停，此处排序直接决定判定优先级；保存层按数组原序提交，无需额外字段。
  // 弹窗 destroy-on-close：每次打开重新绑定，关闭时销毁实例，避免 tbody 失效后拖拽句柄悬空。
  let assignmentRulesSortable = null;
  const assignmentRulesTableRef = ref(null);

  // 规则行无稳定业务主键，用 WeakMap 按对象引用分配自增序号作为渲染 key：
  // 拖拽排序只挪数组位置、对象引用不变，key 天然稳定；不往行对象注入字段，避免随保存写入配置。
  // 若用不存在的字段名做 row-key，所有行 key 均为 undefined，Vue 会按位置就地复用错位 patch，拖动时行内容联动错乱。
  const assignmentRuleKeyMap = new WeakMap();
  let assignmentRuleKeySeq = 0;
  function getAssignmentRuleKey(row) {
    if (!assignmentRuleKeyMap.has(row)) {
      assignmentRuleKeySeq += 1;
      assignmentRuleKeyMap.set(row, assignmentRuleKeySeq);
    }
    return assignmentRuleKeyMap.get(row);
  }

  function destroyAssignmentRulesSortable() {
    if (assignmentRulesSortable) {
      assignmentRulesSortable.destroy();
      assignmentRulesSortable = null;
    }
  }

  function initAssignmentRulesSortable() {
    destroyAssignmentRulesSortable();
    const tableEl = assignmentRulesTableRef.value?.$el;
    const tbody = tableEl?.querySelector?.('.el-table__body tbody');
    if (!tbody) {
      return;
    }
    assignmentRulesSortable = new Sortable(tbody, {
      animation: 150,
      handle: '.rule-drag-handle',
      sort: true,
      onEnd: (evt) => {
        const rules = form?.ticketAssignments?.rules;
        if (!Array.isArray(rules) || evt.oldIndex === undefined || evt.newIndex === undefined || evt.oldIndex === evt.newIndex) {
          return;
        }
        // Sortable 触发 onEnd 前已把被拖行 DOM 物理移动到新位置；必须先还原到拖动前顺序，
        // 再 splice 数组交给 Vue 按正确基准重渲染，否则虚拟 DOM 与实际 DOM 错位导致行位置乱跳、内容联动。
        evt.from.removeChild(evt.item);
        // 其余行未被 Sortable 移动，还原后 oldIndex 处即原本的后继行；拖的是末行时后继不存在，追加到末尾即可
        const refNode = evt.from.children[evt.oldIndex];
        if (refNode) {
          evt.from.insertBefore(evt.item, refNode);
        } else {
          evt.from.appendChild(evt.item);
        }
        const moved = rules.splice(evt.oldIndex, 1)[0];
        rules.splice(evt.newIndex, 0, moved);
      },
    });
  }

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：本页签弹窗可见性状态 ===
  // 弹窗 destroy-on-close 惰性渲染，表单值仍存在共享 form 对象中，弹窗开关不丢值
  const scopeDialogVisible = ref(false); // ⓪ 自动化关注范围
  const aiSyncExtractDialogVisible = ref(false); // ③ AI 同步提取
  const titleSummaryDialogVisible = ref(false); // ④ 标题总结
  const statusSummaryDialogVisible = ref(false); // ④b 状态总结
  const translateDialogVisible = ref(false); // ⑤ 翻译
  const classificationDialogVisible = ref(false); // ⑥ AI 分类统计
  const automationPostDialogVisible = ref(false); // ⑦ 同步后自动化
  const knowledgeDialogVisible = ref(false); // 旁路 · 知识提炼
  const imageRecognizeDialogVisible = ref(false); // 旁路 · 图片识别
  const promptTemplateDialogVisible = ref(false); // 提示词模板

  // ③ 摘要卡提取字段编码 → 显示名（与弹窗内 checkbox 文案一致）
  const { t } = useI18n();
  const aiSyncExtractFieldLabels = {
    storeName: t('ticketSyncInbound.inbound.aiExtract.fieldStoreName'),
    posNo: t('ticketSyncInbound.inbound.aiExtract.fieldPosNo'),
    scoNo: t('ticketSyncInbound.inbound.aiExtract.fieldScoNo'),
    logDate: t('ticketSyncInbound.inbound.aiExtract.fieldLogDate'),
    versionKey: t('ticketSyncInbound.inbound.aiExtract.fieldVersionKey'),
  };

  // 共享上下文注入：解构出的 ref/computed/函数与父组件同一实例，跨页签共享状态不变
  const {
    personReceiversText,
    versionCheckReceiversText,
    versionCheckVersionKeysText,
    mentionFieldOptions,
    loading,
    saving,
    workflowStatusOptions,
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
