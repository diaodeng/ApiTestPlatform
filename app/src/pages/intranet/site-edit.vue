<template>
  <view class="site-edit-page">
    <view class="form-card">
      <view class="form-field">
        <text class="field-label">站点名称</text>
        <input v-model="form.siteName" class="field-input" placeholder="如：PVE-主节点" placeholder-class="input-placeholder" />
      </view>
      <view class="form-field">
        <text class="field-label">站点地址</text>
        <input v-model="form.siteUrl" class="field-input" placeholder="http(s)://192.168.x.x:port" placeholder-class="input-placeholder" />
      </view>
      <view class="form-field">
        <text class="field-label">登录适配器</text>
        <picker :range="adapterLabels" :value="form.adapterIndex" @change="onAdapterChange">
          <text class="field-picker">{{ adapterLabels[form.adapterIndex] }}</text>
        </picker>
        <text class="field-tip">「自动识别」按站点特征探测（PVE/Dockge/NginxUI），识别不出按纯浏览器打开</text>
      </view>
      <view v-if="canManageShared" class="form-field row">
        <view class="field-row-left">
          <text class="field-label">共享给所有用户</text>
          <text class="field-tip">开启后站点全员可见（含代登录）；仅建议管理员开启</text>
        </view>
        <switch :checked="form.scope === 'shared'" color="#409eff" @change="onScopeChange" />
      </view>
      <view class="form-field row">
        <view class="field-row-left">
          <text class="field-label">自动登录</text>
          <text class="field-tip">只需账号密码，无需其它配置：打开站点时平台自动代登录并换取新会话（PVE 等短会话站点每次打开自动续期）</text>
        </view>
        <switch :checked="form.autoLogin" color="#409eff" @change="onAutoLoginChange" />
      </view>
      <template v-if="form.autoLogin">
        <view class="form-field">
          <text class="field-label">账号</text>
          <input v-model="form.username" class="field-input" :placeholder="pveRealmHint" placeholder-class="input-placeholder" />
        </view>
        <view class="form-field">
          <text class="field-label">密码</text>
          <input v-model="form.password" class="field-input" password :placeholder="isEdit ? '留空表示沿用原密码' : '密码'" placeholder-class="input-placeholder" />
        </view>
      </template>
      <view class="form-field row">
        <view class="field-row-left">
          <text class="field-label">忽略SSL证书错误</text>
          <text class="field-tip">自签证书/证书不匹配时仍尝试打开；iOS 无法跳过证书校验</text>
        </view>
        <switch :checked="form.sslIgnore" color="#e6a23c" @change="onSslIgnoreChange" />
      </view>
      <view class="form-field">
        <text class="field-label">排序（越小越靠前）</text>
        <input v-model="form.sort" class="field-input" type="number" placeholder="0" placeholder-class="input-placeholder" />
      </view>
    </view>

    <view class="page-actions">
      <text class="page-btn cancel" @click="onCancel">取消</text>
      <text class="page-btn primary" :class="{ disabled: saving }" @click="onSave">{{ saving ? '保存中…' : '保存' }}</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 站点新增/编辑页（?siteId=xxx 为编辑模式）。
 * - 适配器/自动登录联动：autoLogin=true 时展示账号密码（编辑模式密码留空沿用原凭证）；
 * - sslIgnore 开关默认关闭：开启时弹红字风险确认（confirmSslIgnore=true 传后端留痕）；
 * - PVE 账号需带 realm（如 root@pam），输入框 placeholder 动态提示。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { listSites, saveSite } from '../../api/intranet'
import { hasPermi } from '../../utils/permission'

// 适配器选项（与后端 Literal 约束一致；auto 为推荐默认，后端保存时按站点指纹自动识别）
const ADAPTER_OPTIONS = [
  { value: 'auto', label: '自动识别（推荐）' },
  { value: 'pve', label: 'PVE（Proxmox VE）' },
  { value: 'dockge', label: 'Dockge' },
  { value: 'nginxui', label: 'NginxUI' },
  { value: 'generic', label: '通用 JSON 登录' },
  { value: 'none', label: '纯浏览器打开（不登录）' }
]

const adapterLabels = ADAPTER_OPTIONS.map((item) => item.label)

/** 编辑模式站点ID（空=新增） */
const editSiteId = ref('')
/** 表单 */
const form = ref({
  siteName: '',
  siteUrl: '',
  adapterIndex: 0,
  scope: 'personal',
  autoLogin: false,
  username: '',
  password: '',
  sslIgnore: false,
  sort: '0'
})
/** SSL 风险确认标记（用户在确认弹窗中明确同意后置 true） */
let sslIgnoreConfirmed = false
/** 保存进行中标记：防连点重复提交（后端另有同地址查重兜底） */
const saving = ref(false)

const isEdit = computed(() => !!editSiteId.value)
const currentAdapter = computed(() => ADAPTER_OPTIONS[form.value.adapterIndex].value)
/** 是否有共享站点维护权限（共享开关显隐；后端二次校验兜底） */
const canManageShared = computed(() => hasPermi('intranet:shared:edit'))
/** PVE 场景提示账号需带 realm */
const pveRealmHint = computed(() =>
  currentAdapter.value === 'pve' ? '账号需带realm，如 root@pam' : '账号'
)

onLoad(async (query) => {
  if (!query || !query.siteId) return
  editSiteId.value = query.siteId
  // 编辑模式：从站点列表取本站点数据预填（列表已含全部展示字段，无需单独详情接口）
  try {
    const sites = (await listSites()) || []
    const site = sites.find((item) => item.siteId === query.siteId)
    if (!site) {
      uni.showToast({ title: '站点不存在', icon: 'none' })
      return
    }
    const adapterIndex = ADAPTER_OPTIONS.findIndex((item) => item.value === site.adapter)
    form.value = {
      siteName: site.siteName,
      siteUrl: site.siteUrl,
      adapterIndex: adapterIndex >= 0 ? adapterIndex : 0,
      scope: site.ownerScope === 'shared' ? 'shared' : 'personal',
      autoLogin: !!site.autoLogin,
      username: '',
      password: '',
      sslIgnore: !!site.sslIgnore,
      sort: String(site.sort ?? 0)
    }
  } catch (e) {
    uni.showToast({ title: e.message || '站点信息加载失败', icon: 'none' })
  }
})

/**
 * 共享开关变化（需共享站点维护权限）。
 * @param {object} event switch change 事件
 */
function onScopeChange(event) {
  form.value.scope = event.detail.value ? 'shared' : 'personal'
}

/**
 * 适配器选择变化：选「纯浏览器打开」时自动登录必然失败，联动强制关闭并提示。
 * @param {object} event picker change 事件
 */
function onAdapterChange(event) {
  form.value.adapterIndex = Number(event.detail.value)
  if (currentAdapter.value === 'none' && form.value.autoLogin) {
    form.value.autoLogin = false
    uni.showToast({ title: '纯浏览器打开不支持代登录，已关闭自动登录', icon: 'none' })
  }
}

/**
 * 自动登录开关变化（关闭时清空账号密码输入，避免误留）。
 * @param {object} event switch change 事件
 */
function onAutoLoginChange(event) {
  form.value.autoLogin = !!event.detail.value
}

/**
 * SSL 忽略开关变化：开启必须经过红字风险确认；关闭直接生效。
 * @param {object} event switch change 事件
 */
function onSslIgnoreChange(event) {
  const wantOn = !!event.detail.value
  if (!wantOn) {
    form.value.sslIgnore = false
    sslIgnoreConfirmed = false
    return
  }
  uni.showModal({
    title: '安全风险确认',
    content:
      '开启后将不再校验该站点证书的有效性，存在中间人攻击风险，仅建议用于内网自签证书站点。iOS 系统层无法跳过证书校验，此开关对 iOS 不生效。',
    confirmText: '我已了解，开启',
    cancelText: '取消',
    success: (res) => {
      if (res.confirm) {
        form.value.sslIgnore = true
        sslIgnoreConfirmed = true
      } else {
        form.value.sslIgnore = false
      }
    }
  })
}

/** 保存站点（按钮防重：保存中忽略再次点击） */
async function onSave() {
  if (saving.value) return
  const f = form.value
  if (!f.siteName || !f.siteUrl) {
    uni.showToast({ title: '请填写站点名称和地址', icon: 'none' })
    return
  }
  if (f.autoLogin && !isEdit.value && (!f.username || !f.password)) {
    uni.showToast({ title: '启用自动登录必须填写账号和密码', icon: 'none' })
    return
  }
  if (f.autoLogin && currentAdapter.value === 'none') {
    uni.showToast({ title: '纯浏览器打开不支持代登录，请选择适配器或关闭自动登录', icon: 'none' })
    return
  }
  saving.value = true
  try {
    await saveSite({
      siteId: editSiteId.value || undefined,
      siteName: f.siteName,
      siteUrl: f.siteUrl,
      adapter: currentAdapter.value,
      scope: form.value.scope,
      autoLogin: f.autoLogin,
      username: f.autoLogin ? f.username : '',
      // 编辑模式密码留空沿用原凭证；sslIgnore 置位必须携带确认标记
      password: f.autoLogin ? f.password : '',
      sslIgnore: f.sslIgnore,
      confirmSslIgnore: f.sslIgnore ? sslIgnoreConfirmed : undefined,
      sort: Number(f.sort) || 0
    })
    uni.showToast({ title: '保存成功', icon: 'success' })
    // 通知工具箱面板刷新站点列表（面板常驻挂载，返回后不会自动重拉）
    uni.$emit('intranet-site-changed')
    setTimeout(() => uni.navigateBack(), 600)
  } catch (e) {
    uni.showToast({ title: e.message || '保存失败', icon: 'none' })
  } finally {
    saving.value = false
  }
}

/** 取消编辑返回 */
function onCancel() {
  uni.navigateBack()
}
</script>

<style scoped>
.site-edit-page {
  padding: 24rpx;
}

.form-card {
  background-color: #ffffff;
  border-radius: 16rpx;
  padding: 8rpx 24rpx;
}

.form-field {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f2f3f5;
}

.form-field:last-child {
  border-bottom: none;
}

.form-field.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.field-row-left {
  flex: 1;
  margin-right: 16rpx;
}

.field-label {
  display: block;
  font-size: 28rpx;
  color: #303133;
  margin-bottom: 8rpx;
}

.field-input {
  height: 72rpx;
  padding: 0 16rpx;
  border: 1rpx solid #dcdfe6;
  border-radius: 8rpx;
  font-size: 26rpx;
}

.field-picker {
  display: block;
  height: 72rpx;
  line-height: 72rpx;
  padding: 0 16rpx;
  border: 1rpx solid #dcdfe6;
  border-radius: 8rpx;
  font-size: 26rpx;
  color: #303133;
}

.field-tip {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #909399;
}

.input-placeholder {
  color: #c0c4cc;
}

.page-actions {
  display: flex;
  gap: 24rpx;
  margin-top: 40rpx;
}

.page-btn {
  flex: 1;
  height: 84rpx;
  line-height: 84rpx;
  text-align: center;
  border-radius: 12rpx;
  font-size: 30rpx;
}

.page-btn.cancel {
  background-color: #f2f3f5;
  color: #606266;
}

.page-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}

.page-btn.primary.disabled {
  opacity: 0.6;
}
</style>
