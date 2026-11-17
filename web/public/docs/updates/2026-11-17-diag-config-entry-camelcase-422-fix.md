# 2026-11-17 诊断配置新增条目 camelCase 请求 422 修复

## 问题现象

管理页新增「排查知识」条目时，`POST /ticket/diag-config/entries` 返回 422：

> entry_type 必须是 resource 或 knowledge

前端实际提交的 `entryType` 是合法值 `knowledge`，属于误报。

## 根因

`TicketDiagConfigEntryCreateModel.normalize_scope_and_validate`（`mode="before"` 校验器）在归一化作用域与条目类型时，只按蛇形键读取（如 `data.get("entry_type")`）。模型虽开启了 `populate_by_name`，请求体可以用 camelCase 别名（`entryType`），但校验器先于字段解析执行、拿不到 Pydantic 的别名解析能力，于是 `entry_type` 被判为空，落入非法类型的报错分支。`scope_type`、`module_code`、`resource_type`、`resource_key` 四个字段存在同样问题，只是默认值恰好掩盖了症状。

## 修复

校验器读取字段统一改走 `_get_field` 静态方法：先取蛇形键、取不到再回退 camelCase 别名，两种写法兼容。归一化结果仍统一写回蛇形键，后续解析逻辑不变。

## 影响范围

- 仅后端 VO 校验逻辑，无表结构、接口契约变化。
- 编辑接口（EditModel 继承 Base 且无此校验器）不受影响，但请求体同样支持两种键名。
