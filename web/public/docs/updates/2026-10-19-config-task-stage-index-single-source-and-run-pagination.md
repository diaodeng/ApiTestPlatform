# 2026-10-19 配置任务：阶段保存去掉前端索引口径 + 运行记录翻页

## 一、删除整个阶段后保存报"stepIds 与 stepIndexes 不一致"（根治）

### 现象

阶段管理中删除整个阶段（无论是否勾选"同时删除步骤"）后保存切分，仍报
`阶段 ware_souce_check 的 stepIds 与 stepIndexes 不一致`。

### 根因

当天早些时候的两个修复（`4c33da96`、`95cbf572`）均为**纯前端改动**，
重新部署服务端不会生效，需重新构建部署前端（`npm run build:prod`）。
这是本次报错 still 出现的直接原因。

但更根本的问题在于契约设计本身：stepIds 与 stepIndexes 由前端和后端
**两个口径分别计算再互相校验**，先后踩坑三次：

1. 旧快照算索引（阶段重排后快照过期）→ `4c33da96` 修复；
2. 剔除被删步骤后索引错位 → `95cbf572` 修复；
3. 任何一次口径不同步都会再次翻车。

### 本次修复（根治）

前端不再提交 `stepIndexes`，保存切分 payload 只带 `stepIds` +
`removedStepIds`，索引由后端**单源推导**——后端 `save_version_stages`
本就支持：先剔除被删步骤，再按 stepIds 在剔除后的列表上映射索引
（`stage_service.py`，stepIds 为空才回退使用前端索引）。双口径契约
就此消灭，此类报错不再可能出现。

### 变更文件

- `web/src/views/hrm/configuration-task/components/StageEditor.vue`：
  save() payload 删除 stepIndexes 字段及整套"扣掉前方被删步骤"的索引
  调整逻辑。

### 注意

**必须重新构建部署前端**才能生效；只发服务端无效。

## 二、运行记录翻页

### 变更内容

运行记录 Tab 原先一次性拉 100 条无翻页。按项目标准分页模式
（`PageResponseModel` + 顶层 rows/total/pageNum/pageSize/hasNext）补齐：

- 后端 `TaskRunQueryModel` 新增 `isPage`（默认 False 保持旧行为）、
  `pageNum`、`pageSize`；
- `ConfigurationTaskRunDao.build_run_stmt` 抽取公共筛选语句（两个入口
  筛选口径一致），service 层 `list_runs_paged` 手工 count + 分页取实体行
  （`AsyncPageUtil` 会把行转 camelCase dict，而 `to_run_model` 需要 ORM
  实体做 BIGINT 字符串化，故不复用它取行）；
- 两个端点（全局 `/runs`、任务级 `/{task_id}/runs`）isPage=true 时走
  `ResponseUtil.success(model_content=...)` 返回分页结构；
- 前端 `RunRecordTab.vue` 加 el-pagination（10/20/50/100 可选，改条数
  回第一页，重置回第一页）。

### 兼容性

- 旧调用方（不传 isPage）行为完全不变（按 limit 返回列表）；
- 响应结构差异：分页时 rows/total 在响应**顶层**（非 data 内）。

### 验证

- 新增 `test_list_runs_paged`：分页元信息、倒序、翻页、has_next 翻转、
  状态筛选口径、BIGINT 字符串化；
- 配置任务域全量 103 用例通过，ruff 通过；
- 前端 `npm run build:prod` 通过。
