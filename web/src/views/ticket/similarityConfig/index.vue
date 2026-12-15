<template>
  <div class="app-container ticket-similarity-config-page" v-loading="loading">
    <section class="page-intro">
      <div class="page-intro__eyebrow">{{ $t('ticketPages.similarity.eyebrow') }}</div>
      <h2 class="page-intro__title">{{ $t('ticketPages.similarity.title') }}</h2>
      <p class="page-intro__desc">
        {{ $t('ticketPages.similarity.desc') }}
      </p>
    </section>

    <el-card shadow="never" class="config-card">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.similarity.basic.title') }}</span>
          <el-tag :type="form.enabled ? 'success' : 'info'" effect="plain">{{
            form.enabled ? $t('ticketPages.common.enabled') : $t('ticketPages.common.disabled')
          }}</el-tag>
        </div>
      </template>
      <el-form ref="formRef" :model="form" :rules="rules" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.basic.enable')">
              <el-switch v-model="form.enabled" inline-prompt :active-text="$t('ticketPages.common.on')" :inactive-text="$t('ticketPages.common.off')" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.basic.provider')" prop="provider">
              <el-select v-model="form.provider" style="width: 100%">
                <el-option :label="$t('ticketPages.similarity.provider.localHash')" value="local_hash" />
                <el-option :label="$t('ticketPages.similarity.provider.embedding')" value="embedding" />
                <el-option :label="$t('ticketPages.similarity.provider.qdrant')" value="qdrant" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.basic.topK')">
              <el-input-number v-model="form.topK" :min="1" :max="100" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.basic.threshold')">
              <el-input-number
                v-model="form.threshold"
                :min="-1"
                :max="1"
                :step="0.01"
                :precision="2"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="16">
            <el-form-item :label="$t('ticketPages.similarity.basic.fields')">
              <el-select
                v-model="form.fields"
                multiple
                filterable
                collapse-tags
                style="width: 100%"
              >
                <el-option
                  v-for="item in fieldOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
    </el-card>

    <el-card shadow="never" class="config-card mt16">
      <template #header>
        <div class="card-header">
          <span>{{ usesExternalEmbedding ? $t('ticketPages.similarity.embedding.title') : $t('ticketPages.similarity.localHash.title') }}</span>
          <el-tag effect="plain">{{ embeddingProviderLabel }}</el-tag>
        </div>
      </template>
      <el-form :model="form.embedding" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.embedding.generateMode')">
              <el-tag effect="plain">{{ embeddingProviderLabel }}</el-tag>
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.embedding.model')">
              <el-input v-model="form.embedding.model" placeholder="text-embedding-3-large" />
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.embedding.version')">
              <el-input v-model="form.embedding.version" placeholder="v1" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.embedding.dimension')">
              <el-input-number
                v-model="form.embedding.dimension"
                :min="1"
                :max="16384"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="24">
            <el-alert
              type="info"
              show-icon
              :closable="false"
              :title="embeddingModeTip"
            />
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="16">
            <el-form-item :label="$t('ticketPages.similarity.embedding.endpoint')">
              <el-input
                v-model="form.embedding.endpoint"
                placeholder="http://host:port/v1/embeddings"
              />
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="16">
            <el-form-item label="API Key">
              <el-input
                v-model="form.embedding.apiKey"
                type="password"
                show-password
                :placeholder="$t('ticketPages.similarity.canBeEmpty')"
              />
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.timeoutSeconds')">
              <el-input-number
                v-model="form.embedding.timeoutSeconds"
                :min="1"
                :max="120"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.embedding.maxTextChars')">
              <el-input-number
                v-model="form.embedding.maxTextChars"
                :min="0"
                :max="100000"
                :step="1000"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="24">
            <el-alert
              type="info"
              show-icon
              :closable="false"
              :title="$t('ticketPages.similarity.embedding.maxTextCharsTip')"
            />
          </el-col>
          <el-col v-if="usesExternalEmbedding" :xs="24" :md="24">
            <el-form-item :label="$t('ticketPages.similarity.embedding.requestParams')">
              <el-input
                v-model="embeddingRequestParamsText"
                type="textarea"
                :rows="4"
                :placeholder="$t('ticketPages.similarity.embedding.requestParamsPlaceholder')"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
    </el-card>

    <el-card v-if="usesQdrant" shadow="never" class="config-card mt16">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.similarity.qdrant.title') }}</span>
          <el-tag effect="plain">{{ $t('ticketPages.similarity.qdrant.tag') }}</el-tag>
        </div>
      </template>
      <el-form :model="form.qdrant" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('ticketPages.similarity.qdrant.url')">
              <el-input v-model="form.qdrant.url" placeholder="http://127.0.0.1:6333" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item label="Collection">
              <el-select
                v-model="form.qdrant.collection"
                filterable
                allow-create
                default-first-option
                :placeholder="$t('ticketPages.similarity.qdrant.collectionPlaceholder')"
                style="width: 100%"
              >
                <el-option
                  v-for="item in qdrantCollections"
                  :key="item.name"
                  :label="formatCollectionLabel(item)"
                  :value="item.name"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item label="API Key">
              <el-input
                v-model="form.qdrant.apiKey"
                type="password"
                show-password
                :placeholder="$t('ticketPages.similarity.canBeEmpty')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item :label="$t('ticketPages.similarity.qdrant.distance')">
              <el-select v-model="form.qdrant.distance" style="width: 100%">
                <el-option label="Cosine" value="Cosine" />
                <el-option label="Dot" value="Dot" />
                <el-option label="Euclid" value="Euclid" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item :label="$t('ticketPages.similarity.qdrant.autoCreate')">
              <el-switch
                v-model="form.qdrant.createCollection"
                inline-prompt
                :active-text="$t('ticketPages.common.on')"
                :inactive-text="$t('ticketPages.common.off')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item :label="$t('ticketPages.similarity.qdrant.recreateOnMismatch')">
              <el-switch
                v-model="form.qdrant.recreateCollectionOnDimensionMismatch"
                inline-prompt
                :active-text="$t('ticketPages.common.on')"
                :inactive-text="$t('ticketPages.common.off')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item :label="$t('ticketPages.similarity.qdrant.fallbackToLocal')">
              <el-switch
                v-model="form.qdrant.fallbackToLocal"
                inline-prompt
                :active-text="$t('ticketPages.common.on')"
                :inactive-text="$t('ticketPages.common.off')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item :label="$t('ticketPages.similarity.timeoutSeconds')">
              <el-input-number
                v-model="form.qdrant.timeoutSeconds"
                :min="1"
                :max="120"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <el-space wrap class="mt16">
        <el-button :loading="loadingCollections" @click="loadQdrantCollections">{{ $t('ticketPages.similarity.qdrant.refreshCollections') }}</el-button>
        <el-tag v-if="selectedCollection" :type="dimensionMatched ? 'success' : 'danger'" effect="plain">
          {{ $t('ticketPages.similarity.qdrant.collectionDimension', { dimension: selectedCollection.dimension || $t('ticketPages.similarity.unknown') }) }}
        </el-tag>
      </el-space>
      <el-alert
        v-if="selectedCollection && !dimensionMatched"
        class="mt16"
        type="warning"
        show-icon
        :closable="false"
        :title="$t('ticketPages.similarity.qdrant.dimensionMismatchAlert', { config: form.embedding.dimension || '-', collection: form.qdrant.collection, dimension: selectedCollection.dimension || $t('ticketPages.similarity.unknown') })"
      />
      <el-alert
        v-if="form.qdrant.fallbackToLocal"
        class="mt16"
        type="info"
        show-icon
        :closable="false"
        :title="$t('ticketPages.similarity.qdrant.fallbackTip')"
      />
      <el-alert
        v-if="form.qdrant.recreateCollectionOnDimensionMismatch"
        class="mt16"
        type="warning"
        show-icon
        :closable="false"
        :title="$t('ticketPages.similarity.qdrant.recreateTip')"
      />
    </el-card>

    <el-card shadow="never" class="config-card mt16">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.similarity.scene.title') }}</span>
          <el-tag type="warning" effect="plain">{{ $t('ticketPages.similarity.scene.tag') }}</el-tag>
        </div>
      </template>
      <div class="trigger-grid">
        <div v-for="item in sceneOptions" :key="item.key" class="trigger-item">
          <div>
            <div class="trigger-title">{{ item.label }}</div>
            <div class="trigger-desc">{{ item.desc }}</div>
          </div>
          <el-switch
            v-model="form.sceneTriggers[item.key]"
            inline-prompt
            :active-text="$t('ticketPages.common.on')"
            :inactive-text="$t('ticketPages.common.off')"
          />
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="config-card mt16">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.similarity.rebuild.title') }}</span>
          <el-tag type="danger" effect="plain">{{ $t('ticketPages.similarity.rebuild.tag') }}</el-tag>
        </div>
      </template>
      <el-form :model="rebuildForm" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.scope')">
              <el-select v-model="rebuildForm.scope" style="width: 100%">
                <el-option :label="$t('ticketPages.similarity.rebuild.scopeAll')" value="all" />
                <el-option :label="$t('ticketPages.similarity.rebuild.scopeNos')" value="nos" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.batchSize')">
              <el-input-number
                v-model="rebuildForm.pageSize"
                :min="1"
                :max="500"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.runInBackground')">
              <el-switch
                v-model="rebuildForm.runInBackground"
                inline-prompt
                :active-text="$t('ticketPages.common.on')"
                :inactive-text="$t('ticketPages.common.off')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.specifyProvider')">
              <el-select v-model="rebuildForm.provider" clearable style="width: 100%">
                <el-option
                  v-for="item in rebuildProviderOptions"
                  :key="item.value || 'default'"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="rebuildForm.scope === 'nos'" :xs="24" :md="24">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.ticketNos')">
              <el-input
                v-model="rebuildForm.ticketNosText"
                type="textarea"
                :rows="3"
                :placeholder="$t('ticketPages.similarity.rebuild.ticketNosPlaceholder')"
              />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item :label="$t('ticketPages.similarity.rebuild.forceRebuild')">
              <el-switch
                v-model="rebuildForm.forceRebuild"
                inline-prompt
                :active-text="$t('ticketPages.common.on')"
                :inactive-text="$t('ticketPages.common.off')"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <el-alert v-if="rebuildResult" class="mb16" type="success" show-icon :closable="false">
        <template #title>
          {{ $t('ticketPages.similarity.rebuild.resultSummary', { total: rebuildResult.total, processed: rebuildResult.processed, failed: rebuildResult.failed, skipped: rebuildResult.idempotentSkipped, synced: rebuildResult.qdrantSyncedFromCache }) }}
        </template>
      </el-alert>
      <el-space wrap>
        <el-button
          type="primary"
          :loading="saving"
          @click="handleSave"
          v-hasPermi="['ticket:similarity:config:edit']"
          >{{ $t('ticketPages.similarity.rebuild.saveConfig') }}</el-button
        >
        <el-button @click="loadConfig">{{ $t('ticketPages.similarity.rebuild.refreshConfig') }}</el-button>
        <el-button
          type="success"
          :loading="rebuilding"
          @click="handleRebuild"
          v-hasPermi="['ticket:similarity:rebuild']"
        >
          {{ $t('ticketPages.similarity.rebuild.start') }}
        </el-button>
      </el-space>
    </el-card>

    <!-- 工单AI分析拆分配置（阶段三）：摘要卡+设置弹窗，复用本页配置卡样式 -->
    <TicketAiSliceConfigCard class="mt16" />
  </div>
</template>

<script setup name="TicketSimilarityConfig">
  import {
    getTicketSimilarityConfig,
    listTicketSimilarityQdrantCollections,
    rebuildTicketSimilarity,
    saveTicketSimilarityConfig,
  } from '@/api/ticket/ticket';
  import { useI18n } from 'vue-i18n';
  import TicketAiSliceConfigCard from './TicketAiSliceConfigCard.vue';

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();
  // 表单标签宽度：中文较宽、英文较窄，按语言自适应（响应式跟随 locale 切换）
  const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '180px' : '150px'));

  const loading = ref(false);
  const saving = ref(false);
  const rebuilding = ref(false);
  const loadingCollections = ref(false);
  const rebuildResult = ref(null);
  const formRef = ref(null);
  const qdrantCollections = ref([]);
  const embeddingRequestParamsText = ref('{}');

  // 向量化字段白名单与后端 build_ticket_text 的 field_map 保持一致，
  // 后端会静默忽略白名单外的取值，这里不再展示无效选项。
  // label 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
  const fieldOptions = [
    { value: 'title', get label() { return t('ticketPages.similarity.field.title'); } },
    { value: 'description', get label() { return t('ticketPages.similarity.field.description'); } },
    { value: 'aiSummary', get label() { return t('ticketPages.similarity.field.aiSummary'); } },
    { value: 'symptom', get label() { return t('ticketPages.similarity.field.symptom'); } },
    { value: 'importantKeywords', get label() { return t('ticketPages.similarity.field.importantKeywords'); } },
  ];

  const sceneOptions = [
    {
      key: 'externalSync',
      get label() { return t('ticketPages.similarity.scene.externalSync'); },
      get desc() { return t('ticketPages.similarity.scene.externalSyncDesc'); },
    },
    {
      key: 'bitablePull',
      get label() { return t('ticketPages.similarity.scene.bitablePull'); },
      get desc() { return t('ticketPages.similarity.scene.bitablePullDesc'); },
    },
    { key: 'remotePull', get label() { return t('ticketPages.similarity.scene.remotePull'); }, get desc() { return t('ticketPages.similarity.scene.remotePullDesc'); } },
    { key: 'snowPull', get label() { return t('ticketPages.similarity.scene.snowPull'); }, get desc() { return t('ticketPages.similarity.scene.snowPullDesc'); } },
    { key: 'manualCreate', get label() { return t('ticketPages.similarity.scene.manualCreate'); }, get desc() { return t('ticketPages.similarity.scene.manualCreateDesc'); } },
    { key: 'manualUpdate', get label() { return t('ticketPages.similarity.scene.manualUpdate'); }, get desc() { return t('ticketPages.similarity.scene.manualUpdateDesc'); } },
    { key: 'import', get label() { return t('ticketPages.similarity.scene.import'); }, get desc() { return t('ticketPages.similarity.scene.importDesc'); } },
    { key: 'closeKnowledge', get label() { return t('ticketPages.similarity.scene.closeKnowledge'); }, get desc() { return t('ticketPages.similarity.scene.closeKnowledgeDesc'); } },
  ];

  const rules = {
    provider: [{ required: true, message: t('ticketPages.similarity.rule.provider'), trigger: 'change' }],
  };

  const usesLocalHash = computed(() => form.provider === 'local_hash');
  const usesExternalEmbedding = computed(() => ['embedding', 'qdrant'].includes(form.provider));
  const usesQdrant = computed(() => form.provider === 'qdrant');
  const embeddingProviderLabel = computed(() =>
    usesLocalHash.value ? t('ticketPages.similarity.provider.localHashShort') : t('ticketPages.similarity.provider.openAiCompatible')
  );
  const embeddingModeTip = computed(() =>
    usesLocalHash.value
      ? t('ticketPages.similarity.localHash.tip')
      : t('ticketPages.similarity.embedding.tip')
  );
  const rebuildProviderOptions = computed(() => [
    { label: t('ticketPages.similarity.rebuild.followConfig', { provider: form.provider }), value: '' },
    { label: form.provider, value: form.provider },
  ]);

  const selectedCollection = computed(() =>
    qdrantCollections.value.find((item) => item.name === form.qdrant.collection)
  );

  const dimensionMatched = computed(() => {
    if (!selectedCollection.value || !selectedCollection.value.dimension) {
      return true;
    }
    return Number(selectedCollection.value.dimension) === Number(form.embedding.dimension);
  });

  function createDefaultForm() {
    return {
      enabled: true,
      provider: 'local_hash',
      topK: 20,
      threshold: 0.05,
      keywordWeight: 0.15,
      vectorWeight: 0.85,
      fields: ['title', 'description', 'aiSummary', 'symptom', 'importantKeywords'],
      embedding: {
        provider: 'local_hash',
        model: 'local-hash',
        version: 'v1',
        dimension: 128,
        endpoint: '',
        apiKey: '',
        timeoutSeconds: 15,
        maxTextChars: 12000,
        requestParams: {},
      },
      qdrant: {
        url: 'http://127.0.0.1:6333',
        apiKey: '',
        collection: 'ticket_similarity',
        distance: 'Cosine',
        timeoutSeconds: 15,
        createCollection: true,
        recreateCollectionOnDimensionMismatch: false,
        fallbackToLocal: true,
      },
      sceneTriggers: {
        externalSync: true,
        bitablePull: true,
        remotePull: true,
        snowPull: false,
        manualCreate: true,
        manualUpdate: true,
        import: true,
        closeKnowledge: true,
      },
    };
  }

  const form = reactive(createDefaultForm());
  const rebuildForm = reactive({
    scope: 'all',
    pageSize: 100,
    provider: '',
    runInBackground: true,
    forceRebuild: false,
    ticketNosText: '',
  });

  watch(
    () => form.provider,
    (provider) => {
      form.embedding.provider = provider === 'local_hash' ? 'local_hash' : 'openai_compatible';
      if (rebuildForm.provider && rebuildForm.provider !== provider) {
        rebuildForm.provider = '';
      }
    }
  );

  function assignConfig(config = {}) {
    const defaults = createDefaultForm();
    const embeddingConfig = { ...defaults.embedding, ...(config.embedding || {}) };
    Object.assign(form, {
      ...defaults,
      ...config,
      fields:
        Array.isArray(config.fields) && config.fields.length ? config.fields : defaults.fields,
      embedding: embeddingConfig,
      qdrant: { ...defaults.qdrant, ...(config.qdrant || {}) },
      sceneTriggers: { ...defaults.sceneTriggers, ...(config.sceneTriggers || {}) },
    });
    form.embedding.provider = form.provider === 'local_hash' ? 'local_hash' : 'openai_compatible';
    embeddingRequestParamsText.value = formatRequestParams(form.embedding.requestParams);
  }

  function formatRequestParams(value) {
    const params = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    return JSON.stringify(params, null, 2);
  }

  function parseRequestParams() {
    const rawText = String(embeddingRequestParamsText.value || '').trim();
    if (!rawText) {
      return {};
    }
    const parsed = JSON.parse(rawText);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error(t('ticketPages.similarity.requestParamsNotObject'));
    }
    return parsed;
  }

  function buildPayload(requestParams = null) {
    return {
      enabled: Boolean(form.enabled),
      provider: String(form.provider || 'local_hash').trim(),
      topK: Number(form.topK || 20),
      threshold: Number(form.threshold || 0.05),
      keywordWeight: Number(form.keywordWeight || 0),
      vectorWeight: Number(form.vectorWeight || 0),
      fields: Array.isArray(form.fields) ? form.fields : [],
      embedding: {
        provider: String(form.embedding.provider || 'local_hash').trim(),
        model: String(form.embedding.model || '').trim(),
        version: String(form.embedding.version || 'v1').trim(),
        dimension: Number(form.embedding.dimension || 128),
        endpoint: String(form.embedding.endpoint || '').trim(),
        apiKey: String(form.embedding.apiKey || '').trim(),
        timeoutSeconds: Number(form.embedding.timeoutSeconds || 15),
        maxTextChars: Number(form.embedding.maxTextChars ?? 12000),
        requestParams:
          requestParams && typeof requestParams === 'object' && !Array.isArray(requestParams)
            ? requestParams
            : {},
      },
      qdrant: {
        url: String(form.qdrant.url || '').trim(),
        apiKey: String(form.qdrant.apiKey || '').trim(),
        collection: String(form.qdrant.collection || '').trim(),
        distance: String(form.qdrant.distance || 'Cosine').trim(),
        timeoutSeconds: Number(form.qdrant.timeoutSeconds || 15),
        createCollection: Boolean(form.qdrant.createCollection),
        recreateCollectionOnDimensionMismatch: Boolean(
          form.qdrant.recreateCollectionOnDimensionMismatch
        ),
        fallbackToLocal: Boolean(form.qdrant.fallbackToLocal),
      },
      sceneTriggers: { ...form.sceneTriggers },
    };
  }

  function loadConfig() {
    loading.value = true;
    getTicketSimilarityConfig()
      .then((response) => {
        assignConfig(response.data || {});
      })
      .finally(() => {
        loading.value = false;
      });
  }

  function handleSave() {
    formRef.value?.validate((valid) => {
      if (!valid) {
        return;
      }
      if (form.provider === 'qdrant' && selectedCollection.value && !dimensionMatched.value) {
        proxy.$modal.msgWarning(t('ticketPages.similarity.dimensionMismatchWarning'));
        return;
      }
      let requestParams = {};
      try {
        requestParams = parseRequestParams();
      } catch (error) {
        proxy.$modal.msgWarning(error.message || t('ticketPages.similarity.requestParamsInvalid'));
        return;
      }
      saving.value = true;
      saveTicketSimilarityConfig(buildPayload(requestParams))
        .then((response) => {
          assignConfig(response.data || {});
          proxy.$modal.msgSuccess(t('ticketPages.common.saveSuccess'));
        })
        .finally(() => {
          saving.value = false;
        });
    });
  }

  function parseTicketNos() {
    const ticketNos = [];
    String(rebuildForm.ticketNosText || '')
      .split(/[\s,，;；]+/)
      .map((item) => String(item || '').trim())
      .filter(Boolean)
      .forEach((item) => {
        if (!ticketNos.includes(item)) {
          ticketNos.push(item);
        }
      });
    return ticketNos;
  }

  function formatCollectionLabel(item) {
    const dimension = item.dimension ? t('ticketPages.similarity.dimensionValue', { value: item.dimension }) : t('ticketPages.similarity.dimensionUnknown');
    const distance = item.distance ? ` / ${item.distance}` : '';
    const status = item.status ? ` / ${item.status}` : '';
    return `${item.name}${t('ticketPages.similarity.collectionLabelWrapper', { detail: `${dimension}${distance}${status}` })}`;
  }

  function loadQdrantCollections() {
    loadingCollections.value = true;
    let requestParams = {};
    try {
      requestParams = parseRequestParams();
    } catch (error) {
      proxy.$modal.msgWarning(error.message || t('ticketPages.similarity.requestParamsInvalid'));
      loadingCollections.value = false;
      return;
    }
    const payload = buildPayload(requestParams);
    listTicketSimilarityQdrantCollections({
      embedding: payload.embedding,
      qdrant: payload.qdrant,
    })
      .then((response) => {
        qdrantCollections.value = Array.isArray(response.data?.collections)
          ? response.data.collections
          : [];
        proxy.$modal.msgSuccess(t('ticketPages.similarity.collectionsRefreshed'));
      })
      .finally(() => {
        loadingCollections.value = false;
      });
  }

  function handleRebuild() {
    const ticketNos = rebuildForm.scope === 'nos' ? parseTicketNos() : [];
    if (rebuildForm.scope === 'nos' && !ticketNos.length) {
      proxy.$modal.msgWarning(t('ticketPages.similarity.ticketNosRequired'));
      return;
    }
    const payload = {
      allTickets: rebuildForm.scope === 'all',
      ticketNos: ticketNos.length ? ticketNos : null,
      pageSize: Number(rebuildForm.pageSize || 100),
      provider: rebuildForm.provider || null,
      includeQdrant: null,
      runInBackground: Boolean(rebuildForm.runInBackground),
      forceRebuild: Boolean(rebuildForm.forceRebuild),
    };
    rebuilding.value = true;
    rebuildTicketSimilarity(payload)
      .then((response) => {
        if (payload.runInBackground) {
          // 后台模式接口只返回任务提交确认（无统计字段），不能作为重建结果渲染；
          // 实际进度通过服务日志"工单向量重建批次"关键字查看。
          rebuildResult.value = null;
          proxy.$modal.msgSuccess(t('ticketPages.similarity.rebuild.submittedBackground'));
          return;
        }
        // 同步模式返回真实摘要；校验 total 为数字后再渲染，避免误渲染异常响应
        const result = response.data || null;
        rebuildResult.value = result && typeof result.total === 'number' ? result : null;
        proxy.$modal.msgSuccess(t('ticketPages.similarity.rebuild.completed'));
      })
      .finally(() => {
        rebuilding.value = false;
      });
  }

  onMounted(() => {
    loadConfig();
  });
</script>

<style scoped>
  .ticket-similarity-config-page {
    padding-bottom: 72px;
  }

  .page-intro {
    margin-bottom: 16px;
  }

  .page-intro__eyebrow {
    color: #409eff;
    font-size: 13px;
    font-weight: 600;
  }

  .page-intro__title {
    margin: 4px 0;
    font-size: 22px;
    font-weight: 700;
  }

  .page-intro__desc {
    margin: 0;
    color: #606266;
    line-height: 1.6;
  }

  .config-card {
    display: inline-table;
    border-radius: 6px;
  }

  .mt16 {
    margin-top: 16px;
  }

  .mb16 {
    margin-bottom: 16px;
  }

  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .trigger-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
    gap: 12px;
  }

  .trigger-item {
    display: flex;
    align-items: center;
    justify-content: space-between;
    min-height: 72px;
    padding: 12px;
    border: 1px solid #ebeef5;
    border-radius: 6px;
    background: #fff;
  }

  .trigger-title {
    font-weight: 600;
    color: #303133;
  }

  .trigger-desc {
    margin-top: 4px;
    color: #909399;
    font-size: 12px;
    line-height: 1.4;
  }
</style>
