<template>
  <div class="register" :style="loginBackgroundStyle">
    <el-form ref="registerRef" :model="registerForm" :rules="registerRules" class="register-form">
      <div class="title-container">
        <img :src="loginLogoUrl" alt="" style="width: 210px; margin-bottom: 10px; align-self: center;">
        <h3 class="title">{{ brand.brandLoginTitle }}</h3>
      </div>
      <el-form-item prop="username">
        <el-input
          v-model="registerForm.username"
          type="text"
          size="large"
          auto-complete="off"
          :placeholder="$t('misc.register.accountPlaceholder')"
        >
          <template #prefix><svg-icon icon-class="el-icon-user" class="el-input__icon input-icon" /></template>
        </el-input>
      </el-form-item>
      <el-form-item prop="password">
        <el-input
          v-model="registerForm.password"
          type="password"
          size="large"
          auto-complete="off"
          :placeholder="$t('misc.register.passwordPlaceholder')"
          @keyup.enter="handleRegister"
        >
          <template #prefix><svg-icon icon-class="el-icon-lock" class="el-input__icon input-icon" /></template>
        </el-input>
      </el-form-item>
      <el-form-item prop="confirmPassword">
        <el-input
          v-model="registerForm.confirmPassword"
          type="password"
          size="large"
          auto-complete="off"
          :placeholder="$t('misc.register.confirmPasswordPlaceholder')"
          @keyup.enter="handleRegister"
        >
          <template #prefix><svg-icon icon-class="el-icon-lock" class="el-input__icon input-icon" /></template>
        </el-input>
      </el-form-item>
      <el-form-item prop="code" v-if="captchaEnabled">
        <el-input
          size="large"
          v-model="registerForm.code"
          auto-complete="off"
          :placeholder="$t('misc.register.captchaPlaceholder')"
          style="width: 67%"
          @keyup.enter="handleRegister"
        >
          <template #prefix><svg-icon icon-class="el-icon-key" class="el-input__icon input-icon" /></template>
        </el-input>
        <div class="register-code">
          <img :src="codeUrl" @click="getCode" class="register-code-img"/>
        </div>
      </el-form-item>
      <el-form-item style="width:100%;">
        <el-button
          :loading="loading"
          size="large"
          type="primary"
          class="hover-button"
          @click.prevent="handleRegister"
        >
          <span v-if="!loading">{{ $t('misc.register.submitButton') }}</span>
          <span v-else>{{ $t('misc.register.submittingButton') }}</span>
        </el-button>
        <div style="float: right;">
          <router-link class="link-type" :to="'/login'">{{ $t('misc.register.loginLink') }}</router-link>
        </div>
      </el-form-item>
    </el-form>
    <!--  底部  -->
    <div class="el-register-footer">
<!--      <span>Copyright © 2024 insistence.tech All Rights Reserved.</span>-->
    </div>
  </div>
</template>

<script setup>
import { useI18n } from "vue-i18n";
import { ElMessageBox } from "element-plus";
import { getCodeImg, register } from "@/api/login";
import { applyBrand, defaultBrand, resolveBrand, resolveBrandUrl } from "@/utils/brand";

const { t } = useI18n();
const router = useRouter();
const { proxy } = getCurrentInstance();

// 站点品牌展示信息（初始为内置默认值，/captchaImage 返回后按配置覆盖；与登录页同源配置）
const brand = ref(resolveBrand(null));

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

const registerForm = ref({
  username: "",
  password: "",
  confirmPassword: "",
  code: "",
  uuid: ""
});

const equalToPassword = (rule, value, callback) => {
  if (registerForm.value.password !== value) {
    callback(new Error(t("misc.register.passwordMismatch")));
  } else {
    callback();
  }
};

const registerRules = {
  username: [
    { required: true, trigger: "blur", message: t("misc.register.ruleAccount") },
    { min: 2, max: 20, message: t("misc.register.ruleAccountLength"), trigger: "blur" }
  ],
  password: [
    { required: true, trigger: "blur", message: t("misc.register.rulePassword") },
    { min: 5, max: 20, message: t("misc.register.rulePasswordLength"), trigger: "blur" }
  ],
  confirmPassword: [
    { required: true, trigger: "blur", message: t("misc.register.ruleConfirmPassword") },
    { required: true, validator: equalToPassword, trigger: "blur" }
  ],
  code: [{ required: true, trigger: "change", message: t("misc.register.ruleCaptcha") }]
};

const codeUrl = ref("");
const loading = ref(false);
const captchaEnabled = ref(true);

function handleRegister() {
  proxy.$refs.registerRef.validate(valid => {
    if (valid) {
      loading.value = true;
      register(registerForm.value).then(res => {
        const username = registerForm.value.username;
        ElMessageBox.alert(t("misc.register.successAlert", { username }), t("misc.register.successTitle"), {
          dangerouslyUseHTMLString: true,
          type: "success",
        }).then(() => {
          router.push("/login");
        }).catch(() => {});
      }).catch(() => {
        loading.value = false;
        if (captchaEnabled) {
          getCode();
        }
      });
    }
  });
}

function getCode() {
  getCodeImg().then(res => {
    captchaEnabled.value = res.captchaEnabled === undefined ? true : res.captchaEnabled;
    if (captchaEnabled.value) {
      codeUrl.value = "data:image/gif;base64," + res.img;
      registerForm.value.uuid = res.uuid;
    }
    // 应用站点品牌信息：logo/标题/背景回填页面，标签页标题/favicon/加载文案写文档并缓存（与登录页同源配置）
    brand.value = applyBrand(res);
  });
}

getCode();
</script>

<style lang='scss' scoped>
.register {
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

  :deep(input:-webkit-autofill) {
	  box-shadow: 0 0 0 1000px transparent  !important;
	  /* 浏览器记住密码的底色的颜色 */
	  -webkit-text-fill-color: #fff !important;
	  /* 浏览器记住密码的字的颜色 */
	  transition: background-color 300000s ease-in-out 0s;
	  /* 通过延时渲染背景色变相去除背景颜色 */
	}
}
.title {
  margin: 0px auto 30px auto;
  text-align: center;
  color: #fff;
}

.register-form {
  border-radius: 6px;
  //background: #ffffff;
  background: transparent;
  width: 450px;
  padding: 25px 25px 5px 25px;
  .el-input {
    height: 47px;
    input {
      height: 47px;
    }
  }
  .input-icon {
    height: 39px;
    width: 14px;
    margin-left: 0px;
  }
}
.register-tip {
  font-size: 13px;
  text-align: center;
  color: #bfbfbf;
}
.register-code {
  width: 33%;
  height: 47px;
  float: right;
  img {
    cursor: pointer;
    vertical-align: middle;
  }
}
.el-register-footer {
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
}
.register-code-img {
  height: 47px;
  padding-left: 12px;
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
