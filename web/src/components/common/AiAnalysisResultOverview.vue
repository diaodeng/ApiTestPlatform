<template>
  <div class="ai-result-overview">
    <!-- 失败/取消原因：优先于结构化结果展示，口径与桌面任务原文弹窗一致 -->
    <el-alert
      v-if="errorMessage"
      type="error"
      show-icon
      :title="errorMessage"
      :closable="false"
      class="ov-alert"
    />

    <template v-if="hasResult">
      <!-- 状态与元信息行：终态 tag + 置信度 + 版本/分支，一行收纳；
           宿主已自行展示状态/版本时可通过 show-meta=false 隐藏避免重复 -->
      <div v-if="showMeta" class="ov-meta">
        <el-tag size="small" :type="statusMeta.tagType" effect="light">
          {{ statusMeta.label }}
        </el-tag>
        <span v-if="confidenceText" class="ov-meta-item">置信度 {{ confidenceText }}</span>
        <span v-if="versionKeyText" class="ov-meta-item">{{ versionKeyText }}</span>
        <span v-if="branchNameText" class="ov-meta-item">{{ branchNameText }}</span>
      </div>

      <!-- 核心结论：摘要 / 根因 / 解决方案，阅读优先级最高，默认平铺展开 -->
      <div v-for="field in mainFields" :key="field.key" class="ov-block">
        <div class="ov-block-title">{{ field.label }}</div>
        <MarkdownView class="ov-block-content" :content="field.value" />
      </div>

      <!-- 长尾字段：折叠收纳，按需展开；无内容的分组整组隐藏 -->
      <el-collapse v-if="extraSections.length" v-model="openedSections" class="ov-collapse">
        <el-collapse-item
          v-for="section in extraSections"
          :key="section.title"
          :name="section.title"
        >
          <template #title>
            <span class="ov-collapse-title">{{ section.title }}</span>
          </template>
          <div v-for="item in section.items" :key="item.key" class="ov-section-item">
            <!-- 组内多字段时显示字段小标题；单字段组标题已表达语义，不重复 -->
            <div v-if="section.items.length > 1" class="ov-item-label">{{ item.label }}</div>
            <MarkdownView class="ov-block-content" :content="item.value" />
          </div>
        </el-collapse-item>
      </el-collapse>
    </template>

    <!-- 无结构化结果（失败/取消/历史消息）：友好提示，原始JSON页签仍可查看 -->
    <div v-else class="ov-empty">
      该记录没有结构化分析结果，可切换到"原始JSON"页签查看原始数据
    </div>
  </div>
</template>

<script setup name="AiAnalysisResultOverview">
  import { computed, ref } from 'vue';
  import MarkdownView from '@/components/common/MarkdownView.vue';

  const props = defineProps({
    // 消息 attachments：{ taskStatus, taskId, errorMessage?, result? }，result 为 AI 分析结果载荷
    attachments: {
      type: Object,
      default: null,
    },
    // 是否展示组件内状态元信息行（终态tag+置信度+版本/分支）；
    // 宿主界面已自行展示这些信息时（如任务原文弹窗顶部 descriptions）传 false 避免重复
    showMeta: {
      type: Boolean,
      default: true,
    },
  });

  // 结构化字段中文标题（snake_case → 人工阅读友好标题），与桌面任务原文弹窗白名单字段对齐
  const FIELD_LABELS = {
    analysis_summary: '摘要',
    root_cause: '根因分析',
    fix_suggestion: '解决方案',
    symptom: '问题症状',
    investigation_steps: '排查过程',
    evidence: '证据',
    risk_items: '风险说明',
    next_steps: '后续步骤',
    prevention_actions: '预防措施',
    similar_cases: '相似案例',
    sop_suggestion: 'SOP建议',
    owner_suggestion: '负责人建议',
    monitoring_suggestion: '监控建议',
    related_files: '相关文件',
    related_functions: '相关函数',
  };

  // 核心结论字段：阅读优先级最高，默认平铺展开
  const MAIN_KEYS = ['analysis_summary', 'root_cause', 'fix_suggestion'];

  // 长尾字段分组：折叠收纳，每组一个阅读友好标题，组内可含多个字段
  const EXTRA_SECTION_DEFS = [
    { title: '风险说明', keys: ['risk_items'] },
    { title: '预防与后续', keys: ['prevention_actions', 'next_steps'] },
    { title: '症状与排查过程', keys: ['symptom', 'investigation_steps'] },
    { title: '证据', keys: ['evidence'] },
    { title: '相似案例', keys: ['similar_cases'] },
    { title: '补充建议', keys: ['sop_suggestion', 'owner_suggestion', 'monitoring_suggestion'] },
    { title: '相关文件与函数', keys: ['related_files', 'related_functions'] },
  ];

  /**
   * 把结果字段值归一化为 markdown 文本；数组拼成列表条目（与桌面白名单渲染口径一致）。
   * @param {unknown} value 字段原始值。
   * @returns {string} markdown 文本；空值返回空串。
   */
  function toMarkdownText(value) {
    if (Array.isArray(value)) {
      return value.map((item) => `- ${String(item)}`).join('\n');
    }
    if (typeof value === 'string') return value;
    if (value === null || value === undefined) return '';
    // 数字/布尔等标量转字符串展示
    return String(value);
  }

  /**
   * 判断归一化后的文本是否为有效内容（非纯空白）。
   * @param {string} text 归一化文本。
   * @returns {boolean} 是否有效。
   */
  function hasText(text) {
    return Boolean(String(text || '').trim());
  }

  // 分析结果载荷（result）：仅接受对象形态；老数据可能缺失该键
  const result = computed(() => {
    const value = props.attachments?.result;
    return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
  });

  const hasResult = computed(() => Boolean(result.value));

  // === 状态与元信息 ===
  // 终态展示口径与消息流头部一致：failed=分析失败 / canceled=已取消 / 其余（含历史无标记）=分析完成
  const STATUS_META = {
    success: { label: '分析完成', tagType: 'success' },
    failed: { label: '分析失败', tagType: 'danger' },
    canceled: { label: '已取消', tagType: 'info' },
  };
  const statusMeta = computed(() => {
    const status = String(props.attachments?.taskStatus || '').trim();
    return STATUS_META[status] || { label: '分析完成', tagType: 'success' };
  });

  // 失败/取消原因（服务端截断至500字符）
  const errorMessage = computed(() => String(props.attachments?.errorMessage || '').trim());

  const confidenceText = computed(() => {
    const value = result.value?.confidence;
    if (value === null || value === undefined || value === '') return '';
    return String(value);
  });

  const versionKeyText = computed(() => {
    const value = String(result.value?.version_key || '').trim();
    return value ? `版本 ${value}` : '';
  });

  const branchNameText = computed(() => {
    const value = String(result.value?.branch_name || '').trim();
    return value ? `分支 ${value}` : '';
  });

  // 主字段列表：仅保留有内容的字段，空字段整块隐藏，保持排版紧凑
  const mainFields = computed(() => {
    if (!result.value) return [];
    return MAIN_KEYS.map((key) => ({
      key,
      label: FIELD_LABELS[key] || key,
      value: toMarkdownText(result.value[key]),
    })).filter((field) => hasText(field.value));
  });

  // 折叠分组列表：组内字段过滤后仍有内容才成组，空组隐藏
  const extraSections = computed(() => {
    if (!result.value) return [];
    const sections = [];
    for (const def of EXTRA_SECTION_DEFS) {
      const items = def.keys
        .map((key) => ({
          key,
          label: FIELD_LABELS[key] || key,
          value: toMarkdownText(result.value[key]),
        }))
        .filter((item) => hasText(item.value));
      if (items.length) {
        sections.push({ title: def.title, items });
      }
    }
    return sections;
  });

  // 当前展开的折叠分组：默认全部收起，用户按需展开
  const openedSections = ref([]);
</script>

<style scoped>
  .ai-result-overview {
    font-size: 13px;
  }

  .ov-alert {
    margin-bottom: 10px;
  }

  .ov-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
    color: #909399;
    font-size: 12px;
  }

  .ov-meta-item {
    color: #606266;
  }

  .ov-block {
    margin-bottom: 12px;
  }

  /* 字段标题：左侧主题色竖条增强区块识别度 */
  .ov-block-title {
    margin-bottom: 4px;
    padding-left: 8px;
    border-left: 3px solid #409eff;
    color: #303133;
    font-size: 13px;
    font-weight: 600;
    line-height: 1.35;
  }

  .ov-collapse {
    border-top: 1px solid #f0f2f5;
    border-bottom: 0;
  }

  .ov-collapse :deep(.el-collapse-item__header) {
    height: 36px;
    font-size: 13px;
  }

  .ov-collapse :deep(.el-collapse-item__wrap) {
    border-bottom: 1px solid #f0f2f5;
  }

  .ov-collapse :deep(.el-collapse-item__content) {
    padding-top: 4px;
    padding-bottom: 12px;
  }

  .ov-collapse-title {
    color: #303133;
    font-weight: 500;
  }

  .ov-section-item {
    margin-bottom: 8px;
  }

  .ov-section-item:last-child {
    margin-bottom: 0;
  }

  .ov-item-label {
    margin-bottom: 4px;
    color: #909399;
    font-size: 12px;
  }

  .ov-empty {
    padding: 8px 0;
    color: #909399;
    font-size: 13px;
  }
</style>
