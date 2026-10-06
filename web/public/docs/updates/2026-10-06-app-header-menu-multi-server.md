# 2026-10-06 App 顶部菜单/头像入口与多服务管理、个人中心

## 背景

- 工单列表此前没有应用内入口进入设置类功能，「我的」页承担了服务器地址修改、退出登录等全部职责，入口层级不清晰；
- 服务器地址只支持单值：切换环境（如内网/测试/生产）需要手改地址并强制重新登录，无法保存多个服务各自独立的登录状态。

## 变更内容

### 顶部导航头（新增 `app/src/components/page-header/page-header.vue`）

- 工单列表页 `pages.json` 改为 `navigationStyle: custom`，由自绘 `page-header` 组件替代系统导航栏：
  - 左侧菜单按钮（三横线自绘图标）：点击展开下拉菜单列表，菜单项「工单管理」「设置」，展开时生成全屏透明遮罩，点击任意区域收起；
  - 中间标题「工单管理」；
  - 右侧头像按钮（圆形，显示当前账号首字符）：点击进入个人中心；
  - 组件内通过 `padding-top: var(--status-bar-height)` 适配 App 端状态栏，菜单浮层用 `calc()` 同步下移，避免与状态栏重叠。

### 设置页（新增 `app/src/pages/settings/settings.vue`，多服务管理）

- 服务列表：卡片展示名称/地址/该服务已保存的账号，当前服务蓝色描边 +「当前」标记；
- 添加服务（弹层表单）：名称可选、地址必填（http/https 校验）；新地址保存后立即激活并跳登录页完成首次登录；地址已存在时提示并直接激活；
- 切换服务：点击卡片即切换；切换后调用 `GET /getInfo` 探测该服务保存的凭证——有效则免登录直接回工单列表，401（凭证过期）则提示并跳登录页，其他错误（地址不可达）提示后留在设置页；
- 删除服务：非当前服务显示删除入口，二次确认后删除；删除当前服务时自动把激活关系切到剩余第一项（其凭证同步生效，token 未过期即可直接使用）。

### 多服务存储层（`app/src/utils/storage.js` 扩展）

- 新增存储键 `app_server_list`，条目结构 `{ name, url, token, userInfo, savedAt }`；
- 新增 API：`getServerList` / `setServerList` / `findServerByUrl` / `saveServerEntry` / `removeServerEntry` / `applyServerEntry` / `switchServer`；
- 激活服务采用「双写」设计：当前服务的 url/token/userInfo 同时冗余写入原有单值键（`app_server_url` / `app_token` / `app_user_info`），`request.js`、登录链路等既有读取路径零改动；
- 登录成功时（`login.vue`）把 token 与用户信息快照写入服务列表对应条目（`saveServerEntry`），实现「每个服务独立保存登录状态」；
- 「我的」页原服务器地址编辑弹层随职责迁出删除：修改地址的语义已由「设置页多服务管理」替代（切服务=切基址，不再有原地改地址导致凭证失效的路径）。

### 401 语义标记（`app/src/utils/request.js`）

- 新增 `createAuthError`：HTTP 401 与业务码 401 的 reject 错误统一带 `isAuthError: true`，设置页切换服务后区分「凭证失效」与「网络不通」两类失败；`redirectToLogin` 行为不变。

### 个人中心（`app/src/pages/mine/mine.vue` 改造）

- 定位从「我的（设置兜底）」收敛为「个人中心」：新增账号信息组（用户名/昵称/所属部门/当前服务），来自登录时快照的 user 信息（`dept.deptName`、`nickName`）；
- 新增「切换账号」：确认后清当前凭证回登录页（服务列表快照保留，重新登录后更新当前服务快照）；
- 保留「关于」「退出登录」；移除服务器地址编辑（迁至设置页）。

### 其他

- `pages.json`：注册 `pages/settings/settings`，「我的」改名「个人中心」；
- `constants/index.js`：新增 `ROUTE_MINE` / `ROUTE_SETTINGS` 路由常量；`MSG_NO_SERVER` 文案改为「请先在"设置"中添加服务」；
- 登录页文案保持「服务器地址」输入（首次入口仍是登录页），登录成功自动快照到服务列表。

## 免登录切换的实现口径

- 每个服务条目独立保存 `{ token, userInfo }` 快照（登录成功时写入）；
- 切换 = `applyServerEntry` 把目标服务快照写入单值键 → 请求基址与凭证随之切换；
- token 是否过期不做本地时间推算，切换后用 `GET /getInfo` 实测：200 即免登录进入，401 即跳登录；与后端会话（Redis）真实有效期保持一致。

## 涉及文件

- `app/src/components/page-header/page-header.vue`（新增）
- `app/src/pages/settings/settings.vue`（新增）
- `app/src/pages/mine/mine.vue`（个人中心改造）
- `app/src/pages/ticket/list.vue`（接入 page-header，菜单/头像跳转）
- `app/src/pages/login/login.vue`（登录成功快照服务条目）
- `app/src/pages.json`（注册设置页、列表页 custom 导航、我的页改名）
- `app/src/utils/storage.js`（多服务列表管理）
- `app/src/utils/request.js`（401 错误打 isAuthError 标记）
- `app/src/constants/index.js`（路由常量与提示文案）
- `web/public/docs/mobile_app.md`（用户说明同步更新）

## 2026-10-06 补充：登录页可返回/取消（服务管理场景）

### 背景

初版「添加服务 / 切换到未登录服务」跳登录页使用 `reLaunch`（清空页面栈），登录页既无返回入口、物理返回键也会直接退出应用；用户被迫完成登录才能离开，体验不友好。且取消登录后新服务仍占着「当前服务」位置，激活关系被留在不可用的服务上。

### 变更内容

- **登录页可返回**（`login.vue`）：从设置页（服务管理）进入时页面栈有上一页（`getCurrentPages().length > 1`），顶部显示「返回」按钮，App 物理返回键/手势同样可退出；启动分发/401 兜底进入时无上一页，不显示返回（必须完成登录）。取消时把激活服务恢复为进入前记录的地址（`previousServerUrl`，onShow 首次进入时记录），新增未登录的服务仅保留在列表中不影响原服务，然后 `navigateBack` 回设置页。
- **跳转方式改为 navigateTo**（`settings.vue`）：添加新服务、切换到未登录/已过期服务后的「去登录」改用 `navigateTo` 保留页面栈，登录页因此具备返回能力。
- **切换取消可回滚**（`settings.vue`）：切换探测前记录 `previousUrl`；凭证过期弹窗改为「去登录 / 取消」双按钮（取消恢复原服务）；未登录服务弹窗询问「是否去登录」（取消恢复原服务）；地址不可达时自动恢复原服务。
- **探测请求加固**（`request.js` / `auth.js`）：
  - `request` 新增 `silent401` 选项：401 只 reject 带 `isAuthError` 的错误，不触发全局清凭证+跳登录（探测失败不再误清当前会话）；
  - `request` 新增 `baseUrl` 选项：显式指定请求基址（优先于本地存储地址），探测目标服务凭证时直接指向目标服务，避免受当前激活地址影响；
  - `getUserInfo` 支持透传上述选项，设置页探测改为 `getUserInfo({ silent401: true, baseUrl: item.url })`。

### 交互口径

- 服务管理场景下登录是「可选动作」：可登录、可返回、可取消，任何取消路径都保证激活服务回到进入前状态；
- 启动分发与 401 兜底进入登录页的强登录语义不变（此时无服务可用，必须登录）。
