# 2026-10-06 App 日志拉取按路径参数示例选择

## 背景

- web 端工单详情「发起日志拉取」在拉取方式选「按路径」时提供「参数示例」下拉（数据来自平台配置 `ticket.logPull.parameterExamples`，随 `GET /ticket/log-pull/vendor-store-options` 的 `data.parameterExamples` 返回，元素 `{name, value}`），选中后把示例值填入 path；App 端此前只有一个手输框（placeholder「如 /home/log/app.log」），缺失该辅助能力。

## 变更内容

- `app/src/pages/ticket/detail.vue`（发起日志拉取弹层）：
  - `loadLogPullVendorOptions()`（弹层打开即调用的 `vendor-store-options` 接口）顺带保存 `data.parameterExamples`，与商家选项同源同缓存，无额外请求；
  - 拉取方式=按路径且示例配置非空时，path 输入框下方展示「参数示例」选择器，复用既有 `searchable-select` 组件（可搜索、底部弹层面板，与弹层内商家/门店选择风格一致；`:allow-create="false"` 对齐 web 端无手输语义）；
  - 选项 label =「name：value」（与 web 端拼接一致，name 缺失时展示 value，空 value 过滤）；选中后把示例值填入 path 输入框（`onParamExampleChange`，会覆盖已填内容，语义同 web 端 `handleParameterExampleChange`）；
  - 切换数据类型（日志/DB）时清空示例选中态、保留已填 path（对齐 web 端 watch commandDataType 行为），数据类型点击改为 `onDataTypeChange(1/2)` 统一处理；
  - 打开弹层时重置示例选中态（表单有 prefill 回填，避免上次会话的选中回显与实际 path 不符）。

## 行为口径

- 示例配置为空或接口失败时选择器整体不显示（与 web 端 `parameterExampleOptions.length` 条件一致）；
- 示例选中态仅作为选择器回显状态，path 值以输入框实际内容为准；用户手改 path 后选择器仍显示上次选中的示例（web 端同行为）；
- 复用 `searchable-select` 自带 maxCount=50 条渲染上限（防大列表卡顿），示例配置超 50 条时超出部分不展示。

## 涉及文件

- `app/src/pages/ticket/detail.vue`（模板：path 下参数示例选择器；脚本：examples 提取/选项 computed/回填与清空逻辑；样式：`.param-example-label` 间距）
- 用户说明：`web/public/docs/mobile_app.md`「发起日志拉取」按路径步骤已同步。

## 验证

- `npm run build:app` 构建通过；产物 `app-service.js` 确认 `parameterExamples` 提取与「选择参数示例」面板文案已编译。
- 真机上选择示例填入 path 的实际交互待人工验收（示例数据依赖平台配置，本机无 Android 运行环境）。

## 风险与后续

- 无后端改动；web 端提交参数、校验逻辑均未涉及，App 提交链路不变。
