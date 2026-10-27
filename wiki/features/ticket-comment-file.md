---
title: 工单评论发文件（飞书文件存储，拆分消息同步）
type: feature
source_type: mixed
created: 2026-10-26
updated: 2026-10-26
related:
  - features/ticket-comment-image.md
  - entities/services/ticket-domain.md
---

# 工单评论发文件（2026-10-26）

## 需求与约束

工单详情页评论在图片（[[ticket-comment-image]]）基础上支持发送任意类型文件（csv/excel/word/pdf/txt/zip 等），类似飞书聊天窗口的文件能力；本地无文件存储，只存飞书内容键。两个用户确认的交互决策：

1. **先校验后上传**：文件在本地先做名称与大小预校验，不支持的文件不上传飞书（避免无效文件白传）；
2. **混排确认拆分发送**：文件与文字/图片不能合并为一条消息，添加时与发送时两级弹窗确认，用户可取消。

## 关键契约（dev 群实测坐实，2026-10-26）

- `POST /im/v1/files`（multipart：file_type + file_name + file）上传任意文件换 `file_key`；file_type 白名单 `pdf/doc/xls/ppt/mp4/opus/stream`，白名单外（csv/txt/zip/json 等）统一 `stream`（扩展名归一化 `normalize_feishu_file_type`），单文件硬限 30MB；
- **post 富文本发送不支持 file 元素**：post 含 `{"tag":"file","file_key":...}` 元素发送被飞书 400 拒绝（file 元素仅存在于入站解析形态）；因此文件必须以独立 `msg_type=file` 消息（content=`{"file_key":...}`）承载；
- `GET /im/v1/files/{file_key}` 应用自传文件直连下载，字节一致（无需 message_id，与自传图能力对称）。

## 架构（在图片一期之上平行扩展）

```
web 编辑器「添加文件」按钮 → 附件芯片区（外挂，不进 Tiptap 文档）
  └─ 本地预校验（名称非空/≤30MB）→ 混排时 ElMessageBox 确认
       └─ uploadTicketCommentFile → POST /ticket/comments/file
            └─ TicketCommentFileService → TicketSyncNotifyService.upload_feishu_file_async
                 └─ POST /im/v1/files → {fileKey, fileName, fileType} 回填芯片
发布评论（attachments.comment_files = [{file_key, file_name, file_type}]）
  └─ 归一化顺序：图片 → 文件（TicketCommentFileService，向 media_content.post_media
     追加 {"file_key":...}，图片项在前，与入站 post 评论同构）→ segments（不感知文件）
  └─ 落库后出站同步线程 sync_local_comment_outbound：
       ├─ bitable stepReason："[图片]"（图）+ "[文件]"/"[文件]xN"（文件）占位并存，各自判重
       ├─ 正文 post/text 回帖一条（带图走既有 post_rows 分支，零改动）
       └─ _send_comment_files_outbound：文件逐个 send_feishu_file_reply
            （msg_type=file 独立话题回复；单个失败记 fileResults 继续发送后续）
本地查看 GET /ticket/comments/{id}/media/url?mediaIndex=N
  └─ post_media 项按内容键分流：image_key → GET /im/v1/images/{image_key}（一期）
     file_key → GET /im/v1/files/{file_key}（get_uploaded_file_async，缓存键 direct_file|）
  └─ 下载响应头按 comment_files.file_name 还原原始文件名
     （file_key 不含名称，file_name 持久化是文件名还原的唯一来源）
```

## 关键设计决策

1. **文件不进 Tiptap 文档**：图片是行内/块级节点（要占位预览），文件无预览价值且 post 不支持 file 元素（编辑器内"混排"没有意义），做成编辑器下方外挂芯片附件区——与出站"正文一条+文件各一条"的消息形态一致，serialize 追加 `commentFiles` 字段。
2. **归一化顺序：图片 → 文件 → segments**：文件归一化在图片之后（读取其已派生的 media_content 合并 post_media）、segments 之前（segments 只管 text/mention/image，文件不进 segments）；前端 segments 分支渲染完后按 `commentMediaItems` 非图片项追加文件节点（mediaIndex 序号含图片前缀，与后端 build_post_media_queries 对齐）。
3. **两级混排确认**：添加文件时确认（编辑器内 hasMixedContent 计算）+ 发送时最终确认（TicketDetailCommentsTab payloadAttachmentsThenSubmit），取消不丢失已上传 file_key；纯文件评论（无正文无图）直接发送不弹窗。
4. **部分成功语义**：单个文件回帖失败仅记录该文件结果继续发送后续，正文回帖不回滚——与文本出站失败语义一致。
5. **file_name 持久化**：comment_files 存原始文件名，下载还原与列表展示都依赖它；飞书 file_key 本身无名称信息。

## 变更文件清单

- 后端：`ticket_sync_notify_service.py`（upload_feishu_file_async / send_feishu_file_reply / normalize_feishu_file_type）、`ticket_comment_file_service.py`（新增：校验/上传编排/extract/归一化）、`ticket_message_sync_service.py`（出站拆分 + bitable 文件占位）、`ticket_service.py`（发布入口接入）、`ticket_crud_controller.py`（POST /comments/file 静态路由前置 + 媒体接口分流与文件名还原）、`ticket_comment_media_url_service.py`（get_uploaded_file_async）。
- 前端：`api/ticket/ticket.js`（uploadTicketCommentFile）、`CommentRichEditor.vue`（添加文件按钮/芯片附件区/两级确认/本地预校验/serialize.commentFiles）、`TicketDetailCommentsTab.vue`（提交 comment_files/发送确认/上传中拦截/内部拦截/文件名透传）。
- 测试：`server/tests/test_ticket_comment_file.py`（29 用例）。
- 用户文档：`web/public/docs/ticket_detail.md` 评论节；更新记录 `web/public/docs/updates/2026-10-26-ticket-comment-file-attachment.md`。

## 二期：App 端发文件（2026-10-26 同日）

App 端评论弹层补齐发文件（展示侧 `commentMediaItems` 本就解析 post_media 的 file_key 项，仅补 fileName 透传）：

```
评论弹层图片条「📎 文件」→ chooseCommentFiles（条件编译）
  ├─ APP-PLUS：ACTION_GET_CONTENT 系统文件选择器（mime */*，任意类型）→ content:// 协议地址
  │    └─ resolveContentUriToTemp：ContentResolver 查 _display_name + openInputStream
  │       复制到 _doc/comment_upload/（uni.uploadFile 只认本地路径；目录先用 plus.io getDirectory 确保）
  └─ H5：动态 input[type=file] → URL.createObjectURL → 上传后 revoke
  └─ 本地预校验（名称非空/≤30MB，App 端 plus.io entry.file 取 size，取不到放行走后端兜底）
       └─ uploadCommentFileAsync → POST /ticket/comments/file → {fileKey,fileName,fileType} 回填芯片
提交 → attachments.comment_files=[{file_key,file_name,file_type}]（与 web 同契约，后端零改动）
```

- 混排两级确认用 `uni.showModal` 实现（添加时 + 发送时，文案与 web 端一致）；纯文件评论直接发送；
- 内部评论勾选清空图片与文件（与 web 口径一致）；上传中计数并入发布按钮禁用条件；
- 关键坑：JS 注释里写 `mime */*` 会提前闭合块注释导致 vue/compiler-sfc 语法错（app 构建失败、H5 正常——条件编译差异），注释必须避开 `*/` 序列；
- App 端 content:// 复制为同步 Android 流式读，大文件在 JS 线程有耗时，超时上限给 120s（H5 默认 60s）。

## 边界与后续

- 混排评论在群内视觉为 1 条 post + N 条文件消息；App 端发文件已完成（本篇二期章节）；
- 飞书若放开 post 的 file 元素契约，仅需放出站同步行为，前端确认提示独立演进；
- `file_type` 传对（pdf/doc/xls/ppt）可获飞书端在线预览，stream 仅原样存储；
- 回流防重：机器人发出的 file 消息经 `ignoreBotOpenIds` 挡回（与图片一期同机制，待线上观察）。
