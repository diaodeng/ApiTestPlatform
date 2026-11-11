# 2026-11-11 后端日志探查：查看弹窗改版 + 行级拉取 + 文件列表补全 + 上下文行数

## 变更主题

四项改进一次落地（探查体验增强，无配置语义变更）：

### 1. 产物正文查看弹窗改版（纯前端）

- 弹窗从固定 900px 改为 **90% 宽 / top 4vh**，正文区占满；
- 弹窗内改用增强后的公共日志查看组件（`logVewComponent.vue`），替代原灰色等宽 `pre`：
  - 搜索条：关键字**字面量**高亮（非正则，元字符自动转义）、命中计数 `n/m 处`、上一处/下一处、忽略大小写开关；
  - 换行/不换行切换（原有能力保留）；
  - loguru 格式行级解析着色（时间灰/级别蓝黄红/内容白）+ 当前命中行左侧蓝色标记；
- 组件增强本身**向后兼容**：新增 `showSearch` prop（默认 true）、`maxLineLength<=0` 视为不限行；用例调试日志 tab（`debug_result.vue`）既有调用零改动继续工作，且顺带获得搜索能力。

### 2. 探测结果行级"拉取"按钮（纯前端）

- locate 结果表中命中应用的"操作"列新增**拉取**按钮：把该应用命中文件取 basename 自动填入文件圈定并直接触发 fetch；
- 命中含轮转分片（非 `.log` 结尾）时自动勾选"追加扫描近期大文件"，避免静默漏扫；
- 单次最多 20 个文件（执行器白名单上限），超出截断并提示。

### 3. 文件列表补全（Agent 重打包）

- **根因**：`list_files` 解析 `ls -l` 输出时 `parts[-1].endswith(".log")` 只认 `.log` 结尾，与探查文件集合（`find -name "*.log*"`）口径不一致——价签等应用的轮转分片全部被过滤不显示；
- **修复**：放宽为 `\.log($|[.\-_])` 形态匹配（含 `app.log.2026-11-10`、`app.log.1` 等分片），排除 `.gz/.zip/.tar/.bz2/.xz/.zst` 压缩产物（grep 无实用检索价值）。

### 4. fetch 上下文行数（Agent 重打包 + 服务端重启 + dist）

- **实锤修复**：`caps.contextLines` 此前是**死参数**——fetch 已传进 `_grep_cmd` 但函数内从未拼入 `-C`；
- 执行器：`_grep_cmd` 非清单模式 context>0 拼入 `-C N`（限幅 0-50；`-m` 限匹配行数，上下文行不计入）；`fetch` 新增 `context_lines` 请求级覆盖（None 用 caps 默认）；
- 服务端：VO（`contextLines`，alias）→ service `probe` 签名 → controller 调用点三段核对齐全，下发载荷带 `contextLines`；
- 前端：独立页与工单 tab 高级区均暴露"上下文行数"输入（0-50 步进 5，0=不带）。

## 涉及文件

| 端 | 文件 |
|---|---|
| Agent | `client_new/services/backend_log_probe/probe_service.py`（list_files 口径、_grep_cmd context、fetch 签名） |
| Agent | `client_new/services/backend_log_query_service.py`（contextLines 透传） |
| Agent | `client_new/tests/test_backend_log_probe.py`（新增 7 用例，52 全过） |
| 服务端 | `server/modules/ticket/entity/vo/ticket_backend_log_vo.py` |
| 服务端 | `server/modules/ticket/service/log_pull/ticket_backend_log_probe_service.py` |
| 服务端 | `server/modules/ticket/controller/ticket_backend_log_controller.py` |
| 前端 | `web/src/components/hrm/common/logVewComponent.vue`（搜索条+高亮接入+跳转） |
| 前端 | `web/src/components/ticket/BackendLogProbeCore.vue`（弹窗 90%+内嵌组件、行级拉取、上下文行数） |

## 部署清单

| 项 | 操作 |
|---|---|
| Agent（③④） | **重打包部署**（list_files 与 -C 都在执行器内） |
| 服务端（④） | 重启（VO/service/controller 三处） |
| 前端（①②④c） | 重建 dist 已完成，部署 dist |

## 验证

- client_new：`pytest tests/test_backend_log_probe.py` 52 passed（新增 context -C 拼接/限幅/请求覆盖、文件名口径、ls 分片解析回归）；
- server：改动 3 文件 `ruff check` 全过；`test_ticket_ai_backend_log_evidence.py` 14 passed；
- web：`npm run build:prod` 构建通过。

## 剩余风险

- 弹窗内嵌组件为共享组件改动，`debug_result.vue` 三个 tab（响应/日志/异常）建议页面回归一次（理论零回归：新 props 全带默认值，旧调用不传即原行为）；
- 联合键（tid 第一段+毫秒窗两级过滤）模式下 `-C` 加在一级 grep，二级 `-E` 过滤会把上下文行吃掉——完整 tid 键不受影响；页面查看场景以完整 tid 键为主，影响有限；
- 行级"拉取"仅覆盖单应用场景，跨应用批量仍走文件圈定弹窗。

## 追补（同日）：日志目录端口硬编码修复

- **现象**：prod 应用 RTA促销2.0-API（rpeApi）locate 报"全部 17 实例均未发现自己 IP 的活跃日志目录"，但实例内 `pwd` 实证目录存在：`/web/logs/app/rpe/rpeApi/10.33.107.218:1314559295`；
- **根因**：目录推导硬编码 `{podIP}:8080`（`discover_log_dirs` 与 `list_files` 两处）——此前探查过的应用恰好都是 8080 端口，rpeApi 的日志目录端口是随机实例端口 `1314559295`，精确拼接永远失配；
- **修复**：改为 `find -name "{podIP}:*"` 通配匹配自己 IP 的目录（端口任意），活性判断保留；输出校验仍要求 `{IP}:` 前缀防通配意外。NFS 挂载视图差异的"逐 Pod 查自己 IP"根治语义不变；
- **回归**：新增 3 用例（端口通配命中/活性不通过返回空/外来 IP 目录防御拒绝），55 用例全过；
- **部署**：仅 Agent 执行器改动，**重打包部署即生效**（服务端/前端零改动）。
