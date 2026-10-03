---
title: 2026-10-03 移动端App第一版（工单查看与处理）
type: changelog
created: 2026-10-03
updated: 2026-10-03
---

# 2026-10-03 移动端 App 第一版

## 变更概述

新增 `app/` 目录：基于 uni-app（Vue3 + Vite）的移动端应用，一套代码支持 Android / iOS（后续可编译小程序/H5）。第一版实现工单查看与处理闭环。

## 新增内容

- `app/` uni-app 工程骨架（官方 Vue3 preset）。
- 服务器地址运行时可配（存本地 storage，登录页与"我的"页可修改，修改后强制重新登录）。
- 登录：OAuth2 密码表单对接 `POST /login`，支持验证码分支（`captchaEnabled` 动态判断）；登录超时放宽到 90 秒。
- 工单列表：关键字搜索（500ms 防抖）、状态横滑筛选（全部+13 状态）、下拉刷新、上拉分页（每页 20 条）。
- 工单详情：基本信息、描述、评论/协同消息 Tab；评论、状态流转、转派三个操作弹层。
- 我的页：用户信息展示、服务器地址修改、关于、退出登录。
- 统一请求封装：Bearer token 自动携带、统一响应解析、HTTP 401 与业务 401 双通道跳登录页。

## 后端配合变更

- `server/.env.dev`：`APP_ORIGINS` 追加 `http://localhost:5173`、`http://127.0.0.1:5173`（H5 dev 联调跨域白名单）。

## 实测发现的接口口径（App 已适配）

- 登录成功响应令牌字段为 `token`（非 `access_token`），App 做双字段兼容。
- 验证码 `img` 为 base64 SVG（`data:image/svg+xml;base64,` 渲染）。

## 已知问题（后端既有，非 App 引入）

- 工单详情接口在向量缺失场景会同步外呼 embedding 刷新（`search_similar_tickets_by_ticket` 内 `vectorize_ticket`），慢环境下耗时分钟级甚至同步会话超时 500；web 端同样受影响，待后端异步化治理。

## 文档

- 设计文档：`wiki/concepts/mobile-app-architecture.md`
- 用户说明：`web/public/docs/mobile_app.md`
