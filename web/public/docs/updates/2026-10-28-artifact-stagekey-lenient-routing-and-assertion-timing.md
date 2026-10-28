# 2026-10-28 产物 stageKey=all 宽松路由 + 步骤断言"疑似跳过"排查结论

## 一、产物 stageKey=all 宽松路由（服务端）

### 问题

录制后追加到版本末尾、未纳入任何阶段的步骤（如补加的 `capture_screenshot` 截图步骤）在证据计划中下发 `stageKey="all"`。Agent 截图上报后，服务端 `register_agent_screenshot` 按该 key 查运行阶段查不到，直接拒绝登记（"阶段不存在或不属于当前运行"），导致步骤执行了截图但运行记录中无产物。

### 修复

`server/modules/configuration_task/service/artifact_service.py`：`stage_key="all"` 查不到阶段时，改为宽松路由——列出该运行的实际阶段快照，归入第一个阶段（单阶段即唯一阶段），并记录 info 日志（宽松路由去向、运行 ID、步骤 ID）。其他未知 `stage_key` 仍按原语义拒绝，不扩大兜底范围。

### 测试

`server/tests/test_configuration_task_stage_artifact.py` 新增 2 例：

- `test_register_agent_screenshot_stage_key_all_routes_to_first_run_stage`：all 路由到运行首阶段成功登记；
- `test_register_agent_screenshot_unknown_stage_key_still_rejected`：非 all 的未知 stageKey 仍拒绝。

该文件 16 例全部通过，`ruff check` 通过。

### 部署

只需重启服务端（纯服务端改动，Agent 与前端无感知）。

## 二、步骤断言"被跳过"排查结论（只读排查，无代码改动）

### 现象

价签初始化任务运行中，step2 断言（text_contains "Tools"）与 step6 断言（text_contains "Not Found Data"）均显示 passed 且耗时仅几十毫秒，用户认为"断言被跳过"。

### 排查过程（关键实验）

1. 下发 payload、运行快照、Agent 端执行代码（同 exe 同时段 13:37 的运行断言真实执行并失败 300 秒）逐项比对，全部一致——静态分析无差异。
2. 用工作区代码 + 真实 payload 复演断言执行：locator 不存在时按预期应重试至失败（300s），与线上 91ms passed 矛盾。
3. 通过生产网关向同一 Agent 下发三组诊断运行（裁剪步骤避免 Do Init 写操作重复执行）：
   - 必败断言（文本 `XYZZY_NOT_EXIST_98765`，locator 指向存在的 h1）：**failed 300s，actual=Tools** —— 断言执行链完全正常，且页面 h1 文本是英文 "Tools"；
   - 原版断言（locator 指向 empty-table 空态元素，expected "Not Found Data"）：passed —— 页面查询前默认渲染英文空态"Not Found Data"，点击查询后 101ms 内断言完成检查，此时异步查询结果尚未渲染，读到的仍是点击前的空态文本；
   - Agent 本地留存的运行末尾截图证实：test 环境界面是英文，且 S001 查询后确有 1 条数据（"A total of 1 items"）。

### 结论

断言**从未被跳过**，全部真实执行并通过：

- step2：test 环境界面已切英文（h1 = "Tools"），断言真实通过（13:37 那次失败是因为当时页面是中文"工具集"——两次运行的差异只是页面语言）；
- step6："Not Found Data" 断言检查时机在点击查询后立即执行，查询结果未返回，读到的仍是默认空态文本"没有找到数据"（英文界面即 Not Found Data），与期望值一致而通过。

属于**断言语义与检查时机**问题，不是执行缺陷；已在用户文档 `configuration-task.md` 新增「步骤断言的执行语义与常见误区」小节说明界面语言与检查时机两点。若要验证"查询后应有 1 条数据"，断言应指向查询完成后才出现的元素（数据行/结果单元格），而不是查询前的空态提示。

### 诊断运行说明

三组诊断运行通过生产网关 `/qtr/agent/send/{agent_code}` 下发（webCaseRunId 990001–990003），未落服务端运行记录，仅 Agent 本地留有执行日志；步骤裁剪为只读到点击 Query，未重复执行 Do Init 写操作。临时 payload 文件已清理。
