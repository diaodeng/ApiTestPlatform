<template>
  <div class="verify2fa">
    <el-form ref="verifyRef" :model="verifyForm" :rules="verifyRules" class="verify-form">
      <h3 class="verify-title">二次身份验证</h3>
      <p class="verify-desc">{{ descText }}</p>

      <!-- 未绑定且允许多渠道时展示渠道选择 -->
      <el-form-item v-if="!challenge.boundMethod && selectableMethods.length > 1" prop="method">
        <el-radio-group v-model="verifyForm.method">
          <el-radio-button v-for="m in selectableMethods" :key="m" :value="m">{{ methodLabel(m) }}</el-radio-button>
        </el-radio-group>
      </el-form-item>

      <!-- 恢复码入口 -->
      <el-form-item prop="code">
        <el-input
          v-model="verifyForm.code"
          size="large"
          :placeholder="useRecovery ? '请输入恢复码' : codePlaceholder"
          @keyup.enter="handleVerify"
        >
          <template #prefix>
            <svg-icon :icon-class="useRecovery ? 'el-icon-key' : 'el-icon-lock'"/>
          </template>
        </el-input>
      </el-form-item>

      <el-form-item>
        <el-button
          :loading="loading"
          size="large"
          type="primary"
          style="width: 100%"
          @click.prevent="handleVerify"
        >
          <span v-if="!loading">验证并登录</span>
          <span v-else>验证中...</span>
        </el-button>
      </el-form-item>

      <div class="verify-actions">
        <!-- 邮箱渠道：重发验证码（60秒节流） -->
        <el-button
          v-if="currentMethod === 'email' && !useRecovery"
          link
          type="primary"
          :disabled="resendCooldown > 0"
          @click="handleResend"
        >
          {{ resendCooldown > 0 ? `${resendCooldown}秒后可重发` : '重新发送验证码' }}
        </el-button>
        <el-button link type="info" @click="toggleRecovery">
          {{ useRecovery ? '使用验证码验证' : '使用恢复码验证' }}
        </el-button>
        <el-button link type="info" @click="backToLogin">返回重新登录</el-button>
      </div>
    </el-form>
  </div>
</template>

<script setup name="Verify2fa">
import { get2FALoginChallenge, resend2FALoginCode, verify2FALogin } from '@/api/2fa';
import { remove2FAPendingToken } from '@/utils/auth';

const router = useRouter();
const route = useRoute();
const {proxy} = getCurrentInstance();

const loading = ref(false);
const useRecovery = ref(false);
const resendCooldown = ref(0);
// 挑战信息：绑定渠道/脱敏目标/允许渠道
const challenge = ref({boundMethod: null, targetMasked: null, allowedMethods: [], enforced: false});

const verifyForm = ref({
  method: '',
  code: ''
});

const verifyRules = {
  method: [{required: true, trigger: 'change', message: '请选择验证方式'}],
  code: [{required: true, trigger: 'blur', message: '请输入验证码'}]
};

const methodLabels = {totp: '动态口令', email: '邮箱验证码', sms: '短信', feishu: '飞书', wechat: '微信'};

function methodLabel(m) {
  return methodLabels[m] || m;
}

const selectableMethods = computed(() => {
  // 已绑定固定渠道；未绑定则从管理员允许渠道中选择
  if (challenge.value.boundMethod) {
    return [challenge.value.boundMethod];
  }
  return challenge.value.allowedMethods || [];
});

const currentMethod = computed(() => {
  if (challenge.value.boundMethod) return challenge.value.boundMethod;
  if (selectableMethods.value.length === 1) return selectableMethods.value[0];
  return verifyForm.value.method;
});

const descText = computed(() => {
  if (useRecovery.value) return '请输入一个未使用过的恢复码完成验证';
  if (challenge.value.boundMethod === 'email') {
    return `验证码已发送至 ${challenge.value.targetMasked || '绑定邮箱'}`;
  }
  if (challenge.value.boundMethod === 'totp') return '请输入动态口令应用中的6位验证码';
  if (challenge.value.boundMethod) return '请输入验证码完成验证';
  return '该账号已启用强制二次认证，请选择验证方式完成绑定后登录（可稍后在个人中心管理）';
});

const codePlaceholder = computed(() => {
  if (currentMethod.value === 'totp') return '请输入6位动态口令';
  if (currentMethod.value === 'email') return '请输入邮箱验证码';
  return '请输入验证码';
});

function getChallenge() {
  get2FALoginChallenge().then(res => {
    challenge.value = res.data || {};
    const methods = selectableMethods.value;
    if (methods.length === 1) {
      verifyForm.value.method = methods[0];
    }
  }).catch(() => {
    // 中间态过期等情况：返回登录页重新登录
    proxy.$modal.msgError('登录会话已过期，请重新登录');
    backToLogin();
  });
}

function toggleRecovery() {
  useRecovery.value = !useRecovery.value;
  verifyForm.value.code = '';
}

function backToLogin() {
  remove2FAPendingToken();
  router.push({path: '/login'});
}

function buildRedirect() {
  const redirect = route.query.redirect || '/';
  const otherQueryParams = Object.keys(route.query).reduce((acc, cur) => {
    if (cur !== 'redirect') {
      acc[cur] = route.query[cur];
    }
    return acc;
  }, {});
  return {path: redirect, query: otherQueryParams};
}

function handleVerify() {
  proxy.$refs.verifyRef.validate(valid => {
    if (!valid) return;
    const method = useRecovery.value ? (currentMethod.value || 'totp') : verifyForm.value.method;
    if (!useRecovery.value && !method) {
      proxy.$modal.msgWarning('请选择验证方式');
      return;
    }
    loading.value = true;
    // recovery 标志显式声明恢复码校验路径（恢复码与渠道验证码格式无法可靠区分）
    verify2FALogin({method: method, code: verifyForm.value.code.trim(), recovery: useRecovery.value}).then(res => {
      // 后端返回正式token；前端存储由请求侧完成：这里通过返回的token触发setToken
      loading.value = false;
      const token = res.token;
      if (token) {
        // 与登录成功同构：写入正式token并进入系统
        import('@/store/modules/user').then(({default: useUserStore}) => {
          const userStore = useUserStore();
          userStore.token = token;
          import('@/utils/auth').then(({setToken, remove2FAPendingToken}) => {
            setToken(token);
            remove2FAPendingToken();
            router.push(buildRedirect());
          });
        });
      } else {
        proxy.$modal.msgError('验证响应异常，请重试');
      }
    }).catch(() => {
      loading.value = false;
    });
  });
}

function handleResend() {
  resend2FALoginCode().then(() => {
    proxy.$modal.msgSuccess('验证码已重新发送');
    resendCooldown.value = 60;
    const timer = setInterval(() => {
      resendCooldown.value -= 1;
      if (resendCooldown.value <= 0) {
        clearInterval(timer);
      }
    }, 1000);
  }).catch(() => {});
}

onMounted(() => {
  getChallenge();
});
</script>

<style lang='scss' scoped>
.verify2fa {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 100%;
  background-image: url("../assets/images/login-background.jpg");
  background-size: cover;
}

.verify-form {
  border-radius: 6px;
  background: #ffffff;
  width: 400px;
  padding: 25px 25px 5px 25px;

  .verify-title {
    margin: 0px auto 10px auto;
    text-align: center;
    color: #707070;
  }

  .verify-desc {
    margin: 0px auto 20px auto;
    text-align: center;
    color: #909399;
    font-size: 13px;
  }
}

.verify-actions {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
  flex-wrap: wrap;
}
</style>
