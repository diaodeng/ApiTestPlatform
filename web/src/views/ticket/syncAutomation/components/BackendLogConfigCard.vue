<script setup name="BackendLogConfigCard">
  /**
   * 后端日志探查配置卡（同步自动化页"来源与拉取"页签）。
   *
   * 可视化维护 sys_config `ticket.logPull.backendLog`：总开关/端点/凭证绑定/
   * tid 匹配策略/应用注册表（表格编辑）/限额。保存走 PUT /ticket/backend-log/config
   * （服务端校验；凭证绑定缺省沿用原值不清空）。
   */
  import { getCurrentInstance, onMounted, ref } from 'vue';
  import {
    getTicketBackendLogConfig,
    probeTicketBackendLog,
  } from '@/api/ticket/logPull';
  import { listCredentialBindingOptions } from '@/api/system/credential';
  import FormFieldHelp from '@/components/common/FormFieldHelp.vue';

  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);

  // ---------- 凭证绑定下拉（探查专用绑定，HTTP 投影可解析出 Cookie） ----------
  const bindingOptions = ref([]);
  const bindingInvalid = ref(false); // 已保存的绑定被删除/失效时置真，提示重新选择
  const loadBindingOptions = async () => {
    try {
      const res = await listCredentialBindingOptions();
      bindingOptions.value = (res?.data || res || []).filter(
        b => b.projectionType === 'http_cookie' || b.projectionType === 'http_header'
      );
    } catch (e) {
      bindingOptions.value = [];
    }
  };

  // ---------- 表单状态（与配置 schema 字段一一对应） ----------
  const form = ref({
    enabled: true,
    endpoints: { enumBaseUrl: '', terminalWsBaseUrl: '' },
    credentialBindingId: '',
    enumParams: { versionType: '', zone: '', groups: ['blue', 'gray', 'green'] },
    logBase: '/web/logs/app',
    logGlobs: '*.log',
    tidGrepMode: 'auto',
    tidTimestampWindowMs: 5000,
    tidPatterns: [],
    moduleCandidates: {},
    caps: {},
  });

  // ---------- 执行限额（caps 可视化字段；留空用执行器内置默认） ----------
  const capsForm = ref({
    concurrency: undefined,
    maxProbePodsPerApp: undefined,
    largeScanMtimeMinutes: undefined,
    fetchLinesPerPod: undefined,
    activeDirMinutes: undefined,
  });
  const capsFields = [
    { key: 'concurrency', label: 'Pod 并发数', min: 1, max: 10, def: 3, tip: '同时探测的 Pod 数（即终端连接并发）' },
    { key: 'maxProbePodsPerApp', label: '每应用探测上限', min: 1, max: 50, def: 12, tip: '单应用最多探测多少个实例（防超大应用失控）' },
    { key: 'largeScanMtimeMinutes', label: '大文件扫描窗口', min: 5, max: 1440, def: 30, tip: '追加扫描"最近 N 分钟有写入"的大文件（分钟）' },
    { key: 'fetchLinesPerPod', label: '拉取行数上限', min: 10, max: 1000, def: 200, tip: 'fetch 每应用最大行数（页面单次可临时调低）' },
    { key: 'activeDirMinutes', label: '活跃目录窗口', min: 10, max: 720, def: 60, tip: '目录内最近 N 分钟有日志写入才参与扫描' },
  ];

  // ---------- 统一限额与产物 TTL（配置顶层字段；服务端换算并入 caps 下发） ----------
  // fetchMaxBytes：页面拉取链路单任务产物上限（1M~100M，默认 10M）——拉取截断/产物大小/可查看总量三合一；
  // artifactRetentionHours：产物在 Agent 受控目录存活时长（1~720h，默认 24）。
  const limitForm = ref({ fetchMaxBytes: undefined, artifactRetentionHours: undefined });
  const limitFields = [
    { key: 'fetchMaxBytes', label: '拉取产物上限', min: 1, max: 100, def: 10, unit: 'M', tip: '页面拉取单次产物大小上限（MB）：超限截断，产物落盘多少即可查看多少（分页查看无独立上限）' },
    { key: 'artifactRetentionHours', label: '产物存活时长', min: 1, max: 720, def: 24, unit: '小时', tip: '产物在 Agent 受控目录的保留时长；过期后历史记录「查看」置灰、可按原参数重拉' },
  ];
  const applyLimits = cfg => {
    limitFields.forEach(f => {
      const v = Number(cfg?.[f.key]);
      limitForm.value[f.key] = Number.isFinite(v) && v > 0 ? v : undefined;
    });
  };
  const buildLimits = () => {
    const out = {};
    limitFields.forEach(f => {
      const v = limitForm.value[f.key];
      if (Number.isFinite(v) && v > 0) out[f.key] = v; // 未填=不下发（服务端/执行器默认）
    });
    return out;
  };

  const applyCaps = caps => {
    // 只可视化这 5 个常用字段，caps 其余键原样保留（保存时合并回传，不丢失）
    capsFields.forEach(f => {
      const v = Number(caps?.[f.key]);
      capsForm.value[f.key] = Number.isFinite(v) && v > 0 ? v : undefined;
    });
  };
  const buildCaps = () => {
    const merged = { ...(form.value.caps || {}) };
    capsFields.forEach(f => {
      const v = capsForm.value[f.key];
      if (Number.isFinite(v) && v > 0) merged[f.key] = v;
      else delete merged[f.key]; // 清空=用执行器内置默认
    });
    return merged;
  };

  const grepModeOptions = [
    { label: '自动（完整 tid 优先，无命中用第一段+毫秒窗兜底）', value: 'auto' },
    { label: '完整 tid 精确匹配', value: 'full' },
    { label: '仅第一段（设备标识，噪声大，特殊场景）', value: 'segment' },
  ];

  // ---------- 应用注册表（表格编辑） ----------
  const apps = ref([]);
  const appDialogVisible = ref(false);
  const appEditing = ref(null);
  const appEditIndex = ref(-1);
  const appFormRef = ref(null);

  const emptyApp = () => ({
    appCode: '',
    name: '',
    sysCode: '',
    rdmsCode: '',
    domain: '',
    projectCode: '',
    zone: '',
    defaultCandidate: false,
    enabled: true,
  });

  const openAppDialog = (row, index) => {
    appEditing.value = { ...(row || emptyApp()) };
    appEditIndex.value = index ?? -1;
    appDialogVisible.value = true;
  };

  const submitAppDialog = () => {
    if (!appEditing.value.appCode?.trim()) {
      proxy.$modal.msgError('应用编码不能为空');
      return;
    }
    const duplicated = apps.value.some(
      (a, i) => i !== appEditIndex.value && a.appCode === appEditing.value.appCode.trim()
    );
    if (duplicated) {
      proxy.$modal.msgError(`应用编码 ${appEditing.value.appCode} 已存在`);
      return;
    }
    const record = { ...appEditing.value, appCode: appEditing.value.appCode.trim() };
    if (appEditIndex.value >= 0) {
      apps.value.splice(appEditIndex.value, 1, record);
    } else {
      apps.value.push(record);
    }
    appDialogVisible.value = false;
  };

  const removeApp = index => {
    proxy.$modal
      .confirm(`确认删除应用 ${apps.value[index].appCode || ''}？`)
      .then(() => apps.value.splice(index, 1))
      .catch(() => {});
  };

  // ---------- 加载/保存 ----------
  const applyConfig = cfg => {
    form.value = {
      enabled: cfg.enabled !== false,
      endpoints: {
        enumBaseUrl: cfg.endpoints?.enumBaseUrl || '',
        terminalWsBaseUrl: cfg.endpoints?.terminalWsBaseUrl || '',
      },
      // GET 回显 credentialBindingId 与名称；保存时显式回传（服务端校验存在/启用/HTTP 投影）
      credentialBindingId: cfg.credentialBindingId || '',
      credentialBindingName: cfg.credentialBindingName || '',
      enumParams: {
        versionType: cfg.enumParams?.versionType || '',
        zone: cfg.enumParams?.zone || '',
        groups: cfg.enumParams?.groups?.length ? [...cfg.enumParams.groups] : ['blue', 'gray', 'green'],
      },
      logBase: cfg.logBase || '/web/logs/app',
      logGlobs: cfg.logGlobs || '*.log',
      tidGrepMode: cfg.tidGrepMode || 'auto',
      tidTimestampWindowMs: Number(cfg.tidTimestampWindowMs ?? 5000),
      tidPatterns: cfg.tidPatterns ? [...cfg.tidPatterns] : [],
      moduleCandidates: cfg.moduleCandidates || {},
      caps: cfg.caps || {},
    };
    applyCaps(cfg.caps || {});
    applyLimits(cfg || {});
    // 已保存绑定不在可选列表（被删除/停用）→ 标记失效，提示重新选择
    bindingInvalid.value = Boolean(form.value.credentialBindingId) &&
      !bindingOptions.value.some(b => b.bindingId === form.value.credentialBindingId);
    apps.value = (cfg.apps || []).map(a => ({ ...a }));
  };

  const loadConfig = async () => {
    loading.value = true;
    try {
      // 先拉绑定下拉再 applyConfig，bindingInvalid 判定依赖 options 已就绪
      await loadBindingOptions();
      const res = await getTicketBackendLogConfig();
      applyConfig(res?.data || res || {});
    } catch (e) {
      proxy.$modal.msgError('加载后端日志探查配置失败');
    } finally {
      loading.value = false;
    }
  };

  const buildPayload = () => ({
    enabled: form.value.enabled,
    endpoints: { ...form.value.endpoints },
    // 凭证绑定显式回传（GET 已回显 ID，服务端校验存在/启用/HTTP 投影后才落库）
    credentialBindingId: form.value.credentialBindingId || undefined,
    enumParams: { ...form.value.enumParams },
    logBase: form.value.logBase,
    logGlobs: form.value.logGlobs,
    tidGrepMode: form.value.tidGrepMode,
    tidTimestampWindowMs: form.value.tidTimestampWindowMs,
    tidPatterns: form.value.tidPatterns,
    moduleCandidates: form.value.moduleCandidates,
    caps: buildCaps(),
    ...buildLimits(),
    apps: apps.value,
  });

  const handleSave = async () => {
    if (!form.value.endpoints.enumBaseUrl?.trim() || !form.value.endpoints.terminalWsBaseUrl?.trim()) {
      proxy.$modal.msgError('实例枚举接口地址与终端 WebSocket 网关地址为必填项');
      return;
    }
    saving.value = true;
    try {
      await probeTicketBackendLogSave();
      proxy.$modal.msgSuccess('保存成功');
    } catch (e) {
      proxy.$modal.msgError(e?.message || '保存失败');
    } finally {
      saving.value = false;
    }
  };

  // 独立封装保存请求（避免与探查动作接口语义混淆）
  const probeTicketBackendLogSave = async () => {
    const { default: request } = await import('@/utils/request');
    return request({
      url: '/ticket/backend-log/config',
      method: 'put',
      data: buildPayload(),
    });
  };

  onMounted(loadConfig);
</script>

<template>
  <el-card v-loading="loading" shadow="never" class="config-card mt16">
    <template #header>
      <div class="card-header">
        <span>后端日志探查（AI 取证扩展）</span>
        <el-tag effect="plain">按 tid 检索后端应用容器日志；AI 分析自动预取；工单详情可手动查询</el-tag>
      </div>
    </template>

    <el-form label-width="150px">
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="功能总开关">
            <el-switch v-model="form.enabled" inline-prompt active-text="开" inactive-text="关" />
            <FormFieldHelp content="关闭后探查接口与 AI 取证准备均直接跳过" />
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="tid 匹配策略">
            <!-- 控件+问号同行（flex 包裹防问号独立成行） -->
            <div class="control-with-help">
              <el-select v-model="form.tidGrepMode" style="flex: 1; min-width: 0">
                <el-option
                  v-for="opt in grepModeOptions"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
              <FormFieldHelp content="tid 日志匹配方式：auto=第一段精确匹配+毫秒窗兜底；full=完整 tid 全文匹配（更准但更慢）。历史 tid 探不到时优先改用 full。" />
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="实例枚举接口地址">
            <el-input v-model="form.endpoints.enumBaseUrl" placeholder="https://…（Pod 列表查询完整 URL）" clearable />
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="终端 WS 网关地址">
            <el-input v-model="form.endpoints.terminalWsBaseUrl" placeholder="wss://…（终端 WebSocket 网关）" clearable />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="凭证绑定">
            <div class="control-with-help">
              <el-select
                v-model="form.credentialBindingId"
                style="flex: 1; min-width: 0"
                clearable
                filterable
                placeholder="选择探查专用凭证绑定（HTTP 投影）"
              >
                <el-option
                  v-for="opt in bindingOptions"
                  :key="opt.bindingId"
                  :label="`${opt.bindingName}（${opt.credentialName}）`"
                  :value="opt.bindingId"
                />
              </el-select>
              <FormFieldHelp content="Cookie 在统一凭证管理维护（http_cookie 投影），此处只选绑定不接触明文；绑定被删除或停用后在此重新选择即可。" />
            </div>
            <el-alert
              v-if="bindingInvalid"
              type="warning"
              :closable="false"
              class="mt4"
              show-icon
              title="当前绑定的凭证已被删除或停用，请重新选择绑定（原 Cookie 内容请在凭证管理新建 http_cookie 凭证后绑定）"
            />
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="枚举版本类型/机房">
            <div class="inline-row">
              <el-input v-model="form.enumParams.versionType" placeholder="versionType" style="width: 45%" />
              <el-input v-model="form.enumParams.zone" placeholder="zone" style="width: 45%" />
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="容器内日志根目录">
            <el-input v-model="form.logBase" placeholder="/web/logs/app" clearable />
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="毫秒时间窗（ms）">
            <div class="control-with-help">
              <el-input-number
                v-model="form.tidTimestampWindowMs"
                :min="0"
                :max="60000"
                :step="1000"
                :disabled="form.tidGrepMode !== 'auto'"
                style="flex: 1; min-width: 0"
              />
              <FormFieldHelp content="auto 模式下第一段+毫秒窗兜底的窗口宽度" />
            </div>
          </el-form-item>
        </el-col>
      </el-row>

      <el-collapse class="caps-collapse">
        <el-collapse-item name="caps">
          <template #title>
            <span class="caps-title">执行限额（高级，留空用内置默认）</span>
          </template>
          <el-row :gutter="24">
            <el-col v-for="f in capsFields" :key="f.key" :xs="24" :lg="12">
              <el-form-item :label="f.label">
                <div class="control-with-help">
                  <el-input-number
                    v-model="capsForm[f.key]"
                    :min="f.min"
                    :max="f.max"
                    :placeholder="`默认 ${f.def}`"
                    clearable
                    style="flex: 1; min-width: 0"
                  />
                  <FormFieldHelp :content="`${f.tip}；内置默认 ${f.def}`" />
                </div>
              </el-form-item>
            </el-col>
          </el-row>
          <el-divider content-position="left">
            <span class="form-tip">统一限额与产物存活（保存到配置顶层，随每次探查下发给 Agent）</span>
            <FormFieldHelp content="限额与产物存活统一保存在配置顶层 caps 节点，随每次探查请求下发给 Agent 生效；单次执行参数弹窗里临时覆盖的值仅对当次生效。" />
          </el-divider>
          <el-row :gutter="24">
            <el-col v-for="f in limitFields" :key="f.key" :xs="24" :lg="12">
              <el-form-item :label="f.label">
                <div class="control-with-help">
                  <el-input-number
                    v-model="limitForm[f.key]"
                    :min="f.min"
                    :max="f.max"
                    :placeholder="`默认 ${f.def} ${f.unit}`"
                    clearable
                    style="flex: 1; min-width: 0"
                  />
                  <FormFieldHelp :content="`${f.tip}；默认 ${f.def} ${f.unit}`" />
                </div>
              </el-form-item>
            </el-col>
          </el-row>
        </el-collapse-item>
      </el-collapse>
    </el-form>

    <el-divider content-position="left">
      应用注册表
      <span class="form-tip" style="margin-left: 8px">实例枚举与日志目录推导参数；勾选"默认候选"的应用参与默认探测</span>
      <FormFieldHelp content="应用编码（appCode）是唯一权威标识：探查/拉取/AI 诊断资源均按它匹配实例；sysCode/projectCode/domain 用于实例枚举与容器日志目录推导。AI诊断配置页「后端应用」资源的应用编码下拉数据源即此清单。" />
    </el-divider>
    <el-space class="mb8">
      <el-button type="primary" size="small" @click="openAppDialog(null)">新增应用</el-button>
    </el-space>
    <el-table :data="apps" size="small" border class="mb16">
      <el-table-column label="应用编码" prop="appCode" width="170" show-overflow-tooltip />
      <el-table-column label="显示名" prop="name" width="140" show-overflow-tooltip />
      <el-table-column label="sysCode" prop="sysCode" width="160" show-overflow-tooltip />
      <el-table-column label="projectCode" prop="projectCode" width="160" show-overflow-tooltip />
      <el-table-column label="domain" prop="domain" min-width="160" show-overflow-tooltip />
      <el-table-column label="默认候选" width="90" align="center">
        <template #default="scope">
          <el-tag v-if="scope.row.defaultCandidate" type="success" size="small">是</el-tag>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column label="启用" width="70" align="center">
        <template #default="scope">
          <el-tag v-if="scope.row.enabled !== false" type="primary" size="small">是</el-tag>
          <el-tag v-else type="danger" size="small">否</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120" align="center" fixed="right">
        <template #default="scope">
          <el-button link type="primary" size="small" @click="openAppDialog(scope.row, scope.$index)">编辑</el-button>
          <el-button link type="danger" size="small" @click="removeApp(scope.$index)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-button type="success" :loading="saving" @click="handleSave">保存后端日志探查配置</el-button>
  </el-card>

  <!-- 应用编辑弹窗 -->
  <el-dialog v-model="appDialogVisible" :title="appEditIndex >= 0 ? '编辑应用' : '新增应用'" width="560px" append-to-body>
    <el-form v-if="appEditing" :model="appEditing" label-width="120px">
      <el-form-item label="应用编码" required>
        <el-input v-model="appEditing.appCode" placeholder="唯一，保存时校验重复" />
      </el-form-item>
      <el-form-item label="显示名">
        <el-input v-model="appEditing.name" />
      </el-form-item>
      <el-form-item label="sysCode" required>
        <el-input v-model="appEditing.sysCode" />
      </el-form-item>
      <el-form-item label="rdmsCode">
        <el-input v-model="appEditing.rdmsCode" placeholder="缺省与应用编码一致" />
      </el-form-item>
      <el-form-item label="domain" required>
        <el-input v-model="appEditing.domain" placeholder="实例枚举请求的 domain 参数" />
      </el-form-item>
      <el-form-item label="projectCode">
        <el-input v-model="appEditing.projectCode" placeholder="容器内日志目录第一段（缺省回退 sysCode）" />
      </el-form-item>
      <el-form-item label="zone">
        <el-input v-model="appEditing.zone" placeholder="缺省沿用枚举参数 zone" />
      </el-form-item>
      <el-form-item label="默认候选">
        <el-switch v-model="appEditing.defaultCandidate" />
        <FormFieldHelp content="未指定应用列表时默认探测这些应用" />
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="appEditing.enabled" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="appDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="submitAppDialog">确定</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
  .form-tip {
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }

  /* 控件与问号同行（探查页 control-with-tip 同款）：控件占满剩余宽度，问号固定不换行 */
  .control-with-help {
    display: flex;
    align-items: center;
    gap: 4px;
    width: 100%;
  }
  .inline-row {
    display: flex;
    justify-content: space-between;
    width: 100%;
  }
  .w100 {
    width: 100%;
  }
  .mb8 {
    margin-bottom: 8px;
  }
  .mb16 {
    margin-bottom: 16px;
  }
  .mt16 {
    margin-top: 16px;
  }
  .caps-collapse {
    margin-top: 8px;
    border-top: none;
  }
  .caps-title {
    font-weight: 600;
    color: var(--el-text-color-regular);
  }
</style>
