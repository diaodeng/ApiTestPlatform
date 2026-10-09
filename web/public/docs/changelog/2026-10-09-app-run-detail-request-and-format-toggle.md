# 2026-10-09 App 用例执行结果：请求详情展示 + 响应格式化 + 日志换行切换

## 变更内容

App（`app/`）用例执行模块的执行结果详情页（`pages/case/run-detail.vue`）增强，不涉及后端与 web 端改动：

1. **请求详情展示**：步骤展开区新增「请求」区块，展示执行历史中保存的**变量渲染后的实际请求**：
   - Method、URL（已拼接环境 base_url）；
   - Query 参数、请求头：键值对逐行展示；
   - 请求体 JSON / Data：支持「格式化：开/关」切换（开启时两空格缩进多行展示）。
2. **响应格式化**：响应区块新增「格式化/原始」切换，JSON 响应按两空格缩进展示；仅当响应 content-type 含 json 或内容以 `{`/`[` 开头时显示开关。
3. **换行切换**：响应、日志、请求体区块标题右侧新增「换行：开/关」按钮；关闭换行时内容单行显示，可**左右滑动**查看超长数据（`white-space: pre` + 横向滚动），默认开启自动换行。
4. 修正：原「该步骤无执行明细」的判断补充了请求区块条件，避免"有请求无响应"的步骤被误判为无明细。

## 技术说明

- 数据源不变：`GET /hrm/runner/runHistory/{detailId}` → `data.request.teststeps[]`。后端执行链路（`case_runner.py` → `case_vo_detail_for_run.py`）在执行时用渲染后的请求数据回写 `teststeps[].request`，且 run 版模型将 `params/headers/data` 转为 `{k: v}` 普通对象；响应 `result.response` 本身含 `headers/content_type` 字段，此前 App 未使用。
- `app/src/utils/run-data.js`：新增 `normalizeStepRequest`（请求归一化）、`prettyJsonText`（JSON 安全美化）、`objectToEntries`（键值对象转数组）；`normalizeStepResponse` 增加 `headers/contentType` 字段；`normalizeStep` 输出增加 `request`。
- 显示开关按步骤下标记录在组件内（`displayState`），收起步骤或刷新数据即恢复默认（格式化开、换行开），不做持久化。

## 涉及文件

- `app/src/utils/run-data.js`
- `app/src/pages/case/run-detail.vue`
- `web/public/docs/mobile_app.md`（用户说明同步更新）
