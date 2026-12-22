<!--
  来源与拉取页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
  <!-- 二级分组切换条（方案A）：按渠道分组维护，默认展示飞书组（含统一凭证基座）；
       各组配置仍共享页面底部统一「保存配置」提交，仅后端日志探查组自带独立保存按钮 -->
  <div class="source-group-bar">
    <el-segmented v-model="sourceGroup" :options="sourceGroupOptions" />
  </div>

  <template v-if="sourceGroup === 'feishu'">
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.feishuCredentialCard') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncPanels.source.credentialBaseTag') }}</el-tag>
              </div>
            </template>
            <el-form :model="form.feishuAuth" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')">
                    <el-input v-model="form.feishuAuth.appId" :placeholder="$t('ticketSyncPanels.source.appIdPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')">
                    <el-input
                      v-model="form.feishuAuth.appSecret"
                      show-password
                      :placeholder="$t('ticketSyncPanels.source.appSecretPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.bitableCommonCard') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncPanels.source.commonBaseTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="bitableCommonDialogVisible = true"
                >
                  {{ $t('ticketSyncPanels.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.defaultTableConfig') }}</div>
                <div class="card-summary-item__value">
                  appToken {{ form.bitableCommon.appToken ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.common.notConfigured') }} / tableId
                  {{ form.bitableCommon.tableId ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.common.notConfigured') }} / viewId
                  {{ form.bitableCommon.viewId ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.common.notConfigured') }}{{ $t('ticketSyncPanels.source.pageSizeSummary') }}
                  {{ form.bitableCommon.pageSize || 500 }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.defaultFilter') }}</div>
                <div class="card-summary-item__value">
                  {{ form.bitableCommon.filterFormula ? $t('ticketSyncPanels.source.filterConfigured') : $t('ticketSyncPanels.common.notConfigured') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 多维表格公共配置设置弹窗：连接与过滤配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitableCommonDialogVisible"
            :title="$t('ticketSyncPanels.source.bitableCommonDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.bitableCommon" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="appId">
                    <el-input
                      v-model="form.bitableCommon.appId"
                      :placeholder="$t('ticketSyncPanels.source.fallbackCredentialPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="appSecret">
                    <el-input
                      v-model="form.bitableCommon.appSecret"
                      type="password"
                      show-password
                      :placeholder="$t('ticketSyncPanels.source.appSecretPairPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.defaultAppToken')">
                    <el-input
                      v-model="form.bitableCommon.appToken"
                      :placeholder="$t('ticketSyncPanels.source.defaultAppTokenPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.defaultTableId')">
                    <el-input
                      v-model="form.bitableCommon.tableId"
                      :placeholder="$t('ticketSyncPanels.source.defaultTableIdPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.defaultViewId')">
                    <el-input v-model="form.bitableCommon.viewId" :placeholder="$t('ticketSyncPanels.source.defaultViewIdPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.defaultPageSize')">
                    <el-input-number
                      v-model="form.bitableCommon.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.defaultFilterJson')">
                    <el-input
                      v-model="form.bitableCommon.filterFormula"
                      type="textarea"
                      :rows="3"
                      :placeholder="$t('ticketSyncPanels.source.defaultFilterJsonPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <div class="mapping-desc">
                    {{ $t('ticketSyncPanels.source.bitableCommonDesc1') }}
                    {{ $t('ticketSyncPanels.source.bitableCommonDesc2') }}
                  </div>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="bitableCommonDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.connectionPreviewCard') }}</span>
                <el-tag type="info" effect="plain">{{ $t('ticketSyncPanels.source.connectionPreviewTag') }}</el-tag>
                <HelpTip :width="440">
                  <p>{{ $t('ticketSyncPanels.source.connectionPreviewTip1') }}</p>
                  <p>{{ $t('ticketSyncPanels.source.connectionPreviewTip2') }}</p>
                </HelpTip>
              </div>
            </template>
            <el-table
              :data="connectionPreviewRows"
              border
              size="small"
              class="connection-preview-table mt8"
            >
              <el-table-column :label="$t('ticketSyncPanels.source.consumerColumn')" min-width="180">
                <template #default="{ row }">{{ row.name }}</template>
              </el-table-column>
              <el-table-column label="appId" min-width="220">
                <template #default="{ row }">
                  <div class="connection-preview-cell">{{ row.appId.value }}</div>
                  <el-tag size="small" type="info" effect="plain">{{ row.appId.source }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="appToken" min-width="220">
                <template #default="{ row }">
                  <div class="connection-preview-cell">{{ row.appToken.value }}</div>
                  <el-tag size="small" type="info" effect="plain">{{ row.appToken.source }}</el-tag>
                </template>
              </el-table-column>
              <el-table-column label="tableId" min-width="220">
                <template #default="{ row }">
                  <div class="connection-preview-cell">{{ row.tableId.value }}</div>
                  <el-tag size="small" type="info" effect="plain">{{ row.tableId.source }}</el-tag>
                </template>
              </el-table-column>
            </el-table>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.bitablePullCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.source.bitablePullTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="bitablePullDialogVisible = true"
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
                    v-model="form.bitablePull.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.source.pageSizeSummary2', { pageSize: form.bitablePull.pageSize || 500 }) }}{{ $t('ticketSyncPanels.source.forceSync') }}：
                  <el-switch
                    v-model="form.bitablePull.forceSync"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.yes')"
                    :inactive-text="$t('ticketSyncPanels.common.no')"
                    size="small"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.common.fieldMapping') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.source.fieldMappingCount', { count: form.bitablePull.fieldMappings.length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.conflictPolicySummary') }}</div>
                <div class="card-summary-item__value">
                  {{ form.bitablePull.conflictPolicy === 'overwrite' ? $t('ticketSyncPanels.source.conflictOverwrite') : $t('ticketSyncPanels.source.conflictSkip') }}{{ $t('ticketSyncPanels.source.prefixFilterSummary', { count: (form.bitablePull.skipNumberPrefixes || []).length }) }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 飞书多维表格主动拉取设置弹窗：调度/连接覆盖/冲突策略/字段映射收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitablePullDialogVisible"
            :title="$t('ticketSyncPanels.source.bitablePullDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.bitablePull" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enablePull')">
                    <el-switch
                      v-model="form.bitablePull.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sourceSystem')">
                    <el-input
                      v-model="form.bitablePull.sourceSystem"
                      :placeholder="$t('ticketSyncPanels.source.sourceSystemPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                    <el-input-number
                      v-model="form.bitablePull.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="connection">
                      <template #title>
                        <span class="override-collapse__title">{{ $t('ticketSyncPanels.source.connectionFilterOverride') }}</span>
                        <span class="override-collapse__hint"
                          >{{ $t('ticketSyncPanels.source.bitableOverrideHint') }}</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableAppTokenShort')">
                            <el-input
                              v-model="form.bitablePull.appToken"
                              :placeholder="$t('ticketSyncPanels.source.inheritWhenEmpty')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableTableIdShort')">
                            <el-input
                              v-model="form.bitablePull.tableId"
                              :placeholder="$t('ticketSyncPanels.source.inheritWhenEmpty')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableViewIdShort')">
                            <el-input
                              v-model="form.bitablePull.viewId"
                              :placeholder="$t('ticketSyncPanels.source.inheritWhenEmpty')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :span="24">
                          <el-form-item :label="$t('ticketSyncPanels.source.filterJson')">
                            <el-input
                              v-model="form.bitablePull.filterFormula"
                              type="textarea"
                              :rows="3"
                              :placeholder="$t('ticketSyncPanels.source.filterJsonPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.ticketNoField')">
                    <el-input
                      v-model="form.bitablePull.ticketNoField"
                      :placeholder="$t('ticketSyncPanels.source.ticketNoFieldPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.updatedAtField')">
                    <el-input
                      v-model="form.bitablePull.updatedAtField"
                      :placeholder="$t('ticketSyncPanels.source.updatedAtFieldPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sortField')">
                    <el-input
                      v-model="form.bitablePull.sortField"
                      :placeholder="$t('ticketSyncPanels.source.sortFieldPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.includeRecordUrl')">
                    <el-switch
                      v-model="form.bitablePull.includeRecordUrl"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.forceSync')">
                    <el-switch
                      v-model="form.bitablePull.forceSync"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.forceSyncDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.conflictPolicy')">
                    <el-select v-model="form.bitablePull.conflictPolicy" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.source.conflictSkip')" value="skip" />
                      <el-option :label="$t('ticketSyncPanels.source.conflictOverwrite')" value="overwrite" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.conflictPolicyDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.prefixFilter')">
                    <el-select
                      v-model="form.bitablePull.skipNumberPrefixes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :disabled="form.bitablePull.conflictPolicy === 'overwrite'"
                      :placeholder="$t('ticketSyncPanels.source.prefixFilterPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option label="INC" value="INC" />
                      <el-option label="SCTASK" value="SCTASK" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.prefixFilterDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.common.fieldMapping')">
                    <el-button
                      type="primary"
                      plain
                      size="small"
                      @click="bitableMappingDialogVisible = true"
                    >
                      {{ $t('ticketSyncPanels.source.fieldMappingSettings', { count: form.bitablePull.fieldMappings.length }) }}
                    </el-button>
                    <span class="mapping-desc" style="margin-left: 12px"
                      >{{ $t('ticketSyncPanels.source.fieldMappingHint') }}</span
                    >
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="bitablePullDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <!-- 多维表格主动拉取-字段映射设置弹窗：映射表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitableMappingDialogVisible"
            :title="$t('ticketSyncPanels.source.bitableMappingDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.bitablePull" label-width="150px">
              <el-form-item :label="$t('ticketSyncPanels.common.fieldMapping')">
                <div class="mapping-desc mb8">
                  {{ $t('ticketSyncPanels.source.bitableMappingDesc') }}
                </div>
                <div class="mb8">
                  <el-button
                    size="small"
                    :loading="bitablePullFieldsLoading"
                    @click="handlePreviewBitablePullFields"
                  >
                    {{ $t('ticketSyncPanels.source.readSheetFields') }}
                  </el-button>
                  <span
                    v-if="bitablePullFieldOptions.length"
                    class="mapping-desc"
                    style="margin-left: 12px"
                  >
                    {{ $t('ticketSyncPanels.source.fieldsRead', { count: bitablePullFieldOptions.length }) }}
                  </span>
                </div>
                <el-table :data="form.bitablePull.fieldMappings" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.source.bitableField')" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.sourceField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        :placeholder="$t('ticketSyncPanels.source.selectFieldOrInput')"
                        @visible-change="handleBitablePullFieldSelectVisibleChange"
                      >
                        <el-option
                          v-for="item in bitablePullFieldOptions"
                          :key="`bitable-source-field-${item}`"
                          :label="item"
                          :value="item"
                        />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.source.apiField')" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.targetField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        :placeholder="$t('ticketSyncPanels.source.selectExternalField')"
                      >
                        <el-option
                          v-for="item in externalFieldModelOptions"
                          :key="`bitable-pull-field-${item.value}`"
                          :label="item.label"
                          :value="item.value"
                        />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.source.defaultValue')" min-width="180">
                    <template #default="scope">
                      <el-input
                        v-model="scope.row.defaultValue"
                        :placeholder="$t('ticketSyncPanels.source.defaultValuePlaceholder')"
                      />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.source.joinSeparator')" width="120">
                    <template #default="scope">
                      <el-input v-model="scope.row.joinSeparator" placeholder="," />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeBitablePullFieldMapping(scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
                <div class="mt8">
                  <el-button type="primary" link icon="Plus" @click="addBitablePullFieldMapping"
                    >{{ $t('ticketSyncPanels.source.addMapping') }}</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="bitableMappingDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.emailCompletionCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.source.emailCompletionTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="externalSyncBitableDialogVisible = true"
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
                    v-model="form.externalSyncBitable.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.workMode') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.source.emailCompletionDesc') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 邮箱补全设置弹窗：连接与凭证覆盖收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="externalSyncBitableDialogVisible"
            :title="$t('ticketSyncPanels.source.emailCompletionDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.externalSyncBitable" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableEmailCompletion')">
                    <el-switch
                      v-model="form.externalSyncBitable.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="connection">
                      <template #title>
                        <span class="override-collapse__title">{{ $t('ticketSyncPanels.notify.credentialOverrideTitle') }}</span>
                        <span class="override-collapse__hint"
                          >{{ $t('ticketSyncPanels.source.credentialOverrideHint') }}</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableAppTokenShort')">
                            <el-input
                              v-model="form.externalSyncBitable.appToken"
                              :placeholder="$t('ticketSyncPanels.notify.bitableAppTokenPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableTableIdShort')">
                            <el-input
                              v-model="form.externalSyncBitable.tableId"
                              :placeholder="$t('ticketSyncPanels.notify.bitableTableIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.source.bitableViewIdShort')">
                            <el-input
                              v-model="form.externalSyncBitable.viewId"
                              :placeholder="$t('ticketSyncPanels.notify.viewIdPlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')">
                            <el-input
                              v-model="form.externalSyncBitable.appId"
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')">
                            <el-input
                              v-model="form.externalSyncBitable.appSecret"
                              show-password
                              :placeholder="$t('ticketSyncPanels.notify.credentialOverridePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :span="24">
                  <div class="mapping-desc">
                    {{ $t('ticketSyncPanels.source.emailCompletionDesc2') }} <code>recordId</code> {{ $t('ticketSyncPanels.source.emailCompletionDesc3') }}
                    <code>(IT) L1 PIC</code>、<code>1.5 当前负责人</code>、<code>当前负责人</code>。
                    {{ $t('ticketSyncPanels.source.emailCompletionDesc4') }}
                  </div>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="externalSyncBitableDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'remote'">
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.remoteSyncCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.source.remoteSyncTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="remoteSyncDialogVisible = true"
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
                    v-model="form.remoteSync.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.source.timeoutSummary', { timeout: form.remoteSync.timeoutSec || 60 }) }}{{ $t('ticketSyncPanels.source.perPullSummary', { limit: form.remoteSync.limit || 50 }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.pullAckUrl') }}</div>
                <div class="card-summary-item__value">
                  {{ form.remoteSync.pullUrl ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.common.notConfigured') }} /
                  {{ form.remoteSync.ackUrl ? $t('ticketSyncPanels.common.configured') : $t('ticketSyncPanels.common.notConfigured') }}{{ $t('ticketSyncPanels.source.consumerSummary') }}
                  {{ form.remoteSync.consumer || $t('ticketSyncPanels.common.notConfigured') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.credentialBinding') }}</div>
                <div class="card-summary-item__value">
                  {{ form.remoteSync.credentialBindingId ? $t('ticketSyncPanels.source.apiKeyBound') : $t('ticketSyncPanels.source.notBound') }}{{ $t('ticketSyncPanels.notify.includeClosedSummary') }}
                  {{ form.remoteSync.includeClosed ? $t('ticketSyncPanels.common.yes') : $t('ticketSyncPanels.common.no') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 远端同步设置弹窗：连接与凭证配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="remoteSyncDialogVisible"
            :title="$t('ticketSyncPanels.source.remoteSyncDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form
              ref="remoteFormRef"
              :model="form.remoteSync"
              :rules="remoteRules"
              label-width="150px"
            >
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableRemoteSync')" prop="enabled">
                    <el-switch
                      v-model="form.remoteSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.timeoutSeconds')" prop="timeoutSec">
                    <el-input-number
                      v-model="form.remoteSync.timeoutSec"
                      :min="10"
                      :max="300"
                      :step="5"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.pullUrl')" prop="pullUrl">
                    <el-input
                      v-model="form.remoteSync.pullUrl"
                      placeholder="https://example.com/api/tickets/pending"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.ackUrl')" prop="ackUrl">
                    <el-input
                      v-model="form.remoteSync.ackUrl"
                      placeholder="https://example.com/api/tickets/ack"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.consumer')" prop="consumer">
                    <el-input
                      v-model="form.remoteSync.consumer"
                      :placeholder="$t('ticketSyncPanels.source.consumerPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.perPullLimit')" prop="limit">
                    <el-input-number
                      v-model="form.remoteSync.limit"
                      :min="1"
                      :max="200"
                      :step="1"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.notify.includeClosedLabel')" prop="includeClosed">
                    <el-switch
                      v-model="form.remoteSync.includeClosed"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.credentialBinding')">
                    <el-select
                      v-model="form.remoteSync.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.credentialBindingPlaceholder')"
                    >
                      <el-option
                        v-for="item in remoteCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="24"
                  ><el-form-item :label="$t('ticketSyncPanels.source.originOptional')"
                    ><el-input
                      v-model="form.remoteSync.origin"
                      :placeholder="$t('ticketSyncPanels.source.originPlaceholder')" /></el-form-item
                ></el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="remoteSyncDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'snow'">
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.snowPullCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.source.snowPullTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="snowPullDialogVisible = true"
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
                    v-model="form.snowPull.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.source.credentialBindingSummary', { status: form.snowPull.credentialBindingId ? $t('ticketSyncPanels.common.bound') : $t('ticketSyncPanels.common.notBound') }) }}{{ $t('ticketSyncPanels.source.windowSummary', { window: form.snowPull.windowMinutes || 30 }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.commentReconcileWriteback') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.source.commentSync') }}：<el-switch
                    v-model="form.snowPull.commentSync.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncPanels.source.reconcile') }}：<el-switch
                    v-model="form.snowPull.reconcile.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncPanels.source.writebackBitable') }}：<el-switch
                    v-model="form.snowPull.bitableWriteback.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />
                  {{ $t('ticketSyncPanels.source.attachmentSync') }}：<el-switch
                    v-model="form.snowPull.attachmentSync.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.ackWriteback') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.snowPull.ackWrite.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />
                  <span v-if="form.snowPull.ackWrite.enabled" style="margin-left: 8px">
                    {{ form.snowPull.ackWrite.dryRun ? $t('ticketSyncPanels.source.dryRunMode') : $t('ticketSyncPanels.source.formalWrite') }}{{ $t('ticketSyncPanels.source.assignTo') }}
                    {{ form.snowPull.ackWrite.assignTo || $t('ticketSyncPanels.common.notConfigured') }}
                  </span>
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.pullTables') }}</div>
                <div class="card-summary-item__value">
                  {{ (form.snowPull.tables || []).map((table) => table.table).join('、') || $t('ticketSyncPanels.common.notConfigured') }}
                </div>
              </div>
            </div>
          </el-card>
          <SnowPullAdvancedSettings :form="form.snowPull" :config-dialog-attrs="configDialogAttrs" :workflow-status-options="workflowStatusOptions" />

          <!-- ServiceNow 拉取设置弹窗：连接/窗口/冲突策略/评论同步/对账/回写收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="snowPullDialogVisible"
            :title="$t('ticketSyncPanels.source.snowPullDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.snowPull" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableSnowPull')">
                    <el-switch
                      v-model="form.snowPull.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.snowPullDesc1') }}
                      {{ $t('ticketSyncPanels.source.snowPullDesc2') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.instanceUrl')">
                    <el-input
                      v-model="form.snowPull.instanceUrl"
                      :placeholder="$t('ticketSyncPanels.source.instanceUrlPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.credentialBinding')">
                    <el-select
                      v-model="form.snowPull.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.snowCredentialPlaceholder')"
                    >
                      <el-option
                        v-for="item in snowCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.snowCredentialDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.windowMinutes')">
                    <el-input-number
                      v-model="form.snowPull.windowMinutes"
                      :min="5"
                      :max="1440"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.windowMinutesDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.windowOverlap')">
                    <el-input-number
                      v-model="form.snowPull.windowOverlapMultiplier"
                      :min="1"
                      :max="10"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.common.pageSize')">
                    <el-input-number
                      v-model="form.snowPull.pageSize"
                      :min="1"
                      :max="1000"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.overrideApplyWindow')">
                    <el-switch
                      v-model="form.snowPull.overrideApplyWindow"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.overrideApplyWindowDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.conflictPolicy')">
                    <el-select v-model="form.snowPull.conflictPolicy" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.source.snowConflictSkip')" value="skip" />
                      <el-option :label="$t('ticketSyncPanels.source.snowConflictOverwrite')" value="overwrite" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.snowConflictDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.syncWorkNotesComments')">
                    <el-switch
                      v-model="form.snowPull.commentSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.commentSyncDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.includeWorkNotes')">
                    <el-switch
                      v-model="form.snowPull.commentSync.includeWorkNotes"
                      :disabled="!form.snowPull.commentSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.includeWorkNotesDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.attachmentSync')">
                    <el-switch
                      v-model="form.snowPull.attachmentSync.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.attachmentSyncDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.attachmentSyncField')">
                    <el-input
                      v-model="form.snowPull.attachmentSync.bitableField"
                      :disabled="!form.snowPull.attachmentSync.enabled"
                      :placeholder="$t('ticketSyncPanels.source.attachmentSyncFieldPlaceholder')"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.attachmentSyncFieldDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.forceSync')">
                    <el-switch
                      v-model="form.snowPull.forceSync"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.forceSyncDesc2') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.source.ackWriteDivider') }}</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableAckWrite')">
                    <el-switch
                      v-model="form.snowPull.ackWrite.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.ackWriteDesc1') }}
                    </div>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.ackWriteDesc2') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.dryRunMode')">
                    <el-switch
                      v-model="form.snowPull.ackWrite.dryRun"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.ackDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.assignToValue')">
                    <el-input
                      v-model="form.snowPull.ackWrite.assignTo"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      :placeholder="$t('ticketSyncPanels.source.assignToPlaceholder')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.assignToDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.assignToForm')">
                    <el-select
                      v-model="form.snowPull.ackWrite.assignToIsDisplayValue"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      style="width: 100%"
                    >
                      <el-option :label="$t('ticketSyncPanels.source.assignAsSysId')" :value="false" />
                      <el-option :label="$t('ticketSyncPanels.source.assignAsDisplayName')" :value="true" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.assignToFormDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writeCredential')">
                    <el-select
                      v-model="form.snowPull.ackWrite.writeCredentialBindingId"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      filterable
                      clearable
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.writeCredentialPlaceholder')"
                    >
                      <el-option
                        v-for="item in snowWriteCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.writeCredentialDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.retryAttempts')">
                    <el-input-number
                      v-model="form.snowPull.ackWrite.retryAttempts"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      :min="0"
                      :max="5"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.retryAttemptsDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.source.reconcileDivider') }}</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableReconcile')">
                    <el-switch
                      v-model="form.snowPull.reconcile.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.reconcileDesc1') }}
                    </div>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.reconcileDesc2') }}
                      {{ $t('ticketSyncPanels.source.reconcileDesc3') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.dryRunMode')">
                    <el-switch
                      v-model="form.snowPull.reconcile.dryRun"
                      :disabled="!form.snowPull.reconcile.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.reconcileDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.candidateStatuses')">
                    <el-select
                      v-model="form.snowPull.reconcile.candidateStatuses"
                      :disabled="!form.snowPull.reconcile.enabled"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.source.candidateStatusesPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in ticketStatusOptions"
                        :key="item.value"
                        :value="item.value"
                        :label="`${item.label} (${item.value})`"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.missingStatus')">
                    <el-select
                      v-model="form.snowPull.reconcile.missingStatus"
                      :disabled="!form.snowPull.reconcile.enabled"
                      clearable
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.source.missingStatusPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in ticketStatusOptions"
                        :key="item.value"
                        :value="item.value"
                        :label="`${item.label} (${item.value})`"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.batchSize')">
                    <el-input-number
                      v-model="form.snowPull.reconcile.batchSize"
                      :disabled="!form.snowPull.reconcile.enabled"
                      :min="1"
                      :max="200"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.minAgeMinutes')">
                    <el-input-number
                      v-model="form.snowPull.reconcile.minAgeMinutes"
                      :disabled="!form.snowPull.reconcile.enabled"
                      :min="0"
                      :max="1440"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.minAgeDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.legacyEnabled')">
                    <el-switch
                      v-model="form.snowPull.reconcile.legacyEnabled"
                      :disabled="!form.snowPull.reconcile.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.legacyEnabledDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.legacyFinalStatuses')">
                    <el-select
                      v-model="form.snowPull.reconcile.legacyFinalStatuses"
                      :disabled="!form.snowPull.reconcile.enabled || !form.snowPull.reconcile.legacyEnabled"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.source.legacyFinalStatusesPlaceholder')"
                      style="width: 100%"
                    >
                      <el-option
                        v-for="item in ticketStatusOptions"
                        :key="item.value"
                        :value="item.value"
                        :label="`${item.label} (${item.value})`"
                      />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.legacyFinalStatusesDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.source.snowWritebackDivider') }}</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableWriteback')">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.snowWritebackDesc1') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.dryRunMode')">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.dryRun"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.writebackDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.standaloneFeishuApp')">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appId"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :placeholder="$t('ticketSyncPanels.source.standaloneAppPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.standaloneAppSecret')">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appSecret"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      type="password"
                      show-password
                      :placeholder="$t('ticketSyncPanels.source.standaloneAppSecretPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.targetAppToken')">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appToken"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :placeholder="$t('ticketSyncPanels.source.targetAppTokenPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.targetTableId')">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.tableId"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :placeholder="$t('ticketSyncPanels.source.targetTableIdPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.lookupMode')">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.mode"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      style="width: 100%"
                    >
                      <el-option :label="$t('ticketSyncPanels.source.lookupFieldMatch')" value="field_match" />
                      <el-option :label="$t('ticketSyncPanels.source.lookupRecordId')" value="record_id" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.lookupField')">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.bitableField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.lookupFieldPlaceholder')"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :loading="snowWritebackFieldsLoading"
                      @visible-change="handleSnowWritebackFieldSelectVisibleChange"
                    >
                      <el-option
                        v-for="item in snowWritebackFieldOptions"
                        :key="`snow-writeback-lookup-field-${item.name}`"
                        :label="item.name"
                        :value="item.name"
                      >
                        <span>{{ item.name }}</span>
                        <span v-if="item.valueTypeSuggestion !== 'text'" class="mapping-desc" style="margin-left: 8px; font-size: 12px">
                          {{ item.type }}
                        </span>
                      </el-option>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.ticketField')">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.ticketField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.ticketFieldPlaceholder')"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :loading="snowWritebackTicketFieldsLoading"
                      @visible-change="handleSnowWritebackTicketFieldSelectVisibleChange"
                    >
                      <el-option-group
                        v-for="group in snowWritebackTicketFieldGroups"
                        :key="`snow-writeback-lookup-ticket-group-${group.key}`"
                        :label="group.label"
                      >
                        <el-option
                          v-for="item in group.options"
                          :key="`snow-writeback-lookup-ticket-${item.value}`"
                          :label="item.label"
                          :value="item.value"
                        />
                      </el-option-group>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.createWhenMissing')">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.createWhenMissing"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.add')"
                      :inactive-text="$t('ticketSyncPanels.source.skip')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.createWhenMissingDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.conditionExpression')">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.condition"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      :placeholder="$t('ticketSyncPanels.source.conditionPlaceholder')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.conditionDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackFieldMapping')">
                    <div class="mb8">
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        :disabled="!form.snowPull.bitableWriteback.enabled"
                        @click="addSnowWritebackMapping"
                      >
                        {{ $t('ticketSyncPanels.source.addWritebackMapping') }}
                      </el-button>
                      <el-button
                        size="small"
                        :disabled="!form.snowPull.bitableWriteback.enabled"
                        :loading="snowWritebackFieldsLoading"
                        @click="handlePreviewSnowWritebackFields"
                      >
                        {{ $t('ticketSyncPanels.source.readSheetFields') }}
                      </el-button>
                      <span
                        v-if="snowWritebackFieldOptions.length"
                        class="mapping-desc"
                        style="margin-left: 12px"
                      >
                        {{ $t('ticketSyncPanels.source.fieldsRead', { count: snowWritebackFieldOptions.length }) }}
                      </span>
                    </div>
                    <el-table
                      v-if="form.snowPull.bitableWriteback.fieldMappings.length"
                      :data="form.snowPull.bitableWriteback.fieldMappings"
                      border
                      size="small"
                      style="margin-top: 8px"
                    >
                      <el-table-column :label="$t('ticketSyncPanels.source.sheetColumnName')" min-width="180">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.bitableField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectFieldOrInput')"
                            :disabled="!form.snowPull.bitableWriteback.enabled"
                            :loading="snowWritebackFieldsLoading"
                            @visible-change="handleSnowWritebackFieldSelectVisibleChange"
                            @change="handleSnowWritebackBitableFieldChange(scope.row, $event)"
                          >
                            <el-option
                              v-for="item in snowWritebackFieldOptions"
                              :key="`snow-writeback-field-${item.name}`"
                              :label="item.name"
                              :value="item.name"
                            >
                              <span>{{ item.name }}</span>
                              <span v-if="item.valueTypeSuggestion !== 'text'" class="mapping-desc" style="margin-left: 8px; font-size: 12px">
                                {{ item.type }}
                              </span>
                            </el-option>
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.internalField')" min-width="200">
                        <template #default="scope">
                          <span v-if="scope.row.valueType === 'attachment'" class="mapping-desc">
                            {{ $t('ticketSyncPanels.source.attachmentInternalFieldUnused') }}
                          </span>
                          <el-select
                            v-else
                            v-model="scope.row.ticketField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectInternalField')"
                            :disabled="!form.snowPull.bitableWriteback.enabled"
                            :loading="snowWritebackTicketFieldsLoading"
                            @visible-change="handleSnowWritebackTicketFieldSelectVisibleChange"
                            @change="handleSnowWritebackTicketFieldChange(scope.row, $event)"
                          >
                            <el-option-group
                              v-for="group in snowWritebackTicketFieldGroups"
                              :key="`snow-writeback-ticket-group-${group.key}`"
                              :label="group.label"
                            >
                              <el-option
                                v-for="item in group.options"
                                :key="`snow-writeback-ticket-field-${item.value}`"
                                :label="item.label"
                                :value="item.value"
                              />
                            </el-option-group>
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.valueType')" width="130">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.valueType"
                            style="width: 100%"
                            @change="scope.row.valueTypeAuto = false"
                          >
                            <el-option :label="$t('ticketSyncPanels.source.text')" value="text" />
                            <el-option :label="$t('ticketSyncPanels.source.singleSelect')" value="single_select" />
                            <el-option :label="$t('ticketSyncPanels.source.userOpenId')" value="user" />
                            <el-option :label="$t('ticketSyncPanels.source.date')" value="date" />
                            <el-option :label="$t('ticketSyncPanels.source.integerSeconds')" value="number" />
                            <el-option :label="$t('ticketSyncPanels.source.urlHyperlink')" value="url" />
                            <el-option :label="$t('ticketSyncPanels.source.attachment')" value="attachment" />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.valueMapOrEmailField')" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-if="scope.row.valueType === 'single_select'"
                            v-model="scope.row.valueMapText"
                            :placeholder="$t('ticketSyncPanels.source.valueMapPlaceholder')"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'user'"
                            v-model="scope.row.emailField"
                            :placeholder="$t('ticketSyncPanels.source.emailFieldPlaceholder')"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'url'"
                            v-model="scope.row.linkText"
                            :placeholder="$t('ticketSyncPanels.source.linkTextPlaceholder')"
                          />
                          <span v-else-if="scope.row.valueType === 'attachment'" class="mapping-desc">{{ $t('ticketSyncPanels.source.attachmentValueDesc') }}</span>
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.fillIfEmpty')" width="100" align="center">
                        <template #default="scope">
                          <el-switch
                            v-if="scope.row.valueType !== 'attachment'"
                            :model-value="scope.row.ticketField === 'resolved_at' || scope.row.fillIfEmpty"
                            @update:model-value="scope.row.fillIfEmpty = $event"
                            :disabled="scope.row.ticketField === 'resolved_at' || !form.snowPull.bitableWriteback.enabled"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.clearWhenEmpty')" width="100" align="center">
                        <template #default="scope">
                          <el-switch
                            v-if="scope.row.valueType !== 'attachment'"
                            v-model="scope.row.clearWhenEmpty"
                            :disabled="!form.snowPull.bitableWriteback.enabled"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            size="small"
                            @click="removeSnowWritebackMapping(scope.$index)"
                          >
                            {{ $t('ticketSyncPanels.common.delete') }}
                          </el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.writebackFieldMappingDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.source.moduleBackfillDivider') }}</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableBackfill')">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.snowBackfillDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.dryRunMode')">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.dryRun"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sourceAppToken')">
                    <el-input
                      v-model="form.snowPull.bitableModuleBackfill.appToken"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :placeholder="$t('ticketSyncPanels.source.fallbackBitableCommon')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sourceTableId')">
                    <el-input
                      v-model="form.snowPull.bitableModuleBackfill.tableId"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :placeholder="$t('ticketSyncPanels.source.fallbackBitableCommon')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.ticketNoLookupColumn')">
                    <el-select
                      v-model="form.snowPull.bitableModuleBackfill.ticketNoField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.ticketNoLookupPlaceholder')"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :loading="snowModuleBackfillFieldsLoading"
                      @visible-change="handleSnowModuleBackfillFieldSelectVisibleChange"
                    >
                      <el-option
                        v-for="item in snowModuleBackfillFieldOptions"
                        :key="`snow-backfill-ticketno-field-${item.name}`"
                        :label="item.name"
                        :value="item.name"
                      >
                        <span>{{ item.name }}</span>
                        <span class="mapping-desc" style="margin-left: 8px; font-size: 12px">{{ item.type }}</span>
                      </el-option>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.moduleColumn')">
                    <el-select
                      v-model="form.snowPull.bitableModuleBackfill.moduleField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.moduleColumnPlaceholder')"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :loading="snowModuleBackfillFieldsLoading"
                      @visible-change="handleSnowModuleBackfillFieldSelectVisibleChange"
                    >
                      <el-option
                        v-for="item in snowModuleBackfillFieldOptions"
                        :key="`snow-backfill-module-field-${item.name}`"
                        :label="item.name"
                        :value="item.name"
                      >
                        <span>{{ item.name }}</span>
                        <span class="mapping-desc" style="margin-left: 8px; font-size: 12px">{{ item.type }}</span>
                      </el-option>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.maxBackfillPerRun')">
                    <el-input-number
                      v-model="form.snowPull.bitableModuleBackfill.maxTicketsPerRun"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :min="0"
                      :max="500"
                      :step="10"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.maxBackfillDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.replayAssignment')">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.replayAssignment"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.replayAssignmentDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.backfillOverrideExisting')">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.overrideExisting"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillOverrideExistingDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.backfillPushAfter')">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.pushAfterBackfill"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillPushAfterDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item
                    v-for="(snowTable, snowTableIndex) in form.snowPull.tables"
                    :key="`snow-table-${snowTable.table}`"
                    :label="snowTable.table"
                  >
                    <div class="snow-table-config">
                      <el-switch
                        v-model="snowTable.enabled"
                        inline-prompt
                        :active-text="$t('ticketSyncPanels.source.pullAction')"
                        :inactive-text="$t('ticketSyncPanels.source.disabled')"
                      />
                      <el-input
                        v-model="snowTable.queryOverride"
                        type="textarea"
                        :rows="2"
                        :placeholder="$t('ticketSyncPanels.source.queryOverridePlaceholder')"
                        style="margin-top: 6px"
                      />
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        @click="openSnowMappingDialog(snowTable, snowTableIndex)"
                      >
                        {{ $t('ticketSyncPanels.source.fieldMappingSettings', { count: snowTable.fieldMappings.length }) }}
                      </el-button>
                      <span class="mapping-desc" style="margin-left: 12px"
                        >{{ $t('ticketSyncPanels.source.defaultMappingHint') }}</span
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="snowPullDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <!-- SN 拉取-字段映射设置弹窗：映射表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="snowMappingDialogVisible"
            :title="$t('ticketSyncPanels.source.snowMappingDialogTitle', { table: snowActiveMappingTable ? `（${snowActiveMappingTable.table}）` : '' })"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form label-width="150px">
              <el-form-item :label="snowActiveMappingTable?.table || $t('ticketSyncPanels.common.fieldMapping')">
                <el-table
                  :data="snowActiveMappingTable ? snowActiveMappingTable.fieldMappings : []"
                  border
                  size="small"
                >
                  <el-table-column :label="$t('ticketSyncPanels.source.snowField')" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.sourceField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        :placeholder="$t('ticketSyncPanels.source.selectSnowFieldOrInput')"
                      >
                        <el-option
                          v-for="item in snowFieldOptions"
                          :key="`snow-field-dialog-${item}`"
                          :label="item"
                          :value="item"
                        />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.source.apiField')" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.targetField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        :placeholder="$t('ticketSyncPanels.source.selectExternalField')"
                      >
                        <el-option
                          v-for="item in externalFieldModelOptions"
                          :key="`snow-target-dialog-${item.value}`"
                          :label="item.label"
                          :value="item.value"
                        />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeSnowPullFieldMapping(snowActiveMappingTableIndex, scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
                <div class="mt8">
                  <el-button
                    type="primary"
                    link
                    icon="Plus"
                    @click="addSnowPullFieldMapping(snowActiveMappingTableIndex)"
                    >{{ $t('ticketSyncPanels.source.addMapping') }}</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="snowMappingDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'sg'">
          <!-- SG 工单拉取卡片：摘要卡 + 设置弹窗形态；按 SN 拉取同模式接入公共入库链路；配置跟随页面底部"保存配置"一起保存 -->
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.source.sgPullCard') }}</span>
                <el-tag type="warning" effect="plain">{{ $t('ticketSyncPanels.source.sgPullTag') }}</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="sgPullDialogVisible = true"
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
                    v-model="form.sgPull.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                  />{{ $t('ticketSyncPanels.source.credentialBindingSummary', { status: form.sgPull.credentialBindingId ? $t('ticketSyncPanels.common.bound') : $t('ticketSyncPanels.common.notBound') }) }}{{ $t('ticketSyncPanels.source.dryRunSummary', { status: form.sgPull.dryRun ? $t('ticketSyncPanels.common.on') : $t('ticketSyncPanels.common.off') }) }}{{ $t('ticketSyncPanels.source.conflictSummary') }}
                  {{ form.sgPull.conflictPolicy === 'overwrite' ? $t('ticketSyncPanels.source.overwriteShort') : $t('ticketSyncPanels.source.yieldShort') }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.perRunLimitRetry') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.source.perRunTickets', { count: form.sgPull.maxTickets || 50 }) }}{{ $t('ticketSyncPanels.source.retrySummary', { retries: form.sgPull.maxRetries || 3, delay: form.sgPull.retryDelaySec || 2 }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.source.writebackBitable') }}</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.sgPull.bitableWriteback.enabled"
                    inline-prompt
                    :active-text="$t('ticketSyncPanels.common.on')"
                    :inactive-text="$t('ticketSyncPanels.common.off')"
                    size="small"
                  />；{{ form.sgPull.bitableWriteback.appToken ? `token ${form.sgPull.bitableWriteback.appToken.slice(0, 8)}...` : $t('ticketSyncPanels.common.notConfigured') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- SG 工单拉取设置弹窗：连接/限量/冲突/字段映射/回写收进弹窗维护 -->
          <el-dialog
            v-model="sgPullDialogVisible"
            :title="$t('ticketSyncPanels.source.sgPullDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.sgPull" label-width="160px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableSgPull')">
                    <el-switch
                      v-model="form.sgPull.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgPullDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.dryRunMode')">
                    <el-switch
                      v-model="form.sgPull.dryRun"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.otrsHost')">
                    <el-input v-model="form.sgPull.host" placeholder="helpdesk.css1983.com" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.credentialBinding')">
                    <el-select
                      v-model="form.sgPull.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.sgCredentialPlaceholder')"
                    >
                      <el-option
                        v-for="item in sgCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.conflictPolicy')">
                    <el-select v-model="form.sgPull.conflictPolicy" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.source.sgConflictSkip')" value="skip" />
                      <el-option :label="$t('ticketSyncPanels.source.sgConflictOverwrite')" value="overwrite" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.attachmentMode')">
                    <el-select v-model="form.sgPull.attachmentMode" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.source.attachmentAuto')" value="auto" />
                      <el-option :label="$t('ticketSyncPanels.source.attachmentAlwaysUpload')" value="always_upload" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.perRequestTimeout')">
                    <el-input-number v-model="form.sgPull.timeoutSec" :min="5" :max="120" style="width: 100%" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.perRunLimit')">
                    <el-input-number v-model="form.sgPull.maxTickets" :min="1" :max="500" style="width: 100%" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.windowMinutes')">
                    <div style="display: flex; gap: 8px; width: 100%">
                      <el-input-number v-model="form.sgPull.windowMinutes" :min="5" :max="1440" style="flex: 1" />
                      <el-input-number v-model="form.sgPull.windowOverlapMultiplier" :min="1" :max="10" style="flex: 1" />
                    </div>
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgWindowDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.stateFilterOptional')">
                    <el-input v-model="form.sgPull.searchStatesText" :placeholder="$t('ticketSyncPanels.source.stateFilterPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.queueFilterOptional')">
                    <el-input v-model="form.sgPull.searchQueuesText" :placeholder="$t('ticketSyncPanels.source.queueFilterPlaceholder')" />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.queueFilterDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.disableTimeWindow')">
                    <el-switch
                      v-model="form.sgPull.disableTimeWindow"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">{{ $t('ticketSyncPanels.source.disableTimeWindowDesc') }}</div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.retryBackoff')">
                    <div style="display: flex; gap: 8px; width: 100%">
                      <el-input-number v-model="form.sgPull.maxRetries" :min="1" :max="10" style="flex: 1" />
                      <el-input-number v-model="form.sgPull.retryDelaySec" :min="1" :max="30" style="flex: 1" />
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <HandlingRules :form="form.sgPull" :options="workflowStatusOptions" />
                  <el-form-item>
                    <template #label>
                      {{ $t('ticketSyncPanels.source.checkVisibility') }}
                      <HelpTip :width="380"><p>{{ $t('ticketSyncPanels.source.checkVisibilityHelp') }}</p></HelpTip>
                    </template>
                    <el-switch v-model="form.sgPull.reconcileEnabled" />
                  </el-form-item>
                  <el-form-item :label="$t('ticketSyncPanels.source.trackingLimit')">
                    <el-input-number v-model="form.sgPull.reconcileLimit" :min="1" :max="500" />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.fieldMappingOverride')">
                    <el-table :data="form.sgPull.fieldMappings" size="small" border>
                      <el-table-column :label="$t('ticketSyncPanels.source.otrsField')" width="220">
                        <template #default="{ row }">
                          <el-select
                            v-model="row.sourceField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectOtrsFieldOrInput')"
                          >
                            <el-option
                              v-for="item in sgFieldOptions"
                              :key="`sg-field-${item}`"
                              :label="item"
                              :value="item"
                            />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.internalField')" width="220">
                        <template #default="{ row }">
                          <el-select
                            v-model="row.targetField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectExternalField')"
                          >
                            <el-option
                              v-for="item in externalFieldModelOptions"
                              :key="`sg-target-field-${item.value}`"
                              :label="item.label"
                              :value="item.value"
                            />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.fieldMappingDesc')" min-width="180">
                        <template #default="{ row }">
                          <span class="switch-inline-desc__text">{{ resolveSgFieldMappingDesc(row) }}</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80">
                        <template #default="{ $index }">
                          <el-button type="danger" link @click="form.sgPull.fieldMappings.splice($index, 1)">{{ $t('ticketSyncPanels.common.delete') }}</el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="mt8">
                      <el-button
                        type="primary"
                        link
                        icon="Plus"
                        @click="form.sgPull.fieldMappings.push({ sourceField: '', targetField: '' })"
                        >{{ $t('ticketSyncPanels.source.addMapping') }}</el-button
                      >
                      <span class="switch-inline-desc__text" style="margin-left: 8px">
                        {{ $t('ticketSyncPanels.source.sgDefaultMappingHint') }}
                      </span>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackBitable')">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgWritebackDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackTargetAppToken')">
                    <el-input v-model="form.sgPull.bitableWriteback.appToken" :placeholder="$t('ticketSyncPanels.source.bitableAppTokenPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackTargetTableId')">
                    <el-input v-model="form.sgPull.bitableWriteback.tableId" :placeholder="$t('ticketSyncPanels.source.sheetIdPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackLookupMode')">
                    <el-select v-model="form.sgPull.bitableWriteback.lookup.mode" style="width: 100%">
                      <el-option :label="$t('ticketSyncPanels.source.byFieldMatch')" value="field_match" />
                      <el-option :label="$t('ticketSyncPanels.source.byRecordId')" value="record_id" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackTicketNoColumn')">
                    <el-input v-model="form.sgPull.bitableWriteback.lookup.bitableField" :placeholder="$t('ticketSyncPanels.source.writebackTicketNoColumnPlaceholder')" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackDryRun')">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.dryRun"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.createWhenMissingShort')">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.createWhenMissing"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item :label="$t('ticketSyncPanels.source.writebackFieldMapping')">
                    <div class="mb8">
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        :disabled="!form.sgPull.bitableWriteback.enabled"
                        @click="addSgWritebackMapping"
                      >
                        {{ $t('ticketSyncPanels.source.addWritebackMapping') }}
                      </el-button>
                      <el-button
                        size="small"
                        :disabled="!form.sgPull.bitableWriteback.enabled"
                        :loading="sgWritebackFieldsLoading"
                        @click="handlePreviewSgWritebackFields"
                      >
                        {{ $t('ticketSyncPanels.source.readSheetFields') }}
                      </el-button>
                      <span
                        v-if="sgWritebackFieldOptions.length"
                        class="mapping-desc"
                        style="margin-left: 12px"
                      >
                        {{ $t('ticketSyncPanels.source.fieldsRead', { count: sgWritebackFieldOptions.length }) }}
                      </span>
                    </div>
                    <el-table
                      v-if="form.sgPull.bitableWriteback.fieldMappings.length"
                      :data="form.sgPull.bitableWriteback.fieldMappings"
                      border
                      size="small"
                      style="margin-top: 8px"
                    >
                      <el-table-column :label="$t('ticketSyncPanels.source.sheetColumnName')" min-width="180">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.bitableField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectFieldOrInput')"
                            :disabled="!form.sgPull.bitableWriteback.enabled"
                            :loading="sgWritebackFieldsLoading"
                            @visible-change="handleSgWritebackFieldSelectVisibleChange"
                            @change="handleSgWritebackBitableFieldChange(scope.row, $event)"
                          >
                            <el-option
                              v-for="item in sgWritebackFieldOptions"
                              :key="`sg-writeback-field-${item.name}`"
                              :label="item.name"
                              :value="item.name"
                            >
                              <span>{{ item.name }}</span>
                              <span v-if="item.valueTypeSuggestion !== 'text'" class="mapping-desc" style="margin-left: 8px; font-size: 12px">
                                {{ item.type }}
                              </span>
                            </el-option>
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.internalField')" min-width="200">
                        <template #default="scope">
                          <span v-if="scope.row.valueType === 'attachment'" class="mapping-desc">
                            {{ $t('ticketSyncPanels.source.attachmentInternalFieldUnused') }}
                          </span>
                          <el-select
                            v-else
                            v-model="scope.row.ticketField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            :placeholder="$t('ticketSyncPanels.source.selectInternalField')"
                            :disabled="!form.sgPull.bitableWriteback.enabled"
                            :loading="snowWritebackTicketFieldsLoading"
                            @visible-change="handleSnowWritebackTicketFieldSelectVisibleChange"
                            @change="handleSnowWritebackTicketFieldChange(scope.row, $event, 'sgPull')"
                          >
                            <el-option-group
                              v-for="group in snowWritebackTicketFieldGroups"
                              :key="`sg-writeback-ticket-group-${group.key}`"
                              :label="group.label"
                            >
                              <el-option
                                v-for="item in group.options"
                                :key="`sg-writeback-ticket-field-${item.value}`"
                                :label="item.label"
                                :value="item.value"
                              />
                            </el-option-group>
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.valueType')" width="130">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.valueType"
                            style="width: 100%"
                            @change="scope.row.valueTypeAuto = false"
                          >
                            <el-option :label="$t('ticketSyncPanels.source.text')" value="text" />
                            <el-option :label="$t('ticketSyncPanels.source.singleSelect')" value="single_select" />
                            <el-option :label="$t('ticketSyncPanels.source.userOpenId')" value="user" />
                            <el-option :label="$t('ticketSyncPanels.source.date')" value="date" />
                            <el-option :label="$t('ticketSyncPanels.source.integerSeconds')" value="number" />
                            <el-option :label="$t('ticketSyncPanels.source.urlHyperlink')" value="url" />
                            <el-option :label="$t('ticketSyncPanels.source.attachment')" value="attachment" />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.valueMapOrEmailField')" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-if="scope.row.valueType === 'single_select'"
                            v-model="scope.row.valueMapText"
                            :placeholder="$t('ticketSyncPanels.source.valueMapPlaceholder')"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'user'"
                            v-model="scope.row.emailField"
                            :placeholder="$t('ticketSyncPanels.source.emailFieldPlaceholder')"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'url'"
                            v-model="scope.row.linkText"
                            :placeholder="$t('ticketSyncPanels.source.linkTextPlaceholder')"
                          />
                          <span v-else-if="scope.row.valueType === 'attachment'" class="mapping-desc">{{ $t('ticketSyncPanels.source.attachmentValueDesc') }}</span>
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.fillIfEmpty')" width="100" align="center">
                        <template #default="scope">
                          <el-switch
                            v-if="scope.row.valueType !== 'attachment'"
                            :model-value="scope.row.ticketField === 'resolved_at' || scope.row.fillIfEmpty"
                            @update:model-value="scope.row.fillIfEmpty = $event"
                            :disabled="scope.row.ticketField === 'resolved_at' || !form.sgPull.bitableWriteback.enabled"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.source.clearWhenEmpty')" width="100" align="center">
                        <template #default="scope">
                          <el-switch
                            v-if="scope.row.valueType !== 'attachment'"
                            v-model="scope.row.clearWhenEmpty"
                            :disabled="!form.sgPull.bitableWriteback.enabled"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            size="small"
                            @click="removeSgWritebackMapping(scope.$index)"
                          >{{ $t('ticketSyncPanels.common.delete') }}</el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div v-else class="mapping-desc" style="margin-top: 8px">
                      {{ $t('ticketSyncPanels.source.noMappingRows') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">{{ $t('ticketSyncPanels.source.sgModuleBackfillDivider') }}</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.enableBackfill')">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgBackfillDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.backfillDryRun')">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.dryRun"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.yes')"
                      :inactive-text="$t('ticketSyncPanels.common.no')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillDryRunDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sourceAppToken')">
                    <el-input
                      v-model="form.sgPull.bitableModuleBackfill.appToken"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :placeholder="$t('ticketSyncPanels.source.fallbackBitableCommon')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.sourceTableId')">
                    <el-input
                      v-model="form.sgPull.bitableModuleBackfill.tableId"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :placeholder="$t('ticketSyncPanels.source.fallbackBitableCommon')"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.ticketNoLookupColumn')">
                    <el-select
                      v-model="form.sgPull.bitableModuleBackfill.ticketNoField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.selectColumnOrInput')"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :loading="sgModuleBackfillFieldsLoading"
                      @visible-change="handleSgModuleBackfillFieldSelectVisibleChange"
                    >
                      <el-option
                        v-for="item in sgModuleBackfillFieldOptions"
                        :key="`sg-backfill-ticketno-field-${item.name}`"
                        :label="item.name"
                        :value="item.name"
                      >
                        <span>{{ item.name }}</span>
                        <span class="mapping-desc" style="margin-left: 8px; font-size: 12px">{{ item.type }}</span>
                      </el-option>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.moduleColumn')">
                    <el-select
                      v-model="form.sgPull.bitableModuleBackfill.moduleField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="$t('ticketSyncPanels.source.moduleColumnPlaceholder')"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :loading="sgModuleBackfillFieldsLoading"
                      @visible-change="handleSgModuleBackfillFieldSelectVisibleChange"
                    >
                      <el-option
                        v-for="item in sgModuleBackfillFieldOptions"
                        :key="`sg-backfill-module-field-${item.name}`"
                        :label="item.name"
                        :value="item.name"
                      >
                        <span>{{ item.name }}</span>
                        <span class="mapping-desc" style="margin-left: 8px; font-size: 12px">{{ item.type }}</span>
                      </el-option>
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.maxBackfillPerRun')">
                    <el-input-number
                      v-model="form.sgPull.bitableModuleBackfill.maxTicketsPerRun"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :min="0"
                      :max="500"
                      :step="10"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.maxBackfillDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.replayAssignment')">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.replayAssignment"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.sgReplayAssignmentDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.backfillOverrideExisting')">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.overrideExisting"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillOverrideExistingDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item :label="$t('ticketSyncPanels.source.backfillPushAfter')">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.pushAfterBackfill"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      :active-text="$t('ticketSyncPanels.common.on')"
                      :inactive-text="$t('ticketSyncPanels.common.off')"
                    />
                    <div class="switch-inline-desc__text">
                      {{ $t('ticketSyncPanels.source.backfillPushAfterDesc') }}
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="sgPullDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'backendLog'">
          <!-- 后端日志探查配置（AI 取证扩展）：独立读写 sys_config ticket.logPull.backendLog -->
          <BackendLogConfigCard />
  </template>
</template>

<script setup name="TicketSyncSourcePull">
  import { inject, ref } from 'vue';
  import i18n from '@/language/i18n';
import BackendLogConfigCard from '../components/BackendLogConfigCard.vue';
import HandlingRules from '../components/HandlingRules.vue';
import SnowPullAdvancedSettings from '../components/SnowPullAdvancedSettings.vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：本页签弹窗可见性状态 ===
  // 弹窗 destroy-on-close 惰性渲染，表单值仍存在共享 form 对象中，弹窗开关不丢值
  const bitableCommonDialogVisible = ref(false); // 多维表格公共配置
  const bitablePullDialogVisible = ref(false); // 飞书多维表格主动拉取
  const externalSyncBitableDialogVisible = ref(false); // 外部推送邮箱补全
  const remoteSyncDialogVisible = ref(false); // 远端同步链接
  const snowPullDialogVisible = ref(false); // ServiceNow 拉取
  const sgPullDialogVisible = ref(false); // SG 工单提取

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
    snowWriteCredentialOptions,
    sgCredentialOptions,
    loadConfig,
    loadRemoteCredentialOptions,
    loadSnowCredentialOptions,
    loadSnowWriteCredentialOptions,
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

  // === 按渠道二级分组（方案A）===
  // 分组仅做模板层重排：各组配置共享父组件 provide 的 form 上下文，底部「保存配置」统一提交；
  // v-if 懒渲染——未激活分组不挂载（ServiceNow/后端日志探查体量大，切换到才渲染，其请求顺延）；
  // 表单值全部存在共享 form 对象中，切换分组不会丢值。
  const sourceGroup = ref('feishu');
  // 二级分组选项：label 为展示文案走 i18n；value 为逻辑值（与模板 v-if 判断保持一致），禁止翻译
  const sourceGroupOptions = [
    { label: i18n.global.t('ticketSyncPanels.source.groupFeishu'), value: 'feishu' },
    { label: i18n.global.t('ticketSyncPanels.source.groupRemote'), value: 'remote' },
  { label: 'ServiceNow', value: 'snow' },
  { label: i18n.global.t('ticketSyncPanels.source.groupSg'), value: 'sg' },
  { label: i18n.global.t('ticketSyncPanels.source.groupBackendLog'), value: 'backendLog' },
  ];

  // === SG 字段映射说明列 ===
  // OTRS source 字段说明：键为页面 label / 后端合成键（逻辑值，禁止翻译）；
  // value 走 i18n 展示文案。未登记的键回退空串（用户手动输入的自由字段无预设说明）。
  const sgSourceFieldDescMap = {
    'Ticket No': 'sgFieldDesc.ticketNo',
    Title: 'sgFieldDesc.title',
    'Email Content': 'sgFieldDesc.emailContent',
    Created: 'sgFieldDesc.created',
    Queue: 'sgFieldDesc.queue',
    Site: 'sgFieldDesc.site',
    State: 'sgFieldDesc.state',
    Service: 'sgFieldDesc.service',
    Priority: 'sgFieldDesc.priority',
    Type: 'sgFieldDesc.type',
    'Service Level Agreement': 'sgFieldDesc.sla',
    'Solution Time': 'sgFieldDesc.solutionTime',
    'Solution Time Due': 'sgFieldDesc.solutionTimeDue',
    'Solution Time Countdown': 'sgFieldDesc.solutionTimeCountdown',
    'Solution Time Remaining Seconds': 'sgFieldDesc.solutionTimeRemainingSeconds',
    'Customer Email': 'sgFieldDesc.customerEmail',
    'Customer Name': 'sgFieldDesc.customerName',
    'Customer City': 'sgFieldDesc.customerCity',
    'Customer Country': 'sgFieldDesc.customerCountry',
  };

  // 内部 target 字段说明：键为模型字段名（逻辑值，禁止翻译）；value 走 i18n 展示文案。
  const sgTargetFieldDescMap = {
    ticketNo: 'sgFieldDesc.tTicketNo',
    title: 'sgFieldDesc.tTitle',
    description: 'sgFieldDesc.tDescription',
    createTime: 'sgFieldDesc.tCreateTime',
    ticketModle: 'sgFieldDesc.tTicketModle',
    ticketVender: 'sgFieldDesc.tTicketVender',
    ticketStatus: 'sgFieldDesc.tTicketStatus',
    reporterName: 'sgFieldDesc.tReporterName',
    reporterEmail: 'sgFieldDesc.tReporterEmail',
    firstLineAssigneeName: 'sgFieldDesc.tFirstLineAssigneeName',
    currentAssigneeName: 'sgFieldDesc.tCurrentAssigneeName',
    internalOwner: 'sgFieldDesc.tInternalOwner',
    customerPriority: 'sgFieldDesc.tCustomerPriority',
    internalPriority: 'sgFieldDesc.tInternalPriority',
    ticketType: 'sgFieldDesc.tTicketType',
    slaName: 'sgFieldDesc.tSlaName',
    slaDueTime: 'sgFieldDesc.tSlaDueTime',
    slaCountdown: 'sgFieldDesc.tSlaCountdown',
    slaRemainingSeconds: 'sgFieldDesc.tSlaRemainingSeconds',
  };

  /**
   * 解析 SG 字段映射行说明文案（source 与 target 双向匹配，优先 source 侧）。
   * @param {object} row 映射行（sourceField/targetField）。
   * @returns {string} 说明文案；两侧均未登记时返回空串（不占位）。
   */
  function resolveSgFieldMappingDesc(row) {
    if (!row) return '';
    const sourceKey = sgSourceFieldDescMap[String(row.sourceField || '').trim()];
    const targetKey = sgTargetFieldDescMap[String(row.targetField || '').trim()];
    if (sourceKey) return i18n.global.t(sourceKey);
    if (targetKey) return i18n.global.t(targetKey);
    return '';
  }
</script>

<style scoped>
  /* 二级分组切换条：与顶级页签视觉区分，仅卡片上方留白 */
  .source-group-bar {
    margin-bottom: 16px;
  }

  .source-group-bar :deep(.el-segmented__group) {
    display: inline-flex;
  }
</style>
