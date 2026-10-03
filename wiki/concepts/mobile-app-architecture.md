---
title: 移动端 App 架构
type: concept
created: 2026-10-03
updated: 2026-10-03
---

# 移动端 App 架构（uni-app）

## 定位

`app/` 目录是基于 uni-app（Vue3 + Vite）的移动端应用，一套代码编译 Android / iOS 原生 App（后续可扩展编译微信/飞书小程序与 H5）。第一版覆盖工单查看与处理，后续规划用例执行、报告查看。

## 技术选型

| 项 | 选择 | 说明 |
| --- | --- | --- |
| 框架 | uni-app 3.x（Vue3 + Vite） | 与 web 端 Vue3 技术栈一致，零额外学习成本 |
| UI | 原生内置组件 + 自写样式 | 第一版不引入 UI 库，控制包体；列表/表单场景内置组件足够 |
| 状态 | 页面内 ref + storage 封装 | 无全局状态管理依赖，token/用户信息/服务器地址走 `utils/storage.js` |
| 网络 | `utils/request.js` 统一封装 | 基于 `uni.request`，自动拼基址、带 Bearer token、解析统一响应、401 兜底 |

## 目录结构

```
app/src
├── App.vue              # onLaunch 启动分发（未设置服务器地址或未登录 → 登录页）
├── pages.json           # 页面注册（无 tabBar，列表页为首页）
├── manifest.json        # 应用名/版本/Android 权限/iOS ATS 例外
├── constants/index.js   # 存储键、响应码、工单状态枚举（与 web 端 constants.js 对齐）
├── utils
│   ├── storage.js       # uni storage 封装 + 业务语义化（getServerUrl/setToken/clearAuth 等）
│   └── request.js       # 请求封装：基址拼接、Bearer 头、{code,msg,data|rows,total} 解析、401 → reLaunch 登录页
├── api
│   ├── auth.js          # /captchaImage、/login（OAuth2 表单）、/getInfo、/logout
│   └── ticket.js        # /ticket/list、/ticket/{id}、assign、status、comments
└── pages
    ├── login/login.vue  # 登录页（含服务器地址设置 + 验证码分支）
    ├── ticket/list.vue  # 工单列表（关键字搜索防抖 + 状态横滑筛选 + 下拉刷新 + 上拉分页）
    ├── ticket/detail.vue# 工单详情（信息卡 + 描述 + 评论/协同消息 Tab + 评论/流转/转派弹层）
    └── mine/mine.vue    # 我的（用户信息、服务器地址修改、关于、退出登录）
```

## 与后端的对接契约（实测口径）

- 登录：`POST /login`，`application/x-www-form-urlencoded`（OAuth2 密码表单），字段 `grant_type=password&username&password&code&uuid`。
  **实测成功响应令牌字段为 `token`**（`response_model=Token` 声明的 `access_token` 并未出现在响应体），App 端已做双字段兼容。
- 验证码：`GET /captchaImage`，返回顶层扁平 `{ code, msg, captchaEnabled, img, uuid }`，`img` 是 **base64 的 SVG**（不是 GIF），渲染用 `data:image/svg+xml;base64,`。
- token 传递：`Authorization: Bearer <jwt>`；后端 `__resolve_auth_credential` 按 scheme 分流 jwt/api_key。
- 列表：`GET /ticket/list`，camelCase 查询参数（`pageNum/pageSize/status/keyword/sortField/sortOrder`），返回 `{ code, msg, rows, pageNum, pageSize, total, hasNext }`。
- 详情：`GET /ticket/{id}`，返回 `data` 内含基本信息 + `messages/snapshots/latestSnapshot/similarTickets`。
- BIGINT 主键（`ticketId` 等）以字符串传递，禁止 `Number()` 转换（当前实测值尚未超出 2^53，但按项目约定执行）。

## 关键设计决策

1. **服务器地址运行时可配**：存本地 storage（`app_server_url`），登录页与"我的"页均可修改；修改地址后强制清凭证重新登录（基址变更后旧环境 token 无意义）。
2. **401 双通道兜底**：HTTP 401 与业务码 `code=401` 都走 `redirectToLogin`（清凭证 + reLaunch 登录页），并用 `isRedirectingLogin` 防重复跳转。
3. **明文 HTTP 支持**：Android 已声明 `INTERNET` 权限；iOS Plist 配置 `NSAllowsArbitraryLoads=true`，内网 `http://` 地址可用。
4. **超时口径**：登录 90 秒、详情 120 秒（后端 bundle 中相似工单查询在向量 missing/stale 时会**同步外呼 embedding 刷新**，慢环境下耗时可达分钟级），其余默认 30 秒。

## 构建与运行

```bash
cd app
npm install
npm run dev:h5      # H5 开发调试（浏览器移动模拟）
npm run build:h5    # H5 构建
npm run build:app   # App 打包（需 HBuilderX 云打包或本地原生工程）
```

H5 本地联调注意：后端 CORS 白名单需包含 dev server 来源（`server/.env.dev` 的 `APP_ORIGINS` 已追加 `http://localhost:5173` 与 `http://127.0.0.1:5173`）。

## 已知问题与后续规划

- **详情接口在 dev 环境可能极慢或 500**：根因在后端 `get_ticket_messages_bundle_sync` → `TicketSimilarityQueryService.search_similar_tickets_by_ticket`，向量缺失时同步外呼 embedding 刷新；同步会话（`get_db`）在外部超时后连接失效触发 `PendingRollbackError`。属于后端既有问题，与 App 无关，web 端同样受影响。
- V1.5 规划：用例执行触发 + 轮询进度 + 日志查看（执行为异步任务，App 轮询即可）。
- V2 规划：报告列表 + uCharts 图表。
- 推送：unipush 2.0（厂商通道）；版本更新：Android 应用内 APK 走自家 server 下载（勿用 Gitee 私有仓库，有 404 前科）。
