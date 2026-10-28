# 数据源表单类型联动问题修复（默认库必填 / 字符集显隐 / OceanBase 端口）

本次集中修复「大数据 → 数据查询配置 → 新增/编辑数据源」弹窗里三处**按类型联动失效**的同类缺陷。三者根因同源：字段能力只对部分类型生效，但 UI 展示与校验没有跟着类型收敛。

## 一、MySQL 下「默认库」被误判必填（提示"请输入 Oracle 服务名"）

### 现象

数据源类型选 **MySQL** 时，未填「默认库」就点保存/测试连接，字段下方报 **"请输入 Oracle 服务名"**；而 MySQL 系的默认库本就可以留空（查询时按库浏览）。

### 根因

`DataSourceFormDialog.vue` 把 `dbName` 的必填规则写在**表单级** `rules` 上，且文案固定为 Oracle 语义：

```js
const rules = { ..., dbName: [{ required: true, message: '请输入 Oracle 服务名' }] }
```

同时表单项上又写了 `:rules="isOracleType ? rules.dbName : []"` 想做类型收敛，但这行无效：Element Plus 的 `el-form-item` 会把 **Form 级 rules 与 FormItem 级 rules 合并**（`form-item2.mjs` 的 `normalizedRules` 先 push `props.rules` 再 push `formContext.rules`），FormItem 传 `[]` 并不能抵消表单级规则。因此无论选哪种类型，`dbName` 恒为必填、文案恒为 Oracle。

后端 `UnidataDatasourceService.validate_typed_fields` 本来就是"仅 Oracle 必填"，属于前端规则与后端契约不一致。

### 修复

- `rules` 改为 `computed`：固定字段放 `baseRules`，`dbName` 必填规则**仅在 `sourceType === 'oracle'` 时注入**，文案保持"请输入 Oracle 服务名"；
- 移除表单项上无效的 `:rules` 覆盖，必填与红星（`isRequired`）统一由 computed 规则驱动；
- `onTypeChange` 中调用 `formRef.clearValidate(['dbName'])`，切换类型时清掉沿用的错误提示，避免 MySQL 下残留 Oracle 文案。

## 二、Oracle 类型下仍展示「字符集」

### 现象

选 Oracle 时表单仍显示「字符集」下拉（utf8mb4 / utf8 / gbk），这些都是 MySQL 字符集名，对 Oracle 连接毫无作用。

### 根因

后端只在 MySQL 协议分支读取 `connectParams.charset`（`UnidataDbAdapter._connect` 里 `if is_mysql_protocol_type(...)` 才取 charset，Oracle 走 `oracledb` DSN 分支），但前端直连分支没做区分，一律展示。

### 修复

- 「字符集」列改为 `v-if="!isOracleType"`，Oracle 下隐藏；同时「服务名」列在 Oracle 下独占整行（`span` 24），避免左侧留空；
- **只隐藏不置空**：`form.charset` 原值保留、`buildPayload` 逻辑不变，切回 MySQL 系（mysql / oceanbase / doris）时恢复显示原值，符合"被隐藏字段不得主动清空"的约定。后端对 Oracle 忽略该参数，保留无副作用，且编辑保存不会丢掉库中已有的扩展参数。

## 三、OceanBase 切类型带出的默认端口错误

### 现象

选择 OceanBase（MySQL 租户）时端口被带出 **3306**，而 OceanBase MySQL 租户默认监听端口是 **2881**；用户说明里写的也是 2881，代码与文档不一致。

### 修复

`onTypeChange` 增加 `oceanbase → 2881` 分支（原有 `oracle → 1521`、`doris → 9030`、其余直连 `3306` 保持不变）。后端 `_connect` 的 `int(ds.port or 3306)` 只是缺省兜底，端口本就是必填项，无需改动。

## 影响范围

- 仅前端表单展示与校验；接口契约、后端校验、连接逻辑均不变（后端仍对 Oracle 缺服务名报 "Oracle 服务名不能为空"）。
- MySQL / OceanBase / Doris：默认库可留空正常保存，字符集照旧可配。
- Oracle：字段收敛为「服务名」必填、无字符集；端口默认 1521。
- 编辑既有数据源时按已保存的 `sourceType` 立即呈现正确字段组合。

## 验证

- 用 `@vue/compiler-sfc` 编译该 SFC：脚本与模板无语法错误；确认模板不再引用 `rules.dbName`、`rules` 由 `computed` 生成、`charset` 列带 `v-if="!isOracleType"`、存在 `oceanbase → 2881` 分支；
- 核对 `element-plus@2.10.7` 的 `form-item2.mjs` 中 `normalizedRules` 合并逻辑，确认问题一根因；
- 核对后端 `validate_typed_fields` 与 `UnidataDbAdapter._connect` 的类型分支，确认问题二、三的收敛方向正确；
- 未执行：`npm run build:prod`（会覆盖 `web/dist`）与浏览器实操回归。

## 用户说明

见 [数据查询配置](../unidata_datasource.md)。