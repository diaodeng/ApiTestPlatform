# 2026-10-24 日志清空"复活"根治与运行日志交互优化 + 全局系统配置可视化

## 背景（用户复测反馈三个问题）

1. **切换服务后运行日志仍能看到其他服务的日志**（出现 2026-10-14 的旧内容），且已按过清空、按理应已清空；
2. **清空每次要等接近 5 秒**，处理过程无 loading/按钮置灰；
3. **跨域配置希望可视化**：在系统管理下新增"系统配置"菜单，维护跨域、是否启用验证码等全局配置（并检查还有什么全局配置可纳入）。

## 问题一：日志清空慢与旧日志"复活"（app/src/utils/logger.js + pages/app-log/app-log.vue）

- **慢的根因**：`clearLogger` 先 `flushLogger()` 等待在途落盘链完成再删文件——链上有卡住的 plus.io 写入（回调丢失是常态）时正好卡满单次 IO 超时（5 秒），即"每次都慢接近 5 秒"的来源；
- **复活的根因**：等待超时后该批次仍在后台，其写入实际可能成功（plus.io 回调丢失但写入完成），把清空前的旧日志写回文件，表现为"按了清空还能看到旧日志"；另外 remove 与写入句柄的瞬时占用竞态导致个别文件静默删除失败；
- **修复**：
  - 引入**清空代数**（clearGeneration）：落盘批次开始时快照代数，各文件**写入前后核对**——批次进行中发生清空即丢弃剩余写入、刚写回的文件补删（`doFlush(generation)`）；
  - `clearLogger` 不再等待落盘链（代数自增作废在途批次 + 重置链为已决议），删除毫秒级返回；
  - 删除失败的文件**重试一次**，仍失败收集返回 `{removed, failed}`，页面明确提示"可重试"；
  - 页面交互：清空按钮清空期间显示"清空中…"并置灰（防重复点击），完成后自动 `loadLogs()` 重新加载——失败时残留文件立刻可见，成功时确认已清空；
- 与上一轮"内存缓冲按服务过滤"配合：当前服务视图、清空行为、历史文件回看三个口径均不再串服。

## 问题二：全局系统配置可视化（后端 + web 前端）

新增「系统管理 → 系统配置」页，首批纳入四类配置（用户点名的跨域、验证码 + 排查纳入的注册/同时登录/IP 归属地）：

| 配置 | 参数键 | 热生效方式 |
| --- | --- | --- |
| 跨域来源白名单 | `sys.global.corsOrigins`（JSON 数组） | 动态 CORS 中间件，进程内 30 秒缓存 |
| 跨域来源正则 | `sys.global.corsOriginRegex` | 同上 |
| 登录验证码 | `sys.account.captchaEnabled`（既有键） | 读取点本就查 Redis 缓存，天然热生效 |
| 允许用户注册 | `sys.account.registerUser`（既有键） | 同上 |
| 允许账号同时登录 | `sys.global.sameTimeLogin` | 读取点改为动态读取 |
| 操作日志 IP 归属地 | `sys.global.ipLocationQuery` | 读取点改为动态读取 |

**实现要点**：

- 动态 CORS（`middlewares/cors_middleware.py` 重写为 `DynamicCorsMiddleware`）：配置来源优先级 Redis > 环境变量启动快照 > 默认；预检 OPTIONS 命中回 204（回显 Allow-Methods/Headers——`*` 与 credentials 组合浏览器不认）、未命中回 400；实际请求命中附 CORS 头；Redis 故障/非法正则自动回退环境快照，跨域行为不因缓存故障失效；
- 同时登录读取点三处改动态（`login_controller` 登录签发、`login_service.get_current_user` token 校验热路径、`verify_2fa_controller` 二次验证签发）；IP 归属地读取点（`log_annotation`）改动态；均为 async 上下文直接读 Redis；
- **零 SQL 交付**：菜单经 `module_admin/perms.py` 代码注册（`admin.system.globalconfig` C 菜单 + edit F 按钮），启动 `sync_registered_menus` 幂等同步；sys_config 种子键由 `GlobalConfigService.ensure_param_config_rows` 启动幂等补齐（值取 env 当前口径，沿用 2FA 域模式）；
- 未配置回退：`sys.global.*` 键在缓存无值/空串时回退对应环境变量，存量部署升级后行为不变。

**新增/修改文件**：`module_admin/entity/vo/global_config_vo.py`（GlobalConfigKey + GlobalConfigModel）、`module_admin/service/global_config_service.py`、`module_admin/controller/global_config_controller.py`（GET/PUT /system/globalConfig）、`middlewares/cors_middleware.py`、`module_admin/perms.py`、`server.py`（注册 + 启动种子）、`module_admin/service/login_service.py`、`module_admin/controller/login_controller.py`、`module_admin/controller/verify_2fa_controller.py`、`module_admin/annotation/log_annotation.py`、`web/src/api/system/globalConfig.js`、`web/src/views/system/globalconfig/index.vue`。

## 涉及文件（问题一）

- `app/src/utils/logger.js`（清空代数 + 不等待 + 删除重试）
- `app/src/pages/app-log/app-log.vue`（清空按钮 loading/置灰 + 完成后刷新验证）
- `web/public/docs/mobile_app.md`（运行日志清空描述）

## 验证

- 动态 CORS 九场景端到端（TestClient + 模拟 Redis）：env 回退放行/拒绝、DB 白名单命中/未命中（清空 regex 后本机也被拒）、非法正则回退、Redis 故障回退、实际请求附头、无 Origin 直连，全部符合预期；
- GlobalConfigService 纯逻辑：布尔解析口径、非法来源/正则拦截、camelCase 响应契约（captchaEnabled/corsOriginRegex/corsOrigins/ipLocationQuery/registerUser/sameTimeLogin）、缓存优先/env 回退；
- ruff：改动文件全部通过（剩余 6 个经 stash 基线对比确认为存量，含 server.py 的 I001 已 --fix 清零）；`import server` 加载通过；
- app `build:h5` 通过；web `build:prod` 被存量问题阻塞（已提交的 `views/unidata/index.vue` 引用未安装的 `sql-formatter`，与本次无关），改用新增文件 node --check 语法校验通过。

## 已知边界

- 跨域配置 30 秒收敛窗口内多 worker 短暂口径不一致，属预期设计；
- 「同时登录」开关切换期间，切换前签发的 token 按签发口径校验，部分已登录端可能需重登一次；
- web 完整构建需先解决 unidata 页面的 sql-formatter 依赖（存量问题，建议补进 package.json 并提交）；
- 未做真机回归：清空速度/防复活需在真机复现验证（清空应毫秒级、按钮置灰、失败提示可重试）。

---

# 2026-10-24 追加二：运行日志存储底座重写（plus.io 文件 → uni storage 键值存储）

## 追加背景（真机复测仍复现）

用户真机复测：清空仍卡约 5 秒、旧日志仍未真的清理掉、页面还能看到其他服务的历史数据（且混在一起无区分）、清空后页面上历史数据依然可见。

## 根因结论

问题不在清空逻辑写法，而在**存储底座本身**：此前日志落在 plus.io 文件系统（`_doc/logs/`），其 API 在真机上有三类系统性缺陷——

1. **回调丢失**（切后台/挂起/占用场景常态）：任何一步 IO 撞上即卡满 5 秒超时（清空每文件最多重试 2 次 = 最多 10 秒）；
2. **写入句柄锁死**：一次 error 触发的落盘 createWriter 回调丢失后句柄挂起，后续 `remove()` 持续因占用失败；
3. **remove 不可靠**：分不清"删成功没回话"还是"真失败"，失败还被静默降级 → 文件残留 → 读取照常返回旧内容（"清空了还能看到"）。

另有一设计盲区：旧版按**服务名**分文件，两个服务条目**名字相同**时写同一文件，天然混写无区分。

前两轮修复（清空代数、删除重试、内存归属过滤）解决的是竞态与归属，底座不稳的问题无法在文件方案内根治，故按用户确认的方案换底座。

## 方案实施（用户已确认：清空全部 + 保留历史服务回看）

**存储层重写（`app/src/utils/logger.js`）**：

- 日志数据改存 uni 键值存储（同步原子 API，无回调丢失/句柄锁死问题）：
  - `applog_data_<scopeId>`：服务日志文本（上限约 20 万字符，超限砍旧一半按整行切分）；
  - `applog_meta_<scopeId>`：服务展示信息 {name, host, updatedAt}，供查看页"日志服务切换"下拉；
- **服务隔离改按地址哈希**（scopeId，与 storage.js 服务作用域同算法 `scopeIdOf`，已导出复用）：名字重复的两个服务地址不同、日志依然隔离——修正重名混写盲区；
- 删除全部 plus.io 异步设施（IO 超时包装、落盘链、清空代数、文件大小探测）：`doFlush` 变同步、`flushLogger` 变同步、读取/清空同步原子——清空毫秒级必成功，读取永不挂起，"一直加载中"类问题整体消失；
- 行归属快照：pendingLines 行内携带记录时的 {scopeId, name, host}，切换服务后 flush 的旧批次仍写入正确的服务（meta 不串）；
- **旧版 plus.io 目录迁移清理**：模块加载 + 首次 log() 时一次性 `removeRecursively` 删除 `_doc/logs/`（fire-and-forget，失败静默——旧文件无害残留）；
- **H5 端顺带获得真实落盘**（uni storage 在 H5 = localStorage，此前 H5 只有内存缓冲）。

**页面适配（`app/src/pages/app-log/app-log.vue`）**：

- "日志文件切换"改为"**日志服务切换**"（显示 `服务名（域名）`，按最近写入倒序，保留历史服务回看）；
- 统计口径：内存条数 + 当前服务日志字符占用；
- 清空语义：**清空全部服务的日志**（确认弹窗明确"全部服务（含历史服务）"），同步删除 + 完成后自动重新加载校验；按钮 loading/置灰保留；failed 分支保留为防御性（同步 API 正常为空）。

## 验证

- `npm run build:h5` 构建通过；app-log.vue 无旧标识符残留（grep 自查），plus.io 引用仅存在于迁移清理函数与注释中；
- 循环依赖自查：logger → storage（scopeIdOf）→ server-event/constants，无环；
- 语义自查（代码走查）：清空 = 枚举 `applog_` 前缀逐 key `removeStorageSync`，同步必成功；服务切换按 scopeId 读数据 key，混写与串读路径均已消除；
- 真机回归项：清空速度（应毫秒级）、清空后列表立即为空、服务重名场景隔离、H5 端落盘与切换。

## 已知边界

- 单服务日志上限约 20 万字符（约与旧 200KB 文件口径相近），更早日志被环形丢弃；
- uni storage 总容量（App 端充足，H5 localStorage 约 5MB/站点）在服务数极多时仍需留意，一般几个服务 × 20 万字符远低于限额；
- 旧 plus.io 目录清理为 fire-and-forget，个别真机若删除失败仅残留私有目录空间（不再被读取，不影响任何功能）。

## 追加（同日晚）：回显空白修复 + B 类 5 键补齐

- **回显空白根因**：后端 `ResponseUtil.success(model_content=...)` 把 Pydantic 字段**平铺到响应顶层**（`{code, msg, captchaEnabled, ...}`，无 data 包裹），而 web 端 request 拦截器 `Promise.resolve(res.data)`、页面读 `res.data.xxx` → data 恒 null。修复：GET 改 `ResponseUtil.success(data=result.model_dump(by_alias=True))`。
- **B 类 5 键补齐**（用户确认迁移）：注册默认部门/角色/岗位（`sys.account.registerDefault*`）、登录 IP 黑名单（`sys.login.blackIPList`）、账号初始密码（`sys.user.initPassword`）纳入 GlobalConfigKey/Model/GET/保存/启动种子——此前这 5 键仅在 apitest.sql 全量初始化落库、dev 等运行库不补齐，正是"dev 库配置不全"的实例。页面新增「注册与账号初始化」分组。
- **盘点结论**（写回代码注释与文档）：blackIPList 代码实际口径是**逗号分隔精确匹配**（SQL 备注的";分隔、通配/网段"未实现，页面说明按实际实现）；`sys.user.initPassword` 后端**无消费方**（用户管理新增页 initPassword ref 恒 undefined，历史断链），配置值待链路接回后生效。
- 验证：model_dump(by_alias) 序列化与回显值实测（全新库回退种子 / 已保存值回显）；ruff 通过；import server 通过；前端语法与模板引用一致性检查通过。

## 追加（同日）：桌面设置入口（存储+比对双 Tab）与统计时间口径可视化

- **桌面用例页**：工具栏「截图存储」按钮升级为「桌面设置」（新权限 `hrm:desktopCase:config`，独立于用例编辑权限，经 perms.py 注册启动自动同步）——弹窗内两个 Tab：「截图存储」（原内容）与「比对配置」（`hrm.desktop.compare.default` 的 12 字段表单：算法开关/判定阈值/预处理，各字段带用途说明，顶部说明三层覆盖关系）。后端新增 GET/PUT `/hrm/desktop-case/compare-config`（service 复用 `_default_compare_config` 读取与按键 upsert 保存，对齐 storage-config 模式）；storage-config 两接口权限从 detail|edit 改为 `hrm:desktopCase:config`。用户说明新增 `web/public/docs/desktop_case_settings.md`。
- **工单统计页**：工具栏新增「时间口径」按钮（新权限 `ticket:statistics:timeConfig`）→ 弹窗维护 `ticket.statistics.time.config`（默认范围模式/滚动天数/业务周起始星期与时刻/默认窗口/周趋势分桶，联动显示）——该键此前只有 GET 读取、无保存入口。后端新增 PUT `/ticket/statistics/time-config`（模型 `TicketStatisticsTimeConfigModel` 接口层校验 + `TicketStatisticsTimeUtil.save_config` normalize 兜底 upsert；该键走 DAO 直查库不走 Redis 缓存，保存即生效），保存成功后自动重拉口径并按新口径刷新当前统计。用户说明更新 `web/public/docs/ticket_statistics.md` 3.2 节。
- 验证：权限码注册自检（get_all_auth_perm_codes 含两新码）；比对配置 camelCase 12 字段与 JSON 序列化实测；口径模型校验（非法天数/时刻格式被接口层拦截）与 normalize 历史脏数据兜底实测；ruff 7 文件 18 错误经 stash 基线对比零新增；import server 加载通过；前端 4 文件语法与模板引用检查通过。
- 遗留：动态键治理（browser.session 迁 Redis/独立表 + 滚动过期、runtime.profile 迁独立表）已确认在用、另行排期；桌面用例模块整体用户文档（用例管理/执行/录制）仍缺，本次仅补设置功能文档。

## 追加（10-25）：日志拉取商家清单与参数示例可视化

- **背景**：`ticket.logPull.vendors`（发起拉取的商家下拉来源）与 `ticket.logPull.parameterExamples`（参数示例选择器数据源）此前只有启动种子与 options 读取，无任何保存入口，只能参数页手编 JSON。
- **实现**（对齐桌面设置模式）：后端新增 GET/PUT `/ticket/log-pull/vendor-config`（一次读/存两个键，`TicketLogPullVendorConfigSaveModel` 契约；service `get/save_vendor_config_services_async` 复用 options 同款 normalize 清洗：trim/剔空行/商家编号去重；DAO 复用 `save_config_row_async`；DAO 直查库保存即生效）；前端日志拉取记录页工具栏新增「拉取配置」按钮 + 弹窗（商家清单与参数示例行式增删编辑），保存成功后回显清洗结果并刷新发起弹窗的商家/参数示例下拉。
- **权限**：复用既有 `ticket:logpull:config`（日志拉取配置，与门店配置同权），零权限新增。
- 验证：模型 camelCase 序列化与保存清洗逻辑（重复编号/空行剔除）实测；ruff 改动文件清零（含 --fix 修 import 排序与超长行）；前端语法检查通过。
- 文档：`web/public/docs/ticket_log_pull.md` 配置项章节新增说明。
