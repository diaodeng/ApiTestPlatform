# 2026-11-10 mitmproxy 复制 cURL/HTTPie 报错修复（Export addon 方法名用错）

## 问题现象

复制 ▾ 菜单选「复制 cURL 命令」「复制 HTTPie 命令」报错，helper 日志：

```
导出流量失败 flow_id=replay-..., fmt=curl: 'Export' object has no attribute 'export'
```

raw 系列三种格式（原始请求/响应/完整报文）与前端拼接两种（请求/响应文本）均正常。

## 根因

`export_flow` 调用 Export addon 实例时用了 `export_addon.export(flow, "curl")`——但 `Export` addon 的命令方法名是 **`export_str(format, flow)`**（`mitmproxy/addons/export.py` 中 `@command.command("export")` 装饰的方法），不存在 `export` 方法。

**漏测原因**：单测的 `_FakeExportAddon` 替身恰好自定义了 `export(flow, fmt)` 方法，且标称「真实 Master」的用例中 `runtime._master` 实际挂在 FakeMaster 上、从未指向真实 Master——替身契约与真实 addon 不一致 + 真实实例没被走到，两个缺陷叠加导致测试全绿而真机报错。

## 修复

- `helper_process.py`：curl/httpie 统一走 `export_addon.export_str(normalized_fmt, flow)`（参数序为 format 在前，与 mitmproxy 命令签名一致）；raw 系列纯函数调用不变。
- `test_export_and_sticky_cookie.py`：
  - `_FakeExportAddon` 契约对齐真实方法名 `export_str(fmt, flow)`；
  - curl/httpie 两个用例把 `runtime._master` 显式指向真实 `Master` 实例（`runtime._master = m`），确保走到真实 Export 实例而非替身。

## 教训

替身测试必须对齐真实契约的方法名与参数序；「用真实 Master」的用例必须真的把替身对象替换为真实实例，否则等于没测。此前 3f07954d 交付时声称「测试用真实 Master 装载验证」实际未达成，验证要求打了折扣。

## 验证

- `test_export_and_sticky_cookie.py` 12 用例全过（含修复后真实 Export 实例的 curl/httpie 生成）；
- 全量回归 381 passed + 1 skipped；`test_ticket_ai_result_retry.py` 1 例失败为存量问题（基线 stash 对照实锤，与本次改动无关，属工单 AI 域）。

## 部署

仅 client_new 改动，需重新打包。
