# 2026-11-19 诊断配置资源保存422修复与DDL导入、仓库挂应用

## 问题

AI诊断配置页保存资源映射（后端应用/数据库/业务标识）时接口返回 422 无响应内容：content 校验器只按蛇形键（`app_code`/`db_key`）读取关键标识，而前端 content JSON 传的是 camelCase（`appCode`/`dbKey`），被误判为缺少必填标识。

## 修复

`TicketDiagResourceContentModel.require_type_specific_key` 改为双键兼容读取（蛇形键取不到时回退 camelCase 别名），与外层 Create 模型 11-17 的修法口径一致。

## 同日增强

- **字段字典 DDL 批量导入**：新增 `POST /ticket/diag-config/db-dicts/parse-ddl`（解析 CREATE TABLE 为候选行，不落库）与 `POST /ticket/diag-config/db-dicts/batch-import`（确认行一次性落库，已存在可跳过）；解析工具 `utils/mysql_ddl_parse_util.py`，兼容反引号/unsigned/生成列跳过/ENUM 转枚举/转义引号 COMMENT；前端字段字典页签新增「DDL导入」弹窗（解析→确认补含义→导入）。单次上限 200 行。
- **代码仓库关联应用**：`code_repo` 资源表单新增可选「关联应用」下拉（复用探查配置应用注册表），content 存 `appCode`；prompt 渲染时声明了 appCode 的仓库挂到对应应用行下，未声明的独立成行。后端校验模型无需改动（content 本就允许自由扩展字段）。

## 影响范围

- 422 为仅校验层修复；DDL 导入为新增接口；仓库挂应用仅影响 prompt 渲染展示。部署需重启服务端 + 重建前端 dist。
