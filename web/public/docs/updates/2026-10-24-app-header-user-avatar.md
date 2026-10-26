# 2026-10-24 App 头部头像响应式化与图片头像支持

## 背景（用户反馈）

1. 右上角用户图标从未登录到登录后仍显示「?」，切换服务后也是「?」；
2. 头像按钮太贴屏幕右缘，希望左移一些；
3. 希望显示真实用户头像（如果能拿到）。

## 根因

- **问号根因**：page-header 的 `avatarChar` 是**无响应式依赖的 computed**——内部读 uni storage（非响应式数据源），Vue 只在挂载时求值一次并永久缓存。宿主单容器化后 page-header 常驻挂载（登录/切服都不重建），用户信息变化不再触发重算：未登录时挂载就永远「?」；冷启动未登录是新增常态，让这个历史问题显性化。
- **头像能力确认**：后端 `/getInfo` 的 `user.avatar` 存 `/profile/avatar/...` 静态相对路径（FastAPI StaticFiles 挂载 `/profile`，**匿名可直接访问**，与 web 端 `BASE_API + avatar` 同口径）；`/user/profile/avatar` 上传接口已存在。App 端此前未使用该字段。

## 改动

- **`components/page-header/page-header.vue`**：
  - 用户名与头像改为 **props 传入**（`userName` / `userAvatar`），组件不再自己读 storage（非响应式 computed 根因移除）；
  - 支持**图片头像**：有头像 URL 时渲染 `<image>`（aspectFill 圆形），加载失败 `@error` 自动回退用户名首字符；URL 变化时重置失败标记；
  - 位置：`header-right` 加 `padding-right: 20rpx`，头像按钮不再贴屏幕右缘。
- **`pages/index/index.vue`**（page-header 唯一使用方）：
  - 新增 `userDisplay`（name/avatar）与 `refreshUserDisplay()`：从登录快照读用户名，`avatar` 拼当前服务基址（切服后头像随服务变化）；
  - 刷新时机覆盖全部状态变化点：onShow（登录/未登录两分支）、`onServerSwitched`（面板内免登录切服）。

## 验证

- `npm run build:h5` 编译通过；grep 自查 page-header 无 storage 残留依赖、props 与宿主传参匹配；
- 真机回归项：登录成功后显示用户名首字符（有头像则显示头像图）、切换服务后头像随服务切换、头像 URL 404 时回退首字符、未登录显示「?」。

## 已知边界

- 用户未上传过头像（avatar 为空）时显示首字符——上传入口在网页端「个人中心」；
- 头像 URL 拼的是当前服务基址，切换服务后自动跟随（各服务账号与头像独立）。
