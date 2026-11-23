# 2026-11-23 工单附件图片识别一期上线

## 变更主题

工单附件/评论图片中的门店、机台、时间、订单号等关键信息此前完全未被 AI 利用（评论图片在组装上下文时被替换为 `[图片]` 占位符）。本次新增**工单附件图片识别**能力：服务端视觉模型识别图片信息，结果按飞书内容键缓存后以文本注入统一提取、自动分类、深度分析三条 AI 链路。

## 主要内容

1. **识别结果缓存表** `ticket_image_recognition_record`：唯一键 `(content_type, content_key, prompt_hash)`，一张图同提示词只识别一次；多次分析/重试/追问读缓存文本，不重复消耗视觉 token。提示词或模型变更自动重识别一次。
2. **协议层多模态扩展** `generate_text_with_images_with_usage(_async)`：openai_chat_completions / azure_openai_chat 构造 content 数组（图片 data URL），anthropic_messages 构造 base64 图片块，openai_responses / ollama_chat 明确抛 `ProviderVisionUnsupportedError` 按不支持处理。现网三个多模态模型（deepseek-v4.1-flash-1017-ali / glm-5.3-flash-zp / qwen3.8-flash-ali）已用真实工单图片实测可用。
3. **识别子服务** `ticket_image_recognition_service`：图片键收集 util（bitable 附件 `ticketAttachments` + 评论 image_key 双来源，区分群消息图/应用自传图两条下载路径）→ 缓存查询 → 下载 → 视觉调用 → 落缓存；审计 task_type=`ticket_image_recognize`。
4. **配置段 `imageRecognizeConfig`**：主开关、视觉 Provider/模型、注入三开关、单工单数量上限（默认 5）、单图字节上限（默认 5MB）、**允许识别附件类型白名单**（一期仅图片；后续协议层支持文档后在白名单追加 MIME 即开启，无需改代码）。
5. **注入点**：统一提取（image_info_text 纳入 source_hash，识别文本变化自然触发重提取）、自动分类（纳入全量哈希）、深度分析（识别文本段拼入最终 prompt 参与请求指纹 + 任务快照透传 + Agent 工作区 ticket.json 增 `imageInfo` 字段）。翻译/标题/状态摘要不注入。
6. **按需识别策略**：仅在工单触发 AI 分析时识别该工单图片，存量 6355 张随下次分析自然补齐，不做上线全量预跑（实测单张图片 332~534 image token，全量约 300~500 万 token）。

## 已知边界

- 非图片附件（Excel/PDF/视频等）一期不识别；`allowedMimeTypes` 为后续扩展点。
- `anthropic_messages` 协议在公司网关实测 403 无视觉路由权限，一期识别走 openai_chat_completions。
- 三个现网模型均为推理模型，识别调用 max_tokens 固定下限 2000（实测过小 content 为空）。

## 部署

- ⚠️ 执行迁移 SQL：`server/sql/20261123_ticket_image_recognition.sql`（建缓存表）。
- 服务端重启；Web 重建 dist（新增用户说明文档）。
- Agent 与客户端无需重打包（识别全在服务端，Agent 只读 ticket.json 新字段）。
- 上线后在 `imageRecognizeConfig` 配置视觉 Provider（建议 `openai_com`，模型留空走默认）并打开主开关。

详见用户说明：[工单附件图片识别](../ticket_image_recognition.md)。
