# 门店录制登录凭证/凭证映射下拉为空修复

- 日期：2026-10-26
- 影响范围：门店配置任务（新建录制登录凭证、凭证映射、版本抽屉凭证绑定下拉）、Web 用例录制下拉

## 现象

prod 环境门店录制弹窗中「登录凭证」下拉全部为空、凭证映射弹窗的凭证绑定下拉也为空，无法选择凭证；此前正常。

## 根因

10-23 提交 9a375b35（凭证列表查询分页与失败原因列）将 `GET /system/credentials/bindings` 从全量数组改为分页响应（rows/total 响应顶层平铺），凭证管理页同步改为读 `response.rows`，但门店配置任务录制链路的消费方 `recordingOptions.js` 仍读 `response.data`：

- `undefined.filter` 抛 TypeError，被调用方 `.catch(() => [])` 静默吞掉；
- 结果下拉恒为空数组，页面无任何报错提示。

**与凭证刷新方式（http_refresh）无关**：下拉查询条件只有 business_type/projection_type，不涉及刷新模式字段；http 刷新只改变登录态续期方式，不影响绑定列表查询结果。

## 修复

`web/src/views/hrm/configuration-task/composables/recordingOptions.js`（唯一改动点，三处消费方共用）：

1. 读取 `response.rows`（分页契约顶层字段）替代 `response.data`；
2. 显式传 `pageNum: 1, pageSize: 500`：接口默认 `page_size=10`，绑定超过 10 个时会出现下拉缺项的隐蔽问题。

## 受影响入口（同一数据源 `listWebCredentialOptions`）

- 门店配置任务页「新建录制」弹窗的登录凭证下拉
- 「凭证映射」弹窗的凭证绑定下拉
- 「版本抽屉」的凭证绑定下拉

## 排查确认无恙的相邻调用方

- Web 用例页 `webcase/index.vue` 的绑定下拉走的是另一个接口 `GET /system/credentials/binding-options`（非分页、`data` 包裹），未受影响。
- 凭证管理页本身已随分页改造同步适配，正常。

## 部署

纯前端改动：重建前端 dist 并部署 prod 即可，服务端与 Agent 无需变更。
