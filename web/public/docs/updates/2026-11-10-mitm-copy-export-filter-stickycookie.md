# 2026-11-10 mitmproxy 复制导出收敛 + 列表过滤表达式 + 粘性 Cookie

## 变更主题

对照 mitmproxy 自带 web 页面能力盘点后的三项增量接入：

1. **复制/导出收敛为下拉菜单**：详情工具栏原「复制请求 / 复制响应 / 复制 cURL」三按钮收敛为一个「**复制 ▾**」下拉按钮，弹出菜单选择复制内容——新增 mitmproxy 原生导出格式 **HTTPie 命令 / 原始请求报文 / 原始响应报文 / 完整报文（请求+响应）**，共 7 项。自研 PowerShell 续行版 cURL 构造函数（`buildCurl`）随之删除，统一走 mitmproxy Export addon 原生格式。
2. **列表搜索框升级（过滤表达式）**：搜索框以 `~` 开头时走 mitmproxy 过滤表达式——`~d` 域名 / `~u` URL路径 / `~m` 方法 / `~c` 状态码 / `~s` 状态说明，支持 `& | !` 与括号组合（`&` 优先级高，与 mitmproxy 一致）；否则保持原子串匹配。表达式在前端本地编译匹配（FlowItem 字典），无效表达式不过滤并在悬停提示说明。
3. **粘性 Cookie（StickyCookie addon）**：设置弹窗「请求净化」分组下新增「启用粘性 Cookie」+「Cookie 作用范围」——命中过滤表达式的请求，服务器下发的 Set-Cookie **自动回填到后续同域请求**，重放/文件回放时自动续上录制期间的登录态，解决"录制的 Cookie 回放时已过期"痛点。热生效。

## 实现说明

- **helper**（`helper_process.py`）：`export_flow` 命令——curl/httpie 经 `master.addons.get("export")` 走 addon 命令（依赖 `ctx.options`，直接调模块函数会 `ctx.options` AttributeError，测试实证）；raw 系列纯函数直调，bytes 按 utf-8 解码（errors=replace）；`_runtime_options_updates` 增加 `stickycookie`（开关开+表达式非空才下发，`or None` 归一空串——mitmproxy None=关闭语义，空串报 OptionsError）+ `_build_master` addon_options 增加该键（构造后 update，遵守 addon 动态选项时机）。
- **mitm_api**（`mitm_api.py`）：`export_flow` 复用 request_seq 等待机制；result 配对分支扩为五命令。
- **前端**（`mitm.js`）：复制下拉（openModal 弹窗菜单，与 pos.js 更多操作同模式）；`compileFlowFilter`（tokenize + 递归下降，`&` 优先级高于 `|`，编译失败返回 null 按不过滤）；设置弹窗粘性 Cookie 组（开关联动置灰、隐藏不清空）。

## 关键坑

- **curl/httpie 导出不能直调模块函数**：`export.curl_command(f)` 依赖 `ctx.options`（`export_preserve_original_ip`），未在 Master 上下文内时 AttributeError；必须经 addon 实例（`addons.add(Export())` 注册选项后）调用——测试用 `asyncio.run` + 真实 Master 装载验证。
- **stickycookie 空串**：mitmproxy 语义 None=关闭、空串=OptionsError，配置"开关开但表达式空"必须归一为 None。
- **前端过滤表达式**：mitmproxy flowfilter 是 Python 库无 JS 等价物，自研子集实现（5 个常用单元 + 布尔组合）；stub 环境真跑 20 用例（`node --check` 查不出逻辑错）。

## 验证

- 新增 `tests/test_export_and_sticky_cookie.py` 12 用例（stickycookie 三态、导出格式校验/淘汰/五种格式真实生成、命令接线）；
- 前端过滤表达式 stub 环境真跑 20 用例全过（单元匹配/布尔组合/优先级/括号/4 种无效表达式）；
- 全量回归通过；node --check 通过。

## 部署

仅客户端（client_new）改动，需重新打包。
