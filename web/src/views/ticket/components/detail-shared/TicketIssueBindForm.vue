<template>
  <el-form :inline="true" :model="bindForm" label-width="90px">
    <el-form-item label="工单号">
      <el-select
        v-model="bindForm.ticketNos"
        multiple
        filterable
        remote
        reserve-keyword
        clearable
        collapse-tags
        collapse-tags-tooltip
        placeholder="输入工单号或标题搜索（可多选）"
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
    <el-form-item label="归因类型">
      <el-select v-model="bindForm.relationType" style="width: 160px">
        <el-option v-for="item in relationTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
      </el-select>
    </el-form-item>
    <el-form-item label="已确认">
      <el-switch v-model="bindForm.confirmed" />
    </el-form-item>
    <el-form-item label="备注">
      <el-input v-model="bindForm.remark" placeholder="可选" style="width: 260px" />
    </el-form-item>
    <el-form-item>
      <el-button type="primary" :loading="binding" @click="handleSubmit">绑定到当前问题</el-button>
    </el-form-item>
  </el-form>
</template>

<script setup name="TicketIssueBindForm">
import { getCurrentInstance, reactive, ref } from 'vue';
import { batchBindTicketIssues, searchTicketIssueTicketOptions } from '@/api/ticket/ticket';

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
  { label: '主归因', value: 'primary' },
  { label: '相似确认', value: 'similar' },
  { label: '重复工单', value: 'duplicate' },
  { label: '相关工单', value: 'related' },
  { label: '手工归因', value: 'manual' },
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
    proxy.$modal.msgWarning('请选择有效工单号');
    return;
  }
  if (!props.issueId) {
    proxy.$modal.msgWarning('当前问题实例不存在');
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
      proxy.$modal.msgWarning(`绑定完成：成功 ${result.successCount ?? 0} 张，失败 ${result.failedCount} 张（${failedItems[0]?.reason || '原因见明细'}）`);
    } else {
      proxy.$modal.msgSuccess(ticketNos.length > 1 ? `已绑定 ${ticketNos.length} 张工单` : '工单绑定成功');
    }
    Object.assign(bindForm, createDefaultBindForm());
    ticketOptions.value = [];
    emit('success');
  }).finally(() => {
    binding.value = false;
  });
}
</script>
