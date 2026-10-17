# 2026-10-17 运行级浏览器/无头覆盖

## 背景与动机

生产任务 `2053467369917440` 排查发现：版本按 `chrome` 发布，但本次运行的执行 Agent 机器（`f44ee3d4d3f2`）没装 Google Chrome，报 `Chromium distribution 'chrome' is not found`。已发布版本快照不可变（浏览器/无头不可直接改），此前唯一的修正路径是「复制为新草稿→改浏览器→重新发布」——对"内容没变、只想换浏览器/机器跑"的场景太重。

本次在**运行确认弹窗**补齐运行级覆盖：浏览器和无头模式可以在发起运行时临时指定，仅影响本次运行，版本快照不动。

## 变更内容

### 服务端

- `TaskRunCreateModel` 新增 `browserName`（可选，归一化小写，枚举校验 chromium/chrome/msedge/firefox/webkit）与 `headless`（可选布尔）；
- `_prepare_run`：计算生效值——不传时沿用版本值（定时任务等既有链路行为完全不变）；run_params 冻结生效值，并保留 `versionBrowserName`/`versionHeadless` 原值对照留痕；
- `_build_run_case_message`：caseData/runtimeOptions 的 browserName/headless 改从 run_params 生效值读取（原先直读 version 字段），保证下发载荷与运行记录一致。

### 前端（RunConfirmDialog）

- 新增「浏览器」下拉（跟随版本=默认不传 / Chromium / Chrome / Edge / Firefox）与「无头模式」下拉（跟随版本 / 有头 / 无头）；
- 选择"跟随版本"时不传字段，后端沿用版本值。

### 兜底校验

- 后端枚举校验拒绝非法浏览器名，错误在创建运行时即返回（不会下发到 Agent 才失败）；
- 版本快照在任何情况下不被修改；发布校验、凭证合并、资源绑定等链路不受影响。

## 接口变更

`POST /configuration-tasks/{taskId}/runs` 请求体新增两个可选字段：

```json
{ "browserName": "chromium", "headless": true }
```

不传时行为与旧版完全一致。

## 验证

- 新增 `tests/test_configuration_task_run_browser_override.py` 3 用例（归一化与枚举校验、覆盖不触碰版本快照、不传时沿用版本值），连同 schedule、阶段追加回归共 14 用例通过；
- `ruff check` 通过；前端 `npm run build:prod` 构建通过。

## 使用建议

- 目标 Agent 机器没装系统浏览器（Chrome/Edge）：浏览器选 **Chromium**，客户端 `auto_install` 默认开启会自动下载内置内核；
- 服务器/无人值守环境建议无头；排障时用有头；
- 追溯：每次运行实际用的浏览器/无头记录在运行参数中，与版本原值对照。
