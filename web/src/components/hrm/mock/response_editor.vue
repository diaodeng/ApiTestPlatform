<template>
  <el-card class="response-editor-card">
    <template #header>
      <slot name="header">{{ t('hrmWidgets.mock.response.fallbackHeader') }}</slot>
    </template>

    <MockConditionEditor
      v-if="showCondition"
      v-model="responseData.responseCondition"
      :title="resolvedConditionTitle"
      :editable="!disabled"
      :add-button-text="resolvedConditionAddButtonText"
      :empty-text="t('hrmWidgets.mock.response.noConditionDefault')"
    />

    <el-card class="response-config-card">
      <template #header>
        {{ t('hrmWidgets.mock.response.responseConfig') }}
        <el-button
          v-if="!disabled"
          class="add-header-btn"
          @click="addHeader"
          type="primary"
          icon="Plus"
        >{{ t('hrmWidgets.mock.response.addResponseHeader') }}</el-button>
      </template>

      <el-row :gutter="20">
        <el-col :span="6">
          <el-form-item :label="t('hrmWidgets.mock.response.statusCodeLabel')">
            <el-input-number v-model="responseData.statusCode" :min="0" :disabled="disabled" />
          </el-form-item>
        </el-col>
        <el-col :span="6">
          <el-form-item :label="t('hrmWidgets.mock.response.delayLabel')">
            <el-input-number
              v-model="responseData.delay"
              :min="0"
              :max="9999999"
              :disabled="disabled"
            />
          </el-form-item>
        </el-col>
      </el-row>

      <el-form-item :label="t('hrmWidgets.mock.response.headersLabel')">
        <div
          v-for="(header, idx) in responseData.headersTemplate"
          :key="idx"
          class="header-item"
        >
          <el-input v-model="header.key" :placeholder="t('hrmWidgets.mock.response.headerNamePlaceholder')" style="width: 200px" :disabled="disabled" />
          <span style="margin: 0 10px">:</span>
          <el-input v-model="header.value" :placeholder="t('hrmWidgets.mock.response.headerValuePlaceholder')" style="width: 300px" :disabled="disabled" />
          <el-button v-if="!disabled" @click="removeHeader(idx)" type="danger" icon="Delete" />
        </div>
      </el-form-item>

      <el-form-item :label="t('hrmWidgets.mock.response.bodyTemplateLabel')">
        <template #label>
          <el-text>{{ t('hrmWidgets.mock.response.bodyTemplateLabel') }}</el-text>
          <el-popover v-if="showVariableGuide" :title="t('hrmWidgets.mock.response.variableGuideTitle')" placement="right-start" :width="700">
            <el-text>{{ variableUsageExample }}</el-text>
            <el-table :data="helpGridData">
              <el-table-column width="300" property="name" :label="t('hrmWidgets.mock.response.varNameLabel')" />
              <el-table-column width="150" property="desc" :label="t('hrmWidgets.mock.response.descLabel')" />
              <el-table-column width="200" property="example" :label="t('hrmWidgets.mock.response.exampleLabel')" />
            </el-table>
            <pre>
{
    'request': {
        'path': self.request.path_params,
        'method': self.request.method,
        'args': dict(self.request.query_params),
        'headers': dict(self.request.headers),
        "body": getattr(self.request, "body_data", None),
    },
    'random': {
        'int': lambda a, b: random.randint(a, b),
        'string': lambda l: ''.join(random.choices('abcdefghijklmnopqrstuvwxyz', k=l))
    },
    'time': {
        'now': time.time(),
        'iso': datetime.datetime.now().isoformat(),
        'format': lambda format: datetime.datetime.now().strftime(format)
    },
    'uuid': str(uuid.uuid4())
}
            </pre>
            <template #reference>
              <el-text>
                <el-icon>
                  <View />
                </el-icon>
              </el-text>
            </template>
          </el-popover>
        </template>
        <el-alert v-if="showVariableGuide" type="info" show-icon style="margin-bottom: 10px">
          {{ templateSyntaxTip }}
        </el-alert>
        <el-input
          v-model="responseData.bodyTemplate"
          type="textarea"
          :rows="10"
          :disabled="disabled"
          :placeholder="t('hrmWidgets.mock.response.bodyPlaceholder')"
        />
      </el-form-item>
    </el-card>
  </el-card>
</template>

<script setup>
  import { computed, watchEffect } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { View } from '@element-plus/icons-vue';
  import MockConditionEditor from '@/components/hrm/mock/condition_editor.vue';

  const { t } = useI18n();
  const responseData = defineModel({ type: Object, required: true });

  const props = defineProps({
    disabled: { type: Boolean, default: false },
    showCondition: { type: Boolean, default: true },
    showVariableGuide: { type: Boolean, default: true },
    conditionTitle: { type: String, default: undefined },
    conditionAddButtonText: { type: String, default: undefined },
    gridData: { type: Array, default: () => [] },
  });

  // 条件编辑器的默认文案走 i18n，调用方传入自定义文案则优先使用
  const resolvedConditionTitle = computed(() => props.conditionTitle ?? t('hrmWidgets.mock.response.matchConditionTitle'));
  const resolvedConditionAddButtonText = computed(() => props.conditionAddButtonText ?? t('hrmWidgets.mock.condition.addCondition'));
  // 变量使用示例：固定展示"变量使用格式：{{变量名}}"（大括号是展示字面量，与 i18n 插值语法冲突故整体拼串）
  const variableUsageExample = computed(() => `${t('hrmWidgets.mock.response.variableUsageFormat')}{{变量名}}`);
  // 模板语法提示（示例内容为字面量，整体拼串避免 vue 模板解析花括号）
  const templateSyntaxTip = computed(() =>
    `${t('hrmWidgets.mock.response.templateSyntax')} "{{ request.args.id }}" | "{{ random.int(1,100) }}" | "{{ time.iso }}"`
  );

  const defaultGridData = computed(() => [
    {
      example: '/test',
      name: 'request.path',
      desc: t('hrmWidgets.mock.response.descRequestPath'),
    },
    {
      example: '6',
      name: 'random.int(1,100)',
      desc: t('hrmWidgets.mock.response.descRandomNumber'),
    },
    {
      example: 'ak',
      name: 'random.string(2)',
      desc: t('hrmWidgets.mock.response.descRandomString'),
    },
    {
      example: '1767496712',
      name: 'time.now',
      desc: t('hrmWidgets.mock.response.descCurrentTime'),
    },
    {
      example: '20251230 121212',
      name: 'time.format("%y%m%d %H%M%S")',
      desc: t('hrmWidgets.mock.response.descTimeFormat'),
    },
    {
      example: '1960446465473536',
      name: 'uuid',
      desc: 'uuid',
    },
  ]);

  const helpGridData = computed(() => {
    if (Array.isArray(props.gridData) && props.gridData.length > 0) {
      return props.gridData;
    }
    return defaultGridData.value;
  });

  function addHeader() {
    if (!responseData.value || typeof responseData.value !== 'object') {
      return;
    }
    if (!Array.isArray(responseData.value.headersTemplate)) {
      responseData.value.headersTemplate = [];
    }
    responseData.value.headersTemplate.push({ key: '', value: '' });
  }

  function removeHeader(index) {
    if (!responseData.value || typeof responseData.value !== 'object') {
      return;
    }
    if (!Array.isArray(responseData.value.headersTemplate)) {
      responseData.value.headersTemplate = [];
      return;
    }
    responseData.value.headersTemplate.splice(index, 1);
  }

  watchEffect(() => {
    if (!responseData.value || typeof responseData.value !== 'object') {
      return;
    }
    if (!Array.isArray(responseData.value.responseCondition)) {
      responseData.value.responseCondition = [];
    }
    if (!Array.isArray(responseData.value.headersTemplate)) {
      responseData.value.headersTemplate = [];
    }
    if (responseData.value.statusCode === undefined || responseData.value.statusCode === null) {
      responseData.value.statusCode = 200;
    }
    if (responseData.value.delay === undefined || responseData.value.delay === null) {
      responseData.value.delay = 0;
    }
  });
</script>

<style scoped>
  .response-editor-card :deep(.el-card__header) {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .response-config-card {
    margin-top: 8px;
  }

  .add-header-btn {
    margin-left: auto;
  }

  .header-item {
    margin-bottom: 12px;
    padding: 8px;
    border: 1px solid #ebeef5;
    border-radius: 4px;
  }
</style>
