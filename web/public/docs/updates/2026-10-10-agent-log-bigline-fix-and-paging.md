# 2026-10-10 - 客户端日志：大行卡死修复 + 分页浏览 + 自动换行开关

## 修复

- **客户端日志实时刷新"卡死"修复**（根因）：客户端增量读取（requestType=9 `log_read`）原逻辑"读取窗口内没有换行符就不推进偏移"。当日志中出现超过单次读取窗口（256KB）的超长单行（如 AI 分析任务下发时 `agent_server.py` 全量记录请求 payload，实测单行达 337KB/347KB），窗口内永远找不到换行符，偏移永久卡死在该行起点——Web 上表现为：实时刷新只更新到某时刻（该大行之前），之后的日志（含后续正常小行）全部看不到。
  - 修复逻辑：窗口内无换行时先扩窗重读（上限 1MB，尽量整行读入）；扩窗后仍无换行且已到文件末尾则截断输出该半行并推进偏移（行尾撕裂由下一轮增量自然衔接），仅当后面还有更多字节时才保守等待。
  - 影响版本：2026-10-10 之前构建的 client_new 均存在此问题，需升级客户端。

## 新增

- **客户端日志分页浏览**：客户端新增只读命令 `log_page`（requestType=9 通道内新增 action），按真实行号分页读取日志文件（默认 500 行/页、上限 2000，单行截断 4096 字符防超长行撑爆响应；行索引按文件大小缓存，文件变化自动重建；文件末尾换行符不产生幻影空行）。
- 服务端新增代理接口 `GET /qtr/agent-log/{agent_code}/page`（参数 name/page/pageSize/order，page 传 -1 表示最后一页；权限沿用 `qtr:agentlog:view`），契约统一 snake→camel 转换。
- Web「客户端日志」页面重构为浏览/实时双模式：
  - 浏览模式（默认）：进入页面落在最后一页（最近的日志），支持首页/上一页/下一页/末页/跳到最新，行号为文件内真实行号；
  - 实时模式：勾选「实时刷新」后从文件末尾开始增量追新（原逻辑不变），取消勾选自动回到浏览模式最后一页；
  - 新增「自动换行」开关：开启时超长行折行显示（原行为），关闭时不折行、查看器横向滚动查看完整行；
  - 超长截断的行显示「超长截断」标记。

## 技术说明

- 大行根因定位方法（复盘）：本地对日志文件做字节级模拟 `read_increment` 复现偏移卡死；登录生产环境按前端逻辑走真实接口链路（探大小→读尾窗→轮询），证实尾窗最后一行停在大行前、连续轮询增量恒为 0。
- 分页行索引：客户端按 `(文件路径, 文件大小)` 缓存"行号→字节偏移"数组，大小一致直接复用、变化即全量重扫（日志文件 MB 级，毫秒级完成，正确性优先）。
- 响应契约：client `log_page` 结果经 `_wrap` 收进 `data` 字段（`AgentResponseWebUI.data` 即 client 原始 result，success 与业务键同层），server 代理 `_camel_keys` 统一转 camel 后回浏览器。
- 生产冒烟说明：本次验证中生产环境 `/qtr/agent-log/*/page` 返回 404 属预期（新路由未发版），已有 files/content/search 三接口 200 正常；新接口需随下次后端发版生效。

## 影响范围

- client_new：`services/agent_log_service.py`（read_increment 修复 + log_page 新增），需重新打包部署客户端后生效。
- server：`module_qtr/service/agent_log_proxy_service.py`（read_page）、`module_qtr/controller/agent_log_controller.py`（page 接口），需后端发版。
- web：`web/src/api/monitor/agentLog.js`（getAgentLogPage）、`web/src/views/monitor/agentLog/index.vue`（双模式重构）。
- 用户文档同步更新：`web/public/docs/log_center.md` 客户端日志章节。
