<!--
  入库流程页签（三期拆分自 index.vue）：
  - 本组件只承接该页签的模板与交互，状态与方法统一由父组件 provide（见 index.vue 的 syncAutomationCtx）
  - 模板内容从 index.vue 原样搬运，标识符经 inject 后按名解构，行为与拆分前一致
-->
<template>
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>⓪ 自动化关注范围</span>
                <el-tag type="warning" effect="plain"
                  >范围外只同步与映射，不调用 AI 或自动群推送</el-tag
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="scopeDialogVisible = true"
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
                    v-model="form.automationScope.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">范围条件</div>
                <div class="card-summary-item__value">
                  模块 ID {{ (form.automationScope.moduleIds || []).length }} 个 / 模块 Code
                  {{ (form.automationScope.moduleCodes || []).length }} 个 / 名称关键字
                  {{ (form.automationScope.moduleNameIncludes || []).length }} 个；任一命中即进入范围，统计默认跟随：<el-switch
                    v-model="form.automationScope.applyToStatisticsDefault"
                    :disabled="!form.automationScope.enabled"
                    inline-prompt
                    active-text="是"
                    inactive-text="否"
                    size="small"
                  />
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⓪ 关注范围设置弹窗：条件配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="scopeDialogVisible"
            title="⓪ 自动化关注范围设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.automationScope" label-width="180px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="8">
                  <el-form-item label="启用关注范围">
                    <el-switch
                      v-model="form.automationScope.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="8">
                  <el-form-item label="统计默认仅关注范围">
                    <el-switch
                      v-model="form.automationScope.applyToStatisticsDefault"
                      :disabled="!form.automationScope.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="精确模块 ID">
                    <el-select
                      v-model="form.automationScope.moduleIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="可选；输入系统模块 ID 后按 Enter 添加"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="精确模块 Code">
                    <el-select
                      v-model="form.automationScope.moduleCodes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="可选；输入系统模块 Code 后按 Enter 添加"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="模块名称包含关键字">
                    <el-select
                      v-model="form.automationScope.moduleNameIncludes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="例如 POS、收银；模块名称命中任一关键字即进入关注范围"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="判定顺序">
                    <div class="mapping-desc">
                      模块 ID、模块 Code、模块名称关键字任一命中即进入范围；启用后未填写任何条件时不限制
                      <HelpTip :width="480">
                        <p>范围外仍会同步原始数据、字段映射、模块/状态更新和外部规则分类；</p>
                        <p>翻译、AI 提取、AI 分类、自动拉日志/AI 分析、向量刷新和自动群推送都会跳过。</p>
                        <p>现有群推送条件保持原样，仅对范围内工单继续判断。</p>
                      </HelpTip>
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="scopeDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
            <div class="sync-card-header">
              <span>场景 × 步骤 开关总表</span>
              <el-tag type="danger" effect="plain"
                >所有场景开关集中在此，下方步骤卡片只维护参数</el-tag
              >
              <HelpTip :width="480">
                <p>总闸门在上方「自动化关注范围」：范围外工单仅执行同步与映射，下表所有开关都不会生效。</p>
                <p>
                  场景含义：外部推送=第三方系统直推；远端拉取=内网定时拉取公网工单；多维表格拉取=飞书多维表格定时拉取；手动创建=页面手工新增工单。
                </p>
                <p>定时任务参数中指定的 automation 配置优先于本表。</p>
              </HelpTip>
            </div>
          </template>
          <el-table :data="sceneMatrixRows" border size="small" class="scene-matrix-table mt8">
              <el-table-column label="步骤（按执行顺序）" min-width="240">
                <template #default="{ row }">
                  <div class="scene-matrix-step">
                    <span>{{ row.label }}</span>
                    <el-switch
                      v-if="row.master"
                      v-model="form[row.section][row.master]"
                      size="small"
                      inline-prompt
                      active-text="总开关开"
                      inactive-text="总开关关"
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
                    active-text="开"
                    inactive-text="关"
                  />
                </template>
              </el-table-column>
            </el-table>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>① 字段识别与映射</span>
                <el-tag effect="plain">入库后先按规则识别归属；按文本匹配，找不到则保留原值</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="mappingDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">正则识别规则</div>
                <div class="card-summary-item__value">
                  POS / SCO / 版本号 三组正则，从工单文本提取编号与版本
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">映射配置</div>
                <div class="card-summary-item__value">
                  {{ mappingSections.length }} 组映射（项目 / 模块 / 商家 / 门店 / 状态 /
                  处理人），三方直推与内网拉取共用
                </div>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>①.5 工单→人员映射</span>
                <el-tag type="warning" effect="plain">外部未带人时按规则补位当前处理人/一线/内部负责人</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="assignmentDialogVisible = true"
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
                    v-model="form.ticketAssignments.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">映射规则</div>
                <div class="card-summary-item__value">
                  {{ form.ticketAssignments.rules.length }} 条条件补位规则；通知开关、独立通知群、通知模板与规则明细点击右上角「设置」维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- ①.5 人员映射设置弹窗：规则表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="assignmentDialogVisible"
            title="①.5 工单→人员映射设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.ticketAssignments" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用工单人员映射">
                    <el-switch
                      v-model="form.ticketAssignments.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      条件与群推送推送条件同语法（module_name/status 等工单字段）；首条命中即停；
                      外部载荷已带人员的角色不会被规则覆盖
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="分派通知">
                    <el-switch
                      v-model="form.ticketAssignments.notifyOnAssign"
                      :disabled="!form.ticketAssignments.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      分派实际生效（新建或人员变化）时在飞书会话 @ 对应人；同一工单同一人员组合只通知一次
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="无话题时新建话题">
                    <el-switch
                      v-model="form.ticketAssignments.createThreadIfMissing"
                      :disabled="!form.ticketAssignments.notifyOnAssign"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      开：无话题锚点时先按现有群推送路由发工单信息消息建话题再回帖 @；关：无话题不发通知
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="独立通知群">
                    <el-select
                      v-model="form.ticketAssignments.notificationChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      clearable
                      style="width: 100%"
                      placeholder="留空走现有群推送路由选群；填写则直接发到这些群"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="通知模板">
                    <el-input
                      v-model="form.ticketAssignments.template"
                      type="textarea"
                      :rows="2"
                      placeholder="留空用内置默认；变量：{ticketNo} {title} {ruleName} {mentions}（@标签），模板未带 @ 时自动追加到末尾"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="映射规则">
                    <el-table :data="form.ticketAssignments.rules" border size="small">
                      <el-table-column label="规则名" width="120">
                        <template #default="scope">
                          <el-input v-model="scope.row.name" placeholder="选填" />
                        </template>
                      </el-table-column>
                      <el-table-column min-width="220">
                        <template #header>
                          <span>工单条件</span>
                          <el-tooltip placement="top" :persistent="false">
                            <template #content>
                              <div class="condition-help-tip">
                                <p>条件可用变量分三层，注意区分映射前/后口径：</p>
                                <p>1）常用工单字段（映射后识别值）：module_name、module_id、module_code、project_name、merchant_name、status、title、description、reporter_name、internal_priority、severity 等；识别失败时回退外部原始值；</p>
                                <p>2）外部字段映射快照键（映射前原始值）：拉取任务字段映射的 targetField 名，如 ticketVender、ticketStore、location；</p>
                                <p>3）⚠️ merchant_name 是映射后的商家名，ticketVender 是外部原始商家字段，二者不同；</p>
                                <p>语法：== != &gt; &lt; &gt;= &lt;=、and/or/not、in ['a','b']、has(字段)、contains(字段,'关键字')；示例：module_name == '支付'、ticketStore in ['A','B']、contains(title,'退款')；留空匹配全部，首条命中即停。</p>
                              </div>
                            </template>
                            <el-icon class="condition-help-icon"><QuestionFilled /></el-icon>
                          </el-tooltip>
                        </template>
                        <template #default="scope">
                          <el-input
                            v-model="scope.row.condition"
                            placeholder="如 module_name == '支付'；留空匹配全部工单"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column width="160">
                        <template #header>
                          <span>状态槽位</span>
                          <el-tooltip placement="top" :persistent="false">
                            <template #content>
                              <div class="condition-help-tip">
                                <p>可选：命中规则时把工单状态置为该状态码，优先于状态映射（statusMappings）结果；</p>
                                <p>留空则状态走原映射逻辑不动；支持扩展状态码（可手动输入，如 handle_one）；</p>
                                <p>典型用法：条件 current_assignee_name == ''（SN 用户返回后 Assigned to 清空）→ 状态置待一线处理 + 当前处理人槽位补一线人员。</p>
                              </div>
                            </template>
                            <el-icon class="condition-help-icon"><QuestionFilled /></el-icon>
                          </el-tooltip>
                        </template>
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.status"
                            placeholder="留空不改状态"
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
                              <el-radio-button value="user">人员库</el-radio-button>
                              <el-radio-button value="email">邮箱</el-radio-button>
                              <el-radio-button value="pool">人员池</el-radio-button>
                            </el-radio-group>
                            <UserSelect
                              v-if="scope.row[role.key].mode === 'user'"
                              v-model="scope.row[role.key].userId"
                              style="width: 100%; margin-top: 4px"
                              placeholder="选择系统用户"
                            />
                            <el-input
                              v-else-if="scope.row[role.key].mode === 'email'"
                              v-model="scope.row[role.key].email"
                              placeholder="人员邮箱（飞书圈人按邮箱匹配）"
                              style="margin-top: 4px"
                            />
                            <!-- 人员池（负载均衡）：多选成员 + 阈值/cap/兜底人紧凑配置 -->
                            <div v-else class="assignment-pool-slot">
                              <UserSelect
                                v-model="scope.row[role.key].poolMembers"
                                multiple
                                style="width: 100%; margin-top: 4px"
                                placeholder="选择池成员（系统用户，多选）"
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
                                <span class="assignment-pool-label">低阈值</span>
                                <el-input-number
                                  v-model="scope.row[role.key].highThreshold"
                                  :min="0"
                                  :max="999"
                                  size="small"
                                  controls-position="right"
                                  style="width: 90px"
                                />
                                <span class="assignment-pool-label">高阈值</span>
                                <el-input-number
                                  v-model="scope.row[role.key].cap"
                                  :min="0"
                                  :max="999"
                                  size="small"
                                  controls-position="right"
                                  style="width: 90px"
                                />
                                <span class="assignment-pool-label">手上限</span>
                              </div>
                              <div class="assignment-pool-row">
                                <el-input
                                  v-model="scope.row[role.key].nonTerminalStatusesText"
                                  size="small"
                                  placeholder="非终态清单，逗号分隔（留空=pending,processing,wait_user,wait_dev,wait_release,wait_verify）"
                                />
                              </div>
                              <div class="assignment-pool-row">
                                <span class="assignment-pool-label">兜底人：</span>
                                <el-radio-group
                                  v-model="scope.row[role.key].fallback.mode"
                                  size="small"
                                >
                                  <el-radio-button value="user">人员库</el-radio-button>
                                  <el-radio-button value="email">邮箱</el-radio-button>
                                </el-radio-group>
                                <UserSelect
                                  v-if="scope.row[role.key].fallback.mode === 'user'"
                                  v-model="scope.row[role.key].fallback.userId"
                                  size="small"
                                  style="width: 140px"
                                  placeholder="兜底人"
                                />
                                <el-input
                                  v-else
                                  v-model="scope.row[role.key].fallback.email"
                                  size="small"
                                  style="width: 170px"
                                  placeholder="兜底人邮箱"
                                />
                              </div>
                              <div class="assignment-pool-hint">
                                按池成员当前待处理工单数分层随机：优先低于低阈值→次选低于高阈值→再随机；
                                手上限&gt;0 时达上限者退出选人、全员达上限走兜底人（0=不限）
                              </div>
                            </div>
                          </div>
                        </template>
                      </el-table-column>
                      <el-table-column label="操作" width="80" align="center">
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
                        >新增规则</el-button
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="assignmentDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>①.6 工单字段归属规则</span>
                <el-tag type="warning" effect="plain">条件命中直接写项目/模块/门店，优先于关键词映射</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="openFieldRuleDialog"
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
                    v-model="form.ticketFieldRules.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">归属规则</div>
                <div class="card-summary-item__value">
                  {{ form.ticketFieldRules.rules.length }} 条条件归属规则；规则明细（条件 → 项目/模块/门店）点击右上角「设置」维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- ①.6 字段归属规则设置弹窗：规则表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="fieldRuleDialogVisible"
            title="①.6 工单字段归属规则设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.ticketFieldRules" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用字段归属规则">
                    <el-switch
                      v-model="form.ticketFieldRules.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      条件与推送条件同语法，可引用 fieldMappings 映射后的外部字段名（如 ticketVender/ticketStore）；
                      首条命中即停，未命中走下方关键词映射链兜底
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="归属规则">
                    <el-table :data="form.ticketFieldRules.rules" border size="small">
                      <el-table-column label="规则名" width="120">
                        <template #default="scope">
                          <el-input v-model="scope.row.name" placeholder="选填" />
                        </template>
                      </el-table-column>
                      <el-table-column label="工单条件" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-model="scope.row.condition"
                            placeholder="如 contains(ticketVender, '7-Eleven') and contains(reporter_name, 'SEHK')"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column label="项目" width="180">
                        <template #default="scope">
                          <!-- 项目字典量较大，用虚拟滚动 select-v2（支持 filterable+allow-create），避免每行挂载全量 option -->
                          <el-select-v2
                            v-model="scope.row.projectId"
                            :options="fieldRuleProjectOptions"
                            filterable
                            allow-create
                            default-first-option
                            clearable
                            placeholder="不写"
                            style="width: 100%"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column label="模块" width="180">
                        <template #default="scope">
                          <!-- 模块字典数百条，用虚拟滚动 select-v2，避免每行挂载全量 option -->
                          <el-select-v2
                            v-model="scope.row.moduleId"
                            :options="fieldRuleModuleOptions"
                            filterable
                            allow-create
                            default-first-option
                            clearable
                            placeholder="不写"
                            style="width: 100%"
                          />
                        </template>
                      </el-table-column>
                      <el-table-column label="门店编码/名称" min-width="160">
                        <template #default="scope">
                          <el-input v-model="scope.row.ticketStore" placeholder="如 SEHK-1434F" />
                        </template>
                      </el-table-column>
                      <el-table-column label="操作" width="80" align="center">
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
                        >新增规则</el-button
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="fieldRuleDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>② 外部工单字段模型</span>
                <el-tag type="info" effect="plain">必填枚举来源</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="fieldModelDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">字段列表</div>
                <div class="card-summary-item__value">
                  共 {{ form.externalFieldModel.fields.length }} 个字段（外部推送字段全集与拉取字段映射的目标字段都来自这里）；字段明细点击右上角「设置」维护
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">必填口径</div>
                <div class="card-summary-item__value">
                  每个字段的「默认必填」就是外部同步必填规则的唯一编辑入口，无需再单独维护另一份必填列表
                </div>
              </div>
            </div>
          </el-card>

          <!-- ② 外部工单字段模型设置弹窗：字段表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="fieldModelDialogVisible"
            title="② 外部工单字段模型设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.externalFieldModel" label-width="150px">
              <el-form-item label="字段模型说明">
                <div class="mapping-desc">
                  外部推送字段全集、主动拉取字段映射目标字段都来自这里；这里的"默认必填"就是外部同步必填规则的唯一编辑入口，不需要再单独维护另一份必填列表。
                </div>
              </el-form-item>
              <el-form-item label="字段列表">
                <el-table :data="form.externalFieldModel.fields" border size="small">
                  <el-table-column label="字段名" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.fieldName" placeholder="如 ticketNo" />
                    </template>
                  </el-table-column>
                  <el-table-column label="显示名" min-width="180">
                    <template #default="scope">
                      <el-input v-model="scope.row.label" placeholder="如 工单号" />
                    </template>
                  </el-table-column>
                  <el-table-column label="分类" min-width="120">
                    <template #default="scope">
                      <el-input v-model="scope.row.category" placeholder="basic/person/mapping" />
                    </template>
                  </el-table-column>
                  <el-table-column label="默认必填" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.required" />
                    </template>
                  </el-table-column>
                  <el-table-column label="SN必填" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.snowRequired" />
                    </template>
                  </el-table-column>
                  <el-table-column label="SG必填" width="120">
                    <template #default="scope">
                      <el-switch v-model="scope.row.sgRequired" />
                    </template>
                  </el-table-column>
                  <el-table-column label="说明" min-width="200">
                    <template #default="scope">
                      <el-input v-model="scope.row.description" placeholder="可选说明" />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                    >新增字段</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="fieldModelDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>③ 工单同步 AI 提取</span>
                <el-tag type="info" effect="plain">参数配置；场景开关见顶部总表</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="aiSyncExtractDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.aiSyncExtract.providerCode || '未配置' }} /
                  {{ form.aiSyncExtract.modelName || 'Provider 默认模型' }}；超时
                  {{ form.aiSyncExtract.timeoutSec || 90 }} 秒
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">提取字段</div>
                <div class="card-summary-item__value">
                  {{
                    (form.aiSyncExtract.extractFields || [])
                      .map((key) => aiSyncExtractFieldLabels[key] || key)
                      .join('、') || '未勾选任何字段'
                  }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ③ AI 提取设置弹窗：Provider/模型/提示词/提取字段收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="aiSyncExtractDialogVisible"
            title="③ 工单同步 AI 提取设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.aiSyncExtract" label-width="150px">
              <div class="mapping-desc">
                场景开关已聚合到「场景 × 步骤 开关总表」；本弹窗仅维护
                Provider、模型、提示词与提取字段。
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.aiSyncExtract.providerCode"
                      placeholder="请选择参数提取 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.aiSyncExtract.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.aiSyncExtract.promptCode"
                      placeholder="请选择提示词模板；留空使用默认模板"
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
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.aiSyncExtract.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      统一提取调用AI的超时秒数，超时后本次提取失败并记审计（错误码 AI_TIMEOUT）；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>

              <el-divider content-position="left">提取字段配置</el-divider>
              <el-row :gutter="16">
                <el-col :span="24">
                  <el-form-item label="AI提取字段">
                    <el-checkbox-group v-model="form.aiSyncExtract.extractFields">
                      <el-checkbox label="storeName">门店名称</el-checkbox>
                      <el-checkbox label="posNo">POS编号</el-checkbox>
                      <el-checkbox label="scoNo">SCO编号</el-checkbox>
                      <el-checkbox label="logDate">日志日期</el-checkbox>
                      <el-checkbox label="versionKey">版本号</el-checkbox>
                    </el-checkbox-group>
                    <div class="mapping-desc" style="margin-top: 4px; font-size: 12px">
                      勾选需要从工单描述中AI提取的字段，未勾选的字段将不会被提取
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="aiSyncExtractDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>④ 工单标题总结</span>
                <el-tag type="info" effect="plain">缺少标题时执行</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="titleSummaryDialogVisible = true"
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
                    v-model="form.titleSummaryConfig.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.titleSummaryConfig.providerCode || '未配置' }} /
                  {{ form.titleSummaryConfig.modelName || 'Provider 默认模型' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ④ 标题总结设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="titleSummaryDialogVisible"
            title="④ 工单标题总结设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.titleSummaryConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用标题总结">
                    <el-switch
                      v-model="form.titleSummaryConfig.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.titleSummaryConfig.providerCode"
                      placeholder="请选择标题总结 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.titleSummaryConfig.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.titleSummaryConfig.promptCode"
                      placeholder="请选择标题总结提示词"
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
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.titleSummaryConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      标题总结调用AI的超时秒数；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="titleSummaryDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>④b 工单状态总结</span>
                <el-tag type="warning" effect="plain">流转到指定状态后生成一句话总结</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="statusSummaryDialogVisible = true"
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
                    v-model="form.statusSummaryConfig.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">触发条件</div>
                <div class="card-summary-item__value">
                  状态变更触发：<el-switch
                    v-model="form.statusSummaryConfig.runOnStatusChange"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />；
                  触发状态 {{ (form.statusSummaryConfig.statusChangeTriggerStatuses || []).length }} 个
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.statusSummaryConfig.providerCode || '未配置' }} /
                  {{ form.statusSummaryConfig.modelName || 'Provider 默认模型' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ④b 状态总结设置弹窗：触发条件/Provider/模型/提示词收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="statusSummaryDialogVisible"
            title="④b 工单状态总结设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.statusSummaryConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用状态总结">
                    <el-switch
                      v-model="form.statusSummaryConfig.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="状态变更触发">
                    <el-switch
                      v-model="form.statusSummaryConfig.runOnStatusChange"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="触发状态">
                    <el-select
                      v-model="form.statusSummaryConfig.statusChangeTriggerStatuses"
                      placeholder="选择流转到哪些状态后生成总结，可多选，默认关闭"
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
                  <el-form-item label="重复生成">
                    <el-switch
                      v-model="form.statusSummaryConfig.regenerateOnReTrigger"
                      inline-prompt
                      active-text="允许"
                      inactive-text="跳过"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      工单再次流转到触发状态（如关闭后重开再关闭）时是否重新总结；关闭时已有总结的工单跳过
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="输入长度上限">
                    <el-input-number
                      v-model="form.statusSummaryConfig.maxInputChars"
                      :min="2000"
                      :max="100000"
                      :step="1000"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      描述与评论拼接后的总字符上限，超长时按评论尾部→描述尾部顺序截断
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.statusSummaryConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      状态总结调用AI的超时秒数；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.statusSummaryConfig.providerCode"
                      placeholder="请选择状态总结 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.statusSummaryConfig.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.statusSummaryConfig.promptCode"
                      placeholder="请选择状态总结提示词"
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
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="statusSummaryDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>⑤ 工单翻译</span>
                <el-tag type="warning" effect="plain">参数配置；场景开关见顶部总表</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="translateDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.translateConfig.providerCode || '未配置' }} /
                  {{ form.translateConfig.modelName || 'Provider 默认模型' }}；超时
                  {{ form.translateConfig.timeoutSec || 90 }} 秒
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">说明</div>
                <div class="card-summary-item__value">
                  翻译总开关与各场景开关在「场景 × 步骤 开关总表」维护；已有成功翻译结果时跳过
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑤ 翻译设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="translateDialogVisible"
            title="⑤ 工单翻译设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.translateConfig" label-width="150px">
              <div class="mapping-desc">
                翻译总开关与各场景开关已聚合到「场景 × 步骤 开关总表」；本弹窗仅维护
                Provider、模型与提示词。
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.translateConfig.providerCode"
                      placeholder="请选择翻译 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.translateConfig.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.translateConfig.promptCode"
                      placeholder="请选择翻译提示词"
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
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.translateConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      翻译调用AI的超时秒数；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="translateDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>⑥ AI 分类统计配置</span>
                <el-tag type="warning" effect="plain"
                  >参数与状态变更触发；场景开关见顶部总表</el-tag
                >
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="classificationDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.aiClassification.providerCode || '未配置' }} /
                  {{ form.aiClassification.modelName || 'Provider 默认模型' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">状态变更触发</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.aiClassification.runOnStatusChange"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  ；强制覆盖：
                  <el-switch
                    v-model="form.aiClassification.statusChangeForceReclassify"
                    inline-prompt
                    active-text="是"
                    inactive-text="否"
                    size="small"
                  />
                  ；触发状态 {{ (form.aiClassification.statusChangeTriggerStatuses || []).length }} 个
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">模块候选扩展名单</div>
                <div class="card-summary-item__value">
                  {{ (form.aiClassification.moduleOptions || []).length }} 个业务模块名；与模块字典自动合并注入 AI 候选
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑥ AI 分类设置弹窗：状态触发/Provider/模型/提示词/候选名单收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="classificationDialogVisible"
            title="⑥ AI 分类统计配置设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.aiClassification" label-width="150px">
              <div class="mapping-desc">
                AI 分类总开关与各场景开关已聚合到「场景 × 步骤
                开关总表」；状态变更触发的重归类在下方单独控制。
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="状态变更执行">
                    <el-switch
                      v-model="form.aiClassification.runOnStatusChange"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="状态变更强制覆盖">
                    <el-switch
                      v-model="form.aiClassification.statusChangeForceReclassify"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="状态触发条件">
                    <el-select
                      v-model="form.aiClassification.statusChangeTriggerStatuses"
                      placeholder="选择变更到哪些状态后重新归类，可多选"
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
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.aiClassification.providerCode"
                      placeholder="请选择分类 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.aiClassification.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.aiClassification.promptCode"
                      placeholder="请选择提示词模板；留空使用默认模板"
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
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.aiClassification.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      AI分类统计调用AI的超时秒数；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24">
                  <el-form-item label="模块候选扩展名单">
                    <el-select
                      v-model="form.aiClassification.moduleOptions"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      no-data-text="输入模块名称后回车添加"
                      placeholder="输入业务模块名后回车添加，如：店务 - HHT、价签 ESL"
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
                      AI分类 moduleName 的候选扩展名单：用于维护"店务/价签/WMS"等不在模块字典里的业务模块名，
                      与模块字典（hrm_module 启用项）自动合并注入 AI 候选；候选外的 AI 输出会被丢弃，字典命中的会同步解析 module_id。
                      留空 = 仅用模块字典名。修改后需点页面底部"保存配置"生效。
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="classificationDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>⑦ 同步后自动化</span>
                <el-tag type="danger" effect="plain">识别/拉日志/AI分析；场景开关见顶部总表</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="openLogPullDialog"
                >
                  日志拉取设置
                </el-button>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  style="margin-left: 8px"
                  @click="automationPostDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">门店级联提取</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.storeExtractionConfig.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  ；仅在门店编码精确匹配失败时补位，多候选歧义时保持拦截
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">自动化结果通知</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.automationNotification.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  ；推送配置 {{ (form.automationNotification.pushIds || []).length }} 个；成功/失败推送明细点右上角「设置」维护
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">自动拉日志 / 自动 AI 分析</div>
                <div class="card-summary-item__value">
                  场景开关见顶部总表；参数、AI 分析条件与停止条件点右上角「日志拉取设置」在弹窗中维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑦ 同步后自动化设置弹窗：门店级联提取与结果通知参数收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="automationPostDialogVisible"
            title="⑦ 同步后自动化设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.automationConfig" label-width="180px">
              <div class="mapping-desc">
                识别、自动拉日志、自动 AI 分析的场景开关已聚合到「场景 × 步骤
                开关总表」；自动拉日志的参数与停止条件在「日志拉取设置」弹窗中维护。
              </div>

              <el-divider content-position="left">门店级联提取</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="6">
                  <el-form-item label="启用级联提取" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <HelpTip :width="480">
                      <p>级联提取仅在门店编码精确匹配失败时补位。</p>
                      <p>候选来源依次为：门店原文编码（括号编码/Store号/前缀编码/裸数字/字母码）→ 报告人快照 → 图片识别门店号。</p>
                      <p>任一候选在商家门店池内唯一命中才采纳；多候选歧义时保持拦截不静默选值。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.storeExtractionConfig.enabled" :xs="24" :md="9">
                  <el-form-item label="倒数234位口径" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.tail3Enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      门店号3位数字与商家SAP编码倒数第2-3-4位匹配（Wellcome等尾缀商家）；同商家多门店共用门店号时该口径自动跳过，不会误配
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
              <el-row v-if="form.storeExtractionConfig.enabled" :gutter="16">
                <el-col :xs="24" :md="9">
                  <el-form-item label="报告人候选" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.reporterCandidatesEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      从报告人快照中提取门店号候选（SN 部分工单报告人字段直接是 "SEHK Store 1449*2" 形态）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="9">
                  <el-form-item label="图片门店候选" label-width="150px">
                    <el-switch
                      v-model="form.storeExtractionConfig.imageStoreCandidatesEnabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      消费图片识别结果中的门店编号（需「旁路·工单附件图片识别」已开启并产出识别结果）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="6">
                  <el-form-item label="候选上限" label-width="150px">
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

              <el-divider content-position="left">自动化结果通知</el-divider>
              <el-row :gutter="16">
                <el-col :xs="24" :md="6">
                  <el-form-item label="启用结果通知" label-width="150px">
                    <el-switch
                      v-model="form.automationNotification.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <HelpTip :width="440">
                      <p>定时任务参数中指定的 automation 配置优先级最高，此处配置仅在没有任务级参数时作为默认值。</p>
                    </HelpTip>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :xs="24" :md="9">
                  <el-form-item label="推送配置" label-width="150px">
                    <el-select
                      v-model="form.automationNotification.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      placeholder="请选择推送配置"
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
                  <el-form-item label="成功时推送" label-width="110px">
                    <el-switch v-model="form.automationNotification.success.push" />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :xs="12" :md="4">
                  <el-form-item label="失败时推送" label-width="110px">
                    <el-switch v-model="form.automationNotification.failed.push" />
                  </el-form-item>
                </el-col>
                <el-col v-if="form.automationNotification.enabled" :span="24">
                  <el-form-item label="消息模板" label-width="150px">
                    <el-input
                      v-model="form.automationNotification.messageTemplate"
                      type="textarea"
                      :rows="6"
                      placeholder="留空使用系统默认模板；使用 ${变量名} 引用变量"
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
                <el-descriptions-item label="${ticket_no}">工单号</el-descriptions-item>
                <el-descriptions-item label="${ticket_title}">工单标题</el-descriptions-item>
                <el-descriptions-item label="${merchant_name}">商家名称</el-descriptions-item>
                <el-descriptions-item label="${store_name}"
                  >门店名称或日志门店编号</el-descriptions-item
                >
                <el-descriptions-item label="${stage_label}"
                  >当前阶段，如日志拉取、AI 分析</el-descriptions-item
                >
                <el-descriptions-item label="${status_label}">成功或失败</el-descriptions-item>
                <el-descriptions-item label="${reason}">失败原因或结果说明</el-descriptions-item>
                <el-descriptions-item label="${detail}">任务、日志或异常详情</el-descriptions-item>
                <el-descriptions-item label="${ticket_url}">工单详情链接</el-descriptions-item>
                <el-descriptions-item label="${platformTicketUrl}"
                  >平台工单详情页链接（需服务端配置 WEB_BASE_URL，未配置时为空）</el-descriptions-item
                >
              </el-descriptions>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="automationPostDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>⑧ 工单群消息推送</span>
                <el-tag type="success" effect="plain">参数配置；场景开关见顶部总表</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="groupPushDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>

            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">发送模式</div>
                <div class="card-summary-item__value">{{ groupPushSendModeLabel }}</div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">推送条件</div>
                <div class="card-summary-item__value">
                  {{ form.groupPush.autoPushCondition ? '已配置条件表达式' : '未配置（全部推送）' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">优先级路由</div>
                <div class="card-summary-item__value">
                  {{ (form.groupPush.priorityRoutes || []).length }} 条条件路由
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">圈人规则</div>
                <div class="card-summary-item__value">
                  {{ groupPushMentionRuleCount }} 条圈人规则；渠道、条件、模板明细点击右上角「设置」维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- ⑧ 工单群消息推送设置弹窗：推送条件/优先级路由/圈人规则/模板内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="groupPushDialogVisible"
            title="⑧ 工单群消息推送设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.groupPush" label-width="150px">
              <div class="mapping-desc">
                群推送总开关与各场景开关已聚合到「场景 × 步骤
                开关总表」；本弹窗维护推送渠道、推送条件与模板。
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="发送模式">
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
                  <el-form-item label="推送渠道">
                    <el-select
                      v-model="form.groupPush.pushIds"
                      multiple
                      filterable
                      collapse-tags
                      :loading="pushOptionsLoading"
                      placeholder="请选择推送配置"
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
                  <el-form-item label="应用群 chat_id">
                    <el-select
                      v-model="form.groupPush.appChatIds"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="feishu_app/hybrid 模式必填"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item prop="autoPushCondition">
                    <template #label>
                      推送条件
                      <PromptButton placement="top" width="700">
                        <div class="condition-help-popover">
                          <div class="condition-help-title">语法说明</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>类型</th>
                                <th>写法</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>比较</td>
                                <td>
                                  <code>status_name == '3. 待产研处理'</code>（支持
                                  ==、!=、&gt;、&lt;、&gt;=、&lt;=）
                                </td>
                              </tr>
                              <tr>
                                <td>成员</td>
                                <td>
                                  <code>status_name in ['2. 1.5线处理', '3. 待产研处理']</code>
                                </td>
                              </tr>
                              <tr>
                                <td>排除</td>
                                <td><code>status_name not in ['5. 已关闭', '6. 已取消']</code></td>
                              </tr>
                              <tr>
                                <td>有值</td>
                                <td><code>has(module_id)</code> — 字段非 None 且非空字符串</td>
                              </tr>
                              <tr>
                                <td>空值</td>
                                <td><code>module_id is None</code> — 字段为 None</td>
                              </tr>
                              <tr>
                                <td>非空</td>
                                <td><code>module_id is not None</code> — 字段不为 None</td>
                              </tr>
                              <tr>
                                <td>逻辑</td>
                                <td>
                                  <code>and</code> / <code>or</code> / <code>not</code> + 括号
                                  <code>( )</code>
                                </td>
                              </tr>
                              <tr>
                                <td>时间比较</td>
                                <td>
                                  <code>submit_time &gt;= '2026-01-01'</code
                                  >（日期时间可用引号括起来比较）
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-subtitle">常用示例</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>场景</th>
                                <th>表达式</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>特定状态+高优先级</td>
                                <td>
                                  <code
                                    >status_name in ['3. 待产研处理', '4. 产研处理中'] and
                                    internal_priority in ['P0', 'P1']</code
                                  >
                                </td>
                              </tr>
                              <tr>
                                <td>有模块归属才推送</td>
                                <td>
                                  <code
                                    >status_name in ['2. 1.5线处理', '3. 待产研处理'] and
                                    has(module_id)</code
                                  >
                                </td>
                              </tr>
                              <tr>
                                <td>指定项目+严重等级</td>
                                <td><code>has(project_id) and severity in ['S1', 'S2']</code></td>
                              </tr>
                              <tr>
                                <td>有商家的P1工单</td>
                                <td>
                                  <code>has(merchant_name) and internal_priority == 'P1'</code>
                                </td>
                              </tr>
                              <tr>
                                <td>指定时间后创建</td>
                                <td><code>submit_time &gt;= '2026-07-01 00:00:00'</code></td>
                              </tr>
                              <tr>
                                <td>排除关闭+有模块</td>
                                <td>
                                  <code
                                    >status_name not in ['5. 已关闭', '6. 已取消'] and
                                    has(module_id)</code
                                  >
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-subtitle">可用字段列表</div>
                          <table class="condition-help-table condition-help-fields">
                            <thead>
                              <tr>
                                <th style="width: 30%">分类</th>
                                <th>字段名</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td>基本信息</td>
                                <td>
                                  <code>ticket_id</code> <code>ticket_no</code>
                                  <code>ticket_url</code> <code>title</code>
                                  <code>status</code>（编码） <code>status_name</code>（显示名）
                                  <code>source</code> <code>del_flag</code>
                                </td>
                              </tr>
                              <tr>
                                <td>项目/模块/分类</td>
                                <td>
                                  <code>project_id</code> <code>module_id</code>
                                  <code>module_name</code> <code>category_id</code>
                                  <code>category_name</code> <code>issue_type_id</code>
                                  <code>issue_type_name</code>
                                </td>
                              </tr>
                              <tr>
                                <td>优先级/严重度</td>
                                <td>
                                  <code>customer_priority</code> <code>internal_priority</code>
                                  <code>severity</code>
                                </td>
                              </tr>
                              <tr>
                                <td>人员</td>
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
                                <td>商家/版本</td>
                                <td>
                                  <code>merchant_name</code> <code>affected_version</code>
                                  <code>planned_fix_version</code> <code>fixed_version</code>
                                  <code>released_version</code>
                                </td>
                              </tr>
                              <tr>
                                <td>分析结果</td>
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
                                <td>时间字段</td>
                                <td>
                                  <code>submit_time</code> <code>started_at</code>
                                  <code>resolved_at</code> <code>closed_at</code>
                                  <code>first_response_at</code> <code>processed_at</code>
                                  <code>released_at</code> <code>verified_at</code>
                                  <code>total_process_seconds</code>
                                </td>
                              </tr>
                              <tr>
                                <td>其他</td>
                                <td>
                                  <code>description</code> <code>tags</code> <code>create_by</code>
                                  <code>update_by</code>
                                </td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-note">
                            留空表示不限制，所有工单均推送。填写后只有满足表达式的工单才会自动推送。
                          </div>
                        </div>
                      </PromptButton>
                    </template>
                    <el-input
                      v-model="form.groupPush.autoPushCondition"
                      type="textarea"
                      :rows="2"
                      placeholder="例: status_name in [&#39;2. 1.5线处理&#39;, &#39;3. 待产研处理&#39;] and has(module_id)"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="优先级路由">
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
                              :placeholder="route.condition ? '已用条件表达式，优先级不参与匹配' : '优先级'"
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
                              placeholder="路由推送渠道（机器人）"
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
                              placeholder="路由群 chat_id（应用身份）"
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
                              placeholder="可选；条件表达式（按从上到下首条命中即生效）。例: internal_priority in ['P0','P1'] or contains(module_name, 'POS')。填写后本条路由按表达式匹配，优先级不再参与。"
                            />
                            <PromptButton placement="top" width="700" button-text="可用字段">
                              <div class="condition-help-popover">
                                <div class="condition-help-subtitle" style="margin-top: 0">语法速查</div>
                                <table class="condition-help-table">
                                  <thead>
                                    <tr>
                                      <th>写法</th>
                                      <th>说明</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    <tr>
                                      <td><code>contains(module_name, 'POS')</code></td>
                                      <td>字段值包含关键字（大小写不敏感）</td>
                                    </tr>
                                    <tr>
                                      <td><code>internal_priority in ['P0','P1']</code></td>
                                      <td>成员判断</td>
                                    </tr>
                                    <tr>
                                      <td><code>module_name == 'POS'</code></td>
                                      <td>等值判断</td>
                                    </tr>
                                    <tr>
                                      <td><code>has(internal_owner_name)</code></td>
                                      <td>字段有值（非 None 非空串）</td>
                                    </tr>
                                    <tr>
                                      <td><code>and / or / not</code> + 括号</td>
                                      <td>逻辑组合</td>
                                    </tr>
                                    <tr>
                                      <td>条件留空</td>
                                      <td>回退按优先级匹配；优先级也留空则为兜底路由</td>
                                    </tr>
                                  </tbody>
                                </table>
                                <div class="condition-help-note">
                                  与「推送条件」共用同一套字段集和引擎（含 contains 函数），完整字段列表可参考上方「推送条件」的可用字段表。按从上到下取第一条命中的路由，命中即停止匹配。
                                </div>
                              </div>
                            </PromptButton>
                          </el-col>
                        </el-row>
                      </div>
                      <div>
                        <el-button size="small" plain @click="addPriorityRoute()">添加条件路由</el-button>
                      </div>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="圈人规则">
                    <div class="mention-rule-block">
                      <div class="mention-rule-block__desc">
                        配置"满足什么条件圈什么人"：按从上到下取第一条命中的规则，规则内先解析推送人员、
                        解析为空时用兜底人员；未配置或全部未命中时保持默认行为（圈提单人/1线/当前处理人/内部负责人）。
                        模板中用 <code>${'{'}mention_at{'}'}</code> 引用规则圈中的人员。
                      </div>
                      <el-form-item label="命中策略" label-width="90px">
                        <el-radio-group v-model="form.groupPush.mentionRuleHitStrategy">
                          <el-radio value="first">第一条命中（互斥分工，推荐）</el-radio>
                          <el-radio value="all">所有命中并集（重叠场景同时 @ 多人）</el-radio>
                        </el-radio-group>
                      </el-form-item>
                      <MentionRuleEditor
                        v-model="form.groupPush.mentionRules"
                        targets-title="推送人员（可空，空则用兜底）"
                        fallbacks-title="兜底人员（推送人员解析为空时启用）"
                        empty-text="未配置圈人规则：默认圈定工单四类角色（提单人/1线/当前处理人/内部负责人）。"
                        :field-options="mentionFieldOptions"
                      >
                        <template #condition-help>
                          <PromptButton placement="top" width="700" button-text="可用字段">
                            <div class="condition-help-popover">
                              <div class="condition-help-subtitle" style="margin-top: 0">常用字段</div>
                              <table class="condition-help-table">
                                <thead>
                                  <tr>
                                    <th>字段名</th>
                                    <th>含义</th>
                                    <th>示例取值</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  <tr>
                                    <td><code>internal_priority</code></td>
                                    <td>内部优先级</td>
                                    <td>P0 / P1 / P2 / P3 / P4</td>
                                  </tr>
                                  <tr>
                                    <td><code>customer_priority</code></td>
                                    <td>客户优先级</td>
                                    <td>P1 / P2 ...</td>
                                  </tr>
                                  <tr>
                                    <td><code>severity</code></td>
                                    <td>严重等级</td>
                                    <td>S1 / S2 / S3 / S4</td>
                                  </tr>
                                  <tr>
                                    <td><code>status_name</code></td>
                                    <td>工作流状态显示名</td>
                                    <td>3. 待产研处理 / 5. 已关闭</td>
                                  </tr>
                                  <tr>
                                    <td><code>module_name</code></td>
                                    <td>系统模块名称</td>
                                    <td>POS / SCO</td>
                                  </tr>
                                  <tr>
                                    <td><code>category_name</code></td>
                                    <td>问题分类名称</td>
                                    <td>软件问题 / 硬件问题</td>
                                  </tr>
                                  <tr>
                                    <td><code>merchant_name</code></td>
                                    <td>项目（商家）名称</td>
                                    <td>示例项目</td>
                                  </tr>
                                  <tr>
                                    <td><code>internal_owner_name</code></td>
                                    <td>内部负责人姓名（判断是否已有归属）</td>
                                    <td>张三（配合 has() 使用）</td>
                                  </tr>
                                  <tr>
                                    <td><code>current_assignee_name</code></td>
                                    <td>当前处理人姓名</td>
                                    <td>配合 has() 使用</td>
                                  </tr>
                                  <tr>
                                    <td><code>source</code></td>
                                    <td>工单来源</td>
                                    <td>external_sync / manual_create ...</td>
                                  </tr>
                                  <tr>
                                    <td><code>is_problem</code></td>
                                    <td>是否为问题（AI 分类结果）</td>
                                    <td>true / false / null</td>
                                  </tr>
                                  <tr>
                                    <td><code>root_cause_type</code></td>
                                    <td>根因类型</td>
                                    <td>配合 has() / in 使用</td>
                                  </tr>
                                </tbody>
                              </table>
                              <div class="condition-help-subtitle">语法速查</div>
                              <table class="condition-help-table">
                                <thead>
                                  <tr>
                                    <th>写法</th>
                                    <th>说明</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  <tr>
                                    <td><code>internal_priority in ['P0','P1']</code></td>
                                    <td>成员判断（最常用）</td>
                                  </tr>
                                  <tr>
                                    <td><code>module_name == 'POS'</code></td>
                                    <td>等值判断</td>
                                  </tr>
                                  <tr>
                                    <td><code>has(internal_owner_name)</code></td>
                                    <td>字段有值（非 None 非空串）</td>
                                  </tr>
                                  <tr>
                                    <td><code>and / or / not</code> + 括号</td>
                                    <td>逻辑组合</td>
                                  </tr>
                                  <tr>
                                    <td>条件留空</td>
                                    <td>匹配所有工单（兜底规则放列表最后）</td>
                                  </tr>
                                </tbody>
                              </table>
                              <div class="condition-help-note">
                                完整字段列表与"推送条件"共用同一套字段集，可参考上方「推送条件」的可用字段表。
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
                      自动推送模板
                      <PromptButton placement="top" width="700" button-text="可用变量">
                        <div class="condition-help-popover">
                          <div class="condition-help-title">模板变量说明</div>
                          <table class="condition-help-table">
                            <thead>
                              <tr>
                                <th>变量</th>
                                <th>含义</th>
                                <th>示例 / 说明</th>
                              </tr>
                            </thead>
                            <tbody>
                              <tr>
                                <td><code>${ticket_no}</code></td>
                                <td>工单号</td>
                                <td>INC0000123456</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_title}</code></td>
                                <td>工单标题</td>
                                <td>收银台无法结账</td>
                              </tr>
                              <tr>
                                <td><code>${project_name}</code></td>
                                <td>项目（商家）名称</td>
                                <td>取自 merchant_name</td>
                              </tr>
                              <tr>
                                <td><code>${module_name}</code></td>
                                <td>系统模块名称</td>
                                <td>POS / SCO</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_status}</code></td>
                                <td>工单状态编码</td>
                                <td>2 / 3 / 5（显示名无直接变量）</td>
                              </tr>
                              <tr>
                                <td><code>${reporter_at}</code> / <code>${report_at}</code></td>
                                <td>@ 提单人</td>
                                <td>飞书 &lt;at&gt; 标签，按工单提单人解析</td>
                              </tr>
                              <tr>
                                <td><code>${first_line_at}</code></td>
                                <td>@ 1线人员</td>
                                <td>1线为空时回退提单人</td>
                              </tr>
                              <tr>
                                <td><code>${assignee_at}</code> / <code>${current_assignee_at}</code></td>
                                <td>@ 当前处理人</td>
                                <td>处理人为空时回退内部负责人</td>
                              </tr>
                              <tr>
                                <td><code>${internal_owner_at}</code></td>
                                <td>@ 内部负责人</td>
                                <td>按工单内部负责人字段解析</td>
                              </tr>
                              <tr>
                                <td><code>${mention_at}</code> / <code>${mention_all_at}</code></td>
                                <td>@ 全部圈中人员</td>
                                <td>配置圈人规则后=规则圈中的人；未配置=四类角色合集</td>
                              </tr>
                              <tr>
                                <td><code>${mention_rule_name}</code></td>
                                <td>命中的圈人规则名</td>
                                <td>未配置规则或未命中时为空</td>
                              </tr>
                              <tr>
                                <td><code>${mention_names}</code></td>
                                <td>圈中人员姓名列表</td>
                                <td>顿号拼接，如"张三、李四"；可写"已通知：${'{'}mention_names{'}'}"</td>
                              </tr>
                              <tr>
                                <td><code>${ticket_url}</code></td>
                                <td>工单详情链接</td>
                                <td>优先本地 URL，缺失回退同步来源记录链接</td>
                              </tr>
                              <tr>
                                <td><code>${platformTicketUrl}</code></td>
                                <td>平台工单详情页链接</td>
                                <td>需环境配置 WEB_BASE_URL，未配置时为空串；与 ${ticket_url} 相互独立、不做自动替换</td>
                              </tr>
                              <tr>
                                <td><code>${description}</code></td>
                                <td>工单描述</td>
                                <td>超 200 字自动截断</td>
                              </tr>
                              <tr>
                                <td><code>${store_info}</code> / <code>${store_id}</code> / <code>${store_name}</code></td>
                                <td>门店信息</td>
                                <td>取自同步提取结果</td>
                              </tr>
                              <tr>
                                <td><code>${customer_priority}</code> / <code>${internal_priority}</code></td>
                                <td>客户/内部优先级</td>
                                <td>P1 / P2 ...</td>
                              </tr>
                              <tr>
                                <td><code>${sync_source_system}</code> / <code>${sync_revision}</code> / <code>${sync_status}</code></td>
                                <td>同步来源系统 / 修订号 / 状态</td>
                                <td>取自同步元数据</td>
                              </tr>
                              <tr>
                                <td><code>${sync_source_record_url}</code></td>
                                <td>同步来源记录链接</td>
                                <td>外部系统记录 URL</td>
                              </tr>
                              <tr>
                                <td><code>${update_time}</code></td>
                                <td>消息生成时间</td>
                                <td>yyyy-MM-dd HH:mm:ss</td>
                              </tr>
                            </tbody>
                          </table>
                          <div class="condition-help-note">
                            模板里不写任何 @ 变量（*_at / mention_at）时，消息发送会自动 @ 全部圈中人员；
                            写了 @ 变量则只 @ 变量对应的人。规则只决定圈谁，不影响是否发送与发到哪个群。
                          </div>
                        </div>
                      </PromptButton>
                    </template>
                    <el-input
                      v-model="form.groupPush.template"
                      type="textarea"
                      :rows="5"
                      placeholder="可用变量：${ticket_no} ${ticket_title} ${project_name} ${module_name} ${ticket_status} ${assignee_name} ${ticket_url} ${platformTicketUrl} ${sync_source_record_url} ${description} ${report_at} ${reporter_at} ${assignee_at} ${mention_at} ${mention_rule_name} ${mention_names}"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="手动发送模板">
                    <el-input
                      v-model="form.groupPush.manualTemplate"
                      type="textarea"
                      :rows="4"
                      placeholder="留空时复用自动推送模板"
                    />
                  </el-form-item>
                </el-col>
              </el-row>

              <el-divider content-position="left">AI 分析结果话题回帖</el-divider>
              <div class="mapping-desc">
                AI 分析完成后，把分析结果回帖到该工单在工单群的话题中（复用工单信息推送的群消息锚点）。
                仅在发送模式为 feishu_app / hybrid 时生效；工单未发过群消息（无锚点）时自动跳过，不新建话题。
                手动触发分析时可在提交页选择本次是否回帖。
              </div>
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用回帖">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="推送时机">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.sendOn"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option label="不推送" value="none" />
                      <el-option label="仅分析成功" value="success" />
                      <el-option label="仅分析失败" value="failed" />
                      <el-option label="成功和失败都推送" value="always" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="话题内回复">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.replyInThread"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                    <div class="mapping-desc">
                      开启后回复挂在工作单信息话题下；关闭则以普通引用回复形式发送。
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="无锚点处理">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.noAnchorStrategy"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option
                        label="跳过并记录日志（默认，防止重复发送）"
                        value="skip"
                      />
                      <el-option
                        label="先补发工单信息消息建立话题，再回帖"
                        value="send_then_reply"
                      />
                    </el-select>
                    <div class="mapping-desc">
                      工单此前未发过群消息（无话题锚点）时的处理。历史已在群里跟进过的工单建议保持"跳过"，
                      避免重复发送工单信息；补发会走完整推送判定（范围/场景开关/推送条件/去重），
                      已发送过的工单不会重复发。
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="每工单仅回帖一次">
                    <el-switch
                      v-model="form.groupPush.aiResultFollowUp.oncePerTicket"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    />
                    <div class="mapping-desc">
                      幂等粒度：默认关闭（任务级，同一分析任务只回一次，多次分析会多次回帖）；
                      开启后为工单级——该工单回帖成功过一次，后续分析结果不再回帖。
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="消息形态">
                    <el-radio-group
                      v-model="form.groupPush.aiResultFollowUp.messageStyle"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-radio value="card">卡片</el-radio>
                      <el-radio value="text">纯文本</el-radio>
                    </el-radio-group>
                    <div class="mapping-desc">
                      仅回帖模板留空时生效：卡片把结论、根因分析、修复建议等分区块展示；
                      纯文本使用系统默认文本模板。配置了回帖模板时始终按模板发纯文本。
                    </div>
                  </el-form-item>
                </el-col>
                <el-col v-if="form.groupPush.aiResultFollowUp.messageStyle === 'card'" :xs="24" :md="12">
                  <el-form-item label="卡片展示字段">
                    <el-select
                      v-model="form.groupPush.aiResultFollowUp.cardFields"
                      multiple
                      collapse-tags
                      collapse-tags-tooltip
                      clearable
                      placeholder="留空默认全部展示"
                      style="width: 100%"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                    >
                      <el-option label="工单信息（工单号/标题/模块/商家）" value="ticket_info" />
                      <el-option label="结论" value="analysis_summary" />
                      <el-option label="根因分析" value="root_cause" />
                      <el-option label="修复建议" value="fix_suggestion" />
                      <el-option label="依据" value="evidence" />
                      <el-option label="风险项" value="risk_items" />
                      <el-option label="后续动作" value="next_steps" />
                      <el-option label="置信度备注" value="confidence" />
                      <el-option label="查看工单按钮" value="ticket_link" />
                    </el-select>
                    <div class="mapping-desc">
                      卡片模式下勾选的字段才展示对应区块，未勾选的区块不显示；留空默认全部展示。
                      切到纯文本或配置回帖模板后本项不生效，但已勾选的值会保留。
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="回帖模板">
                    <el-input
                      v-model="form.groupPush.aiResultFollowUp.template"
                      type="textarea"
                      :rows="5"
                      :disabled="form.groupPush.sendMode === 'push_config'"
                      placeholder="留空使用默认模板。可用变量：${ticket_no} ${ticket_title} ${ticket_url} ${platformTicketUrl} ${ai_status_label} ${analysis_summary} ${root_cause} ${fix_suggestion} ${confidence} ${related_files} ${evidence} ${risk_items} ${next_steps} ${ai_error_message}"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="groupPushDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>



          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>旁路 · 工单知识提炼</span>
                <el-tag type="info" effect="plain">关闭或手动提炼时执行</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="knowledgeDialogVisible = true"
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
                    v-model="form.knowledgeConfig.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.knowledgeConfig.providerCode || '未配置' }} /
                  {{ form.knowledgeConfig.modelName || 'Provider 默认模型' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 旁路·知识提炼设置弹窗：Provider/模型/提示词/超时收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="knowledgeDialogVisible"
            title="旁路 · 工单知识提炼设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.knowledgeConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用知识提炼">
                    <el-switch
                      v-model="form.knowledgeConfig.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="Provider 编码">
                    <el-select
                      v-model="form.knowledgeConfig.providerCode"
                      placeholder="请选择知识提炼 Provider"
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
                  <el-form-item label="模型">
                    <el-select
                      v-model="form.knowledgeConfig.modelName"
                      placeholder="留空使用Provider默认模型"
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
                  <el-form-item label="提示词编码">
                    <el-select
                      v-model="form.knowledgeConfig.promptCode"
                      placeholder="请选择知识提炼提示词"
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
                  <el-form-item label="调用超时(秒)">
                    <el-input-number
                      v-model="form.knowledgeConfig.timeoutSec"
                      :min="10"
                      :max="600"
                      :step="10"
                      controls-position="right"
                      style="width: 100%"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      知识提炼调用AI的超时秒数；10~600，默认90
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="knowledgeDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>旁路 · 工单附件图片识别</span>
                <el-tag type="info" effect="plain">识别结果缓存，一张图只识别一次</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="imageRecognizeDialogVisible = true"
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
                    v-model="form.imageRecognizeConfig.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">Provider / 模型</div>
                <div class="card-summary-item__value">
                  {{ form.imageRecognizeConfig.providerCode || '未配置' }} /
                  {{ form.imageRecognizeConfig.modelName || 'Provider 默认模型' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">注入链路</div>
                <div class="card-summary-item__value">
                  统一提取：<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoSyncExtract"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                    :disabled="!form.imageRecognizeConfig.enabled"
                  />
                  自动分类：<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoClassification"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                    :disabled="!form.imageRecognizeConfig.enabled"
                  />
                  深度分析：<el-switch
                    v-model="form.imageRecognizeConfig.injectIntoAnalysis"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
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
            title="旁路 · 工单附件图片识别设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.imageRecognizeConfig" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用图片识别">
                    <el-switch
                      v-model="form.imageRecognizeConfig.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      启用后工单触发AI分析时自动识别附件图片中的门店、机台、时间等信息
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="评论图片入站即识别">
                    <el-switch
                      v-model="form.imageRecognizeConfig.recognizeOnIngest"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="mapping-desc" style="font-size: 12px">
                      群消息图片入库后异步后台识别（不阻塞消息入库），结果进缓存供后续AI分析直接使用；失败缺口由分析时识别兜底
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
              <template v-if="form.imageRecognizeConfig.enabled">
                <el-row :gutter="16">
                  <el-col :xs="24" :md="12">
                    <el-form-item label="Provider 编码">
                      <el-select
                        v-model="form.imageRecognizeConfig.providerCode"
                        placeholder="请选择图片识别 Provider（需支持视觉多模态）"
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
                        <p>候选为「支持用途=工单图片识别」的 Provider（能力体系过滤）；无候选时回退显示轻量AI Provider，需自行确认模型支持视觉。</p>
                        <p>模型可在 AI Provider 页为单个模型声明视觉能力/协议覆盖。视觉模型为推理模型，max_tokens 建议不低于 2000。</p>
                      </HelpTip>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="模型">
                      <el-select
                        v-model="form.imageRecognizeConfig.modelName"
                        placeholder="留空使用Provider默认模型"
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
                    <el-form-item label="提示词编码">
                      <el-select
                        v-model="form.imageRecognizeConfig.promptCode"
                        placeholder="请选择图片识别提示词"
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
                    <el-form-item label="调用超时(秒)">
                      <el-input-number
                        v-model="form.imageRecognizeConfig.timeoutSec"
                        :min="10"
                        :max="600"
                        :step="10"
                        controls-position="right"
                        style="width: 100%"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        单次识别调用AI的超时秒数；10~600，默认120（视觉模型为推理模型，建议不低于60）
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="注入统一提取">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoSyncExtract"
                        inline-prompt
                        active-text="开"
                        inactive-text="关"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        识别文本参与门店/机台/日志日期等字段提取
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="注入自动分类">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoClassification"
                        inline-prompt
                        active-text="开"
                        inactive-text="关"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        识别文本参与问题分类统计判断
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="注入深度分析">
                      <el-switch
                        v-model="form.imageRecognizeConfig.injectIntoAnalysis"
                        inline-prompt
                        active-text="开"
                        inactive-text="关"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        识别文本写入AI分析提示词与工作区ticket.json
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="单工单识别上限">
                      <el-input-number
                        v-model="form.imageRecognizeConfig.maxImagesPerTicket"
                        :min="1"
                        :max="20"
                        :step="1"
                        controls-position="right"
                        style="width: 100%"
                      />
                      <div class="mapping-desc" style="font-size: 12px">
                        单工单最多识别的附件数量，超出部分跳过；默认5
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24" :md="12">
                    <el-form-item label="单附件大小上限">
                      <el-select
                        v-model="form.imageRecognizeConfig.maxImageBytes"
                        style="width: 100%"
                      >
                        <el-option label="1 MB" :value="1048576" />
                        <el-option label="2 MB" :value="2097152" />
                        <el-option label="5 MB（默认）" :value="5242880" />
                        <el-option label="10 MB" :value="10485760" />
                        <el-option label="20 MB" :value="20971520" />
                        <el-option label="50 MB" :value="52428800" />
                      </el-select>
                      <div class="mapping-desc" style="font-size: 12px">
                        超出上限的附件跳过识别
                      </div>
                    </el-form-item>
                  </el-col>
                  <el-col :xs="24">
                    <el-form-item label="允许识别的类型">
                      <el-checkbox-group v-model="form.imageRecognizeConfig.allowedMimeTypes">
                        <el-checkbox value="image/png">PNG 图片</el-checkbox>
                        <el-checkbox value="image/jpeg">JPG 图片</el-checkbox>
                        <el-checkbox value="image/webp">WebP 图片</el-checkbox>
                        <el-checkbox value="image/gif">GIF 图片</el-checkbox>
                      </el-checkbox-group>
                      <div class="mapping-desc" style="font-size: 12px">
                        允许识别的附件类型白名单；一期仅支持图片。后续扩展文档识别（Excel/PDF 等）后在此勾选对应类型即可开启，无需改代码
                      </div>
                    </el-form-item>
                  </el-col>
                </el-row>
              </template>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="imageRecognizeDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>提示词模板</span>
                <el-tag effect="plain">后续扩展 AI 识别时复用</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="promptTemplateDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">分类提示词</div>
                <div class="card-summary-item__value">
                  {{ form.promptTemplates.classificationHint ? '已自定义（' + form.promptTemplates.classificationHint.length + ' 字）' : '留空，使用系统默认' }}；用于项目、模块、状态、处理人等识别场景
                </div>
              </div>
            </div>
          </el-card>

          <!-- 提示词模板设置弹窗：正文较长收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="promptTemplateDialogVisible"
            title="提示词模板设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form label-width="150px">
              <el-form-item label="分类提示词">
                <el-input
                  v-model="form.promptTemplates.classificationHint"
                  type="textarea"
                  :rows="10"
                  placeholder="用于项目、模块、状态、处理人等识别场景"
                />
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="promptTemplateDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
</template>

<script setup name="TicketSyncInboundFlow">
  import { inject, ref } from 'vue';
import UserSelect from '@/views/ticket/components/UserSelect.vue';
import MentionRuleEditor from '../components/MentionRuleEditor.vue';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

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

  // ③ 摘要卡提取字段编码 → 中文名（与弹窗内 checkbox 文案一致）
  const aiSyncExtractFieldLabels = {
    storeName: '门店名称',
    posNo: 'POS编号',
    scoNo: 'SCO编号',
    logDate: '日志日期',
    versionKey: '版本号',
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
