# 2026-11-19 诊断配置资源保存422修复

## 问题

AI诊断配置页保存资源映射（后端应用/数据库/业务标识）时接口返回 422 无响应内容：content 校验器只按蛇形键（`app_code`/`db_key`）读取关键标识，而前端 content JSON 传的是 camelCase（`appCode`/`dbKey`），被误判为缺少必填标识。

## 修复

`TicketDiagResourceContentModel.require_type_specific_key` 改为双键兼容读取（蛇形键取不到时回退 camelCase 别名），与外层 Create 模型 11-17 的修法口径一致。

## 影响范围

- 仅校验层修复，不改数据结构；部署只需重启服务端。
- 顺带补充了使用说明中数据库/代码仓库资源的配置方法论（表结构明细应录入字段字典而非资源说明）。
