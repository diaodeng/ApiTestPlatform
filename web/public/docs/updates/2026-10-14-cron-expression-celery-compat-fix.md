# 2026-10-14 定时任务 Cron 表达式 Celery 兼容性修复

## 变更内容

### 背景

定时任务从旧 Quartz 框架迁移到 Celery 后，前端 Cron 表达式生成器未同步改造，导致生成的表达式 Celery 无法解析：

- 用户选择"每小时执行一次"时生成 `0 0/1 * * *`，而 Celery 只支持 `0 */1 * * *` 或区间形式 `0 0-23/1 * * *`。Celery `crontab_parser` 的语法仅接受 `*`、`a-b`、`*/step`、`a-b/step` 四种形式，任何"数字/步长"（如 `0/1`、`1/3`）都会抛 `Invalid weekday literal` 异常，任务保存直接失败。

### 排查发现的全部问题（共 3 类）

1. **"从 X 开始每 Y 执行一次"生成 `X/Y` 形式**：分/时/日/月四个子组件全部存在（`min.vue`、`hour.vue`、`day.vue`、`month.vue` 的 `averageTotal`）。
2. **预览组件解析缺陷**（`result.vue`）：字段规则先判断 `-` 再判断 `/`，新区间步长形式会被当作周期解析出 NaN；且"起点/步长"旧形式在区间步长下会无限遍历。
3. **周字段数字语义映射错误**：前端 UI 星期键为 1=星期日…7=星期六（Quartz 语义），Celery 为 0=星期日…6=星期六，正确映射是数字-1。原代码把 7（星期六）映射成 0（星期日），用户选"每周六执行"实际会在周日执行。前端 `convertWeekTokenToCelery/convertWeekTokenToUi` 与后端 `_normalize_day_of_week` 同错。

### 修复方案

**前端生成端**（`web/src/components/Crontab/`）：

- 分/时/日/月子组件"从 X 开始每 Y"改为生成 Celery 支持的 `X-上限/Y` 形式（分 `0-59/Y`、时 `0-23/Y`、日 `1-31/Y`、月 `1-12/Y`），语义与 `X/Y` 完全等价。
- 各子组件反解析兼容 `起点-上限/步长` 形式（判断 `/` 优先于 `-`，起点取区间首值）。
- `index.vue` 周字段转换修正：7=星期六 → Celery 6（不再是 0=星期日）；反解析时 Celery 6 → UI 键 7。
- `result.vue` 预览：`getAverageArr` 支持 `起点-上限/步长` 形式（步长遍历到区间上限为止）；分/时/秒数组判断顺序改为先 `/` 后 `-`；周字段按 Celery 语义（0=周日）+1 转换为预览组件的 Quartz 语义（1=周日）后再计算。

**后端兼容端**（`server/module_task/celery_schedule_parser.py`）：

- 新增 `_normalize_step_field`：对所有字段把遗留"数字/步长"转换为"数字-上限/步长"，`*/step` 原生语法与已有区间原样保留。`normalize_cron_expression` 与 `parse_cron_to_schedule` 的 5 位路径、6/7 位 Quartz 路径全部接入，**存量数据库中已保存的旧 `0/1` 表达式不再导致 beat 解析报错**。
- `_normalize_day_of_week` 周字段映射修正：Quartz 1=周日…7=周六 → Celery 数字-1（7=周六→6，不再是 0）。

### 兼容性说明

- 旧表达式无需人工修正：后端在保存归一化和调度解析两个入口都会自动把 `X/Y` 转为 `X-上限/Y`。
- 周字段语义修正不影响已有任务的表达式文本，但"选 7（周六）实际周日执行"的存量任务修正后会按正确星期执行，相关任务持有者需知悉。
- 秒字段仍不支持（Celery crontab 无秒位），秒级频率应使用 interval 类型任务；带年份的 7 位表达式仍拒绝。

### 涉及文件

- `web/src/components/Crontab/min.vue`、`hour.vue`、`day.vue`、`month.vue`（生成与反解析）
- `web/src/components/Crontab/index.vue`（周字段双向转换）
- `web/src/components/Crontab/result.vue`（预览解析）
- `server/module_task/celery_schedule_parser.py`（步长归一化 + 周字段映射）
- `server/tests/test_celery_schedule_parser.py`（新增 10 组测试：遗留形式转换、语义等价、周字段映射、非法输入拒绝）

### 验证结果

- `pytest tests/test_celery_schedule_parser.py tests/test_configuration_task_schedule.py tests/test_celery_job_trace_id.py tests/test_job_doc_contracts.py`：40 通过。
- `ruff check` 通过；前端 `npm run build:prod` 构建通过。
