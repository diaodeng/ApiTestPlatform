# 2026-11-10 mitmproxy 存为 Mock + 列表/内存条数联动修正

## 变更主题

1. **存为 Mock（抓包响应沉淀为本地 Mock 规则）**：流量详情区新增「存为 Mock」按钮——把选中流量的**真实响应**一键沉淀为本地 Mock 规则并立即生效：响应体落盘到客户端 `mock_captured/` 目录，自动生成一条规则（精确匹配/实际方法/路径去 query/实际状态码与 Content-Type/非标准头进附加响应头）追加进「本地规则」列表，本地 Mock 总开关自动打开。之后命中同一路径的请求直接返回这份录制的响应，不打真实服务器——零手写规则、零造文件的 Mock 数据沉淀方式。
2. **列表/内存条数联动修正**：列表条数上限（`flow_record_limit`，默认 500→**200**）与 helper 内存原始 flow 保留上限（`LIVE_FLOW_MAX_COUNT`=200）对齐——此前列表可配置到 500，超过 200 的行只剩截断展示文本（重放/查看完整 Body/存为 Mock 必败）。三层修正：模型默认值改 200、保存侧钳制 1~200、前端消费侧再兜底 min(limit, 200)；列表中超过内存上限的旧行**不显示重放按钮**（近似 LRU 口径，点击报错兜底）。

## 背景：离线应答（server_replay）与现有 Mock 的差异分析

- server_replay 是「按请求精确指纹（含 query/body）匹配录制响应」的**消耗型队列**（默认命中即 pop），与现有 Mock 的「路径规则匹配 + 固定响应」语义不同；
- 用户需求「抓到的数据直接变 Mock 数据」采用**转本地规则**形态而非开 server_replay：匹配口径/优先级/启停管理全部复用现有链路，无新概念；server_replay 的消耗型语义易造成"第二次没命中"困惑，不接入。

## 实现说明

- **helper**（`helper_process.py`）：`save_flow_as_mock`——校验（响应到达/非 ws/非流式/未淘汰）→ `response.content`（mitmproxy getter 自动解压，存明文与本地 Mock 回放语义一致）→ 落盘 `mock_captured/{method}_{路径sha1前16}_{时间戳}.json|bin` → 规则 JSON（附加头剔除 content-length/content-encoding/transfer-encoding 等回放冲突头）经 request_seq 机制返回；`main()` 分派接入。
- **mitm_api**（`mitm_api.py`）：`save_flow_as_mock`——取回规则 JSON → 追加进 `local_mock_rules` + `local_mock_enabled=True` → 复用 `save_config` 落配置（运行中走 update 热生效，本地规则不在重启敏感字段内）；返回值带更新后 config 供前端同步。
- **前端**（`mitm.js`）：详情区「存为 Mock」按钮（响应未到达/ws/TCP/流式置灰）；`LIVE_FLOW_MAX_COUNT=200` 常量 + 列表条数双处钳制 + 重放按钮按行绝对位置判定显隐（`absIndex >= flows.length - 200`）。

## 数据限制三层关系（现状梳理，本组修正对齐 ①②）

| 层 | 限制 | 位置 |
|---|---|---|
| ① helper 内存原始 flow | 200 条 + 256MB 双约束 LRU（`mock_handle.py`） | 重放/完整 Body/存为 Mock 的数据源 |
| ② 前端列表 | `flow_record_limit`（现默认 200=①，钳制 1~200） | 列表展示与选中 |
| ③ 单条 Body 展示文本 | 100k 字符截断 | 仅影响传输/渲染，完整内容走 ① |

## 验证

- 新增 `tests/test_save_flow_as_mock.py` 10 用例：校验分支（空 id/未运行/已淘汰/响应未到/流式/ws）、规则契约（exact/去 query/字段承接/附加头剔除冲突头/文件落盘内容）、gzip 响应存明文、命令接线；
- 全量回归 362 passed（1 failed 为 ticket_ai 基线既有）；node --check 通过。

## 部署

仅客户端（client_new）改动，需重新打包。

## 遗留

- 列表旧行不显示重放按钮为近似判定（LRU 的 _touch 续命可造成少量偏差），点击报错兜底；
- 流量记录上限已存配置值 >200 的旧配置由前端钳制兜底，无需迁移。
