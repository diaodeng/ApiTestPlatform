# 三方登录（企业微信/飞书扫码）设计文档

> 状态：一期企业微信扫码（2026-12-01）；二期飞书扫码 + 飞书客户端内免登（2026-12-04，未部署）

## 1. 目标与范围

- 登录方式从单一账号密码扩展为「账号密码 + 企业微信扫码」双通道，一期仅接企业微信（WW 扫码登录），微信开放平台、飞书 OAuth、app(uni-app) 端为二期预留。
- 首次扫码登录策略（用户确认口径）：
  - 已绑定 → 直接登录签发 token；
  - 未绑定 + 邮箱匹配到已有账号 → **不自动绑定**，提示「该邮箱已存在账号，请登录后在个人中心-账号绑定中完成绑定」；
  - 未绑定 + 无邮箱匹配 → 受 `autoRegister` 开关控制：开启时自动注册新账号（部门/角色/岗位沿用注册默认值键）并登录；关闭时提示先登录后绑定；
  - 企业微信侧邮箱缺失 → 无法匹配/注册，统一提示先登录后手动绑定。
- 2FA 联动：三方登录不经过 `/login` 的 `check_login_2fa` 判定，天然不叠加二次认证（OAuth 本身视为持有性认证）。

## 2. 现状基础（设计输入）

- 登录链路：唯一 `POST /login`（bcrypt + 验证码 + Redis 账号锁），签发 HS256 JWT（payload: user_id/user_name/dept_name/session_id），Redis 会话键按「允许同时登录」开关取 session_id 或 user_id 口径；校验链 `LoginService.__get_current_user_by_jwt` 零改动复用。
- 用户模型 `SysUser` 无三方身份字段 → 新增独立绑定表（不动 sys_user）。
- 免鉴权机制为「路由声明时指定」模式（无全局白名单），公开路由不挂 `get_current_user` 依赖。
- 菜单/权限为代码注册（`module_admin/perms.py` + `register_menu`），配置页菜单照 `admin.system.2faconfig` 先例登记。
- 建表走启动 `create_all`（DO 显式注册进 `config/get_db.py`），配置键走 `ensure_param_config_rows` 启动幂等补齐，留档 SQL 仅参考（`server/sql/20261201_user_oauth.sql`）。

## 3. 总体流程

### 3.1 扫码登录流程

```
登录页 GET /oauth/providers        → 返回启用渠道（仅 provider/name/enabled，无凭证）
登录页 GET /oauth/authUrl?provider → 后端生成一次性 state（Redis oauth_state:{state}，300s TTL）
                                    → 拼 WW 登录 URL（login.work.weixin.qq.com/wwlogin/sso/login，
                                      login_type=CorpApp&appid=corpId&agentid=agentId&redirect_uri&state）
                                    → 前端 window.location.href 整页跳转
用户企微扫码确认 → 企微带 code&state 回跳 redirect_uri（前端路由 /oauth/callback/:provider）
回调页 POST /oauth/login {provider, code, state}
   → 消费 state（读后即删，渠道不匹配也作废）
   → GET /cgi-bin/auth/getuserinfo（code→userid）
   → GET /cgi-bin/user/get（userid→name/email/biz_mail，需通讯录读权限，失败不阻断）
   → 查 sys_user_auth 绑定：
       命中 → 校验账号状态 → 复用 create_access_token 签发正式 JWT
             → Redis 会话键与 /login 同口径（同时登录开关）→ 刷新 login_date → 返回 token
       未命中 → 按 §1 首次登录策略走 email 匹配 / 自动注册分支
```

### 3.2 绑定/解绑流程（个人中心-账号绑定）

- 绑定：个人中心点击绑定 → `GET /oauth/authUrl`（复用同一 state 机制）→ 整页跳转扫码 → 回调页检测到已有 token → `POST /account/oauth/bind {provider, code, state}` → 查重（openid 已绑他人/本账号该渠道已绑定均拒绝）→ 落绑定。
- 解绑：`POST /account/oauth/bindings/unbind {authId, password}` → bcrypt 校验登录密码 → 校验属主 → 物理删除绑定记录。

## 4. 数据模型

### 4.1 新表 `sys_user_auth`

| 列 | 类型 | 说明 |
|---|---|---|
| id | BIGINT PK 自增（sqlite 用 with_variant INTEGER 保自增） | 绑定ID，响应序列化为字符串 |
| user_id | BIGINT 索引 | 关联 sys_user |
| auth_type | varchar(20) | 渠道（一期 'wecom'） |
| open_id | varchar(64) | 三方身份标识（企微 userid） |
| union_id | varchar(64) | 预留（企微扫码拿不到 unionid） |
| nick_name / create_time / update_time / remark | | 昵称快照、审计 |

唯一键 `(auth_type, open_id)`：一个三方身份只能绑一个系统账号；业务层另约束一个账号每渠道一条绑定。

### 4.2 sys_config 新增键

- `sys.login.oauth`（JSON，启动 ensure 幂等补齐）：
  `{"wecom": {"enabled": false, "corpId": "", "agentId": "", "appSecret": "", "redirectUri": ""}, "autoRegister": false}`
- appSecret 明文落库（sys_config 不入 git），管理端 GET 回显掩码、PUT 掩码提交时保留原值（照 2FA emailSender 先例）；保存后清除企微 access_token 缓存。

## 5. 接口设计

| 方法 | 路径 | 鉴权 | 说明 |
|---|---|---|---|
| GET | /oauth/providers | 免鉴权 | 启用渠道列表（仅开关/展示名） |
| GET | /oauth/authUrl?provider= | 免鉴权 | 授权跳转地址 + state |
| POST | /oauth/login | 免鉴权 | 扫码登录，失败响应顶层带 `errorCode`（如 OAUTH_EMAIL_EXISTS） |
| GET | /account/oauth/bindings | get_current_user | 本人绑定列表 + 可用渠道 |
| POST | /account/oauth/bind | get_current_user | 登录态绑定 |
| POST | /account/oauth/bindings/unbind | get_current_user | 解绑（body 含密码） |
| GET/PUT | /system/oauth/config | system:oauthConfig:query/edit | 管理配置（GET 脱敏） |

错误码（`user_auth_vo.py` 常量）：`OAUTH_STATE_INVALID / OAUTH_CODE_EXCHANGE_FAILED / OAUTH_PROVIDER_DISABLED / OAUTH_EMAIL_EXISTS / OAUTH_NOT_BOUND / OAUTH_AUTO_REGISTER_DISABLED / OAUTH_USER_DISABLED / OAUTH_ALREADY_BOUND`。

## 6. 后端模块结构（按 AGENTS.md 分层）

```
module_admin/
├── entity/do/user_auth_do.py            # SysUserAuth ORM（BIGINT with_variant sqlite）
├── entity/vo/user_auth_vo.py            # 契约模型、渠道常量、错误码、sys.login.oauth 配置模型
├── dao/user_auth_dao.py                 # 绑定增删查 + get_active_user_by_email（email 匹配，多命中取最小 user_id，与群成员软关联口径一致）
├── service/oauth_wecom_service.py       # 企微 API 客户端（授权URL/access_token缓存/code2user/成员详情，纯外部封装）
├── service/oauth_login_service.py       # 编排：配置读取、state 管理、登录/email分支/自动注册、绑定解绑、ensure_param_config_rows
├── service/oauth_config_service.py      # 管理端配置读写（脱敏/掩码保留/刷缓存/清token缓存）
├── controller/oauth_login_controller.py # /oauth/*（免鉴权）+ /account/oauth/*（登录态）
├── controller/oauth_admin_controller.py # /system/oauth/config
└── perms.py                             # admin.system.oauthconfig 菜单 + query/edit 按钮权限
```

- `login_service.__get_register_default_assignments` 已转公开 `get_register_default_assignments`（自助注册与自动注册共用），调用方同步更新。
- 自动注册：userName 取邮箱前缀（非法字符过滤、冲突追加 4 位随机后缀重试 5 次），nickName 取企微姓名，password 为随机 uuid 的 bcrypt（不可密码登录），邮箱写入 SysUser.email；失败按 `UserService.add_user_services` 返回信息抛 OAuthLoginError。

## 7. 前端改动

| 文件 | 内容 |
|---|---|
| api/oauth.js | providers/authUrl/login/bindings/bind/unbind/管理配置接口 |
| views/login.vue | 登录按钮下「其他登录方式」分隔线 + 企微按钮（providers 启用才显示），整页跳转授权页 |
| views/oauthCallback/index.vue | 回调页：无 token 走登录、有 token 走绑定；错误信息页内展示（showErrorMessage:false 静默全局 toast） |
| router/index.js | constantRoutes 加 `/oauth/callback/:provider`（hidden） |
| permission.js | 白名单改 inWhiteList()：精确列表 + `/oauth/callback` 前缀放行 |
| views/system/oauthConfig/index.vue | 管理配置页（开关联动显示凭证项、Secret 掩码、注意事项告警） |
| views/system/user/profile/oauthBinding.vue + index.vue | 个人中心新增「账号绑定」tab |

## 8. 安全要点

- state 一次性消费（读后即删，渠道不匹配同样作废），300s TTL；授权码仅服务端换身份，appSecret 不出后端。
- 绑定唯一性双保险：表唯一键 `(auth_type, open_id)` + 业务查重（openid 被绑他人/本账号重复绑定均拒绝）。
- 解绑需 bcrypt 校验登录密码且校验绑定属主。
- 自动注册的随机密码不可密码登录，避免"扫码即获得可登录密码的账号"绕过密码强度管控。
- 管理 GET 脱敏 appSecret；PUT 掩码保留原值。
- 企微回调域名必须在应用「可信域名」内（企微侧校验，平台侧 redirectUri 来自服务端配置不可篡改）。

## 9. 验证清单

- 单测：`server/tests/test_oauth_login_service.py`（23 用例：state 一次性/渠道匹配、配置解析与种子幂等、登录四分支、绑定查重/解绑密码、管理配置脱敏与掩码保留）。
- `uv run ruff check`（新增文件零告警；get_db.py/server.py 的 2 处告警为 HEAD 存量基线，非本次引入）。
- `npm run build:prod` 通过。
- 上线前人工验证：配置页保存/回显掩码 → 登录页出现企微入口 → 真机扫码登录（绑定/未绑定/邮箱冲突三场景）→ 个人中心绑定/解绑。

## 10. 部署欠账

服务端重启（自动建表 + 配置键补齐 + 菜单注册）+ Web 重建 dist + 企业微信管理后台配置（自建应用 corpid/agentId/secret、WW 登录开通、可信域名、通讯录读权限）+ 管理页填配置并启用 + 非管理员角色按需授权 `system:oauthConfig:*`。

## 11. 二期：飞书渠道（2026-12-04）

### 11.1 渠道差异

| 维度 | 企业微信 | 飞书 |
|---|---|---|
| 授权页 | login.work.weixin.qq.com/wwlogin/sso/login | accounts.feishu.cn/open-apis/authen/v1/authorize |
| 渠道 token | corptoken（/gettoken） | app_access_token（/authen/v2/app_access_token） |
| code 换 token | /auth/getuserinfo 直接出 userid | /authen/v2/oauth/token（grant_type=authorization_code）出 user_access_token |
| 身份接口 | /user/get（userid→name/email） | /authen/v2/user_info（Bearer user_access_token → open_id/union_id/name/email） |
| 身份唯一键 | userid | open_id（落 sys_user_auth.open_id）；union_id 落预留列 |
| state | 必须（防 CSRF/重放） | 扫码链路必须；**客户端内免登无 state，跳过校验** |
| token 缓存 | Redis `oauth:wecom:access_token:{corp_id}` | Redis `oauth:feishu:app_access_token:{app_id}` |

### 11.2 免登链路（飞书 webview）

飞书客户端内打开平台主页时 webview 自动注入一次性免登码 `code`（URL query，无 state）。登录页 `tryLarkAutoLogin()`：UA 含 `lark` 且带 `code` 且无 `state` → `POST /oauth/larkLogin {provider:'feishu', code}` → 后端 `login_by_oauth(..., skip_state_check=True)` 复用同一编排（渠道校验/换身份/绑定命中/email 匹配/自动注册全复用）→ 成功 setToken 进系统；失败静默停留账号登录页（不弹错，降级账号登录）。

### 11.3 后端改动清单

- `user_auth_vo.py`：`OAUTH_PROVIDER_FEISHU` 常量/标签、`OAuthFeishuConfigModel`（enabled/appId/appSecret/redirectUri）、`OAuthFeishuIdentityModel`（open_id/union_id/name/email）、`OAuthLarkLoginModel`（免登请求，provider 仅限 feishu）；`OAuthConfigModel` 加 feishu 段。
- 新增 `service/oauth_feishu_service.py`：纯 API 客户端（build_auth_url / get_app_access_token（Redis 缓存，提前 300s 失效）/ get_identity_by_code / clear_app_access_token / get_user_detail 预留）。
- `oauth_login_service.py`：渠道分发辅助 `_check_provider_enabled/_get_identity/_get_identity_open_id/_get_identity_open_id union/_get_identity_union_id`；`login_by_oauth` 加 `skip_state_check` 参数（免登链路）；`build_user_auth_entity` 加 `union_id` 可选参数（飞书落预留列）；种子 JSON 补 feishu 段（启动幂等，存量环境自动补齐）。
- `oauth_config_service.py`：飞书 Secret 脱敏/掩码保留原值；保存后清飞书 token 缓存。
- `oauth_login_controller.py`：新增 `POST /oauth/larkLogin`（免鉴权，log_decorator login 日志，跳过 state 校验）。

### 11.4 前端改动清单

- `assets/icons/svg/feishu.svg` 新增；`login.vue` 图标分支 + `tryLarkAutoLogin()` 免登；`api/oauth.js` 加 `loginByLark`。
- `system/oauthConfig/index.vue` 加飞书配置段（与企微段同构：开关联动、Secret 掩码占位、redirectUri 说明）。
- 回调路由 `/oauth/callback/:provider` 动态段天然支持 feishu；`oauthBinding.vue` 的 providerLabelMap 一期已预留 feishu，零改动。

### 11.5 回调路径与 hash 路由兼容（2026-12-05 实测修复）

平台前端是 hash 路由（`createWebHashHistory`），而三方授权回调落地的是 **history 形式路径**（`https://host/oauth/callback/feishu?code=xx&state=yy`，无 `#` 段）。hash 模式的 vue-router 只解析 `#` 后内容，直接进入会命中默认重定向到登录页 → **回调组件从未执行**（POST /oauth/login 不发出，表现即"确认授权后回到登录页/绑定无效"）。

修复（`web/index.html` 内联脚本，先于任何模块执行）：`pathname` 以 `/oauth/callback/` 开头且无 hash 时，`location.replace` 改写为 `origin/#<path><search>`（query 并入 `#` 后），路由器正确命中回调路由，code/state 不丢失。**redirect_uri 必须配置为不含 hash 的形式**（`https://host/oauth/callback/feishu`），改写由前端自动完成。

实测排障记录：IIFE 放 main.js 模块顶部（v2）未生效——模块 bundle 下载执行前页面已被守卫重定向（同一次加载内 hash 已变 `#/login`，IIFE 条件 `!hash` 恒假）；内联到 index.html 才保证最先执行。

### 11.6 飞书后台配置要点（复用工单推送应用时）

1. 应用「网页应用」能力开启，重定向 URL 加 `https://<域名>/oauth/callback/feishu`，主页地址设为平台首页（webview 打开时注入免登 code）。
2. 申请「获取用户基本信息」等身份权限（authen 范围）；**邮箱字段权限未开通时接口返回的 email 缺失/脱敏 → 无法 email 匹配/自动注册，只能先登录后在个人中心绑定**。
3. 免登依赖应用主页配置；仅在飞书客户端内打开才注入免登 code，浏览器直接访问不带 code 不触发免登分支。

### 11.7 二期测试

`test_oauth_login_service.py` 23→35 用例：`TestOAuthFeishu` 12 例（providers 双渠道下发、配置完整性、authUrl 拼参与 state 落库、登录绑定命中/自动注册含 union_id 落库/email 匹配不自动绑定、免登跳 state、绑定成功/渠道关闭拒绝、Secret 脱敏与掩码保留、客户端 build_auth_url 纯函数）。

## 12. 后续预留

- 微信开放平台网站应用扫码（auth_type 扩 'wechat'，需企业资质认证）。
- app(uni-app) 端 OAuth（webview + 回调 schema）。
- 企微侧 unionid 获取（当前预留列仅飞书写入）。
