<template>
  <div class="login" :style="loginBackgroundStyle">
    <el-form ref="loginRef" :model="loginForm" :rules="loginRules" class="login-form">
      <div class="title-container">
        <img :src="loginLogoUrl" alt="" style="width: 210px; margin-bottom: 10px">
        <h3 class="title">{{ brand.brandLoginTitle }}</h3>
      </div>
      <!--  登录方式选择视图：默认展示，选择账密后切换到表单视图  -->
      <template v-if="loginMethodView">
        <div class="method-list">
          <button class="method-btn" type="button" @click="loginMethodView = false">
            <svg-icon icon-class="el-icon-user" class="method-icon"/>
            <span class="method-label">{{ $t('login.accountLogin') }}</span>
            <svg-icon icon-class="el-icon-arrow-right" class="method-arrow"/>
          </button>
          <button
              v-for="item in oauthProviders"
              :key="item.provider"
              class="method-btn"
              type="button"
              :disabled="oauthLoading"
              @click="handleOauthLogin(item)"
          >
            <svg-icon v-if="item.provider === 'wecom'" icon-class="wechat" class="method-icon"/>
            <svg-icon v-else-if="item.provider === 'feishu'" icon-class="feishu" class="method-icon"/>
            <span v-else class="method-icon method-icon-text">{{ item.name.slice(0, 1) }}</span>
            <span class="method-label">{{ item.name }}{{ $t('login.loginSuffix') }}</span>
            <svg-icon icon-class="el-icon-arrow-right" class="method-arrow"/>
          </button>
        </div>
      </template>
      <!--  账密登录表单视图：从登录方式选择进入，可返回选择页  -->
      <template v-else>
        <el-form-item prop="username">
        <el-input
            v-model="loginForm.username"
            type="text"
            size="large"
            auto-complete="off"
            :placeholder="$t('login.username')"
            :style="{background: 'transparent'}"
        >
          <template #prefix>
            <svg-icon icon-class="el-icon-user" class="el-input__icon input-icon"/>
          </template>
        </el-input>
      </el-form-item>
      <el-form-item prop="password">
        <el-input
            v-model="loginForm.password"
            type="password"
            size="large"
            auto-complete="off"
            :placeholder="$t('login.password')"
            @keyup.enter="handleLogin"
        >
          <template #prefix>
            <svg-icon icon-class="el-icon-lock" class="el-input__icon input-icon"/>
          </template>
        </el-input>
      </el-form-item>
      <el-form-item prop="code" v-if="captchaEnabled">
        <el-input
            v-model="loginForm.code"
            size="large"
            auto-complete="off"
            :placeholder="$t('login.captcha')"
            style="width: 67%"
            @keyup.enter="handleLogin"
        >
          <template #prefix>
            <svg-icon icon-class="el-icon-key" class="el-input__icon input-icon"/>
          </template>
        </el-input>
        <div class="login-code">
          <img :src="codeUrl" @click="getCode" class="login-code-img"/>
        </div>
      </el-form-item>
      <div style="display: flex;">
        <el-checkbox v-model="loginForm.rememberMe" style="margin:0px 0px 25px 0px;">{{ $t('login.rememberMe') }}</el-checkbox>
        <div style="flex-grow: 1"></div>
        <div style="margin:0px 0px 25px 0px;" v-if="register" class="register-link">
          <router-link class="link-type" :to="'/register'">{{ $t('login.registerNow') }}</router-link>
        </div>
      </div>
      <el-form-item style="width:100%;">
        <el-button class="hover-button"
                   :loading="loading"
                   size="large"
                   type="primary"
                   @click.prevent="handleLogin"
        >
          <span v-if="!loading">{{ $t('login.login') }}</span>
          <span v-else>{{ $t('login.logining') }}</span>
        </el-button>
      </el-form-item>
      <div class="back-to-methods" @click="loginMethodView = true">
        <svg-icon icon-class="el-icon-arrow-left" class="back-icon"/>
        <span>{{ $t('login.otherMethods') }}</span>
      </div>
      </template>
    </el-form>
    <!--  底部：版权文案与 ICP 备案号（配置为空时不渲染对应内容；备案号按合规要求链接至工信部备案网站）  -->
    <div class="el-login-footer">
      <span v-if="copyrightText">{{ copyrightText }}</span>
      <template v-if="icpNumber">
        <span v-if="copyrightText" class="footer-divider">|</span>
        <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener nofollow" class="beian-link">{{ icpNumber }}</a>
      </template>
    </div>
  </div>
</template>

<script setup>
import {getCodeImg} from "@/api/login";
import {getOauthAuthUrl, getOauthProviders, loginByLark} from "@/api/oauth";
import {clearAutoRedirectMark} from "@/utils/oauthAutoLogin";
import {setToken} from '@/utils/auth';
import Cookies from "js-cookie";
import {encrypt, decrypt} from "@/utils/jsencrypt";
import useUserStore from '@/store/modules/user'
import {applyBrand, defaultBrand, resolveBrand, resolveBrandUrl} from '@/utils/brand'
import {useI18n} from "vue-i18n";

const {t} = useI18n();

const userStore = useUserStore()
const route = useRoute();
const router = useRouter();
const {proxy} = getCurrentInstance();

// 站点品牌展示信息（初始为内置默认值，/captchaImage 返回后按配置覆盖）
const brand = ref(resolveBrand(null));

const loginForm = ref({
  username: "",
  password: "",
  rememberMe: false,
  code: "",
  uuid: ""
});

const loginRules = {
  username: [{required: true, trigger: "blur", message: () => t("login.usernameRule")}],
  password: [{required: true, trigger: "blur", message: () => t("login.passwordRule")}],
  code: [{required: true, trigger: "change", message: () => t("login.captchaRule")}]
};

const codeUrl = ref("");
const loading = ref(false);
// 验证码开关
const captchaEnabled = ref(true);
// 注册开关
const register = ref(false);
// 站点备案展示信息（来自 /captchaImage，配置为空时不渲染对应内容）
const icpNumber = ref("");
const copyrightText = ref("");
const redirect = ref(undefined);

// 三方登录渠道列表（来自 /oauth/providers，仅展示后端启用的渠道；登录方式跳转不受 redirect 影响）
const oauthProviders = ref([]);
const oauthLoading = ref(false);
// 登录页视图状态：true=登录方式选择（默认，账密+三方渠道一并列出）；false=账密登录表单
const loginMethodView = ref(true);

// 登录页 logo 最终地址：配置为站内相对路径时补 BASE_API 前缀，内置默认资源原样返回
const loginLogoUrl = computed(() => resolveBrandUrl(brand.value.brandLoginLogo, defaultBrand.brandLoginLogo));

// 登录页背景图样式：未配置（空串）时返回空对象，走 SCSS 内置默认背景；配置后按配置地址覆盖
const loginBackgroundStyle = computed(() => {
  const url = brand.value.brandLoginBackground;
  if (!url || url === defaultBrand.brandLoginBackground) {
    return {};
  }
  return { backgroundImage: `url("${resolveBrandUrl(url)}")` };
});

watch(route, (newRoute) => {
  redirect.value = newRoute.query && newRoute.query.redirect;
}, {immediate: true});

// 三方登录回跳暂存：三方授权会整页跳转到固定 redirect_uri，原页面的 redirect 参数
// 无法通过 URL 带回（回调 URL 由后端配置固定）。这里在跳授权前把 redirect 存入
// sessionStorage（会话级、跨整页跳转存活），登录成功后优先消费；未消费时登录前清理，
// 避免残留影响下一次普通登录。
const OAUTH_REDIRECT_STORAGE_KEY = 'oauth_pending_redirect';

function stashRedirectForOauth() {
  const target = String(redirect.value || '');
  if (target && target !== '/') {
    try {
      sessionStorage.setItem(OAUTH_REDIRECT_STORAGE_KEY, target);
    } catch (e) { /* 存储不可用时忽略，回跳退化为进首页 */ }
  }
}

function consumeStashedRedirect() {
  let stashed = '';
  try {
    stashed = String(sessionStorage.getItem(OAUTH_REDIRECT_STORAGE_KEY) || '');
    sessionStorage.removeItem(OAUTH_REDIRECT_STORAGE_KEY);
  } catch (e) { /* 存储不可用时返回空 */ }
  return stashed;
}

function handleLogin() {
  proxy.$refs.loginRef.validate(valid => {
    if (valid) {
      loading.value = true;
      // 勾选了需要记住密码设置在 cookie 中设置记住用户名和密码
      if (loginForm.value.rememberMe) {
        Cookies.set("username", loginForm.value.username, {expires: 30});
        Cookies.set("password", encrypt(loginForm.value.password), {expires: 30});
        Cookies.set("rememberMe", loginForm.value.rememberMe, {expires: 30});
      } else {
        // 否则移除
        Cookies.remove("username");
        Cookies.remove("password");
        Cookies.remove("rememberMe");
      }
      // 调用action的登录方法
      userStore.login(loginForm.value).then(res => {
        const query = route.query;
        const otherQueryParams = Object.keys(query).reduce((acc, cur) => {
          if (cur !== "redirect") {
            acc[cur] = query[cur];
          }
          return acc;
        }, {});
        // 需要二次认证：携带原redirect跳转验证页，验证通过后回跳
        if (res && res.requires2fa) {
          router.push({path: "/verify2fa", query: {...otherQueryParams, redirect: redirect.value || "/"}});
          return;
        }
        // 回跳优先级：URL redirect 参数 > 三方授权前暂存的 redirect > 首页
        const stashedRedirect = consumeStashedRedirect();
        // 登录成功清除自动发起标记：后续会话 token 过期时守卫可再次自动发起授权
        clearAutoRedirectMark();
        router.push({path: redirect.value || stashedRedirect || "/", query: otherQueryParams});
      }).catch(() => {
        loading.value = false;
        // 重新获取验证码
        if (captchaEnabled.value) {
          getCode();
        }
      });
    }
  });
}

function getCode() {
  getCodeImg().then(res => {
    captchaEnabled.value = res.captchaEnabled === undefined ? true : res.captchaEnabled;
    register.value = res.registerEnabled === undefined ? false : res.registerEnabled;
    // 回填站点备案展示信息（未配置为空串，页脚对应内容不渲染）
    icpNumber.value = res.icpNumber || "";
    copyrightText.value = res.copyrightText || "";
    // 应用站点品牌信息：logo/标题/背景回填页面，标签页标题/favicon/加载文案写文档并缓存
    brand.value = applyBrand(res);
    if (captchaEnabled.value) {
      // codeUrl.value = "data:image/gif;base64," + res.img;
      codeUrl.value = "data:image/svg+xml;base64," + res.img;
      loginForm.value.uuid = res.uuid;
    }
  });
}

function getCookie() {
  const username = Cookies.get("username");
  const password = Cookies.get("password");
  const rememberMe = Cookies.get("rememberMe");
  loginForm.value = {
    username: username === undefined ? loginForm.value.username : username,
    password: password === undefined ? loginForm.value.password : decrypt(password),
    rememberMe: rememberMe === undefined ? false : Boolean(rememberMe)
  };
}

// 获取登录页可展示的三方登录渠道（接口失败静默，不影响账号登录）
function getOauthProviderList() {
  getOauthProviders().then(res => {
    oauthProviders.value = (res.providers || []).filter(item => item.enabled);
  }).catch(() => {
    oauthProviders.value = [];
  });
}

// 三方登录：向服务端取授权跳转地址（后端生成一次性state，并把原目标页随state暂存）后整页跳转扫码页
function handleOauthLogin(item) {
  oauthLoading.value = true;
  // 跳授权前暂存 redirect：state 为主通道（后端存 Redis），sessionStorage 仅作兜底
  stashRedirectForOauth();
  getOauthAuthUrl(item.provider, redirect.value).then(res => {
    if (res.authUrl) {
      window.location.href = res.authUrl;
    }
  }).catch(() => {
    oauthLoading.value = false;
    // 授权跳转未发生，清理暂存避免残留
    consumeStashedRedirect();
  });
}

// 飞书客户端内免登：飞书 webview 打开平台主页时 URL 会自动注入一次性免登码 code（无 state），
// 检测到「UA 为飞书 + 带 code」时先尝试免登，成功直接进系统；失败静默停留账号登录页（不弹错）
function tryLarkAutoLogin() {
  const ua = navigator.userAgent || '';
  const isLarkWebview = /lark/i.test(ua);
  const authCode = String(route.query.code || '');
  const hasState = !!route.query.state;
  if (!isLarkWebview || !authCode || hasState) {
    return;
  }
  loginByLark({provider: 'feishu', code: authCode}).then(res => {
    if (res.token) {
      setToken(res.token);
      // 免登成功同样清除自动发起标记（与账密/扫码登录成功同口径）
      clearAutoRedirectMark();
      // 回跳优先级：URL redirect 参数 > 三方授权前暂存的 redirect > 首页
      const stashedRedirect = consumeStashedRedirect();
      router.replace(redirect.value || stashedRedirect || '/');
    }
  }).catch(() => {
    // 免登失败（code过期/未开通/账号未匹配等）：静默降级为账号登录，文案不打扰用户
    // 失败时不清暂存：用户改走账密或扫码登录成功后仍可续接回跳
  });
}

getOauthProviderList();
getCode();
getCookie();
tryLarkAutoLogin();
</script>

<style lang='scss' scoped>

.login {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 100%;
  background-image: url("../assets/images/login-background.jpg");
  background-size: cover;

  :deep(.el-input__inner) {
    background: transparent !important;
    color: #ffffff;
  }

  :deep(.el-input__wrapper) {
    background: transparent !important;
    color: #454545;
    box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.1);
  }

  .register-link {
    padding-top: 9px;
    font-size: 13px;
  }

  // 登录方式选择视图：账密 + 三方渠道统一列表（后端启用渠道动态展示）
  .method-list {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .method-btn {
    display: flex;
    align-items: center;
    width: 100%;
    height: 47px;
    padding: 0 16px;
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 5px;
    background: transparent;
    color: #fff;
    cursor: pointer;
    font-size: 15px;
    transition: border-color 0.2s, background-color 0.2s;

    &:hover:not(:disabled) {
      border-color: rgba(255, 255, 255, 0.5);
      background: rgba(255, 255, 255, 0.06);
    }

    &:disabled {
      opacity: 0.5;
      cursor: not-allowed;
    }

    .method-icon {
      width: 22px;
      height: 22px;
      margin-right: 12px;
      font-size: 20px;
      flex-shrink: 0;

      // 未知渠道的文字占位（渠道名首字）
      &-text {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-size: 15px;
      }
    }

    .method-label {
      flex: 1;
      text-align: left;
    }

    .method-arrow {
      width: 14px;
      height: 14px;
      opacity: 0.6;
    }
  }

  // 账密表单视图底部：返回登录方式选择
  .back-to-methods {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    margin: 4px 0 10px 0;
    font-size: 13px;
    color: rgba(255, 255, 255, 0.7);
    cursor: pointer;
    user-select: none;

    &:hover {
      color: #fff;
    }

    .back-icon {
      width: 13px;
      height: 13px;
    }
  }
  :deep(input:-webkit-autofill) {
	  box-shadow: 0 0 0 1000px transparent  !important;
	  /* 浏览器记住密码的底色的颜色 */
	  -webkit-text-fill-color: #fff !important;
	  /* 浏览器记住密码的字的颜色 */
	  transition: background-color 300000s ease-in-out 0s;
	  /* 通过延时渲染背景色变相去除背景颜色 */
	}
}

.hover-button:hover, .hover-button:focus {
  color: #ffffff;
  background: #5c5c59;
  border-color: #5c5c59;
}

.hover-button {
  width: 100%;
  background: #333330;
  border-color: #333330;

}


.login-form {
  border-radius: 6px;
  background: transparent;
  width: 450px;
  padding: 25px 25px 5px 25px;
  border: 0;

  .el-input {
    height: 47px;
    background: transparent !important;

    input {
      background: transparent;
      border: 0;
      -webkit-appearance: none;
      border-radius: 0;
      padding: 12px 5px 12px 15px;
      color: #fff;
      height: 47px;
      caret-color: #fff;
    }

    div.el-input__wrapper {
      background: transparent !important;
    }
  }
}

.input-icon {
  height: 39px;
  width: 14px;
  margin-left: 0px;
}


.el-form-item {
  border: 1px solid rgba(255, 255, 255, 0.1);
  //background: rgba(0, 0, 0, 0.1);
  border-radius: 5px;
  color: #454545;
}

.login-tip {
  font-size: 13px;
  text-align: center;
  color: #bfbfbf;
}

.login-code {
  width: 33%;
  height: 47px;
  float: right;
  align-content: center;

  img {
    cursor: pointer;
    vertical-align: middle;
  }
}

.el-login-footer {
  height: 40px;
  line-height: 40px;
  position: fixed;
  bottom: 0;
  width: 100%;
  text-align: center;
  color: #fff;
  font-family: Arial;
  font-size: 12px;
  letter-spacing: 1px;

  .footer-divider {
    margin: 0 8px;
    opacity: 0.6;
  }

  .beian-link {
    color: #fff;
    text-decoration: none;

    &:hover {
      text-decoration: underline;
    }
  }
}

.login-code-img {
  height: 47px;
  padding-left: 5px;
}

.title-container {
  text-align: center;

  .title {
    font-size: 30px;
    color: #fff;
    margin: 10px auto 40px 10px;
    text-align: center;
    font-weight: bold;
  }
}
</style>
