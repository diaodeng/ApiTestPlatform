<template>
  <el-form :inline="true" :model="bindForm" label-width="90px">
    <el-form-item :label="$t('ticketMain.issueDrawer.ticketNoLabel')">
      <el-select
        v-model="bindForm.ticketNos"
        multiple
        filterable
        remote
        reserve-keyword
        clearable
        collapse-tags
        collapse-tags-tooltip
        :placeholder="$t('ticketMain.issueDrawer.searchTicketsPlaceholder')"
        :remote-method="searchBindTickets"
        :loading="ticketOptionLoading"
        style="width: 340px"
        @focus="searchBindTickets(bindForm.ticketNos?.[0] || '')"
      >
        <el-option
          v-for="item in ticketOptions"
          :key="item.ticketId"
          :label="formatTicketOption(item)"
          :value="item.ticketNo"
        />
      </el-select>
    </el-form-item>
    <el-form-item :label="$t('ticketMain.issueDrawer.relationType')">
      <el-select v-model="bindForm.relationType" style="width: 160px">
        <el-option v-for="item in relationTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
      </el-select>
    </el-form-item>
    <el-form-item :label="$t('ticketMain.issueDrawer.confirmedLabel')">
      <el-switch v-model="bindForm.confirmed" />
    </el-form-item>
    <el-form-item :label="$t('ticketMain.issueDrawer.remarkLabel')">
      <el-input v-model="bindForm.remark" :placeholder="$t('ticketMain.issueDrawer.optional')" style="width: 260px" />
    </el-form-item>
    <el-form-item>
      <el-button type="primary" :loading="binding" @click="handleSubmit">{{ $t('ticketMain.issueDrawer.bindToCurrent') }}</el-button>
    </el-form-item>
  </el-form>
</template>

<script setup name="TicketIssueBindForm">
import { getCurrentInstance, reactive, ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { batchBindTicketIssues, searchTicketIssueTicketOptions } from '@/api/ticket/ticket';

const { t } = useI18n();

/**
 * 问题实例绑定已有工单表单（公共组件）。
 * 搜索候选自动排除当前问题实例下已绑定的工单（excludeIssueId），支持多选批量绑定。
 * 提交走批量绑定接口，结果按成功/失败数量反馈；成功后 emit success 事件由宿主刷新数据。
 */

const props = defineProps({
  // 目标问题实例ID（雪花ID以字符串透传，不做 Number() 转换避免精度丢失）
  issueId: {
    type: [String, Number],
    default: '',
  },
  // 可选项目ID，用于限定搜索候选范围
  projectId: {
    type: [String, Number],
    default: undefined,
  },
  // 可选模块ID，用于限定搜索候选范围
  moduleId: {
    type: [String, Number],
    default: undefined,
  },
});

const emit = defineEmits(['success']);
const { proxy } = getCurrentInstance();

const binding = ref(false);
const ticketOptionLoading = ref(false);
const ticketOptions = ref([]);

const bindForm = reactive(createDefaultBindForm());

const relationTypeOptions = [
  { label: t('ticketMain.issueDrawer.relPrimary'), value: 'primary' },
  { label: t('ticketMain.issueDrawer.relSimilar'), value: 'similar' },
  { label: t('ticketMain.issueDrawer.relDuplicate'), value: 'duplicate' },
  { label: t('ticketMain.issueDrawer.relRelated'), value: 'related' },
  { label: t('ticketMain.issueDrawer.relManual'), value: 'manual' },
];

function createDefaultBindForm() {
  return {
    ticketNos: [],
    relationType: 'manual',
    confirmed: true,
    remark: '',
  };
}

/**
 * 拼接候选选项展示文本：工单号 + 标题 + 状态。
 * @param {object} item 搜索候选。
 * @returns {string} 展示文本。
 */
function formatTicketOption(item) {
  return [item.ticketNo, item.title, item.status ? `【${item.status}】` : ''].filter(Boolean).join(' ')
}

/**
 * 远程搜索可绑定工单候选；excludeIssueId 排除当前问题实例下已绑定的工单。
 * @param {string} keyword 工单号或标题关键字。
 * @returns {Promise<Array>} 候选列表。
 */
function searchBindTickets(keyword) {
  const text = String(keyword || '').trim();
  if (!text) {
    ticketOptions.value = [];
    return Promise.resolve([]);
  }
  ticketOptionLoading.value = true;
  return searchTicketIssueTicketOptions({
    keyword: text,
    projectId: props.projectId || undefined,
    moduleId: props.moduleId || undefined,
    limit: 20,
    excludeIssueId: props.issueId || undefined,
  }).then((response) => {
    ticketOptions.value = Array.isArray(response.data) ? response.data : [];
    return ticketOptions.value;
  }).finally(() => {
    ticketOptionLoading.value = false;
  });
}

/**
 * 提交绑定：统一走批量绑定接口，按成功/失败数量反馈。
 * @returns {void}
 */
function handleSubmit() {
  const ticketNos = (Array.isArray(bindForm.ticketNos) ? bindForm.ticketNos : [bindForm.ticketNos])
    .map((item) => String(item || '').trim())
    .filter(Boolean);
  if (!ticketNos.length) {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgSelectValidTicketNo'));
    return;
  }
  if (!props.issueId) {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgIssueMissing'));
    return;
  }
  binding.value = true;
  batchBindTicketIssues({
    issueId: props.issueId,
    ticketNos,
    relationType: bindForm.relationType || 'manual',
    confirmed: bindForm.confirmed !== false,
    allowReassign: false,
    remark: bindForm.remark || '',
  }).then((response) => {
    const result = response?.data || {};
    const failedItems = result.validationErrors || result.conflicts || result.projectConflicts || [];
    if (Number(result.failedCount) > 0 && failedItems.length) {
      proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgBindPartialFailed', {
        success: result.successCount ?? 0,
        failed: result.failedCount,
        reason: failedItems[0]?.reason || t('ticketMain.issueDrawer.seeDetailForReason'),
      }));
    } else {
      proxy.$modal.msgSuccess(ticketNos.length > 1 ? t('ticketMain.issueDrawer.msgBoundCount', { n: ticketNos.length }) : t('ticketMain.issueDrawer.msgBound'));
    }
    Object.assign(bindForm, createDefaultBindForm());
    ticketOptions.value = [];
    emit('success');
  }).finally(() => {
    binding.value = false;
  });
}
</script>
