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
  import { computed, getCurrentInstance, onMounted, ref, watch } from 'vue';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import LogViewerComponent from '@/components/hrm/common/logVewComponent.vue';
  import {
    getTicketBackendLogConfig,
    getTicketBackendLogContent,
    getTicketBackendLogRecord,
    listTicketBackendLogRecords,
    probeTicketBackendLog,
  } from '@/api/ticket/logPull';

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
  // caps 默认值回显（GET config 附带 capsDefaults；执行参数弹窗展示"留空用默认"的具体数值）
  const capsDefaults = ref({});
  // sys_config caps 显式配置快照（管理员配置覆盖后的生效默认，弹窗展示用）
  const configuredCaps = ref({});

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
      capsDefaults.value = cfg.capsDefaults || {};
      configuredCaps.value = cfg.caps || {};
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
    deepScan: false, // 深度探查：文件不限大小/目录不限活性（历史 tid 场景，分钟级耗时）
    podIps: [], // 实例 IP 白名单（从探测结果行发起拉取时自动填入；手动执行为空=不过滤）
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

  // 应用范围↔全部应用互斥：勾选了具体应用时自动取消"全部注册应用"
  // （反向互斥=全部应用时禁用多选，已在模板 :disabled 实现）
  watch(
    () => form.value.apps,
    apps => {
      if (apps?.length && form.value.useAllApps) form.value.useAllApps = false;
    },
    { deep: true }
  );

  // ---------- 文件圈定 ----------
  const fileDialogOpen = ref(false);
  const fileListLoading = ref(false);
  const fileListApps = ref([]); // [{app, name, files: [{name, sizeBytes, large}]}]
  const fileListSkipped = ref([]);
  const selectedFileMap = ref({}); // {appCode: Set(文件名)}
  // 弹窗内搜索过滤（按文件名包含匹配，跨应用统一过滤）
  const fileListFilter = ref('');

  /**
   * 打开文件选择弹窗并拉取清单。
   * 拉取期间旧清单保留展示（不再清空置空页），失败时用户仍能沿用上次结果。
   */
  const openFileDialog = async () => {
    if (!form.value.agentCode) {
      proxy.$modal.msgWarning('请先选择执行探查的 Agent');
      return;
    }
    fileDialogOpen.value = true;
    fileListLoading.value = true;
    try {
      const res = await probeTicketBackendLog({
        agentCode: (form.value.agentCode || '').trim(),
        action: 'list-files',
        apps: form.value.useAllApps ? undefined : form.value.apps,
        all: form.value.useAllApps || undefined,
      });
      const data = res?.data || res || {};
      // 按文件名排序后再展示（同目录轮转分片按时间序可读）
      fileListApps.value = (data.apps || []).map(a => ({
        ...a,
        files: [...(a.files || [])].sort((x, y) => String(x.name).localeCompare(String(y.name))),
      }));
      fileListSkipped.value = data.skippedApps || [];
      // 初始化各应用勾选集合（保留已选项）
      const next = {};
      fileListApps.value.forEach(a => {
        next[a.app] = new Set(selectedFileMap.value[a.app] || []);
      });
      selectedFileMap.value = next;
    } catch (e) {
      proxy.$modal.msgError(e?.message || '获取文件清单失败（保留上次清单，可重试）');
    } finally {
      fileListLoading.value = false;
    }
  };

  /** 搜索过滤后的各应用文件（文件名包含关键字，忽略大小写） */
  const filteredFileListApps = computed(() => {
    const kw = (fileListFilter.value || '').trim().toLowerCase();
    if (!kw) return fileListApps.value;
    return fileListApps.value
      .map(a => ({ ...a, files: (a.files || []).filter(f => String(f.name).toLowerCase().includes(kw)) }))
      .filter(a => a.files.length);
  });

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

  // ---------- 执行参数弹窗（caps 请求级覆盖） ----------
  // 服务端白名单键+正数校验；null=不覆盖（用管理员配置默认值），不下发
  const capsOverrideOpen = ref(false);
  // defaultKey：capsDefaults 回显里对应的默认值键（fetchMaxBytesM 特殊：回显已换算为 M）
  const CAPS_OVERRIDE_FIELDS = [
    { key: 'concurrency', label: '并发 Pod 数', min: 1, max: 16, tip: '同时探测/拉取的实例数', defaultKey: 'concurrency' },
    { key: 'podTimeoutSec', label: '单 Pod 超时（秒）', min: 5, max: 300, tip: '单实例命令超时', defaultKey: 'podTimeoutSec' },
    { key: 'locateTimeoutSec', label: 'locate 总超时（秒）', min: 5, max: 600, tip: '探测阶段整体超时', defaultKey: 'locateTimeoutSec' },
    { key: 'fetchLinesPerPod', label: '每应用行数', min: 1, max: 1000, tip: 'fetch 每应用最大拉取行数', defaultKey: 'fetchLinesPerPod' },
    { key: 'maxProbePodsPerApp', label: '每应用实例上限', min: 1, max: 20, tip: '单应用最多探测的实例数', defaultKey: 'maxProbePodsPerApp' },
    { key: 'activeDirMinutes', label: '活跃目录窗口（分钟）', min: 5, max: 1440, tip: '近 N 分钟有写入才算活跃目录', defaultKey: 'activeDirMinutes' },
    { key: 'fetchMaxBytesM', label: '拉取上限（M）', min: 1, max: 100, tip: '单次产物字节上限（1M~100M）', unit: true, defaultKey: 'fetchMaxBytesM' },
    { key: 'artifactRetentionHours', label: '产物存活（小时）', min: 1, max: 720, tip: '产物在 Agent 保留时长', defaultKey: 'artifactRetentionHours' },
  ];
  /** 各项生效默认值展示文本（sys_config caps 配置值优先，缺省回退代码默认；未加载到回显时不显示） */
  const capsDefaultText = key => {
    const f = CAPS_OVERRIDE_FIELDS.find(x => x.key === key);
    const raw = capsDefaults.value?.[f?.defaultKey];
    if (raw === undefined || raw === null || raw === '') return '';
    return `默认 ${raw}`;
  };
  const capsOverrideForm = ref(
    Object.fromEntries(CAPS_OVERRIDE_FIELDS.map(f => [f.key, null]))
  );
  // 是否有任一覆盖值生效（按钮上打标提示）
  const capsOverrideActive = computed(() =>
    Object.values(capsOverrideForm.value).some(v => v !== null && v !== undefined && v !== '')
  );

  /** 覆盖值 → 请求 payload 的 capsOverride（null 过滤；fetchMaxBytesM 换算字节） */
  const buildCapsOverride = () => {
    const out = {};
    CAPS_OVERRIDE_FIELDS.forEach(f => {
      const v = capsOverrideForm.value[f.key];
      if (v === null || v === undefined || v === '') return;
      out[f.key] = f.unit ? Math.round(Number(v) * 1024 * 1024) : Number(v);
    });
    return Object.keys(out).length ? out : undefined;
  };

  const openCapsOverride = () => {
    capsOverrideOpen.value = true;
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
    // 深度探查（历史 tid）：文件不限大小/目录不限活性，分钟级耗时
    deepScan: form.value.deepScan || undefined,
    // 实例 IP 白名单（探测结果行拉取时自动填入；手动执行恒空=不过滤）
    podIps: form.value.podIps.length ? form.value.podIps : undefined,
    files: form.value.files.length ? form.value.files : undefined,
    // fetch 产物登记为 Agent 受控资源，结果行回传 resourceId 供"查看"取回正文
    registerContent: action === 'fetch' || undefined,
    // 工单上下文（compact 模式）：落拉取记录关联工单（ticket 表主键为 ticketId）
    ticketId: props.ticket?.ticketId || undefined,
    // 请求级 caps 覆盖（执行参数弹窗）：仅本次执行生效，白名单键服务端校验
    capsOverride: buildCapsOverride(),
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
        // 拉取成功后刷新历史（已加载过才刷新，避免首次点开就请求）
        if (historyLoaded.value) loadHistory();
      } else {
        proxy.$modal.msgWarning('拉取完成：无命中内容（可先探测应用查看哪些应用有该内容）');
      }
    } catch (e) {
      proxy.$modal.msgError(e?.message || '拉取失败');
    } finally {
      fetching.value = false;
    }
  };

  // ---------- 探测结果行级"拉取"：把该应用命中文件与命中实例一并圈定并触发 fetch ----------
  /**
   * hitFiles 是 Pod 内绝对路径（2026-11-16 起带前导 /），取 basename 作为文件圈定
   * （执行器按 -name 匹配，同名文件跨实例聚合语义）；同时从 hitFiles/dirs 提取命中
   * 实例 IP 填入 podIps 白名单——探测已确认该 tid 落在这些实例，拉取只扫它们，
   * 不再全实例重扫一遍（此前只传文件名导致分钟级全量扫描与前端超时）。
   * 超 20 个文件执行器白名单会拒，超出部分截断并提示。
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
    // 命中实例 IP：hitFiles 全路径里含 {IP}:{port} 目录段；dirs 是该应用探查时
    // 各实例自己视角的活跃目录全集，同样提取 IP 段。两者取交集语义（都指向
    // 持有该 tid 的实例），dirs 为空时退化为 hitFiles 提取结果。
    const ipSet = new Set();
    (row?.hitFiles || []).forEach(f => {
      const m = String(f || '').match(/\/(\d{1,3}(?:\.\d{1,3}){3}):\d+\//);
      if (m) ipSet.add(m[1]);
    });
    if (!ipSet.size) {
      (row?.dirs || []).forEach(d => {
        const m = String(d || '').match(/\/(\d{1,3}(?:\.\d{1,3}){3}):\d+$/);
        if (m) ipSet.add(m[1]);
      });
    }
    form.value.podIps = [...ipSet];
    // 命中文件若是大文件分片，自动带 includeLarge（否则文件集合不含大分片会静默漏扫）
    const needLarge = picked.some(n => !/\.log$/i.test(n));
    form.value.files = picked;
    selectedFileMap.value = { [row.app]: new Set(picked) };
    if (needLarge && !form.value.includeLarge) {
      form.value.includeLarge = true;
      proxy.$modal.msgInfo('命中含轮转分片，已自动勾选"追加扫描近期大文件"');
    }
    const ipTip = form.value.podIps.length ? `、实例 ${form.value.podIps.length} 个` : '';
    proxy.$modal.msgSuccess(`已圈定 ${row.name || row.app} 的 ${picked.length} 个文件${ipTip}，开始拉取`);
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

  // ---------- 产物正文查看（分页加载：fetch 结果行"查看"与历史记录查看共用） ----------
  const contentViewOpen = ref(false);
  const contentViewLoading = ref(false);
  // 查看状态：content 为已加载各页文本拼接；分页游标来自响应 nextOffset/hasMore/totalSize
  const contentViewData = ref(null); // { fileName, content, offset, size, totalSize, nextOffset, hasMore }
  // 当前查看的资源引用（翻页请求用）
  const contentViewRef = ref(null); // { agentCode, resourceId, sha256 }
  const contentViewLoadingMore = ref(false);
  // 渲染护栏：最多渲染行数（超过提示，防 DOM 爆炸；logVewComponent maxLineLength=0 不限）
  const VIEW_MAX_RENDER_LINES = 50000;

  const viewMetaText = computed(() => {
    const d = contentViewData.value;
    if (!d) return '';
    const loadedKb = Math.round(d.size / 1024);
    const totalMb = (d.totalSize / 1024 / 1024).toFixed(1);
    const loadedMb = (d.size / 1024 / 1024).toFixed(2);
    const sizeText = d.totalSize > 1024 * 1024 ? `${loadedMb}M/${totalMb}M` : `${loadedKb}K/${Math.round(d.totalSize / 1024)}K`;
    return `已加载 ${sizeText}${d.hasMore ? ' · 可继续加载' : ' · 已到末尾'}`;
  });

  // 渲染护栏判定：已加载内容行数超过上限时收窄渲染（logVewComponent 保留头部 N 行）
  const contentRenderTruncated = computed(() => {
    const content = contentViewData.value?.content || '';
    if (!content) return false;
    let lines = 1;
    for (let i = 0; i < content.length; i++) {
      if (content.charCodeAt(i) === 10) lines++;
      if (lines > VIEW_MAX_RENDER_LINES) return true;
    }
    return false;
  });

  /** 统一正文取页：offset=0 首页；加载更多传 nextOffset */
  const fetchContentPage = async (refInfo, offset) => {
    const res = await getTicketBackendLogContent({
      agentCode: (refInfo.agentCode || '').trim(),
      resourceId: refInfo.resourceId,
      sha256: refInfo.sha256,
      offset: offset || 0,
    });
    return res?.data || res || {};
  };

  const handleViewContent = async row => {
    if (!row?.resourceId || !row?.sha256) return;
    contentViewRef.value = {
      // 历史查看时行上带 agentCode（记录所属 Agent），实时查看用当前表单 Agent
      agentCode: row.agentCode || (form.value.agentCode || '').trim(),
      resourceId: row.resourceId,
      sha256: row.sha256,
    };
    contentViewOpen.value = true;
    contentViewLoading.value = true;
    contentViewData.value = null;
    try {
      const data = await fetchContentPage(contentViewRef.value, 0);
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

  /** 加载更多：拼接下一页文本（LogViewer 按行渲染，直接整段累加） */
  const handleLoadMoreContent = async () => {
    const d = contentViewData.value;
    if (!d?.hasMore || !d.nextOffset || contentViewLoadingMore.value) return;
    contentViewLoadingMore.value = true;
    try {
      const next = await fetchContentPage(contentViewRef.value, d.nextOffset);
      if (next.success === false) {
        proxy.$modal.msgError(next.message || '加载更多失败');
        return;
      }
      contentViewData.value = {
        ...next,
        // 拼接：本页文本接在已加载内容之后（页边界已由服务端按换行对齐）
        content: `${d.content}${next.content}`,
        size: d.size + (next.size || 0),
      };
    } catch (e) {
      proxy.$modal.msgError(e?.message || '加载更多失败');
    } finally {
      contentViewLoadingMore.value = false;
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

  // ---------- 历史拉取页签 ----------
  const historyLoading = ref(false);
  const historyRows = ref([]);
  const historyTotal = ref(0);
  const historyPage = ref(1);
  const historyPageSize = 20;
  const historyLoaded = ref(false); // 懒加载：首次切到该页签才请求
  const historyStatusOptions = [
    { label: '成功', value: 'success' },
    { label: '部分成功', value: 'partial' },
    { label: '失败', value: 'failed' },
  ];
  const historyFilterStatus = ref('');
  const historyFilterText = ref('');

  /** 拉取历史记录列表（前端二次过滤 queryText：服务端无该过滤字段，20 条窗口内过滤足够） */
  const loadHistory = async () => {
    historyLoading.value = true;
    try {
      const res = await listTicketBackendLogRecords({
        pageCurrent: historyPage.value,
        pageSize: historyPageSize,
        status: historyFilterStatus.value || undefined,
        // 工单 tab 内只看本工单的记录
        ticketId: props.ticket?.ticketId || undefined,
      });
      const data = res?.data || res || {};
      historyRows.value = data.rows || [];
      historyTotal.value = data.total || 0;
      historyLoaded.value = true;
    } catch (e) {
      proxy.$modal.msgError(e?.message || '查询拉取记录失败');
    } finally {
      historyLoading.value = false;
    }
  };

  const historyFilteredRows = computed(() => {
    const kw = (historyFilterText.value || '').trim().toLowerCase();
    if (!kw) return historyRows.value;
    return historyRows.value.filter(r =>
      [r.queryText, r.apps?.join(','), r.createBy].some(v => String(v || '').toLowerCase().includes(kw))
    );
  });

  const historyPageChange = page => {
    historyPage.value = page;
    loadHistory();
  };

  const historyStatusTagType = status => {
    const map = { success: 'success', partial: 'warning', failed: 'danger' };
    return map[status] || 'info';
  };
  const historyStatusLabel = status => {
    const map = { success: '成功', partial: '部分成功', failed: '失败' };
    return map[status] || status || '-';
  };

  /** 历史记录行级"查看"：按记录里的产物引用打开同一个查看弹窗 */
  const handleHistoryView = async row => {
    const pods = await resolveRecordPods(row);
    const target = (pods || []).find(p => p.resourceId && p.sha256);
    if (!target) {
      proxy.$modal.msgWarning('该记录没有可查看的产物（可能拉取失败或已过期）');
      return;
    }
    await viewContentByResource(row.agentCode, target);
  };

  /** 记录行 → pods 引用列表（列表行自带不了 pods 摘要时取详情） */
  const resolveRecordPods = async row => {
    if (Array.isArray(row.pods) && row.pods.length) return row.pods;
    try {
      const res = await getTicketBackendLogRecord(row.id);
      const data = res?.data || res || {};
      return data.pods || [];
    } catch (e) {
      proxy.$modal.msgError(e?.message || '查询记录详情失败');
      return [];
    }
  };

  /** 按 Agent+资源引用直接查看（历史查看与实时查看共用分页正文链路） */
  const viewContentByResource = (agentCode, podRef) => {
    if (!podRef?.resourceId || !podRef?.sha256) return;
    handleViewContent({ ...podRef, resourceId: podRef.resourceId, sha256: podRef.sha256, agentCode });
  };

  /** 历史记录行级"重拉"：按记录参数回填表单（用户确认查询内容后自行点拉取） */
  const handleHistoryRefill = row => {
    form.value.queryText = row.queryText || '';
    form.value.apps = Array.isArray(row.apps) ? row.apps : [];
    form.value.useAllApps = Boolean(row.useAllApps);
    form.value.files = Array.isArray(row.files) ? row.files : [];
    form.value.contextLines = row.contextLines || 0;
    form.value.includeLarge = Boolean(row.includeLarge);
    form.value.deepScan = Boolean(row.deepScan);
    form.value.podIps = Array.isArray(row.podIps) ? row.podIps : [];
    form.value.maxLines = row.maxLines || 200;
    if (row.agentCode) form.value.agentCode = row.agentCode;
    proxy.$modal.msgSuccess('已按历史记录回填参数，确认后点击「拉取日志（fetch）」执行');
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
              <el-button :disabled="!probeEnabled" :loading="fileListLoading" @click="openFileDialog">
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
              <el-checkbox v-model="form.deepScan">深度探查（不限文件大小/目录活跃度，历史 tid 场景）</el-checkbox>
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
                <el-checkbox v-model="form.deepScan">深度探查（历史 tid）</el-checkbox>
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
        <el-button :disabled="!probeEnabled" @click="openCapsOverride">
          执行参数
          <el-badge v-if="capsOverrideActive" :value="'覆'" class="ml4" />
        </el-button>
      </el-form-item>
    </el-form>

    <!-- 结果区：页签互斥 -->
    <el-tabs v-if="locateResult || fetchResult || historyLoaded" v-model="activeResultTab" class="result-tabs" @tab-change="name => name === 'history' && !historyLoaded && loadHistory()">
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
      <el-tab-pane label="历史拉取" name="history" lazy>
        <div class="history-toolbar">
          <el-select v-model="historyFilterStatus" placeholder="状态" clearable size="small" style="width: 120px" @change="() => { historyPage = 1; loadHistory(); }">
            <el-option v-for="opt in historyStatusOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
          <el-input v-model="historyFilterText" placeholder="本页内过滤：tid/关键字/应用/操作人" size="small" clearable style="width: 260px" />
          <el-button size="small" :loading="historyLoading" @click="loadHistory">刷新</el-button>
        </div>
        <el-table v-loading="historyLoading" :data="historyFilteredRows" size="small">
          <el-table-column label="时间" width="160">
            <template #default="scope">{{ (scope.row.createTime || '').replace('T', ' ') }}</template>
          </el-table-column>
          <el-table-column label="查询内容" min-width="200" show-overflow-tooltip>
            <template #default="scope">
              <el-tag size="small" :type="scope.row.queryMode === 'tid' ? 'success' : 'primary'" class="mr4">
                {{ scope.row.queryMode === 'tid' ? 'tid' : '关键字' }}
              </el-tag>
              {{ scope.row.queryText || '-' }}
            </template>
          </el-table-column>
          <el-table-column label="应用" min-width="160" show-overflow-tooltip>
            <template #default="scope">
              {{ scope.row.useAllApps ? '全部注册应用' : (scope.row.apps || []).join(', ') || '默认候选' }}
            </template>
          </el-table-column>
          <el-table-column label="行数" prop="totalLines" width="80" align="center" />
          <el-table-column label="大小" width="90" align="center">
            <template #default="scope">{{ formatSize(scope.row.totalBytes) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90" align="center">
            <template #default="scope">
              <el-tag size="small" :type="historyStatusTagType(scope.row.status)">
                {{ historyStatusLabel(scope.row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="产物有效期" width="150" align="center">
            <template #default="scope">
              <template v-if="scope.row.resourceExpiresAt">
                <el-tag v-if="scope.row.expired" type="info" size="small">已过期</el-tag>
                <span v-else>{{ (scope.row.resourceExpiresAt || '').replace('T', ' ') }}</span>
              </template>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="操作人" prop="createBy" width="90" show-overflow-tooltip />
          <el-table-column label="操作" width="120" align="center" fixed="right">
            <template #default="scope">
              <el-button
                link
                type="primary"
                size="small"
                :disabled="scope.row.expired || scope.row.status === 'failed'"
                @click="handleHistoryView(scope.row)"
              >查看</el-button>
              <el-button link type="success" size="small" @click="handleHistoryRefill(scope.row)">重拉</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-pagination
          v-if="historyTotal > historyPageSize"
          v-model:current-page="historyPage"
          :page-size="historyPageSize"
          :total="historyTotal"
          layout="total, prev, pager, next"
          small
          class="mt8"
          @current-change="historyPageChange"
        />
      </el-tab-pane>
    </el-tabs>

    <!-- 文件选择弹窗：搜索过滤 + 按文件名排序；拉取中旧清单保留展示 -->
    <el-dialog v-model="fileDialogOpen" title="选择日志文件（同应用同名文件跨实例已合并）" width="720px" append-to-body>
      <div v-loading="fileListLoading" class="file-dialog-body">
        <template v-if="filteredFileListApps.length">
          <el-input
            v-model="fileListFilter"
            placeholder="按文件名过滤（忽略大小写）"
            clearable
            size="small"
            class="mb8"
          />
          <div v-for="appItem in filteredFileListApps" :key="appItem.app" class="file-app-block">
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
        <el-empty
          v-else-if="!fileListLoading && fileListApps.length && fileListFilter"
          description="无匹配文件（清空过滤条件查看全部）"
          :image-size="60"
        />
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

    <!-- 执行参数弹窗：caps 请求级覆盖（留空=用管理员配置默认值，仅本次执行生效） -->
    <el-dialog v-model="capsOverrideOpen" title="执行参数（仅本次执行生效）" width="560px" append-to-body>
      <el-alert type="info" :closable="false" class="mb8" show-icon
        title="留空则使用管理员配置的默认值；此处覆盖仅影响本次探测/拉取，不修改系统配置" />
      <el-form label-width="140px" size="default">
        <el-form-item v-for="f in CAPS_OVERRIDE_FIELDS" :key="f.key" :label="f.label">
          <el-input-number
            v-model="capsOverrideForm[f.key]"
            :min="f.min"
            :max="f.max"
            :placeholder="`${f.min}~${f.max}，留空用默认`"
            controls-position="right"
            class="w100"
          />
          <span class="form-tip">
            {{ f.tip }}
            <el-tag v-if="capsDefaultText(f.key)" type="info" size="small" class="ml4">{{ capsDefaultText(f.key) }}</el-tag>
          </span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="capsOverrideForm = Object.fromEntries(CAPS_OVERRIDE_FIELDS.map(f => [f.key, null]))">
          全部恢复默认
        </el-button>
        <el-button type="primary" @click="capsOverrideOpen = false">确定</el-button>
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
          <div class="content-view-status">
            <span>{{ viewMetaText }}</span>
            <el-button
              v-if="contentViewData.hasMore"
              size="small"
              type="primary"
              plain
              :loading="contentViewLoadingMore"
              @click="handleLoadMoreContent"
            >加载更多</el-button>
            <span v-if="contentRenderTruncated" class="form-tip">
              内容超过 {{ VIEW_MAX_RENDER_LINES }} 行，仅渲染前 {{ VIEW_MAX_RENDER_LINES }} 行（可继续加载但建议缩小拉取范围）
            </span>
          </div>
          <LogViewerComponent
            :logs="contentViewData.content || ''"
            :auto-scroll="false"
            :max-line-length="contentRenderTruncated ? VIEW_MAX_RENDER_LINES : 0"
            :show-search="true"
            @near-bottom="handleLoadMoreContent"
            class="content-view-log"
          />
        </template>
      </div>
      <template #footer>
        <el-button
          v-if="contentViewData?.hasMore"
          type="primary"
          :loading="contentViewLoadingMore"
          @click="handleLoadMoreContent"
        >加载更多（{{ viewMetaText }}）</el-button>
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
  .content-view-status {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 6px;
    font-size: 12px;
    color: var(--el-text-color-secondary);
    flex-shrink: 0;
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
  .mr4 {
    margin-right: 4px;
  }
  .mt8 {
    margin-top: 8px;
  }
  .mb8 {
    margin-bottom: 8px;
  }
  .history-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
  }
</style>
