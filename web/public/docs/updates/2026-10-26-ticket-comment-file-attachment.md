# 2026-10-26 工单评论支持发送任意文件（飞书文件存储，拆分消息同步）

## 背景

工单评论此前只支持图片附件（2026-10-25 一期）。需求：评论支持发送任意类型文件（csv/excel/word/pdf/txt/zip 等），类似飞书聊天窗口的文件能力，本地不落文件，存飞书内容键。

前期已验证：`im/v1/files` 上传任意文件换 `file_key`（file_type 白名单 pdf/doc/xls/ppt/mp4/opus，其余统一 stream，单文件 ≤30MB）；应用自传文件可 `GET /im/v1/files/{file_key}` 直连下载（无需 message_id）；**关键契约（dev 群实测坐实）**：飞书 post 富文本发送不支持 file 元素（400 Bad Request），文件不能与正文/图片合并为一条消息，须以独立 `msg_type=file` 消息承载。

## 交互设计（用户确认的两点决策）

- **先校验后上传**：文件在本地先做名称与大小预校验（超 30MB/名称为空直接拦截），不支持的文件不会白传飞书；file_type 白名单外（csv/txt/zip/json 等）统一以 stream 类型上传，飞书按原样存储，故无"类型不支持"拦截；
- **混排确认拆分发送**：文件与文字/图片不能合并为一条消息，交互按用户要求做两级确认——添加文件时若已有正文/图片先弹确认（"仍要添加/取消"），点发送时若混排再弹最终确认（"立即发送/取消"），取消则回到编辑态且已上传 file_key 不丢失；附件芯片上持续显示"将拆分发送"提示；纯文件评论（无正文无图）直接发送。

## 方案要点

- **数据契约**：评论 `attachments.comment_files = [{"file_key", "file_name", "file_type"}]`（文件名必须持久化——file_key 不含名称，下载还原文件名全靠它）；归一化在图片归一化之后执行，向既有 `media_content.post_media` 追加 `{"file_key":...}` 项（图片项在前），与入站 post 富文本评论完全同构，列表渲染与媒体接口零改动兼容；
- **出站同步**：正文（前缀+@+图片）仍走既有 post/text 回帖一条；文件逐个以 `msg_type=file` 独立话题回复追加（新方法 `send_feishu_file_reply`）；单个文件发送失败仅记录该文件结果继续发送后续（部分成功优于整体失败）；bitable stepReason 追加 `[文件]`/`[文件]xN` 占位（与 `[图片]` 占位并存，各自独立判重）；
- **本地查看**：媒体直连接口 post_media 分支按内容键类型分流——image_key 走既有 `GET /im/v1/images/{image_key}`，file_key 走新增 `get_uploaded_file_async`（`GET /im/v1/files/{file_key}` 直连下载，30 分钟进程内缓存，键前缀 `direct_file|`）；下载响应头按 `comment_files` 持久化的 `file_name` 还原原始文件名；
- **发布校验**：内部评论带文件拒绝（与图片同规则）；file_key 去空去重、上限 9 个、单文件 ≤30MB、文件名非空（前后端同规则）；
- **前端编辑器**：文件不进 Tiptap 文档（与图片行内节点不同），做成编辑器下方外挂芯片附件区（图标+文件名+上传中状态+移除），与"拆分发送"的消息形态一致；上传中计数并入发布按钮禁用条件；内部评论勾选时与图片一并自动移除。

## 改动文件

- `server/modules/ticket/service/sync/ticket_sync_notify_service.py`：新增 `upload_feishu_file_async`（im/v1/files 上传）、`send_feishu_file_reply`（msg_type=file 话题回复）、`normalize_feishu_file_type`（扩展名→file_type 白名单归一化）；
- `server/modules/ticket/service/collaboration/ticket_comment_file_service.py`（新增）：文件校验、上传编排、`extract_comment_files` 提取、`normalize_comment_attachments` 归一化（含 media_content 合并派生）；
- `server/modules/ticket/service/collaboration/ticket_message_sync_service.py`：出站解析 `comment_files`，`_send_comment_files_outbound` 逐条文件回复（fileResults 摘要），`_build_bitable_comment_text` 扩展文件占位；
- `server/modules/ticket/service/core/ticket_service.py`：`add_comment`/`add_comment_async` 发布入口接入文件归一化（图片归一化之后、segments 归一化之前）；
- `server/modules/ticket/service/attachment/ticket_comment_media_url_service.py`：新增 `get_uploaded_file_async`；
- `server/modules/ticket/controller/ticket_crud_controller.py`：新增 `POST /ticket/comments/file`（`ticket:comment:add` 权限，静态路由声明在参数路由之前）；媒体接口自传分支按内容键类型分流 + 文件名还原；
- `web/src/api/ticket/ticket.js`：新增 `uploadTicketCommentFile`；
- `web/src/views/ticket/components/detail-tabs/CommentRichEditor.vue`：工具栏"添加文件"按钮、外挂文件芯片附件区（含"将拆分发送"持续提示）、两级混排确认、本地预校验、serialize 返回 `commentFiles`、内部评论移除文件；
- `web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue`：提交携带 `attachments.comment_files`、发送时混排最终确认、上传中拦截、内部评论兜底拦截、列表文件名透传（segments 分支追加文件节点 + post_media fileName 映射 + legacy 下载链接显示名还原）；
- `server/tests/test_ticket_comment_file.py`（新增）：29 个单测覆盖 file_type 归一化/文件校验/发布归一化（含图片合并形态）/上传/直连缓存/file 回复契约/出站拆分发送与部分失败/纯文本回归/bitable 占位；
- 文档：`web/public/docs/ticket_detail.md` 评论节补"文件附件"说明；本更新记录。

## 二期：App 端发文件（2026-10-26 同日追加）

App 端评论弹层补齐发文件（此前移动端只能看图与文件，展示侧本就兼容 post_media 结构）：

- 评论弹层图片条末尾新增「📎 文件」入口：App-Plus 走系统文件选择器（ACTION_GET_CONTENT 任意类型，content:// 地址经 ContentResolver 复制为应用临时文件再上传），H5 走 input[type=file]；
- 与 web 同规则：本地先预校验名称与大小（≤30MB，App 端取不到文件大小时放行交后端兜底）、混排两级确认（uni.showModal）、纯文件评论直接发送、内部评论清空、单条 ≤9 个；
- 上传链路复用 uni.uploadFile 封装（Bearer token、401 清凭证、服务纪元快照、JSON parse），超时放宽 120 秒；
- 展示侧补 fileName 透传（commentMediaItems/commentBlocks/下载链接显示名），App 评论列表按原始文件名展示、点击下载；
- 实测坑：JS 注释中写 `mime */*` 提前闭合块注释，app-plus 构建语法错（H5 正常，条件编译差异所致）。

## 验证

- `uv run ruff check`（本次改动文件全部通过；工单模块存量 36 个告警为其他文件既有问题）；
- `uv run pytest tests/test_ticket_comment_file.py tests/test_ticket_comment_image.py tests/test_ticket_comment_segment.py tests/test_ticket_comment_and_attachment_sync.py`：103 passed；
- 全量套件 583 passed（`test_ticket_feishu_event_dispatch_engine` 1 个用例失败为存量问题，stash 本次改动后同样失败，与本次无关）；
- 前端 `vite build` 生产构建通过；
- dev 环境实测（仅 dev 群，未触 prod）：`im/v1/files` 上传 code=0（csv→stream）；post 含 file 元素发送被飞书 400 拒绝（契约坐实）；`msg_type=file` 消息发到 dev 群 code=0 且话题回复成功；`GET /im/v1/files/{file_key}` 直连下载字节一致；
- 待人工冒烟：web/App 发文件评论 → 评论列表文件名展示与下载 → 飞书话题收到正文 post + 独立文件消息 → bitable stepReason 出现 `[文件]` 占位；App 端真机（Android 文件选择器 + content 复制链路）未实测，H5 构建通过。

## 注意事项

- 飞书 post 富文本的 file 元素仅存在于入站解析形态，发送契约不支持（dev 实测 400）；若未来飞书放开该契约，仅需放出站同步行为，前端确认提示独立演进；
- 群内视觉形态：混排评论 = 1 条 post 正文 + N 条独立文件消息；不希望拆分的用户应把文件单独发（纯文件评论只发文件消息）；
- `file_type` 传对类型（pdf/doc/xls/ppt）可获得飞书端在线预览，stream 类型仅原样存储无预览。
