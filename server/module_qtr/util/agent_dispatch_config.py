"""
Agent 分发配置常量。

这里集中管理 AI 分析场景跨进程派发的结果缓存键名，避免在控制器和服务代码中散落硬编码字符串。

并发控制说明（2026-11-23 起两层闸门）：原派发槽位（`ticket.ai.agent.maxConcurrentTasks`）
与排队键（queue/active/request/state/lock）已随派发准入一并删除，并发由服务端总并发
（`ticket.ai.server.maxConcurrentTasks`）与 Agent 本机并发（ticket_ai_max_concurrent_tasks）
两层控制。
"""

AGENT_AI_ANALYSIS_RESULT_PREFIX = "agent:ai_analysis:result"
AGENT_AI_ANALYSIS_RESULT_TTL_SECONDS = 24 * 60 * 60
