<!--
  统计与分类页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>统计枚举配置</span>
                <el-tag effect="plain">基础配置</el-tag>
                <HelpTip :width="440">
                  <p>统计结果不写入快照表：任务运行时按当前工单数据聚合；</p>
                  <p>同一历史区间在工单后续状态变化后可能得到不同结果。</p>
                </HelpTip>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statEnumDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">统计枚举</div>
                <div class="card-summary-item__value">
                  工单类型 {{ form.statClassification.issueTypes.length }} / 根因
                  {{ form.statClassification.rootCauseTypes.length }} / 解决方案
                  {{ form.statClassification.solutionTypes.length }} / 处理动作
                  {{ form.statClassification.resolutions.length }} / 问题模式
                  {{ form.statClassification.problemPatterns.length }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">映射与指标</div>
                <div class="card-summary-item__value">
                  外部类型映射 {{ form.externalClassificationMappings.length }} 条 / 自定义趋势指标
                  {{ (form.customTrendMetrics || []).length }} 个；枚举明细、自定义统计字段勾选、趋势指标点击右上角「设置」维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- 统计枚举配置设置弹窗：5 组枚举表 + 外部类型映射 + 趋势指标内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statEnumDialogVisible"
            title="统计枚举配置设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <div class="stat-config-grid">
              <section class="stat-config-section">
                <div class="stat-config-section__head">
                  <span>工单类型</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('issueTypes')"
                    >新增</el-button
                  >
                </div>
                <el-table :data="form.statClassification.issueTypes" border size="small">
                  <el-table-column label="编码" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" placeholder="如 system_bug" />
                    </template>
                  </el-table-column>
                  <el-table-column label="名称" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 系统Bug" />
                    </template>
                  </el-table-column>
                  <el-table-column label="是否问题" width="140">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.isProblem"
                        placeholder="可选"
                        clearable
                        style="width: 100%"
                      >
                        <el-option label="真实问题" :value="true" />
                        <el-option label="非问题" :value="false" />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                  <span>根因分类</span>
                  <el-button
                    link
                    type="primary"
                    icon="Plus"
                    @click="addStatOption('rootCauseTypes')"
                    >新增</el-button
                  >
                </div>
                <el-table :data="form.statClassification.rootCauseTypes" border size="small">
                  <el-table-column label="编码" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" placeholder="如 code_defect" />
                    </template>
                  </el-table-column>
                  <el-table-column label="名称" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 代码缺陷" />
                    </template>
                  </el-table-column>
                  <el-table-column label="备注" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.remark" placeholder="可选备注" />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                  <span>解决方式</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('solutionTypes')"
                    >新增</el-button
                  >
                </div>
                <el-table :data="form.statClassification.solutionTypes" border size="small">
                  <el-table-column label="编码" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" placeholder="如 code_fix" />
                    </template>
                  </el-table-column>
                  <el-table-column label="名称" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 代码修复" />
                    </template>
                  </el-table-column>
                  <el-table-column label="备注" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.remark" placeholder="可选备注" />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                  <span>关闭结果</span>
                  <el-button link type="primary" icon="Plus" @click="addStatOption('resolutions')"
                    >新增</el-button
                  >
                </div>
                <el-table :data="form.statClassification.resolutions" border size="small">
                  <el-table-column label="编码" min-width="160">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" placeholder="如 fixed" />
                    </template>
                  </el-table-column>
                  <el-table-column label="名称" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 已修复" />
                    </template>
                  </el-table-column>
                  <el-table-column label="是否问题" width="140">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.isProblem"
                        placeholder="可选"
                        clearable
                        style="width: 100%"
                      >
                        <el-option label="真实问题" :value="true" />
                        <el-option label="非问题" :value="false" />
                      </el-select>
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                  <span>细分问题类型</span>
                  <el-button
                    link
                    type="primary"
                    icon="Plus"
                    @click="addStatOption('problemPatterns')"
                    >新增</el-button
                  >
                </div>
                <el-table :data="form.statClassification.problemPatterns" border size="small">
                  <el-table-column label="编码" min-width="170">
                    <template #default="scope">
                      <el-input v-model="scope.row.value" placeholder="如 memory_leak" />
                    </template>
                  </el-table-column>
                  <el-table-column label="名称" min-width="190">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 内存泄露" />
                    </template>
                  </el-table-column>
                  <el-table-column label="模块Code" min-width="130">
                    <template #default="scope">
                      <el-input v-model="scope.row.moduleCode" placeholder="可选，如 coupon" />
                    </template>
                  </el-table-column>
                  <el-table-column label="工单类型" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.issueTypeId" placeholder="如 system_bug" />
                    </template>
                  </el-table-column>
                  <el-table-column label="根因" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.rootCauseType" placeholder="如 code_defect" />
                    </template>
                  </el-table-column>
                  <el-table-column label="关闭结果" min-width="150">
                    <template #default="scope">
                      <el-input v-model="scope.row.resolutionCode" placeholder="如 fixed" />
                    </template>
                  </el-table-column>
                  <el-table-column label="说明" min-width="240">
                    <template #default="scope">
                      <el-input
                        v-model="scope.row.description"
                        placeholder="用于AI判定的业务定义"
                      />
                    </template>
                  </el-table-column>
                  <el-table-column label="启用" width="90" align="center">
                    <template #default="scope">
                      <el-switch v-model="scope.row.enabled" />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                  <span>旧分类候选清单</span>
                  <el-button link type="primary" icon="Plus" @click="addCategoryCandidate">新增分类</el-button>
                </div>
                <div class="category-candidate-tip">
                  AI 分类统计与同步统一提取共用的「分类」列候选值；AI 只会从中选择，无法匹配时留空。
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
                    >暂无候选分类</span
                  >
                </div>
                <el-checkbox v-model="form.statClassification.autoExpandCategory" class="category-expand-switch">
                  AI 返回预设外分类时自动加入清单
                  <el-tooltip content="开启后，AI 分类结果不在上述清单中时会自动把该分类加入候选清单并采用；关闭时该结果按留空处理，不会写入工单。默认关闭。" placement="top">
                    <el-icon class="category-expand-help"><QuestionFilled /></el-icon>
                  </el-tooltip>
                </el-checkbox>
              </section>
            </div>
            <el-divider />
            <section class="stat-config-section stat-config-section--wide">
              <div class="stat-config-section__head"><span>允许用于自定义统计的字段</span></div>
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
                <span>外部字段工单类型映射</span
                ><el-button
                  link
                  type="primary"
                  icon="Plus"
                  @click="addExternalClassificationMapping"
                  >新增</el-button
                >
              </div>
              <el-table :data="form.externalClassificationMappings" border size="small">
                <el-table-column label="接口字段" min-width="160"
                  ><template #default="scope"
                    ><el-select
                      v-model="scope.row.sourceField"
                      filterable
                      allow-create
                      default-first-option
                      placeholder="如 externalCategory"
                      ><el-option
                        v-for="field in form.externalFieldModel.fields"
                        :key="field.fieldName"
                        :label="`${field.fieldName} - ${field.label}`"
                        :value="field.fieldName" /></el-select></template
                ></el-table-column>
                <el-table-column label="规则" width="120"
                  ><template #default="scope"
                    ><el-select v-model="scope.row.operator"
                      ><el-option label="等于" value="equals" /><el-option
                        label="包含"
                        value="contains" /><el-option label="属于" value="in" /><el-option
                        label="正则"
                        value="regex" /></el-select></template
                ></el-table-column>
                <el-table-column label="匹配值" min-width="200"
                  ><template #default="scope"
                    ><el-select
                      v-model="scope.row.matchValues"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="输入后回车"
                      style="width: 100%" /></template
                ></el-table-column>
                <el-table-column label="工单类型" min-width="170"
                  ><template #default="scope"
                    ><el-select v-model="scope.row.issueTypeId" filterable
                      ><el-option
                        v-for="item in form.statClassification.issueTypes"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value" /></el-select></template
                ></el-table-column>
                <el-table-column label="优先级" width="100"
                  ><template #default="scope"
                    ><el-input-number
                      v-model="scope.row.priority"
                      :min="0"
                      controls-position="right"
                      style="width: 100%" /></template
                ></el-table-column>
                <el-table-column label="启用" width="70"
                  ><template #default="scope"><el-switch v-model="scope.row.enabled" /></template
                ></el-table-column>
                <el-table-column label="操作" width="70"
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
                <span>自定义趋势指标</span
                ><el-button link type="primary" icon="Plus" @click="addCustomTrendMetric"
                  >新增</el-button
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
                    ><el-input v-model="metric.metricCode" placeholder="指标编码" /></el-col
                  ><el-col :span="6"
                    ><el-input v-model="metric.label" placeholder="指标名称" /></el-col
                  ><el-col :span="5"
                    ><el-select v-model="metric.overlapMode"
                      ><el-option label="允许重叠" value="allow" /><el-option
                        label="互斥"
                        value="exclusive" /></el-select></el-col
                  ><el-col :span="3"><el-switch v-model="metric.enabled" /></el-col
                  ><el-col :span="4"
                    ><el-button link type="primary" @click="addCustomTrendMetricGroup(metric)"
                      >新增分组</el-button
                    ><el-button link type="danger" @click="removeCustomTrendMetric(metricIndex)"
                      >删除</el-button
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
                      ><el-input v-model="group.groupCode" placeholder="分组编码" /></el-col
                    ><el-col :span="5"
                      ><el-input v-model="group.label" placeholder="分组名称" /></el-col
                    ><el-col :span="4"
                      ><el-select v-model="group.conditionMode"
                        ><el-option label="全部满足" value="all" /><el-option
                          label="任一满足"
                          value="any" /></el-select></el-col
                    ><el-col :span="5"
                      ><el-button link type="primary" @click="addCustomTrendMetricCondition(group)"
                        >新增条件</el-button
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
                        ><el-option label="等于" value="equals" /><el-option
                          label="包含"
                          value="contains" /><el-option label="属于" value="in" /><el-option
                          label="正则"
                          value="regex" /><el-option label="为空" value="is_empty" /><el-option
                          label="不为空"
                          value="is_not_empty" /></el-select></el-col
                    ><el-col :span="10"
                      ><el-select
                        v-if="!isCustomTrendEmptyOperator(condition.operator)"
                        v-model="condition.matchValues"
                        multiple
                        filterable
                        allow-create
                        default-first-option
                        placeholder="输入后回车"
                        style="width: 100%"
                        ><el-option
                          v-for="item in getCustomTrendConditionValueOptions(condition.sourceField)"
                          :key="item.value"
                          :label="item.label"
                          :value="item.value" /></el-select
                      ><span v-else class="text-muted">无需填写匹配值</span></el-col
                    ><el-col :span="3"
                      ><el-button
                        link
                        type="danger"
                        @click="group.conditions.splice(conditionIndex, 1)"
                        >删除</el-button
                      ></el-col
                    ></el-row
                  ></el-card
                >
              </el-card>
            </section>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="statEnumDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <!-- 统计指令默认数据源：独立端点独立保存（sys_config 键 unidata.statsCommand），不跟随页面底部「保存配置」 -->
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>话题统计指令默认数据源</span>
                <el-tag effect="plain">独立保存</el-tag>
                <HelpTip :width="440">
                  <p>仅控制话题内 @机器人 统计指令的数据源兜底（用户未说环境时使用）；</p>
                  <p>不影响 AI 分析等其他链路。清空并保存 = 不启用默认数据源兜底（恢复多数据源时提示指定）。</p>
                </HelpTip>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  :loading="statsCommandSaving"
                  @click="handleSaveStatsCommandConfig"
                >
                  保存
                </el-button>
              </div>
            </template>
            <el-form label-width="140px">
              <el-form-item label="默认数据源">
                <el-select
                  v-model="statsCommandForm.defaultSource"
                  clearable
                  filterable
                  placeholder="未配置时多数据源环境需在指令中指定"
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
                <span>当前系统工单统计方案</span>
                <el-button link type="primary" icon="Plus" @click="addCustomStatisticsProfile"
                  >新增方案</el-button
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statisticsProfilesDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">方案数量</div>
                <div class="card-summary-item__value">
                  共 {{ form.customStatisticsProfiles.length }} 个方案，启用
                  {{ form.customStatisticsProfiles.filter((profile) => profile.enabled).length }} 个
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">方案明细</div>
                <div class="card-summary-item__value">
                  {{ form.customStatisticsProfiles.map((profile) => profile.label || profile.profileCode).join('、') || '暂无方案，点击右上角「设置」新增' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 统计方案设置弹窗：方案列表（编码/时间/范围/分组/通知）收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statisticsProfilesDialogVisible"
            title="当前系统工单统计方案设置"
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
                    profile.label || profile.profileCode || `方案 ${profileIndex + 1}`
                  }}</span>
                  <el-space>
                    <el-switch v-model="profile.enabled" active-text="启用" inactive-text="停用" />
                    <el-button
                      link
                      type="danger"
                      @click="removeCustomStatisticsProfile(profileIndex)"
                      >删除</el-button
                    >
                  </el-space>
                </div>
              </template>
              <el-row :gutter="16">
                <el-col :xs="24" :md="8"
                  ><el-form-item label="方案编码"
                    ><el-input
                      v-model="profile.profileCode"
                      placeholder="如 daily_coupon_conclusion" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item label="方案名称"
                    ><el-input
                      v-model="profile.label"
                      placeholder="如 券模块今日结论统计" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item label="统计时间字段"
                    ><el-select v-model="profile.timeField" style="width: 100%"
                      ><el-option
                        v-for="field in customStatisticsTimeFields"
                        :key="field.value"
                        :label="field.label"
                        :value="field.value" /></el-select></el-form-item
                ></el-col>
                <el-col :xs="24" :md="8"
                  ><el-form-item label="时间范围"
                    ><el-select v-model="profile.timeRange.mode" style="width: 100%"
                      ><el-option label="今天（截至执行时刻）" value="today" /><el-option
                        label="昨天（完整自然日）"
                        value="yesterday" /><el-option
                        label="最近 N 天"
                        value="rolling_days" /><el-option
                        label="本周（周一开始）"
                        value="current_week" /><el-option
                        label="上周（完整自然周）"
                        value="previous_week" /><el-option
                        label="自定义固定范围"
                        value="custom" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'rolling_days'" :xs="24" :md="8"
                  ><el-form-item label="最近天数"
                    ><el-input-number
                      v-model="profile.timeRange.rollingDays"
                      :min="1"
                      :max="90"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'custom'" :xs="24" :md="8"
                  ><el-form-item label="开始时间"
                    ><el-date-picker
                      v-model="profile.timeRange.startTime"
                      type="datetime"
                      value-format="YYYY-MM-DDTHH:mm:ss"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col v-if="profile.timeRange.mode === 'custom'" :xs="24" :md="8"
                  ><el-form-item label="结束时间"
                    ><el-date-picker
                      v-model="profile.timeRange.endTime"
                      type="datetime"
                      value-format="YYYY-MM-DDTHH:mm:ss"
                      style="width: 100%" /></el-form-item
                ></el-col>
              </el-row>
              <el-divider content-position="left">统计范围</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12"
                  ><el-form-item label="项目 ID"
                    ><el-select
                      v-model="profile.scope.projectIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="输入 ID 后回车"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item label="模块 ID"
                    ><el-select
                      v-model="profile.scope.moduleIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="输入 ID 后回车"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item label="模块编码"
                    ><el-select
                      v-model="profile.scope.moduleCodes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="如 coupon，输入后回车"
                      style="width: 100%" /></el-form-item
                ></el-col>
                <el-col :xs="24" :md="12"
                  ><el-form-item label="工单类型"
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
              <el-divider content-position="left">分组规则</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="8"
                  ><el-form-item label="分组方式"
                    ><el-select v-model="profile.grouping.mode" style="width: 100%"
                      ><el-option label="按字段原值分组" value="field" /><el-option
                        label="按条件规则归类"
                        value="rules" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'field'" :xs="24" :md="8"
                  ><el-form-item label="分组字段"
                    ><el-select v-model="profile.grouping.sourceField" style="width: 100%"
                      ><el-option
                        v-for="field in customStatisticsFields"
                        :key="field.value"
                        :label="field.label"
                        :value="field.value" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'rules'" :xs="24" :md="8"
                  ><el-form-item label="重叠规则"
                    ><el-select v-model="profile.grouping.overlapMode" style="width: 100%"
                      ><el-option label="允许同时归入多个分组" value="allow" /><el-option
                        label="仅命中最高优先级分组"
                        value="exclusive" /></el-select></el-form-item
                ></el-col>
                <el-col v-if="profile.grouping.mode === 'rules'" :xs="24" :md="8"
                  ><el-form-item label="未命中"
                    ><el-switch
                      v-model="profile.grouping.includeUnmatched"
                      active-text="归入未归类"
                      inactive-text="不计入分组" /></el-form-item
                ></el-col>
              </el-row>
              <template v-if="profile.grouping.mode === 'rules'">
                <el-button
                  link
                  type="primary"
                  icon="Plus"
                  @click="addCustomStatisticsGroup(profile)"
                  >新增规则分组</el-button
                >
                <el-card
                  v-for="(group, groupIndex) in profile.grouping.groups"
                  :key="groupIndex"
                  shadow="never"
                  class="mt16"
                >
                  <el-row :gutter="12"
                    ><el-col :xs="24" :md="5"
                      ><el-input v-model="group.groupCode" placeholder="分组编码" /></el-col
                    ><el-col :xs="24" :md="5"
                      ><el-input v-model="group.label" placeholder="分组名称" /></el-col
                    ><el-col :xs="24" :md="4"
                      ><el-input-number
                        v-model="group.priority"
                        :min="0"
                        style="width: 100%" /></el-col
                    ><el-col :xs="24" :md="4"
                      ><el-select v-model="group.conditionMode" style="width: 100%"
                        ><el-option label="全部满足" value="all" /><el-option
                          label="任一满足"
                          value="any" /></el-select></el-col
                    ><el-col :xs="24" :md="6"
                      ><el-button link type="primary" @click="addCustomStatisticsCondition(group)"
                        >新增条件</el-button
                      ><el-button
                        link
                        type="danger"
                        @click="profile.grouping.groups.splice(groupIndex, 1)"
                        >删除分组</el-button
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
                        ><el-option label="等于" value="equals" /><el-option
                          label="包含"
                          value="contains" /><el-option label="属于" value="in" /><el-option
                          label="正则"
                          value="regex" /><el-option label="为空" value="is_empty" /><el-option
                          label="不为空"
                          value="is_not_empty" /></el-select></el-col
                    ><el-col :xs="24" :md="10"
                      ><el-select
                        v-if="!isCustomTrendEmptyOperator(condition.operator)"
                        v-model="condition.matchValues"
                        multiple
                        filterable
                        allow-create
                        default-first-option
                        placeholder="输入后回车"
                        style="width: 100%"
                      /><span v-else class="text-muted">无需填写匹配值</span></el-col
                    ><el-col :xs="24" :md="3"
                      ><el-button
                        link
                        type="danger"
                        @click="group.conditions.splice(conditionIndex, 1)"
                        >删除</el-button
                      ></el-col
                    ></el-row
                  >
                </el-card>
              </template>
              <el-divider content-position="left">通知</el-divider>
              <el-row :gutter="16"
                ><el-col :xs="24" :md="8"
                  ><el-form-item label="发送通知"
                    ><el-switch v-model="profile.notification.enabled" /></el-form-item></el-col
                ><el-col v-if="profile.notification.enabled" :xs="24" :md="8"
                  ><el-form-item label="发送渠道"
                    ><el-select v-model="profile.notification.sendMode" style="width: 100%"
                      ><el-option
                        v-for="item in notifySendModes"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value" /></el-select></el-form-item></el-col
                ><el-col v-if="profile.notification.enabled" :xs="24" :md="8"
                  ><el-form-item label="通知格式"
                    ><el-select v-model="profile.notification.messageFormat" style="width: 100%"
                      ><el-option label="文本模板" value="text" /><el-option
                        label="飞书卡片（飞书渠道）"
                        value="feishu_card" /></el-select></el-form-item></el-col
              ></el-row>
              <el-row v-if="profile.notification.enabled" :gutter="16"
                ><el-col v-if="profile.notification.sendMode !== 'feishu_app'" :xs="24" :md="12"
                  ><el-form-item label="推送配置"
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
                  ><el-form-item label="飞书群 chat_id"
                    ><el-select
                      v-model="profile.notification.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%" /></el-form-item></el-col
                ><el-col v-if="profile.notification.sendMode !== 'push_config'" :xs="24" :md="12"
                  ><el-form-item label="飞书 appId"
                    ><el-input v-model="profile.notification.appId" /></el-form-item></el-col
                ><el-col v-if="profile.notification.sendMode !== 'push_config'" :xs="24" :md="12"
                  ><el-form-item label="飞书 appSecret"
                    ><el-input
                      v-model="profile.notification.appSecret"
                      type="password"
                      show-password /></el-form-item></el-col
                ><el-col :span="24"
                  ><el-form-item label="消息模板"
                    ><el-input
                      v-model="profile.notification.messageTemplate"
                      type="textarea"
                      :rows="5"
                      placeholder="可用变量：${profile_label} ${start_time} ${end_time} ${time_field_label} ${total_count} ${group_summary} ${top_tickets} ${now_time}" /></el-form-item></el-col
                ><el-col :xs="24" :md="8"
                  ><el-form-item label="附带工单明细"
                    ><el-switch
                      v-model="profile.notification.includeTopTickets" /></el-form-item></el-col
                ><el-col v-if="profile.notification.includeTopTickets" :xs="24" :md="8"
                  ><el-form-item label="明细数量"
                    ><el-input-number
                      v-model="profile.notification.topTicketLimit"
                      :min="1"
                      :max="20"
                      style="width: 100%" /></el-form-item></el-col
              ></el-row>
            </el-card>
            <el-empty
              v-if="!form.customStatisticsProfiles.length"
              description="暂无统计方案，请新增后保存配置"
            />
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="statisticsProfilesDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
</template>

<script setup name="TicketSyncStatsClassify">
  import { inject, onMounted, ref } from 'vue';
  import { ElMessage } from 'element-plus';
  import { getStatsCommandConfig, saveStatsCommandConfig } from '@/api/unidata';
  import HelpTip from '@/views/ticket/components/HelpTip.vue';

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
      ElMessage.success('统计指令默认数据源已保存');
    } finally {
      statsCommandSaving.value = false;
    }
  };

  onMounted(loadStatsCommandConfig);
</script>
