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

  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);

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
      // GET 脱敏接口不下发 credentialBindingId（仅回显已绑定与否由后端判断），保存缺省沿用原值
      credentialBindingId: cfg.credentialBindingId || '',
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
    apps.value = (cfg.apps || []).map(a => ({ ...a }));
  };

  const loadConfig = async () => {
    loading.value = true;
    try {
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
    // credentialBindingId 不回传（脱敏接口拿不到，服务端保存时沿用原值）
    enumParams: { ...form.value.enumParams },
    logBase: form.value.logBase,
    logGlobs: form.value.logGlobs,
    tidGrepMode: form.value.tidGrepMode,
    tidTimestampWindowMs: form.value.tidTimestampWindowMs,
    tidPatterns: form.value.tidPatterns,
    moduleCandidates: form.value.moduleCandidates,
    caps: form.value.caps,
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
            <span class="form-tip">关闭后探查接口与 AI 取证准备均直接跳过</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="tid 匹配策略">
            <el-select v-model="form.tidGrepMode" class="w100">
              <el-option
                v-for="opt in grepModeOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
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
            <el-input
              :model-value="form.credentialBindingId || '（沿用已保存的绑定，不回显）'"
              disabled
            />
            <span class="form-tip">凭证在统一凭证管理维护（http_cookie 投影），此处仅展示占位，不会被清空</span>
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
            <el-input-number
              v-model="form.tidTimestampWindowMs"
              :min="0"
              :max="60000"
              :step="1000"
              :disabled="form.tidGrepMode !== 'auto'"
            />
            <span class="form-tip">auto 模式下第一段+毫秒窗兜底的窗口宽度</span>
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <el-divider content-position="left">
      应用注册表
      <span class="form-tip" style="margin-left: 8px">实例枚举与日志目录推导参数；勾选"默认候选"的应用参与默认探测</span>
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
        <span class="form-tip">未指定应用列表时默认探测这些应用</span>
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
</style>
