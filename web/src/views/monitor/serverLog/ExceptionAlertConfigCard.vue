<script setup name="ExceptionAlertConfigCard">
  /**
   * 服务端异常告警配置卡（服务端日志页"异常告警配置"折叠区）。
   *
   * 配置语义（与后端 ExceptionAlertService 同构，完整说明见 web/public/docs/exception-alert.md）：
   * - 总开关默认关；去重窗口内同指纹不重发；告警时段外静默（事件保留）；
   * - 过滤模式 blacklist=全告警但排除 / whitelist=只有白名单内的异常类型才告警；
   * - 渠道复用推送配置（pushIds）与飞书应用直发（appChatIds+凭证），与凭证提醒卡同款三件套；
   * - 电话加急为可选增强：群告警发送成功后按累计发生次数阈值对 openIds 发 urgent_phone；
   * - 保存走 PUT /monitor/exception-alert/config，appSecret 不回显（留空沿用原值）。
   */
  import { getCurrentInstance, onMounted, ref } from 'vue';
  import { allPushConfig } from '@/api/hrm/push';
  import { getExceptionAlertConfig, saveExceptionAlertConfig } from '@/api/monitor/exceptionAlert';

  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);
  const pushOptions = ref([]);

  const sendModeOptions = [
    { label: '推送配置渠道', value: 'push_config' },
    { label: '飞书应用直发', value: 'feishu_app' },
    { label: '两者同时（hybrid）', value: 'hybrid' },
  ];
  const filterModeOptions = [
    { label: '黑名单模式（全告警，排除以下类型/模块）', value: 'blacklist' },
    { label: '白名单模式（只告警以下异常类型）', value: 'whitelist' },
  ];

  const emptyForm = () => ({
    enabled: false,
    filterMode: 'blacklist',
    errorTypeBlacklist: [],
    errorTypeWhitelist: [],
    moduleBlacklist: [],
    dedupWindowMinutes: 30,
    alertStartHour: 0,
    alertEndHour: 24,
    sendMode: 'push_config',
    pushIds: [],
    appChatIds: [],
    appId: '',
    appSecret: '',
    appSecretConfigured: false,
    phoneUrgent: { enabled: false, openIds: [], occurThreshold: 1 },
  });
  const form = ref(emptyForm());

  const needPush = () => ['push_config', 'hybrid'].includes(form.value.sendMode);
  const needFeishu = () => ['feishu_app', 'hybrid'].includes(form.value.sendMode);
  const isWhitelist = () => form.value.filterMode === 'whitelist';

  const loadConfig = async () => {
    loading.value = true;
    try {
      const [cfgRes, pushRes] = await Promise.all([
        getExceptionAlertConfig(),
        allPushConfig({ pageNum: 1, pageSize: 500 }),
      ]);
      const config = cfgRes?.data?.config || {};
      const phone = { ...emptyForm().phoneUrgent, ...(config.phoneUrgent || {}) };
      form.value = { ...emptyForm(), ...config, phoneUrgent: phone };
      // appSecret 不回显，仅保留"已配置"标记（与凭证提醒卡同款）
      form.value.appSecret = '';
      form.value.appSecretConfigured = Boolean(config.appSecretConfigured);
      // /hrm/pushManager/all 返回 data 顶层数组（行字段 pushId/name）
      const pushRows = pushRes?.data || pushRes?.rows || [];
      pushOptions.value = (Array.isArray(pushRows) ? pushRows : []).map(
        row => ({ label: `${row.name || `推送配置 ${row.pushId}`} [${row.pushId}]`, value: row.pushId })
      );
    } catch (e) {
      proxy.$modal.msgError('加载异常告警配置失败');
    } finally {
      loading.value = false;
    }
  };

  const handleSave = async () => {
    const f = form.value;
    const hourErr = `告警时段开始须为 0~23、结束须为 1~24 的整数小时，且开始小于结束`;
    if (!Number.isInteger(f.alertStartHour) || f.alertStartHour < 0 || f.alertStartHour > 23) {
      return proxy.$modal.msgError(hourErr);
    }
    if (!Number.isInteger(f.alertEndHour) || f.alertEndHour < 1 || f.alertEndHour > 24) {
      return proxy.$modal.msgError(hourErr);
    }
    if (f.alertStartHour >= f.alertEndHour) {
      return proxy.$modal.msgError('告警时段开始小时必须小于结束小时');
    }
    if (isWhitelist() && f.enabled && !(f.errorTypeWhitelist || []).length) {
      return proxy.$modal.msgError('白名单模式下必须至少配置一个异常类型，否则所有异常都不会告警');
    }
    if (f.enabled) {
      if (needPush() && !(f.pushIds || []).length) {
        return proxy.$modal.msgError('发送方式包含推送配置渠道时，必须选择至少一个推送配置');
      }
      if (needFeishu() && (!(f.appChatIds || []).length || !f.appId?.trim())) {
        return proxy.$modal.msgError('发送方式包含飞书应用直发时，须填写群 chatId 与 appId');
      }
      if (f.phoneUrgent?.enabled) {
        if (!(f.phoneUrgent.openIds || []).length) {
          return proxy.$modal.msgError('启用电话加急时必须配置目标人员 openId 列表');
        }
        if (!needFeishu()) {
          return proxy.$modal.msgError('电话加急依赖飞书应用渠道，发送方式必须包含飞书应用直发');
        }
        if (!f.appSecret?.trim() && !f.appSecretConfigured) {
          return proxy.$modal.msgError('启用电话加急时 appSecret 未配置过必须填写');
        }
      }
    }
    saving.value = true;
    try {
      await saveExceptionAlertConfig({ ...f });
      proxy.$modal.msgSuccess('保存成功');
      loadConfig();
    } catch (e) {
      proxy.$modal.msgError(e?.message || '保存失败');
    } finally {
      saving.value = false;
    }
  };

  onMounted(loadConfig);
</script>

<template>
  <el-card v-loading="loading" shadow="never">
    <template #header>
      <div class="card-header">
        <span>异常告警配置</span>
        <el-tag effect="plain" size="small">接口 500 / 定时任务失败自动聚合告警，默认关闭</el-tag>
      </div>
    </template>

    <el-form label-width="170px">
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item label="告警总开关">
            <el-switch v-model="form.enabled" inline-prompt active-text="开" inactive-text="关" />
            <span class="form-tip">默认关闭；开启后扫描任务按此配置发送告警</span>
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
          <el-form-item label="去重窗口（分钟）">
            <el-input-number v-model="form.dedupWindowMinutes" :min="1" :max="1440" :step="10" />
            <span class="form-tip">同指纹窗口内不重复告警</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item label="告警时段（小时）">
            <div class="hour-range">
              <el-input-number v-model="form.alertStartHour" :min="0" :max="23" :step="1" controls-position="right" />
              <span class="hour-sep">至</span>
              <el-input-number v-model="form.alertEndHour" :min="1" :max="24" :step="1" controls-position="right" />
              <span class="form-tip">如 9~18 表示 9:00~17:59 告警；0~24 全天；时段外静默（事件保留）</span>
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="过滤模式">
        <el-radio-group v-model="form.filterMode">
          <el-radio-button v-for="opt in filterModeOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item v-if="isWhitelist()" label="异常类型白名单">
        <el-select
          v-model="form.errorTypeWhitelist"
          multiple
          filterable
          allow-create
          default-first-option
          placeholder="输入异常类型名回车添加（如 ConnectionError），空白名单=全不告警"
          class="w100"
        >
          <el-option v-for="item in form.errorTypeWhitelist" :key="item" :label="item" :value="item" />
        </el-select>
        <span class="form-tip">精确匹配异常类型名；可在告警卡片或 error_type 列查看具体名称</span>
      </el-form-item>
      <template v-else>
        <el-form-item label="异常类型黑名单">
          <el-select
            v-model="form.errorTypeBlacklist"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="输入要排除的异常类型名回车添加（如 RequestValidationError）"
            class="w100"
          >
            <el-option v-for="item in form.errorTypeBlacklist" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item label="模块黑名单">
          <el-select
            v-model="form.moduleBlacklist"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="输入要排除的模块前缀回车添加（如 module_task.scheduler_test.）"
            class="w100"
          >
            <el-option v-for="item in form.moduleBlacklist" :key="item" :label="item" :value="item" />
          </el-select>
          <span class="form-tip">前缀匹配来源模块；接口异常模块为 api，任务异常模块为任务键</span>
        </el-form-item>
      </template>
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
      <el-form-item label="电话加急">
        <el-switch v-model="form.phoneUrgent.enabled" :disabled="!needFeishu()" />
        <span class="form-tip">
          达到阈值时对指定人员发起飞书电话加急（需应用具备 im:message:urgent_phone 权限；群告警已发成功才尝试）
        </span>
      </el-form-item>
      <template v-if="form.phoneUrgent.enabled">
        <el-form-item label="加急目标（openId）">
          <el-select
            v-model="form.phoneUrgent.openIds"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="输入人员飞书 openId 回车添加（ou_ 开头）"
            class="w100"
          >
            <el-option v-for="id in form.phoneUrgent.openIds" :key="id" :label="id" :value="id" />
          </el-select>
        </el-form-item>
        <el-form-item label="电话加急阈值（次）">
          <el-input-number v-model="form.phoneUrgent.occurThreshold" :min="1" :max="100000" :step="1" />
          <span class="form-tip">指纹累计发生次数达到该值才电话；建议 >1 避免偶发异常电话轰炸</span>
        </el-form-item>
      </template>
      <el-form-item>
        <el-button type="success" :loading="saving" @click="handleSave">保存告警配置</el-button>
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
  .hour-range {
    width: 100%;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
  }
  .hour-sep {
    margin: 0 4px;
  }
</style>
