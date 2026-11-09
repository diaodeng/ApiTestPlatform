# 2026-11-09 mitmproxy 启动异常修复：addon 动态选项不能在 Options 构造时传入

## 现象

启动 mitmproxy（helper 进程）立即异常结束，日志报错：

```
mitmproxy 会话异常结束: 'Unknown options: anticache, anticomp, modify_headers, modify_body, map_local, scripts'
```

## 根因

1. **报错的六个选项不是 mitmproxy 核心选项**：`anticache/anticomp/modify_headers/modify_body/map_local/scripts` 由默认插件集（AntiCache/AntiComp/ModifyHeaders/ModifyBody/MapLocal/ScriptLoader 等 addon）在 `addons.add()` 装载时才动态注册进选项表；`Options(**kwargs)` 构造时若这些选项尚未注册，`optmanager` 直接抛 `Unknown options`（`optmanager.py`）。
2. **周末提交（11-07，a125691d→e670d9eb）把这六个选项挪进了 `_build_master` 的 `Options(...)` 构造参数**，而该构造发生在 `DumpMaster/ManagedWebMaster` 构造**之前**——此时默认插件集尚未装载、选项表里没有它们，构造即炸。
3. **为什么以前没炸**：此前这些选项走 `_apply_runtime_options` 热更新路径（Master 构造后 `master.options.update(...)`，那时 addon 选项已注册，合法）。周末改动将「构建时传入」与「热更新」统一为 `_runtime_options_updates` 口径时，误把 addon 选项提前到了构造期。
4. 与 mitmproxy 版本无关：11.x 与 12.x 中这些选项均为 addon 动态注册（本机 12.2.3 实证：`Options()` 构造后六个键均不存在，装载 default_addons 后均存在）。核心选项 `ignore_hosts/allow_hosts/tcp_hosts/client_certs/ssl_verify_upstream_trusted_ca` 构造期可用，报错列表恰好不含它们，即为佐证。

## 修复

`client_new/services/mitmproxy_service/helper_process.py` `_build_master`：

- `Options(...)` 构造只传核心选项（listen/ssl/ignore_hosts/allow_hosts/tcp_hosts/client_certs/ssl_verify_upstream_trusted_ca/mode/confdir）；
- 六个 addon 选项收敛为 `addon_options` 字典，在 `DumpMaster/ManagedWebMaster` 构造完成后 `master.options.update(**addon_options)` 写入（web 分支并入既有的 `master.options.update(web_host=...)` 调用）；
- 热更新路径 `_apply_runtime_options` 语义不变（Master 构造后本就合法）。

## 验证

- 真实 mitmproxy 12.2.3 环境：核心选项构造 `Options` → 构造 `DumpMaster` → `options.update(anticache/modify_headers/...)` 全链路通过；
- `tests/test_runtime_options.py`、`test_scripts_and_tcp_monitor.py`、`test_breakpoint_filter.py`、`test_flow_filter_record.py` 30 passed；
- 全量回归 334 passed，1 failed（`test_ticket_ai_result_retry.py`，基线 stash 对照同样失败，与本次改动无关）。

## 教训

- mitmproxy 选项分两类：**核心选项**（Options 构造期可用）与 **addon 动态注册选项**（Master 构造装载默认插件集后才可用）；传参时机必须区分，不能因为「构建与热更新共用同一口径」就把 addon 选项提前到构造期。
- 该类问题的快速判别：报错选项名是否全部是某次提交新加入 `Options(...)` 构造的参数，且报错发生在 Master 构造前。

## 部署

仅客户端（Agent 侧）更新，需重打包 client_new。
