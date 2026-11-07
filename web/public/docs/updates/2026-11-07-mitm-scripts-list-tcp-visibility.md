# 2026-11-07 mitmproxy 自定义脚本列表管理 + 直通连接可见性

## 变更主题

1. **自定义脚本列表管理**：`script_path` 单文件字段从未被消费（死配置），升级为 `script_entries` 列表——「设置 → 基础配置 → 自定义脚本 → 管理脚本」弹窗维护（路径/备注/启停，支持选择文件），启用条目经 `options.update(scripts=[...])` 热加载/卸载（mitmproxy ScriptLoader 机制，脚本文件变更自动重载，异常隔离不影响代理转发）。
2. **直通连接可见性（passthrough_tcp_visible，默认关）**：开启后直通域名改走 `tcp_hosts`（TLS 仍密文透传、不可 Mock），但列表显示 **TCP 占位行**（域名/端口/字节数，带「TCP」标记），用于确认直通连接活跃情况；配套 TcpMonitor addon 做消息上限清理（500 条/连接，仅影响统计展示）；关闭走 `ignore_hosts` 最轻路径。两者互斥切换，构建与热更新共用 `_runtime_options_updates` 口径。

## 性能与语义评估结论（tcp_hosts vs ignore_hosts，源码核实）

- 两者同走 TCPLayer：ignore=True 不建 flow 纯 SendData 转发；tcp 路径每数据块多一次对象构造 + 事件派发 + `flow.messages` 累积（已用上限清理兜底）；
- 测试平台吞吐量级下额外开销无感；数据面行为不变（仍不解密、不可 Mock），仅多一条连接级记录。

## 编辑器增强（同日补充）

- 修复「选择文件」无响应：过滤器串 `"Python 脚本 (*.py)|*.py"` 第二段缺括号导致 pywebview 抛错（本地 Mock 编辑器同款坑），改为单段 `"Python 脚本 (*.py)"`；
- 新增脚本三种来源：从已登记脚本选择（复制路径与备注）、选择已有文件、新建脚本（选目录+文件名，以内置模板落盘：慢请求日志 + 条件加头示例）；
- 「编辑内容」：读取脚本文件回填编辑框，保存写回（覆盖），保存后 mitmproxy 自动重载脚本；后端新增 `mitm.read_script_file` / `mitm.save_script_file`（UTF-8、.py 后缀校验、新建拒绝覆盖已存在文件）。

## 功能入口

桌面客户端 → 抓包（mitmproxy）页面 →「设置」→「基础配置 → 自定义脚本 → 管理脚本」；「直通域名 → 直通连接可见性」。

## 使用要点

- 脚本编写约定：模块级 `addons = [...]` 加载，`load()` 注册选项，钩子内异常被隔离；示例见用户文档；
- 直通可见性开启后 TCP 行的「大小」为透传字节数（密文），不参与断点/延迟/Mock；流量过滤 host 规则命中的 TCP 连接同样不记录。

详细说明见 [mitm-proxy 抓包与 Mock 使用说明](../client/mitm-proxy.md)。
