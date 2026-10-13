---
title: AI恢复结果解析错配修复
---

# AI 恢复结果解析错配修复（2026-10-12）

## 问题现象

工单 AI 分析断线进 pending_recovery（AI 恢复中）后，恢复扫描任务检测到 Agent 补交结果、重新排队走恢复写回时，任务报错"**恢复的迟到结果无法解析，任务已标记失败，请重试**"（错误码 `AI_TASK_RECOVERED_RESULT_INVALID`）。手动重试却能成功（状态描述"复用 Agent 缓存结果"）。生产实锤工单：INC00002105432、INC00002105414。

## 根因

`_process_recovered_success` 对 `_extract_agent_response_result(response_dump)` 的返回值**再取 `.analysis_result`**。该函数的返回值已经是"结果本体"（或包裹层，取决于入参形态），返回后 `.analysis_result` 键不存在，`parsed_result` 恒为 `None` → **恢复写回在结构上必然置败**，"自动恢复成功"从未真正工作过。

两种形态差异是错配根源：

| 入参形态 | extract() 返回 | 再取 .analysis_result |
| --- | --- | --- |
| `AgentResponseWebUI` 对象（主链路） | `getattr(response, "result")` → **包裹层**（含 analysis_result 键） | 拿到本体，成功（主链路侥幸正确） |
| `model_dump()` dict（恢复链路） | `response.get("analysis_result")` → **结果本体**（顶层就是 root_cause/...） | 恒为 None，必然置败 |

## 修复内容（server/modules/ticket/service/ai/ticket_ai_analysis_service.py）

`_process_recovered_success` 解析段重写为多形态兼容：

1. `extract()` 返回非空 dict 直接作为候选；返回空 dict（无法提取）时回退原始 `response_dump` 找 `analysis_result`/`analysisResult` 包裹层（兼容旧版回传形态）；
2. 候选若仍含 dict 形态的 `analysis_result`/`analysisResult` 键则再剥一层外壳——两种形态统一收敛到"结果本体"；
3. **空 dict / 非法 JSON 字符串 / 无结果载荷一律置败**，且错误信息带上原始响应顶层键列表（无需再翻审计表即可判断形态错配）。

## 回归测试（server/tests/test_ticket_ai_recovery_parse.py，5 项）

- 生产真实传输链形态：`HandleResponse` JSON（`AgentDispatchService._store_result` 序列化格式）→ `validate_transport_payload` → `response.model_dump()` → 恢复写回成功；
- 包裹层形态（顶层含 analysis_result）写回成功；
- **生产实测形态**（INC00002105432 审计 payload：顶层直接是结果本体）写回成功——防复发主用例；
- 缓存命中形态（`cache_hit=True`/`command_line=cached:result.json`）写回成功且 token 不重复计入；
- 损坏载荷（无结果键）仍置败且错误信息含响应键列表。

## 验证

- `py_compile` 通过；`ruff check` 两个改动文件全过；
- 回归测试 5 passed；
- 服务端 AI 链路相关测试套件（active_lock / handle_response_transport / task_cancel / result_follow_up / reply_resend / gateway_url）62 passed + 12 subtests。

## 上线注意

- 部署本修复后，**之前已置败的恢复任务不会自动复活**（终态不可逆），但 Agent 本地 result.json 与 Redis 结果缓存（TTL 24h）仍保留，用户手动重试依旧可成功（走主链路 cache_hit），数据无损；
- 修复后新发生的断线恢复将真正走通"补交 → 恢复扫描 → 自动写回成功（状态描述'分析成功（恢复服务重启前的执行结果）'）"链路。
