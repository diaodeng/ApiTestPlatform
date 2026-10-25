# 2026-10-25 工单评论 @人结构化与图文穿插展示（M1+M2）

## 背景

1. **@人解析靠猜**：出站链路对文本做开放世界正则提取（英文空格规则会把 "@zhang test" 并成候选 "zhang test"）+ 模糊查询 + 前缀容错匹配，实测 "@zhang test 一下"（实际人名 zhang）漏 @；而 web/App 选中成员时持有的 openId 在回填文本后即丢弃。
2. **展示不穿插**：入站群消息富文本评论正文自带 `[图片]` 占位、媒体键在 post_media 有序保存，但列表渲染为"文本块+下方图片条"，顺序信息被丢弃。
3. **入站 segments 弱点**：原实现把占位符替换成姓名后再在文本里反查 "@姓名"，同名成员绑同一 openId、手打假 @ 误切。

完整三里程碑路线（含 M3 web Tiptap 编辑器）见 `wiki/features/ticket-comment-interleave-mention.md`；本文覆盖已交付的 M1+M2。

## 方案与改动

**统一契约**：本地发布评论新增 `attachments.segments`（有序 text/mention/image 片段，mention 含选定 openId）；派生 content（占位符文本）/comment_images/media_content 保持一期兼容。展示层三级回退：segments → content 占位符+post_media 现场拆分 → legacy"文上图下"。

**M1 圈人结构化**：
- `ticket_comment_segment_service.py`（新增）：mentions 校验过滤（正文未出现剔除/去重）→ 封闭集合长名优先切分 text/mention 片段 → comment_images 追加为尾部 image 片段；`ticket_service.py` add_comment 双变体在图片归一化后接入；
- `ticket_message_sync_service.py`：出站**有 segments 直接用 openId 构建 at 标签/at 元素**（mentionResolved 按片段计数），跳过"正则提取+模糊查询"猜测链路；post 回帖新增 `_build_post_rows_from_segments` 按原文顺序穿插（text/at 元素同行混排、图片独立成行、换行拆行、相邻文本合并）；无 segments 走既有回退（回归保护）；
- 入站：`_build_text_segments_from_mention_keys` 按飞书原始占位符（`@_user_1`）位置精确切分（**同名成员各归其位**），post 消息等无占位符形态回退姓名反查。

**M2 展示穿插**：
- web：`commentDisplayNodes` 三级回退——文本 span、@人主题蓝着色、图片行内 el-image（预览复用全工单切换）、文件占位行内下载链接；legacy 分支对旧数据零迁移；
- App（拍板块级交替）：`commentBlocks` 文本块（`<text selectable>` 内嵌着色 `<text>`，**保留长按复制**）、图片块独立 image（点击预览）、文件块下载链接，按原文顺序交替；不用 rich-text。

**前端提交**：web el-mention `@select` / App @弹窗选中即捕获 `{name, openId}`，提交 `attachments.mentions`（按正文实际出现的 @姓名 过滤，选完删除自然剔除）。

## 验证

- `ruff check` 改动文件全过；`pytest`：新增 `test_ticket_comment_segment.py`（封闭集合切分含 "@zhang test" 用例、出站优先级与回退、post 行穿插、入站同名占位符各归其位）+ 一期评论图片/同步回归共 **67 passed**；
- `npm run build:prod`（web）与 `npm run build:h5`（app）构建通过；
- 待人工冒烟：web 选中 @人发布 → 群话题真实 @（不再漏）→ 评论列表 @人蓝色、入站图文消息穿插显示 → App 评论图文交替 + @着色 → 旧评论展示不变。

## 已知边界

- 同名成员（两个"张三"）在纯文本+封闭集合下仍不可区分，M3 mention 节点彻底解决；
- 纯手打的 @（未从弹窗选择）无 openId，出站回退既有模糊链路（行为同前）；
- 入站 post 消息正文无占位符形态，segments 切分回退姓名反查（同名边界照旧）；
- App 编辑端维持选图模式，本地 App 发布评论图片仍追加文末（M3 后 web 编辑可穿插）。
