<script setup name="BackendLogProbe">
  /**
   * 后端日志探查独立页（工单域菜单：不依赖工单，任意 tid / 关键字均可查）。
   *
   * 探查逻辑全部在公共核心 BackendLogProbeCore（与本页、工单详情日志拉取 tab 共用）；
   * 本页在核心之上提供"从工单反查 tid"独立页专属能力（工单号搜索提取标题/描述中的 tid）。
   */
  import { getCurrentInstance, ref } from 'vue';
  import { useI18n } from 'vue-i18n';
  import BackendLogProbeCore from '@/components/ticket/BackendLogProbeCore.vue';
  import { listTicket } from '@/api/ticket/ticket';

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();
  const coreRef = ref(null);

  // ---------- 从工单反查 tid（独立页专属：核心组件提供 queryText 双向联动） ----------
  // 通过核心组件暴露的 form 状态联动：选中工单后直接写入核心的查询输入框
  const ticketLoading = ref(false);
  const ticketOptions = ref([]);
  const ticketNo = ref('');

  const searchTicketOptions = async keyword => {
    if (!keyword || String(keyword).trim().length < 2) return;
    ticketLoading.value = true;
    try {
      const res = await listTicket({ ticketNo: String(keyword).trim(), pageNum: 1, pageSize: 20 });
      ticketOptions.value = (res?.rows || []).map(row => ({
        ticketNo: row.ticketNo,
        label: `${row.ticketNo} ${row.title || ''}`.slice(0, 60),
      }));
    } catch (e) {
      ticketOptions.value = [];
    } finally {
      ticketLoading.value = false;
    }
  };

  const extractTidFromText = text => {
    const match = String(text || '').match(/[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}/);
    return match ? match[0] : '';
  };

  const handleTicketChange = async no => {
    if (!no) return;
    ticketLoading.value = true;
    try {
      // 选项 value 用 ticketNo（TicketQueryModel 无 ticketId 查询字段；工单号唯一可直接精确定位）
      const res = await listTicket({ ticketNo: no, pageNum: 1, pageSize: 1 });
      const row = (res?.rows || [])[0];
      const tid = extractTidFromText(`${row?.title || ''}\n${row?.description || ''}`);
      if (tid) {
        coreRef.value?.setQueryText(tid);
        proxy.$modal.msgSuccess(t('ticketPages.backendLogProbe.extractSuccess', { tid }));
      } else {
        proxy.$modal.msgWarning(t('ticketPages.backendLogProbe.noTidFound'));
      }
    } catch (e) {
      proxy.$modal.msgError(t('ticketPages.backendLogProbe.queryFailed'));
    } finally {
      ticketLoading.value = false;
    }
  };
</script>

<template>
  <div class="app-container backend-log-probe-page">
    <el-card shadow="never" class="mb16">
      <template #header>
        <div class="card-header">
          <span>{{ $t('ticketPages.backendLogProbe.title') }}</span>
          <span class="header-extra">
            <el-select
              v-model="ticketNo"
              filterable
              remote
              reserve-keyword
              :remote-method="searchTicketOptions"
              :loading="ticketLoading"
              :placeholder="$t('ticketPages.backendLogProbe.ticketSelectPlaceholder')"
              clearable
              style="width: 280px"
              @change="handleTicketChange"
            >
              <el-option v-for="item in ticketOptions" :key="item.ticketNo" :label="item.label" :value="item.ticketNo" />
            </el-select>
          </span>
        </div>
      </template>
      <BackendLogProbeCore ref="coreRef" />
    </el-card>
  </div>
</template>

<style scoped>
  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .header-extra {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .mb16 {
    margin-bottom: 16px;
  }
</style>
