---
title: 工单评论图文穿插与@人结构化（M1/M2/M3 路线）
type: feature
source_type: mixed
created: 2026-10-25
updated: 2026-10-25
related:
  - features/ticket-comment-image.md
  - entities/services/ticket-domain.md
---

# 工单评论图文穿插与@人结构化（三里程碑路线，2026-10-25 拍板）

> 本文记录完整方案与实施状态。App **编辑端**维持选图模式（不上行内编辑器）；App **展示端**参与穿插改造（块级交替，拍板结论）；web 编辑器（M3/Tiptap）待 M1/M2 交付后另行启动。

## 背景与动机

1. **@人解析靠猜**：出站链路 `extract_mention_names`（开放世界正则）→ 数据库模糊查询 → `match_members_for_names`（精确+前缀容错）。实测缺陷："@zhang test 一下"（实际人名 zhang）候选被英文空格规则并成 "zhang test"，前缀匹配要求成员名以候选开头 → 不匹配 → **漏 @**。而 web/App 选中成员时明明持有 openId，回填文本后即丢弃。
2. **展示不穿插**：入站群消息富文本评论正文自带 `[图片]` 占位、媒体键在 `post_media` 有序保存，但列表渲染为"文本块 + 下方图片条"，图文顺序信息被丢弃。
3. **入站 segments 弱点**：`_build_text_segments_from_mentions` 把占位符替换成姓名后再在文本里反查 "@姓名"——同名成员绑同一 openId、手打的假 @ 会被误切。

## 统一数据契约

本地发布评论的 `attachments.segments`（有序片段）：

```json
[
  {"type": "text",    "text": "处理完成，"},
  {"type": "mention", "text": "@张三", "name": "张三", "openId": "ou_xxx"},
  {"type": "text",    "text": " 请看截图 "},
  {"type": "image",   "imageKey": "img_v3_..."}
]
```

派生兼容字段：`content`（mention→"@姓名"、image→"[图片]"，列表兜底/搜索/导出用）、`comment_images`（一期契约不变）、`media_content`（post_media JSON 串，一期渲染兼容）。**入站评论不改存储**——展示层现场从 content 占位符 + post_media 拆分。

展示层统一入口三级回退：
1. `attachments.segments`（新本地评论，text/mention/image 全量穿插）；
2. `content` 按 `[图片]`/`[文件]` 等占位符拆分 + `media_content.post_media` 按序嵌回（**入站评论、一期发布的本地评论**，占位符数与媒体数不一致时回退）；
3. legacy"文上图下"（旧数据不变）。

## M1 圈人结构化（本次实施 ✅）

- 前端：web el-mention / App @弹窗选中成员时记录 `{name, openId}`（搜索接口本就返回 openId），提交 `attachments.mentions`（按正文实际出现的 @姓名 过滤）；content 不变；
- 后端：发布归一化在**封闭集合**内长名优先切分 text/mention 片段 → 追加 comment_images 为尾部 image 片段 → 存 `segments`；出站同步**有 segments 直接构建 at 标签/at 元素**（跳过猜测链路），无则回退；
- 入站：text 消息 segments 改按飞书原始占位符（`@_user_1`）位置切分（post 消息无占位符回退姓名反查，同名边界照旧）；
- 已知边界：同名成员（两个"张三"）在纯文本+封闭集合下仍不可区分，M3 mention 节点才能彻底解决。

## M2 展示穿插（本次实施 ✅）

- **web**：`commentDisplayNodes(item)` 三级回退渲染——文本段 span、图片段行内 el-image（预览复用全单切换）、mention 段主题蓝着色；文件占位渲染为行内下载链接；
- **App（拍板：块级交替）**：按占位符/segments 把内容切块——文本块 `<text selectable>`（内嵌着色 `<text>` 实现 @着色，保留长按复制）、图片块独立 `<image>`（点击预览复用全单切换）、文件块下载链接；不用 rich-text（会牺牲 selectable 且预览事件兼容性参差）；
- legacy 分支对旧数据零迁移。

## M3 web 编辑器（2026-10-25 已实施 ✅）

- `@tiptap/vue-3 + starter-kit + extension-mention`（2.27.3，gzip 约 +100KB）替换 el-mention：仅保留段落/文本/撤销（禁用标题/加粗/列表/硬换行），评论语义纯文本；
- **图片节点**（自定义 `commentImage` 行内原子节点）：插入即上传（复用 `/ticket/comments/image`），本地 objectURL 预览 → 成功原位回填 imageKey / 失败自动删节点；粘贴截图/拖拽由 `handlePaste/handleDrop` 原生接管（仅"纯图无文本"剪贴板）；
- **@人节点**（mention 扩展 + 自绘联想弹层）：`@` 触发、300ms 防抖接群成员搜索、↑↓/Enter/Escape 导航（Escape=deleteRange 关闭）；
- 发布序列化：按文档序导出 content（mention→"@姓名"、image→"[图片]" 占位，段落间换行）+ comment_images + mentions（去重）——**提交契约与 M1 一致**，行内位置由 content 占位符精确保留，后端位置感知构建 segments；
- 后端配套：`build_comment_segments` 重写为位置感知（占位符原位消费 image_keys、多于保留文本、少则尾部追加）；`_build_post_rows_from_segments` 图片改当前行内插入（飞书 post 单行 text/at/img 混排）→ 群话题真行内图文；`_build_bitable_comment_text` 正文已含占位符时原样保留；
- composer：`CommentRichEditor.vue` 组件化（serialize/clear/removeImages/focus 暴露），发布按钮禁用由编辑器状态驱动（空内容/图片上传中）；
- 回归：pytest 71 passed（位置感知/行内混排用例）；build:prod 通过；人工冒烟清单见更新记录。

## 2026-10-26 追补：入站 post 切分回归修复 + 搜索聚合去重与锚点群标识

- **入站回归根因**：M1 引入的 `_build_text_segments_from_mention_keys` 对 post 富文本（mentions 带 `@_user_N` key 但正文渲染 `@姓名` 无占位符）返回"整段 text"非空列表，bundle 的按姓名回退（`_build_text_segments_from_mentions`）永不执行——10-25 后 post 消息 @ 人全部丢失片段着色（prod 实锤）。修复：构建 pattern 后先 `pattern.search(text)` 预检，无占位符返回空列表走回退。
- **前端兜底**：两端 `commentMentionMeta` 增加 `attachments.mentions` 数组第三数据源（key/name/openId 原始元数据），存量 post 消息不重放也能着色。
- **搜索聚合**：`search_members_async` 按 open_id 聚合（缓存表唯一键 chat_id+open_id，同一人多群多行），每行汇总 `chats`；响应行 `chatId` 字段移除、新增 `chats`/`inAnchorChat`。出站链路 `_resolve_comment_members` 直调 DAO 不受影响。
- **锚点群标识**：搜索接口可选 `ticketId` → `get_ticket_anchor_chat_id_async`（复用锚点 DAO 取最新一条，与出站回帖同口径）→ `inAnchorChat` true/false/null（null=工单无锚点不显示标识）。web 编辑器（CommentRichEditor 新增 ticketId prop）与 App @ 弹窗均传工单 ID；`inAnchorChat === false` 显示「不在本群」提示，仅提示不拦截（话题评论 @ 群外成员本就不产生红点）。
- 测试：pytest 95 passed（segment 23 + 群成员 21 + 评论同步/图片等）；web build:prod / app build:h5 通过。

## 实施状态

| 里程碑 | 状态 | 交付物 |
|---|---|---|
| M1 圈人结构化 | ✅ 2026-10-25 | segments 契约+出站优先+入站占位符切分 |
| M2 展示穿插 | ✅ 2026-10-25 | web 行内穿插+@着色；App 块级交替+@着色 |
| M3 web 编辑器 | ✅ 2026-10-25 | Tiptap 行内图文 + 出站真行内混排 |
