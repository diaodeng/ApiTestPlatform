<!--
  通知任务页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>工单汇总统计通知</span>
                <el-tag type="success" effect="plain">推送配置</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="summaryReportDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">启用状态</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.summaryReport.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；发送模式：{{ form.summaryReport.sendMode || '未配置' }}；数据源：
                  {{ form.summaryReport.dataSource || '未配置' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">统计窗口</div>
                <div class="card-summary-item__value">
                  窗口 {{ form.summaryReport.windowMinutes || '-' }} 分钟；结束延迟
                  {{ form.summaryReport.endDelayMinutes || 0 }} 分钟；包含已关闭：
                  {{ form.summaryReport.includeClosed ? '是' : '否' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">AI 解读</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.summaryReport.aiEnabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />；{{ form.summaryReport.aiProviderCode || '未配置 Provider' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 汇总统计通知设置弹窗：数据源/窗口/连接覆盖/AI解读/模板收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="summaryReportDialogVisible"
            title="工单汇总统计通知设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.summaryReport" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用汇总通知">
                    <el-switch
                      v-model="form.summaryReport.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="发送模式">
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
                  <el-form-item label="统计数据源">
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
                  <el-form-item label="推送渠道">
                    <el-select
                      v-model="form.summaryReport.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      placeholder="push_config/hybrid 模式使用"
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
                  <el-form-item label="应用群 chat_id">
                    <el-select
                      v-model="form.summaryReport.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="feishu_app/hybrid 模式使用"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.summaryReport.dataSource === 'local'" :xs="24" :md="12">
                  <el-form-item label="本地时间字段">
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
                          >多维表格连接与字段覆盖（数据源=多维表格时）</span
                        >
                        <span class="override-collapse__hint"
                          >连接留空时依次继承：本模块 → 多维表格公共配置 →
                          统一凭证；实际生效值见「来源与拉取」页签的连接解析预览</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="多维表格 appToken">
                            <el-input
                              v-model="form.summaryReport.appToken"
                              placeholder="飞书多维表格应用 Token"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="多维表格 tableId">
                            <el-input
                              v-model="form.summaryReport.tableId"
                              placeholder="飞书多维表格表ID"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="视图 viewId">
                            <el-input
                              v-model="form.summaryReport.viewId"
                              placeholder="可选，不填默认表视图"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="多维时间字段">
                            <el-input
                              v-model="form.summaryReport.bitableTimeField"
                              placeholder="可选，不填回退记录创建时间"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item label="状态字段">
                            <el-input
                              v-model="form.summaryReport.statusField"
                              placeholder="默认：状态"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item label="分类字段">
                            <el-input
                              v-model="form.summaryReport.categoryField"
                              placeholder="默认：分类"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :xs="24" :md="8">
                          <el-form-item label="优先级字段">
                            <el-input
                              v-model="form.summaryReport.priorityField"
                              placeholder="默认：优先级"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.summaryReport.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="分页大小">
                            <el-input-number
                              v-model="form.summaryReport.pageSize"
                              :min="1"
                              :max="500"
                              style="width: 100%"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.summaryReport.dataSource === 'bitable'" :span="24">
                          <el-form-item label="过滤条件JSON">
                            <el-input
                              v-model="form.summaryReport.filterFormula"
                              type="textarea"
                              :rows="3"
                              placeholder="可选，飞书 records/search filter JSON"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appId">
                            <el-input
                              v-model="form.summaryReport.appId"
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appSecret">
                            <el-input
                              v-model="form.summaryReport.appSecret"
                              show-password
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="窗口分钟数">
                    <el-input-number
                      v-model="form.summaryReport.windowMinutes"
                      :min="1"
                      :max="10080"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="结束延迟(分钟)">
                    <el-input-number
                      v-model="form.summaryReport.endDelayMinutes"
                      :min="0"
                      :max="1440"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="包含已关闭">
                    <el-switch
                      v-model="form.summaryReport.includeClosed"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用AI解读">
                    <el-switch
                      v-model="form.summaryReport.aiEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="AI Provider编码">
                    <el-select
                      v-model="form.summaryReport.aiProviderCode"
                      placeholder="请选择汇总解读 Provider"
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
                  <el-form-item label="AI模型">
                    <el-select
                      v-model="form.summaryReport.aiModelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="AI提示词编码">
                    <el-input
                      v-model="form.summaryReport.aiPromptCode"
                      placeholder="示例：ticket_summary_report_default"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="固定开始时间">
                    <el-input
                      v-model="form.summaryReport.startTime"
                      placeholder="可选，格式如 2026-06-10 09:00:00"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="固定结束时间">
                    <el-input
                      v-model="form.summaryReport.endTime"
                      placeholder="可选，格式如 2026-06-10 18:00:00"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="汇总模板">
                    <el-input
                      v-model="form.summaryReport.messageTemplate"
                      type="textarea"
                      :rows="6"
                      placeholder="可用变量：${data_source} ${start_time} ${end_time} ${time_field} ${total_count} ${status_summary} ${category_summary} ${priority_summary} ${ai_summary} ${now_time}"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="summaryReportDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>按人催办通知</span>
                <el-tag type="warning" effect="plain">按人和时间阈值聚合后通知</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="personReminderDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">启用状态</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.personReminder.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；发送模式：{{ form.personReminder.sendMode || '未配置' }}；数据源：
                  {{ form.personReminder.dataSource || '未配置' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">催办口径</div>
                <div class="card-summary-item__value">
                  阈值 {{ form.personReminder.thresholdMinutes || '-' }} 分钟；收件人圈定：{{ form.personReminder.circleMode === 'rule' ? '按条件圈人规则' : '按数据人员字段' }}；明细上限 {{ form.personReminder.maxRowsPerPerson || '-' }} 条/人
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">圈人规则</div>
                <div class="card-summary-item__value">
                  {{ (form.personReminder.receiverRules || []).length }} 条催办圈人规则；固定收件人 {{ (form.personReminder.receivers || []).length }} 个
                </div>
              </div>
            </div>
          </el-card>

          <!-- 按人催办设置弹窗：数据源/阈值/圈人规则/模板收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="personReminderDialogVisible"
            title="按人催办通知设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.personReminder" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用按人催办">
                    <el-switch
                      v-model="form.personReminder.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="发送模式">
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
                  <el-form-item label="统计数据源">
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
                  <el-form-item label="催办推送渠道">
                    <el-select
                      v-model="form.personReminder.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      placeholder="请选择推送配置"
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
                        <span class="override-collapse__title">连接与凭证覆盖（可选）</span>
                        <span class="override-collapse__hint"
                          >连接留空时依次继承：本模块 → 多维表格公共配置 →
                          统一凭证；实际生效值见「来源与拉取」页签的连接解析预览</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appId">
                            <el-input
                              v-model="form.personReminder.appId"
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appSecret">
                            <el-input
                              v-model="form.personReminder.appSecret"
                              show-password
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="多维表格 appToken">
                            <el-input
                              v-model="form.personReminder.appToken"
                              placeholder="飞书多维表格应用 Token"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="多维表格 tableId">
                            <el-input
                              v-model="form.personReminder.tableId"
                              placeholder="飞书多维表格表ID"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="视图 viewId">
                            <el-input
                              v-model="form.personReminder.viewId"
                              placeholder="可选，不填默认表视图"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="form.personReminder.dataSource === 'bitable'"
                          :xs="24"
                          :md="12"
                        >
                          <el-form-item label="分页大小">
                            <el-input-number
                              v-model="form.personReminder.pageSize"
                              :min="1"
                              :max="500"
                              style="width: 100%"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="form.personReminder.dataSource === 'bitable'" :span="24">
                          <el-form-item label="过滤条件JSON">
                            <el-input
                              v-model="form.personReminder.filterFormula"
                              type="textarea"
                              :rows="3"
                              placeholder="可选，飞书 records/search filter JSON"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="阈值(分钟)">
                    <el-input-number
                      v-model="form.personReminder.thresholdMinutes"
                      :min="1"
                      :max="10080"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="收件人圈定">
                    <el-radio-group v-model="form.personReminder.circleMode">
                      <el-radio value="person">按数据人员字段</el-radio>
                      <el-radio value="rule">按条件圈人规则</el-radio>
                    </el-radio-group>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="固定收件人">
                    <el-input
                      v-model="personReceiversText"
                      placeholder="邮箱或姓名，多个用英文逗号分隔；非空时催办清单整单直发这些人（优先级高于圈人规则）"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.circleMode === 'rule'" :span="24">
                  <el-form-item label="催办圈人规则">
                    <div class="mention-rule-block">
                      <div class="mention-rule-block__desc">
                        逐条超时工单按从上到下取第一条命中的规则，发给规则解析出的收件人（按邮箱私聊/推送 @）；
                        规则未命中或解析不出人的工单不发送。第一期仅支持本地数据源（本地时间字段 + 阈值圈定范围）。
                      </div>
                      <MentionRuleEditor
                        v-model="form.personReminder.receiverRules"
                        targets-title="收件人（可空，空则用兜底）"
                        fallbacks-title="兜底收件人（收件人解析为空时启用）"
                        empty-text="未配置催办规则：保持默认行为，按数据中的人员字段聚合后发给该人。"
                        :field-options="mentionFieldOptions"
                      />
                    </div>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.dataSource === 'bitable'" :xs="24" :md="12">
                  <el-form-item label="人员字段名">
                    <el-input
                      v-model="form.personReminder.personField"
                      placeholder="多维表格中的人员字段名"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.personReminder.dataSource === 'bitable'" :xs="24" :md="12">
                  <el-form-item label="时间字段名">
                    <el-input
                      v-model="form.personReminder.timeField"
                      placeholder="多维表格中的时间字段名"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else :xs="24" :md="12">
                  <el-form-item label="本地时间字段">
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
                  <el-form-item label="明细条数上限">
                    <el-input-number
                      v-model="form.personReminder.maxRowsPerPerson"
                      :min="1"
                      :max="200"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="明细行模板">
                    <el-input
                      v-model="form.personReminder.rowsMarkdownTemplate"
                      type="textarea"
                      :rows="5"
                      placeholder="可用变量：${index} ${created_at} ${ticket_no} ${detail_url} ${detail_link} ${platformDetailUrl} ${platformDetailLink}（platformDetail* 需服务端配置 WEB_BASE_URL，local 数据源生效）"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="催办消息模板">
                    <el-input
                      v-model="form.personReminder.messageTemplate"
                      type="textarea"
                      :rows="6"
                      placeholder="可用变量：${person_name} ${overdue_count} ${threshold_minutes} ${rows_markdown} ${now_time} ${email}"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="personReminderDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>工单版本登记对账</span>
                <el-tag type="warning" effect="plain">未登记提醒</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="versionCheckDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">启用状态</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.versionRegistrationCheck.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；发送模式：{{ form.versionRegistrationCheck.sendMode || '未配置' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">表格配置</div>
                <div class="card-summary-item__value">
                  {{ form.versionRegistrationCheck.spaceUrl ? '表格链接已配置' : '未配置表格链接' }}；tableId
                  {{ form.versionRegistrationCheck.tableId ? '已配置' : '未配置' }}；登记工单号字段
                  {{ form.versionRegistrationCheck.crField || '未配置' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">版本口径</div>
                <div class="card-summary-item__value">
                  {{ form.versionRegistrationCheck.versionField ? `发布版本字段 ${form.versionRegistrationCheck.versionField}` : '只做登记对比，不做版本一致性检查' }}；对比范围
                  {{ form.versionRegistrationCheck.minVersion || '不限' }} ~ {{ form.versionRegistrationCheck.maxVersion || '不限' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 版本登记对账设置弹窗：表格/字段/版本范围/模板/连接覆盖收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="versionCheckDialogVisible"
            title="工单版本登记对账设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.versionRegistrationCheck" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用版本登记对账">
                    <el-switch
                      v-model="form.versionRegistrationCheck.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="发送模式">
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
                  <el-form-item label="推送渠道">
                    <el-select
                      v-model="form.versionRegistrationCheck.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      placeholder="push_config/hybrid 模式使用"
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
                  <el-form-item label="固定收件人">
                    <el-input
                      v-model="versionCheckReceiversText"
                      placeholder="邮箱或姓名，多个用英文逗号分隔；姓名经系统用户表解析邮箱后飞书私聊"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="表格链接">
                    <el-input
                      v-model="form.versionRegistrationCheck.spaceUrl"
                      placeholder="支持多维表格 wiki 分享链接（自动解析节点 token）或 base 直链"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="数据表 tableId">
                    <el-input
                      v-model="form.versionRegistrationCheck.tableId"
                      placeholder="链接中 table= 参数，如 tblQnG5BlbSaS5Nw"
                    />
                    <HelpTip :width="460">
                      <p>对账始终按全表数据对比，忽略视图筛选：视图自带过滤会把部分登记记录滤掉，导致「表里有却报未登记」的误报。</p>
                      <p>全表数据只在后台分页拉取，消息中仅展示缺失/不一致清单。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="登记工单号字段名">
                    <el-input
                      v-model="form.versionRegistrationCheck.crField"
                      placeholder="如 CR# or IN# or Jira No.，需与表格列名完全一致"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="发布版本字段名">
                    <el-input
                      v-model="form.versionRegistrationCheck.versionField"
                      placeholder="可选，如 发布版本；留空只做登记对比，不做版本一致性检查"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="最小版本号">
                    <el-input
                      v-model="form.versionRegistrationCheck.minVersion"
                      placeholder="可选，如 1.1.1.1；只检查该版本及之后的版本（含）"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="最大版本号">
                    <el-input
                      v-model="form.versionRegistrationCheck.maxVersion"
                      placeholder="可选，如 2.0；只检查该版本及之前的版本（含）"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="分页大小">
                    <el-input-number
                      v-model="form.versionRegistrationCheck.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="对比版本列表">
                    <el-input
                      v-model="versionCheckVersionKeysText"
                      placeholder="留空对比全部启用版本；多个版本键用英文逗号分隔"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="排除工单状态">
                    <el-select
                      v-model="form.versionRegistrationCheck.excludedStatuses"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      clearable
                      placeholder="默认不过滤任何状态（含已关闭都检查）；选择后这些状态不参与对账"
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
                  <el-form-item label="消息行数上限">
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
                        <span class="override-collapse__title">连接凭证覆盖（可选）</span>
                        <span class="override-collapse__hint"
                          >留空时依次继承：多维表格公共配置 → 统一凭证</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appId">
                            <el-input
                              v-model="form.versionRegistrationCheck.appId"
                              placeholder="留空继承公共配置"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appSecret">
                            <el-input
                              v-model="form.versionRegistrationCheck.appSecret"
                              type="password"
                              show-password
                              placeholder="留空继承公共配置"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="明细行模板">
                    <el-input
                      v-model="form.versionRegistrationCheck.rowTemplate"
                      type="textarea"
                      :rows="3"
                      placeholder="可选。可用变量：${index} ${ticket_no} ${title} ${version_key} ${version_name} ${registered_version} ${status} ${assignee} ${ticket_url}"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="不一致行模板">
                    <el-input
                      v-model="form.versionRegistrationCheck.mismatchRowTemplate"
                      type="textarea"
                      :rows="3"
                      placeholder="可选，版本不一致清单每行模板；可用变量同上，${registered_version} 为表格发布版本"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="消息模板">
                    <el-input
                      v-model="form.versionRegistrationCheck.messageTemplate"
                      type="textarea"
                      :rows="6"
                      placeholder="可用变量：${now_time} ${version_keys} ${missing_count} ${rows_text} ${mismatch_count} ${mismatch_rows_text}"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="versionCheckDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>群成员同步（@ 人联系人缓存）</span>
                <el-tag effect="plain">定时任务 sync_feishu_group_members</el-tag>
              </div>
            </template>
            <el-form label-width="110px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="8">
                  <el-form-item label="启用定时同步">
                    <el-switch
                      v-model="form.groupMemberSync.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <HelpTip :width="440">
                      <p>按群列表定时拉取飞书群成员（姓名+open_id）并补齐邮箱，落到本地缓存表，</p>
                      <p>供「操作」页手动发消息的 @ 人下拉查询（支持姓名/拼音全拼/拼音首字母/邮箱模糊搜索）。</p>
                      <p>群成员变化（新人进群/退群）后需等下一次定时同步或点击「立即刷新」。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="16">
                  <el-form-item label="同步群列表">
                    <el-select
                      v-model="form.groupMemberSync.chatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="输入飞书群 chat_id 后回车，可添加多个"
                      style="width: 100%"
                    />
                    <HelpTip :width="440">
                      <p>留空时自动回退「群推送 → 优先级路由」中配置的所有群。</p>
                      <p>被回调用的飞书应用需在目标群的可见范围内。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="独立凭证">
                    <el-col :span="11">
                      <el-input
                        v-model="form.groupMemberSync.appId"
                        placeholder="App ID（留空用统一凭证）"
                      />
                    </el-col>
                    <el-col :span="12" :offset="1">
                      <el-input
                        v-model="form.groupMemberSync.appSecret"
                        type="password"
                        show-password
                        autocomplete="new-password"
                        placeholder="App Secret（留空用统一凭证）"
                      />
                    </el-col>
                    <HelpTip :width="440">
                      <p>默认使用「飞书应用凭证」统一凭证；仅在群成员同步需要用另一个应用时才填写。</p>
                      <p>独立凭证与统一凭证都留空时最终回退群推送配置的凭证。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="缓存状态">
                    <div class="member-sync-status">
                      <template v-if="memberSyncStatus.chats.length">
                        <el-tag
                          v-for="chat in memberSyncStatus.chats"
                          :key="chat.chatId"
                          class="member-sync-tag"
                          type="info"
                          effect="plain"
                        >
                          {{ chat.chatId }}：{{ chat.memberCount }}人 / {{ chat.lastSyncTime || '未同步' }}
                        </el-tag>
                      </template>
                      <span v-else class="mapping-desc">暂无缓存，请先配置群并刷新</span>
                      <span v-if="memberSyncStatus.totalMembers" class="mapping-desc">
                        共 {{ memberSyncStatus.totalMembers }} 人
                      </span>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label-width="110px">
                    <el-button :loading="memberSyncRefreshing" @click="handleRefreshGroupMembers">
                      立即刷新（按已保存配置的群列表）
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
