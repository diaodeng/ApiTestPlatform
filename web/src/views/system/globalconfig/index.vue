<template>
  <div class="app-container">
    <el-alert
      type="info"
      :closable="false"
      show-icon
      title="全局系统配置保存后立即生效（跨域配置最长 30 秒内收敛）；各配置项在数据库未配置时回退服务端环境变量（.env），在此保存后会以数据库配置为准。"
      style="margin-bottom: 16px"
    />

    <el-row :gutter="16">
      <!-- 登录与账号 -->
      <el-col :span="12">
        <el-card shadow="never" header="登录与账号">
          <el-form label-width="150px">
            <el-form-item label="登录验证码">
              <el-switch v-model="form.captchaEnabled" />
              <div class="config-tip">开启后登录页展示图片验证码并校验（与 App 端登录共用）</div>
            </el-form-item>
            <el-form-item label="允许用户注册">
              <el-switch v-model="form.registerUser" />
              <div class="config-tip">开启后开放注册入口；注册默认部门/角色/岗位在「参数设置」维护</div>
            </el-form-item>
            <el-form-item label="允许账号同时登录">
              <el-switch v-model="form.sameTimeLogin" />
              <div class="config-tip">
                开启：同一账号多端同时在线；关闭：同账号后登录挤掉先登录（切换后已登录的端可能需重新登录）
              </div>
            </el-form-item>
            <el-form-item label="操作日志IP归属地">
              <el-switch v-model="form.ipLocationQuery" />
              <div class="config-tip">开启后操作/登录日志查询并记录 IP 归属地（关闭可加快操作落库）</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <!-- 跨域配置 -->
      <el-col :span="12">
        <el-card shadow="never" header="跨域配置（CORS）">
          <el-form label-width="150px">
            <el-form-item label="来源白名单">
              <el-input
                v-model="corsOriginsText"
                type="textarea"
                :rows="6"
                placeholder="每行一个来源，如：&#10;http://localhost:5173&#10;https://qtr.example.com"
              />
              <div class="config-tip">允许跨域访问后端的前端来源（协议+域名+端口，精确匹配；每行一个，留空则仅环境变量口径生效）</div>
            </el-form-item>
            <el-form-item label="来源正则（可选）">
              <el-input
                v-model="form.corsOriginRegex"
                placeholder="如：^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
              />
              <div class="config-tip">正则匹配的来源同样放行（需可编译，保存时校验；适合端口不固定的本机开发调试场景）</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" style="margin-top: 16px">
      <!-- 注册与账号初始化 -->
      <el-col :span="12">
        <el-card shadow="never" header="注册与账号初始化">
          <el-form label-width="150px">
            <el-form-item label="注册默认部门ID">
              <el-input v-model="form.registerDefaultDeptId" placeholder="留空则不设置，示例：103" clearable />
              <div class="config-tip">新用户自助注册时自动归入的部门 ID（平台「部门管理」中的 ID 数值）</div>
            </el-form-item>
            <el-form-item label="注册默认角色ID列表">
              <el-input v-model="form.registerDefaultRoleIds" placeholder="留空则不设置，示例：2,3" clearable />
              <div class="config-tip">注册用户自动绑定的角色 ID，多个用英文逗号分隔</div>
            </el-form-item>
            <el-form-item label="注册默认岗位ID列表">
              <el-input v-model="form.registerDefaultPostIds" placeholder="留空则不设置，示例：1,4" clearable />
              <div class="config-tip">注册用户自动绑定的岗位 ID，多个用英文逗号分隔</div>
            </el-form-item>
            <el-form-item label="登录IP黑名单">
              <el-input
                v-model="form.loginBlackIpList"
                type="textarea"
                :rows="3"
                placeholder="多个 IP 用英文逗号分隔，留空表示不限制"
              />
              <div class="config-tip">命中黑名单的 IP 禁止登录（按 X-Forwarded-For 精确匹配，英文逗号分隔）</div>
            </el-form-item>
            <el-form-item label="账号初始密码">
              <el-input v-model="form.userInitPassword" placeholder="新建用户的初始密码" clearable show-password />
              <div class="config-tip">管理员新建用户时的默认密码（当前用户管理新增页未自动带出，需手动填写的场景请留意）</div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>

      <!-- 站点展示（备案信息） -->
      <el-col :span="12">
        <el-card shadow="never" header="站点展示（备案信息）">
          <el-form label-width="150px">
            <el-form-item label="版权文案">
              <el-input v-model="form.copyrightText" placeholder="留空不展示，示例：Copyright © 2026 T-Runner" clearable />
              <div class="config-tip">登录页底部展示的版权文案；登录后内页页脚是否展示由下方开关控制</div>
            </el-form-item>
            <el-form-item label="ICP备案号">
              <el-input v-model="form.icpNumber" placeholder="留空不展示，示例：京ICP备2025xxxxxx号-1" clearable />
              <div class="config-tip">
                申请到备案号后填入即可展示，热生效无需重启；登录页展示时自动链接至工信部备案网站 beian.miit.gov.cn
              </div>
            </el-form-item>
            <el-form-item label="登录后内页页脚展示">
              <el-switch v-model="form.layoutIcpVisible" />
              <div class="config-tip">
                开启：登录后系统内页底部常驻展示版权文案与备案号；关闭：仅登录页展示
              </div>
            </el-form-item>
          </el-form>
        </el-card>
      </el-col>
    </el-row>

    <!-- 站点品牌展示：logo/背景图/文案/标签页/favicon/加载文案，未配置时前端回退内置默认资源 -->
    <!-- flex-shrink:0 必须保留：app-container 是全局 flex 纵向容器，el-card 默认 overflow:hidden 会被 flex 压缩裁剪内容 -->
    <el-card shadow="never" header="站点品牌展示" style="margin-top: 16px; flex-shrink: 0">
      <el-form label-width="150px">
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="登录页logo">
              <image-upload v-model="form.brandLoginLogo" :limit="1" />
              <div class="config-tip">登录页/注册页顶部 logo 图片；留空使用内置默认图，上传后热生效</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="登录页背景图">
              <image-upload v-model="form.brandLoginBackground" :limit="1" />
              <div class="config-tip">登录页/注册页全屏背景图；留空使用内置默认图</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="标签页favicon">
              <image-upload v-model="form.brandFavicon" :limit="1" :file-type="['ico', 'png']" />
              <div class="config-tip">浏览器标签页图标（ico/png）；留空使用内置默认 favicon</div>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="侧边栏logo展开图">
              <image-upload v-model="form.brandSidebarLogo" :limit="1" />
              <div class="config-tip">登录后侧边栏展开状态顶部 logo；留空使用内置默认图</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="侧边栏logo折叠图">
              <image-upload v-model="form.brandSidebarLogoCollapsed" :limit="1" />
              <div class="config-tip">登录后侧边栏折叠状态顶部 logo（建议方图/图标）；留空使用内置默认图</div>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item label="登录页标题">
              <el-input v-model="form.brandLoginTitle" placeholder="留空使用默认：T-Runner 自动化测试平台" clearable />
              <div class="config-tip">登录页/注册页 logo 下方的标题文案</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="标签页标题">
              <el-input v-model="form.brandPageTitle" placeholder="留空使用构建默认标题" clearable />
              <div class="config-tip">浏览器标签页标题；保存后重新打开/刷新页面生效</div>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="加载页文案">
              <el-input v-model="form.brandLoadingText" placeholder="留空使用默认：正在加载系统资源，请耐心等待" clearable />
              <div class="config-tip">应用加载页提示文案；本地有缓存后下次访问生效</div>
            </el-form-item>
          </el-col>
        </el-row>
        <div class="config-tip" style="margin-left: 150px">
          所有品牌项留空即恢复内置默认外观；图片上传后保存即可全站热生效，标签页标题/favicon/加载页文案在浏览器本地有缓存后下次访问提前生效
        </div>
      </el-form>
    </el-card>

    <div style="margin-top: 16px">
      <el-button type="primary" :loading="saving" v-hasPermi="['system:globalConfig:edit']" @click="handleSave">
        保存配置
      </el-button>
      <el-button @click="getConfig">重置</el-button>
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
import { getGlobalConfig, saveGlobalConfig } from '@/api/system/globalConfig'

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
    ElMessage.success('保存成功')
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
