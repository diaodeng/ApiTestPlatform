# AI诊断配置字段字典批量导入 enumValues=null 报422修复

- 修复 `/ticket/diag-config/db-dicts/batch-import` 接口在字段行显式传 `"enumValues": null` 时整批 422 的问题：行模型 `TicketDiagDbDictParseDdlRowModel.enum_values` 原声明为 `list[dict] = Field(default_factory=list)`，只能兜住「字段缺失」（默认 `[]`），Pydantic v2 下显式 `null` 会拿 `None` 去校验 `list[dict]` 直接拒绝，18 行全部报 `Input should be a valid list`。改为 `list[dict] | None = Field(default=None)`，缺失 / `null` / `[]` 三种口径均合法；service 侧落库本就按 `enum_values or None` 处理，空枚举行为不变。
- 与此前 camelCase 422 同族问题：before 校验器/默认值只兜「缺失」没兜「显式 null」，嵌套行的 null 需在行模型自身放行。
- 影响范围：仅请求校验口径放宽，DDL 解析（parse-ddl）返回与批量导入落库逻辑、权限、统计响应均不变；已补 `enumValues=null/缺失/[]` 三口径契约回归用例。
- ⚠️部署：服务端重启后生效，前端无需重建 dist。
- 用户说明：[AI诊断配置](../ticket_ai_diag_config.md)。
