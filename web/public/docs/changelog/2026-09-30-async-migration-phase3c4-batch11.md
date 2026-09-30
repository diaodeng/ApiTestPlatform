# 2026-09-30 后端异步化批11：AI 解读与通知外发桥接拆除（sync_notify 域零线程桥接）

## 变更主题

拆除批8 遗留的两类线程池桥：AI 解读桥（provider/prompt 同步查询 + _call_model_api
同步 httpx）与 MessageHandler 推送桥。sync_notify 域事件循环零线程桥接。

## 功能影响

- 工单汇总通知（含 AI 解读）、人员催办、自定义统计通知在异步链路下不再经过
  线程池桥接，AI 解读与飞书/推送外发直 await；
- custom-statistics/run 手动执行接口从线程池包同步版切到直 await 异步版；
- 接口路径、请求响应契约、错误转译语义完全不变，前端无需任何改动；
- MessageHandler.push、AiPromptTemplateService.get_prompt_template_texts_by_codes、
  TicketLightAiService._call_model_api 等同步版保留给未迁移域（celery 调度等）。

## 验证

- pytest 失败集与批10 基线逐项 IDENTICAL（30 项预存在）；ruff 归一化 471=471 一致；
- sqlite E2E：统计方案预览/外发（假凭证错误转译一致）、汇总 AI 解读直 await 链
  （假地址 ConnectError 正确捕获转译）、三分支 skip 语义与同步版一致；
  never awaited=0、greenlet=0。

## 注意事项

- 阶段6 清理时将删除本批保留的同步版双态方法（push、_call_model_api、
  send_configured_notification、get_prompt_template_texts_by_codes 等）。
