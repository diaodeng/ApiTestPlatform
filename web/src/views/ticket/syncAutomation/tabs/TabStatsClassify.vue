<!--
  统计与分类页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.stats.statEnumCard') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.stats.basicConfigTag') }}</el-tag>
                <HelpTip :width="440">
                  <p>{{ $t('ticketSyncPanels.stats.statEnumTip1') }}</p>
                  <p>{{ $t('ticketSyncPanels.stats.statEnumTip2') }}</p>
                </HelpTip>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statEnumDialogVisible = true"
                >
                  {{ $t('ticketSyncPanels.common.settings') }}
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.stats.statEnums') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.stats.issueTypeCount', { count: form.statClassification.issueTypes.length }) }} / {{ $t('ticketSyncPanels.stats.rootCauseCount', { count: form.statClassification.rootCauseTypes.length }) }} / {{ $t('ticketSyncPanels.stats.solutionCount', { count: form.statClassification.solutionTypes.length }) }} / {{ $t('ticketSyncPanels.stats.resolutionCount', { count: form.statClassification.resolutions.length }) }} / {{ $t('ticketSyncPanels.stats.problemPatternCount', { count: form.statClassification.problemPatterns.length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.stats.mappingAndMetrics') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.stats.externalMappingCount', { count: form.externalClassificationMappings.length }) }}{{ $t('ticketSyncPanels.stats.trendMetricCount', { count: (form.customTrendMetrics || []).length }) }}{{ $t('ticketSyncPanels.stats.maintainViaSettings') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 统计枚举配置设置弹窗：5 组枚举表 + 外部类型映射 + 趋势指标内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statEnumDialogVisible"
            :title="$t('ticketSyncPanels.stats.statEnumDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <div class="stat-config-grid">
              <section class="stat-config-section">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.issueTypes') }}</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('issueTypes')"
                    >{{ $t('ticketSyncPanels.common.add') }}</el-button
                  >
                </div>
                <el-table :data="form.statClassification.issueTypes" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.stats.code')" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderSystemBug')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.name')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncPanels.stats.namePlaceholderSystemBug')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.isProblem')" width="140">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.isProblem"
                        :placeholder="$t('ticketSyncPanels.stats.optional')"
                        clearable
                        style="width: 100%"
                      >
                        <el-option :label="$t('ticketSyncPanels.stats.realProblem')" :value="true" />
                        <el-option :label="$t('ticketSyncPanels.stats.notProblem')" :value="false" />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeStatOption('issueTypes', scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
              </section>

              <section class="stat-config-section">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.rootCauseTypes') }}</span>
                  <el-button
                    link
                    type="primary"
                    icon="Plus"
                    @click="addStatOption('rootCauseTypes')"
                    >{{ $t('ticketSyncPanels.common.add') }}</el-button
                  >
                </div>
                <el-table :data="form.statClassification.rootCauseTypes" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.stats.code')" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderCodeDefect')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.name')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncPanels.stats.namePlaceholderCodeDefect')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.remark')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.remark" :placeholder="$t('ticketSyncPanels.stats.remarkOptional')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeStatOption('rootCauseTypes', scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
              </section>

              <section class="stat-config-section">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.solutionTypes') }}</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('solutionTypes')"
                    >{{ $t('ticketSyncPanels.common.add') }}</el-button
                  >
                </div>
                <el-table :data="form.statClassification.solutionTypes" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.stats.code')" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderCodeFix')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.name')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncPanels.stats.namePlaceholderCodeFix')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.remark')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.remark" :placeholder="$t('ticketSyncPanels.stats.remarkOptional')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeStatOption('solutionTypes', scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
              </section>

              <section class="stat-config-section">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.resolutions') }}</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('resolutions')"
                    >{{ $t('ticketSyncPanels.common.add') }}</el-button
                  >
                </div>
                <el-table :data="form.statClassification.resolutions" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.stats.code')" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderFixed')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.name')" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncPanels.stats.namePlaceholderFixed')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.isProblem')" width="140">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.isProblem"
                        :placeholder="$t('ticketSyncPanels.stats.optional')"
                        clearable
                        style="width: 100%"
                      >
                        <el-option :label="$t('ticketSyncPanels.stats.realProblem')" :value="true" />
                        <el-option :label="$t('ticketSyncPanels.stats.notProblem')" :value="false" />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeStatOption('resolutions', scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
              </section>

              <section class="stat-config-section stat-config-section--wide">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.problemPatterns') }}</span>
                  <el-button
                    link
                    type="primary"
                    icon="Plus"
                    @click="addStatOption('problemPatterns')"
                    >{{ $t('ticketSyncPanels.common.add') }}</el-button
                  >
                </div>
                <el-table :data="form.statClassification.problemPatterns" border size="small">
                  <el-table-column :label="$t('ticketSyncPanels.stats.code')" min-width="170">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderMemoryLeak')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.name')" min-width="190">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" :placeholder="$t('ticketSyncPanels.stats.namePlaceholderMemoryLeak')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.moduleCode')" min-width="130">
                    <template #default="scope">
                      <el-input v-model="scope.row.moduleCode" :placeholder="$t('ticketSyncPanels.stats.moduleCodePlaceholder')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.issueType')" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.issueTypeId" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderSystemBug')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.rootCause')" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.rootCauseType" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderCodeDefect')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.resolution')" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.resolutionCode" :placeholder="$t('ticketSyncPanels.stats.codePlaceholderFixed')" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.description')" min-width="240">
                    <template #default="scope">
                      <el-input
                        v-model="scope.row.description"
                        :placeholder="$t('ticketSyncPanels.stats.descriptionPlaceholder')"
                      />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.stats.enabled')" width="90" align="center">
                    <template #default="scope">
                      <el-switch v-model="scope.row.enabled" />
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="80" align="center">
                    <template #default="scope">
                      <el-button
                        link
                        type="danger"
                        icon="Delete"
                        @click="removeStatOption('problemPatterns', scope.$index)"
                      />
                    </template>
                  </el-table-column>
                </el-table>
              </section>

              <section class="stat-config-section stat-config-section--wide">
                <div class="stat-config-section__head">
                  <span>{{ $t('ticketSyncPanels.stats.legacyCategoryCandidates') }}</span>
                  <el-button link type="primary" icon="Plus" @click="addCategoryCandidate">{{ $t('ticketSyncPanels.stats.addCategory') }}</el-button>
                </div>
                <div class="category-candidate-tip">
                  {{ $t('ticketSyncPanels.stats.categoryCandidatesTip') }}
                </div>
                <div class="category-candidate-list">
                  <el-tag
                    v-for="(category, index) in form.statClassification.categories"
                    :key="`${category}-${index}`"
                    closable
                    class="category-candidate-tag"
                    @close="removeCategoryCandidate(index)"
                    >{{ category }}</el-tag
                  >
                  <span v-if="!(form.statClassification.categories || []).length" class="category-candidate-empty"
                    >{{ $t('ticketSyncPanels.stats.noCandidates') }}</span
                  >
                </div>
                <el-checkbox v-model="form.statClassification.autoExpandCategory" class="category-expand-switch">
                  {{ $t('ticketSyncPanels.stats.autoExpandCategory') }}
                  <el-tooltip :content="$t('ticketSyncPanels.stats.autoExpandCategoryTip')" placement="top">
                    <el-icon class="category-expand-help"><QuestionFilled /></el-icon>
                  </el-tooltip>
                </el-checkbox>
              </section>
            </div>
            <el-divider />
            <section class="stat-config-section stat-config-section--wide">
              <div class="stat-config-section__head"><span>{{ $t('ticketSyncPanels.stats.statisticFields') }}</span></div>
              <el-checkbox-group v-model="form.statisticFieldKeys">
                <el-checkbox
                  v-for="field in allStatisticFieldOptions"
                  :key="field.value"
                  :label="field.value"
                  >{{ field.label }}</el-checkbox
                >
              </el-checkbox-group>
            </section>
            <el-divider />
            <section class="stat-config-section stat-config-section--wide">
              <div class="stat-config-section__head">
                <span>{{ $t('ticketSyncPanels.stats.externalIssueTypeMapping') }}</span
                ><el-button
                  link
                  type="primary"
                  icon="Plus"
                  @click="addExternalClassificationMapping"
                  >{{ $t('ticketSyncPanels.common.add') }}</el-button
                >
              </div>
              <el-table :data="form.externalClassificationMappings" border size="small">
                <el-table-column :label="$t('ticketSyncPanels.stats.apiField')" min-width="160"
                  ><template #default="scope"
                    ><el-select
                      v-model="scope.row.sourceField"
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.stats.apiFieldPlaceholder')"
                      ><el-option
                        v-for="field in form.externalFieldModel.fields"
                        :key="field.fieldName"
                        :label="`${field.fieldName} - ${field.label}`"
                        :value="field.fieldName" /></el-select></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.stats.rule')" width="120"
                  ><template #default="scope"
                    ><el-select v-model="scope.row.operator"
                      ><el-option :label="$t('ticketSyncPanels.stats.equals')" value="equals" /><el-option
                        :label="$t('ticketSyncPanels.stats.contains')"
                        value="contains" /><el-option :label="$t('ticketSyncPanels.stats.in')" value="in" /><el-option
                        :label="$t('ticketSyncPanels.stats.regex')"
                        value="regex" /></el-select></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.stats.matchValues')" min-width="200"
                  ><template #default="scope"
                    ><el-select
                      v-model="scope.row.matchValues"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.stats.enterThenEnter')"
                      style="width: 100%" /></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.stats.issueType')" min-width="170"
                  ><template #default="scope"
                    ><el-select v-model="scope.row.issueTypeId" filterable
                      ><el-option
                        v-for="item in form.statClassification.issueTypes"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value" /></el-select></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.stats.priority')" width="100"
                  ><template #default="scope"
                    ><el-input-number
                      v-model="scope.row.priority"
                      :min="0"
                      controls-position="right"
                      style="width: 100%" /></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.stats.enabled')" width="70"
                  ><template #default="scope"><el-switch v-model="scope.row.enabled" /></template
                ></el-table-column>
                <el-table-column :label="$t('ticketSyncPanels.common.actions')" width="70"
                  ><template #default="scope"
                    ><el-button
                      link
                      type="danger"
                      icon="Delete"
                      @click="removeExternalClassificationMapping(scope.$index)" /></template
                ></el-table-column>
              </el-table>
            </section>
            <section class="stat-config-section stat-config-section--wide mt16">
              <div class="stat-config-section__head">
                <span>{{ $t('ticketSyncPanels.stats.customTrendMetrics') }}</span
                ><el-button link type="primary" icon="Plus" @click="addCustomTrendMetric"
                  >{{ $t('ticketSyncPanels.common.add') }}</el-button
                >
              </div>
              <el-card
                v-for="(metric, metricIndex) in form.customTrendMetrics"
                :key="metricIndex"
                shadow="never"
                class="mb16"
              >
                <el-row :gutter="12"
                  ><el-col :span="6"
                    ><el-input v-model="metric.metricCode" :placeholder="$t('ticketSyncPanels.stats.metricCode')" /></el-col
                  ><el-col :span="6"
                    ><el-input v-model="metric.label" :placeholder="$t('ticketSyncPanels.stats.metricName')" /></el-col
                  ><el-col :span="5"
                    ><el-select v-model="metric.overlapMode"
                      ><el-option :label="$t('ticketSyncPanels.stats.allowOverlap')" value="allow" /><el-option
                        :label="$t('ticketSyncPanels.stats.exclusive')"
                        value="exclusive" /></el-select></el-col
                  ><el-col :span="3"><el-switch v-model="metric.enabled" /></el-col
                  ><el-col :span="4"
                    ><el-button link type="primary" @click="addCustomTrendMetricGroup(metric)"
                      >{{ $t('ticketSyncPanels.stats.addGroup') }}</el-button
                    ><el-button link type="danger" @click="removeCustomTrendMetric(metricIndex)"
                      >{{ $t('ticketSyncPanels.common.delete') }}</el-button
                    ></el-col
                  ></el-row
                >
                <el-card
                  v-for="(group, groupIndex) in metric.groups"
                  :key="groupIndex"
                  shadow="never"
                  class="mt16"
                  ><el-row :gutter="8"
                    ><el-col :span="5"
                      ><el-input v-model="group.groupCode" :placeholder="$t('ticketSyncPanels.stats.groupCode')" /></el-col
                    ><el-col :span="5"
                      ><el-input v-model="group.label" :placeholder="$t('ticketSyncPanels.stats.groupName')" /></el-col
                    ><el-col :span="4"
                      ><el-select v-model="group.conditionMode"
                        ><el-option :label="$t('ticketSyncPanels.stats.allMatch')" value="all" /><el-option
                          :label="$t('ticketSyncPanels.stats.anyMatch')"
                          value="any" /></el-select></el-col
                    ><el-col :span="5"
                      ><el-button link type="primary" @click="addCustomTrendMetricCondition(group)"
                        >{{ $t('ticketSyncPanels.stats.addCondition') }}</el-button
                      ></el-col
                    ></el-row
                  ><el-row
                    v-for="(condition, conditionIndex) in group.conditions"
                    :key="conditionIndex"
                    :gutter="8"
                    class="mt16"
                    ><el-col :span="6"
                      ><el-select v-model="condition.sourceField"
                        ><el-option
                          v-for="field in statisticFieldOptions"
                          :key="field.value"
                          :label="field.label"
                          :value="field.value" /></el-select></el-col
                    ><el-col :span="5"
                      ><el-select v-model="condition.operator"
                        ><el-option :label="$t('ticketSyncPanels.stats.equals')" value="equals" /><el-option
                          :label="$t('ticketSyncPanels.stats.contains')"
                          value="contains" /><el-option :label="$t('ticketSyncPanels.stats.in')" value="in" /><el-option
                          :label="$t('ticketSyncPanels.stats.regex')"
                          value="regex" /><el-option :label="$t('ticketSyncPanels.stats.isEmpty')" value="is_empty" /><el-option
                          :label="$t('ticketSyncPanels.stats.isNotEmpty')"
                          value="is_not_empty" /></el-select></el-col
                    ><el-col :span="10"
                      ><el-select
                        v-if="!isCustomTrendEmptyOperator(condition.operator)"
                        v-model="condition.matchValues"
                        multiple
                        filterable
                        allow-create
                        default-first-option
                        :placeholder="$t('ticketSyncPanels.stats.enterThenEnter')"
                        style="width: 100%"
                        ><el-option
                          v-for="item in getCustomTrendConditionValueOptions(condition.sourceField)"
                          :key="item.value"
                          :label="item.label"
                          :value="item.value" /></el-select
                      ><span v-else class="text-muted">{{ $t('ticketSyncPanels.stats.noMatchValueNeeded') }}</span></el-col
                    ><el-col :span="3"
                      ><el-button
                        link
                        type="danger"
                        @click="group.conditions.splice(conditionIndex, 1)"
                        >{{ $t('ticketSyncPanels.common.delete') }}</el-button
                      ></el-col
                    ></el-row
                  ></el-card
                >
              </el-card>
            </section>
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="statEnumDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>

          <!-- 统计指令默认数据源：独立端点独立保存（sys_config 键 unidata.statsCommand），不跟随页面底部「保存配置」 -->
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.stats.statsCommandCard') }}</span>
                <el-tag effect="plain">{{ $t('ticketSyncPanels.stats.independentSaveTag') }}</el-tag>
                <HelpTip :width="440">
                  <p>{{ $t('ticketSyncPanels.stats.statsCommandTip1') }}</p>
                  <p>{{ $t('ticketSyncPanels.stats.statsCommandTip2') }}</p>
                </HelpTip>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  :loading="statsCommandSaving"
                  @click="handleSaveStatsCommandConfig"
                >
                  {{ $t('ticketSyncPanels.common.save') }}
                </el-button>
              </div>
            </template>
            <el-form label-width="140px">
              <el-form-item :label="$t('ticketSyncPanels.stats.defaultDataSource')">
                <el-select
                  v-model="statsCommandForm.defaultSource"
                  clearable
                  filterable
                  :placeholder="$t('ticketSyncPanels.stats.defaultDataSourcePlaceholder')"
                  style="width: 320px"
                  @visible-change="handleStatsDatasourceOptionsVisible"
                >
                  <el-option
                    v-for="item in statsDatasourceOptions"
                    :key="item.code"
                    :label="`${item.name}（${item.code}）`"
                    :value="item.code"
                  />
                </el-select>
              </el-form-item>
            </el-form>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>{{ $t('ticketSyncPanels.stats.currentProfilesCard') }}</span>
                <el-button link type="primary" icon="Plus" @click="addCustomStatisticsProfile"
                  >{{ $t('ticketSyncPanels.stats.addProfile') }}</el-button
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statisticsProfilesDialogVisible = true"
                >
                  {{ $t('ticketSyncPanels.common.settings') }}
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.stats.profileCount') }}</div>
                <div class="card-summary-item__value">
                  {{ $t('ticketSyncPanels.stats.profileCountSummary', { total: form.customStatisticsProfiles.length, enabled: form.customStatisticsProfiles.filter((profile) => profile.enabled).length }) }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">{{ $t('ticketSyncPanels.stats.profileDetails') }}</div>
                <div class="card-summary-item__value">
                  {{ form.customStatisticsProfiles.map((profile) => profile.label || profile.profileCode).join('、') || $t('ticketSyncPanels.stats.noProfilesYet') }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 统计方案设置弹窗：方案列表（编码/时间/范围/分组/通知）收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statisticsProfilesDialogVisible"
            :title="$t('ticketSyncPanels.stats.profilesDialogTitle')"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-card
              v-for="(profile, profileIndex) in form.customStatisticsProfiles"
              :key="profileIndex"
              shadow="never"
              class="mb16"
            >
              <template #header>
                <div class="sync-card-header">
                  <span>{{
                    profile.label || profile.profileCode || $t('ticketSyncPanels.stats.profileIndexName', { index: profileIndex + 1 })
                  }}</span>
                  <el-space>
                    <el-switch v-model="profile.enabled" :active-text="$t('ticketSyncPanels.stats.enabled')" :inactive-text="$t('ticketSyncPanels.stats.disabled')" />
                    <el-button
                      link
                      type="danger"
                      @click="removeCustomStatisticsProfile(profileIndex)"
                      >{{ $t('ticketSyncPanels.common.delete') }}</el-button
                    >
                  </el-space>
                </div>
              </template>
              <el-row :gutter="16">
                <el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.profileCode')"
                    ><el-input
                      v-model="profile.profileCode"
                      :placeholder="$t('ticketSyncPanels.stats.profileCodePlaceholder')" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.profileName')"
                    ><el-input
                      v-model="profile.label"
                      :placeholder="$t('ticketSyncPanels.stats.profileNamePlaceholder')" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.statTimeField')"
                    ><el-select v-model="profile.timeField" style="width: 100%"
                      ><el-option
                        v-for="field in customStatisticsTimeFields"
                        :key="field.value"
                        :label="field.label"
                        :value="field.value" /></el-select></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.timeRange')"
                    ><el-select v-model="profile.timeRange.mode" style="width: 100%"
                      ><el-option :label="$t('ticketSyncPanels.stats.timeRangeToday')" value="today" /><el-option
                        :label="$t('ticketSyncPanels.stats.timeRangeYesterday')"
                        value="yesterday" /><el-option
                        :label="$t('ticketSyncPanels.stats.timeRangeRollingDays')"
                        value="rolling_days" /><el-option
                        :label="$t('ticketSyncPanels.stats.timeRangeCurrentWeek')"
                        value="current_week" /><el-option
                        :label="$t('ticketSyncPanels.stats.timeRangePreviousWeek')"
                        value="previous_week" /><el-option
                        :label="$t('ticketSyncPanels.stats.timeRangeCustom')"
                        value="custom" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'rolling_days'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.rollingDays')"
                    ><el-input-number
                      v-model="profile.timeRange.rollingDays"
                      :min="1"
                      :max="90"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'custom'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.common.startTime')"
                    ><el-date-picker
                      v-model="profile.timeRange.startTime"
                      type="datetime"
                      value-format="YYYY-MM-DDTHH:mm:ss"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'custom'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.common.endTime')"
                    ><el-date-picker
                      v-model="profile.timeRange.endTime"
                      type="datetime"
                      value-format="YYYY-MM-DDTHH:mm:ss"
                      style="width: 100%" /></el-form-item
                ></el-col>
              </el-row>
              <el-divider content-position="left">{{ $t('ticketSyncPanels.stats.statScope') }}</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.projectIds')"
                    ><el-select
                      v-model="profile.scope.projectIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.stats.enterIdThenEnter')"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.moduleIds')"
                    ><el-select
                      v-model="profile.scope.moduleIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.stats.enterIdThenEnter')"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.moduleCodes')"
                    ><el-select
                      v-model="profile.scope.moduleCodes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :placeholder="$t('ticketSyncPanels.stats.moduleCodesPlaceholder')"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.issueType')"
                    ><el-select
                      v-model="profile.scope.issueTypeIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      ><el-option
                        v-for="item in form.statClassification.issueTypes"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value" /></el-select></el-form-item
                ></el-col>
              </el-row>
              <el-divider content-position="left">{{ $t('ticketSyncPanels.stats.groupingRules') }}</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.groupingMode')"
                    ><el-select v-model="profile.grouping.mode" style="width: 100%"
                      ><el-option :label="$t('ticketSyncPanels.stats.groupByField')" value="field" /><el-option
                        :label="$t('ticketSyncPanels.stats.groupByRules')"
                        value="rules" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'field'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.groupField')"
                    ><el-select v-model="profile.grouping.sourceField" style="width: 100%"
                      ><el-option
                        v-for="field in customStatisticsFields"
                        :key="field.value"
                        :label="field.label"
                        :value="field.value" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'rules'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.overlapRules')"
                    ><el-select v-model="profile.grouping.overlapMode" style="width: 100%"
                      ><el-option :label="$t('ticketSyncPanels.stats.allowMultipleGroups')" value="allow" /><el-option
                        :label="$t('ticketSyncPanels.stats.onlyHighestPriority')"
                        value="exclusive" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'rules'" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.noMatchAction')"
                    ><el-switch
                      v-model="profile.grouping.includeUnmatched"
                      :active-text="$t('ticketSyncPanels.stats.includeUncategorized')"
                      :inactive-text="$t('ticketSyncPanels.stats.excludeFromGroups')" /></el-form-item
                ></el-col>
              </el-row>
              <template v-if="profile.grouping.mode === 'rules'">
                <el-button
                  link
                  type="primary"
                  icon="Plus"
                  @click="addCustomStatisticsGroup(profile)"
                  >{{ $t('ticketSyncPanels.stats.addRuleGroup') }}</el-button
                >
                <el-card
                  v-for="(group, groupIndex) in profile.grouping.groups"
                  :key="groupIndex"
                  shadow="never"
                  class="mt16"
                >
                  <el-row :gutter="12"
                    ><el-col :xs="24" :md="5"
                      ><el-input v-model="group.groupCode" :placeholder="$t('ticketSyncPanels.stats.groupCode')" /></el-col
                    ><el-col :xs="24" :md="5"
                      ><el-input v-model="group.label" :placeholder="$t('ticketSyncPanels.stats.groupName')" /></el-col
                    ><el-col :xs="24" :md="4"
                      ><el-input-number
                        v-model="group.priority"
                        :min="0"
                        style="width: 100%" /></el-col
                    ><el-col :xs="24" :md="4"
                      ><el-select v-model="group.conditionMode" style="width: 100%"
                        ><el-option :label="$t('ticketSyncPanels.stats.allMatch')" value="all" /><el-option
                          :label="$t('ticketSyncPanels.stats.anyMatch')"
                          value="any" /></el-select></el-col
                    ><el-col :xs="24" :md="6"
                      ><el-button link type="primary" @click="addCustomStatisticsCondition(group)"
                        >{{ $t('ticketSyncPanels.stats.addCondition') }}</el-button
                      ><el-button
                        link
                        type="danger"
                        @click="profile.grouping.groups.splice(groupIndex, 1)"
                        >{{ $t('ticketSyncPanels.stats.deleteGroup') }}</el-button
                      ></el-col
                    ></el-row
                  >
                  <el-row
                    v-for="(condition, conditionIndex) in group.conditions"
                    :key="conditionIndex"
                    :gutter="12"
                    class="mt16"
                    ><el-col :xs="24" :md="6"
                      ><el-select v-model="condition.sourceField" style="width: 100%"
                        ><el-option
                          v-for="field in customStatisticsFields"
                          :key="field.value"
                          :label="field.label"
                          :value="field.value" /></el-select></el-col
                    ><el-col :xs="24" :md="5"
                      ><el-select v-model="condition.operator" style="width: 100%"
                        ><el-option :label="$t('ticketSyncPanels.stats.equals')" value="equals" /><el-option
                          :label="$t('ticketSyncPanels.stats.contains')"
                          value="contains" /><el-option :label="$t('ticketSyncPanels.stats.in')" value="in" /><el-option
                          :label="$t('ticketSyncPanels.stats.regex')"
                          value="regex" /><el-option :label="$t('ticketSyncPanels.stats.isEmpty')" value="is_empty" /><el-option
                          :label="$t('ticketSyncPanels.stats.isNotEmpty')"
                          value="is_not_empty" /></el-select></el-col
                    ><el-col :xs="24" :md="10"
                      ><el-select
                        v-if="!isCustomTrendEmptyOperator(condition.operator)"
                        v-model="condition.matchValues"
                        multiple
                        filterable
                        allow-create
                        default-first-option
                        :placeholder="$t('ticketSyncPanels.stats.enterThenEnter')"
                        style="width: 100%"
                      /><span v-else class="text-muted">{{ $t('ticketSyncPanels.stats.noMatchValueNeeded') }}</span></el-col
                    ><el-col :xs="24" :md="3"
                      ><el-button
                        link
                        type="danger"
                        @click="group.conditions.splice(conditionIndex, 1)"
                        >{{ $t('ticketSyncPanels.common.delete') }}</el-button
                      ></el-col
                    ></el-row
                  >
                </el-card>
              </template>
              <el-divider content-position="left">{{ $t('ticketSyncPanels.stats.notification') }}</el-divider>
              <el-row :gutter="16"
                ><el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.operations.sendNotification')"
                    ><el-switch v-model="profile.notification.enabled" /></el-form-item></el-col
                ><el-col v-if="profile.notification.enabled" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.sendChannel')"
                    ><el-select v-model="profile.notification.sendMode" style="width: 100%"
                      ><el-option
                        v-for="item in notifySendModes"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value" /></el-select></el-form-item></el-col
                ><el-col v-if="profile.notification.enabled" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.notifyFormat')"
                    ><el-select v-model="profile.notification.messageFormat" style="width: 100%"
                      ><el-option :label="$t('ticketSyncPanels.stats.textTemplate')" value="text" /><el-option
                        :label="$t('ticketSyncPanels.stats.feishuCardTemplate')"
                        value="feishu_card" /></el-select></el-form-item></el-col
              ></el-row>
              <el-row v-if="profile.notification.enabled" :gutter="16"
                ><el-col v-if="profile.notification.sendMode !== 'feishu_app'" :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.notify.pushConfigLabel')"
                    ><el-select
                      v-model="profile.notification.pushIds"
                      multiple
                      filterable
                      style="width: 100%"
                      ><el-option
                        v-for="item in pushOptions"
                        :key="item.pushId || item.value"
                        :label="item.pushName || item.label || item.name"
                        :value="item.pushId || item.value" /></el-select></el-form-item></el-col
                ><el-col v-if="profile.notification.sendMode !== 'push_config'" :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.feishuChatIds')"
                    ><el-select
                      v-model="profile.notification.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%" /></el-form-item></el-col
                ><el-col v-if="profile.notification.sendMode !== 'push_config'" :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.notify.feishuAppId')"
                    ><el-input v-model="profile.notification.appId" /></el-form-item></el-col
                ><el-col v-if="profile.notification.sendMode !== 'push_config'" :xs="24" :md="12"
                  ><el-form-item :label="$t('ticketSyncPanels.notify.feishuAppSecret')"
                    ><el-input
                      v-model="profile.notification.appSecret"
                      type="password"
                      show-password /></el-form-item></el-col
                ><el-col :span="24"
                  ><el-form-item :label="$t('ticketSyncPanels.notify.messageTemplate')"
                    ><el-input
                      v-model="profile.notification.messageTemplate"
                      type="textarea"
                      :rows="5"
                      :placeholder="$t('ticketSyncPanels.stats.notificationTemplatePlaceholder')" /></el-form-item></el-col
                ><el-col :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.includeTopTickets')"
                    ><el-switch
                      v-model="profile.notification.includeTopTickets" /></el-form-item></el-col
                ><el-col v-if="profile.notification.includeTopTickets" :xs="24" :md="8"
                  ><el-form-item :label="$t('ticketSyncPanels.stats.topTicketLimit')"
                    ><el-input-number
                      v-model="profile.notification.topTicketLimit"
                      :min="1"
                      :max="20"
                      style="width: 100%" /></el-form-item></el-col
              ></el-row>
            </el-card>
            <el-empty
              v-if="!form.customStatisticsProfiles.length"
              :description="$t('ticketSyncPanels.stats.noProfilesAddFirst')"
            />
            <template #footer>
              <span class="config-dialog__tip">{{ $t('ticketSyncPanels.common.saveWithBottomBar') }}</span>
              <el-button type="primary" @click="statisticsProfilesDialogVisible = false">{{ $t('ticketSyncPanels.common.done') }}</el-button>
            </template>
          </el-dialog>
</template>

<script setup name="TicketSyncStatsClassify">
  import { inject, onMounted, ref } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { ElMessage } from 'element-plus';
  import { getStatsCommandConfig, saveStatsCommandConfig } from '@/api/unidata';
  import HelpTip from '@/views/ticket/components/HelpTip.vue';

  // i18n：script 内提示文案使用 t() 取当前语言翻译
  const { t } = useI18n();

  // === 配置卡片收敛（摘要卡 + 设置弹窗）：本页签弹窗可见性状态 ===
  // 弹窗 destroy-on-close 惰性渲染，表单值仍存在共享 form 对象中，弹窗开关不丢值
  const statisticsProfilesDialogVisible = ref(false); // 当前系统工单统计方案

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

  // ===================== 统计指令默认数据源（独立端点独立保存，不混入页面主配置 payload） =====================
  // 配置键 unidata.statsCommand（sys_config），作用域仅话题统计指令数据源兜底
  const statsCommandForm = ref({ defaultSource: '' });
  const statsCommandSaving = ref(false);
  const statsCommandLoaded = ref(false);
  const statsDatasourceOptions = ref([]);

  // 读取配置与数据源选项（进入页签首次渲染时拉取；失败不打断页面主配置加载）
  const loadStatsCommandConfig = async () => {
    try {
      const res = await getStatsCommandConfig();
      statsCommandForm.value.defaultSource = String(res?.data?.defaultSource || '');
      statsCommandLoaded.value = true;
    } catch (error) {
      // 读取失败静默：该配置是兜底增强项，不阻塞页签其余功能
      console.warn('统计指令默认数据源配置读取失败', error);
    }
  };

  // 数据源下拉首次展开时懒加载启用选项（与大数据查询页同源接口）
  const handleStatsDatasourceOptionsVisible = async (visible) => {
    if (!visible || statsDatasourceOptions.value.length) return;
    try {
      const { listDatasourceOptions } = await import('@/api/unidata');
      const res = await listDatasourceOptions();
      statsDatasourceOptions.value = res?.data || [];
    } catch (error) {
      console.warn('数据源选项加载失败', error);
    }
  };

  // 独立保存：不经过父组件 handleSave 的整 dict 重建链路，避免收编遗漏清键风险
  const handleSaveStatsCommandConfig = async () => {
    statsCommandSaving.value = true;
    try {
      await saveStatsCommandConfig({ defaultSource: statsCommandForm.value.defaultSource || '' });
      ElMessage.success(t('ticketSyncPanels.stats.statsCommandSaved'));
    } finally {
      statsCommandSaving.value = false;
    }
  };

  onMounted(loadStatsCommandConfig);
</script>
