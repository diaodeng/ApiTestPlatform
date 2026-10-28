# 数据源表单「默认库」被误判必填修复（MySQL 下提示"请输入 Oracle 服务名"）

## 现象

「大数据 → 数据查询配置 → 新增数据源」弹窗里，数据源类型选 **MySQL** 时，未填「默认库」就点保存/测试连接，字段下方仍报 **"请输入 Oracle 服务名"**，与当前类型矛盾；而 MySQL 系的默认库本就可以留空（查询时按库浏览）。

## 根因

`DataSourceFormDialog.vue` 把 `dbName` 的必填规则写在了**表单级** `rules` 上，且文案固定为 Oracle 语义：

```js
const rules = { ..., dbName: [{ required: true, message: '请输入 Oracle 服务名' }] }
```

同时表单项上又写了 `:rules="isOracleType ? rules.dbName : []"` 想做类型收敛，但这行是无效的：Element Plus 的 `el-form-item` 会把 **Form 级 rules 与 FormItem 级 rules 合并**（`form-item2.mjs` 中 `normalizedRules` 先 push `props.rules` 再 push `formContext.rules`），FormItem 传 `[]` 并不能抵消表单级规则。因此无论选哪种类型，`dbName` 恒为必填、文案恒为 Oracle。

后端 `UnidataDatasourceService.validate_typed_fields` 本来就是"仅 Oracle 必填"，所以这是纯前端规则与类型联动不一致的缺陷。

## 修复

- `rules` 改为 `computed`：固定字段放 `baseRules`，`dbName` 必填规则**仅在 `sourceType === 'oracle'` 时注入**，文案保持"请输入 Oracle 服务名"。
- 移除表单项上无效的 `:rules="isOracleType ? rules.dbName : []"`，必填与红星（`isRequired`）统一由 computed 规则驱动。
- `onTypeChange` 中调用 `formRef.clearValidate(['dbName'])`，切换类型时清掉沿用的错误提示，避免在 MySQL 下残留 Oracle 文案。

## 影响范围

- 仅前端表单校验，接口与后端校验不变（后端仍对 Oracle 缺服务名报 "Oracle 服务名不能为空"）。
- MySQL / OceanBase / Doris：默认库可留空正常保存；Oracle：仍必填服务名。

## 验证

- 用 `@vue/compiler-sfc` 编译该 SFC，脚本与模板均无语法错误；确认模板不再引用 `rules.dbName`、`rules` 由 `computed` 生成。
- 人工回归路径：新增数据源 → 类型 MySQL → 不填默认库 → 测试连接/保存不再报 Oracle 文案；切到 Oracle → 不填服务名 → 仍提示必填。

## 用户说明

见 [数据查询配置](../unidata_datasource.md)。