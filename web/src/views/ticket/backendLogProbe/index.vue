<script setup name="BackendLogProbe">
  /**
   * 后端日志探查独立页（工单域菜单：不依赖工单，任意 tid / 关键字均可查）。
   *
   * 查询条件：
   * - tid 模式：三段式 trace 标识（可从工单号反查标题/描述中的 tid）；
   * - 关键字模式：任意日志内容固定串（最多 5 个，OR 合并），适合无 tid 场景。
   * 应用范围可选/全量；locate 秒级出参与图谱，fetch 拉回命中行。
   */
  import { computed, getCurrentInstance, onMounted, ref } from 'vue';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import { getTicketBackendLogConfig, probeTicketBackendLog } from '@/api/ticket/logPull';
  import { listTicket } from '@/api/ticket/ticket';

  const { proxy } = getCurrentInstance();

  // ---------- 配置与应用清单 ----------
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
  const TID_PATTERN = /^[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}$/;
  const queryMode = ref('tid'); // tid | keyword
  const form = ref({
    agentCode: '',
    tid: '',
    keywordsText: '',
    ticketNo: '',
    apps: [],
    useAllApps: false,
    maxLines: 200,
    includeLarge: false,
  });

  // 关键字文本 → 数组（逗号/空格/换行分隔）
  const keywordList = computed(() =>
    (form.value.keywordsText || '')
      .split(/[,，\s]+/)
      .map(k => k.trim())
      .filter(Boolean)
  );

  const tidValid = computed(() => TID_PATTERN.test((form.value.tid || '').trim()));
  const keywordCountValid = computed(() => queryMode.value !== 'keyword' || (keywordList.value.length >= 1 && keywordList.value.length <= 5));

  // ---------- 从工单反查 tid ----------
  const ticketLoading = ref(false);
  const ticketTidLoading = ref(false);
  const ticketOptions = ref([]);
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

  const handleTicketChange = async ticketNo => {
    if (!ticketNo) return;
    ticketTidLoading.value = true;
    try {
      // 选项 value 用 ticketNo（TicketQueryModel 无 ticketId 查询字段；工单号唯一可直接精确定位）
      const res = await listTicket({ ticketNo, pageNum: 1, pageSize: 1 });
      const row = (res?.rows || [])[0];
      const tid = extractTidFromText(`${row?.title || ''}\n${row?.description || ''}`);
      if (tid) {
        queryMode.value = 'tid';
        form.value.tid = tid;
        proxy.$modal.msgSuccess(`已从工单提取 tid: ${tid}`);
      } else {
        proxy.$modal.msgWarning('该工单标题/描述中未找到三段式 tid，可改用关键字模式');
      }
    } catch (e) {
      proxy.$modal.msgError('查询工单详情失败');
    } finally {
      ticketTidLoading.value = false;
    }
  };

  // ---------- 探查请求 ----------
  const buildPayload = action => ({
    agentCode: (form.value.agentCode || '').trim(),
    action,
    tid: queryMode.value === 'tid' ? (form.value.tid || '').trim() : undefined,
    keywords: queryMode.value === 'keyword' ? keywordList.value : undefined,
    apps: form.value.useAllApps ? undefined : form.value.apps,
    all: form.value.useAllApps || undefined,
    maxLines: form.value.maxLines || undefined,
    includeLarge: form.value.includeLarge || undefined,
  });

  const validateForm = () => {
    if (!form.value.agentCode) return '请选择执行探查的 Agent';
    if (queryMode.value === 'tid' && !tidValid.value) return 'tid 必须是三段式（设备标识.span.毫秒时间戳）';
    if (queryMode.value === 'keyword' && !keywordCountValid.value) return '关键字需 1~5 个（逗号/空格分隔）';
    return '';
  };

  const locating = ref(false);
  const locateResult = ref(null);
  const fetching = ref(false);
  const fetchResult = ref(null);

  const handleLocate = async () => {
    const err = validateForm();
    if (err) return proxy.$modal.msgWarning(err);
    locating.value = true;
    locateResult.value = null;
    fetchResult.value = null;
    try {
      const res = await probeTicketBackendLog(buildPayload('locate'));
      locateResult.value = res?.data || res || null;
      const hits = (locateResult.value?.probedApps || []).filter(a => (a.hitFiles || []).length);
      if (hits.length) proxy.$modal.msgSuccess(`探测完成：${hits.length} 个应用命中`);
      else proxy.$modal.msgWarning('探测完成：所有候选应用均未命中（详见跳过原因）');
    } catch (e) {
      proxy.$modal.msgError(e?.message || '探测失败');
    } finally {
      locating.value = false;
    }
  };

  const handleFetch = async () => {
    const err = validateForm();
    if (err) return proxy.$modal.msgWarning(err);
    fetching.value = true;
    fetchResult.value = null;
    try {
      const res = await probeTicketBackendLog(buildPayload('fetch'));
      fetchResult.value = res?.data || res || null;
      if ((fetchResult.value?.pods || []).length) {
        proxy.$modal.msgSuccess(`拉取完成：${fetchResult.value.totalLines || 0} 行`);
      } else {
        proxy.$modal.msgWarning('拉取完成：无命中内容');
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
  <div class="app-container backend-log-probe-page" v-loading="configLoading">
    <el-alert
      v-if="!probeEnabled"
      type="warning"
      :closable="false"
      show-icon
      class="mb16"
      title="后端日志探查功能未开启（系统配置 ticket.logPull.backendLog.enabled=false），请联系管理员开启"
    />

    <el-card shadow="never" class="mb16">
      <template #header>
        <div class="card-header">
          <span>后端应用日志检索</span>
          <el-tag v-if="grepModeLabel" size="small" type="info">tid 匹配：{{ grepModeLabel }}</el-tag>
        </div>
      </template>

      <el-form label-width="110px">
        <el-row :gutter="16">
          <el-col :xs="24" :lg="12">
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
          <el-col :xs="24" :lg="12">
            <el-form-item label="查询模式">
              <el-radio-group v-model="queryMode">
                <el-radio-button value="tid">按 TraceID</el-radio-button>
                <el-radio-button value="keyword">按关键字</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <template v-if="queryMode === 'tid'">
          <el-row :gutter="16">
            <el-col :xs="24" :lg="12">
              <el-form-item label="TraceID">
                <el-input
                  v-model="form.tid"
                  placeholder="三段式：设备标识.span.毫秒时间戳"
                  clearable
                  :class="{ 'tid-invalid': form.tid && !tidValid }"
                />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :lg="12">
              <el-form-item label="从工单提取">
                <el-select
                  v-model="form.ticketNo"
                  filterable
                  remote
                  reserve-keyword
                  :remote-method="searchTicketOptions"
                  :loading="ticketLoading"
                  placeholder="输入工单号搜索，选中后自动提取 tid"
                  clearable
                  style="width: 100%"
                  @change="handleTicketChange"
                >
                  <el-option v-for="item in ticketOptions" :key="item.ticketNo" :label="item.label" :value="item.ticketNo" />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
        </template>

        <el-form-item v-else label="关键字">
          <el-input
            v-model="form.keywordsText"
            placeholder="任意日志内容固定串，逗号/空格分隔（最多 5 个，OR 合并），如：OutOfMemoryError, 连接超时"
            type="textarea"
            :rows="2"
          />
          <div class="form-tip">
            已填 {{ keywordList.length }} / 5 个；关键字按原文精确匹配（grep -F，非正则），适合无 tid 的报错关键字检索
          </div>
        </el-form-item>

        <el-row :gutter="16">
          <el-col :xs="24" :lg="12">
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
                <el-option v-for="opt in appOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-form-item label="">
              <el-checkbox v-model="form.useAllApps">探测全部注册应用</el-checkbox>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :xs="24" :lg="12">
            <el-form-item label="拉取行数上限">
              <el-input-number v-model="form.maxLines" :min="10" :max="1000" :step="50" />
              <span class="form-tip">fetch 每应用最大行数（上限 1000）</span>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-form-item label="">
              <el-checkbox v-model="form.includeLarge">追加扫描大文件当天分片（分钟级耗时）</el-checkbox>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item>
          <el-button type="primary" :loading="locating" :disabled="!probeEnabled" @click="handleLocate">
            探测应用（locate）
          </el-button>
          <el-button type="success" :loading="fetching" :disabled="!probeEnabled" @click="handleFetch">
            拉取日志（fetch）
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- locate 参与图谱 -->
    <el-card v-if="locateResult" shadow="never" class="mb16">
      <template #header><span>探测结果（参与图谱）</span></template>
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
      <el-alert v-if="(locateResult.skippedApps || []).length" type="warning" :closable="false" class="mb8">
        <div v-for="s in locateResult.skippedApps" :key="s.app">{{ s.app }}: {{ s.reason }}</div>
      </el-alert>
    </el-card>

    <!-- fetch 结果 -->
    <el-card v-if="fetchResult" shadow="never">
      <template #header><span>拉取结果</span></template>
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
      </el-table>
      <el-alert v-if="(fetchResult.skippedApps || []).length" type="warning" :closable="false">
        <div v-for="s in fetchResult.skippedApps" :key="s.app">{{ s.app }}: {{ s.reason }}</div>
      </el-alert>
    </el-card>
  </div>
</template>

<style scoped>
  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .tid-invalid :deep(.el-input__wrapper) {
    box-shadow: 0 0 0 1px var(--el-color-danger) inset;
  }
  .form-tip {
    width: 100%;
    color: var(--el-text-color-secondary);
    font-size: 12px;
    line-height: 1.6;
  }
  .hit-files {
    max-height: 200px;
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
  .mb8 {
    margin-bottom: 8px;
  }
  .mb16 {
    margin-bottom: 16px;
  }
</style>
