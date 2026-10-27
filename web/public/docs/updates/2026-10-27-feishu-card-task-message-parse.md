# 2026-10-27 飞书卡片/任务消息正文修复（interactive/todo/merge_forward）

## 变更背景

工单群话题入站同步中，卡片消息（`interactive`）与任务消息（`todo`）落为评论后正文是原始 JSON 字符串，无法阅读。生产实锤：工单 SCTASK000000630733 话题内任务消息、INC00002189233 话题内 AI 分析回帖卡。全量统计：interactive 55 条、todo 5 条、merge_forward 2 条。

消息本身均已正常入库（幂等、时间、评论人都正确），纯解析层缺口。

## 根因

`server/modules/ticket/service/collaboration/ticket_message_sync_service.py` 的 `_extract_message_text` 只特殊处理 `text` 和 `post`，其余结构化类型兜底 `json.dumps(content)` 直接把 JSON 当正文。实时（webhook/WS）与对账补录两通道共用该函数。

## 修复内容

### 后端解析（ticket_message_sync_service.py）

- `NON_TEXT_MSG_TYPE_LABELS` 扩展：`interactive` → `[卡片消息]`、`todo` → `[任务]`、`merge_forward` → `[合并转发]`（解析失败兜底占位）。
- 新增 `_parse_todo_text`：解析 `summary.content` 段落取任务标题，`due_time` 毫秒转「（截止 YYYY-MM-DD）」追加；解析不出回退 `[任务]`。
- 新增 `_parse_interactive_text`：卡片标题取顶层 `title`（prod 自家 AI 回帖卡形态）或 `header.title`（`{"tag":"plain_text","content":...}`）；正文从 `elements`/`i18n_elements`/`data`/`extra` 提取 `text`/`a`/`at`/`markdown` 标签文本骨架；解析不出回退 `[卡片消息]`。
- 新增 `_parse_post_rich_segments`：与 post 同构二维段落的公共拼接（todo/卡片共用），与 `_parse_post_text` 的差异是不渲染媒体占位符（卡片/任务内嵌媒体不做 resources 换链）。
- 未知结构化类型兜底改 `[未知消息类型: xxx]` 占位，不再落 JSON。

原始 content JSON 始终存评论 attachments 的 `media_content` 备查，不受影响。

### 存量修正（一次性脚本，已执行删除）

筛选 `source_type=feishu_thread` + `attachments.message_type in (interactive,todo,merge_forward)` + content 以 `{` 开头，复用线上同一提取函数重算 `content` 与 `source_content_hash`：

- prod 执行结果：updated=60、skipped=2（2 条 merge_forward 的 content 本就是飞书返回的纯文本 "Merged and Forwarded Message"，非 JSON）、failed=0；
- 复验：残留 JSON 正文 0 条，两工单抽查正文可读（卡片「🤖 AI 分析成功 | 工单号 | …」、任务「20261024 配置分类（截止 2026-10-24）」）；
- 脚本幂等可重跑（正文非 JSON 自动跳过），用完即删。

### 设计决策

卡片消息正常展示、不过滤机器人消息：55 条 interactive 绝大多数是自家 AI 分析回帖卡，文本骨架有阅读价值；过滤需实时+对账两通道分别补 sender 判断，影响面大收益低。

## 验证

- `pytest tests/test_ticket_comment_and_attachment_sync.py`：30 passed（新增 8 用例：todo 带截止/无截止/空回退、interactive 带标题/解析失败回退、未知类型占位、bundle 链路）。
- `ruff check` 改动文件清零。

## 注意事项

- 前端零改动：正文即 content 文本，评论列表按既有文本链路展示。
- 卡片/任务消息暂不支持图片/文件展示（无换链），属预期。
- 已落库评论的 `source_content_hash` 已同步重算，后续如按 hash 判断变更不会误报。
