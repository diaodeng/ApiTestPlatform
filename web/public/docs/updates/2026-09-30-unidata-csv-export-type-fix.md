# 修复大数据查询导出 CSV 误报「导出失败」

- 现象：大数据查询页点「导出 CSV」提示导出失败，但后端实际已正确生成 CSV（网络面板里响应内容就是完整 CSV 文本）；导出 Excel 正常。
- 原因：前端导出处理里判断「错误响应」的条件是 `blob.type` 为 `application/json` 或 **`text/` 开头**——而 CSV 文件的响应类型恰好是 `text/csv`，被误判成错误响应走了「解析错误信息」分支，文件没有触发保存。Excel 的类型是 `application/vnd.openxmlformats-...sheet`，不含 `text/`，因此未受影响。
- 修复：错误响应只按 `application/json` 识别（后端业务失败统一是 JSONResponse）；同时给非 Blob 兜底封装补上与格式一致的类型（CSV `text/csv;charset=utf-8`、Excel sheet 类型）。
- 后端无需改动（`Content-Disposition: attachment` + `text/csv` 的响应本身是正确的）。

涉及文件：`web/src/views/unidata/index.vue`（`exportResult` 错误判断条件）。
