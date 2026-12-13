<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item :label="$t('sysAdmin.aiProvider.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('sysAdmin.aiProvider.keywordPlaceholder')"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.aiProvider.platform')" prop="platformCode">
        <el-select v-model="queryParams.platformCode" :placeholder="$t('sysAdmin.aiProvider.allPlatforms')" clearable style="width: 180px">
          <el-option
            v-for="item in platformOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.common.status')" prop="enabled">
        <el-select v-model="queryParams.enabled" :placeholder="$t('sysAdmin.aiPrompt.allStatus')" clearable style="width: 160px">
          <el-option :label="$t('sysAdmin.common.enable')" :value="true" />
          <el-option :label="$t('sysAdmin.common.disable')" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('sysAdmin.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('sysAdmin.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['system:aiprovider:add']">
          {{ $t('sysAdmin.common.add') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="providerList">
      <el-table-column label="ID" align="center" prop="providerId" width="90" />
      <el-table-column :label="$t('sysAdmin.aiProvider.code')" align="center" prop="providerCode" min-width="150" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.name')" align="center" prop="providerName" min-width="170" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.platform')" align="center" prop="platformCode" width="150">
        <template #default="scope">{{ formatPlatform(scope.row.platformCode) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiProvider.protocol')" align="center" prop="apiProtocol" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.model')" align="center" prop="defaultModel" min-width="160" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.preferredAgent')" align="center" prop="preferredAgentCode" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.level')" align="center" prop="providerLevel" width="90" />
      <el-table-column label="Base URL" align="center" prop="baseUrl" min-width="220" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.secret')" align="center" prop="apiKeyPrefix" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.common.status')" align="center" width="100">
        <template #default="scope">
          <el-tag v-if="scope.row.enabled" type="success">{{ $t('sysAdmin.common.enable') }}</el-tag>
          <el-tag v-else type="info">{{ $t('sysAdmin.common.disable') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.createTime')" align="center" prop="createTime" min-width="180">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.remark')" align="center" prop="remark" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.common.operation')" align="center" width="200" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleViewDetail(scope.row)" v-hasPermi="['system:aiprovider:query']">
            {{ $t('sysAdmin.aiProvider.detail') }}
          </el-button>
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['system:aiprovider:edit']">
            {{ $t('sysAdmin.common.edit') }}
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['system:aiprovider:remove']">
            {{ $t('sysAdmin.common.delete') }}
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
            <el-form-item :label="$t('sysAdmin.aiProvider.providerCode')" prop="providerCode">
              <el-input v-model="form.providerCode" :placeholder="$t('sysAdmin.aiProvider.providerCodePlaceholder')" :disabled="Boolean(form.providerId)" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.providerName')" prop="providerName">
              <el-input v-model="form.providerName" :placeholder="$t('sysAdmin.aiProvider.providerNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.platform')" prop="platformCode">
              <el-select v-model="form.platformCode" :placeholder="$t('sysAdmin.aiProvider.selectPlatform')" style="width: 100%">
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
            <el-form-item :label="$t('sysAdmin.aiProvider.apiProtocol')" prop="apiProtocol">
              <el-select v-model="form.apiProtocol" :placeholder="$t('sysAdmin.aiProvider.selectProtocol')" style="width: 100%">
                <el-option v-for="item in protocolOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.defaultModel')" prop="defaultModel">
              <el-select v-model="form.defaultModel" filterable allow-create default-first-option :placeholder="$t('sysAdmin.aiProvider.defaultModelPlaceholder')" style="width: calc(100% - 184px)">
                <el-option v-for="item in modelOptions" :key="item.modelId" :label="item.displayName || item.modelId" :value="item.modelId" />
              </el-select>
              <el-button class="ml8" :loading="modelLoading" @click="refreshModelCatalog">{{ $t('sysAdmin.aiProvider.refreshModels') }}</el-button>
              <el-button class="ml8" type="primary" :loading="testLoading" @click="testProviderConnection">{{ $t('sysAdmin.aiProvider.test') }}</el-button>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiProvider.availableModels')">
              <div style="width: 100%">
                <div style="margin-bottom: 6px">
                  <el-button type="primary" size="small" icon="Plus" @click="handleAddModelItem" v-hasPermi="['system:aiprovider:edit']">{{ $t('sysAdmin.aiProvider.addModel') }}</el-button>
                  <el-button size="small" icon="Refresh" :loading="modelRefreshLoading" @click="handleRefreshModelCatalog" v-hasPermi="['system:aiprovider:edit']">{{ $t('sysAdmin.aiProvider.refreshFromApi') }}</el-button>
                </div>
                <el-table :data="allModelOptions" size="small" max-height="260" border>
                  <el-table-column :label="$t('sysAdmin.aiProvider.modelId')" prop="modelId" min-width="160" :show-overflow-tooltip="true" />
                  <el-table-column :label="$t('sysAdmin.aiProvider.displayName')" prop="displayName" min-width="140" :show-overflow-tooltip="true" />
                  <el-table-column :label="$t('sysAdmin.aiProvider.source')" align="center" width="80">
                    <template #default="scope">
                      <el-tag size="small" :type="scope.row.source === 'remote' ? '' : 'info'">{{ scope.row.source === 'remote' ? $t('sysAdmin.aiProvider.sourceRemote') : $t('sysAdmin.aiProvider.sourceManual') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('sysAdmin.aiProvider.discoveredAt')" align="center" width="100">
                    <template #default="scope">{{ scope.row.discoveredAt ? parseTime(scope.row.discoveredAt) : '-' }}</template>
                  </el-table-column>
                  <el-table-column :label="$t('sysAdmin.common.status')" align="center" width="80">
                    <template #default="scope">
                      <el-tag size="small" :type="scope.row.enabled ? 'success' : 'info'">{{ scope.row.enabled ? $t('sysAdmin.common.enable') : $t('sysAdmin.aiProvider.forbidden') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('sysAdmin.aiProvider.capabilityParams')" align="center" width="90">
                    <template #default="scope">
                      <el-tag v-if="hasModelCapability(scope.row)" size="small" type="success">{{ $t('sysAdmin.aiProvider.capabilityConfigured') }}</el-tag>
                      <el-tag v-else size="small" type="info">{{ $t('sysAdmin.aiProvider.followProvider') }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column :label="$t('sysAdmin.common.operation')" align="center" width="180" v-hasPermi="['system:aiprovider:edit']">
                    <template #default="scope">
                      <el-button link size="small" type="primary" @click="handleEditModelCapability(scope.row)">{{ $t('sysAdmin.aiProvider.capabilityParams') }}</el-button>
                      <el-button link size="small" :type="scope.row.enabled ? 'warning' : 'success'" @click="handleToggleModelItem(scope.row)">{{ scope.row.enabled ? $t('sysAdmin.aiProvider.forbidden') : $t('sysAdmin.common.enable') }}</el-button>
                      <el-button link size="small" type="danger" v-if="scope.row.source === 'manual'" @click="handleDeleteModelItem(scope.row)">{{ $t('sysAdmin.common.delete') }}</el-button>
                    </template>
                  </el-table-column>
                </el-table>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.preferredAgent')" prop="preferredAgentCode">
              <el-input v-model="form.preferredAgentCode" :placeholder="$t('sysAdmin.aiProvider.preferredAgentPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.level')" prop="providerLevel">
              <el-input-number v-model="form.providerLevel" :min="0" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="Base URL" prop="baseUrl">
              <el-input v-model="form.baseUrl" :placeholder="$t('sysAdmin.aiProvider.baseUrlPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.supportedUsages')" prop="supportedUsages">
              <el-select v-model="form.supportedUsages" multiple :placeholder="$t('sysAdmin.aiProvider.selectUsage')" style="width: 100%">
                <el-option v-for="item in usageOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.supportedExecutors')" prop="supportedExecutors">
              <el-select v-model="form.supportedExecutors" multiple :placeholder="$t('sysAdmin.aiProvider.selectExecutor')" style="width: 100%" @change="handleSupportedExecutorsChange">
                <el-option v-for="item in executorOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiProvider.preferredExecutor')" prop="preferredExecutor">
              <el-select v-model="form.preferredExecutor" :placeholder="$t('sysAdmin.aiProvider.preferredExecutorPlaceholder')" clearable style="width: 100%">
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
            <el-form-item :label="$t('sysAdmin.aiProvider.runtimeParams')" prop="connectionConfig">
              <div class="runtime-config-grid">
                <div class="runtime-config-item">
                  <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.wireProtocol') }}</span>
                  <el-select v-model="runtimeConfigDraft.wire_protocol" :placeholder="$t('sysAdmin.aiProvider.wireProtocolPlaceholder')" clearable style="width: 100%">
                    <el-option :label="$t('sysAdmin.aiProvider.wireOpenaiResponses')" value="openai_responses" />
                    <el-option :label="$t('sysAdmin.aiProvider.wireOpenaiChat')" value="openai_chat_completions" />
                    <el-option :label="$t('sysAdmin.aiProvider.wireAnthropicMessages')" value="anthropic_messages" />
                  </el-select>
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.reasoningEffort') }}</span>
                  <el-select v-model="runtimeConfigDraft.reasoning_effort" :placeholder="$t('sysAdmin.aiProvider.reasoningEffortPlaceholder')" clearable style="width: 100%">
                    <el-option v-for="item in reasoningEffortOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.contextWindow') }}</span>
                  <el-input-number v-model="runtimeConfigDraft.context_window" :min="1" :step="1024" :controls="false" :placeholder="$t('sysAdmin.aiProvider.contextWindowPlaceholder')" style="width: 100%" />
                </div>
                <div class="runtime-config-item">
                  <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.maxOutputTokens') }}</span>
                  <el-input-number v-model="runtimeConfigDraft.max_output_tokens" :min="1" :step="1024" :controls="false" :placeholder="$t('sysAdmin.aiProvider.maxOutputPlaceholder')" style="width: 100%" />
                </div>
                <div class="runtime-config-item runtime-config-full">
                  <el-checkbox v-model="runtimeConfigDraft.thinking_required">{{ $t('sysAdmin.aiProvider.thinkingRequired') }}</el-checkbox>
                </div>
              </div>
              <div class="runtime-config-tip">{{ $t('sysAdmin.aiProvider.runtimeParamsTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiProvider.connectionConfig')" prop="connectionConfig">
              <el-input v-model="connectionConfigText" type="textarea" :rows="3" :placeholder="$t('sysAdmin.aiProvider.connectionConfigPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiProvider.workerEnv')" prop="workerEnv">
              <el-input v-model="workerEnvText" type="textarea" :rows="3" :placeholder="$t('sysAdmin.aiProvider.workerEnvPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiProvider.observability')" prop="observabilityEnabled">
              <div class="observability-switch-line">
                <el-switch v-model="form.observabilityEnabled" inline-prompt :active-text="$t('sysAdmin.common.on')" :inactive-text="$t('sysAdmin.common.off')" />
                <span class="observability-tip">{{ $t('sysAdmin.aiProvider.observabilityTip') }}</span>
              </div>
            </el-form-item>
          </el-col>
          <template v-if="form.observabilityEnabled">
            <el-col :span="12">
              <el-form-item :label="$t('sysAdmin.aiProvider.otlpEndpoint')" prop="observabilityEndpoint">
                <el-input v-model="form.observabilityEndpoint" :placeholder="$t('sysAdmin.aiProvider.otlpEndpointPlaceholder')" clearable />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('sysAdmin.aiProvider.authType')" prop="observabilityAuthType">
                <el-select v-model="form.observabilityAuthType">
                  <el-option :label="$t('sysAdmin.aiProvider.authBearer')" value="bearer" />
                  <el-option :label="$t('sysAdmin.aiProvider.authBasic')" value="basic" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('sysAdmin.aiProvider.authSecret')" prop="observabilityApiKey">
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
              <el-form-item :label="$t('sysAdmin.aiProvider.serviceName')" prop="observabilityServiceName">
                <el-input v-model="form.observabilityServiceName" :placeholder="$t('sysAdmin.aiProvider.serviceNamePlaceholder')" clearable />
              </el-form-item>
            </el-col>
          </template>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiProvider.providerSecret')" prop="apiKey">
              <el-input
                v-model="form.apiKey"
                type="password"
                show-password
                :placeholder="form.providerId ? $t('sysAdmin.aiProvider.secretKeepPlaceholder') : $t('sysAdmin.aiProvider.secretPlaceholder')"
                clearable
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('sysAdmin.aiPrompt.enabledStatus')" prop="enabled">
              <el-switch v-model="form.enabled" inline-prompt :active-text="$t('sysAdmin.common.enable')" :inactive-text="$t('sysAdmin.common.disable')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.common.remark')" prop="remark">
              <el-input v-model="form.remark" type="textarea" :rows="4" :placeholder="$t('sysAdmin.common.inputPlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('sysAdmin.common.confirm') }}</el-button>
          <el-button @click="formOpen = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('sysAdmin.aiProvider.modelCapabilityTitle')" v-model="modelCapabilityOpen" width="640px" append-to-body>
      <el-alert type="info" :closable="false" style="margin-bottom: 12px">
        <template #title>
          {{ $t('sysAdmin.aiProvider.modelCapabilityAlert', { model: modelCapabilityTarget.modelId }) }}
        </template>
      </el-alert>
      <div class="runtime-config-grid">
        <div class="runtime-config-item">
          <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.wireProtocol') }}</span>
          <el-select v-model="modelCapabilityDraft.wire_protocol" :placeholder="$t('sysAdmin.aiProvider.followProvider')" clearable style="width: 100%">
            <el-option :label="$t('sysAdmin.aiProvider.wireOpenaiResponses')" value="openai_responses" />
            <el-option :label="$t('sysAdmin.aiProvider.wireOpenaiChat')" value="openai_chat_completions" />
            <el-option :label="$t('sysAdmin.aiProvider.wireAnthropicMessages')" value="anthropic_messages" />
          </el-select>
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.reasoningEffort') }}</span>
          <el-select v-model="modelCapabilityDraft.reasoning_effort" :placeholder="$t('sysAdmin.aiProvider.followProvider')" clearable style="width: 100%">
            <el-option v-for="item in reasoningEffortOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.contextWindow') }}</span>
          <el-input-number v-model="modelCapabilityDraft.context_window" :min="1" :step="1024" :controls="false" :placeholder="$t('sysAdmin.aiProvider.followProvider')" style="width: 100%" />
        </div>
        <div class="runtime-config-item">
          <span class="runtime-config-label">{{ $t('sysAdmin.aiProvider.maxOutputTokens') }}</span>
          <el-input-number v-model="modelCapabilityDraft.max_output_tokens" :min="1" :step="1024" :controls="false" :placeholder="$t('sysAdmin.aiProvider.followProvider')" style="width: 100%" />
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.thinking_required" :indeterminate="modelCapabilityDraft.thinking_required === null">{{ $t('sysAdmin.aiProvider.thinkingRequiredShort') }}</el-checkbox>
          <span class="runtime-config-tip-inline">{{ $t('sysAdmin.aiProvider.thinkingTriStateTip') }}</span>
        </div>
      </div>
      <el-divider content-position="left">{{ $t('sysAdmin.aiProvider.multimodalSection') }}</el-divider>
      <el-alert type="info" :closable="false" style="margin-bottom: 12px">
        <template #title>
          {{ $t('sysAdmin.aiProvider.multimodalAlert') }}
        </template>
      </el-alert>
      <div class="runtime-config-grid">
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_vision" :indeterminate="modelCapabilityDraft.capability_vision === null">{{ $t('sysAdmin.aiProvider.capVision') }}</el-checkbox>
          <span class="runtime-config-tip-inline">{{ $t('sysAdmin.aiProvider.capVisionTip') }}</span>
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_audio" :indeterminate="modelCapabilityDraft.capability_audio === null">{{ $t('sysAdmin.aiProvider.capAudio') }}</el-checkbox>
          <span class="runtime-config-tip-inline">{{ $t('sysAdmin.aiProvider.capAudioTip') }}</span>
        </div>
        <div class="runtime-config-item runtime-config-full">
          <el-checkbox v-model="modelCapabilityDraft.capability_video" :indeterminate="modelCapabilityDraft.capability_video === null">{{ $t('sysAdmin.aiProvider.capVideo') }}</el-checkbox>
          <span class="runtime-config-tip-inline">{{ $t('sysAdmin.aiProvider.capVideoTip') }}</span>
        </div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" :loading="modelCapabilitySaving" @click="submitModelCapability">{{ $t('sysAdmin.common.save') }}</el-button>
          <el-button @click="modelCapabilityOpen = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('sysAdmin.aiProvider.detailTitle')" v-model="detailOpen" width="900px" append-to-body>
      <el-descriptions :column="2" border>
        <el-descriptions-item label="ID">{{ detailData.providerId || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiProvider.code')">{{ detailData.providerCode || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiProvider.name')">{{ detailData.providerName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.platform')">{{ formatPlatform(detailData.platformCode) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.protocol')">{{ detailData.apiProtocol || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.defaultModel')">{{ detailData.defaultModel || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.preferredAgent')">{{ detailData.preferredAgentCode || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiProvider.level')">{{ detailData.providerLevel ?? '-' }}</el-descriptions-item>
        <el-descriptions-item label="Base URL">{{ detailData.baseUrl || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiProvider.secretPrefix')">{{ detailData.apiKeyPrefix || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.supportedUsages')">{{ formatOptionNames(detailData.supportedUsages, usageOptions) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.supportedExecutors')">{{ formatOptionNames(detailData.supportedExecutors, executorOptions) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('sysAdmin.aiProvider.secretStatus')">
          <el-tag v-if="detailData.hasSecret" type="success">{{ $t('sysAdmin.aiProvider.secretConfigured') }}</el-tag>
          <el-tag v-else type="info">{{ $t('sysAdmin.aiProvider.secretNotConfigured') }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.status')">
          <el-tag v-if="detailData.enabled" type="success">{{ $t('sysAdmin.common.enable') }}</el-tag>
          <el-tag v-else type="info">{{ $t('sysAdmin.common.disable') }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.createTime')">{{ detailData.createTime ? parseTime(detailData.createTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.updateTime')">{{ detailData.updateTime ? parseTime(detailData.updateTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.remark')" :span="2">{{ detailData.remark || '-' }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <div class="dialog-footer">
          <el-button v-if="detailData.hasSecret" type="warning" @click="handleViewSecret(detailData)" v-hasPermi="['system:aiprovider:view-secret']">{{ $t('sysAdmin.apikey.viewSecret') }}</el-button>
          <el-button @click="detailOpen = false">{{ $t('sysAdmin.common.close') }}</el-button>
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
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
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

// 思考档位可选项：与后端 REASONING_EFFORT_VALUES 保持一致（label 为展示文案走 i18n，value 保持原样）。
const reasoningEffortOptions = computed(() => [
  { value: 'off', label: t('sysAdmin.aiProvider.effortOff') },
  { value: 'low', label: t('sysAdmin.aiProvider.effortLow') },
  { value: 'medium', label: t('sysAdmin.aiProvider.effortMedium') },
  { value: 'high', label: t('sysAdmin.aiProvider.effortHigh') },
  { value: 'max', label: t('sysAdmin.aiProvider.effortMax') }
])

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
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.saveBeforeCapability'))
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
    proxy.$modal.msgSuccess(t('sysAdmin.aiProvider.capabilitySaved', { model: modelCapabilityTarget.modelId }))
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
    providerCode: [{ required: true, message: t('sysAdmin.aiProvider.providerCodeRequired'), trigger: 'blur' }],
    providerName: [{ required: true, message: t('sysAdmin.aiProvider.providerNameRequired'), trigger: 'blur' }],
    platformCode: [{ required: true, message: t('sysAdmin.aiProvider.platformRequired'), trigger: 'change' }],
    apiProtocol: [{ required: true, message: t('sysAdmin.aiProvider.protocolRequired'), trigger: 'change' }],
    defaultModel: [{ required: true, message: t('sysAdmin.aiProvider.defaultModelRequired'), trigger: 'change' }],
    supportedUsages: [{ required: true, type: 'array', min: 1, message: t('sysAdmin.aiProvider.usageRequired'), trigger: 'change' }],
    supportedExecutors: [{ required: true, type: 'array', min: 1, message: t('sysAdmin.aiProvider.executorRequired'), trigger: 'change' }]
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
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.jsonInvalid', { label: label }))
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
  dialogTitle.value = t('sysAdmin.aiProvider.addTitle')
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
    dialogTitle.value = t('sysAdmin.aiProvider.editTitle')
    formOpen.value = true
  })
}

function submitForm() {
  proxy.$refs.providerRef.validate(valid => {
    if (!valid) return
    syncRuntimeDraftIntoConfigText()
    const connectionConfig = parseJsonConfig(connectionConfigText.value, t('sysAdmin.aiProvider.connectionConfig'))
    const workerEnv = parseJsonConfig(workerEnvText.value, t('sysAdmin.aiProvider.workerEnv'))
    if (connectionConfig === null || workerEnv === null) return
    const payload = {
      ...form.value,
      connectionConfig,
      workerEnv,
      providerLevel: Number(form.value.providerLevel || 0)
    }
    if (!payload.providerId && !String(payload.apiKey || '').trim()) {
      proxy.$modal.msgWarning(t('sysAdmin.aiProvider.secretRequiredOnAdd'))
      return
    }
    if (payload.observabilityEnabled) {
      if (!String(payload.observabilityEndpoint || '').trim()) {
        proxy.$modal.msgWarning(t('sysAdmin.aiProvider.otlpRequired'))
        return
      }
      if (!payload.hasObservabilitySecret && !String(payload.observabilityApiKey || '').trim()) {
        proxy.$modal.msgWarning(t('sysAdmin.aiProvider.authSecretRequired'))
        return
      }
    }
    if (!payload.providerId && !String(payload.providerCode || '').trim()) {
      proxy.$modal.msgWarning(t('sysAdmin.aiProvider.providerCodeRequired'))
      return
    }
    const request = payload.providerId ? updateAiProvider(payload) : addAiProvider(payload)
    request.then(() => {
      proxy.$modal.msgSuccess(payload.providerId ? t('sysAdmin.common.modifySuccess') : t('sysAdmin.common.addSuccess'))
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
    proxy.$modal.msgSuccess(t('sysAdmin.aiProvider.modelsFetched', { n: modelOptions.value.length }))
  }).finally(() => {
    modelLoading.value = false
  })
}

function buildConnectionDraft() {
  const connectionConfig = parseJsonConfig(connectionConfigText.value, t('sysAdmin.aiProvider.connectionConfig'))
  if (connectionConfig === null) return null
  if (!form.value.platformCode || !form.value.apiProtocol || !form.value.baseUrl) {
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.platformProtocolUrlRequired'))
    return null
  }
  if (!form.value.providerId && !String(form.value.apiKey || '').trim()) {
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.secretRequiredForModelOps'))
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
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.defaultModelRequiredForTest'))
    return
  }
  testLoading.value = true
  testAiProviderConnection(providerDraft).then(response => {
    const result = response.data || {}
    proxy.$alert(result.response || result.message || t('sysAdmin.aiProvider.emptyModelResponse'), t('sysAdmin.aiProvider.testSuccess'), {
      confirmButtonText: t('sysAdmin.common.close')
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
  proxy.$prompt(t('sysAdmin.aiProvider.viewSecretPrompt'), t('sysAdmin.aiProvider.reAuthTitle'), {
    inputType: 'password',
    inputPattern: /\S+/,
    inputErrorMessage: t('sysAdmin.apikey.passwordRequired'),
    confirmButtonText: t('sysAdmin.aiProvider.verifyAndView'),
    cancelButtonText: t('sysAdmin.common.cancel')
  }).then(({ value }) => viewAiProviderSecret(row.providerId, { password: value })).then(response => {
    proxy.$alert(response.data?.apiKey || '', t('sysAdmin.aiProvider.providerSecret'), { confirmButtonText: t('sysAdmin.common.close') })
  }).catch(() => {})
}

function handleDelete(row) {
  proxy.$modal.confirm(t('sysAdmin.aiProvider.deleteConfirm', { name: row.providerName || row.providerCode })).then(() => delAiProvider(row.providerId)).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.common.deleteSuccess'))
    getList()
  }).catch(() => {})
}

function handleRefreshModelCatalog() {
  if (!form.value.providerId) {
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.saveBeforeRefresh'))
    return
  }
  modelRefreshLoading.value = true
  refreshAiProviderModelCatalog(form.value.providerId).then(response => {
    const models = response.data || []
    allModelOptions.value = models
    applyModelOptions(models.filter(item => item.enabled))
    proxy.$modal.msgSuccess(t('sysAdmin.aiProvider.modelsRefreshed', { n: models.length }))
  }).finally(() => {
    modelRefreshLoading.value = false
  })
}

function handleAddModelItem() {
  if (!form.value.providerId) {
    proxy.$modal.msgWarning(t('sysAdmin.aiProvider.saveBeforeAddModel'))
    return
  }
  proxy.$prompt(t('sysAdmin.aiProvider.inputModelId'), t('sysAdmin.aiProvider.addModelManually'), {
    confirmButtonText: t('sysAdmin.common.confirm'),
    cancelButtonText: t('sysAdmin.common.cancel'),
    inputPattern: /\S+/,
    inputErrorMessage: t('sysAdmin.aiProvider.modelIdRequired')
  }).then(({ value: modelId }) => {
    const displayName = modelId.trim()
    addAiProviderModelCatalogItem(form.value.providerId, { modelId: modelId.trim(), displayName }).then(response => {
      loadAllModelCatalog()
      loadEnabledModelCatalog()
      proxy.$modal.msgSuccess(t('sysAdmin.aiProvider.modelAdded'))
    })
  }).catch(() => {})
}

function handleToggleModelItem(row) {
  toggleAiProviderModelCatalogItem(form.value.providerId, row.modelId, { enabled: !row.enabled }).then(() => {
    loadAllModelCatalog()
    loadEnabledModelCatalog()
    proxy.$modal.msgSuccess(row.enabled ? t('sysAdmin.aiProvider.disabledToast') : t('sysAdmin.aiProvider.enabledToast'))
  })
}

function handleDeleteModelItem(row) {
  proxy.$modal.confirm(t('sysAdmin.aiProvider.deleteModelConfirm', { model: row.modelId })).then(() => {
    delAiProviderModelCatalogItem(form.value.providerId, row.modelId).then(() => {
      loadAllModelCatalog()
      loadEnabledModelCatalog()
      proxy.$modal.msgSuccess(t('sysAdmin.aiProvider.modelDeleted'))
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
