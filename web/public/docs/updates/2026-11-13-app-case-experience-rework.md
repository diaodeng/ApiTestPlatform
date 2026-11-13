# 2026-11-13 App 用例执行体验改造 + Web 报告时长格式化

## 变更主题

1. **App 执行结果页**：
   - 请求区「请求体」拆为「请求体JSON」「请求体Data」**两个同级页签**（原为「请求体」单页签内 JSON/Data 纵向堆叠，两种形态混在一起不易区分）；页签列变为 Query参数 / 请求头 / 请求体JSON / 请求体Data 四个同级页签，各自的空态独立提示；
   - 「日志」区块从"异常步骤只显示 error、其余显示 before+after 拼接"改为**全量日志展示**：请求前日志 → 响应后日志 → 异常信息按发生顺序完整拼接（段落间空行分隔），不再丢失正常链路的请求前后日志。
2. **耗时格式统一为时分秒**：App 报告列表、执行明细页的耗时从"分秒"（`2m3s`，超 1 小时也只显示分秒，数值巨大）改为**时分秒**格式（`1h2m3s` / `2m3s` / `45s`，非零段拼接、零值段省略）；Web 端报告列表「执行时长(S)」列同步改为该格式（原来直接显示原始秒数），列名去掉"(S)"后缀。App 端实现收敛在 `utils/format.js` 的 `formatDurationHms`，三处共用同口径。
3. **报告列表执行中报告可点击**：此前点"执行中"状态的报告卡片会 toast「报告执行中，请稍候点击」并拒绝进入；现在**执行中的报告同样直接进入执行明细页**，可以实时看到已产生的部分结果（明细列表本身支持轮询/下拉刷新）。
4. **自动刷新提示收敛**：报告列表的"每 3 秒自动刷新"提示从挂在每张报告卡片下方改为**只显示在"执行中"状态的那条卡片上**，不再逐条重复显示。
5. **App 用例详情页（新增）**：API用例列表此前无法查看用例详情（只能执行/看历史）；新增 `pages/case/detail`——点用例卡片或操作区「查看详情」进入，交互对齐执行结果页：概要卡（步骤数/停用数/基础地址/前置引用）+ 可展开的「用例配置」卡（用例级公共请求头/公共变量页签）+ 步骤卡片（点击展开 Method/URL + Query参数/请求头/请求体JSON/请求体Data 四个同级页签）。数据走 `GET /hrm/case/{caseId}`（后端已有接口，零后端改动），只展示用例定义原始值（未渲染变量），不含执行结果。
6. **套件内容弹层（新增）**：测试套件此前只能执行、看不到套件里有什么；点套件卡片或操作区「套件内容」打开底部弹层——按 orderNum 顺序分页列出套件下挂条目（用例/项目/模块，卡片带类型标签），点**用例**条目可继续下钻该用例的详情页。数据走 `GET /qtr/suite/detailList`（后端已有接口，零后端改动）。

## 技术说明

- `app/src/utils/format.js`（新增）：`formatDurationHms` 纯函数，时分秒格式化唯一实现，`panel-case.vue`（报告列表）与 `pages/case/report.vue`（执行明细）共同引用；Web 端因无共享 utils 约定，在 `report/index.vue` 内实现同口径 `formatDuration`（注释已标注与 App 同口径）。
- `app/src/utils/run-data.js`：
  - `normalizeStepLogs` 返回值新增 `full` 字段（before/after/error 按顺序拼接，段落间 `\n\n`），`normalizeStepResponse` 的对象/数组值统一走 `normalizeBodyText`；
  - 新增 `normalizeKeyValueList`：键值数据双形态兼容（`{k:v}` 对象 / `[{key,value}]` dict2list 列表）——用例详情接口的 `TRequest.params/headers` 与 `TConfig.headers/variables` 是列表形态，执行历史是对象形态，统一归一为 `[{key,value}]`；
  - 新增 `normalizeCaseStep` / `normalizeCaseConfig`：用例详情专用归一化（与 `normalizeStep` 同构但无 result）。
- `app/src/pages/case/detail.vue`（新增页面，`pages.json` 注册标题"用例详情"）；路由常量 `ROUTE_CASE_DETAIL` 加入 `constants/index.js`；API `getCaseDetail` / `listSuiteDetail` 加入 `api/case.js`。
- `app/src/components/home/panel-case.vue`：用例卡片加卡片级点击与「查看详情」按钮（操作按钮均 `@click.stop` 防冒泡）；套件卡片加卡片级点击与「套件内容」按钮；新增套件内容弹层（分页 + 触底加载 + 用例条目下钻）；`goReport` 删除执行中拦截；刷新提示改为 `v-if="Number(item.status) === 9"` 逐行判断；`resetForServerSwitch` 补套件弹层状态复位。
- 后端零改动（`/hrm/case/{id}`、`/qtr/suite/detailList` 均为既有接口）。

## 部署

- App 重新打包；
- Web 重建 dist（报告列表时长列）；
- 后端零改动。

## 注意事项

- 用例详情展示的是**用例定义原始值**（与 Web 端用例编辑页同源），变量占位符 `${var}` 原样显示；要看变量渲染后的实际请求请走「执行历史 → 执行结果」。
- 套件内容中的项目/模块条目仅展示，App 端无对应详情页；引用的用例/项目被删除时条目显示 `ID xxx`（后端联表查不到名称的兜底形态）。
- 执行中报告进入明细页后，报告级摘要（成功/失败数）取自进入时刻的快照，执行结束后的最终统计需返回报告列表重新进入（明细列表数据本身是实时的）。
- 报告列表轮询机制不变：存在执行中记录时每 3 秒静默刷新第一页，终态自动停止。
