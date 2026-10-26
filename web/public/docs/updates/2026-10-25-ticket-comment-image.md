# 2026-10-25 工单评论支持发图片（飞书存储，一期）

## 背景

工单详情页评论此前只支持纯文本。需求：评论支持发图片，图片同步发到飞书，本地不存储文件（平台无本地文件存储约束），存飞书内容键即可。

前期已验证：dev 飞书应用具备 `im/v1/images` 上传权限；`image_key` 上传即得、可立即用 `GET /im/v1/images/{image_key}` 下载（应用自传图无需 message_id）；产品决策一期内部评论不支持图片。

## 方案要点

- **编辑体验零回归**：评论输入框保留 el-mention（@群成员联想不动），新增图片条（选择/粘贴/拖拽三入口，粘贴仅采集"纯图无文本"剪贴板防误传），选图即传飞书换 `image_key`，允许纯图评论；
- **数据契约**：评论 `attachments.comment_images = [{"image_key": ...}]`；服务端归一化派生 `media_content`（JSON 字符串的 `post_media` 列表，与入站 post 富文本评论同构），前端列表渲染与媒体接口零改动兼容；不回写 reply message_id（保留出站线程"外发后不写库"不变量）；
- **本地查看**：`GET /ticket/comments/{id}/media/url` 新增分支——post_media 命中且无 message_id 时走 `GET /im/v1/images/{image_key}` 直连下载（30 分钟进程内缓存，键前缀 `direct|`）；
- **出站同步**：带图评论在工单群话题回帖**单条 post 富文本**（前缀+正文一行，@占位经既有成员解析产物 `<at>` 标签拆为 text/at 元素，每图一行 img 元素）；纯文本评论路径逐行未动；bitable stepReason 纯文本追加 `[图片]`/`[图片]xN` 占位；
- **发布校验**：内部评论带图拒绝；image_key 去空去重、上限 9 张；类型 jpg/png/webp/bmp/gif、单图 ≤10MB（前后端同规则）。

## 改动文件

- `server/modules/ticket/service/sync/ticket_sync_notify_service.py`：`send_feishu_thread_reply` 增 `post_rows` 参数（msg_type=post）；新增 `upload_feishu_image_async`；
- `server/modules/ticket/service/sync/ticket_feishu_group_member_service.py`：新增纯函数 `build_post_text_elements`（at 标签字符串 → post text/at 元素）；
- `server/modules/ticket/service/collaboration/ticket_comment_image_service.py`（新增）：图片类型/大小校验、发布归一化 `normalize_comment_attachments`、上传编排 `upload_image_for_comment_async`；
- `server/modules/ticket/service/collaboration/ticket_message_sync_service.py`：出站同步解析 `comment_images`，带图走 post 分支（`postImageCount` 摘要），bitable 占位（`_extract_comment_image_keys`/`_build_bitable_comment_text`）；
- `server/modules/ticket/service/core/ticket_service.py`：`add_comment`/`add_comment_async` 发布入口归一化与拦截；
- `server/modules/ticket/controller/ticket_crud_controller.py`：新增 `POST /ticket/comments/image`（`ticket:comment:add` 权限，声明在参数路由之前）；媒体接口增直连下载分支；
- `server/modules/ticket/service/attachment/ticket_comment_media_url_service.py`：新增 `get_uploaded_image_async`（直连下载 + 缓存）；
- `web/src/api/ticket/ticket.js`：新增 `uploadTicketCommentImage`；
- `web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue`：图片条/粘贴/拖拽/上传即传、内部评论清空图片、纯图评论放行、提交携带 `attachments.comment_images`；展示区零改动；
- `server/tests/test_ticket_comment_image.py`（新增）：24 个单测覆盖元素拆分/归一化/校验/上传/直连缓存/post 回帖契约/出站分支与纯文本回归；
- 文档：`web/public/docs/ticket/ticket-attachment-comments.md` 新增"三点六、评论发图片"章节；本更新记录；wiki 同步。

## 验证

- `uv run ruff check`（改动文件全部通过；工单模块存量 36 个告警为其他文件既有问题，与本次无关）；
- `uv run pytest tests/test_ticket_comment_image.py tests/test_ticket_comment_and_attachment_sync.py`：51 passed（含既有回归）；
- dev 飞书应用实测：`im/v1/images` 上传 code=0，`GET /im/v1/images/{image_key}` 同秒下载 200；
- 待人工冒烟：web 发图 → 评论列表出图（直连代理）→ 飞书群话题收到图文 post 回帖 → bitable stepReason 出现占位。

## 二期：移动端发图（同日追加）

App 端评论弹层补齐发图能力（此前移动端只能看图，展示侧本就兼容 post_media 结构、零改动）：

- `app/src/utils/request.js`：新增 `uploadFile` 统一上传封装（uni.uploadFile，与 request 同语义：Bearer token、401 清凭证跳设置面板、服务纪元快照防跨服务提示泄漏、网络/业务失败 toast）；
- `app/src/api/ticket.js`：新增 `uploadTicketCommentImage(filePath)`；
- `app/src/pages/ticket/detail.vue`：评论弹层新增图片条——`uni.chooseImage`（相册/拍摄，compressed）选图即传飞书、缩略图预览（uni.previewImage）/移除/继续添加（≤9 张）、允许纯图评论、勾选内部评论隐藏图片条并清空、提交按钮按"无文本且无图/上传中"禁用；提交携带 `attachments.comment_images`；
- 文档：`mobile_app.md` 新增「评论发图片」小节并更新评论能力行；
- 验证：`npm run build:h5` 构建通过；后端零改动（接口与契约一期已就绪）；
- 待人工冒烟：真机选图/拍摄 → 上传 → 纯图与图文评论发布 → 评论列表出图 → 飞书群话题图文回帖 → 勾选内部评论图片条隐藏并清空 → 超 10MB/非图片拦截。

### 实测修复（App 最后一张图一直"上传中"、发送按钮不可用）

- 根因：上传前捕获的 `item` 是普通对象，push 进响应式数组后模板读取的是其代理；上传完成直接改原始对象绕过 Vue 3 响应式代理，不触发更新——表现恰好是"最后一张一直上传中，再新增一张后上一张才恢复正常"（新 push 触发数组重渲染）。App 提交按钮依赖的 `commentImagesUploading` 计算属性因依赖未触发而缓存了过期值，导致按钮持续禁用；web 端同缺陷被输入文字等高频重渲染掩盖，且提交守卫直读代理数据（真实值）故能发出。
- 连带修复：上传失败的自动移除逻辑原以 `img !== item`（代理 vs 原始对象）做身份比较恒不相等，实际从不生效；`item` 改 `reactive()` 后同一代理，移除恢复可用。
- 修复方式：两端 `item` 改为 `reactive()` 包裹（本地引用即代理，所有字段修改都触发更新）；同时按需求支持**上传中预览与删除**——App 遮罩挂预览点击、删除按钮常显（后渲染覆盖遮罩之上）；web 遮罩 `pointer-events: none` 点击穿透到 el-image 预览、删除按钮常显。上传中移除的图片，其在途上传结果写入孤立对象，无副作用。
- 验证：`npm run build:h5` 与 `npm run build:prod` 均通过；待真机/浏览器复测"连选多张→最后一张状态翻转→上传中可预览可删除→全部完成前发送按钮保持禁用、完成后恢复"。

## 已知边界

- ~~移动端展示侧经同一媒体接口自动可看图；移动端发图与 web 行内图文混排编辑器（Tiptap 备选）留二期~~：**移动端发图已随二期同日完成**（见上节）；Web 行内图文混排编辑器（Tiptap 备选）仍为独立决策项，需重建 @群成员联想并把评论展示改为片段穿插渲染，另行排期；
- 图片上传成功但话题回帖失败时：评论本地可见（图可看），飞书侧缺一条回帖，与既有文本出站失败语义一致；
- `resources` 接口对"应用自己发的消息"取媒体未实测（方案不依赖该路径，直连下载已实测兜底）。
