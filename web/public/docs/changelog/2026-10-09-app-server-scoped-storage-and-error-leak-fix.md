# 2026-10-09 App 本地数据按服务隔离与错误提示跨服务泄漏修复

## 背景与问题

App 支持多服务（多环境）切换（设置面板管理服务列表，切换后工单/用例/定时任务等面板按新服务取数）。用户反馈两类问题：

1. **本地/内存数据串服务**：在服务 A 配置的工单默认筛选（如 moduleCodes 模块条件），切到服务 B 后仍然出现在 B 的工单列表筛选上；筛选条件、列表数据都可能出现"串服务"。
2. **错误提示跨服务泄漏**：在服务 A 发起的请求还在路上（或等待超时）时切到服务 B，A 的失败提示（网络失败/HTTP 错误/业务错误 toast）会弹到 B 的页面上；更严重的是 A 的 401 回调会清掉 B 的有效登录会话并强制跳登录页。

## 根因

### 数据串服务（两层）

- **内存层（主因）**：宿主页六面板常驻挂载（v-show 原地切换，切面板不重新渲染），切服务后面板内存里还留着旧服务的筛选条件（含 `moduleCodes` 等抽屉条件）、列表数据、首屏加载标记（`firstListLoaded`/`loaded`），宿主此前只重新拉列表、不重置筛选，旧服务的条件会拼进新服务的查询。
- **本地存储层**：宿主默认面板缓存 `app_default_page` 是全局单值键，跨服务共用一份。

### 错误提示泄漏

`request.js` 的错误处理是全局无差别的：任何请求失败都 `uni.showToast`，HTTP 401/业务 401 都 `clearAuth()` 清当前会话并跳登录。回调执行时不区分"这个响应属于哪个服务"，因此旧服务在途请求的失败会作用于切换后的页面与新服务的会话。

## 修复方案

### 1. 服务作用域键（storage.js，按服务隔离本地数据）

- 新增 `getScopedStorageString / setScopedStorageString / getScopedStorageObject / setScopedStorageObject / removeScopedStorage`：实际落盘键为 `app_scope_<服务地址哈希>_<业务键>`，读写自动带当前激活服务维度；未设置任何服务时作用域为 `default`。
- 服务地址哈希用 djb2（轻量、跨端一致、避免长地址做键名；仅区分作用域不涉及安全）。地址变更即新作用域，与"改地址后需重新登录"的既有语义一致。
- `applyServerEntry`（切换/删除自动回退/编辑当前服务的统一入口）更新内存中的当前作用域标识，此后读写自动落到新服务的命名空间。
- `removeServerEntry` / `updateServerEntry(改地址)` 调 `clearScopedStorageOf(url)` 清理对应服务的全部作用域数据（`uni.getStorageInfoSync` 遍历前缀删除）。
- **业务迁移**：`default-page.js` 的 `getLocalDefaultPage/setLocalDefaultPage` 从单值键改为服务作用域键（`app_default_page` 是目前唯一的按服务业务缓存）。

### 2. 服务纪元号（request.js + server-event.js，错误提示不再跨服务）

- 新增 `utils/server-event.js` 极简事件总线（`uni.$emit/$on`）：`storage.applyServerEntry` 派发 `app_server_switched`，request 模块加载时订阅。事件解耦避免 storage ↔ request 循环依赖。
- request 内维护 `serverEpoch`（每次服务切换自增）；发起请求时把当时的纪元快照存入 `WeakMap`（键为请求 Promise）；success/fail 回调执行时比对纪元，**不一致 = 用户已切走**：静默丢弃（不 toast、不清会话、仅 reject，错误信息"已切换服务，忽略旧服务响应"），调用方 catch 自行兜底。
- 覆盖两类回调：HTTP/业务错误（防 toast 弹到新页面、防 401 清掉新会话）、网络层失败（超时/连不上不再弹到新页面）。

### 3. 面板服务切换重置（宿主页 + 三个数据面板）

- 三个数据面板新增 `resetForServerSwitch()`（defineExpose 给宿主）：
  - **panel-ticket**：清搜索词/状态/处理状态/优先级/时间范围/抽屉条件（ticketNo/projectIds/moduleCodes/人员）/排序，清列表数据与分页，重置 `filterConfigLoaded/firstListLoaded` 与工作流状态缓存标记 → **reset 内部自驱动调用 init**，重新走"加载新服务默认筛选配置（sys_user_config）→ 拉首屏"完整流程。
  - **panel-case**：切回 API用例 Tab、清项目/模块选项、清三 Tab 的筛选草稿与生效条件、清列表与 `loaded` 标记 → 重新 init 拉首屏；停报告轮询。
  - **panel-job**：清搜索词/启用状态/调度类型筛选，清列表 → 重新 init（含作用域接口装配）拉首屏。
- 宿主页两条重置触发路径：
  - **设置面板 `switched` 事件**（onServerSwitched）：切回工单面板后遍历全部面板引用重置；
  - **宿主 onShow 服务变化检测（兜底）**：记录上次 onShow 时的激活服务地址，变化即全面板重置。覆盖设置面板事件覆盖不到的路径：登录页切换/添加服务后登录成功返回宿主页、登录页取消登录恢复原服务、个人中心切换账号等。
- **panel-settings 补齐三处通知**：`restoreServer`（切换探测 401/网络失败后取消恢复原服务）、`handleDelete`（删除当前服务后自动切到剩余第一项）、`confirmSave` 添加已存在地址直接激活——此前这些路径只回滚/切换不发事件，宿主无从重置面板。

> 修复记录（同日二轮）：首版 resetForServerSwitch 只重置标记、未重新触发加载——panel-ticket 的 init 依赖宿主 switchPanel 的 lazyInitPanel 调用，但那时 `firstListLoaded` 旧标记仍在，init 直接 return，导致"重置后不重载新服务默认筛选"，用户实测仍串服务。已改为 reset 内部自驱动 init（panel-case/panel-job 此前已内置），并把工作流状态缓存纳入重置（不同服务状态字典可能不同）。

> 修复记录（同日三轮）：工单筛选抽屉「存默认」按钮报 `Cannot read property 'ticketNo' of undefined`——抽屉瘦身那轮把存默认改为 `$emit('save-default')`（无载荷），而父级 `onSaveDefault(payload)` 假设有载荷并透传给 `onDrawerApply`，读 `payload.ticketNo` 必然报错。已改为「存默认」与「查询」同载荷提交（apply 载荷附加 `saveDefault: true` 标记），父级在 `onDrawerApply` 内分流：先应用草稿再二次确认保存（不再发列表请求），`save-default` 事件删除。

## 交互效果（修复后）

- 打开工单/用例/任务面板看到的筛选条件与数据都只属于当前服务；切换服务后各面板自动回到新服务的默认筛选（无配置则为内置默认）并重新拉数据。
- 服务 A 的请求超时/失败时已切到服务 B：B 页面无任何 A 的错误提示；A 的 401 不会清掉 B 的会话。
- 删除服务同时清掉该服务的本地业务数据（默认面板缓存等）。

## 涉及文件

- `app/src/utils/storage.js`：服务作用域键机制、clearScopedStorageOf、applyServerEntry 派发切换事件
- `app/src/utils/server-event.js`（新增）：服务切换事件总线
- `app/src/utils/request.js`：服务纪元号与过期响应静默丢弃
- `app/src/utils/default-page.js`：默认面板缓存改服务作用域键
- `app/src/pages/index/index.vue`：onServerSwitched 全面板重置
- `app/src/components/home/panel-ticket.vue` / `panel-case.vue` / `panel-job.vue`：resetForServerSwitch
- `app/src/components/home/panel-settings.vue`：restoreServer/handleDelete 补发 switched 事件

## 验证结果

- app `npm run build:h5` 构建通过（DONE Build complete）。
- 首版实现有 TDZ 缺陷：纪元快照存入 `WeakMap` 时以请求 Promise 自身为键，但 Promise executor 是同步执行的，`const promise = new Promise(...)` 赋值完成前 executor 内就引用了 `promise`，所有请求必然抛 `Cannot access 'promise' before initialization`（启动时默认页面/默认筛选/工作流配置全部加载失败）。已改为发起前快照局部常量 `epochAtStart`，回调内直接与 `serverEpoch` 比对，不再引用 Promise 自身；node 模拟验证"切服后旧请求拒绝、新请求正常"行为正确。
- 未做真机/浏览器多服务联调实测，建议按以下场景验证一轮：
  1. 服务 A 设置含模块条件的默认筛选 → 切到服务 B 打开工单面板，筛选应为 B 的默认（无配置则全空），列表无 A 的条件残留；切回 A 应恢复 A 的默认筛选。
  2. 服务 A 工单列表加载中（或断网触发超时）切到服务 B：B 页面不应出现 A 的失败 toast；A 的 401 不应把 B 踢回登录页。
  3. 切换探测 401 后点"取消"恢复原服务：工单面板数据应仍是原服务的（重置后重拉）。
  4. 删除当前服务：自动切到剩余第一项并按新服务重置面板。

## 剩余风险

- `uni.$emit/$on` 在 uni-app App/H5 端均为同步派发，纪元自增先于后续新请求发起，时序安全；若未来接入异步事件总线需重新评估。
- 旧版本升级后：全局单值键 `app_default_page` 残留不再被读取（无副作用，等价于各服务首穿戴默认值）。
