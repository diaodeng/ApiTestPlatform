-- 2026-11-18 工单AI调用明细表（MCP工具调用审计 + 二期LLM逐轮请求）
--
-- 使用说明：
-- 1. ticket_ai_call_record：一次工单AI分析产生的所有调用事件各落一行。
--    call_type=mcp_tool：MCP 自助取证工具调用，服务端回调链路实时写入（一期）；
--    call_type=llm_turn：LLM 逐轮请求明细，由 Agent 任务结束时批量上报（二期预留）。
-- 2. audit_execution_id 关联 sys_ai_task_execution.execution_id（一次分析=审计一条，
--    明细N条），diagnosis_task_id 存任务token中的 taskId（字符串形式）。
--    任务级回填：MCP 调用发生时分析任务通常已在执行，audit_execution_id 由
--    写入服务按 diagnosis_task_id 查任务表回填；查不到时允许为 NULL。
-- 3. call_seq 为任务内调用序号（从1递增），用于还原调用链顺序；并发调用时按
--    called_at 排序兜底。
-- 4. 明细表只存摘要：request_digest/result_summary 为截断脱敏后的 JSON 字符串，
--    不存日志正文（原文在任务工作区与既有业务表 ticket_log_pull_record /
--    ticket_backend_log_probe_record 中）。

CREATE TABLE IF NOT EXISTS ticket_ai_call_record (
  id BIGINT NOT NULL COMMENT '明细ID（雪花）',
  ticket_id BIGINT NOT NULL COMMENT '工单ID',
  diagnosis_task_id VARCHAR(32) NOT NULL DEFAULT '' COMMENT '诊断任务ID（token中的taskId）',
  audit_execution_id BIGINT NULL COMMENT '关联的AI审计执行ID（sys_ai_task_execution.execution_id）',
  call_type VARCHAR(20) NOT NULL DEFAULT 'mcp_tool' COMMENT '调用类型: mcp_tool/llm_turn',
  tool_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'MCP工具名（llm_turn 为空串）',
  model_name VARCHAR(128) NOT NULL DEFAULT '' COMMENT '模型名（llm_turn 用，mcp_tool 为空串）',
  call_seq INT NOT NULL DEFAULT 0 COMMENT '任务内调用序号（从1递增）',
  result_status VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '结果状态: success/failed/rejected',
  reject_reason VARCHAR(500) NOT NULL DEFAULT '' COMMENT '拒绝原因（预算耗尽/鉴权失败/参数校验失败等）',
  error_code VARCHAR(100) NULL COMMENT '失败错误码',
  error_message TEXT NULL COMMENT '失败信息（截断）',
  request_digest LONGTEXT NULL COMMENT '请求参数摘要（JSON字符串，截断脱敏）',
  result_summary LONGTEXT NULL COMMENT '结果摘要（JSON字符串，仅状态与关键计数）',
  duration_ms INT NOT NULL DEFAULT 0 COMMENT '耗时毫秒数',
  input_tokens INT NULL COMMENT '输入Token数（llm_turn 用）',
  output_tokens INT NULL COMMENT '输出Token数（llm_turn 用）',
  called_at DATETIME NOT NULL COMMENT '调用时间',
  PRIMARY KEY (id),
  KEY idx_ai_call_record_execution (audit_execution_id, called_at),
  KEY idx_ai_call_record_ticket (ticket_id),
  KEY idx_ai_call_record_task (diagnosis_task_id),
  KEY idx_ai_call_record_tool (call_type, tool_name),
  KEY idx_ai_call_record_model (call_type, model_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='工单AI调用明细（MCP工具调用审计+LLM逐轮请求预留）';
