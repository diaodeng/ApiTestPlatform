<template>
  <el-dialog
    :title="$t('ticketMain.columnConfig.title')"
    :model-value="modelValue"
    width="620px"
    append-to-body
    @update:model-value="(value) => emit('update:modelValue', value)"
    @open="handleOpen"
  >
    <el-alert
      type="info"
      :closable="false"
      show-icon
      :title="$t('ticketMain.columnConfig.tip')"
      class="mb12"
    />
    <div ref="listRef" class="column-config-list">
      <div
        v-for="(item, index) in editingOrder"
        :key="item.key"
        class="column-config-row"
        :class="{ 'is-hidden': !editingVisible.includes(item.key) }"
      >
        <span class="drag-handle" :title="$t('ticketMain.columnConfig.dragTip')">
          <el-icon><Rank /></el-icon>
        </span>
        <span class="order-number">
          <el-input-number
            :model-value="index + 1"
            :min="1"
            :max="editingOrder.length"
            :controls="false"
            size="small"
            class="order-input"
            @change="(value) => handleOrderInputChange(item.key, value)"
          />
        </span>
        <el-checkbox
          :model-value="editingVisible.includes(item.key)"
          :disabled="item.required"
          @change="(checked) => handleVisibleChange(item.key, checked)"
        >
          {{ item.label }}
        </el-checkbox>
      </div>
    </div>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button @click="handleReset">{{ $t('ticketMain.columnConfig.resetDefault') }}</el-button>
      <el-button type="primary" @click="handleSave">{{ $t('ticketMain.common.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="TicketColumnConfigDialog">
  import { ref, nextTick, onBeforeUnmount, watch, getCurrentInstance } from 'vue';
  import Sortable from 'sortablejs';
  import { Rank } from '@element-plus/icons-vue';
  import { useI18n } from 'vue-i18n';
  import {
    ticketColumnOptions,
    visibleTicketColumnKeys,
    ticketColumnOrder,
    saveTicketColumnConfig,
    resetTicketColumnConfig,
  } from '../hooks/useTicketColumnsState';

  const { t } = useI18n();
  const { proxy } = getCurrentInstance();

  const props = defineProps({
    modelValue: { type: Boolean, default: false }
  });
  const emit = defineEmits(['update:modelValue']);

  // 弹窗内编辑副本：保存前不影响外部状态，取消可直接丢弃
  const editingVisible = ref([]);
  const editingOrder = ref([]);
  const listRef = ref(null);
  let sortableInstance = null;

  /** 打开弹窗时从共享状态拷贝编辑副本，并初始化拖拽 */
  function handleOpen() {
    snapshotFromShared();
    nextTick(() => initSortable());
  }

  function snapshotFromShared() {
    editingVisible.value = [...visibleTicketColumnKeys.value];
    // 编辑副本按全列顺序展示，元素为列选项对象 { key, label, required }（模板直接渲染 label）；
    // 对共享顺序里缺失的键（异常场景）按选项定义顺序补齐
    const optionMap = new Map(ticketColumnOptions.map((item) => [item.key, item]));
    const known = new Set(ticketColumnOrder.value);
    editingOrder.value = [
      ...ticketColumnOrder.value,
      ...ticketColumnOptions.map((item) => item.key).filter((key) => !known.has(key)),
    ].map((key) => optionMap.get(key) || { key, label: key });
  }

  function initSortable() {
    if (sortableInstance) {
      sortableInstance.destroy();
      sortableInstance = null;
    }
    if (!listRef.value) {
      return;
    }
    sortableInstance = new Sortable(listRef.value, {
      animation: 150,
      handle: '.drag-handle',
      sort: true,
      onEnd(evt) {
        if (evt.oldIndex === evt.newIndex) {
          return;
        }
        const moved = editingOrder.value.splice(evt.oldIndex, 1);
        editingOrder.value.splice(evt.newIndex, 0, moved[0]);
      },
    });
  }

  onBeforeUnmount(() => {
    if (sortableInstance) {
      sortableInstance.destroy();
      sortableInstance = null;
    }
  });

  // 弹窗关闭时清理拖拽实例，避免残留 DOM 引用
  watch(() => props.modelValue, (open) => {
    if (!open && sortableInstance) {
      sortableInstance.destroy();
      sortableInstance = null;
    }
  });

  /**
   * 编号输入调整顺序：把目标列移动到指定序号位置（1 起始）。
   * 其余列依次后移，越界时收敛到首/尾；非法输入忽略，序号显示自动回正确值。
   */
  function handleOrderInputChange(key, value) {
    const target = Number(value);
    if (!Number.isFinite(target)) {
      return;
    }
    const currentIndex = editingOrder.value.findIndex((item) => item.key === key);
    if (currentIndex < 0) {
      return;
    }
    let targetIndex = Math.round(target) - 1;
    targetIndex = Math.max(0, Math.min(editingOrder.value.length - 1, targetIndex));
    if (targetIndex === currentIndex) {
      return;
    }
    const moved = editingOrder.value.splice(currentIndex, 1);
    editingOrder.value.splice(targetIndex, 0, moved[0]);
  }

  /**
   * 勾选/取消勾选列显示。
   * 取消勾选只改显示状态，顺序副本中保留该列，重新勾选时回到原位置。
   */
  function handleVisibleChange(key, checked) {
    if (checked) {
      if (!editingVisible.value.includes(key)) {
        editingVisible.value.push(key);
      }
    } else {
      editingVisible.value = editingVisible.value.filter((item) => item !== key);
    }
  }

  /** 恢复默认：重置共享状态后重新拷贝到编辑副本 */
  function handleReset() {
    resetTicketColumnConfig();
    snapshotFromShared();
  }

  async function handleSave() {
    // 把编辑副本写回共享状态后再走统一的保存链路（含归一化与持久化）
    visibleTicketColumnKeys.value = [...editingVisible.value];
    ticketColumnOrder.value = editingOrder.value.map((item) => item.key);
    try {
      await saveTicketColumnConfig();
    } catch (error) {
      // 保存失败时恢复副本为共享状态，避免弹窗内编辑与实际持久化状态脱节；
      // 错误提示由请求拦截器统一弹出，这里不再重复抛出
      snapshotFromShared();
      return;
    }
    proxy.$modal.msgSuccess(t('ticketMain.index.msgSaveSuccess'));
    emit('update:modelValue', false);
  }
</script>

<style scoped>
  .column-config-list {
    max-height: 420px;
    overflow-y: auto;
    border: 1px solid var(--el-border-color-lighter);
    border-radius: 4px;
  }

  .column-config-row {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 4px 12px;
    border-bottom: 1px solid var(--el-border-color-lighter);
    background-color: var(--el-bg-color);
  }

  .column-config-row:last-child {
    border-bottom: none;
  }

  .column-config-row.is-hidden .el-checkbox {
    opacity: 0.55;
  }

  .drag-handle {
    cursor: grab;
    color: var(--el-text-color-secondary);
    display: inline-flex;
    align-items: center;
  }

  .drag-handle:active {
    cursor: grabbing;
  }

  .order-number {
    flex-shrink: 0;
  }

  .order-input {
    width: 56px;
  }
</style>
