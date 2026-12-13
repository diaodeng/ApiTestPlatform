<template>
  <div class="app-container">
    <el-alert
      type="info"
      :closable="false"
      show-icon
      :title="$t('sysAdmin.globalConfig.pageAlert')"
      style="margin-bottom: 16px"
    />

    <el-row :gutter="16">
      <!-- 登录与账号 -->
      <el-col :span="12">
        <el-card shadow="never" :header="$t('sysAdmin.globalConfig.loginAccountSection')">
          <el-form label-width="150px">
            <el-form-item :label="$t('sysAdmin.globalConfig.captcha')">
              <el-switch v-model="form.captchaEnabled" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.captchaTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.registerUser')">
              <el-switch v-model="form.registerUser" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.registerUserTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.sameTimeLogin')">
              <el-switch v-model="form.sameTimeLogin" />
              <div class="config-tip">
                {{ $t('sysAdmin.globalConfig.sameTimeLoginTip') }}
              </div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.ipLocation')">
              <el-switch v-model="form.ipLocationQuery" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.ipLocationTip') }}</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <!-- 跨域配置 -->
      <el-col :span="12">
        <el-card shadow="never" :header="$t('sysAdmin.globalConfig.corsSection')">
          <el-form label-width="150px">
            <el-form-item :label="$t('sysAdmin.globalConfig.corsOrigins')">
              <el-input
                v-model="corsOriginsText"
                type="textarea"
                :rows="6"
                :placeholder="$t('sysAdmin.globalConfig.corsOriginsPlaceholder')"
              />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.corsOriginsTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.corsRegex')">
              <el-input
                v-model="form.corsOriginRegex"
                :placeholder="$t('sysAdmin.globalConfig.corsRegexPlaceholder')"
              />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.corsRegexTip') }}</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" style="margin-top: 16px">
      <!-- 注册与账号初始化 -->
      <el-col :span="12">
        <el-card shadow="never" :header="$t('sysAdmin.globalConfig.registerInitSection')">
          <el-form label-width="150px">
            <el-form-item :label="$t('sysAdmin.globalConfig.registerDeptId')">
              <el-input v-model="form.registerDefaultDeptId" :placeholder="$t('sysAdmin.globalConfig.registerDeptIdPlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.registerDeptIdTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.registerRoleIds')">
              <el-input v-model="form.registerDefaultRoleIds" :placeholder="$t('sysAdmin.globalConfig.registerRoleIdsPlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.registerRoleIdsTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.registerPostIds')">
              <el-input v-model="form.registerDefaultPostIds" :placeholder="$t('sysAdmin.globalConfig.registerPostIdsPlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.registerPostIdsTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.loginBlackIp')">
              <el-input
                v-model="form.loginBlackIpList"
                type="textarea"
                :rows="3"
                :placeholder="$t('sysAdmin.globalConfig.loginBlackIpPlaceholder')"
              />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.loginBlackIpTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.userInitPassword')">
              <el-input v-model="form.userInitPassword" :placeholder="$t('sysAdmin.globalConfig.userInitPasswordPlaceholder')" clearable show-password />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.userInitPasswordTip') }}</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <!-- 站点展示（备案信息） -->
      <el-col :span="12">
        <el-card shadow="never" :header="$t('sysAdmin.globalConfig.siteSection')">
          <el-form label-width="150px">
            <el-form-item :label="$t('sysAdmin.globalConfig.copyrightText')">
              <el-input v-model="form.copyrightText" :placeholder="$t('sysAdmin.globalConfig.copyrightTextPlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.copyrightTextTip') }}</div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.icpNumber')">
              <el-input v-model="form.icpNumber" :placeholder="$t('sysAdmin.globalConfig.icpNumberPlaceholder')" clearable />
              <div class="config-tip">
                {{ $t('sysAdmin.globalConfig.icpNumberTip') }}
              </div>
            </el-form-item>
            <el-form-item :label="$t('sysAdmin.globalConfig.layoutIcpVisible')">
              <el-switch v-model="form.layoutIcpVisible" />
              <div class="config-tip">
                {{ $t('sysAdmin.globalConfig.layoutIcpVisibleTip') }}
              </div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>
    </el-row>

    <!-- 站点品牌展示：logo/背景图/文案/标签页/favicon/加载文案，未配置时前端回退内置默认资源 -->
    <!-- flex-shrink:0 必须保留：app-container 是全局 flex 纵向容器，el-card 默认 overflow:hidden 会被 flex 压缩裁剪内容 -->
    <el-card shadow="never" :header="$t('sysAdmin.globalConfig.brandSection')" style="margin-top: 16px; flex-shrink: 0">
      <el-form label-width="150px">
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandLoginLogo')">
              <image-upload v-model="form.brandLoginLogo" :limit="1" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandLoginLogoTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandLoginBackground')">
              <image-upload v-model="form.brandLoginBackground" :limit="1" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandLoginBackgroundTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandFavicon')">
              <image-upload v-model="form.brandFavicon" :limit="1" :file-type="['ico', 'png']" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandFaviconTip') }}</div>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandSidebarLogo')">
              <image-upload v-model="form.brandSidebarLogo" :limit="1" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandSidebarLogoTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandSidebarLogoCollapsed')">
              <image-upload v-model="form.brandSidebarLogoCollapsed" :limit="1" />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandSidebarLogoCollapsedTip') }}</div>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandLoginTitle')">
              <el-input v-model="form.brandLoginTitle" :placeholder="$t('sysAdmin.globalConfig.brandLoginTitlePlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandLoginTitleTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandPageTitle')">
              <el-input v-model="form.brandPageTitle" :placeholder="$t('sysAdmin.globalConfig.brandPageTitlePlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandPageTitleTip') }}</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('sysAdmin.globalConfig.brandLoadingText')">
              <el-input v-model="form.brandLoadingText" :placeholder="$t('sysAdmin.globalConfig.brandLoadingTextPlaceholder')" clearable />
              <div class="config-tip">{{ $t('sysAdmin.globalConfig.brandLoadingTextTip') }}</div>
            </el-form-item>
          </el-col>
        </el-row>
        <div class="config-tip" style="margin-left: 150px">
          {{ $t('sysAdmin.globalConfig.brandOverallTip') }}
        </div>
      </el-form>
    </el-card>

    <div style="margin-top: 16px">
      <el-button type="primary" :loading="saving" v-hasPermi="['system:globalConfig:edit']" @click="handleSave">
        {{ $t('sysAdmin.oauth.saveConfig') }}
      </el-button>
      <el-button @click="getConfig">{{ $t('sysAdmin.common.reset') }}</el-button>
    </div>
  </div>
</template>

<script setup name="GlobalConfig">
/**
 * 全局系统配置页（系统管理-系统配置）。
 * 维护跨域、验证码、同时登录、IP 归属地等全局开关：
 * - 数据落 sys_config 表（键见 GlobalConfigKey：sys.global.* / sys.account.*），
 *   保存后刷新 Redis 缓存，各读取点热生效（跨域中间件进程内 30 秒收敛）；
 * - 读取返回的是「当前生效值」（数据库配置优先，未配置回退环境变量），
 *   因此表单初值即当前实际行为，保存前无需区分来源。
 */
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { getGlobalConfig, saveGlobalConfig } from '@/api/system/globalConfig'

const { t } = useI18n()
const loading = ref(false)
const saving = ref(false)

/** 表单数据（与后端 GlobalConfigModel camelCase 字段一致） */
const form = ref({
  captchaEnabled: true,
  registerUser: false,
  sameTimeLogin: true,
  ipLocationQuery: true,
  corsOriginRegex: '',
  registerDefaultDeptId: '',
  registerDefaultRoleIds: '',
  registerDefaultPostIds: '',
  loginBlackIpList: '',
  userInitPassword: '',
  copyrightText: '',
  icpNumber: '',
  layoutIcpVisible: false,
  // 站点品牌展示项（图片项存上传后的访问地址，文案项存文本；空串=未配置=前端回退内置默认）
  brandLoginLogo: '',
  brandLoginTitle: '',
  brandLoginBackground: '',
  brandSidebarLogo: '',
  brandSidebarLogoCollapsed: '',
  brandPageTitle: '',
  brandFavicon: '',
  brandLoadingText: ''
})

/** 来源白名单编辑态（textarea 每行一个） */
const corsOriginsText = ref('')

/** 拉取当前生效配置并回填表单 */
async function getConfig() {
  loading.value = true
  try {
    const res = await getGlobalConfig()
    const data = res.data || {}
    form.value.captchaEnabled = !!data.captchaEnabled
    form.value.registerUser = !!data.registerUser
    form.value.sameTimeLogin = !!data.sameTimeLogin
    form.value.ipLocationQuery = !!data.ipLocationQuery
    form.value.corsOriginRegex = data.corsOriginRegex || ''
    form.value.registerDefaultDeptId = data.registerDefaultDeptId ?? ''
    form.value.registerDefaultRoleIds = data.registerDefaultRoleIds ?? ''
    form.value.registerDefaultPostIds = data.registerDefaultPostIds ?? ''
    form.value.loginBlackIpList = data.loginBlackIpList ?? ''
    form.value.userInitPassword = data.userInitPassword ?? ''
    form.value.copyrightText = data.copyrightText ?? ''
    form.value.icpNumber = data.icpNumber ?? ''
    form.value.layoutIcpVisible = data.layoutIcpVisible === true
    // 站点品牌展示项回填（未配置为空串，页面上显示为留空即默认）
    form.value.brandLoginLogo = data.brandLoginLogo ?? ''
    form.value.brandLoginTitle = data.brandLoginTitle ?? ''
    form.value.brandLoginBackground = data.brandLoginBackground ?? ''
    form.value.brandSidebarLogo = data.brandSidebarLogo ?? ''
    form.value.brandSidebarLogoCollapsed = data.brandSidebarLogoCollapsed ?? ''
    form.value.brandPageTitle = data.brandPageTitle ?? ''
    form.value.brandFavicon = data.brandFavicon ?? ''
    form.value.brandLoadingText = data.brandLoadingText ?? ''
    corsOriginsText.value = Array.isArray(data.corsOrigins) ? data.corsOrigins.join('\n') : ''
  } finally {
    loading.value = false
  }
}

/** 保存：来源白名单按行拆分去空行，空字符串字段不提交（保持后端不修改该项语义） */
async function handleSave() {
  saving.value = true
  try {
    const corsOrigins = corsOriginsText.value
      .split('\n')
      .map((item) => item.trim())
      .filter((item) => item)
    await saveGlobalConfig({
      captchaEnabled: form.value.captchaEnabled,
      registerUser: form.value.registerUser,
      sameTimeLogin: form.value.sameTimeLogin,
      ipLocationQuery: form.value.ipLocationQuery,
      corsOrigins,
      corsOriginRegex: form.value.corsOriginRegex,
      registerDefaultDeptId: form.value.registerDefaultDeptId ?? '',
      registerDefaultRoleIds: form.value.registerDefaultRoleIds ?? '',
      registerDefaultPostIds: form.value.registerDefaultPostIds ?? '',
      loginBlackIpList: form.value.loginBlackIpList ?? '',
      userInitPassword: form.value.userInitPassword ?? '',
      copyrightText: (form.value.copyrightText ?? '').trim(),
      icpNumber: (form.value.icpNumber ?? '').trim(),
      layoutIcpVisible: form.value.layoutIcpVisible,
      // 站点品牌展示项：空串表示清空配置恢复默认外观
      brandLoginLogo: (form.value.brandLoginLogo ?? '').trim(),
      brandLoginTitle: (form.value.brandLoginTitle ?? '').trim(),
      brandLoginBackground: (form.value.brandLoginBackground ?? '').trim(),
      brandSidebarLogo: (form.value.brandSidebarLogo ?? '').trim(),
      brandSidebarLogoCollapsed: (form.value.brandSidebarLogoCollapsed ?? '').trim(),
      brandPageTitle: (form.value.brandPageTitle ?? '').trim(),
      brandFavicon: (form.value.brandFavicon ?? '').trim(),
      brandLoadingText: (form.value.brandLoadingText ?? '').trim()
    })
    ElMessage.success(t('sysAdmin.common.saveSuccess'))
    await getConfig()
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  getConfig()
})
</script>

<style scoped>
.config-tip {
  width: 100%;
  font-size: 12px;
  line-height: 1.5;
  color: #909399;
  margin-top: 4px;
}
</style>
