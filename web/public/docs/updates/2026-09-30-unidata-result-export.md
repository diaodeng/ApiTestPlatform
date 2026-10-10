# 大数据查询结果支持导出 Excel 和 CSV

- 大数据查询页新增「导出 Excel」「导出 CSV」按钮：查询出结果后（有列且有数据行）即可点击，把**当前页面已加载的结果**下载为 `大数据查询结果_时间戳.xlsx / .csv`。
- 导出不重复执行 SQL：请求直接携带页面当前已加载的列与行，后端只做文件转换，结果与页面所见完全一致。
- 细节说明：
  - Excel（xlsx）首行为字段名，数值列保留数字类型可直接在 Excel 内计算，列宽按内容自适应，对象/数组值序列化为 JSON 字符串（与页面展示口径一致）。
  - CSV 为带 BOM 的 UTF-8 编码（`utf-8-sig`），Excel 双击打开中文不乱码；空值输出为空串。
  - 结果被「最大行数」截断时，导出同样只包含已加载部分，结果区截断标记仍然有效。
  - 文件名：`大数据查询结果_YYYYMMDD_HHMMSS.xlsx/.csv`。

涉及文件：`server/modules/unidata/util/unidata_export_util.py`（新增，纯字节构建）、`server/modules/unidata/service/unidata_export_service.py`（新增，格式路由）、`server/modules/unidata/controller/unidata_controller.py`（新增 `POST /unidata/export`）、`server/modules/unidata/entity/vo/unidata_vo.py`（导出请求模型）、`web/src/api/unidata/index.js`、`web/src/views/unidata/index.vue`。
