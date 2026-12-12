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
                <span>飞书统一凭证</span>
                <el-tag type="info" effect="plain">统一凭证基座（appId/appSecret）</el-tag>
              </div>
            </template>
            <el-form :model="form.feishuAuth" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="飞书 appId">
                    <el-input v-model="form.feishuAuth.appId" placeholder="开放平台应用 app_id" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="飞书 appSecret">
                    <el-input
                      v-model="form.feishuAuth.appSecret"
                      show-password
                      placeholder="开放平台应用 app_secret"
                    />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>多维表格公共配置</span>
                <el-tag type="info" effect="plain">公共覆盖基座</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="bitableCommonDialogVisible = true"
                >
                  设置
                </el-button>
              </div>
            </template>
            <div class="card-summary-grid">
              <div class="card-summary-item">
                <div class="card-summary-item__label">默认表配置</div>
                <div class="card-summary-item__value">
                  appToken {{ form.bitableCommon.appToken ? '已配置' : '未配置' }} / tableId
                  {{ form.bitableCommon.tableId ? '已配置' : '未配置' }} / viewId
                  {{ form.bitableCommon.viewId ? '已配置' : '未配置' }}；分页大小
                  {{ form.bitableCommon.pageSize || 500 }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">默认过滤条件</div>
                <div class="card-summary-item__value">
                  {{ form.bitableCommon.filterFormula ? '已配置 JSON 过滤' : '未配置' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 多维表格公共配置设置弹窗：连接与过滤配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitableCommonDialogVisible"
            title="多维表格公共配置设置"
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
                      placeholder="可选，留空回退「统一凭证」"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="appSecret">
                    <el-input
                      v-model="form.bitableCommon.appSecret"
                      type="password"
                      show-password
                      placeholder="与 appId 成对填写，留空回退「统一凭证」"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="默认 appToken">
                    <el-input
                      v-model="form.bitableCommon.appToken"
                      placeholder="供汇总、催办、邮箱补全、主动拉取默认继承"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="默认 tableId">
                    <el-input
                      v-model="form.bitableCommon.tableId"
                      placeholder="默认多维表格 tableId"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="默认 viewId">
                    <el-input v-model="form.bitableCommon.viewId" placeholder="可选，默认表视图" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="默认分页大小">
                    <el-input-number
                      v-model="form.bitableCommon.pageSize"
                      :min="1"
                      :max="500"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="默认过滤条件JSON">
                    <el-input
                      v-model="form.bitableCommon.filterFormula"
                      type="textarea"
                      :rows="3"
                      placeholder='可选；各模块未单独配置时继承，例如 {"conjunction":"and","conditions":[{"field_name":"状态","operator":"contains","value":["处理中"]}]}'
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <div class="mapping-desc">
                    工单汇总统计、按人催办、群消息补全、外部推送邮箱补全、主动拉取默认继承这里的多维配置；
                    各自模块填了同名字段时，以模块自身配置为准。appId/appSecret 留空时凭证按「多维表格公共配置 → 统一凭证」顺序兜底：
                    全部置空即全站走统一凭证。
                  </div>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="bitableCommonDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>连接解析预览</span>
                <el-tag type="info" effect="plain">只读：展示各使用方实际生效的连接配置</el-tag>
                <HelpTip :width="440">
                  <p>解析顺序：模块自身配置 → 多维表格公共配置 → 统一凭证；留空的覆盖字段不会覆盖继承值。</p>
                  <p>修改请在各模块卡片的「连接与凭证覆盖」中填写，公共默认值在「多维表格公共配置」维护。</p>
                </HelpTip>
              </div>
            </template>
            <el-table
              :data="connectionPreviewRows"
              border
              size="small"
              class="connection-preview-table mt8"
            >
              <el-table-column label="使用方" min-width="180">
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
                <span>飞书多维表格主动拉取</span>
                <el-tag type="warning" effect="plain">定时调度、过滤条件与字段映射</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="bitablePullDialogVisible = true"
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
                    v-model="form.bitablePull.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；分页大小 {{ form.bitablePull.pageSize || 500 }}；强制同步：
                  <el-switch
                    v-model="form.bitablePull.forceSync"
                    inline-prompt
                    active-text="是"
                    inactive-text="否"
                    size="small"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">字段映射</div>
                <div class="card-summary-item__value">
                  {{ form.bitablePull.fieldMappings.length }} 条多维字段→接口字段映射规则
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">冲突策略</div>
                <div class="card-summary-item__value">
                  {{ form.bitablePull.conflictPolicy === 'overwrite' ? '覆盖（以多维表格数据为准）' : '跳过（SN 直连来源单不覆盖）' }}；SN 前缀过滤 {{ (form.bitablePull.skipNumberPrefixes || []).length }} 个
                </div>
              </div>
            </div>
          </el-card>

          <!-- 飞书多维表格主动拉取设置弹窗：调度/连接覆盖/冲突策略/字段映射收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitablePullDialogVisible"
            title="飞书多维表格主动拉取设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.bitablePull" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用主动拉取">
                    <el-switch
                      v-model="form.bitablePull.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="来源系统标识">
                    <el-input
                      v-model="form.bitablePull.sourceSystem"
                      placeholder="如 feishu_bitable_pull"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="分页大小">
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
                        <span class="override-collapse__title">连接与过滤覆盖（可选）</span>
                        <span class="override-collapse__hint"
                          >appToken / tableId / viewId / 过滤条件留空时依次继承：本模块 →
                          多维表格公共配置；实际生效值见「连接解析预览」</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 appToken">
                            <el-input
                              v-model="form.bitablePull.appToken"
                              placeholder="为空继承公共配置"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 tableId">
                            <el-input
                              v-model="form.bitablePull.tableId"
                              placeholder="为空继承公共配置"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 viewId">
                            <el-input
                              v-model="form.bitablePull.viewId"
                              placeholder="为空继承公共配置"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :span="24">
                          <el-form-item label="过滤条件JSON">
                            <el-input
                              v-model="form.bitablePull.filterFormula"
                              type="textarea"
                              :rows="3"
                              placeholder='可选；任务参数未覆盖时按此条件主动查询，如 {"conjunction":"and","conditions":[{"field_name":"(RD)工單狀態","operator":"contains","value":["3. 待产研处理"]}]}'
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="工单号字段">
                    <el-input
                      v-model="form.bitablePull.ticketNoField"
                      placeholder="用于说明，多数情况由字段映射给 ticketNo"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="更新时间字段">
                    <el-input
                      v-model="form.bitablePull.updatedAtField"
                      placeholder="如 更新时间；默认时间窗口过滤字段之一"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="排序字段">
                    <el-input
                      v-model="form.bitablePull.sortField"
                      placeholder="预留；当前仅保存说明"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="写入记录链接">
                    <el-switch
                      v-model="form.bitablePull.includeRecordUrl"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="强制同步">
                    <el-switch
                      v-model="form.bitablePull.forceSync"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启后忽略本地快照去重，重新拉取远端数据入库并触发后处理
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="来源冲突策略">
                    <el-select v-model="form.bitablePull.conflictPolicy" style="width: 100%">
                      <el-option label="跳过（SN 直连来源单不覆盖）" value="skip" />
                      <el-option label="覆盖（以多维表格数据为准）" value="overwrite" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      SN 号段单或 SN 直连维护的存量单拉取到时按此策略处理，默认跳过防交叉覆盖
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="SN 单号前缀过滤">
                    <el-select
                      v-model="form.bitablePull.skipNumberPrefixes"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      :disabled="form.bitablePull.conflictPolicy === 'overwrite'"
                      placeholder="回车添加前缀，默认 INC / SCTASK"
                      style="width: 100%"
                    >
                      <el-option label="INC" value="INC" />
                      <el-option label="SCTASK" value="SCTASK" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      单号命中这些前缀的记录视为 SN 直连维护，拉取时跳过；策略为覆盖时此过滤不生效
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="字段映射">
                    <el-button
                      type="primary"
                      plain
                      size="small"
                      @click="bitableMappingDialogVisible = true"
                    >
                      字段映射设置（{{ form.bitablePull.fieldMappings.length }} 条）
                    </el-button>
                    <span class="mapping-desc" style="margin-left: 12px"
                      >多维字段→接口字段的映射规则，点击按钮在弹窗中维护</span
                    >
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="bitablePullDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <!-- 多维表格主动拉取-字段映射设置弹窗：映射表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="bitableMappingDialogVisible"
            title="多维表格字段映射设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.bitablePull" label-width="150px">
              <el-form-item label="字段映射">
                <div class="mapping-desc mb8">
                  "多维字段"支持下拉选择或手动输入。点击"读取表格字段"会按当前多维配置读取字段元数据，不受主动拉取过滤条件和时间窗口影响。
                </div>
                <div class="mb8">
                  <el-button
                    size="small"
                    :loading="bitablePullFieldsLoading"
                    @click="handlePreviewBitablePullFields"
                  >
                    读取表格字段
                  </el-button>
                  <span
                    v-if="bitablePullFieldOptions.length"
                    class="mapping-desc"
                    style="margin-left: 12px"
                  >
                    已读取 {{ bitablePullFieldOptions.length }} 个字段
                  </span>
                </div>
                <el-table :data="form.bitablePull.fieldMappings" border size="small">
                  <el-table-column label="多维字段" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.sourceField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        placeholder="选择表格字段或手动输入"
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
                  <el-table-column label="接口字段" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.targetField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        placeholder="选择外部字段模型中的字段"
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
                  <el-table-column label="默认值" min-width="180">
                    <template #default="scope">
                      <el-input
                        v-model="scope.row.defaultValue"
                        placeholder="为空时可回填默认值"
                      />
                    </template>
                  </el-table-column>
                  <el-table-column label="多值分隔符" width="120">
                    <template #default="scope">
                      <el-input v-model="scope.row.joinSeparator" placeholder="," />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="80" align="center">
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
                    >新增映射</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="bitableMappingDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>外部推送多维表格邮箱补全</span>
                <el-tag type="warning" effect="plain">外部推送记录邮箱补全</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="externalSyncBitableDialogVisible = true"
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
                    v-model="form.externalSyncBitable.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">工作方式</div>
                <div class="card-summary-item__value">
                  外部推送传入的 recordId 查询多维表格固定人员字段补全邮箱；连接覆盖点右上角「设置」维护
                </div>
              </div>
            </div>
          </el-card>

          <!-- 邮箱补全设置弹窗：连接与凭证覆盖收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="externalSyncBitableDialogVisible"
            title="外部推送多维表格邮箱补全设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.externalSyncBitable" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用邮箱补全">
                    <el-switch
                      v-model="form.externalSyncBitable.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-collapse class="override-collapse">
                    <el-collapse-item name="connection">
                      <template #title>
                        <span class="override-collapse__title">连接与凭证覆盖（可选）</span>
                        <span class="override-collapse__hint"
                          >留空时依次继承：本模块 → 多维表格公共配置 →
                          统一凭证；实际生效值见「连接解析预览」</span
                        >
                      </template>
                      <el-row :gutter="16">
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 appToken">
                            <el-input
                              v-model="form.externalSyncBitable.appToken"
                              placeholder="飞书多维表格应用 Token"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 tableId">
                            <el-input
                              v-model="form.externalSyncBitable.tableId"
                              placeholder="飞书多维表格表ID"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="多维 viewId">
                            <el-input
                              v-model="form.externalSyncBitable.viewId"
                              placeholder="可选，不填默认表视图"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appId">
                            <el-input
                              v-model="form.externalSyncBitable.appId"
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :xs="24" :md="12">
                          <el-form-item label="飞书 appSecret">
                            <el-input
                              v-model="form.externalSyncBitable.appSecret"
                              show-password
                              placeholder="覆盖统一凭证（可选）"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </el-collapse-item>
                  </el-collapse>
                </el-col>
                <el-col :span="24">
                  <div class="mapping-desc">
                    外部推送传入的 <code>recordId</code> 会作为飞书多维表格记录ID查询固定字段：
                    <code>(IT) L1 PIC</code>、<code>1.5 当前负责人</code>、<code>当前负责人</code>。
                    当前块未填写的多维凭证会继承"多维表格公共配置"。
                  </div>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="externalSyncBitableDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'remote'">
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>远端同步链接</span>
                <el-tag type="warning" effect="plain">内网定时拉取公网工单的连接配置</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="remoteSyncDialogVisible = true"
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
                    v-model="form.remoteSync.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；抓取超时 {{ form.remoteSync.timeoutSec || 60 }} 秒；每次拉取
                  {{ form.remoteSync.limit || 50 }} 条
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">拉取 / 回写地址</div>
                <div class="card-summary-item__value">
                  {{ form.remoteSync.pullUrl ? '已配置' : '未配置' }} /
                  {{ form.remoteSync.ackUrl ? '已配置' : '未配置' }}；消费者
                  {{ form.remoteSync.consumer || '未配置' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">凭证绑定</div>
                <div class="card-summary-item__value">
                  {{ form.remoteSync.credentialBindingId ? '已绑定 API Key' : '未绑定' }}；包含已关闭：
                  {{ form.remoteSync.includeClosed ? '是' : '否' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- 远端同步设置弹窗：连接与凭证配置收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="remoteSyncDialogVisible"
            title="远端同步链接设置"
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
                  <el-form-item label="启用远端同步" prop="enabled">
                    <el-switch
                      v-model="form.remoteSync.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="抓取超时(秒)" prop="timeoutSec">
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
                  <el-form-item label="拉取地址" prop="pullUrl">
                    <el-input
                      v-model="form.remoteSync.pullUrl"
                      placeholder="https://example.com/api/tickets/pending"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="回写地址" prop="ackUrl">
                    <el-input
                      v-model="form.remoteSync.ackUrl"
                      placeholder="https://example.com/api/tickets/ack"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="消费者标识" prop="consumer">
                    <el-input
                      v-model="form.remoteSync.consumer"
                      placeholder="例如 public-ticket-sync"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="每次拉取数量" prop="limit">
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
                  <el-form-item label="包含已关闭" prop="includeClosed">
                    <el-switch
                      v-model="form.remoteSync.includeClosed"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="凭证绑定">
                    <el-select
                      v-model="form.remoteSync.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      placeholder="选择远端同步 API Key 绑定"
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
                  ><el-form-item label="Origin（可选）"
                    ><el-input
                      v-model="form.remoteSync.origin"
                      placeholder="仅填写非敏感 Origin 请求头" /></el-form-item
                ></el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="remoteSyncDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'snow'">
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>ServiceNow 拉取</span>
                <el-tag type="warning" effect="plain">Table API 只读拉取，增量按更新时间窗口</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="snowPullDialogVisible = true"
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
                    v-model="form.snowPull.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；凭证绑定 {{ form.snowPull.credentialBindingId ? '已绑定' : '未绑定' }}；增量窗口
                  {{ form.snowPull.windowMinutes || 30 }} 分钟
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">评论同步 / 对账 / 回写</div>
                <div class="card-summary-item__value">
                  评论同步：<el-switch
                    v-model="form.snowPull.commentSync.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  对账：<el-switch
                    v-model="form.snowPull.reconcile.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  回写多维表格：<el-switch
                    v-model="form.snowPull.bitableWriteback.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">接单回写</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.snowPull.ackWrite.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />
                  <span v-if="form.snowPull.ackWrite.enabled" style="margin-left: 8px">
                    {{ form.snowPull.ackWrite.dryRun ? '演练模式' : '正式写入' }}；指派
                    {{ form.snowPull.ackWrite.assignTo || '未配置' }}
                  </span>
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">拉取表</div>
                <div class="card-summary-item__value">
                  {{ (form.snowPull.tables || []).map((table) => table.table).join('、') || '未配置' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- ServiceNow 拉取设置弹窗：连接/窗口/冲突策略/评论同步/对账/回写收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="snowPullDialogVisible"
            title="ServiceNow 拉取设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.snowPull" label-width="150px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用 ServiceNow 拉取">
                    <el-switch
                      v-model="form.snowPull.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      启用后需在「定时任务」页登记对应定时任务才会拉取：任务注册键选
                      module_task.scheduler_maintenance.pull_service_now_ticket_sync（下拉可搜"ServiceNow 工单拉取"）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="实例地址">
                    <el-input
                      v-model="form.snowPull.instanceUrl"
                      placeholder="如 https://dfiretailgroupdev.service-now.com"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="凭证绑定">
                    <el-select
                      v-model="form.snowPull.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      placeholder="选择 basic_auth 投影的 ServiceNow 账密绑定"
                    >
                      <el-option
                        v-for="item in snowCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      需在「统一凭证管理」创建 basic_auth 投影、业务类型 ticket_servicenow_pull 的绑定
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="增量窗口(分钟)">
                    <el-input-number
                      v-model="form.snowPull.windowMinutes"
                      :min="5"
                      :max="1440"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      实际窗口 = 该值 × 重叠倍数；按 sys_updated_on 增量，重复拉取靠快照去重
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="窗口重叠倍数">
                    <el-input-number
                      v-model="form.snowPull.windowOverlapMultiplier"
                      :min="1"
                      :max="10"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="分页大小">
                    <el-input-number
                      v-model="form.snowPull.pageSize"
                      :min="1"
                      :max="1000"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="覆盖叠加窗口">
                    <el-switch
                      v-model="form.snowPull.overrideApplyWindow"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      开：查询覆盖与增量窗口同时生效（每条查询自动追加 sys_updated_on 条件）；关：覆盖条件全量拉取（全量补数用）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="来源冲突策略">
                    <el-select v-model="form.snowPull.conflictPolicy" style="width: 100%">
                      <el-option label="跳过（多维表格来源单不覆盖）" value="skip" />
                      <el-option label="覆盖（以 ServiceNow 数据为准）" value="overwrite" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      工单号与多维表格拉取的存量单冲突时按此策略处理，默认跳过防交叉覆盖
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="同步SN备注评论">
                    <el-switch
                      v-model="form.snowPull.commentSync.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      独立评论通道：按 journal 条目幂等写入工单评论，不影响工单版本与后处理
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="包含内部工作日志">
                    <el-switch
                      v-model="form.snowPull.commentSync.includeWorkNotes"
                      :disabled="!form.snowPull.commentSync.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      work_notes 为 SN 侧内部讨论（敏感），默认只同步客户可见备注 comments
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="强制同步">
                    <el-switch
                      v-model="form.snowPull.forceSync"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      全量补数用：配合某表查询覆盖放宽条件后开启，跑完恢复
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">SN 接单回写（assigned_to）</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用接单回写">
                    <el-switch
                      v-model="form.snowPull.ackWrite.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      对本轮新建且同步成功的工单把 assigned_to 写回 SN 表示平台已接单；SN 侧已有指派人的单自动跳过，存量单不补写
                    </div>
                    <div class="switch-inline-desc__text">
                      无需登记定时任务：跟随 ServiceNow 拉取任务在每轮拉取后执行
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="演练模式">
                    <el-switch
                      v-model="form.snowPull.ackWrite.dryRun"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启时只记录将回写的工单不真写 SN，观察候选清单无误后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="指派值">
                    <el-input
                      v-model="form.snowPull.ackWrite.assignTo"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      placeholder="SN 用户 sys_id 或显示名"
                    />
                    <div class="switch-inline-desc__text">
                      写入 SN assigned_to 的值；sys_id 获取：后台 sys_user.list 打开目标账号，URL 中 sys_id 参数即所需值，
                      或用读凭据调 GET /api/now/table/sys_user?sysparm_query=user_name=账号 反查
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="指派值形态">
                    <el-select
                      v-model="form.snowPull.ackWrite.assignToIsDisplayValue"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      style="width: 100%"
                    >
                      <el-option label="sys_id（直写，推荐）" :value="false" />
                      <el-option label="显示名（SN 自行解析）" :value="true" />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      显示名形态通过 sysparm_input_display_value=true 提交，SN 按文本解析用户
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="写凭据绑定">
                    <el-select
                      v-model="form.snowPull.ackWrite.writeCredentialBindingId"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      filterable
                      clearable
                      style="width: 100%"
                      placeholder="留空复用上方拉取凭据"
                    >
                      <el-option
                        v-for="item in snowWriteCredentialOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                      />
                    </el-select>
                    <div class="switch-inline-desc__text">
                      选配：SN 账号无写权限时可另建 basic_auth 投影、业务类型 ticket_servicenow_write 的绑定；留空则复用拉取凭据
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="失败重试次数">
                    <el-input-number
                      v-model="form.snowPull.ackWrite.retryAttempts"
                      :disabled="!form.snowPull.ackWrite.enabled"
                      :min="0"
                      :max="5"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      网络异常/5xx/429 等可重试错误的当轮立即重试次数；401/403 鉴权类不重试
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">SN 工单对账（失联回刷）</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用对账">
                    <el-switch
                      v-model="form.snowPull.reconcile.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      按工单号反查 SN 真实状态，回刷已离开拉取过滤范围的工单（返给用户/关闭/改组后拉取链路看不到）
                    </div>
                    <div class="switch-inline-desc__text">
                      启用后需在「定时任务」页登记对应定时任务才会执行：任务注册键选
                      module_task.scheduler_maintenance.reconcile_service_now_ticket_sync（下拉可搜"ServiceNow 工单对账"），
                      建议每天 1 次或数小时 1 次；上线先保持演练模式
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="演练模式">
                    <el-switch
                      v-model="form.snowPull.reconcile.dryRun"
                      :disabled="!form.snowPull.reconcile.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启时只记录将对账出的动作不写库，观察差集无误杀后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="候选状态">
                    <el-select
                      v-model="form.snowPull.reconcile.candidateStatuses"
                      :disabled="!form.snowPull.reconcile.enabled"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="仅这些状态的 SN 来源工单参与对账"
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
                  <el-form-item label="兜底状态">
                    <el-select
                      v-model="form.snowPull.reconcile.missingStatus"
                      :disabled="!form.snowPull.reconcile.enabled"
                      clearable
                      filterable
                      allow-create
                      default-first-option
                      placeholder="SN 反查不到工单时置入的状态，留空跳过"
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
                  <el-form-item label="单批反查条数">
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
                  <el-form-item label="保护期(分钟)">
                    <el-input-number
                      v-model="form.snowPull.reconcile.minAgeMinutes"
                      :disabled="!form.snowPull.reconcile.enabled"
                      :min="0"
                      :max="1440"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      最近更新过的单跳过本轮对账，防与拉取链路竞态误判
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="legacy单参与">
                    <el-switch
                      v-model="form.snowPull.reconcile.legacyEnabled"
                      :disabled="!form.snowPull.reconcile.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      无 SN 拉取标记的历史单（多维表格等来源）是否参与对账
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="legacy终态名单">
                    <el-select
                      v-model="form.snowPull.reconcile.legacyFinalStatuses"
                      :disabled="!form.snowPull.reconcile.enabled || !form.snowPull.reconcile.legacyEnabled"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      placeholder="legacy 单仅当 SN 状态映射结果落在名单内才回刷"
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
                      默认只认已关闭：防止 SN 粗粒度状态把多维表格维护的细粒度状态（如待验证）打粗
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">SN 回写多维表格（变更同步）</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用回写">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      SN 同步产生的工单变更反向回写目标多维表格：按下方查找字段反查记录，查到则按映射更新，查不到可新增；
                      延后后处理阶段执行（只有快照变化的单才触发），无需登记额外定时任务
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="演练模式">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.dryRun"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启时只计算差异不真写（日志透出"将写入什么"），验证字段映射与选项值无误后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="独立飞书应用">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appId"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      placeholder="留空回退多维表格公共配置 → 统一凭证"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="独立应用 appSecret">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appSecret"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      type="password"
                      show-password
                      placeholder="独立应用的 appSecret，与 appId 成对填写"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="目标 appToken">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.appToken"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      placeholder="留空回退「多维表格公共配置」的默认 appToken"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="目标 tableId">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.tableId"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      placeholder="留空回退「多维表格公共配置」的默认 tableId"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="查找模式">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.mode"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      style="width: 100%"
                    >
                      <el-option label="按字段反查（推荐）" value="field_match" />
                      <el-option label="优先用已存记录ID（无则降级反查）" value="record_id" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="反查字段">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.bitableField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择表格列标题或手动输入，如 工单编号"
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
                  <el-form-item label="对应内部字段">
                    <el-select
                      v-model="form.snowPull.bitableWriteback.lookup.ticketField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择内部字段或手动输入，如 ticket_no"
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
                  <el-form-item label="查不到时新增">
                    <el-switch
                      v-model="form.snowPull.bitableWriteback.createWhenMissing"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      inline-prompt
                      active-text="新增"
                      inactive-text="跳过"
                    />
                    <div class="switch-inline-desc__text">
                      反查不到记录时是否按字段映射创建新记录
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="触发条件表达式">
                    <el-input
                      v-model="form.snowPull.bitableWriteback.condition"
                      :disabled="!form.snowPull.bitableWriteback.enabled"
                      placeholder="留空=全部同步变更单；示例：status in ['resolved','closed']"
                    />
                    <div class="switch-inline-desc__text">
                      群推送路由同款条件语法（==、!=、in、has、contains、and/or）；解析失败按不命中处理
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="回写字段映射">
                    <div class="mb8">
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        :disabled="!form.snowPull.bitableWriteback.enabled"
                        @click="addSnowWritebackMapping"
                      >
                        添加映射
                      </el-button>
                      <el-button
                        size="small"
                        :disabled="!form.snowPull.bitableWriteback.enabled"
                        :loading="snowWritebackFieldsLoading"
                        @click="handlePreviewSnowWritebackFields"
                      >
                        读取表格字段
                      </el-button>
                      <span
                        v-if="snowWritebackFieldOptions.length"
                        class="mapping-desc"
                        style="margin-left: 12px"
                      >
                        已读取 {{ snowWritebackFieldOptions.length }} 个字段
                      </span>
                    </div>
                    <el-table
                      v-if="form.snowPull.bitableWriteback.fieldMappings.length"
                      :data="form.snowPull.bitableWriteback.fieldMappings"
                      border
                      size="small"
                      style="margin-top: 8px"
                    >
                      <el-table-column label="表格列名" min-width="180">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.bitableField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择表格字段或手动输入"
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
                      <el-table-column label="内部字段" min-width="200">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.ticketField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择内部字段或手动输入"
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
                      <el-table-column label="写入类型" width="130">
                        <template #default="scope">
                          <el-select v-model="scope.row.valueType" style="width: 100%">
                            <el-option label="文本" value="text" />
                            <el-option label="单选" value="single_select" />
                            <el-option label="人员(open_id)" value="user" />
                            <el-option label="日期" value="date" />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column label="选项映射/邮箱字段" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-if="scope.row.valueType === 'single_select'"
                            v-model="scope.row.valueMapText"
                            placeholder="内部值=选项文本，逗号分隔，如 processing=处理中,closed=已关闭"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'user'"
                            v-model="scope.row.emailField"
                            placeholder="open_id 解析用邮箱来源内部字段，如 current_assignee_email"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column label="操作" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            size="small"
                            @click="removeSnowWritebackMapping(scope.$index)"
                          >
                            删除
                          </el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="switch-inline-desc__text">
                      单选类型写入值必须与表格选项文本完全一致，用选项映射转换（内部状态码→选项文本）；
                      人员类型按邮箱解析 open_id（解析不到退回姓名匹配群成员缓存），解析不到跳过该字段并告警；
                      更新前先对比记录现值，无差异不写（防与拉取链路回环）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">SN 模块回填（多维表格 → 系统）</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用回填">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      定时任务从多维表格按工单号反查"系统模块"列，回填系统内模块为空的 SN 直连单；
                      只补空不覆盖（已有模块的单不动），启用后需在任务管理登记定时任务
                      backfill_service_now_module_from_bitable（建议 30 分钟一轮）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="演练模式">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.dryRun"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启时只统计"将回填哪些单、解析结果是什么"不写库，验证解析准确后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="数据源 appToken">
                    <el-input
                      v-model="form.snowPull.bitableModuleBackfill.appToken"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      placeholder="留空回退多维表格公共配置"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="数据源 tableId">
                    <el-input
                      v-model="form.snowPull.bitableModuleBackfill.tableId"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      placeholder="留空回退多维表格公共配置"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="工单号反查列">
                    <el-select
                      v-model="form.snowPull.bitableModuleBackfill.ticketNoField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择表格列标题或手动输入，如 (IT)SNow工单号_TICKET_NO"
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
                  <el-form-item label="系统模块列">
                    <el-select
                      v-model="form.snowPull.bitableModuleBackfill.moduleField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择表格列标题或手动输入，如 系统模块"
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
                  <el-form-item label="单次回填上限">
                    <el-input-number
                      v-model="form.snowPull.bitableModuleBackfill.maxTicketsPerRun"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      :min="0"
                      :max="500"
                      :step="10"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      每轮任务最多回填的工单数，0=不限制；存量首轮回填量大时用限流控制分派通知噪音
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回填后补人">
                    <el-switch
                      v-model="form.snowPull.bitableModuleBackfill.replayAssignment"
                      :disabled="!form.snowPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      回填成功后重放工单→人员映射规则：只给当前处理人为空的纯邮箱兜底单补人，已有处理人不动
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
                        active-text="拉取"
                        inactive-text="停用"
                      />
                      <el-input
                        v-model="snowTable.queryOverride"
                        type="textarea"
                        :rows="2"
                        placeholder="查询覆盖（可选）：每行一条编码查询，非空时整体替换默认的 sys_updated_on 窗口条件；多条查询会遍历拉取并按 sys_id 去重（用于拆分括号语义，如 (组池) AND (未指派 OR RTA Support) 写成两条）"
                        style="margin-top: 6px"
                      />
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        @click="openSnowMappingDialog(snowTable, snowTableIndex)"
                      >
                        字段映射设置（{{ snowTable.fieldMappings.length }} 条）
                      </el-button>
                      <span class="mapping-desc" style="margin-left: 12px"
                        >留空使用内置默认映射（number→ticketNo、state→ticketStatus、u_dfi_subcategory→ticketModle 等）</span
                      >
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="snowPullDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>

          <!-- SN 拉取-字段映射设置弹窗：映射表内容较多收进弹窗维护；配置跟随页面底部"保存配置"一起保存 -->
          <el-dialog
            v-model="snowMappingDialogVisible"
            :title="`ServiceNow 字段映射设置${snowActiveMappingTable ? '（' + snowActiveMappingTable.table + '）' : ''}`"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form label-width="150px">
              <el-form-item :label="snowActiveMappingTable?.table || '字段映射'">
                <el-table
                  :data="snowActiveMappingTable ? snowActiveMappingTable.fieldMappings : []"
                  border
                  size="small"
                >
                  <el-table-column label="ServiceNow 字段" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.sourceField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        placeholder="选择 SN 字段或手动输入"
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
                  <el-table-column label="接口字段" min-width="220">
                    <template #default="scope">
                      <el-select
                        v-model="scope.row.targetField"
                        filterable
                        allow-create
                        default-first-option
                        style="width: 100%"
                        placeholder="选择外部字段模型中的字段"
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
                  <el-table-column label="操作" width="80" align="center">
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
                    >新增映射</el-button
                  >
                </div>
              </el-form-item>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="snowMappingDialogVisible = false">完成</el-button>
            </template>
          </el-dialog>
  </template>

  <template v-else-if="sourceGroup === 'sg'">
          <!-- SG 工单拉取卡片：摘要卡 + 设置弹窗形态；按 SN 拉取同模式接入公共入库链路；配置跟随页面底部"保存配置"一起保存 -->
          <el-card shadow="never" class="sync-config-card mt16">
            <template #header>
              <div class="sync-card-header">
                <span>SG 工单拉取</span>
                <el-tag type="warning" effect="plain">OTRS 前端抓取，映射入内部模型走公共链路</el-tag>
                <el-button
                  type="primary"
                  plain
                  size="small"
                  class="card-setting-btn"
                  @click="sgPullDialogVisible = true"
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
                    v-model="form.sgPull.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                  />；凭证绑定 {{ form.sgPull.credentialBindingId ? '已绑定' : '未绑定' }}；演练模式
                  {{ form.sgPull.dryRun ? '开' : '关' }}；冲突策略
                  {{ form.sgPull.conflictPolicy === 'overwrite' ? '覆盖' : '让位' }}
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">单轮限量 / 重试</div>
                <div class="card-summary-item__value">
                  单轮最多 {{ form.sgPull.maxTickets || 50 }} 单；重试 {{ form.sgPull.maxRetries || 3 }} 次 /
                  退避 {{ form.sgPull.retryDelaySec || 2 }} 秒
                </div>
              </div>
              <div class="card-summary-item">
                <div class="card-summary-item__label">回写多维表格</div>
                <div class="card-summary-item__value">
                  <el-switch
                    v-model="form.sgPull.bitableWriteback.enabled"
                    inline-prompt
                    active-text="开"
                    inactive-text="关"
                    size="small"
                  />；{{ form.sgPull.bitableWriteback.appToken ? `token ${form.sgPull.bitableWriteback.appToken.slice(0, 8)}...` : '未配置' }}
                </div>
              </div>
            </div>
          </el-card>

          <!-- SG 工单拉取设置弹窗：连接/限量/冲突/字段映射/回写收进弹窗维护 -->
          <el-dialog
            v-model="sgPullDialogVisible"
            title="SG 工单拉取设置"
            class="config-dialog"
            append-to-body
            destroy-on-close
            v-bind="configDialogAttrs"
          >
            <el-form :model="form.sgPull" label-width="160px">
              <el-row :gutter="16">
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用 SG 工单拉取">
                    <el-switch
                      v-model="form.sgPull.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      启用后需在「定时任务」页登记任务：module_task.scheduler_maintenance.pull_sg_otrs_ticket_sync（下拉可搜"SG 工单提取"）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="演练模式">
                    <el-switch
                      v-model="form.sgPull.dryRun"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      只抓取与判定不写库；任务日志输出 dryRunCandidates（工单号/是否新单），核对映射结果后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="OTRS 域名">
                    <el-input v-model="form.sgPull.host" placeholder="helpdesk.css1983.com" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="凭证绑定">
                    <el-select
                      v-model="form.sgPull.credentialBindingId"
                      filterable
                      clearable
                      style="width: 100%"
                      placeholder="选择 basic_auth 投影的 OTRS 客服账密绑定"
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
                  <el-form-item label="来源冲突策略">
                    <el-select v-model="form.sgPull.conflictPolicy" style="width: 100%">
                      <el-option label="让位（存量单属多维表格拉取时跳过）" value="skip" />
                      <el-option label="覆盖（SG 数据为准）" value="overwrite" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="附件策略">
                    <el-select v-model="form.sgPull.attachmentMode" style="width: 100%">
                      <el-option label="自动（URL 可直连存链接，否则传飞书）" value="auto" />
                      <el-option label="一律传飞书" value="always_upload" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="单请求超时（秒）">
                    <el-input-number v-model="form.sgPull.timeoutSec" :min="5" :max="120" style="width: 100%" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="单轮限量（单）">
                    <el-input-number v-model="form.sgPull.maxTickets" :min="1" :max="500" style="width: 100%" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="增量窗口(分钟)">
                    <div style="display: flex; gap: 8px; width: 100%">
                      <el-input-number v-model="form.sgPull.windowMinutes" :min="5" :max="1440" style="flex: 1" />
                      <el-input-number v-model="form.sgPull.windowOverlapMultiplier" :min="1" :max="10" style="flex: 1" />
                    </div>
                    <div class="switch-inline-desc__text">
                      按工单更新时间增量拉取（所有状态进窗，含关闭单），实际窗口=基数×重叠倍数；重复拉到的靠快照去重
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="状态过滤（可选）">
                    <el-input v-model="form.sgPull.searchStatesText" placeholder="留空=全部状态；如 Closed,Resolved" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="关闭时间窗全量拉取">
                    <el-switch
                      v-model="form.sgPull.disableTimeWindow"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">全量补数/首轮初始化用，注意单轮限量</div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="重试次数 / 退避（秒）">
                    <div style="display: flex; gap: 8px; width: 100%">
                      <el-input-number v-model="form.sgPull.maxRetries" :min="1" :max="10" style="flex: 1" />
                      <el-input-number v-model="form.sgPull.retryDelaySec" :min="1" :max="30" style="flex: 1" />
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="字段映射覆盖">
                    <el-table :data="form.sgPull.fieldMappings" size="small" border>
                      <el-table-column label="OTRS 字段" width="220">
                        <template #default="{ row }">
                          <el-select
                            v-model="row.sourceField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择 OTRS 字段或手动输入"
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
                      <el-table-column label="内部字段" width="220">
                        <template #default="{ row }">
                          <el-select
                            v-model="row.targetField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择外部字段模型中的字段"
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
                      <el-table-column label="操作" width="80">
                        <template #default="{ $index }">
                          <el-button type="danger" link @click="form.sgPull.fieldMappings.splice($index, 1)">删除</el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div class="mt8">
                      <el-button
                        type="primary"
                        link
                        icon="Plus"
                        @click="form.sgPull.fieldMappings.push({ sourceField: '', targetField: '' })"
                        >新增映射</el-button
                      >
                      <span class="switch-inline-desc__text" style="margin-left: 8px">
                        留空使用内置默认映射（Ticket No→工单号 / Title→标题 / Email Content→描述 / Queue→模块 / Site→商家 / State→状态 / Created→创建时间 / Customer Email→报告人邮箱）
                      </span>
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="回写多维表格">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      复用 SN 回写模式：工单变更按映射查目标表记录，查到更新 / 查不到新增；仅作用于 SG 拉取场景的单
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回写目标表 appToken">
                    <el-input v-model="form.sgPull.bitableWriteback.appToken" placeholder="多维表格 appToken" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回写目标表 tableId">
                    <el-input v-model="form.sgPull.bitableWriteback.tableId" placeholder="数据表 ID" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回写查找模式">
                    <el-select v-model="form.sgPull.bitableWriteback.lookup.mode" style="width: 100%">
                      <el-option label="按字段匹配" value="field_match" />
                      <el-option label="按记录 ID" value="record_id" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回写工单号列">
                    <el-input v-model="form.sgPull.bitableWriteback.lookup.bitableField" placeholder="目标表工单号列名，如 工单编号" />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回写演练模式">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.dryRun"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="查不到新增">
                    <el-switch
                      v-model="form.sgPull.bitableWriteback.createWhenMissing"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="回写字段映射">
                    <div class="mb8">
                      <el-button
                        type="primary"
                        plain
                        size="small"
                        :disabled="!form.sgPull.bitableWriteback.enabled"
                        @click="addSgWritebackMapping"
                      >
                        添加映射
                      </el-button>
                      <el-button
                        size="small"
                        :disabled="!form.sgPull.bitableWriteback.enabled"
                        :loading="sgWritebackFieldsLoading"
                        @click="handlePreviewSgWritebackFields"
                      >
                        读取表格字段
                      </el-button>
                      <span
                        v-if="sgWritebackFieldOptions.length"
                        class="mapping-desc"
                        style="margin-left: 12px"
                      >
                        已读取 {{ sgWritebackFieldOptions.length }} 个字段
                      </span>
                    </div>
                    <el-table
                      v-if="form.sgPull.bitableWriteback.fieldMappings.length"
                      :data="form.sgPull.bitableWriteback.fieldMappings"
                      border
                      size="small"
                      style="margin-top: 8px"
                    >
                      <el-table-column label="表格列名" min-width="180">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.bitableField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择表格字段或手动输入"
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
                      <el-table-column label="内部字段" min-width="200">
                        <template #default="scope">
                          <el-select
                            v-model="scope.row.ticketField"
                            filterable
                            allow-create
                            default-first-option
                            style="width: 100%"
                            placeholder="选择内部字段或手动输入"
                            :disabled="!form.sgPull.bitableWriteback.enabled"
                            :loading="snowWritebackTicketFieldsLoading"
                            @visible-change="handleSnowWritebackTicketFieldSelectVisibleChange"
                            @change="handleSnowWritebackTicketFieldChange(scope.row, $event)"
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
                      <el-table-column label="写入类型" width="130">
                        <template #default="scope">
                          <el-select v-model="scope.row.valueType" style="width: 100%">
                            <el-option label="文本" value="text" />
                            <el-option label="单选" value="single_select" />
                            <el-option label="人员(open_id)" value="user" />
                            <el-option label="日期" value="date" />
                          </el-select>
                        </template>
                      </el-table-column>
                      <el-table-column label="选项映射/邮箱字段" min-width="220">
                        <template #default="scope">
                          <el-input
                            v-if="scope.row.valueType === 'single_select'"
                            v-model="scope.row.valueMapText"
                            placeholder="内部值=选项文本，逗号分隔，如 processing=处理中,closed=已关闭"
                          />
                          <el-input
                            v-else-if="scope.row.valueType === 'user'"
                            v-model="scope.row.emailField"
                            placeholder="open_id 解析用邮箱来源内部字段，如 current_assignee_email"
                          />
                          <span v-else class="mapping-desc">-</span>
                        </template>
                      </el-table-column>
                      <el-table-column label="操作" width="80" align="center">
                        <template #default="scope">
                          <el-button
                            link
                            type="danger"
                            size="small"
                            @click="removeSgWritebackMapping(scope.$index)"
                          >删除</el-button>
                        </template>
                      </el-table-column>
                    </el-table>
                    <div v-else class="mapping-desc" style="margin-top: 8px">
                      暂无映射行：开启回写后点击「添加映射」新增一行，或点「读取表格字段」按目标表列名快速选列
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-divider content-position="left">SG 模块回填（多维表格 → 系统）</el-divider>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="启用回填">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      定时任务从多维表格按工单号反查"系统模块"列，回填系统内模块为空的 SG 提取单；
                      只补空不覆盖（已有模块的单不动），启用后需在任务管理登记定时任务
                      backfill_sg_module_from_bitable（建议 30 分钟一轮）
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回填演练模式">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.dryRun"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="是"
                      inactive-text="否"
                    />
                    <div class="switch-inline-desc__text">
                      开启时只统计"将回填哪些单、解析结果是什么"不写库，验证解析准确后再关
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="数据源 appToken">
                    <el-input
                      v-model="form.sgPull.bitableModuleBackfill.appToken"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      placeholder="留空回退多维表格公共配置"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="数据源 tableId">
                    <el-input
                      v-model="form.sgPull.bitableModuleBackfill.tableId"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      placeholder="留空回退多维表格公共配置"
                    />
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="工单号反查列">
                    <el-select
                      v-model="form.sgPull.bitableModuleBackfill.ticketNoField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择表格列标题或手动输入"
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
                  <el-form-item label="系统模块列">
                    <el-select
                      v-model="form.sgPull.bitableModuleBackfill.moduleField"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      placeholder="选择表格列标题或手动输入，如 系统模块"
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
                  <el-form-item label="单次回填上限">
                    <el-input-number
                      v-model="form.sgPull.bitableModuleBackfill.maxTicketsPerRun"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      :min="0"
                      :max="500"
                      :step="10"
                      style="width: 100%"
                    />
                    <div class="switch-inline-desc__text">
                      每轮任务最多回填的工单数，0=不限制；存量首轮回填量大时用限流控制分派通知噪音
                    </div>
                  </el-form-item>
                </el-col>
                <el-col :xs="24" :md="12">
                  <el-form-item label="回填后补人">
                    <el-switch
                      v-model="form.sgPull.bitableModuleBackfill.replayAssignment"
                      :disabled="!form.sgPull.bitableModuleBackfill.enabled"
                      inline-prompt
                      active-text="开"
                      inactive-text="关"
                    />
                    <div class="switch-inline-desc__text">
                      回填成功后重放工单→人员映射规则（只补空处理人），可能触发分派飞书通知
                    </div>
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
            <template #footer>
              <span class="config-dialog__tip">此处修改跟随页面底部「保存配置」一起生效</span>
              <el-button type="primary" @click="sgPullDialogVisible = false">完成</el-button>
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
import BackendLogConfigCard from '../components/BackendLogConfigCard.vue';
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
  const sourceGroupOptions = [
    { label: '飞书', value: 'feishu' },
    { label: '远端同步', value: 'remote' },
  { label: 'ServiceNow', value: 'snow' },
  { label: 'SG 提取', value: 'sg' },
  { label: '后端日志探查', value: 'backendLog' },
  ];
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
