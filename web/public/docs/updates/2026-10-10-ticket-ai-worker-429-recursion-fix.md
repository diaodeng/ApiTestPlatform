# 2026-10-10 工单AI分析：失败原因被递归爆栈覆盖的修复（INC00002098632）

## 问题现象

生产环境工单 INC00002098632 的 AI 分析任务失败，页面/日志显示的错误原因是：

```
执行失败: maximum recursion depth exceeded（AI_WORKER_EXECUTION_ERROR）
```

但真实失败原因是**上游 AI 网关限流（429 Too Many Requests）**：Worker（codex）执行了约 837 秒、跑了 236 条日志检索命令后，下一次模型请求被网关限流，重试耗尽后以 `turn.failed` 退出。退出后客户端在解析输出时抛出递归爆栈异常，把真实原因**覆盖**成了误导性的"递归深度超限"。

## 根因

两层问题叠加：

1. **Worker 失败退出后仍然无条件解析全部输出**。`result.json` 未生成（turn 失败），解析回退到对 1.8MB 的 stdout（JSONL 事件流，含大量带引号的 shell 命令文本）做 JSON 修复扫描；而失败分支根本不使用解析结果，这次解析纯属浪费。
2. **JSON 回溯修复器的递归深度没有护栏**。每个二义引号（值字符串内引号后跟 `, } ]`）沿当前路径消耗一层栈帧，决策预算（1024 次）高于 Python 默认递归上限（1000 层），预算还没耗尽栈先爆了。

## 修复内容（client_new Agent 客户端侧）

1. **递归深度护栏（根治）**：`utils/json_repair.py` 回溯修复 `dfs` 增加 depth 参数，超过 `_MAX_RECURSION_DEPTH`（200）直接放弃修复返回 None，保持"修复不了→失败语义"不变。正常量级（KB 级）损坏 JSON 的修复能力不受影响。
2. **失败后跳过结果解析**：`ticket_ai_analysis_service.py` 中 Worker 退出码非 0 时不再调用 `_parse_worker_output`（失败原因由 `_classify_worker_failure` 给出），顺带省掉失败场景约 11 秒的无效解析。
3. **失败路径 token 兜底限长**：`_parse_failure_token_usage` 的通用兜底提取对超过 200K 字符的 stdout/stderr 跳过 JSON 修复扫描（正常 usage 载荷在 KB 量级，数 MB 文本挖 usage 命中率极低且是重型扫描）。
4. **429 归类对齐**：Codex `turn.failed` 错误文本含 429 / Too Many Requests / rate limit / quota exceeded 时映射为 `AI_PROVIDER_QUOTA_EXCEEDED`（配额/限流），与 Claude 侧 `api_error_status=429` 的归类一致；此前统一报"AI模型接口返回异常"，用户无法判断是否需要等待重试。

## 修复后行为

同样的 429 失败场景，任务失败原因将正确显示为：

- 错误码：`AI_PROVIDER_QUOTA_EXCEEDED`
- 错误信息：`exceeded retry limit, last status: 429 Too Many Requests`

用户据此可判断这是**上游模型/账号限流**，稍后重试或调整 Provider 配置即可，与代码缺陷无关。

## 涉及文件

- `client_new/utils/json_repair.py`（递归深度护栏）
- `client_new/services/ticket_ai_analysis_service.py`（失败跳过解析、token 兜底限长、429 归类）
- `client_new/tests/test_ticket_ai_json_quote_repair.py`（新增深度护栏回归测试）
- `client_new/tests/test_ticket_ai_failure_contract.py`（新增 429 映射测试）

## 注意事项

- 429 本身是 ai-router 对该模型/账号的限流，客户端代码修不好，需要关注 Provider 配额策略或错峰使用。
- 失败轮次已消耗的 token 因 codex 在 turn.failed 时无 usage 事件，无法入审计（codex 行为，客户端无法恢复）。
