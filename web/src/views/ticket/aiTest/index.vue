<template>
  <div class="app-container ticket-ai-test-page">
    <el-card shadow="never" class="test-card">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.aiTest.title') }}</span>
          <span class="header-tip">{{ $t('ticketPages.aiTest.headerTip') }}</span>
        </div>
      </template>

      <el-form :model="form" :label-width="labelWidth" v-loading="loading">
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('ticketPages.aiTest.taskType')" required>
              <el-select v-model="form.taskType" :placeholder="$t('ticketPages.aiTest.taskTypePlaceholder')" style="width: 100%" @change="handleTaskTypeChange">
                <el-option v-for="item in taskTypeOptions" :key="item.value" :label="item.label" :value="item.value">
                  <span>{{ item.label }}</span>
                  <span class="option-desc">{{ item.description }}</span>
                </el-option>
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('ticketPages.aiTest.ticket')" required>
              <el-select
                v-model="form.ticketNo"
                :placeholder="$t('ticketPages.aiTest.ticketPlaceholder')"
                filterable
                remote
                :remote-method="searchTickets"
                :loading="ticketSearching"
                style="width: 100%"
                @change="handleTicketChange"
              >
                <el-option
                  v-for="item in ticketOptions"
                  :key="item.ticketNo"
                  :label="`${item.ticketNo} ${item.title.slice(0, 30)}`"
                  :value="item.ticketNo"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="Provider" required>
              <el-select
                v-model="form.providerCode"
                :placeholder="$t('ticketPages.aiTest.providerPlaceholder')"
                filterable
                style="width: 100%"
                @change="handleProviderChange"
              >
                <el-option
                  v-for="item in options.providers"
                  :key="item.providerCode"
                  :label="formatProviderLabel(item)"
                  :value="item.providerCode"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('ticketPages.aiTest.model')">
              <el-select
                v-model="form.modelName"
                :placeholder="$t('ticketPages.aiTest.modelPlaceholder')"
                filterable
                clearable
                style="width: 100%"
                :disabled="!form.providerCode"
              >
                <el-option
                  v-for="item in providerModels"
                  :key="item.modelId"
                  :label="item.displayName || item.modelId"
                  :value="item.modelId"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('ticketPages.aiTest.promptTemplate')">
              <el-select v-model="form.promptCode" :placeholder="$t('ticketPages.aiTest.promptTemplatePlaceholder')" filterable style="width: 100%" @change="handlePromptChange">
                <el-option
                  v-for="item in filteredPromptTemplates"
                  :key="item.templateCode"
                  :label="`${item.templateName} [${item.templateCode}]${item.isDefault ? ' ' + $t('ticketPages.aiTest.defaultSuffix') : ''}`"
                  :value="item.templateCode"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="form.taskType === 'sync_extract'" :span="8">
            <el-form-item :label="$t('ticketPages.aiTest.extractInput')">
              <el-radio-group v-model="form.useTicketDescriptionOnly">
                <el-radio :value="false">{{ $t('ticketPages.aiTest.withRawPayload') }}</el-radio>
                <el-radio :value="true">{{ $t('ticketPages.aiTest.titleDescriptionOnly') }}</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item :label="$t('ticketPages.aiTest.prompt')">
          <div class="prompt-editor-wrapper">
            <el-input
              v-model="form.promptOverride"
              type="textarea"
              :rows="12"
              :placeholder="$t('ticketPages.aiTest.promptOverridePlaceholder')"
            />
            <div class="prompt-editor-toolbar">
              <el-button size="small" :disabled="!form.promptCode" @click="fillPromptTemplate">{{ $t('ticketPages.aiTest.refillTemplate') }}</el-button>
              <el-button size="small" :disabled="!form.promptOverride" @click="form.promptOverride = ''">{{ $t('ticketPages.aiTest.clearEditing') }}</el-button>
              <span class="prompt-source-tip">{{ promptSourceTip }}</span>
            </div>
          </div>
        </el-form-item>

        <el-form-item v-if="ticketContext.title || ticketContext.description" :label="$t('ticketPages.aiTest.ticketContent')">
          <el-collapse class="context-collapse">
            <el-collapse-item :title="$t('ticketPages.aiTest.titleDescHeading', { titleLen: ticketContext.title.length, descLen: ticketContext.description.length })">
              <div class="context-block">
                <div class="context-label">{{ $t('ticketPages.aiTest.ticketTitle') }}</div>
                <div class="context-text">{{ ticketContext.title || '-' }}</div>
                <div class="context-label">{{ $t('ticketPages.aiTest.ticketDescription') }}</div>
                <pre class="context-pre">{{ ticketContext.description || '-' }}</pre>
                <div v-if="ticketContext.rawPayload" class="context-label">{{ $t('ticketPages.aiTest.rawPayloadLabel') }}</div>
                <pre v-if="ticketContext.rawPayload" class="context-pre">{{ formatJson(ticketContext.rawPayload) }}</pre>
              </div>
            </el-collapse-item>
          </el-collapse>
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="running" :disabled="!canRun" @click="handleRun">
            {{ running ? $t('ticketPages.aiTest.running') : $t('ticketPages.aiTest.runTest') }}
          </el-button>
          <span v-if="result" class="run-meta">
            {{ $t('ticketPages.aiTest.elapsed', { ms: result.elapsedMs }) }}
            <template v-if="tokenSummary"> · Token {{ tokenSummary }}</template>
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card v-if="result" shadow="never" class="test-card">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.aiTest.resultTitle') }}</span>
          <el-tag :type="result.success ? 'success' : 'danger'" size="small">
            {{ result.success ? $t('ticketPages.common.enabled') : $t('ticketPages.aiTest.failedTag') }}
          </el-tag>
          <span class="header-tip">{{ result.providerCode }} / {{ result.modelName }} · {{ $t('ticketPages.aiTest.promptLabel', { source: promptSourceText(result) }) }}</span>
        </div>
      </template>

      <el-alert v-if="!result.success" :title="$t('ticketPages.aiTest.runFailed', { message: result.errorMessage })" type="error" :closable="false" show-icon class="result-alert" />
      <el-alert
        v-for="(warning, index) in allWarnings"
        :key="`w-${index}`"
        :title="warning"
        type="warning"
        :closable="false"
        show-icon
        class="result-alert"
      />

      <el-tabs>
        <el-tab-pane :label="$t('ticketPages.aiTest.tab.normalized')" v-if="hasNormalized">
          <pre class="result-pre">{{ formatJson(result.normalized) }}</pre>
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketPages.aiTest.tab.parsedJson')" v-if="result.parsed && Object.keys(result.parsed).length">
          <pre class="result-pre">{{ formatJson(result.parsed) }}</pre>
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketPages.aiTest.tab.rawOutput')" v-if="result.rawText">
          <pre class="result-pre">{{ result.rawText }}</pre>
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketPages.aiTest.tab.actualPrompts')">
          <div class="context-block">
            <div class="context-label">{{ $t('ticketPages.aiTest.systemPrompt') }}</div>
            <pre class="context-pre">{{ result.systemPrompt || '-' }}</pre>
            <div class="context-label">{{ $t('ticketPages.aiTest.userPrompt') }}</div>
            <pre class="context-pre">{{ result.userPrompt || '-' }}</pre>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<script setup name="TicketAiTest">
import { computed, reactive, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { ElMessage } from 'element-plus';
import {
  getTicketAiTestOptions,
  getTicketAiTestContext,
  getTicketAiTestPromptContent,
  runTicketAiTest,
  searchTicketAiTestTickets,
} from '@/api/ticket/aiTest';

const { proxy } = getCurrentInstance();
const { t, te } = useI18n();
// 表单 label 宽度：英文文案比中文长，按当前语言动态调整
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '110px'));

// 任务类型默认提示词映射，与后端 TASK_DEFAULT_PROMPT_CODES 保持一致
const TASK_DEFAULT_PROMPTS = {
  sync_extract: 'ticket_sync_extract_default',
  classification: 'ticket_stat_classify_default',
  translate: 'ticket_translate_default',
  title_summary: 'ticket_title_summary_default',
  knowledge: 'ticket_knowledge_extract_default',
};

const loading = ref(false);
const running = ref(false);
const ticketSearching = ref(false);
const ticketOptions = ref([]);
const options = reactive({ taskTypes: [], providers: [], providerModels: {}, promptTemplates: [] });
const ticketContext = reactive({ title: '', description: '', rawPayload: null });
const result = ref(null);

const form = reactive({
  taskType: 'sync_extract',
  ticketNo: '',
  providerCode: '',
  modelName: '',
  promptCode: '',
  promptOverride: '',
  useTicketDescriptionOnly: false,
});

// 任务类型下拉：value 为逻辑值保持后端枚举，label/描述用 getter 实时翻译（后端返回的 name/description 为英文兜底）
const taskTypeOptions = computed(() => (options.taskTypes || []).map((item) => ({
  value: item.value,
  get label() { return te(`ticketPages.aiTest.taskTypes.${item.value}`) ? t(`ticketPages.aiTest.taskTypes.${item.value}`) : item.name || item.value; },
  get description() { return te(`ticketPages.aiTest.taskTypes.${item.value}Desc`) ? t(`ticketPages.aiTest.taskTypes.${item.value}Desc`) : item.description || ''; },
})));

const canRun = computed(() => form.taskType && form.ticketNo && form.providerCode);
const providerModels = computed(() => options.providerModels[form.providerCode] || []);
const filteredPromptTemplates = computed(() => {
  // 默认只展示与当前任务类型相关的模板；无匹配时展示全部
  const matched = options.promptTemplates.filter((item) => (item.taskTypes || []).includes(form.taskType));
  return matched.length ? matched : options.promptTemplates;
});
const hasNormalized = computed(() => result.value && result.value.normalized && Object.keys(result.value.normalized).length);
const allWarnings = computed(() => {
  if (!result.value) return [];
  return [...(result.value.machineNumberWarnings || []), ...(result.value.warnings || [])];
});
const tokenSummary = computed(() => {
  if (!result.value || !result.value.tokenUsage) return '';
  const usage = result.value.tokenUsage;
  const parts = [];
  if (usage.input_tokens != null) parts.push(t('ticketPages.aiTest.tokenInput', { count: usage.input_tokens }));
  if (usage.output_tokens != null) parts.push(t('ticketPages.aiTest.tokenOutput', { count: usage.output_tokens }));
  if (usage.total_tokens != null) parts.push(t('ticketPages.aiTest.tokenTotal', { count: usage.total_tokens }));
  return parts.join(' / ');
});
const promptSourceTip = computed(() => {
  if (!form.promptOverride || !form.promptOverride.trim()) return t('ticketPages.aiTest.willUseTemplate');
  return t('ticketPages.aiTest.willUseOverride');
});

function formatProviderLabel(item) {
  const code = item.providerCode || '';
  const name = item.providerName || code || '-';
  const modelName = item.defaultModel || '';
  return `${name}${code && name !== code ? ` [${code}]` : ''}${modelName ? ` - ${modelName}` : ''}`;
}

function promptSourceText(runResult) {
  if (!runResult) return '';
  const code = runResult.promptCode || '-';
  return runResult.promptSource === 'override' ? t('ticketPages.aiTest.promptSourceOverride', { code }) : t('ticketPages.aiTest.promptSourceTemplate', { code });
}

function formatJson(value) {
  return JSON.stringify(value, null, 2);
}

async function loadOptions() {
  loading.value = true;
  try {
    const res = await getTicketAiTestOptions();
    const data = res.data || {};
    options.taskTypes = data.taskTypes || [];
    options.providers = data.providers || [];
    options.providerModels = data.providerModels || {};
    options.promptTemplates = data.promptTemplates || [];
  } catch (e) {
    console.error('加载测试选项失败', e);
  } finally {
    loading.value = false;
  }
}

async function searchTickets(keyword) {
  const normalized = String(keyword || '').trim();
  if (!normalized) {
    ticketOptions.value = [];
    return;
  }
  ticketSearching.value = true;
  try {
    const res = await searchTicketAiTestTickets(normalized);
    ticketOptions.value = (res.data && res.data.rows) || [];
  } catch (e) {
    console.error('搜索工单失败', e);
  } finally {
    ticketSearching.value = false;
  }
}

async function handleTicketChange(ticketNo) {
  result.value = null;
  ticketContext.title = '';
  ticketContext.description = '';
  ticketContext.rawPayload = null;
  if (!ticketNo) return;
  loading.value = true;
  try {
    const res = await getTicketAiTestContext(ticketNo);
    const data = res.data || {};
    ticketContext.title = data.title || '';
    ticketContext.description = data.description || '';
    ticketContext.rawPayload = data.rawPayload || null;
  } catch (e) {
    console.error('加载工单上下文失败', e);
    ElMessage.error(t('ticketPages.aiTest.msg.loadContextFailed'));
  } finally {
    loading.value = false;
  }
}

function handleTaskTypeChange() {
  // 切换任务类型时重置为该类型默认提示词
  form.promptCode = TASK_DEFAULT_PROMPTS[form.taskType] || '';
  fillPromptTemplate();
}

function handleProviderChange() {
  form.modelName = '';
}

function fillPromptTemplate() {
  if (!form.promptCode) return;
  const template = options.promptTemplates.find((item) => item.templateCode === form.promptCode);
  if (!template) {
    ElMessage.warning(t('ticketPages.aiTest.msg.templateNotFound'));
    return;
  }
  loadTemplateContent(form.promptCode);
}

async function loadTemplateContent(templateCode) {
  loading.value = true;
  try {
    const res = await getTicketAiTestPromptContent(templateCode);
    form.promptOverride = (res.data && res.data.promptContent) || '';
  } catch (e) {
    console.error('回填提示词模板失败', e);
    ElMessage.error(t('ticketPages.aiTest.msg.refillFailed'));
  } finally {
    loading.value = false;
  }
}

async function handlePromptChange() {
  if (!form.promptCode) {
    form.promptOverride = '';
    return;
  }
  await fillPromptTemplate();
}

async function handleRun() {
  if (!canRun.value) {
    ElMessage.warning(t('ticketPages.aiTest.msg.selectionRequired'));
    return;
  }
  running.value = true;
  result.value = null;
  try {
    const res = await runTicketAiTest({
      taskType: form.taskType,
      ticketNo: form.ticketNo,
      providerCode: form.providerCode,
      modelName: form.modelName || '',
      promptCode: form.promptCode || '',
      promptOverride: form.promptOverride || '',
      useTicketDescriptionOnly: form.useTicketDescriptionOnly,
    });
    result.value = res.data || { success: false, errorMessage: t('ticketPages.aiTest.msg.emptyResponse') };
  } catch (e) {
    console.error('执行测试失败', e);
    ElMessage.error(e.msg || t('ticketPages.aiTest.msg.runFailed'));
  } finally {
    running.value = false;
  }
}

loadOptions();
</script>
