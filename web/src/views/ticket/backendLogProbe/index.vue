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
  // 查询内容自动识别：三段式 trace 标识走 tid 增强链（完整精确→毫秒窗兜底），其余按关键字处理
  const TID_PATTERN = /^[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}$/;
  const form = ref({
    agentCode: '',
    queryText: '',
    ticketNo: '',
    apps: [],
    useAllApps: false,
    maxLines: 200,
    includeLarge: false,
  });

  // 拆分为条目（逗号/空格/换行分隔）
  const queryItems = computed(() =>
    (form.value.queryText || '')
      .split(/[,，\s]+/)
      .map(k => k.trim())
      .filter(Boolean)
  );

  // 自动识别结果：全部条目都是三段式 → tid 模式（取第一个），否则关键字模式
  const detectedMode = computed(() =>
    queryItems.value.length && queryItems.value.every(k => TID_PATTERN.test(k)) ? 'tid' : 'keyword'
  );
  const detectedTid = computed(() => (detectedMode.value === 'tid' ? queryItems.value[0] : ''));
  const detectedKeywords = computed(() => (detectedMode.value === 'keyword' ? queryItems.value : []));

  const queryValid = computed(() => {
    if (!queryItems.value.length) return false;
    if (detectedMode.value === 'tid') return true;
    return queryItems.value.length >= 1 && queryItems.value.length <= 5 &&
      queryItems.value.every(k => k.length <= 128);
  });
  const modeLabel = computed(() =>
    detectedMode.value === 'tid' ? '按 TraceID（已自动识别）' : '按关键字（已自动识别）'
  );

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
        form.value.queryText = tid;
        proxy.$modal.msgSuccess(`已从工单提取 tid: ${tid}`);
      } else {
        proxy.$modal.msgWarning('该工单标题/描述中未找到三段式 tid，可改用关键字检索');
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
    tid: detectedMode.value === 'tid' ? detectedTid.value : undefined,
    keywords: detectedMode.value === 'keyword' ? detectedKeywords.value : undefined,
    apps: form.value.useAllApps ? undefined : form.value.apps,
    all: form.value.useAllApps || undefined,
    maxLines: form.value.maxLines || undefined,
    includeLarge: form.value.includeLarge || undefined,
  });

  const validateForm = () => {
    if (!form.value.agentCode) return '请选择执行探查的 Agent';
    if (!queryItems.value.length) return '请输入 TraceID 或关键字';
    if (!queryValid.value) return '查询内容不合法：tid 需三段式；关键字需 1~5 个、单个不超过 128 字符';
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
            <el-form-item label="识别模式">
              <el-tag :type="detectedMode === 'tid' ? 'success' : 'primary'" size="small">{{ modeLabel }}</el-tag>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="16">
          <el-col :xs="24" :lg="12">
            <el-form-item label="TraceID/关键字">
              <el-input
                v-model="form.queryText"
                placeholder="三段式 TraceID，或日志内容固定串（逗号/空格分隔，最多 5 个）"
                clearable
                type="textarea"
                :rows="2"
              />
              <div class="form-tip">
                三段式（设备标识.span.毫秒）自动按 TraceID 检索（含毫秒窗兜底）；其余按关键字精确匹配（grep -F，非正则）。
                从工单提取的 tid 也会填到这里。
              </div>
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
              <el-checkbox v-model="form.includeLarge">追加扫描近期大文件（2G 级活跃日志与刚轮转分片，分钟级耗时）</el-checkbox>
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
