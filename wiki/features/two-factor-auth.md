# 二次认证（2FA/MFA）功能设计

> 状态：已实施（一期）　|　创建：2026-10-06　|　更新：2026-10-06

## 1. 目标与范围

在现有账号密码登录基础上增加二次认证（Two-Factor Authentication）能力：

- 支持渠道：**TOTP 动态口令（一期）**、**邮箱验证码（一期）**；短信 / 飞书应用私信 / 企业微信为预留扩展，一期不实现。
- **管理员层**：可视化配置是否强制启用 2FA、允许的渠道、宽限期、SMTP 发信配置；与用户层配置完全独立。
- **用户层**：在管理员允许范围内自助开启/关闭 2FA、选择渠道；**关闭时必须先通过一次当前渠道验证**。
- 管理员身份显性化：用户管理页支持"设为管理员/取消管理员"（本质绑定 role_id=1 超管角色），并配套"最后一个超管保护"与"超管强制 2FA"策略。

不在本期范围：短信真实发送、飞书私信、企业微信、记住设备（免验期）、管理员重置用户 2FA（预留接口思想，二期实现）。

## 2. 现状基础（设计输入）

| 事项 | 现状 | 位置 |
|---|---|---|
| 登录入口 | 唯一 `POST /login` | `server/module_admin/controller/login_controller.py:29` |
| Token | JWT HS256，payload: user_id/user_name/dept_name/session_id/login_info/exp，7 天 | `login_service.py:303` |
| 鉴权 | 无中间件，依赖注入 `Depends(LoginService.get_current_user)`，约 327 处 | `login_service.py:505` |
| 管理员判定 | `role_id == 1` → `*:*:*`；另有 `user_id == 1` 不可删改保护 | `user_dao.py:67`、`data_scope.py:48` |
| 配置存储 | `sys_config` 表 + Redis 缓存 `sys_config:{key}` | `config_service.py` |
| 邮件发送 | 无（新增） | — |
| 迁移 | 手动 SQL `server/sql/YYYYMMDD_*.sql`；SQLite 启动时 create_all + 种子 | `config/get_db.py:init_create_table` |
| 加密 | `cryptography` 已在依赖中，`ApiKeyUtil` 已有 Fernet 用法可复用模式 | `utils/api_key_util.py:81` |

## 3. 总体流程

### 3.1 登录 + 二次验证流程

```
POST /login（账密+图形验证码校验通过）
    │
    ├─ Login2FAService.is_2fa_required(user) 判定：
    │     · 全局开关 sys.security.2faEnabled 关闭 → 不需要
    │     · 用户已绑定（status=1）→ 需要
    │     · 强制开关开：
    │         · 用户是超管角色 且 sys.security.2faEnforcedForAdmin 开 → 需要
    │         · 全局 sys.security.2faEnforced 开 → 需要（但绑定宽限期内放行直登）
    │
    ├─ 不需要 → 签发正式 token（原逻辑不变）
    │
    └─ 需要 → 签发「2FA 中间态 token」（5 分钟）
              payload: {stage: '2fa_pending', user_id, user_name, session_id, exp}
              Redis: access_token:{session_id} = 该 token（沿用同一键空间，保证失效一致性）
              响应: {code: 200, requires2fa: true, token, methods: [...]}
              （不写 sys_user.login_date，登录日志记"待二次认证"）
                  │
        前端跳转 /verify2fa，展示渠道选择（若用户已绑定则固定）
                  │
        用户提交渠道 + 验证码
                  │
        POST /verify/2fa（携带中间态 token）
            校验通过 → 将 Redis 中 access_token:{session_id} 替换为正式 token，
            返回正式 token → 前端存 Cookie，进入系统
            校验失败 → 错误计数，5 次锁 10 分钟
```

### 3.2 用户绑定/解绑流程（个人中心-安全设置）

```
开启：选渠道（限管理员允许列表）
  → TOTP: 后端生成 secret + otpauth:// URI → 前端渲染二维码 → 用户输当前 6 位码确认绑定
  → 邮箱: 发送验证码到用户邮箱（sys_user.email，可为空则要求先补录）→ 输码确认
  → 成功：落库 sys_user_2fa(status=1)，生成 10 个恢复码一次性展示（仅此一次）
关闭：必须提交当前渠道验证码，后端校验通过才允许删除绑定记录
```

## 4. 数据模型

### 4.1 新表 `sys_user_2fa`（一行一用户）

| 字段 | 类型 | 说明 |
|---|---|---|
| user_id | Integer PK | 用户 ID（与 sys_user 一对一） |
| method | String(20) | 渠道：totp / email / sms / feishu / wechat |
| secret_enc | String(500) | TOTP 密钥 Fernet 密文；验证码类渠道为空 |
| target | String(200) | 验证码接收目标（邮箱地址 / 预留手机号等） |
| status | String(1) | 0-未启用 1-已启用 |
| recovery_codes_enc | Text | 恢复码 bcrypt 哈希列表 JSON（每个码格式 `code:bcrypt_hash`） |
| created_time / update_time | DateTime | 时间戳 |

### 4.2 `sys_config` 新增键（config_type='Y'，进 Redis 缓存）

| config_key | 默认值 | 说明 |
|---|---|---|
| `sys.security.2faEnabled` | `false` | 全局总开关 |
| `sys.security.2faEnforced` | `false` | 强制所有用户启用 |
| `sys.security.2faEnforcedForAdmin` | `false` | 仅强制超管角色用户 |
| `sys.security.2faAllowedMethods` | `totp` | 允许渠道，逗号分隔 |
| `sys.security.2faGracePeriodDays` | `3` | 强制模式绑定宽限期（天），从配置生效时间起算 |
| `sys.security.2faEmailSender` | JSON | SMTP 配置：`{"host","port","ssl","username","password","sender"}`，password Fernet 加密 |
| `sys.security.2faEnforcedAt` | 空 | 强制开关开启时写入的时间戳，用于宽限期计算 |

## 5. 接口设计

统一前缀：用户端 `/verify/2fa`、`/account/2fa`；管理员端 `/system/2faConfig`。契约全部 Pydantic 模型。

### 5.1 登录态接口（免鉴权依赖或中间态）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/verify/2fa` | 携带中间态 token 提交渠道+验证码 → 换正式 token |
| POST | `/verify/2fa/resend` | 中间态下重发验证码（60s 节流） |
| POST | `/verify/2fa/recovery` | 使用恢复码完成二次验证（每个恢复码一次性） |

### 5.2 用户端（需正式登录态）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/account/2fa/status` | 登录即可 | 当前绑定状态 + 管理员允许渠道 + 是否强制 |
| POST | `/account/2fa/setup` | 登录即可 | 开始绑定：method → TOTP 返回 secret+URI；邮箱返回"已发送" |
| POST | `/account/2fa/confirm` | 登录即可 | 提交验证码完成绑定，返回恢复码 |
| POST | `/account/2fa/disable` | 登录即可 | 关闭：必须带当前渠道验证码 |
| POST | `/account/2fa/recovery/regenerate` | 登录即可 | 重新生成恢复码（需当前渠道验证码） |

### 5.3 管理员端

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/system/2faConfig` | `system:2faConfig:query` | 读取全部 2FA 配置（密码解密回显打码） |
| PUT | `/system/2faConfig` | `system:2faConfig:edit` | 保存配置（联动校验：enforced 时 allowedMethods 非空） |
| GET | `/system/2fa/users` | `system:2faConfig:query` | 用户 2FA 绑定列表（分页） |
| POST | `/system/2fa/reset` | `system:2faConfig:edit` | 管理员重置指定用户 2FA（预留：二期开放前端入口） |

### 5.4 管理员显性化（复用现有接口）

- `PUT /system/user` 传 roleIds 含 1 即设为管理员——不新增接口，前端用户管理页增加快捷操作，调用现有 `addRole/updateAuthRole` 能力。
- 新增防呆：`user_service` 取消超管角色前检查"最后一个启用状态的超管"，是则拒绝。

## 6. 后端模块结构（按 AGENTS.md 分层）

```
server/
  common/security/crypto_util.py            # Fernet 加解密 util（无副作用）
  common/notify/email_notify_service.py     # aiosmtplib 异步邮件发送子服务
  module_admin/
    entity/do/user_2fa_do.py                # SysUser2fa ORM
    entity/vo/user_2fa_vo.py                # 全部 Pydantic 契约
    dao/user_2fa_dao.py                     # 数据访问
    service/login_2fa_service.py            # 核心：需求判定/发码/验码/绑定/解绑状态机
    controller/verify_2fa_controller.py     # /verify/2fa*（登录链路）
    controller/user_2fa_controller.py       # /account/2fa*（用户自助；/profile 前缀被上传静态目录占用）
    controller/security_2fa_controller.py   # /system/2fa*（管理员配置）
  sql/20261006_user_2fa.sql                 # 增量迁移（可选：启动已自动建表+补种子，脚本仅供运维参考）
```

- `LoginService.get_current_user` 内 JWT 分支增加中间态拦截：payload 含 `stage == '2fa_pending'` 时，仅放行 `/verify/2fa` 前缀与 `/logout`，其余抛 `AuthException('请先完成二次认证')`。API Key 路径不受影响。
- 宽限期判定：`2faEnforcedAt + gracePeriodDays` 未到期时，强制对象可直登；到期后登录直接 401 拦截并提示"必须在个人中心完成 2FA 绑定"。为避免每次登录查库开销，强制时间存 Redis。
- **默认配置自动补齐**（2026-10-06 修正）：`Login2FAService.ensure_param_config_rows` 在 lifespan 中随其他域的 ensure 一起调用（Redis 缓存初始化前），按 `config_key` 判重幂等插入 7 条默认参数；插入不指定 `config_id`（自增分配），避免与既有业务库已占用的主键段冲突（首次实现曾写死 config_id=11-17 导致 Duplicate entry，已修复）。`save_2fa_config` 同样改为按 `config_key` 更新/插入、不写死主键。

## 7. 前端改动

| 文件 | 内容 |
|---|---|
| `web/src/views/verify2fa.vue` | 二次验证页（验证码输入/重发/恢复码/渠道切换），白名单路由 |
| `web/src/router/index.js` | 新增 `/verify2fa` 静态路由 + `permission.js` 白名单 |
| `web/src/api/2fa.js` | 全部 2FA 接口封装 |
| `web/src/views/login.vue` + `store/user.js` | 登录响应 `requires2fa` 时存中间态 token 到 Cookie（独立键 `TwoFactor-Token`），跳转验证页；验证成功后替换正式 token |
| `web/src/views/system/2faConfig/index.vue` | 管理员配置页：总开关/强制/超管强制/允许渠道/宽限期/SMTP，联动显隐（遵循 AGENTS.md 配置联动规范） |
| `web/src/views/system/user/profile/security.vue` + `index.vue` | 个人中心新增"安全设置" Tab：状态卡、绑定向导（二维码/输码/恢复码弹窗）、关闭验证弹窗 |
| `web/src/views/system/user/index.vue` | 用户行操作加"设为管理员/取消管理员"（调现有角色接口，含最后超管防呆提示）；列表加 2FA 状态列 |
| `app/`（移动端） | `pages/login/verify-2fa.vue` 二次验证页 + `pages.json` 注册；`api/auth.js` 增加挑战/验证/重发接口；`utils/storage.js` 中间态令牌独立键（`app_pending_token`）并纳入 `clearAuth`；`utils/request.js` 正式 token 缺失时回退携带中间态；登录页 `requires2fa=true` 分支跳验证页 |

二维码渲染：`qrcode` npm 包（前端仅渲染 otpauth URI，不含敏感信息存储）。

**恢复码校验协议**（2026-10-06 修正）：恢复码与渠道验证码格式无法可靠区分，登录验证接口增加显式 `recovery: bool` 标志；旧实现依赖 `R-` 前缀或渠道不匹配兜底，Web 端恢复码登录在渠道匹配时会误走 TOTP 校验导致失败，已修复。

## 8. 安全要点

1. **中间态 token 越权防护**（最关键）：`get_current_user` 是唯一鉴权汇聚点，拦截逻辑集中在此处，覆盖全部 327 处依赖注入。
2. TOTP secret、SMTP 密码 Fernet 加密落库，密钥由 `JwtConfig.jwt_secret_key` 派生（与 `ApiKeyUtil` 同模式）。
3. 验证码防爆破：Redis 计数 5 次失败锁 10 分钟；验证码 5 分钟有效、一次性（用后即删）。
4. 恢复码 10 个，8 位随机，bcrypt 哈希存储，使用即作废；全部用完且无绑定渠道时由管理员重置。
5. 关闭 2FA 必须验证当前渠道——防止会话被劫持后直接关闭 2FA。
6. 频控：重发验证码 60s 节流；发码接口本身需要中间态/正式 token。
7. `user_id == 1` 的初始账号保护保留不动；新增防呆只针对"最后一个启用的超管"。

## 9. 验证清单

- ruff check 通过；前端 `npm run build:prod` 通过。
- SQLite dev 模式启动：create_all 建表 + 种子配置可见。
- 手工链路：关闭强制时默认无感登录 → 开启 TOTP 绑定 → 重新登录出现验证页 → 错误码锁定 → 恢复码登录 → 关闭需验证 → 关闭后直登。
- pending token 调业务接口必须 401。
