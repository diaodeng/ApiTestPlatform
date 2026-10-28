# 2026-10-28 运行报告去掉产物清单板块

## 变更

`server/modules/configuration_task/service/report_service.py` `_build_report_html` 删除「产物清单」表格（`_artifact_rows` 一并移除）。

## 原因

报告的「截图证据」段落已按产物逐条展示（文件名+资源ID+截图本体或取回失败占位说明），产物清单表格与其内容完全重复；产物的完整管理（预览/下载/过期状态）在运行详情抽屉的「产物」页签保留不变。

## 部署

服务端改动，重启即生效；历史报告文件不重生成则保持旧版式。

## 关联排查结论（同日，仅结论不改码）

1. **visible 断言只判可见性不校验文本**：断言执行 `_check_assertion_once` 对 `visible` 类型仅 `wait_for(state="visible")`，录制时的 elementText（如 "Not Found Data"）只是快照信息不参与判定。test 页面空态文本为繁体「沒有找到數據」且容器可见（真机实测），所以断言在 test 环境通过是**语义本来如此**，不是误判。如需校验文本应改用 `text_contains` 断言（注意环境语言差异：prod 英文 / test 繁体中文）。
2. **截图步骤产物登记失败的根因**：截图步骤（`capture_screenshot`）是录制转模板时**追加**的步骤（stepId 形如 `step-click-1-…`），不在阶段 `pricetag_init` 的 step_ids_json 清单里 → 服务端 `_build_evidence_plan` 找不到所属阶段回退 `stageKey=all` → 运行实际只有 `pricetag_init` 阶段 → 登记校验「阶段不存在或不属于当前运行」拒绝。结果：Agent 截图本体在 Agent 本机完好（result_json 的 evidence 摘要齐全），但 artifact 表 0 行，运行详情与报告都看不到。修复方向：`_build_evidence_plan` 按步骤索引（step_range_json）映射阶段失败时，回退到"步骤所在运行的实际阶段"而不是常量 "all"；或登记侧对 "all" 宽松路由到唯一阶段。
