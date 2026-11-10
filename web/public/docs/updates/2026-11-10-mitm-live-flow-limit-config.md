# 2026-11-10 mitmproxy 内存保留上限配置化 + 清空按钮联动清理内存

## 变更主题

1. **内存保留上限配置化（实时生效）**：原硬编码的 helper 内存原始流量保留上限（200 条 / 256MB 双约束 LRU）开放为设置项——「设置 → 基础配置 → 内存保留条数（50~2000）/ 内存保留上限 MB（64~2048）」，默认值不变。**保存后实时生效**：调大=新建流量按新上限保留（已淘汰流量不复活）；调小=立即淘汰超限旧记录。列表条数上限（`flow_record_limit`）钳制目标从固定 200 改为跟随内存条数配置，重放按钮显隐同步跟随——用户调大上限后列表/重放能力自动同步扩大。
2. **「清空」按钮联动清理内存**：工具栏「清空」此前只清前端列表数组，内存中的原始流量字节仍在（LRU 慢慢淘汰）；现改为**同时发送 `clear_flows` 命令清理 helper 内存数据**——重放/查看完整 Body/存为 Mock 的数据源立即释放，内存归还系统。清空前如需重放/转 Mock 请先操作（按钮提示与文档均已说明）。

## 实现说明

- **model**（`config.py`）：`live_flow_max_count=200` / `live_flow_max_bytes_mb=256`（前端保存侧钳制 50~2000 / 64~2048）。
- **mock_handle**：`__init__` 增加 `max_count`/`max_bytes` 可选参数（非法值回退模块常量，既有测试 monkeypatch 路径语义收敛为构造注入）；`_evict_live_flows_locked` 改读实例属性；新增 `update_live_flow_limits`（锁内更新 + 调小立即淘汰）与 `clear_live_flows`（清空返回条数）。
- **helper**：`_build_master` 构造 MockHandle 时从配置传入；`update_config` 增加 `_apply_live_flow_limits`（`call_soon_threadsafe` 切事件循环热更新，与 `_apply_runtime_options` 同模式）；新增 `clear_flows` 命令；`main()` 分派接入。
- **mitm_api**：新增 `clear_flows` 接口（helper 未运行时也返回成功——无内存数据可清）。
- **前端**：`LIVE_FLOW_MAX_COUNT` 常量改为 `getLiveFlowMaxCount()` 动态读配置（列表钳制/重放显隐/记录上限钳制三处联动）；设置弹窗两个新输入框（带内存占用警告文案）；清空按钮接线 `clear_flows`。

## 决策记录

- **实时生效而非重启生效**（用户决策）：调大只影响新建流量（已淘汰不复活），调小立即淘汰；保存 toast 与文档说明该语义，避免"调大后旧流量没回来"的困惑。
- **测试桩模式迁移**：`test_live_flows_lru.py` 原通过 monkeypatch 模块常量控制上限，实例属性快照后该路径失效——改为构造参数注入（`MockHandle(max_count=N)`），恰为配置化后的正式路径。

## 验证

- 新增 `tests/test_live_flow_limits_config.py` 11 用例（默认回退/自定义注入/非法值/热更新调大调小立即生效/字节淘汰/清空计数/清空后再注册）；`test_live_flows_lru.py` 3 处 monkeypatch 用例改为构造注入，8 用例全过；
- 全量回归 373 passed（1 failed 为 ticket_ai 基线既有）；node --check 通过。

## 部署

仅客户端（client_new）改动，需重新打包。
