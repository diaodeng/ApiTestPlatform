# 大数据查询结果导出（xlsx/csv）

## 需求

大数据查询页的查询结果支持导出为 Excel（xlsx）与 CSV 文件，导出的数据与页面所见一致。

## 设计决策

- **导出页面已加载数据，不重复执行 SQL**：前端把当前结果（columns + rows，行数受查询 maxRows≤10000 约束）POST 到 `POST /unidata/export`，后端只做格式转换。避免二次执行造成结果漂移（数据会变、非确定性查询结果不一致）与双倍查询成本。
- **契约**：`UnidataExportRequestModel { format: str, columns: list[UnidataQueryColumnModel], rows: list[dict] }`。`format` 在服务层显式校验（非法格式 ValueError → 业务提示），不用 Pydantic Literal——body 模型校验失败会以未处理 500 暴露（依赖解析阶段发生在控制器 try/except 之外），用户可切换的枚举应返回业务提示；`rows` 上限 10000 与查询 maxRows 对齐。
- **分层边界**（遵循模块分层规范）：
  - `util/unidata_export_util.py`：纯函数字节构建（无 DB、无网络、无副作用）——`build_export_filename` / `build_csv_bytes` / `build_xlsx_bytes`。
  - `service/unidata_export_service.py`：格式路由 + 空列校验 + 日志，返回 `(文件名, 字节)`。
  - `controller/unidata_controller.py`：`POST /unidata/export`，同步 CPU 密集的转换用 `run_in_threadpool` 包装（unidata 域已全异步化，async 端点不得阻塞事件循环），组装 `Content-Disposition`（RFC 5987 `filename*=UTF-8''`）与 `download-filename` 响应头，与 ticket 域下载头惯例一致。
- **格式细节**：
  - xlsx 用 openpyxl（既有依赖 3.1.2）：数值保留数字单元格；字符串剥离 `ILLEGAL_CHARACTERS_RE` 非法控制字符（Hive 数据可能含 \x00 等导致写入抛 IllegalCharacterError）；列宽按表头 + 前 200 行采样估算（全角按 2 计，8~60）。
  - CSV 用 `utf-8-sig`（带 BOM，Excel 双击中文不乱码）+ `\r\n` 行尾；None/缺失键输出空串；None→空串、dict/list→JSON 字符串的归一口径与页面 `formatCell` 一致。
- **前端**：`request.js` 对 blob 响应直接返回 Blob；错误响应（JSON Blob）按 `blob.type` 识别并解析 `msg` 提示；文件名前端生成（时间戳），`file-saver` 保存。按钮在有列且有行时可用。

## 单行详情（2026-11-18 追加）

- 结果表格每行右侧固定「详情」列（width 70，fixed=right，宽表横向滚动时始终可见）→ `openRowDetail(row, $index)` 弹窗：按 `result.columns` **完整列**逐字段生成 `{name, type, value}`（value 用与单元格一致的 `formatCell` 展示格式，不受列设置影响），el-table 三列（字段/值/复制），值列 pre-wrap+break-all 可滚动。
- 复制口径：单字段复制=展示文本（与双击单元格一致）；「复制整行（TSV）」=表头行+数据行两行 TSV（与「复制全部行」同口径，可粘贴 Excel）。
- 与 App 端"点行弹字段详情"能力对齐（App 单字段复制/整行复制同语义）。

## 测试

`server/tests/test_unidata_export_service.py`：文件名与非法格式、CSV BOM/转义/空值、xlsx 回读与类型保留、非法控制字符剥离、服务格式路由与空列拒绝、rows 上限契约。
