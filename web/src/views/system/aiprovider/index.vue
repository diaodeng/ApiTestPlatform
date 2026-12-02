<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item label="关键字" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          placeholder="编码/名称/模型/Agent"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="平台" prop="platformCode">
        <el-select v-model="queryParams.platformCode" placeholder="全部平台" clearable style="width: 180px">
          <el-option
            v-for="item in platformOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="状态" prop="enabled">
        <el-select v-model="queryParams.enabled" placeholder="全部状态" clearable style="width: 160px">
          <el-option label="启用" :value="true" />
          <el-option label="停用" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">搜索</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['system:aiprovider:add']">
          新增
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="providerList">
      <el-table-column label="ID" align="center" prop="providerId" width="90" />
      <el-table-column label="编码" align="center" prop="providerCode" min-width="150" :show-overflow-tooltip="true" />
      <el-table-column label="名称" align="center" prop="providerName" min-width="170" :show-overflow-tooltip="true" />
      <el-table-column label="平台" align="center" prop="platformCode" width="150">
        <template #default="scope">{{ formatPlatform(scope.row.platformCode) }}</template>
      </el-table-column>
      <el-table-column label="协议" align="center" prop="apiProtocol" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="模型" align="center" prop="defaultModel" min-width="160" :show-overflow-tooltip="true" />
      <el-table-column label="首选Agent" align="center" prop="preferredAgentCode" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column label="等级" align="center" prop="providerLevel" width="90" />
      <el-table-column label="Base URL" align="center" prop="baseUrl" min-width="220" :show-overflow-tooltip="true" />
      <el-table-column label="密钥" align="center" prop="apiKeyPrefix" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="状态" align="center" width="100">
        <template #default="scope">
          <el-tag v-if="scope.row.enabled" type="success">启用</el-tag>
          <el-tag v-else type="info">停用</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" align="center" prop="createTime" min-width="180">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column label="备注" align="center" prop="remark" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="操作" align="center" width="200" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleViewDetail(scope.row)" v-hasPermi="['system:aiprovider:query']">
            详情
          </el-button>
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['system:aiprovider:edit']">
            编辑
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['system:aiprovider:remove']">
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />

    <el-dialog :title="dialogTitle" v-model="formOpen" width="920px" append-to-body @closed="resetForm">
      <el-form ref="providerRef" :model="form" :rules="rules" label-width="110px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="Provider编码" prop="providerCode">
              <el-input v-model="form.providerCode" placeholder="例如 openai_main" :disabled="Boolean(form.providerId)" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Provider名称" prop="providerName">
              <el-input v-model="form.providerName" placeholder="例如 OpenAI主账号" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="所属平台" prop="platformCode">
              <el-select v-model="form.platformCode" placeholder="请选择平台" style="width: 100%">
                <el-option
                  v-for="item in platformOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="API协议" prop="apiProtocol">
              <el-select v-model="form.apiProtocol" placeholder="请选择调用协议" style="width: 100%">
                <el-option v-for="item in protocolOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="默认模型" prop="defaultModel">
              <el-select v-model="form.defaultModel" filterable allow-create default-first-option placeholder="可手动输入或从目录选择" style="width: calc(100% - 184px)">
                <el-option v-for="item in modelOptions" :key="item.modelId" :label="item.displayName || item.modelId" :value="item.modelId" />
              </el-select>
              <el-button class="ml8" :loading="modelLoading" @click="refreshModelCatalog">更新模型</el-button>
              <el-button class="ml8" type="primary" :loading="testLoading" @click="testProviderConnection">测试</el-button>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="可用模型">
              <div style="width: 100%">
                <div style="margin-bottom: 6px">
                  <el-button type="primary" size="small" icon="Plus" @click="handleAddModelItem" v-hasPermi="['system:aiprovider:edit']">添加模型</el-button>
                  <el-button size="small" icon="Refresh" :loading="modelRefreshLoading" @click="handleRefreshModelCatalog" v-hasPermi="['system:aiprovider:edit']">从API刷新</el-button>
                </div>
                <el-table :data="allModelOptions" size="small" max-height="260" border>
                  <el-table-column label="模型标识" prop="modelId" min-width="160" :show-overflow-tooltip="true" />
                  <el-table-column label="展示名称" prop="displayName" min-width="140" :show-overflow-tooltip="true" />
                  <el-table-column label="来源" align="center" width="80">
                    <template #default="scope">
                      <el-tag size="small" :type="scope.row.source === 'remote' ? '' : 'info'">{{ scope.row.source === 'remote' ? '远端' : '手动' }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="最近发现" align="center" width="100">
                    <template #default="scope">{{ scope.row.discoveredAt ? parseTime(scope.row.discoveredAt) : '-' }}</template>
                  </el-table-column>
                  <el-table-column label="状态" align="center" width="80">
                    <template #default="scope">
                      <el-tag size="small" :type="scope.row.enabled ? 'success' : 'info'">{{ scope.row.enabled ? '启用' : '禁用' }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="能力参数" align="center" width="90">
                    <template #default="scope">
                      <el-tag v-if="hasModelCapability(scope.row)" size="small" type="success">已配置</el-tag>
                      <el-tag v-else size="small" type="info">跟随Provider</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" align="center" width="180" v-hasPermi="['system:aiprovider:edit']">
                    <template #default="scope">
                      <el-button link size="small" type="primary" @click="handleEditModelCapability(scope.row)">能力参数</el-button>
                      <el-button link size="small" :type="scope.row.enabled ? 'warning' : 'success'" @click="handleToggleModelItem(scope.row)">{{ scope.row.enabled ? '禁用' : '启用' }}</el-button>
                      <el-button link size="small" type="danger" v-if="scope.row.source === 'manual'" @click="handleDeleteModelItem(scope.row)">删除</el-button>
                    </template>
                  </el-table-column>
                </el-table>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="首选Agent" prop="preferredAgentCode">
              <el-input v-model="form.preferredAgentCode" placeholder="分析任务可选，留空使用系统默认Agent" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="等级" prop="providerLevel">
              <el-input-number v-model="form.providerLevel" :min="0" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="Base URL" prop="baseUrl">
              <el-input v-model="form.baseUrl" placeholder="例如 https://api.openai.com/v1" clearable />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="支持用途" prop="supportedUsages">
              <el-select v-model="form.supportedUsages" multiple placeholder="请选择用途" style="width: 100%">
                <el-option v-for="item in usageOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="兼容执行器" prop="supportedExecutors">
              <el-select v-model="form.supportedExecutors" multiple placeholder="请选择执行器" style="width: 100%" @change="handleSupportedExecutorsChange">
                <el-option v-for="item in executorOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="默认执行器" prop="preferredExecutor">
              <el-select v-model="form.preferredExecutor" placeholder="可选，默认取首个兼容执行器" clearable style="width: 100%">
                <el-option
                  v-for="item in analysisExecutorOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="运行时参数" prop="connectionConfig">
              <div class="runtime-config-grid">
                <div class="runtime-config-item">
                  <span class="runtime-config-label">Worker传输协议</span>
                  <el-select v-model="runtimeConfigDraft.wire_protocol" placeholder="默认与API协议一致" clearable style="width: 100%">
                    <el-option label="OpenAI Responses（推荐，网关渠道兼容性好）" value="openai_responses" />
                    <el-option label="OpenAI Chat Completions" value="openai_chat_completions" />
                    <el-option label="Anthropic Messages" value="anthropic_messages" />
                  </el-select>
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">思考档位</span>
                  <el-select v-model="runtimeConfigDraft.reasoning_effort" placeholder="默认由Worker自行决定" clearable style="width: 100%">
                    <el-option v-for="item in reasoningEffortOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">上下文窗口(tokens)</span>
                  <el-input-number v-model="runtimeConfigDraft.context_window" :min="1" :step="1024" :controls="false" placeholder="如 262144" style="width: 100%" />
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">最大输出(tokens)</span>
                  <el-input-number v-model="runtimeConfigDraft.max_output_tokens" :min="1" :step="1024" :controls="false" placeholder="如 32768" style="width: 100%" />
                </div>
                <div class="runtime-config-item runtime-config-full">
                  <el-checkbox v-model="runtimeConfigDraft.thinking_required">强制携带思考参数（glm 等"始终思考"渠道必须开启）</el-checkbox>
                </div>
              </div>
              <div class="runtime-config-tip">以上参数写入"协议配置"JSON 并随工单分析任务下发到本地 Worker；留空表示使用 Worker 默认行为</div>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="协议配置" prop="connectionConfig">
              <el-input v-model="connectionConfigText" type="textarea" :rows="3" placeholder='JSON，例如 Azure: {"deployment":"xxx","apiVersion":"2024-10-21"}' />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="Worker环境" prop="workerEnv">
              <el-input v-model="workerEnvText" type="textarea" :rows="3" placeholder="JSON，仅工单AI分析 Worker 的环境变量覆盖项" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="可观测上报" prop="observabilityEnabled">
              <div class="observability-switch-line">
                <el-switch v-model="form.observabilityEnabled" inline-prompt active-text="开启" inactive-text="关闭" />
                <span class="observability-tip">开启后，工单 AI 分析任务会把任务级调用（输入/输出/Token/耗时）上报到可观测平台</span>
              </div>
            </el-form-item>
          </el-col>
          <template v-if="form.observabilityEnabled">
            <el-col :span="12">
              <el-form-item label="OTLP端点" prop="observabilityEndpoint">
                <el-input v-model="form.observabilityEndpoint" placeholder="如 https://agents.dmall.com/observe" clearable />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="鉴权类型" prop="observabilityAuthType">
                <el-select v-model="form.observabilityAuthType">
                  <el-option label="Bearer（Agent API Key）" value="bearer" />
                  <el-option label="Basic（Langfuse publicKey:secretKey）" value="basic" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="鉴权密钥" prop="observabilityApiKey">
                <el-input
                  v-model="form.observabilityApiKey"
                  type="password"
                  show-password
                  :placeholder="observabilityKeyPlaceholder"
                  clearable
                />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="Service名称" prop="observabilityServiceName">
                <el-input v-model="form.observabilityServiceName" placeholder="留空使用 ticket-ai-analysis" clearable />
              </el-form-item>
            </el-col>
          </template>
          <el-col :span="24">
            <el-form-item label="Provider密钥" prop="apiKey">
              <el-input
                v-model="form.apiKey"
                type="password"
                show-password
                :placeholder="form.providerId ? '留空则保持当前密钥' : '请输入 Provider 密钥'"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="启用状态" prop="enabled">
              <el-switch v-model="form.enabled" inline-prompt active-text="启用" inactive-text="停用" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="备注" prop="remark">
              <el-input v-model="form.remark" type="textarea" :rows="4" placeholder="请输入备注" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">确 定</el-button>
          <el-button @click="formOpen = false">取 消</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog title="模型能力参数" v-model="modelCapabilityOpen" width="640px" append-to-body>
      <el-alert type="info" :closable="false" style="margin-bottom: 12px">
        <template #title>
          为模型 [{{ modelCapabilityTarget.modelId }}] 单独设置 Worker 运行时参数；留空的项跟随 Provider 级"运行时参数"，模型级配置优先于 Provider 级。
        </template>
      </el-alert>
      <div class="runtime-config-grid">
        <div class="runtime-config-item">
          <span class="runtime-config-label">Worker传输协议</span>
          <el-select v-model="modelCapabilityDraft.wire_protocol" placeholder="跟随Provider" clearable style="width: 100%">
            <el-option label="OpenAI Responses（推荐，网关渠道兼容性好）" value="openai_responses" />
            <el-option label="OpenAI Chat Completions" value="openai_chat_completions" />
            <el-option label="Anthropic Messages" value="anthropic_messages" />
          </el-select>
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">思考档位</span>
          <el-select v-model="modelCapabilityDraft.reasoning_effort" placeholder="跟随Provider" clearable style="width: 100%">
            <el-option v-for="item in reasoningEffortOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">上下文窗口(tokens)</span>
          <el-input-number v-model="modelCapabilityDraft.context_window" :min="1" :step="1024" :controls="false" placeholder="跟随Provider" style="width: 100%" />
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">最大输出(tokens)</span>
          <el-input-number v-model="modelCapabilityDraft.max_output_tokens" :min="1" :step="1024" :controls="false" placeholder="跟随Provider" style="width: 100%" />
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.thinking_required" :indeterminate="modelCapabilityDraft.thinking_required === null">强制携带思考参数</el-checkbox>
          <span class="runtime-config-tip-inline">三态：勾选=强制开启；半选=跟随Provider；不勾=显式关闭</span>
        </div>
      </div>
      <el-divider content-position="left">多模态能力声明</el-divider>
      <el-alert type="info" :closable="false" style="margin-bottom: 12px">
        <template #title>
          声明该模型实际支持的多模态能力（工单图片识别按此判断模型能否看图）；三态语义同上：勾选=支持；半选=未声明；不勾=显式不支持。
        </template>
      </el-alert>
      <div class="runtime-config-grid">
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_vision" :indeterminate="modelCapabilityDraft.capability_vision === null">视觉（图片理解）</el-checkbox>
          <span class="runtime-config-tip-inline">显式不支持时工单图片识别直接跳过该模型</span>
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_audio" :indeterminate="modelCapabilityDraft.capability_audio === null">音频理解（预留）</el-checkbox>
          <span class="runtime-config-tip-inline">平台暂无音频处理链路，仅作能力登记</span>
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_video" :indeterminate="modelCapabilityDraft.capability_video === null">视频理解（预留）</el-checkbox>
          <span class="runtime-config-tip-inline">平台暂无视频处理链路，仅作能力登记</span>
        </div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" :loading="modelCapabilitySaving" @click="submitModelCapability">保 存</el-button>
          <el-button @click="modelCapabilityOpen = false">取 消</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog title="AI Provider 详情" v-model="detailOpen" width="900px" append-to-body>
      <el-descriptions :column="2" border>
        <el-descriptions-item label="ID">{{ detailData.providerId || '-' }}</el-descriptions-item>
        <el-descriptions-item label="编码">{{ detailData.providerCode || '-' }}</el-descriptions-item>
        <el-descriptions-item label="名称">{{ detailData.providerName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="平台">{{ formatPlatform(detailData.platformCode) }}</el-descriptions-item>
          <el-descriptions-item label="协议">{{ detailData.apiProtocol || '-' }}</el-descriptions-item>
          <el-descriptions-item label="默认模型">{{ detailData.defaultModel || '-' }}</el-descriptions-item>
          <el-descriptions-item label="首选Agent">{{ detailData.preferredAgentCode || '-' }}</el-descriptions-item>
        <el-descriptions-item label="等级">{{ detailData.providerLevel ?? '-' }}</el-descriptions-item>
        <el-descriptions-item label="Base URL">{{ detailData.baseUrl || '-' }}</el-descriptions-item>
        <el-descriptions-item label="密钥前缀">{{ detailData.apiKeyPrefix || '-' }}</el-descriptions-item>
          <el-descriptions-item label="支持用途">{{ formatOptionNames(detailData.supportedUsages, usageOptions) }}</el-descriptions-item>
          <el-descriptions-item label="兼容执行器">{{ formatOptionNames(detailData.supportedExecutors, executorOptions) }}</el-descriptions-item>
          <el-descriptions-item label="密钥状态">
          <el-tag v-if="detailData.hasSecret" type="success">已配置</el-tag>
          <el-tag v-else type="info">未配置</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag v-if="detailData.enabled" type="success">启用</el-tag>
          <el-tag v-else type="info">停用</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="创建时间">{{ detailData.createTime ? parseTime(detailData.createTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item label="更新时间">{{ detailData.updateTime ? parseTime(detailData.updateTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item label="备注" :span="2">{{ detailData.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <div class="dialog-footer">
          <el-button v-if="detailData.hasSecret" type="warning" @click="handleViewSecret(detailData)" v-hasPermi="['system:aiprovider:view-secret']">查看密钥</el-button>
          <el-button @click="detailOpen = false">关 闭</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="AiProvider">
import {
  addAiProvider,
  addAiProviderModelCatalogItem,
  delAiProvider,
  delAiProviderModelCatalogItem,
  getAiProvider,
  getAiProviderMetadataOptions,
  listAiProvider,
  listAiProviderAllModelCatalog,
  listAiProviderModelCatalog,
  listAiProviderModelOptions,
  previewAiProviderModelCatalog,
  refreshAiProviderModelCatalog,
  testAiProviderConnection,
  toggleAiProviderModelCatalogItem,
  updateAiProvider,
  updateAiProviderModelCapability,
  viewAiProviderSecret
} from '@/api/system/aiprovider'

const { proxy } = getCurrentInstance()

const providerList = ref([])
const loading = ref(false)
const showSearch = ref(true)
const total = ref(0)
const formOpen = ref(false)
const detailOpen = ref(false)
const dialogTitle = ref('')
const detailData = ref({})
const platformOptions = ref([])
const protocolOptions = ref([])
const usageOptions = ref([])
const executorOptions = ref([])
const modelOptions = ref([])
const allModelOptions = ref([])
const modelLoading = ref(false)
const modelRefreshLoading = ref(false)
const testLoading = ref(false)
const connectionConfigText = ref('')
const workerEnvText = ref('')

// 运行时参数结构化草稿：与 connectionConfigText 中的运行时键双向同步。
// thinking_required 三态：true 开启 / false 显式关闭 / null 不下发。
const runtimeConfigDraft = reactive({
  wire_protocol: null,
  reasoning_effort: null,
  context_window: undefined,
  max_output_tokens: undefined,
  thinking_required: false
})

// 思考档位可选项：与后端 REASONING_EFFORT_VALUES 保持一致。
const reasoningEffortOptions = [
  { value: 'off', label: 'off - 关闭思考' },
  { value: 'low', label: 'low - 低（约4k思考预算）' },
  { value: 'medium', label: 'medium - 中（约10k思考预算）' },
  { value: 'high', label: 'high - 高（约24k思考预算）' },
  { value: 'max', label: 'max - 最大（约60k思考预算）' }
]

// connectionConfig 中属于运行时参数的键，解析/回写 JSON 时与结构化草稿互斥分离。
const RUNTIME_CONFIG_KEYS = ['wire_protocol', 'reasoning_effort', 'context_window', 'max_output_tokens', 'thinking_required']

// ===== 模型级能力参数（capability_overrides）=====
// 与后端 UpdateProviderModelCapabilityRequest 对应：每个模型可单独设置
// Worker 运行时参数，未设置的键回退 Provider 级 connection_config。
const modelCapabilityOpen = ref(false)
const modelCapabilitySaving = ref(false)
const modelCapabilityTarget = reactive({ providerId: null, modelId: '' })
// thinking_required 三态与 Provider 级一致：true 开启 / false 显式关闭 / null 跟随Provider。
// 多模态能力声明（capability_overrides.capabilities）：三态勾选框，null=未声明。
const modelCapabilityDraft = reactive({
  wire_protocol: null,
  reasoning_effort: null,
  context_window: undefined,
  max_output_tokens: undefined,
  thinking_required: null,
  capability_vision: null,
  capability_audio: null,
  capability_video: null
})

// 多模态能力键与 draft 字段的映射（capabilities: {vision/audio/video}）。
const MODEL_CAPABILITY_KEYS = ['vision', 'audio', 'video']

// 判断模型行是否已配置能力覆盖（列表"能力参数"列展示）。
function hasModelCapability(row) {
  const overrides = row && row.capabilityOverrides
  if (!overrides || typeof overrides !== 'object') return false
  const hasRuntime = RUNTIME_CONFIG_KEYS.some(key => overrides[key] !== undefined && overrides[key] !== null && overrides[key] !== '')
  const capabilities = overrides.capabilities
  const hasCapabilities = capabilities && typeof capabilities === 'object' && MODEL_CAPABILITY_KEYS.some(key => typeof capabilities[key] === 'boolean')
  return hasRuntime || hasCapabilities
}

function handleEditModelCapability(row) {
  if (!form.value.providerId) {
    proxy.$modal.msgWarning('请先保存Provider后再配置模型能力参数')
    return
  }
  modelCapabilityTarget.providerId = form.value.providerId
  modelCapabilityTarget.modelId = row.modelId
  const overrides = row.capabilityOverrides || {}
  RUNTIME_CONFIG_KEYS.forEach(key => {
    modelCapabilityDraft[key] = overrides[key] !== undefined ? overrides[key] : (key === 'thinking_required' ? null : null)
  })
  // 能力三态回填：布尔=勾选状态；未声明=null（半选跟随）
  const capabilities = overrides.capabilities && typeof overrides.capabilities === 'object' ? overrides.capabilities : {}
  MODEL_CAPABILITY_KEYS.forEach(key => {
    modelCapabilityDraft[`capability_${key}`] = typeof capabilities[key] === 'boolean' ? capabilities[key] : null
  })
  modelCapabilityOpen.value = true
}

function submitModelCapability() {
  // 组装 payload：null/undefined/空串不下发（表示清除该键，回退 Provider 级）。
  const payload = {}
  RUNTIME_CONFIG_KEYS.forEach(key => {
    const value = modelCapabilityDraft[key]
    if (value !== null && value !== undefined && value !== '') {
      payload[key] = value
    }
  })
  // 多模态能力：三态勾选框非 null 才下发（capabilities 键整体不传=清空声明）。
  const capabilities = {}
  MODEL_CAPABILITY_KEYS.forEach(key => {
    const value = modelCapabilityDraft[`capability_${key}`]
    if (typeof value === 'boolean') {
      capabilities[key] = value
    }
  })
  if (Object.keys(capabilities).length) {
    payload.capabilities = capabilities
  }
  modelCapabilitySaving.value = true
  updateAiProviderModelCapability(modelCapabilityTarget.providerId, modelCapabilityTarget.modelId, {
    capabilityOverrides: Object.keys(payload).length ? payload : null
  }).then(() => {
    proxy.$modal.msgSuccess(`模型 [${modelCapabilityTarget.modelId}] 能力参数已保存`)
    modelCapabilityOpen.value = false
    loadAllModelCatalog()
    loadEnabledModelCatalog()
  }).finally(() => {
    modelCapabilitySaving.value = false
  })
}

function syncRuntimeDraftFromConfigText() {
  let config = {}
  const rawText = String(connectionConfigText.value || '').trim()
  if (rawText) {
    try {
      config = JSON.parse(rawText) || {}
    } catch {
      config = {}
    }
  }
  RUNTIME_CONFIG_KEYS.forEach(key => {
    runtimeConfigDraft[key] = config[key] !== undefined ? config[key] : null
  })
}

function syncRuntimeDraftIntoConfigText() {
  const rawText = String(connectionConfigText.value || '').trim()
  let config = {}
  if (rawText) {
    try {
      config = JSON.parse(rawText) || {}
    } catch {
      return
    }
  }
  RUNTIME_CONFIG_KEYS.forEach(key => {
    const value = runtimeConfigDraft[key]
    if (value === null || value === undefined || value === '') {
      delete config[key]
    } else {
      config[key] = value
    }
  })
  connectionConfigText.value = Object.keys(config).length ? JSON.stringify(config, null, 2) : ''
}

// 工单 AI 分析场景允许的执行器编码，用于过滤默认执行器下拉。
const ANALYSIS_EXECUTOR_VALUES = ['codex', 'claude_code']
const analysisExecutorOptions = computed(() => {
  const selected = Array.isArray(form.value.supportedExecutors) ? form.value.supportedExecutors : []
  return executorOptions.value.filter(
    (item) => ANALYSIS_EXECUTOR_VALUES.includes(item.value) && selected.includes(item.value)
  )
})

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    keyword: undefined,
    platformCode: undefined,
    enabled: undefined
  },
  form: {},
  rules: {
    providerCode: [{ required: true, message: 'Provider编码不能为空', trigger: 'blur' }],
    providerName: [{ required: true, message: 'Provider名称不能为空', trigger: 'blur' }],
    platformCode: [{ required: true, message: '所属平台不能为空', trigger: 'change' }],
    apiProtocol: [{ required: true, message: 'API协议不能为空', trigger: 'change' }],
    defaultModel: [{ required: true, message: '默认模型不能为空', trigger: 'change' }],
    supportedUsages: [{ required: true, type: 'array', min: 1, message: '至少选择一个用途', trigger: 'change' }],
    supportedExecutors: [{ required: true, type: 'array', min: 1, message: '至少选择一个执行器', trigger: 'change' }]
  }
})

const { queryParams, form, rules } = toRefs(data)

function formatPlatform(platformCode) {
  const item = platformOptions.value.find(row => row.value === platformCode)
  return item ? item.label : platformCode || '-'
}

function formatOptionNames(values, options) {
  const selected = Array.isArray(values) ? values : []
  const optionRows = Array.isArray(options) ? options : options.value
  return selected.map(value => optionRows.find(item => item.value === value)?.label || value).join('、') || '-'
}

function parseJsonConfig(text, label) {
  const rawText = String(text || '').trim()
  if (!rawText) return undefined
  try {
    const result = JSON.parse(rawText)
    if (!result || Array.isArray(result) || typeof result !== 'object') throw new Error()
    return result
  } catch {
    proxy.$modal.msgWarning(`${label}必须是JSON对象`)
    return null
  }
}

function applyModelOptions(rows) {
  modelOptions.value = Array.isArray(rows) ? rows : []
}

function loadMetadataOptions() {
  return getAiProviderMetadataOptions().then(response => {
    const data = response.data || {}
    platformOptions.value = data.platforms || []
    protocolOptions.value = data.protocols || []
    usageOptions.value = data.usages || []
    executorOptions.value = data.executors || []
  })
}

function getList() {
  loading.value = true
  listAiProvider(queryParams.value)
    .then(response => {
      providerList.value = response.rows || []
      total.value = response.total || 0
    })
    .finally(() => {
      loading.value = false
    })
}

function resetForm() {
  form.value = {
    providerId: undefined,
    providerCode: '',
    providerName: '',
    platformCode: 'openai_compatible',
    apiProtocol: 'openai_chat_completions',
    supportedUsages: ['ticket_light_text', 'provider_model_discovery'],
    supportedExecutors: ['direct_http'],
    preferredExecutor: '',
    defaultModel: '',
    preferredAgentCode: '',
    providerLevel: 0,
    baseUrl: '',
    apiKey: '',
    enabled: true,
    observabilityEnabled: false,
    observabilityEndpoint: '',
    observabilityAuthType: 'bearer',
    observabilityApiKey: '',
    observabilityServiceName: '',
    hasObservabilitySecret: false,
    remark: ''
  }
  modelOptions.value = []
  allModelOptions.value = []
  connectionConfigText.value = ''
  workerEnvText.value = ''
  syncRuntimeDraftFromConfigText()
  proxy.resetForm('providerRef')
}

// 切换兼容执行器时，若默认执行器不再可选则清空，避免提交非法组合。
function handleSupportedExecutorsChange() {
  const selected = Array.isArray(form.value.supportedExecutors) ? form.value.supportedExecutors : []
  if (form.value.preferredExecutor && !selected.includes(form.value.preferredExecutor)) {
    form.value.preferredExecutor = ''
  }
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function resetQuery() {
  proxy.resetForm('queryRef')
  handleQuery()
}

function handleAdd() {
  resetForm()
  dialogTitle.value = '新增 AI Provider'
  formOpen.value = true
}

function handleUpdate(row) {
  resetForm()
  getAiProvider(row.providerId).then(response => {
    form.value = {
      ...form.value,
      ...(response.data || {}),
      apiKey: '',
      observabilityApiKey: ''
    }
    connectionConfigText.value = form.value.connectionConfig ? JSON.stringify(form.value.connectionConfig, null, 2) : ''
    workerEnvText.value = form.value.workerEnv ? JSON.stringify(form.value.workerEnv, null, 2) : ''
    syncRuntimeDraftFromConfigText()
    listAiProviderModelCatalog(row.providerId).then(catalogResponse => applyModelOptions(catalogResponse.data))
    listAiProviderAllModelCatalog(row.providerId).then(catalogResponse => { allModelOptions.value = catalogResponse.data || [] })
    dialogTitle.value = '编辑 AI Provider'
    formOpen.value = true
  })
}

function submitForm() {
  proxy.$refs.providerRef.validate(valid => {
    if (!valid) return
    syncRuntimeDraftIntoConfigText()
    const connectionConfig = parseJsonConfig(connectionConfigText.value, '协议配置')
    const workerEnv = parseJsonConfig(workerEnvText.value, 'Worker环境')
    if (connectionConfig === null || workerEnv === null) return
    const payload = {
      ...form.value,
      connectionConfig,
      workerEnv,
      providerLevel: Number(form.value.providerLevel || 0)
    }
    if (!payload.providerId && !String(payload.apiKey || '').trim()) {
      proxy.$modal.msgWarning('新增 Provider 时请填写密钥')
      return
    }
    if (payload.observabilityEnabled) {
      if (!String(payload.observabilityEndpoint || '').trim()) {
        proxy.$modal.msgWarning('启用可观测上报时请填写OTLP端点')
        return
      }
      if (!payload.hasObservabilitySecret && !String(payload.observabilityApiKey || '').trim()) {
        proxy.$modal.msgWarning('启用可观测上报时请填写鉴权密钥')
        return
      }
    }
    if (!payload.providerId && !String(payload.providerCode || '').trim()) {
      proxy.$modal.msgWarning('Provider编码不能为空')
      return
    }
    const request = payload.providerId ? updateAiProvider(payload) : addAiProvider(payload)
    request.then(() => {
      proxy.$modal.msgSuccess(payload.providerId ? '修改成功' : '新增成功')
      formOpen.value = false
      getList()
    })
  })
}

function refreshModelCatalog() {
  const providerDraft = buildConnectionDraft()
  if (!providerDraft) return
  modelLoading.value = true
  previewAiProviderModelCatalog(providerDraft).then(response => {
    applyModelOptions(response.data)
    proxy.$modal.msgSuccess(`已获取 ${modelOptions.value.length} 个模型`)
  }).finally(() => {
    modelLoading.value = false
  })
}

function buildConnectionDraft() {
  const connectionConfig = parseJsonConfig(connectionConfigText.value, '协议配置')
  if (connectionConfig === null) return null
  if (!form.value.platformCode || !form.value.apiProtocol || !form.value.baseUrl) {
    proxy.$modal.msgWarning('请先填写平台、API协议和Base URL')
    return null
  }
  if (!form.value.providerId && !String(form.value.apiKey || '').trim()) {
    proxy.$modal.msgWarning('新增 Provider 更新模型或测试连接时必须填写密钥')
    return null
  }
  return {
    ...form.value,
    connectionConfig,
    apiKey: form.value.apiKey
  }
}

function testProviderConnection() {
  const providerDraft = buildConnectionDraft()
  if (!providerDraft) return
  if (!String(providerDraft.defaultModel || '').trim()) {
    proxy.$modal.msgWarning('请先填写或选择默认模型')
    return
  }
  testLoading.value = true
  testAiProviderConnection(providerDraft).then(response => {
    const result = response.data || {}
    proxy.$alert(result.response || result.message || '模型返回内容为空', '测试成功', {
      confirmButtonText: '关闭'
    })
  }).finally(() => {
    testLoading.value = false
  })
}

function handleViewDetail(row) {
  getAiProvider(row.providerId).then(response => {
    detailData.value = response.data || {}
    detailOpen.value = true
  })
}

function handleViewSecret(row) {
  proxy.$prompt('请输入当前登录密码以查看Provider密钥', '二次验证', {
    inputType: 'password',
    inputPattern: /\S+/,
    inputErrorMessage: '密码不能为空',
    confirmButtonText: '验证并查看',
    cancelButtonText: '取消'
  }).then(({ value }) => viewAiProviderSecret(row.providerId, { password: value })).then(response => {
    proxy.$alert(response.data?.apiKey || '', 'Provider密钥', { confirmButtonText: '关闭' })
  }).catch(() => {})
}

function handleDelete(row) {
  proxy.$modal.confirm(`是否确认删除 AI Provider "${row.providerName || row.providerCode}"？`).then(() => delAiProvider(row.providerId)).then(() => {
    proxy.$modal.msgSuccess('删除成功')
    getList()
  }).catch(() => {})
}

function handleRefreshModelCatalog() {
  if (!form.value.providerId) {
    proxy.$modal.msgWarning('请先保存Provider后再刷新模型目录')
    return
  }
  modelRefreshLoading.value = true
  refreshAiProviderModelCatalog(form.value.providerId).then(response => {
    const models = response.data || []
    allModelOptions.value = models
    applyModelOptions(models.filter(item => item.enabled))
    proxy.$modal.msgSuccess(`已从API刷新 ${models.length} 个模型`)
  }).finally(() => {
    modelRefreshLoading.value = false
  })
}

function handleAddModelItem() {
  if (!form.value.providerId) {
    proxy.$modal.msgWarning('请先保存Provider后再添加模型')
    return
  }
  proxy.$prompt('请输入模型标识（model_id）', '手动添加模型', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    inputPattern: /\S+/,
    inputErrorMessage: '模型标识不能为空'
  }).then(({ value: modelId }) => {
    const displayName = modelId.trim()
    addAiProviderModelCatalogItem(form.value.providerId, { modelId: modelId.trim(), displayName }).then(response => {
      loadAllModelCatalog()
      loadEnabledModelCatalog()
      proxy.$modal.msgSuccess('模型添加成功')
    })
  }).catch(() => {})
}

function handleToggleModelItem(row) {
  toggleAiProviderModelCatalogItem(form.value.providerId, row.modelId, { enabled: !row.enabled }).then(() => {
    loadAllModelCatalog()
    loadEnabledModelCatalog()
    proxy.$modal.msgSuccess(row.enabled ? '已禁用' : '已启用')
  })
}

function handleDeleteModelItem(row) {
  proxy.$modal.confirm(`是否确认删除模型 "${row.modelId}"？`).then(() => {
    delAiProviderModelCatalogItem(form.value.providerId, row.modelId).then(() => {
      loadAllModelCatalog()
      loadEnabledModelCatalog()
      proxy.$modal.msgSuccess('模型已删除')
    })
  }).catch(() => {})
}

function loadAllModelCatalog() {
  if (!form.value.providerId) return
  listAiProviderAllModelCatalog(form.value.providerId).then(response => {
    allModelOptions.value = response.data || []
  })
}

function loadEnabledModelCatalog() {
  if (!form.value.providerId) return
  listAiProviderModelCatalog(form.value.providerId).then(response => {
    applyModelOptions(response.data)
  })
}

loadMetadataOptions().then(getList)
</script>

<style scoped>
.runtime-config-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 16px;
  width: 100%;
}
.runtime-config-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.runtime-config-full {
  grid-column: 1 / -1;
}
.runtime-config-label {
  font-size: 12px;
  color: #909399;
  line-height: 1;
}
.runtime-config-tip {
  width: 100%;
  font-size: 12px;
  color: #909399;
  line-height: 1.5;
  margin-top: 4px;
}

.runtime-config-tip-inline {
  margin-left: 8px;
  font-size: 12px;
  color: #909399;
}
</style>
