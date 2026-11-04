<script setup name="BackendLogProbePanel">
  /**
   * 后端日志探查面板（工单详情-日志拉取页签内）。
   *
   * 功能：按 tid 探测/拉取后端应用容器内日志（走 POST /ticket/backend-log/probe，
   * 服务端下发 Agent 执行）。含应用清单加载、tid 快捷带入（从工单标题/描述提取）、
   * locate 参与图谱展示与 fetch 结果（命中行）展示。
   */
  import { computed, getCurrentInstance, onMounted, ref } from 'vue';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import { getTicketBackendLogConfig, probeTicketBackendLog } from '@/api/ticket/logPull';

  const props = defineProps({
    ticket: {
      type: Object,
      default: null,
    },
  });

  const { proxy } = getCurrentInstance();

  // ---------- 配置（含应用清单，供应用多选） ----------
  const configLoading = ref(false);
  const probeEnabled = ref(true);
  const appOptions = ref([]);
  const grepModeLabel = ref('');

  const loadConfig = async () => {
    configLoading.value = true;
    try {
      const res = await getTicketBackendLogConfig();
      const cfg = res?.data || res || {};
      probeEnabled.value = cfg.enabled !== false;
      appOptions.value = (cfg.apps || []).map(app => ({
        label: app.name ? `${app.name} (${app.appCode})` : app.appCode,
        value: app.appCode,
        defaultCandidate: Boolean(app.defaultCandidate),
      }));
      const modeMap = { auto: '自动（完整 tid → 第一段+毫秒窗兜底）', full: '完整 tid 精确', segment: '第一段（高噪声）' };
      grepModeLabel.value = modeMap[cfg.tidGrepMode] || cfg.tidGrepMode || '';
    } catch (e) {
      proxy.$modal.msgError('加载后端日志探查配置失败');
    } finally {
      configLoading.value = false;
    }
  };

  // ---------- 查询表单 ----------
  // tid 三段式正则：十六进制.数字.13~14位数字
  const TID_PATTERN = /^[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}$/;
  const form = ref({
    agentCode: '',
    tid: '',
    apps: [],
    useAllApps: false,
    maxLines: 200,
    includeLarge: false,
  });

  // 从工单标题/描述快捷提取 tid（三段式）填充输入框
  const guessTidFromTicket = () => {
    const text = `${props.ticket?.title || ''}\n${props.ticket?.description || ''}`;
    const match = text.match(/[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}/);
    if (match) {
      form.value.tid = match[0];
      proxy.$modal.msgSuccess(`已从工单内容提取 tid: ${match[0]}`);
    } else {
      proxy.$modal.msgWarning('工单标题/描述中未找到三段式 tid');
    }
  };

  const tidValid = computed(() => TID_PATTERN.test((form.value.tid || '').trim()));
  const actionPayload = () => ({
    agentCode: (form.value.agentCode || '').trim(),
    tid: (form.value.tid || '').trim(),
    apps: form.value.useAllApps ? undefined : form.value.apps,
    all: form.value.useAllApps || undefined,
    maxLines: form.value.maxLines || undefined,
    includeLarge: form.value.includeLarge || undefined,
  });

  // ---------- locate 探测 ----------
  const locating = ref(false);
  const locateResult = ref(null);

  const handleLocate = async () => {
    if (!form.value.agentCode) return proxy.$modal.msgWarning('请选择执行探查的 Agent');
    if (!tidValid.value) return proxy.$modal.msgWarning('tid 必须是三段式（设备标识.span.毫秒时间戳）');
    locating.value = true;
    locateResult.value = null;
    fetchResult.value = null;
    try {
      const res = await probeTicketBackendLog({ ...actionPayload(), action: 'locate' });
      locateResult.value = res?.data || res || null;
      if (locateResult.value?.success === false) {
        proxy.$modal.msgError(locateResult.value?.message || '探测无结果');
      } else {
        const hits = (locateResult.value?.probedApps || []).filter(a => (a.hitFiles || []).length);
        if (hits.length) proxy.$modal.msgSuccess(`探测完成：${hits.length} 个应用命中`);
        else proxy.$modal.msgWarning('探测完成：所有候选应用均未命中（详见跳过原因）');
      }
    } catch (e) {
      proxy.$modal.msgError(e?.message || '探测失败');
    } finally {
      locating.value = false;
    }
  };

  // ---------- fetch 拉取 ----------
  const fetching = ref(false);
  const fetchResult = ref(null);

  const handleFetch = async () => {
    if (!form.value.agentCode) return proxy.$modal.msgWarning('请选择执行探查的 Agent');
    if (!tidValid.value) return proxy.$modal.msgWarning('tid 必须是三段式（设备标识.span.毫秒时间戳）');
    fetching.value = true;
    fetchResult.value = null;
    try {
      const res = await probeTicketBackendLog({ ...actionPayload(), action: 'fetch' });
      fetchResult.value = res?.data || res || null;
      if (fetchResult.value?.success === false) {
        proxy.$modal.msgError(fetchResult.value?.message || '拉取失败');
      } else if ((fetchResult.value?.pods || []).length) {
        proxy.$modal.msgSuccess(`拉取完成：${fetchResult.value.totalLines || 0} 行`);
      } else {
        proxy.$modal.msgWarning('拉取完成：无命中内容（可尝试 locate 查看哪些应用有该 tid）');
      }
    } catch (e) {
      proxy.$modal.msgError(e?.message || '拉取失败');
    } finally {
      fetching.value = false;
    }
  };

  onMounted(loadConfig);
</script>

<template>
  <div v-loading="configLoading">
    <el-alert
      v-if="!probeEnabled"
      type="warning"
      :closable="false"
      show-icon
      class="mb16"
      title="后端日志探查功能未开启（系统配置 ticket.logPull.backendLog.enabled=false），请联系管理员开启"
    />
    <el-form label-width="110px" class="probe-form">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="执行Agent">
            <AgentSelect
              v-model="form.agentCode"
              value-type="agentCode"
              only-online
              placeholder="选择执行探查的 Agent（需能访问目标端点）"
              clearable
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="TraceID">
            <div class="tid-row">
              <el-input
                v-model="form.tid"
                placeholder="三段式：设备标识.span.毫秒时间戳"
                clearable
                :class="{ 'tid-invalid': form.tid && !tidValid }"
              />
              <el-button link type="primary" @click="guessTidFromTicket">从工单提取</el-button>
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="应用范围">
            <el-select
              v-model="form.apps"
              multiple
              collapse-tags
              collapse-tags-tooltip
              placeholder="缺省探测默认候选应用"
              clearable
              :disabled="form.useAllApps"
              class="w100"
            >
              <el-option
                v-for="opt in appOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="">
            <el-checkbox v-model="form.useAllApps">探测全部注册应用</el-checkbox>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="拉取行数上限">
            <el-input-number v-model="form.maxLines" :min="10" :max="1000" :step="50" />
            <span class="form-tip">fetch 每应用最大行数（上限 1000）</span>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="">
            <el-checkbox v-model="form.includeLarge">追加扫描大文件当天分片（分钟级耗时）</el-checkbox>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item v-if="grepModeLabel" label="匹配策略">
        <el-tag size="small" type="info">{{ grepModeLabel }}</el-tag>
      </el-form-item>
      <el-form-item label="">
        <el-button type="primary" :loading="locating" :disabled="!probeEnabled" @click="handleLocate">
          探测应用（locate）
        </el-button>
        <el-button type="success" :loading="fetching" :disabled="!probeEnabled" @click="handleFetch">
          拉取日志（fetch）
        </el-button>
      </el-form-item>
    </el-form>

    <!-- locate 参与图谱 -->
    <template v-if="locateResult">
      <el-divider content-position="left">探测结果（参与图谱）</el-divider>
      <el-table :data="locateResult.probedApps || []" size="small" class="mb8">
        <el-table-column label="应用" prop="app" width="180">
          <template #default="scope">
            {{ scope.row.name || scope.row.app }}
            <el-tag v-if="(scope.row.hitFiles || []).length" type="success" size="small" class="ml4">命中</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="实例数" prop="pods" width="80" align="center" />
        <el-table-column label="命中文件" min-width="320">
          <template #default="scope">
            <div v-if="(scope.row.hitFiles || []).length" class="hit-files">
              <div v-for="f in scope.row.hitFiles" :key="f" class="hit-file-line">{{ f }}</div>
            </div>
            <span v-else>-</span>
          </template>
        </el-table-column>
      </el-table>
      <el-alert
        v-if="(locateResult.skippedApps || []).length"
        type="warning"
        :closable="false"
        class="mb8"
      >
        <div v-for="s in locateResult.skippedApps" :key="s.app">
          {{ s.app }}: {{ s.reason }}
        </div>
      </el-alert>
    </template>

    <!-- fetch 结果 -->
    <template v-if="fetchResult">
      <el-divider content-position="left">拉取结果</el-divider>
      <el-descriptions :column="4" size="small" border class="mb8">
        <el-descriptions-item label="总行数">{{ fetchResult.totalLines || 0 }}</el-descriptions-item>
        <el-descriptions-item label="总字节">{{ fetchResult.totalBytes || 0 }}</el-descriptions-item>
        <el-descriptions-item label="已截断">{{ fetchResult.truncated ? '是' : '否' }}</el-descriptions-item>
        <el-descriptions-item label="耗时">{{ fetchResult.elapsedMs }} ms</el-descriptions-item>
      </el-descriptions>
      <el-table :data="fetchResult.pods || []" size="small" class="mb8">
        <el-table-column label="应用" prop="app" width="160" />
        <el-table-column label="命中行数" prop="lines" width="90" align="center" />
        <el-table-column label="字节数" prop="bytes" width="110" align="center" />
        <el-table-column label="证据文件" prop="contentFile" min-width="280" show-overflow-tooltip />
        <el-table-column label="结束原因" width="110" align="center">
          <template #default="scope">
            <el-tag v-if="scope.row.endReason === 'cmd_end'" type="success" size="small">正常完成</el-tag>
            <el-tag v-else-if="scope.row.endReason === 'idle'" type="warning" size="small">空闲超时</el-tag>
            <el-tag v-else-if="scope.row.endReason === 'hard_timeout'" type="danger" size="small">硬超时</el-tag>
            <el-tag v-else-if="scope.row.endReason === 'closed'" type="info" size="small">连接关闭</el-tag>
            <span v-else-if="scope.row.endReason">{{ scope.row.endReason }}</span>
            <span v-else>-</span>
          </template>
        </el-table-column>
      </el-table>
      <el-alert
        v-if="(fetchResult.skippedApps || []).length"
        type="warning"
        :closable="false"
      >
        <div v-for="s in fetchResult.skippedApps" :key="s.app">
          {{ s.app }}: {{ s.reason }}
        </div>
      </el-alert>
    </template>
  </div>
</template>

<style scoped>
  .tid-row {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
  }
  .tid-row .el-input {
    flex: 1;
  }
  .tid-invalid :deep(.el-input__wrapper) {
    box-shadow: 0 0 0 1px var(--el-color-danger) inset;
  }
  .form-tip {
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }
  .hit-files {
    max-height: 160px;
    overflow: auto;
  }
  .hit-file-line {
    font-family: monospace;
    font-size: 12px;
    line-height: 1.6;
    word-break: break-all;
  }
  .w100 {
    width: 100%;
  }
  .ml4 {
    margin-left: 4px;
  }
</style>
