# 2026-10-15 工单评论：post 富文本内嵌媒体占位修复

## 背景

生产工单 INC00002131964（2026-10-15 13:37）有人在工单话题里回复了一条**纯图片的富文本（post）消息**，评论没有入库。根因：评论同步链路只对 `image/file/media/audio/sticker` 五种独立消息类型做占位兜底，而 post 富文本里的图片是嵌在正文 `content[i]` 段落中的 `{"tag":"img","image_key":...}` 元素，`_parse_post_text` 只提取 text/at/a 三类标签，图片元素产出空文本，消息在 `empty_message_id_or_text` 处被整条静默丢弃——WS 实时链路与定时对账兜底走同一处理函数，兜底同样补不回来。

## 变更内容

按方案 B（完整方案）实施，改动均在 `server/modules/ticket/service/collaboration/ticket_message_sync_service.py`：

1. **`_parse_post_text` 渲染内嵌媒体占位符**：
   - `img`（有 `image_key`）→ `[图片]`；
   - `file`（有 `file_key`）→ `[文件]`；
   - `media`（有 `file_key`/`image_key`）→ `[视频]`；
   - `audio`（有 `file_key`）→ `[音频]`；
   - 无键的空媒体元素不渲染占位。
   图文混排 post 正文与占位符按段落顺序拼接，纯图片 post 现在产出 `[图片]` 文本，正常入库。
2. **`_extract_post_embedded_media` 补齐 `media`/`audio` 标签收集**：此前只收集 img/file；现在 media/audio 以 `{"file_key": ...}` 收集（带封面 `image_key` 时保留），复用既有 `post_media` 包装结构。
3. **主链路无需改动**：同步/异步两版 handler 经 `_extract_message_text_bundle` 取文本、`_extract_media_content` 收集媒体键，2026-10-14 已建好的 `post_media` 换链（`TicketCommentMediaUrlService.build_post_media_queries`）与前端展示（`TicketDetailCommentsTab.vue` 识别 `media_content.post_media`）直接生效——post 内嵌图片在评论列表与独立图片消息一样内联显示。

## 幂等与存量说明

- 评论幂等键仍是 `sha256("feishu_thread|{message_id}")`，与消息类型无关，修复不影响已有评论去重。
- 存量被丢弃的消息不在本地库，修复上线后由对账兜底任务按 `reconcileLookbackMinutes`（默认 120 分钟）自动补录；超窗的历史消息可手动触发对账并调大 `lookbackMinutes` 参数（上限 30 天）。

## 验证

- `tests/test_ticket_comment_and_attachment_sync.py` 新增 6 个用例（纯图 post 占位、图文混排、media/audio 占位、媒体键收集、post_media 结构、端到端纯图 post 事件入库），23 个全过；
- `ruff check` 两文件通过；
- 用生产真实消息体（`om_x100b62322661393cde1eaf6444e2f17` 的 content JSON）作为端到端用例入参复现验证。

## 关联文档

- 用户说明：`web/public/docs/ticket/ticket-attachment-comments.md`（已知问题修复记录 + 内嵌媒体展示）
- wiki：`wiki/entities/services/ticket-domain.md`
