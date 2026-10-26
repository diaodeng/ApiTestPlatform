# 2026-10-26 飞书同步评论 @ 着色修复与 @ 搜索去重/群归属标识

## 变更主题

两块修复/增强：① 飞书群消息（尤其带图片的 post 富文本）同步入库的评论 @ 人恢复特殊颜色显示；② 评论 @ 人搜索候选去重（同一人多群只显示一行），并新增「不在本群」标识。

## 背景与根因

### 问题①：飞书消息 @ 人无着色

- 10-25 b0aab45f 引入入站按飞书占位符精确切分（`_build_text_segments_from_mention_keys`）后存在回归：**text 消息正文含 `@_user_N` 占位符可精确切分；post 富文本的 mentions 也带 key 但正文渲染的是 `@姓名`（无占位符），该方法返回"整段 text"非空列表，调用方误判切分成功跳过按姓名回退切分**，post 消息的 @ 人片段全部丢失（prod 实锤：近 60 条含 @ 的入站评论中 4 条 post 全部只有整段 text 片段，mention 元信息只存在于 `attachments.mentions` 数组）。
- 前端 `commentMentionMeta` 只从 segments 读 mention 片段、不读 `attachments.mentions` 数组，回退数据着色失败。

### 问题②：web 搜索候选重复

- 群成员缓存表唯一键是 `(chat_id, open_id)`，同一人在 N 个已同步群有 N 行；搜索接口按行原样返回，web 编辑器（CommentRichEditor）未去重导致"有多少个群就重复多少行"；app 端此前按姓名排重所以正常。

## 修复/增强内容

- **后端（问题①）**：`_build_text_segments_from_mention_keys` 增加 `pattern.search(text)` 预检——正文无占位符直接返回空列表，让 bundle 正确回退按姓名切分。post 消息 @ 人恢复 text/mention 片段（新入库消息生效；bitable 回写同时获得富文本 mention 形态增强）。
- **前端（问题①，web+app）**：`commentMentionMeta` 增加 `attachments.mentions` 数组兜底数据源——覆盖已入库的存量 post 消息（不重放也能着色）。
- **后端（问题②）**：`search_members_async` 按 open_id 聚合去重（同一飞书应用 open_id 全群相同），每行汇总 `chats` 列表（该人所在已同步群）；去重后截 limit。新增可选 `ticketId` 参数：解析该工单最新锚点群（与出站话题回帖同源同口径），为每个成员附加 `inAnchorChat`（是否在锚点群；工单无锚点为 null）。出站链路直调 DAO 按群行取不受影响。
- **前端（问题②，web+app）**：web 编辑器候选展示"姓名（邮箱）"+ `inAnchorChat === false` 时附"⚠ 不在本群"提示；app 候选排重从姓名改为 openId（同名不同人保留区分），候选带"不在本群"橙色角标。两端均携带工单 ticketId 调搜索接口。**仅提示不拦截**：出站为话题评论，@ 群外成员飞书侧不产生红点提醒（单存成员缓存的动机）。

## 接口变更（向后兼容）

- `GET /ticket/sync/group-members/search`：新增可选 query 参数 `ticketId`；响应行 `chatId` 字段移除、新增 `chats`（数组）与可选 `inAnchorChat`（true/false/null）。旧调用方（未传 ticketId）仅行为从"多群多行"变为"聚合一行"。

## 涉及文件

- 服务端：`ticket_message_sync_service.py`（mention_keys 预检修复）、`ticket_feishu_group_member_service.py`（聚合去重+锚点群解析 `get_ticket_anchor_chat_id_async`）、`ticket_sync_controller.py`（搜索接口 ticketId 参数）
- web：`CommentRichEditor.vue`（ticketId prop+不在本群提示）、`TicketDetailCommentsTab.vue`（ticketId 传递+mentions 兜底）、`api/ticket/sync.js`
- app：`pages/ticket/detail.vue`（mentions 兜底+openId 排重+不在本群角标）、`api/ticket.js`（ticketId 参数）
- 测试：`test_ticket_comment_segment.py` 新增 3 用例（post 无占位符返回空、bundle 端到端 post 回退按姓名切分、text 占位符路径不回归）

## 部署注意

- 服务端重启即生效（无 SQL/新依赖）；新入库的 post 消息即恢复着色，存量 post 消息靠前端 mentions 兜底着色（无需数据订正）；
- web 需重建 dist，app 需重新打包。
