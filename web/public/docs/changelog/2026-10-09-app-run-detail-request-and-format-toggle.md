# 2026-10-09 App 用例执行结果：请求详情展示 + 响应格式化 + 日志换行切换

## 变更内容

App（`app/`）用例执行模块的执行结果详情页（`pages/case/run-detail.vue`）增强，不涉及后端与 web 端改动：

1. **请求详情展示**：步骤展开区新增「请求」区块，展示执行历史中保存的**变量渲染后的实际请求**：
   - Method、URL（已拼接环境 base_url）常驻展示；
   - 「Query参数 / 请求头 / 请求体」三个页签：Query 参数与请求头键值对逐行展示；请求体分 JSON / Data 展示；
   - 页签常驻，无数据时显示空态提示（如「（无请求头）」），不再"无数据即整块隐藏"。
2. **响应头展示**：响应区块改为「响应体 / 响应头」两个页签，响应头键值对逐行展示。
3. **格式化切换（按区域独立）**：响应体与请求体 JSON 各有独立「格式化：开/关」按钮（开启时两空格缩进多行展示）；仅当响应内容为 JSON（content-type 或首字符识别）时显示。
4. **换行切换（按区域独立）**：响应体、请求体、日志各有独立「换行：开/关」按钮；关闭换行时内容单行显示，可**左右滑动**查看超长数据（`white-space: pre` + 横向滚动），默认开启自动换行。
5. 修正：原「该步骤无执行明细」的判断补充了请求区块条件，避免"有请求无响应"的步骤被误判为无明细。

> 同日二轮调整：第一版为全部展开 + 请求/响应共用格式化与换行开关；按用户反馈改为 Tab 版（请求三页签/响应两页签），格式化与换行按钮拆分为请求体/响应体/日志三组独立开关。

## 技术说明

- 数据源不变：`GET /hrm/runner/runHistory/{detailId}` → `data.request.teststeps[]`。后端执行链路（`case_runner.py` → `case_vo_detail_for_run.py`）在执行时用渲染后的请求数据回写 `teststeps[].request`，且 run 版模型将 `params/headers/data` 转为 `{k: v}` 普通对象；响应 `result.response` 本身含 `headers/content_type` 字段，此前 App 未使用。
- **请求头可见性口径**：执行历史仅保存步骤级启用的请求头；环境/用例配置级公共请求头在 `runner_service.build_run_detail_info` 落库前被清空（`config.headers = []`），故不在 App 请求头页签中展示（文档与页签空态提示均已说明）。
- `app/src/utils/run-data.js`：新增 `normalizeStepRequest`（请求归一化）、`prettyJsonText`（JSON 安全美化）、`objectToEntries`（键值对象转数组）；`normalizeStepResponse` 增加 `headers/contentType` 字段；`normalizeStep` 输出增加 `request`。
- 显示状态按步骤下标记录在组件内（`displayState`）：reqTab/respTab 页签、reqFormat/reqWrap/respFormat/respWrap/logWrap 五个独立开关；收起步骤或刷新数据即恢复默认（格式化开、换行开），不做持久化。

## 涉及文件

- `app/src/utils/run-data.js`
- `app/src/pages/case/run-detail.vue`
- `web/public/docs/mobile_app.md`（用户说明同步更新）

