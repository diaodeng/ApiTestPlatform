---
title: 工单图片信息识别与AI分析注入（一期设计）
type: feature
source_type: design
created: 2026-11-23
updated: 2026-11-23
related:
  - entities/services/ticket-domain.md
  - features/ticket-comment-image.md
  - features/ticket-ai-classification-gate-and-dispatch-dedup.md
  - features/ticket-ai-diag-config-and-mcp.md
---

# 工单图片信息识别与AI分析注入（一期设计，2026-11-23）

## 背景与现状结论

工单附件/评论图片中常包含门店、机台、时间、报错截图等信息，当前完全未被 AI 利用：

- 图片只存飞书键（`fileToken` / `image_key` / `file_key`），不落盘不持久化：
  - 多维表格附件：`extra_data.bitable_attachments` 仅 `fileToken/name/size/type`（`ticket_feishu_bitable_util.py` extract_attachment_tokens，明确不存临时 URL）。
  - 评论图片：`TicketComment.attachments` / `media_content` 仅 key（`ticket_message_sync_service.py` _extract_media_content）。
- 进 AI 文本上下文时评论图片被替换为 `[图片]` 占位符；`extraData` 下发白名单 `AI_TICKET_EXTRA_DATA_KEYS` 不含 `bitable_attachments`，Agent 拿不到附件。
- LLM 调用层（`ai_provider_protocol_service.py`）5 种协议全部纯文本 string content，入口签名只收两个字符串 prompt；模型能力表 `sys_ai_provider_model.capability_overrides` 无视觉能力标记。
- 防重体系：深度分析 request_fingerprint/success_fingerprint + active_lock；轻量AI sourceHash/promptHash 双哈希缓存；均无"图片级"缓存。

## 前置事实确认（2026-11-23 prod 实测完成）

### 模型多模态能力实测（真实工单图片 RTW 退货单截图，含门店/单号/时间/明细表）

| Provider | 模型 | 协议实测 | 结果 | 识别质量 | token |
|---|---|---|---|---|---|
| openai_com | deepseek-v4.1-flash-1017-ali | openai_chat_completions + image_url | ✅ 200 | 准确（门店/双单号/时间/3 SKU明细/合计全对） | prompt 402（含 image 332） |
| openai_com | glm-5.3-flash-zp | 同上 | ✅ 200 | 准确且最详尽 | prompt 802 |
| openai_com | qwen3.8-flash-ali | 同上 | ✅ 200 | 准确 | prompt 634（image 534） |
| shuidi | qwen3.8-flash-ali | openai_responses Provider 走 chat 兼容 | ✅ 200 | 准确 | prompt 634 |
| com_zhipu_self | glm-5.3-flash-zp | anthropic_messages | ❌ 403 model_access_denied | 网关无该模型视觉路由权限 | — |

**结论**：三个多模态模型经 `openai_chat_completions` 协议（content 数组 + `image_url` data URL）全部实测可用；anthropic_messages 网关路由无权限，一期协议层实现以 openai_chat_completions 为主，anthropic 侧保留 unsupported 降级。

**实测注意事项**（影响协议层实现）：
- 三个模型都是推理模型：`max_tokens` 过小（500）时推理 token 挤占输出导致 content 为空（finish=length），**图片识别调用 max_tokens 需 ≥2000**。
- 图片 token 计入 prompt_tokens（usage.prompt_tokens_details.image_tokens 可拆分），单张截图约 332~534 token，成本可控。
- `ticket.sync.automation` 现网各轻量段 providerCode=openai_com 且 modelName 为空（走 Provider default_model），新配置段沿用同模式。

### 图片附件量级统计（prod 全量）

- bitable 附件工单 3113 个；附件总量：image/png 5648 + image/jpeg 631 + image/gif 74 = **图片 6355 张**；其余为 xlsx/pdf/video/zip 等（一期不识别）。
- 评论图片（image_key）659 条、涉及 292 个工单；另有少量 file_key 视频。
- `bitable_attachments` 真实结构为 `{"ticketAttachments": [{name,size,type,fileToken}]}`（设计中的收集 util 按此键取）。
- 成本估算：6355 张存量全识别 ≈ 6355 × 500~800 token ≈ 320~500 万 token（一次性）；增量工单每天数十张。存量识别建议按需触发（分析前识别该工单图片）而非全量预跑。
- 轻量AI token 基线参考：ticket_stat_classify 1.7亿/ticket_sync_extract 1.75亿，图片识别增量占比很小。

## 方案选型

**采用方案A：服务端视觉预提取 + 结果缓存 + 文本注入。**

- 识别与分析解耦：识别用视觉模型（一次性），分析仍用现有纯文本模型读识别文本。
- 一次识别、处处复用：多次分析/重试/追问不重复消耗视觉 token。
- 改动集中在服务端，Agent 与客户端无需重打包。
- 不做方案B（原生多模态消息直接进分析调用）：每次分析重复消耗图片 token、Codex CLI 链路改造重、依赖分析模型必须是视觉模型。

## 总体架构

```
收集器（图片键收集 util）
  ├─ extra_data.bitable_attachments → (file_token, ...)
  └─ TicketComment.attachments / media_content → (image_key, ...)
        ↓ 查缓存表 ticket_image_recognition_record（content_type+content_key+prompt_hash 唯一）
   命中 → 直接返回 extracted_text
   未命中 → 下载图片字节（复用现有换链服务）
        → 视觉识别调用（协议层新增多模态构造，task_type=ticket_image_recognize）
        → 结果落缓存 + sys_ai_task_execution 审计
        ↓
注入层（全部读缓存文本，纯文本）
  ├─ 统一提取 source snapshot（描述后追加 [图片信息] 段）
  ├─ 自动分类输入
  ├─ 深度分析 _build_prompt「工单图片信息」段 + Agent 工作区 ticket.json
  └─ 深度分析 request_fingerprint 纳入图片文本（保证结果与图片信息版本一致）
```

## 1. 数据模型

新表 `ticket_image_recognition_record`（迁移 SQL：`server/sql/20261123_ticket_image_recognition.sql`，随发布手动执行）：

| 列 | 类型 | 说明 |
|---|---|---|
| id | BigInteger PK | 雪花ID，对外序列化为字符串（BIGINT 规范） |
| ticket_id | BigInteger, index | 首次识别时所属工单（同图被其他工单引用时直接复用，不更新此列） |
| content_type | String(20) | `image_key`（评论/消息图片）\| `file_token`（多维表格附件） |
| content_key | String(256) | 飞书内容键原文 |
| content_hash | String(64) | 图片字节 SHA256（同 key 异内容防御 + 审计） |
| source | String(32) | `bitable_attachment` / `comment_message` / `comment_uploaded` |
| file_name | String(256) | 原始文件名（仅展示） |
| file_size | Integer | 字节数 |
| mime_type | String(64) | image/png 等 |
| recognition_status | String(20) | `success` / `failed` / `skipped`（超限/不支持格式）/ `unsupported`（协议不支持视觉） |
| error_code / error_message | String(100) / Text | 失败信息（截断） |
| extracted_text | long_text | 识别文本（注入 AI 的最终形态，Markdown 行式） |
| extracted_json | JSON | 结构化字段 `{storeNo, machineNo, timeText, orderNo, errorText, tableText, other}`（可为空） |
| provider_code / model_name | String(64)/String(128) | 识别所用 Provider/模型 |
| prompt_hash | String(64) | 提示词指纹（promptCode+promptContent+provider+model，同 sourceHash/promptHash 口径） |
| token_usage | JSON | `{prompt_tokens, completion_tokens, total_tokens}` |
| duration_ms | Integer | 耗时 |
| recognized_at | DateTime | 识别完成时间 |

**唯一键**：`(content_type, content_key, prompt_hash)` —— 同图同提示词只识别一次；提示词或模型变更后自动重识别一次（与轻量AI缓存口径一致）。并发撞唯一键时捕获冲突后重查已成功记录（吸取多维表格拉取锁竞态教训）。

DO 实体放 `server/modules/ticket/entity/do/ticket_image_recognition_do.py`；DAO 放 `server/modules/ticket/dao/ticket_image_recognition_dao.py`，只封装查询/持久化。

## 2. 配置设计

在 `ticket.sync.automation`（`ticket_sync_ai_config_service.py`）新增配置段 `imageRecognizeConfig`（与 translateConfig 等同构，域自治范式）：

```json
{
  "imageRecognizeConfig": {
    "enabled": false,                // 主开关
    "providerCode": "openai_com",    // 视觉 Provider（现网默认 openai_com，其 default_model 已实测多模态可用）
    "modelName": "",                 // 留空走 Provider default_model（与现网其他轻量段同模式）
    "promptCode": "ticket_image_recognize_default",
    "timeoutSec": 120,
    "recognizeOnIngest": false,      // 入库后异步预识别（二期默认关，一期仅分析前按需识别）
    "injectIntoSyncExtract": true,   // 注入统一提取
    "injectIntoClassification": true,// 注入自动分类
    "injectIntoAnalysis": true,      // 注入深度分析 prompt 与 Agent 工作区
    "maxImagesPerTicket": 5,         // 单工单识别附件数上限，超出记 skipped
    "maxImageBytes": 5242880,        // 单附件字节上限（默认5MB），超出记 skipped
    "allowedMimeTypes": ["image/png", "image/jpeg", "image/webp", "image/gif"]
    // allowedMimeTypes=允许识别的附件类型白名单（扩展点）：一期默认仅图片；
    // 后续协议层扩展支持 xlsx/pdf 等文档后，在此追加 mime 即自动开启识别，无需改代码；
    // 配置了但识别通道尚不支持的类型记 recognition_status=unsupported 并日志说明，不报错不阻塞。
  }
}
```

**存量识别策略**（据 prod 统计：图片 6355 张，全量一次性约 320~500 万 token）：不做上线全量预跑，仅在工单触发 AI 分析（统一提取/分类/深度分析）时按需识别该工单的图片（缓存后永久复用）；存量工单随下次分析自然补齐。

- 归一化沿用 `SECTION_DEFAULTS` + `normalize_section` 模式，新布尔字段进 `BOOLEAN_FIELDS`。
- 配置页联动：`enabled=false` 时其余字段隐藏不显示但不清空值（配置类页面联动规范）。

## 3. 协议层多模态扩展（最小改动）

`ai_provider_protocol_service.py` 新增独立接口，**不改现有纯文本接口签名**：

```
generate_text_with_images_with_usage(_async)(
    provider, model, system_prompt, user_prompt, images: list[ImagePayload]
) -> TextGenerationResult
```

- `ImagePayload` dataclass：`mime_type` + `data_base64`（服务端下载字节后内存中转 base64，不落盘）。
- 仅 `openai_chat_completions` 支持：content 数组 `[{"type":"text","text":...},{"type":"image_url","image_url":{"url":"data:<mime>;base64,..."}}]`（2026-11-23 实测：openai_com 下 deepseek-v4.1-flash-1017-ali / glm-5.3-flash-zp / qwen3.8-flash-ali 及 shuidi 下 qwen3.8-flash-ali 全部可用；openai_responses Provider 走 chat 端点兼容）。
  - `openai_responses` 协议原样调用不支持图片 → 返回 unsupported；但识别调用约定直接改用同 Provider 的 chat/completions 端点（openai_com 等 openai 兼容网关均同时暴露两协议）。
- `anthropic_messages` 支持构造 `{"type":"image","source":{"type":"base64",...}}`，但 2026-11-23 实测公司网关返回 403 model_access_denied（无视觉路由权限），一期实现保留构造能力、调用失败按 unsupported 降级。
- `openai_responses` / `ollama_chat` 不支持 → 返回明确 `unsupported` 结果，调用方记 `recognition_status=unsupported`，不重试不报错。
- 响应解析复用现有 `_extract_openai_text` / usage 提取（已兼容 content 数组响应）。
- **max_tokens 保障**：三个现网模型均为推理模型，实测 max_tokens=500 时推理 token 挤占输出导致 content 为空（finish=length）；识别调用强制下限 2000（复用轻量AI maxOutputTokens 运行时参数体系）。
- 按 AGENTS.md 边界：协议封装属 ai_provider_protocol_service（跨链路共享能力），不得在工单服务里内联拼多模态 payload。

## 4. 识别子服务（新文件）

`server/modules/ticket/service/ai/ticket_image_recognition_service.py`（编排）+ `ticket_image_recognition_prompt_util.py`（如提示词组装复杂时独立）：

1. **收集**：`ticket_image_key_collect_util.py`（util，纯函数）—— 从 `extra_data.bitable_attachments` 与工单评论（`attachments.media_content` / `comment_images`）收集 `(content_type, content_key, source, file_name)` 去重列表；复用 `ticket_comment_media_url_service.py` 既有解析口径。
2. **缓存查询**：DAO 按 `(content_type, content_key)` 查全部 prompt_hash 版本，命中当前 prompt_hash 且 `success` → 直接返回。
3. **下载**：
   - `file_token` → `ticket_attachment_url_service` 批量临时链接后 httpx 下载（注意 `bitable_attachments` 真实结构为 `{"ticketAttachments": [...]}` 包一层，换链需带 `extra={"bitablePerm":{"tableId":...}}`）；
   - `image_key`（群消息）→ `ticket_comment_media_url_service.get_media_content_async`；
   - `image_key`（应用自传）→ `get_uploaded_image_async`。
   - 下载失败：记 `failed` + 错误码，不阻塞主链路（分析照常进行，只是缺该图信息）。
4. **识别**：调用协议层新接口，system prompt 固定角色 + user prompt 按 promptCode 取提示词（提示词管理既有体系）。输出约定为 JSON：`{"fields": {...}, "text": "..."}`；JSON 解析失败回退取模型原文 text。
5. **落库**：成功写 `success` + extracted_text/json + token_usage；失败写 `failed`（可重试错误下次重试，参数类错误不重试）。
6. **审计**：复用轻量AI审计框架，task_type=`ticket_image_recognize`，token 落 `sys_ai_task_execution.token_usage`；自动纳入 `retry_light_ai_timeout` 超时补偿（需同步该任务 docstring 与 `web/public/docs/job_tasks.md`，契约测试会拦截）。

**识别 prompt（promptCode=ticket_image_recognize_default）要点**：只提取对工单排查有用的信息——门店编号/名称、机台号/POS号/Sco号、日期时间、订单号、报错文字、表格内容、界面关键状态；要求逐项列出，图中没有的字段留空；输出中文；不臆造图中不存在的内容。

## 5. 注入点清单（一期全部为文本注入）

| 注入点 | 方式 | 开关 |
|---|---|---|
| 统一提取 `ticket_sync_extract` | source snapshot 的 description 后追加 `[图片信息]` 段；sourceHash 口径自然变化，存量工单首次重跑一次（可接受，且受防重保护） | injectIntoSyncExtract |
| 自动分类 `aiClassification` | 分类输入文本尾部追加图片信息段 | injectIntoClassification |
| 深度分析 `_build_prompt` | 新增「工单图片信息」段：`[图片 fileToken/名称]: 识别文本`；同时 Agent 工作区 `ticket.json` 增加 `imageInfo` 字段 | injectIntoAnalysis |
| 深度分析 request_fingerprint | 注入的图片文本纳入 `_build_fingerprint_context`，识别结果更新（prompt 变更重识别）自动触发重分析，保证结果与图片信息版本一致 | 随 injectIntoAnalysis |
| 翻译/标题/状态摘要 | 不注入（低价值省 token） | 无 |

- 注入文本单工单设字符上限（建议 6000 字符，超出截断并在段首注明"已截断"），防止大图表格撑爆 prompt。
- `[图片]` 占位符逻辑保留，识别成功时在占位符后附识别文本（`[图片] 门店=S0033, 机台=POS-12...`），失败时维持原样。

## 6. 防重与 token 成本口径

- **图片识别**：唯一键防重，成功永不重识别；重试仅针对 `failed` 且可重试错误（网络/超时），且受轻量AI重试次数上限约束。视觉 token 成本 = 每张图一次性。
- **深度分析**：读缓存文本，9 个已知重跑场景（强制刷新/追问/指纹变化/always 模式等）均不产生图片识别消耗。
- **统计**：`sys_ai_task_execution` 按 task_type=`ticket_image_recognize` 可独立汇总图片识别用量；后续审计页可加"图片识别"维度（二期）。

## 7. 边界与风险

| 风险 | 对策 |
|---|---|
| 配置的模型不支持视觉 | 协议层返回 unsupported → 记 `unsupported` 状态并日志说明，主链路不受影响；配置页提示需配置视觉模型 |
| 图片下载失败/临时链接过期 | 按 content_key 现场换链（不走存量 URL）；失败记 failed 不阻塞 |
| 图片过大/格式不支持 | maxImageBytes + allowedMimeTypes 白名单双重过滤（白名单=类型扩展点，一期仅图片，后续加 mime 即扩展），记 skipped/unsupported |
| 识别内容幻觉 | prompt 明确"不臆造"；extracted_json 结构化字段便于人工抽检；识别结果可在缓存表查证溯源 |
| 敏感信息（截图含账号/密码） | 识别结果仅入平台库与 AI prompt（与工单描述同级），不外发；飞书群推送不含识别文本 |
| 并发识别同图 | 唯一键冲突捕获 + 重查成功记录 |
| 存量工单首次注入导致统一提取缓存失效 | 一次性重跑，受双哈希与超时补偿保护；上线说明中注明 |

## 8. 实施清单（一期）

1. 迁移 SQL + DO + DAO（`ticket_image_recognition_record`）。
2. 协议层 `generate_text_with_images_with_usage(_async)`（3 协议支持 + 2 协议 unsupported）。
3. 图片键收集 util + 识别子服务 + 轻量AI审计接入（task_type=ticket_image_recognize）。
4. 配置段 `imageRecognizeConfig`（解析/归一化/配置页联动）。
5. 注入点：统一提取 / 分类 / 深度分析 prompt + Agent 工作区 ticket.json + 指纹纳入。
6. 提示词登记 `ticket_image_recognize_default`。
7. 用户文档：`web/public/docs/ticket_image_recognition.md`（功能/入口/配置项/参数含义/注意事项）+ `web/public/docs/updates/` 更新记录；wiki 本文档随实施同步更新。

二期（本期不做）：入库后异步预识别（`recognizeOnIngest`，复用工单同步延后后处理框架）；审计页图片识别 token 维度；Agent 工作区落盘原图 + MCP 取图工具。

## 实测记录（2026-11-23，prod 真实数据）

- 测试样本：ticket 2074893371485184 的 image.png（61KB，RTW 退货管理截图），飞书 batch_get_tmp_download_url 换链 → 下载成功。
- 5 组合实测：openai_chat_completions 4 组合（deepseek-v4.1-flash-1017-ali / glm-5.3-flash-zp / qwen3.8-flash-ali × openai_com、qwen3.8-flash-ali × shuidi）全部 200 且识别准确；anthropic_messages（com_zhipu_self）403 model_access_denied。
- 识别质量：三模型均准确提取门店（222-Lucky Supermarket Sihanouk）、PO/RTW 双单号、创建时间、3 SKU 明细与合计；glm-5.3-flash-zp 输出最详尽。
- token 画像：图片部分 332~534 token/张，文本部分 69~100；推理输出 1100~2300 token。
- 遗留坑位记录：max_tokens 过小 → content 空（推理挤占）；评论 image_key 需区分群消息图（带 message_id 换链）与应用自传图（直连 im/v1/images）两条下载路径。
