<script setup name="BackendLogProbeCore">
  /**
   * 后端日志探查公共核心组件（独立页 + 工单详情 tab 共用）。
   *
   * 功能：按 tid/关键字检索后端应用容器内日志（POST /ticket/backend-log/probe）。
   * - 查询内容单输入框自动识别（三段式走 tid 增强链，其余按关键字）；
   * - 应用范围多选/全部注册应用；
   * - 可选文件圈定：action=list-files 拉取各应用日志文件清单（同应用同名跨实例
   *   去重合并），用户勾选后 locate/fetch 只扫所选文件；
   * - 探测结果行级"拉取"按钮：把该应用命中文件填入文件圈定并直接触发 fetch；
   * - 结果区 el-tabs 分页签：探测结果（参与图谱）/ 拉取结果，跳过原因收进页签内折叠。
   *
   * 差异点由插槽/props 控制：
   * - compact 模式（工单 tab 内）：高级项收进折叠，表单收紧；
   * - page 模式（独立页）：高级项平铺 + 从工单提取 tid（ticketSlot 插槽）。
   */
  import { computed, getCurrentInstance, onMounted, ref } from 'vue';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import LogViewerComponent from '@/components/hrm/common/logVewComponent.vue';
  import { getTicketBackendLogConfig, getTicketBackendLogContent, probeTicketBackendLog } from '@/api/ticket/logPull';

  const props = defineProps({
    /** 展示密度：page=独立页平铺；compact=工单 tab 收紧（高级项折叠） */
    compact: {
      type: Boolean,
      default: false,
    },
    /** 工单对象（compact 模式下用于从标题/描述提取 tid） */
    ticket: {
      type: Object,
      default: null,
    },
  });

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
  // 三段式 tid 正则（十六进制.数字.13~14位数字）
  const TID_PATTERN = /^[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}$/;
  const form = ref({
    agentCode: '',
    queryText: '',
    apps: [],
    useAllApps: false,
    maxLines: 200,
    contextLines: 0, // fetch 命中行前后上下文行数（0=不带上下文）
    includeLarge: false,
    files: [], // 圈定的文件名（按应用分组选择后摊平为裸文件名数组）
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

  // ---------- 文件圈定 ----------
  const fileDialogOpen = ref(false);
  const fileListLoading = ref(false);
  const fileListApps = ref([]); // [{app, name, files: [{name, sizeBytes, large}]}]
  const fileListSkipped = ref([]);
  const selectedFileMap = ref({}); // {appCode: Set(文件名)}

  /** 打开文件选择弹窗并拉取清单 */
  const openFileDialog = async () => {
    if (!form.value.agentCode) {
      proxy.$modal.msgWarning('请先选择执行探查的 Agent');
      return;
    }
    fileDialogOpen.value = true;
    fileListLoading.value = true;
    fileListApps.value = [];
    fileListSkipped.value = [];
    try {
      const res = await probeTicketBackendLog({
        agentCode: (form.value.agentCode || '').trim(),
        action: 'list-files',
        apps: form.value.useAllApps ? undefined : form.value.apps,
        all: form.value.useAllApps || undefined,
      });
      const data = res?.data || res || {};
      fileListApps.value = data.apps || [];
      fileListSkipped.value = data.skippedApps || [];
      // 初始化各应用勾选集合（保留已选项）
      const next = {};
      fileListApps.value.forEach(a => {
        next[a.app] = new Set(selectedFileMap.value[a.app] || []);
      });
      selectedFileMap.value = next;
    } catch (e) {
      proxy.$modal.msgError(e?.message || '获取文件清单失败');
    } finally {
      fileListLoading.value = false;
    }
  };

  /** 格式化文件大小展示 */
  const formatSize = size => {
    if (!size && size !== 0) return '-';
    if (size >= 1024 * 1024 * 1024) return `${(size / 1024 / 1024 / 1024).toFixed(1)}G`;
    if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)}M`;
    if (size >= 1024) return `${(size / 1024).toFixed(0)}K`;
    return `${size}B`;
  };

  /** 已选文件总数 */
  const selectedFileCount = computed(() =>
    Object.values(selectedFileMap.value).reduce((sum, set) => sum + (set ? set.size : 0), 0)
  );

  /** 确认选择：把各应用勾选的文件名摊平（同名跨应用会分别下发，执行器按应用目录各自匹配） */
  const confirmFileSelection = () => {
    form.value.files = Object.entries(selectedFileMap.value).flatMap(([, set]) => Array.from(set || []));
    fileDialogOpen.value = false;
  };

  /** 清空文件圈定，恢复默认全量小文件集合 */
  const clearFileSelection = () => {
    form.value.files = [];
    selectedFileMap.value = {};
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
    // 上下文行数：0=不下发（Agent 用 caps 默认，当前默认也是 0）
    contextLines: form.value.contextLines || undefined,
    includeLarge: form.value.includeLarge || undefined,
    files: form.value.files.length ? form.value.files : undefined,
    // fetch 产物登记为 Agent 受控资源，结果行回传 resourceId 供"查看"取回正文
    registerContent: action === 'fetch' || undefined,
  });

  const validateForm = () => {
    if (!form.value.agentCode) return '请选择执行探查的 Agent';
    if (!queryItems.value.length) return '请输入 TraceID 或关键字';
    if (!queryValid.value) return '查询内容不合法：tid 需三段式；关键字需 1~5 个、单个不超过 128 字符';
    return '';
  };

  // ---------- 结果区（页签互斥展示：新动作清空旧结果） ----------
  const activeResultTab = ref('locate');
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
    activeResultTab.value = 'locate';
    try {
      const res = await probeTicketBackendLog(buildPayload('locate'));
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

  const handleFetch = async () => {
    const err = validateForm();
    if (err) return proxy.$modal.msgWarning(err);
    fetching.value = true;
    fetchResult.value = null;
    locateResult.value = null;
    activeResultTab.value = 'fetch';
    try {
      const res = await probeTicketBackendLog(buildPayload('fetch'));
      fetchResult.value = res?.data || res || null;
      if (fetchResult.value?.success === false) {
        proxy.$modal.msgError(fetchResult.value?.message || '拉取失败');
      } else if ((fetchResult.value?.pods || []).length) {
        proxy.$modal.msgSuccess(`拉取完成：${fetchResult.value.totalLines || 0} 行`);
      } else {
        proxy.$modal.msgWarning('拉取完成：无命中内容（可先探测应用查看哪些应用有该内容）');
      }
    } catch (e) {
      proxy.$modal.msgError(e?.message || '拉取失败');
    } finally {
      fetching.value = false;
    }
  };

  // ---------- 探测结果行级"拉取"：把该应用命中文件填入圈定并触发 fetch ----------
  /**
   * hitFiles 是全路径（Pod 内绝对路径），fetch 的 files 参数只收裸文件名
   * （执行器按 -name 匹配，天然覆盖持有该文件的全部实例）——这里取 basename。
   * 超 20 个执行器白名单会拒，超出部分截断并提示。
   */
  const handleFetchFromLocate = row => {
    const names = (row?.hitFiles || [])
      .map(f => String(f || '').split('/').pop())
      .filter(Boolean);
    if (!names.length) return;
    const MAX_FILES = 20;
    const unique = [...new Set(names)];
    if (unique.length > MAX_FILES) {
      proxy.$modal.msgWarning(`命中文件 ${unique.length} 个超出单次圈定上限 ${MAX_FILES} 个，已截断（可改用文件圈定弹窗选择）`);
    }
    const picked = unique.slice(0, MAX_FILES);
    // 命中文件若是大文件分片，自动带 includeLarge（否则文件集合不含大分片会静默漏扫）
    const needLarge = picked.some(n => !/\.log$/i.test(n));
    form.value.files = picked;
    selectedFileMap.value = { [row.app]: new Set(picked) };
    if (needLarge && !form.value.includeLarge) {
      form.value.includeLarge = true;
      proxy.$modal.msgInfo('命中含轮转分片，已自动勾选"追加扫描近期大文件"');
    }
    proxy.$modal.msgSuccess(`已圈定 ${row.name || row.app} 的 ${picked.length} 个文件，开始拉取`);
    handleFetch();
  };

  // ---------- compact 模式：从工单标题/描述提取 tid ----------
  const guessTidFromTicket = () => {
    const text = `${props.ticket?.title || ''}\n${props.ticket?.description || ''}`;
    const match = text.match(/[0-9a-fA-F]{8,32}\.\d{1,5}\.\d{13,14}/);
    if (match) {
      form.value.queryText = match[0];
      proxy.$modal.msgSuccess(`已从工单内容提取 tid: ${match[0]}`);
    } else {
      proxy.$modal.msgWarning('工单标题/描述中未找到三段式 tid');
    }
  };

  // ---------- 产物正文查看（fetch 结果行的"查看"） ----------
  const contentViewOpen = ref(false);
  const contentViewLoading = ref(false);
  const contentViewData = ref(null); // { fileName, size, content }

  const handleViewContent = async row => {
    if (!row?.resourceId || !row?.sha256) return;
    contentViewOpen.value = true;
    contentViewLoading.value = true;
    contentViewData.value = null;
    try {
      const res = await getTicketBackendLogContent({
        agentCode: (form.value.agentCode || '').trim(),
        resourceId: row.resourceId,
        sha256: row.sha256,
      });
      const data = res?.data || res || {};
      if (data.success === false) {
        proxy.$modal.msgError(data.message || '产物正文读取失败');
        contentViewOpen.value = false;
        return;
      }
      contentViewData.value = data;
    } catch (e) {
      proxy.$modal.msgError(e?.message || '产物正文读取失败');
      contentViewOpen.value = false;
    } finally {
      contentViewLoading.value = false;
    }
  };

  // 结束原因中文标签
  const endReasonLabel = reason => {
    const map = { cmd_end: '正常完成', idle: '空闲超时', hard_timeout: '硬超时', closed: '连接关闭' };
    return map[reason] || reason || '-';
  };
  const endReasonTagType = reason => {
    const map = { cmd_end: 'success', idle: 'warning', hard_timeout: 'danger', closed: 'info' };
    return map[reason] || 'info';
  };

  defineExpose({
    loadConfig,
    /** 独立页"从工单提取 tid"联动：写入查询输入框 */
    setQueryText: text => {
      form.value.queryText = String(text || '');
    },
    /** 独立页头部工具区需要感知当前识别模式（tid 命中提示） */
    detectedMode,
  });

  onMounted(loadConfig);
</script>

<template>
  <div v-loading="configLoading">
    <el-alert
      v-if="!probeEnabled"
      type="warning"
      :closable="false"
      show-icon
      class="mb8"
      title="后端日志探查功能未开启（系统配置 ticket.logPull.backendLog.enabled=false），请联系管理员开启"
    />
    <el-form :label-width="compact ? '96px' : '110px'" size="default">
      <el-row :gutter="16">
        <el-col :xs="24" :lg="compact ? 12 : 12">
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
          <el-form-item label="查询内容">
            <div class="query-row">
              <el-input
                v-model="form.queryText"
                placeholder="三段式 TraceID 或关键字（逗号/空格分隔，最多 5 个）"
                clearable
                :class="{ 'query-invalid': form.queryText && !queryValid }"
              />
              <el-button v-if="compact && ticket" link type="primary" @click="guessTidFromTicket">
                从工单提取
              </el-button>
            </div>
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
          <el-form-item label="文件圈定">
            <div class="file-select-row">
              <el-button :disabled="!probeEnabled" @click="openFileDialog">
                选择文件
                <el-badge v-if="selectedFileCount" :value="selectedFileCount" class="ml4" />
              </el-button>
              <el-button v-if="selectedFileCount" link type="danger" @click="clearFileSelection">清空</el-button>
              <span v-if="selectedFileCount" class="form-tip">已圈 {{ selectedFileCount }} 个文件，仅扫描所选</span>
              <span v-else class="form-tip">不选则扫描各实例活跃目录下的默认小文件集合</span>
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row v-if="!compact" :gutter="16">
        <el-col :xs="24" :lg="12">
          <el-form-item label="识别模式">
            <el-tag :type="detectedMode === 'tid' ? 'success' : 'primary'" size="small">{{ modeLabel }}</el-tag>
          </el-form-item>
        </el-col>
      </el-row>
      <!-- 高级项：独立页平铺；工单 tab 折叠 -->
      <template v-if="!compact">
        <el-row :gutter="16">
          <el-col :xs="24" :lg="8">
            <el-form-item label="拉取行数上限">
              <el-input-number v-model="form.maxLines" :min="10" :max="1000" :step="50" />
              <span class="form-tip">fetch 每应用最大行数（上限 1000）</span>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="8">
            <el-form-item label="上下文行数">
              <el-input-number v-model="form.contextLines" :min="0" :max="50" :step="5" />
              <span class="form-tip">命中行前后各取 N 行（0=不带）</span>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="8">
            <el-form-item label="">
              <el-checkbox v-model="form.useAllApps">探测全部注册应用</el-checkbox>
              <el-checkbox v-model="form.includeLarge">追加扫描近期大文件（分钟级耗时）</el-checkbox>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item v-if="grepModeLabel" label="匹配策略">
          <el-tag size="small" type="info">{{ grepModeLabel }}</el-tag>
        </el-form-item>
      </template>
      <el-collapse v-else class="adv-collapse">
        <el-collapse-item name="adv">
          <template #title><span class="adv-title">高级选项（行数上限 / 大文件 / 全部应用）</span></template>
          <el-row :gutter="16">
            <el-col :xs="24" :lg="12">
              <el-form-item label="拉取行数上限">
                <el-input-number v-model="form.maxLines" :min="10" :max="1000" :step="50" />
              </el-form-item>
            </el-col>
            <el-col :xs="24" :lg="12">
              <el-form-item label="上下文行数">
                <el-input-number v-model="form.contextLines" :min="0" :max="50" :step="5" />
                <span class="form-tip">命中行前后各取 N 行（0=不带）</span>
              </el-form-item>
            </el-col>
            <el-col :xs="24" :lg="24">
              <el-form-item label="">
                <el-checkbox v-model="form.useAllApps">探测全部注册应用</el-checkbox>
                <el-checkbox v-model="form.includeLarge">追加扫描近期大文件</el-checkbox>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item v-if="grepModeLabel" label="匹配策略">
            <el-tag size="small" type="info">{{ grepModeLabel }}</el-tag>
          </el-form-item>
        </el-collapse-item>
      </el-collapse>
      <el-form-item>
        <el-button type="primary" :loading="locating" :disabled="!probeEnabled" @click="handleLocate">
          探测应用（locate）
        </el-button>
        <el-button type="success" :loading="fetching" :disabled="!probeEnabled" @click="handleFetch">
          拉取日志（fetch）
        </el-button>
      </el-form-item>
    </el-form>

    <!-- 结果区：页签互斥 -->
    <el-tabs v-if="locateResult || fetchResult" v-model="activeResultTab" class="result-tabs">
      <el-tab-pane label="探测结果（参与图谱）" name="locate">
        <template v-if="locateResult">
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
            <el-table-column label="操作" width="80" align="center">
              <template #default="scope">
                <el-button
                  v-if="(scope.row.hitFiles || []).length"
                  link
                  type="success"
                  @click="handleFetchFromLocate(scope.row)"
                >拉取</el-button>
                <span v-else>-</span>
              </template>
            </el-table-column>
          </el-table>
          <el-collapse v-if="(locateResult.skippedApps || []).length">
            <el-collapse-item :title="`跳过应用（${(locateResult.skippedApps || []).length}）`">
              <div v-for="s in locateResult.skippedApps" :key="s.app" class="skip-line">
                {{ s.app }}: {{ s.reason }}
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
        <span v-else class="form-tip">探测结果已清空（上次执行为拉取）</span>
      </el-tab-pane>
      <el-tab-pane label="拉取结果" name="fetch">
        <template v-if="fetchResult">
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
            <el-table-column label="证据文件" prop="contentFile" min-width="220" show-overflow-tooltip />
            <el-table-column label="结束原因" width="100" align="center">
              <template #default="scope">
                <el-tag v-if="scope.row.endReason" :type="endReasonTagType(scope.row.endReason)" size="small">
                  {{ endReasonLabel(scope.row.endReason) }}
                </el-tag>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="80" align="center">
              <template #default="scope">
                <el-button
                  v-if="scope.row.resourceId"
                  link
                  type="primary"
                  @click="handleViewContent(scope.row)"
                >查看</el-button>
                <span v-else>-</span>
              </template>
            </el-table-column>
          </el-table>
          <el-collapse v-if="(fetchResult.skippedApps || []).length">
            <el-collapse-item :title="`跳过应用（${(fetchResult.skippedApps || []).length}）`">
              <div v-for="s in fetchResult.skippedApps" :key="s.app" class="skip-line">
                {{ s.app }}: {{ s.reason }}
              </div>
            </el-collapse-item>
          </el-collapse>
        </template>
        <span v-else class="form-tip">拉取结果已清空（上次执行为探测）</span>
      </el-tab-pane>
    </el-tabs>

    <!-- 文件选择弹窗 -->
    <el-dialog v-model="fileDialogOpen" title="选择日志文件（同应用同名文件跨实例已合并）" width="720px" append-to-body>
      <div v-loading="fileListLoading" class="file-dialog-body">
        <template v-if="fileListApps.length">
          <div v-for="appItem in fileListApps" :key="appItem.app" class="file-app-block">
            <div class="file-app-title">
              {{ appItem.name || appItem.app }}
              <span class="form-tip">（{{ (appItem.files || []).length }} 个文件）</span>
              <el-checkbox
                :model-value="(selectedFileMap[appItem.app] || new Set()).size === (appItem.files || []).length && (appItem.files || []).length > 0"
                @change="checked => {
                  const set = selectedFileMap[appItem.app] || new Set();
                  if (checked) appItem.files.forEach(f => set.add(f.name));
                  else set.clear();
                  selectedFileMap[appItem.app] = new Set(set);
                }"
              >全选</el-checkbox>
            </div>
            <el-checkbox-group
              :model-value="Array.from(selectedFileMap[appItem.app] || [])"
              @update:model-value="vals => { selectedFileMap[appItem.app] = new Set(vals); }"
            >
              <el-checkbox v-for="f in appItem.files" :key="f.name" :value="f.name" class="file-checkbox">
                {{ f.name }}
                <el-tag v-if="f.large" type="danger" size="small" class="ml4">大文件</el-tag>
                <span class="file-size">{{ formatSize(f.sizeBytes) }}</span>
              </el-checkbox>
            </el-checkbox-group>
          </div>
        </template>
        <el-empty v-else-if="!fileListLoading" description="未发现活跃日志文件" :image-size="60" />
        <el-alert v-if="fileListSkipped.length" type="warning" :closable="false" class="mt8">
          <div v-for="s in fileListSkipped" :key="s.app">{{ s.app }}: {{ s.reason }}</div>
        </el-alert>
      </div>
      <template #footer>
        <el-button @click="fileDialogOpen = false">取消</el-button>
        <el-button type="primary" @click="confirmFileSelection">
          确定（已选 {{ selectedFileCount }} 个）
        </el-button>
      </template>
    </el-dialog>

    <!-- 产物正文查看弹窗：90% 宽 + 公共日志查看组件（搜索高亮/上一处下一处/换行切换/级别着色） -->
    <el-dialog
      v-model="contentViewOpen"
      :title="`探查日志 - ${contentViewData?.fileName || ''}`"
      width="90%"
      top="4vh"
      append-to-body
      destroy-on-close
      class="content-view-dialog"
    >
      <div v-loading="contentViewLoading" class="content-view-body">
        <template v-if="contentViewData">
          <LogViewerComponent
            :logs="contentViewData.content || ''"
            :auto-scroll="false"
            :max-line-length="0"
            :show-search="true"
            class="content-view-log"
          />
        </template>
      </div>
      <template #footer>
        <el-button @click="contentViewOpen = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
  .query-row {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
  }
  .query-row .el-input {
    flex: 1;
  }
  .query-invalid :deep(.el-input__wrapper) {
    box-shadow: 0 0 0 1px var(--el-color-danger) inset;
  }
  .file-select-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .form-tip {
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }
  .adv-collapse {
    border-top: none;
    margin-bottom: 8px;
  }
  .adv-title {
    font-size: 13px;
    color: var(--el-text-color-secondary);
  }
  .result-tabs {
    margin-top: 4px;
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
  .skip-line {
    font-size: 12px;
    line-height: 1.8;
    color: var(--el-text-color-regular);
  }
  .file-dialog-body {
    max-height: 55vh;
    overflow: auto;
  }
  .file-app-block {
    margin-bottom: 12px;
  }
  .file-app-title {
    font-weight: 500;
    margin-bottom: 4px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .file-checkbox {
    margin-right: 16px;
  }
  .file-size {
    margin-left: 6px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }
  .content-view-body {
    height: calc(84vh - 110px);
    min-height: 300px;
    display: flex;
    flex-direction: column;
  }
  .content-view-log {
    flex: 1;
    min-height: 0;
  }
  .w100 {
    width: 100%;
  }
  .ml4 {
    margin-left: 4px;
  }
  .mt8 {
    margin-top: 8px;
  }
  .mb8 {
    margin-bottom: 8px;
  }
</style>
