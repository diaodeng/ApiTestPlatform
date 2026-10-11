# 大数据查询错误面板结构化（中文结论+建议，原始堆栈折叠可滚动）

- 现象：执行报错（如扫描分区数超限 `MaxPartitionExceedException`）时整面红色堆栈直接糊在页面里且不可滚动，用户不知道下一步怎么做。
- 修复：查询错误改为结构化面板——
  - 顶部为**中文结论 + 建议**（`utils/unidataErrorTips.js` 纯函数转译，识别已知模式）：
    - 扫描分区数超限：提取扫描数/上限/表名/分区列，建议用分区列（如 `dt`）加过滤条件缩小范围；
    - StarRocks 未配置：建议切 kyuubi（Spark SQL）；
    - 查询超时、权限不足、引擎不支持的语法（ParseException/AnalysisException）、网络不通：各给对应建议；
    - 未命中模式时展示原错误首行。
  - 「查看原始错误」默认折叠，展开后可**滚动**查看完整堆栈；「复制错误」一键复制原始信息用于反馈。
- 批量导出任务的失败通知同样使用转译后的结论+建议。
- 纯前端改动：`web/src/utils/unidataErrorTips.js`（新增）、`web/src/views/unidata/index.vue`（错误面板）、`web/src/views/unidata/components/BatchExportDialog.vue`（失败通知）。
