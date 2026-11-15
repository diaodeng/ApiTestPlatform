# 内网工具箱（Intranet Toolbox）

> 状态：P1+P2 已实现（P1：站点/书签管理 + App 内多 Tab 浏览 + 凭证托管与代登录 + SSL 探测提示；P2：适配器自动识别 + 共享站点）
> 后端：`server/modules/intranet/`；前端：`app/src/pages/intranet/`、`app/src/utils/intranet-*.js`、`app/src/api/intranet.js`

## 1. 背景与目标

在 App（uni-app，`app/` 工程）中直接打开内网自建服务的原始网页（PVE、Dockge、NginxUI、AnyLink 等），解决三个痛点：

1. 内网站点分散，没有统一入口；
2. 外部站点凭证反复登录（PVE ticket 默认 2 小时过期尤其明显）；
3. 自签证书/HTTP 站点在 WebView 中失败时用户不知道原因。

核心思路（方案 B）：凭证托管在平台后端，打开站点时由后端代登录换取票据，App 通过 evalJS 注入 cookie/localStorage，实现"点开即用"；未配置凭证的站点退化为纯浏览器打开（WebView 会话天然持久化兜底）。

## 2. 总体架构

```
App(uni-app)
  ├─ 工具箱首页（站点卡片 + 书签列表）
  ├─ Webview 容器页（plus.webview 实例池多 Tab）
  │    ├─ 代登录 → evalJS 注入票据
  │    └─ SSL 探测失败 → 提示弹窗（本次继续/开启忽略/取消）
  └─ 站点编辑页（URL/凭证/适配器/SSL开关）
        │ HTTPS(平台)
        ▼
server/modules/intranet（FastAPI）
  ├─ controller：路由 + Pydantic 契约 + 鉴权
  ├─ service：intranet_site / intranet_bookmark / intranet_login
  ├─ service：intranet_login_adapter（PVE/Dockge/NginxUI/generic 适配器）
  └─ dao：intranet_site_dao / intranet_bookmark_dao
        │
        ▼
  统一凭证体系（auth_credential + auth_credential_binding）
```

## 3. 数据模型

### intranet_site（内网站点）

| 字段 | 说明 |
|---|---|
| site_id | BIGINT 主键（响应中字符串化） |
| owner_user_id / owner_scope | personal=个人站点（仅创建者可见）；shared=共享站点（管理员维护，P2） |
| site_name / site_url | 名称与入口地址 |
| adapter | 登录适配器：`pve`/`dockge`/`nginxui`/`generic`/`none` |
| auto_login | 是否启用自动登录（需要凭证） |
| binding_id | 关联 auth_credential_binding（business_type=intranet_site，可空=纯浏览器打开） |
| ssl_ignore | 忽略 SSL 证书错误，**默认 false**；开启留痕 ssl_ignore_confirmed_at |
| enabled / sort / remark / del_flag | 常规字段 |

### intranet_bookmark（书签）

个人维度的快捷入口：`user_id`、`site_id`（可空=纯外链）、`title`、`url`、`sort`。书签与站点分离：站点承载凭证/自动登录/SSL 策略，书签只是快捷跳转（可以是站点的某个子页面）。

### 凭证复用

不新建凭证表，复用统一凭证体系：

- `auth_credential`：credential_type=`basic_auth`，密文 `{"username":..., "password":...}`（AES 加密，`credential_secret_util`）；
- `auth_credential_binding`：business_type=`intranet_site`、projection_type=`basic_auth`、target_url=站点地址；
- personal 站点绑定 owner_scope=personal（本人专属凭证）；shared 站点绑定 owner_scope=shared（与 Jenkins 共享实例同口径）；
- 删除站点即停用其关联凭证与绑定。

### 归属范围（P2）

- personal：用户自建，仅本人可见；增删改需 `intranet:site:edit`；
- shared：拥有 `intranet:shared:edit` 权限的用户维护，全员可见；代登录/探测对有 `intranet:site:list` 的用户开放（走共享绑定）；书签可关联共享站点；
- 程序化权限判定：控制器 `_has_shared_edit(current_user)`（permissions 集合含通配符或权限码），service 侧 `require_edit` 语义双保险。

### 适配器自动识别（P2）

- 新增适配器类型 `auto`（保存请求默认值）：后端 `intranet_adapter_detect.py` 按指纹探测，**落库存解析后的具体类型（不存 auto）**；
- 指纹：PVE=GET `/api2/json/version` 200+JSON 含 data.version（判据最强）；Dockge/NginxUI=首页 HTML 特征标记（小写匹配）；
- 未命中退化为 `none`（纯浏览器打开），探测异常同样退化不阻断保存；结果文案带判据（如"创建成功（PVE版本接口命中（版本 8.2.4））"）。

## 4. 后端接口

| 接口 | 方法 | 权限码 | 说明 |
|---|---|---|---|
| `/intranet/sites` | GET | intranet:site:list | 个人站点列表 |
| `/intranet/sites` | POST | intranet:site:list | 新建（含可选凭证 username/password） |
| `/intranet/sites/{siteId}` | PUT | intranet:site:list | 更新（password 留空沿用原凭证） |
| `/intranet/sites/{siteId}` | DELETE | intranet:site:list | 删除（联动停用本人凭证+绑定） |
| `/intranet/bookmarks` | GET/POST | intranet:site:list | 书签列表 / 新增 |
| `/intranet/bookmarks/{bookmarkId}` | PUT/DELETE | intranet:site:list | 编辑 / 删除 |
| `/intranet/sites/{siteId}/login` | POST | intranet:site:list | 代登录，返回注入契约 |
| `/intranet/sites/{siteId}/probe` | GET | intranet:site:list | SSL/可达性探测（TLS 错误单独返回） |

契约模型：`entity/vo/intranet_vo.py`（camelCase 别名，BIGINT ID 字符串化）。

### 代登录返回契约

```json
{
  "mode": "api",
  "ok": true,
  "inject": {
    "type": "cookie | localStorage",
    "items": [{ "key": "PVEAuthCookie", "value": "PVE:xxx...", "domain": "pve.local" }]
  },
  "landing_url": "https://pve.local/"
}
```

失败：`ok=false` + `error_code`（`credential_invalid`/`site_unreachable`/`ssl_error`/`adapter_failed`/`adapter_not_implemented`），前端映射提示文案。

### 登录适配器（`service/intranet_login_adapter.py`）

| adapter | 登录调用 | 注入目标 |
|---|---|---|
| `pve` | POST `/api2/json/access/ticket`（401 且账号无 @ 时自动补 `@pam` 重试，对齐网页默认域） | cookie `PVEAuthCookie`（解决 2h 过期） |
| `dockge` | **socket.io `login` 事件**（无 REST 登录接口，`/api/login` 为 404），JWT 回调返回 | localStorage `token`（真实前端 bundle 确认） |
| `nginxui` | POST `/api/login`（JSON，`x-nginxui-nonce`） | localStorage `token` |
| `generic` | 通用 JSON 表单 POST `{site_url}/login`（占位，实测站点可按此扩展） | localStorage `token` |
| `none` | 不登录，纯浏览器打开 | — |

适配器只做"POST 登录接口 → 解析响应 → 生成注入项"，均为纯 HTTP 逻辑（httpx async），`ssl_ignore=true` 时对内网自签证书 `verify=False`。

## 5. 前端（uni-app）

### 页面

- `pages/intranet/toolbox-home.vue`：站点卡片（名称/适配器角标/SSL 警示盾牌）+ 书签列表；长按站点/书签出操作菜单；右上角新增。
- `pages/intranet/site-edit.vue`：名称/URL/适配器/自动登录开关/账号密码/SSL 忽略开关（开启弹红字二次确认）。
- `pages/intranet/webview-container.vue`：全屏容器页，承载多 Tab。

### Tab 管理（`utils/intranet-tab-manager.js`）

- 一个容器页 + `plus.webview.create` 原生实例池：每个 Tab 独立原生 WebView，切换显示/隐藏实例，**切换零重载、状态全保留**；
- Tab 上限 9 个，LRU 关闭最久未激活；`overrideUrlLoading` 拦截 `target=_blank` 自动开新 Tab；
- 顶部悬浮栏（cover-view）：Tab 计数按钮（角标）→ tab-popup 列表切换/关闭；返回键先让 webview history back；
- H5/不支持 plus 的环境降级为 `uni.web-view` 单 Tab。

### 打开站点决策树

```
点击书签（纯外链）→ 直接开 Tab
点击站点
  ├─ auto_login 且有凭证 → POST /login
  │    ├─ ok → 开 Tab → evalJS 注入 → 跳转 landing_url
  │    └─ 失败 → 提示（可"直接打开"降级手动登录）
  └─ 未启用/无凭证 → 直接开 Tab（WebView 持久化兜底）
```

### SSL 错误处理

- 站点级 `ssl_ignore` 开关默认关闭；编辑页开启需红字二次确认（后端留痕 confirmed_at）；
- 打开站点前调用 `/probe`：TLS 错误时弹窗展示原因（自签/过期/域名不匹配），选项：「本次继续」（ssl_ignore=true 时自动放行）/「开启忽略」（跳编辑页确认）/「取消」；
- **iOS 限制**：WebView 系统层不允许跳过证书校验，弹窗只提供引导文案（装 CA/换真证书）；
- P1 说明：Android 端"本次继续"通过 ssl_ignore 置位后重新加载实现，原生 WebViewClient 拦截（onReceivedSslError 覆写）属于 P3 原生插件范围。

## 6. 安全设计

1. 密码仅存后端密文；`api` 适配器代登录场景密码永不下发设备；
2. 代登录返回的票据不落盘、不进日志（日志只记 key 名与成败）；
3. `ssl_ignore` 留痕；站点卡片对开启该开关的站点显示警示角标；
4. 接口鉴权：`LoginService.get_current_user` + `CheckUserInterfaceAuth("intranet:site:list")`，站点/书签/凭证全部强校验本人所有权。

## 7. 风险与边界

| 风险 | 对策 |
|---|---|
| iOS 无法绕过自签证书 | 文案引导装 CA/换真证书 |
| 站点改版致适配器失效 | 代登录失败降级手动登录，error_code 定位 |
| 手机不在内网/VPN | probe 可达性提示 |
| 多 WebView 内存 | Tab 上限 9 + LRU 回收 |
| binding 的 business_type 校验 | 与 Jenkins/basic_auth 同模式新增 intranet_site 类型（见 credential 模块类型约束） |

## 8. 分期

- **P1（已完成）**：站点/书签 CRUD、代登录（pve/dockge/nginxui/generic）、多 Tab、probe+SSL 提示、SSL 开关。
- **P2（已完成）**：适配器自动识别（auto 指纹探测）、共享站点（shared 范围 + `intranet:shared:edit` 权限 + 共享绑定）。
- **P3（待实施）**：Android 原生 SSL 拦截插件（本次继续/忽略细节化）、generic_form 表单填充兜底、在线状态轮询、收藏当前页。
