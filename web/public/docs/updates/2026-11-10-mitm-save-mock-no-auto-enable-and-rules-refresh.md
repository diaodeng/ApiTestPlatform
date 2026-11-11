# 2026-11-10 mitmproxy 存为 Mock 行为调整 + 规则列表即时可见修复

## 变更主题

1. **存为 Mock 不再自动开启本地 Mock 总开关**：原实现追加规则的同时强制 `local_mock_enabled=True`（自动打开「启用本地文件 Mock」）；调整为**只追加规则**，是否启用 Mock 由用户自行操作。开关关闭时规则已保存但不生效，打开开关并保存配置后生效。
2. **存为 Mock 后「管理本地规则」立即可见新规则**：原实现只同步了 `session.config`，未同步页面闭包变量 `config`——设置弹窗按 `config` 深拷贝规则工作副本，导致刚存的规则在「管理本地规则」弹窗中看不到，必须切到其他页面再切回来（触发 init 重读配置）才出现。一行修复：存为 Mock 成功后同步页面级 `config` 变量。

## 复制菜单格式说明（用户疑问澄清）

复制 ▾ 下拉共 7 项，与 mitmproxy 12.2.3 原生 Export 体系的**全部 5 种格式一一对应**，无遗漏：

| 菜单项 | 对应功能 |
|---|---|
| 复制请求文本 | 前端拼接：请求行+请求头+Body 的可读文本 |
| 复制响应文本 | 前端拼接：状态行+响应头+Body 的可读文本 |
| 复制 cURL 命令 | mitmproxy Export `curl`：生成可在终端直接重发该请求的 curl 命令 |
| 复制 HTTPie 命令 | mitmproxy Export `httpie`：同上，HTTPie 工具格式 |
| 复制原始请求报文 | Export `raw_request`：原始 HTTP 请求报文（字节级） |
| 复制原始响应报文 | Export `raw_response`：原始 HTTP 响应报文（字节级） |
| 复制完整报文(请求+响应) | Export `raw`：请求+响应两段报文（`\r\n\r\n` 分隔） |

**关于 locust 与 HAR**：已核实本机 mitmproxy 12.2.3 源码（`mitmproxy/addons/export.py` 的 `formats` 字典），原生支持格式就是 curl/httpie/raw/raw_request/raw_response 这 5 种——**没有 locust，也没有 HAR**。mitmproxy 自带 web 页面的导出菜单同样只有这 5 种；HAR 在 mitmproxy 中是独立的 hardump 机制（不在导出菜单），locust 官方从未提供。故此前实现即为完整对齐，非缺失。

## 实现

- `mitm_api.py`：`save_flow_as_mock` 删除 `config_data["local_mock_enabled"] = True`，注释说明由用户自行开关。
- `mitm.js`：存为 Mock 成功回调补 `config = session.config`。

## 验证

- `node --check` 通过；`test_save_flow_as_mock.py` + `test_local_mock.py` + `test_export_and_sticky_cookie.py` 共 38 用例全过。

## 部署

仅 client_new 改动，需重新打包。
