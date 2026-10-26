---
title: 工单评论发图片（飞书存储）
type: feature
source_type: mixed
created: 2026-10-25
updated: 2026-10-25
related:
  - entities/services/ticket-domain.md
  - flows/ticket-automation-flow.md
---

# 工单评论发图片（2026-10-25 一期）

## 需求与约束

工单详情页评论支持发图片；图片发到飞书；本地无文件存储，只存飞书内容键。产品决策：一期内部评论不支持图片。

## 前期实测（2026-10-25，dev 应用）

- `POST /im/v1/images`（image_type=message）上传通过，dev 应用已具备图片上传权限（无需补 im:resource 审批）；
- `image_key` 上传响应同步返回，同秒可 `GET /im/v1/images/{image_key}` 下载（应用自传图无需 message_id）；
- `POST /im/v1/messages/{id}/reply` 响应同步携带新消息 message_id（既有文本回帖生产已依赖）。

## 架构（与入站图片方案对称）

```
web 评论输入区（el-mention + 图片条，选择/粘贴/拖拽）
  └─ 选图即传 POST /ticket/comments/image
       └─ TicketCommentImageService → TicketSyncNotifyService.upload_feishu_image_async
            └─ POST /im/v1/images → image_key（前端持有，随发布提交）
发布评论 POST /{ticket_id}/comments
  └─ TicketCommentImageService.normalize_comment_attachments：
       内部评论带图拒绝 / image_key 去空去重 / 上限 9 张
       attachments.comment_images = [{image_key}]
       attachments.media_content = JSON字符串(post_media=[{image_key}])   ← 与入站 post 评论同构
  └─ 落库后（事务已提交）出站同步线程：
       sync_local_comment_outbound
         ├─ bitable stepReason：纯文本 + "[图片]"/"[图片]xN" 占位
         └─ 飞书群话题：单条 post 富文本回帖
              行1 = 操作人前缀 + 正文（<at> 标签字符串 → build_post_text_elements 拆 text/at 元素）
              行N = 每图一行 {"tag":"img","image_key":...}
本地查看 GET /ticket/comments/{comment_id}/media/url?mediaIndex=N
  └─ post_media 命中且无 message_id（本地自传图）→ GET /im/v1/images/{image_key} 直连下载
     （30 分钟进程内缓存，键 direct|{image_key}；入站群消息图片仍走 resources 代理，路径未动）
```

## 关键设计决策

1. **media_content 存 JSON 字符串而非 dict**：入站 post 评论即该形态，前端 `hasCommentMedia/commentMediaItems` 与后端 `build_post_media_queries` 均按字符串解析，双向零改动兼容。
2. **不回写 reply message_id**：出站线程约定"外发后不写库"；展示走直连下载不依赖 message_id，回帖 messageId 仅落日志。
3. **纯文本路径零改动**：出站仅当 `comment_images` 非空才走 post 分支，文本回帖（含 @ 真实替换、操作人前缀）逐行保持原逻辑。
4. **@提及复用单一匹配源**：post 元素构建不做二次占位匹配，直接解析既有 `replace_text_mentions_with_at_tags` 产物（`<at user_id="...">` 字符串），避免两套匹配语义漂移。
5. **粘贴防误传**：剪贴板有图片且 text/plain 为空才采集，避免 Word/网页富文本复制夹带整页位图。
6. **上传时机=选图时**：发布时 image_key 已就绪，发布接口保持纯 JSON；"先上传后入库"保证有图必有键。

## 变更文件清单

- 后端：`ticket_sync_notify_service.py`（post_rows 回帖 + upload_feishu_image_async）、`ticket_feishu_group_member_service.py`（build_post_text_elements）、`ticket_comment_image_service.py`（新增：校验/归一化/上传编排）、`ticket_message_sync_service.py`（出站分支 + bitable 占位）、`ticket_service.py`（add_comment 双变体入口归一化）、`ticket_crud_controller.py`（POST /comments/image 静态路由前置 + 媒体直连分支）、`ticket_comment_media_url_service.py`（get_uploaded_image_async）。
- 前端：`api/ticket/ticket.js`（uploadTicketCommentImage）、`TicketDetailCommentsTab.vue`（图片条/粘贴/拖拽/内部评论清空/纯图放行；展示区零改动）。
- 测试：`server/tests/test_ticket_comment_image.py`（元素拆分/归一化/校验/上传/直连缓存/post 契约/出站分支 + 纯文本回归）。

## 二期：移动端发图（2026-10-25 同日）

App 端评论弹层补齐发图（此前只能看图；展示侧 `commentMediaItems` 本就解析 post_media 字符串，零改动）：

```
评论弹层「＋」 → uni.chooseImage(count=剩余额度, sizeType=compressed)
  └─ uploadTicketCommentImage(filePath)
       └─ utils/request.uploadFile（uni.uploadFile 封装：Bearer token、401 清凭证跳设置面板、
          服务纪元快照防跨服务提示泄漏、res.data JSON 字符串 parse、业务失败 toast）
            └─ POST /ticket/comments/image → image_key 回填图片条
提交 → attachments.comment_images=[{image_key}]（与 web 同契约，后端零改动）
```

- 允许纯图评论；内部评论勾选时图片条隐藏并清空（`commentInternal = !commentInternal` 内联写法改为 `toggleCommentInternal()` 以挂清空逻辑）；
- 无本地存储清理负担：tempPath 为 uni 临时文件，由系统回收；web 端的 objectURL revoke 在移动端不适用；
- 上限/类型/大小校验全部复用后端（移动端不做前置 MIME 判断，compressed 由 uni 压缩）。

## 边界与二期（更新）

- ~~移动端发图留二期~~：已完成（本篇二期章节）；移动端展示侧经同一媒体接口自动可看图；
- Web 行内图文混排编辑器（Tiptap 备选）仍为独立决策项：需重建 @群成员联想并把评论展示改为片段穿插渲染，另行排期；
- 上传成功但回帖失败：评论本地可见（图可看），飞书缺一条回帖，与文本出站失败语义一致；
- `resources` 接口对应用自发消息取媒体未实测（方案不依赖，直连下载已实测兜底）。

## 用户文档

`web/public/docs/ticket/ticket-attachment-comments.md`「三点六、评论发图片」；更新记录 `web/public/docs/updates/2026-10-25-ticket-comment-image.md`。
