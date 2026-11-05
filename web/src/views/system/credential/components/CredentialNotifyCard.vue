<script setup name="CredentialNotifyCard">
  /**
   * 凭证提醒配置卡（凭证管理页"提醒配置"页签）。
   *
   * 通用凭证提醒：临期（expire_time 进入提前量窗口）/刷新失败（last_refresh_status=failed）
   * 两类事件，提醒位置复用推送配置管理中的渠道（pushIds 多选）或飞书应用直发，
   * 模板 string.Template 变量渲染；保存走 PUT /system/credentials/notify-config。
   */
  import { getCurrentInstance, onMounted, ref } from 'vue';
  import { allPushConfig } from '@/api/hrm/push';
  import { getCredentialNotifyConfig, saveCredentialNotifyConfig } from '@/api/system/credential';

  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);
  const templateVariables = ref({});
  const pushOptions = ref([]);

  const sendModeOptions = [
    { label: '推送配置渠道', value: 'push_config' },
    { label: '飞书应用直发', value: 'feishu_app' },
    { label: '两者同时（hybrid）', value: 'hybrid' },
  ];

  const emptyForm = () => ({
    enabled: false,
    expiringEnabled: true,
    refreshFailedEnabled: true,
    expiringAheadHours: 48,
    throttleHours: 24,
    sendMode: 'push_config',
    pushIds: [],
    appChatIds: [],
    appId: '',
    appSecret: '',
    appSecretConfigured: false,
    messageTemplate: '',
  });
  const form = ref(emptyForm());

  const DEFAULT_TEMPLATE =
    '【凭证提醒】$event_label\n凭证：$credential_name\n事件：$event_detail\n时间：$now\n请及时到凭证管理处理。';

  const needPush = () => ['push_config', 'hybrid'].includes(form.value.sendMode);
  const needFeishu = () => ['feishu_app', 'hybrid'].includes(form.value.sendMode);

  const loadConfig = async () => {
    loading.value = true;
    try {
      const [cfgRes, pushRes] = await Promise.all([
        getCredentialNotifyConfig(),
        allPushConfig({ pageNum: 1, pageSize: 500 }),
      ]);
      const payload = cfgRes?.data || {};
      templateVariables.value = payload.templateVariables || {};
      const config = payload.config || {};
      form.value = { ...emptyForm(), ...config };
      // appSecret 不回显，仅保留"已配置"标记
      form.value.appSecret = '';
      form.value.appSecretConfigured = Boolean(config.appSecretConfigured);
      // /hrm/pushManager/all 返回 data 顶层数组（行字段 pushId/name，与工单日志拉取通知配置同款解析）
      const pushRows = pushRes?.data || pushRes?.rows || [];
      pushOptions.value = (Array.isArray(pushRows) ? pushRows : []).map(
        row => ({ label: `${row.name || `推送配置 ${row.pushId}`} [${row.pushId}]`, value: row.pushId })
      );
    } catch (e) {
      proxy.$modal.msgError('加载凭证提醒配置失败');
    } finally {
      loading.value = false;
    }
  };

  const handleSave = async () => {
    if (form.value.enabled) {
      if (needPush() && !(form.value.pushIds || []).length) {
        return proxy.$modal.msgError('发送方式包含推送配置渠道时，必须选择至少一个推送配置');
      }
      if (needFeishu() && (!(form.value.appChatIds || []).length || !form.value.appId?.trim()
        || (!form.value.appSecret?.trim() && !form.value.appSecretConfigured))) {
        return proxy.$modal.msgError('发送方式包含飞书应用直发时，须填写群 chatId 与 appId，appSecret 未配置过时必填');
      }
      if (!form.value.messageTemplate?.trim()) {
        return proxy.$modal.msgError('提醒模板不能为空');
      }
    }
    saving.value = true;
    try {
      await saveCredentialNotifyConfig({ ...form.value });
      proxy.$modal.msgSuccess('保存成功');
      loadConfig();
    } catch (e) {
      proxy.$modal.msgError(e?.message || '保存失败');
    } finally {
      saving.value = false;
    }
  };

  const resetTemplate = () => {
    form.value.messageTemplate = DEFAULT_TEMPLATE;
  };

  onMounted(loadConfig);
</script>

<template>
  <el-card v-loading="loading" shadow="never">
    <template #header>
      <div class="card-header">
        <span>提醒配置（临期 / 刷新失败）</span>
        <el-tag effect="plain">通用凭证提醒：定时任务按此配置推送，节流防轰炸</el-tag>
      </div>
    </template>

    <el-form label-width="150px">
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="提醒总开关">
            <el-switch v-model="form.enabled" inline-prompt active-text="开" inactive-text="关" />
            <span class="form-tip">关闭后提醒任务空跑</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="发送方式">
            <el-select v-model="form.sendMode" class="w100">
              <el-option v-for="opt in sendModeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="临期提醒">
            <el-switch v-model="form.expiringEnabled" />
            <span class="form-tip">expire_time 进入提前量窗口时提醒</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="临期提前量（小时）">
            <el-input-number v-model="form.expiringAheadHours" :min="1" :max="720" :step="12" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="刷新失败提醒">
            <el-switch v-model="form.refreshFailedEnabled" />
            <span class="form-tip">最近刷新状态为失败的凭证提醒</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="节流窗口（小时）">
            <el-input-number v-model="form.throttleHours" :min="1" :max="720" :step="6" />
            <span class="form-tip">同凭证同事件窗口内只发一次</span>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item v-if="needPush()" label="推送位置">
        <el-select v-model="form.pushIds" multiple filterable placeholder="从推送配置管理中选择（多选）" class="w100">
          <el-option v-for="opt in pushOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>
      <template v-if="needFeishu()">
        <el-row :gutter="24">
          <el-col :xs="24" :lg="12">
            <el-form-item label="飞书 appId">
              <el-input v-model="form.appId" placeholder="应用凭证 appId" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-form-item label="飞书 appSecret">
              <el-input
                v-model="form.appSecret"
                type="password"
                :placeholder="form.appSecretConfigured ? '已配置（留空沿用原值）' : '应用凭证 appSecret'"
                clearable
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="接收群 chatId">
          <el-select
            v-model="form.appChatIds"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="输入群 chatId 回车添加（多个）"
            class="w100"
          >
            <el-option v-for="id in form.appChatIds" :key="id" :label="id" :value="id" />
          </el-select>
        </el-form-item>
      </template>
      <el-form-item label="提醒模板">
        <el-input
          v-model="form.messageTemplate"
          type="textarea"
          :rows="5"
          :placeholder="DEFAULT_TEMPLATE"
        />
        <div class="template-actions">
          <el-button link type="primary" size="small" @click="resetTemplate">恢复默认模板</el-button>
        </div>
        <div class="variable-help">
          可用变量：
          <el-tag v-for="(desc, name) in templateVariables" :key="name" size="small" type="info" class="var-tag">
            ${{ name }}
          </el-tag>
          <span class="form-tip">模板用 {{ '$' }}变量 渲染，缺失变量保留原文不报错</span>
        </div>
      </el-form-item>
      <el-form-item>
        <el-button type="success" :loading="saving" @click="handleSave">保存提醒配置</el-button>
      </el-form-item>
    </el-form>
  </el-card>
</template>

<style scoped>
  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .form-tip {
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }
  .w100 {
    width: 100%;
  }
  .template-actions {
    width: 100%;
    margin-top: 4px;
    text-align: right;
  }
  .variable-help {
    width: 100%;
    margin-top: 4px;
    line-height: 1.8;
  }
  .var-tag {
    margin-right: 6px;
  }
</style>
