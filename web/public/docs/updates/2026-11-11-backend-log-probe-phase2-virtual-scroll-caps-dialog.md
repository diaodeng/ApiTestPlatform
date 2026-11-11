# 2026-11-11 后端日志探查二期：虚拟滚动 + 滚动自动加载 + 执行参数弹窗 + 文件圈定交互增强

## 变更主题

查看器与表单交互二期四项（D1~D6），承接三期（记录表/分页查看/统一限额）遗留体验项。

### D1 日志查看器虚拟滚动（logVewComponent）

- 仅**不换行模式**且行数 >2000 时启用：spacer 撑总高（行数 × 21px 固定行高）+ translateY 平移，只渲染视口 ±20 行；
- 换行模式行高不定，退回原全量渲染（零改动）；≤2000 行也走全量渲染；
- 搜索命中跳转虚拟模式适配：目标行不在渲染范围时先按行号×行高定位再 scrollIntoView；
- 挂载后补算视口范围（props.logs 的 immediate watch 先于挂载执行，大日志首帧防空白）；
- 替代此前"5 万行截头部"护栏在不换行模式下的作用（护栏仅剩换行模式生效）。

### D2 Agent 分页摘要校验缓存

- `file_read` 分页模式整文件 sha256 加进程内缓存（key=resource_id，value=(size, mtime_ns, sha256)）；
- size+mtime 任一变化即失效重算，文件被替换/追加都能感知；删除资源同步清缓存防同 id 复用串用；
- 效果：翻同一产物多页不再每页整文件哈希（10M 产物从每页几十 ms 到首次之外零开销）。

### D3 查看弹窗滚动到底自动加载

- logVewComponent 新增 `near-bottom` 事件（距底 <200px 触发，未监听的旧调用零影响）；
- 探查看弹窗监听该事件直接调「加载更多」（组件内 loading 防重入 + hasMore 判断兜底），长日志无需手动点击翻页。

### D4 执行参数弹窗（caps 请求级覆盖）

- 探查表单新增「执行参数」按钮 + 弹窗：8 个 caps 键请求级覆盖（并发 Pod 数/单 Pod 超时/locate 总超时/每应用行数/每应用实例上限/活跃目录窗口/拉取上限 M/产物存活小时）；
- 留空=不下发（用管理员配置默认值）；有覆盖值时按钮带「覆」标记；「全部恢复默认」一键清空；
- `fetchMaxBytesM` 前端 M 换算字节后下发；服务端白名单键+正数校验链路（三期已就绪）零改动。

### D5 文件选择弹窗增强

- 文件清单**按文件名排序**展示；弹窗顶部**按文件名实时过滤**（忽略大小写，跨应用统一，过滤后空应用隐藏，无匹配有独立空态）；
- 「选择文件」按钮加 loading；拉取清单失败时**保留旧清单**（不再清空白屏），提示可重试。

### D6 应用范围↔全部应用互斥

- 勾选任一具体应用自动取消"探测全部注册应用"；反向（全部应用时多选禁用）原有 `:disabled` 保持。

## 涉及文件

| 端 | 文件 |
|---|---|
| 前端 | `web/src/components/hrm/common/logVewComponent.vue`（虚拟滚动双路径渲染 + near-bottom 事件） |
| 前端 | `web/src/components/ticket/BackendLogProbeCore.vue`（执行参数弹窗、文件弹窗搜索/排序/loading/保留旧清单、互斥联动、near-bottom 接线） |
| Agent | `client_new/services/agent_file_service.py`（分页 sha256 缓存 `_cached_sha256`） |

## 验证

- client_new：`test_agent_file_service.py` + `test_backend_log_probe.py` 73 passed, 1 skipped；
- server：`test_ticket_ai_backend_log_evidence.py` 14 passed；改动文件 ruff 全过；
- web：`npm run build:prod` ✓。

## 部署清单

| 项 | 操作 |
|---|---|
| Agent | 重打包部署（file_read sha 缓存） |
| 服务端 | 无改动，无需重启 |
| 前端 | 重建 dist 已完成，部署 dist |

## 剩余风险

- 虚拟滚动固定行高 21px 与 CSS line-height 1.6×13px≈20.8px 存在亚像素误差，长距离滚动累计偏差由视口范围 ±20 行缓冲吸收，个别极端缩放场景行高估算略偏（不影响正确性）；
- 搜索命中列表（hitPositions）仍全量计算——几十万行时输入搜索词会有一帧卡顿（分词扫描为纯 JS，未做 Web Worker）；
- 历史拉取「重拉」不回填执行参数弹窗的覆盖值（按设计：覆盖值仅本次生效）。
