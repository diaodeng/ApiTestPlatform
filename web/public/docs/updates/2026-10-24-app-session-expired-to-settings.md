# 2026-10-24 App 登录失效落点改为服务选择页（可切换服务，不再被困登录页）

## 背景（用户反馈）

App 账号 token 过期时会一直弹出登录页，点返回按钮也回不到别处：401 兜底用 `reLaunch` 清空页面栈进入登录页，登录页栈深为 1、顶部返回按钮不显示、物理返回键直接退出应用——形成死胡同。用户期望：登录失效后可以回到**服务选择页**（服务选择是最基础的页面），当前未登录的服务在服务列表显示「未登录」即可，用户可以切换到其他已登录的服务继续使用，而不是强制先登录失效的服务。

## 方案（经用户确认：401 清条目快照 + 冷启动落设置面板）

统一为「服务选择是最基础的页面」模型，三处死胡同跳转的落点全部改为宿主页设置面板：

1. **401 会话失效**（`utils/request.js` redirectToLogin）：
   - `clearAuth()` 后新增 `markServerLoggedOut()`——同步清当前服务条目的凭证快照（token/userInfo），服务选择面板即时显示「未登录」（条目账号文案已有空值兜底），失效 token 不再残留误导切换逻辑（切到该服务走"未登录询问去登录"分支）；
   - reLaunch 目标改为 `ROUTE_HOME_PANEL_SETTINGS`（`/pages/index/index?panel=settings`）；toast 改为「登录已失效，可重新登录或切换服务」；
   - `isRedirectingLogin` 防重、epoch 纪元丢弃旧服务在途请求的机制不变。
2. **冷启动分发**（App.vue onLaunch）：未设置服务/未登录 → 落设置面板（原落登录页）。
3. **退出登录**（mine 页）：clearAuth + `markServerLoggedOut()`（服务端会话已吊销，快照同步清）+ 落设置面板（原落登录页）。
4. **宿主页配套**（pages/index/index.vue）：
   - 新增 onLoad 解析 `?panel=` 参数（白名单校验 HOME_PANELS key），首次 bootstrap 时优先于云端默认页面设置；
   - **未登录锁定**：onShow 检测未登录时不再 reLaunch 登录页，改为菜单收敛为仅「设置」、激活面板锁定 settings、懒初始化设置面板；不做 bootstrap（默认页面逻辑需请求后端，未登录时必然 401 循环），登录成功 reLaunch 宿主页后页面实例重建走正常初始化；
5. **2FA 取消链路**（verify-2fa backToLogin）：无 token 分支由 reLaunch 登录页（会重建登录页栈深 1 的小死胡同）改为 `navigateBack` 回登录页——登录页由设置面板 navigateTo 进入、自身返回按钮可用，且不会回到验证页（返回链：登录页 → 设置面板）。

## 涉及文件

- `app/src/utils/request.js`（401 落点 + 快照清理）
- `app/src/utils/storage.js`（新增 `markServerLoggedOut`）
- `app/src/constants/index.js`（新增 `ROUTE_HOME_PANEL_SETTINGS`）
- `app/src/App.vue`（冷启动分发）
- `app/src/pages/index/index.vue`（?panel= 参数 + 未登录锁定设置面板）
- `app/src/pages/mine/mine.vue`（退出登录落点 + 快照清理）
- `app/src/pages/login/verify-2fa.vue`（取消返回登录页改 navigateBack）
- `web/public/docs/mobile_app.md`（登录失效/切换账号/退出登录描述）

## 全链路行为（改造后）

- **401**：任何请求 401 → 清会话与条目快照 → toast → 落设置面板（未登录锁定）→ 当前服务条目显示「未登录」→ 用户可选：去登录（可返回）/ 切换其他服务（有效免登录直用，无效弹窗引导）；
- **冷启动**：有登录态进宿主（默认页面）；未登录落设置面板；
- **退出登录**：落设置面板，可一键切其他服务；
- **登录页**：只从设置面板进入（栈深 > 1），顶部返回按钮与「取消恢复原服务」既有链路天然生效。

## 验证

- `npm run build:h5` 编译通过；
- grep 终检：request.js / App.vue / mine.vue 的 reLaunch 落点全部为 ROUTE_HOME_PANEL_SETTINGS；全工程仅 verify-2fa 两处保留 reLaunch 宿主页（恢复会话/验证成功，语义正确）；
- 落点时序自查：未登录锁定分支不做 bootstrap（避免默认页面请求触发 401 循环）；`pendingPanel` 消费一次后清空，不影响后续 onShow；
- 真机回归项：401 踢出后设置面板显示「未登录」、切其他服务免登录、2FA 取消返回链、登录页返回按钮可用性、冷启动未登录落设置面板。

## 已知边界

- 401 立即清凭证快照为既有行为（不加剧）：服务端瞬时异常误踢时需重新登录；
- 未登录锁定期间「切换账号」（2FA restore 场景）如恢复出有效会话则直接回宿主页，不受锁定影响；
- 多端同时在线（same_time_login）下单端 401 仅影响本端会话，条目快照清理不影响其他端。

## 修复记录（2026-10-24 当日复测反馈：初始进入服务列表空白）

- **现象**：初始进入是一个「没有服务的服务切换页」，点左上角菜单再选「设置」后原有多服务才出现；登录页返回后的服务选择页也可能空白。用户怀疑新增了一个空页面——实际是**同一个设置面板实例**，数据初始化被跳过。
- **根因**：设置面板组件没有 onMounted 自加载，服务列表完全依赖宿主在面板激活时调用其 `reload()`；未登录锁定分支先 `activePanel.value = 'settings'` 再调 `switchPanel('settings')`，后者因目标 key 已是当前面板**走早退分支跳过 await nextTick**，而 onShow 又早于页面首次渲染——面板尚未挂载、组件引用为空，reload 拿到 null 被跳过，列表保持空数组。点菜单再选设置时面板已挂载，同一早退分支的 reload 真正执行，数据才出现。
- **修复**：锁定分支不再调 switchPanel，改为 `nextTick` 后显式 `notifyPanelShow('settings')` 刷新数据（reload 纯读本地存储、幂等），并延迟 80ms 补一拍兜底个别端渲染批次更晚。
- **教训**：宿主「先赋值 activePanel 再 switchPanel 同 key」是早退陷阱——早退分支隐含"面板已挂载"假设，在 onShow（早于首次渲染）场景不成立；对面板数据初始化这类必须发生的动作，应显式等渲染完成后再调用，不依赖 switchPanel 的分支语义。

## 修复记录二（2026-10-24 复测反馈：菜单缺失与失效服务点击无反应）

- **问题1（菜单只剩"设置"）**：未登录锁定态下在设置面板**免登录切换**到其他服务（目标凭证有效）→ switched 事件 → 宿主 `onServerSwitched` 只切面板和重置数据，未重建菜单——菜单还是锁定时的"仅设置"。登录成功路径走 reLaunch 页面重建 + onShow 重建菜单所以不受影响，唯独面板内免登录切换这条路径漏了。**修复**：`onServerSwitched` 开头补 `menuItems.value = buildVisiblePanels()`。
- **问题2（点失效服务无反应）**：`handleSwitch` 首行 `if (item.url === currentUrl.value) return`——401 后当前服务条目快照已清（显示"未登录"）但 url 仍是激活服务，点击命中早退，连"去登录"询问都不弹。**修复**：当前服务 + 无凭证时同样弹"去登录"询问（取消时本就激活着该服务，留在面板即可）；当前服务 + 有凭证仍直接返回。
- **连带修复（取消切换绕圈）**：锁定态点无凭证服务 → 取消 → `restoreServer` 恢复切换前服务并 emit switched → 宿主切回工单面板 → 未登录请求又 401 → 又被踢回设置面板，绕一圈。修复：恢复目标无有效凭证时只刷新列表、不通知宿主（留在设置面板）。
- 教训：给既有流程加"状态锁定"类分支时，要遍历该状态下所有可达的交互路径（切换成功/取消/点击当前项），确认每条路径的出口状态（菜单、面板、会话）都自洽。
