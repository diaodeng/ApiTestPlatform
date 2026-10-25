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

## M3 web 编辑器（Tiptap，待 M1/M2 交付后启动）

- `@tiptap/vue-3 + starter-kit + image + mention`（gzip 约 100-130KB）替换 el-mention：图片节点插在光标处（上传复用 `/ticket/comments/image`，节点存 imageKey）、@人为 mention 节点（联想接群成员搜索，弹层自绘）；
- 发布序列化：按文档序生成 `segments` + 派生 content 占位符 + comment_images；粘贴截图/拖拽由 Tiptap 原生接管；maxlength 自接 characterCount；Ctrl+Enter 快捷键插件；
- 后端出站 post 构建升级为按 segments 逐段穿插（飞书 post 单行支持 text/at/img 混排）→ 群话题真行内图文；bitable 正文占位原位内联；
- 回归重点：IME 输入、文本粘贴、maxlength、@联想弹层定位/关闭、mention 节点删除、Ctrl+Enter、纯图评论、内部评论；
- 编辑器落地后，纯文本"占位符+封闭集合"方案成为其降级与序列化目标，不废弃。

## 实施状态

| 里程碑 | 状态 | 交付物 |
|---|---|---|
| M1 圈人结构化 | ✅ 2026-10-25 | segments 契约+出站优先+入站占位符切分 |
| M2 展示穿插 | ✅ 2026-10-25 | web 行内穿插+@着色；App 块级交替+@着色 |
| M3 web 编辑器 | ⏳ 待启动 | Tiptap + 出站行内穿插 |
