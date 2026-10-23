# 2026-10-23 凭证列表查询分页与失败原因列

## 变更主题

凭证管理页「凭证」和「业务绑定」两个列表从全量加载改为**查询筛选 + 后端分页**；凭证列表新增**「失败原因」列**（刷新失败时直接显示原因，成功为空）；凭证编辑弹窗新增**「最近刷新记录」折叠区**（最近 20 条刷新/回写审计）。

## 背景

此前浏览器凭证自动刷新失败时，失败原因只藏在"最近刷新"列时间的鼠标悬停提示里，页面上看不到；列表也无查询功能，凭证和绑定多起来后只能肉眼找。

## 功能说明

- **凭证列表查询**：关键字（名称模糊）、认证方式、刷新状态（可快速筛出失败凭证）、启用；
- **业务绑定查询**：关键字（绑定名称模糊）、业务场景、投影方式、启用；
- **分页**：两个列表均为后端分页，每页默认 10 条；
- **失败原因列**：`lastRefreshStatus=failed` 时显示 `lastRefreshMessage`，截断+悬停完整；刷新状态标签失败时红色；
- **最近刷新记录**：编辑凭证时弹窗底部折叠区展示最近 20 条操作审计（时间/类型/结果/原因/操作者），复用既有 operation-logs 接口。

## 接口变更（供集成方参考）

- `GET /system/credentials` 与 `GET /system/credentials/bindings` 从全量数组改为分页响应：请求参数加 `pageNum`/`pageSize`（及可选筛选 `keyword`/`authMode`/`lastRefreshStatus`/`credentialType`、`businessType`/`credentialId`/`projectionType`/`enabled`），响应 `rows`/`total` 在顶层（与系统其他分页列表一致）；
- 内部链路（绑定下拉选项、凭证自刷新调度）不受影响，仍走全量入口。

## 涉及文件

- 服务端：`credential_vo.py`（查询模型加筛选字段 + PageQueryModel）、`credential_dao.py`（`page_credentials`/`page_bindings` 分页查询 + 条件构建公共方法，全量入口保留）、`credential_service.py`/`credential_binding_service.py`（分页响应组装）、`credential_controller.py`（两个列表接口改分页响应）
- 前端：`web/src/views/system/credential/index.vue`（双 tab 查询栏 + 失败原因列 + 分页组件）、`components/CredentialDialog.vue`（最近刷新记录折叠区）
- 测试：`server/tests/test_credential_list_query.py`（7 用例：别名、筛选、分页组装、全量入口兼容）

## 部署注意

- 需重建前端 dist 并部署；服务端直接部署即可（无 SQL 变更）；
- 若有外部脚本直接调用 `GET /system/credentials` 读取全量数组，需改为 `rows` 分页形态。
