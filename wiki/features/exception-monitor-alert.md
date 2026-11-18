# 服务端异常监控与告警（2026-11-17）

## 背景与目标

服务端此前对运行异常没有聚合与告警能力：HTTP 未处理异常只靠请求日志中间件记录后返回 500 空响应，Celery 任务失败虽有落库（任务状态 + 执行日志 `exception_info`）但没有主动通知。排查只能翻 `logs/{date}/error-*.log` 纯文本。

目标：异常自动聚合落库 + 按配置告警（飞书群卡片/文本 + 电话加急），支持去重窗口、告警时段（夜间静默）、黑白名单过滤，默认关闭。

## 架构决策

### 1. 采集与发送解耦（核心决策）

异常点**只落库不直发**，由独立扫描任务判定后统一发送：

- 业务链路零阻塞：采集只做一次指纹 upsert，内部吞掉所有自身异常；
- 去重/统计/过滤天然成立：扫描任务在事件表上做窗口判定，不需要在异常点维护内存态；
- 防止"异常处理代码自身出异常"引发雪崩；
- 代价：告警有最多一个扫描周期的延迟（60 秒），可接受。

### 2. 指纹口径

`SHA1(error_type + module + 归一化消息)`：

- error_type 与 module 必参与：不同接口/任务的同名异常分开告警；
- 消息归一化：UUID / 16 位以上十六进制串 / 2 位以上数字 / 引号内容 → 占位符，保证"同一接口对不同工单报同类错"聚合为同一指纹；
- 风险与取舍：归一化过粗会把不同错误合并（指纹过粗）、过细会告警风暴。当前规则保守，宁可偶尔多拆指纹也不合并真实不同的错误。

### 3. 采集点（3 处）

| 采集点 | 位置 | module 值 | 覆盖 |
| ---- | ---- | ---- | ---- |
| 全局兜底 Exception handler | `server/exceptions/handle.py` | `api` | 所有 HTTP 接口未处理异常；响应契约保持 500 不变 |
| Celery 任务统一失败分支 | `server/module_task/celery_tasks.py` `execute_registered_job` except | 任务键 | 所有 `@register_job` 任务失败 |
| 同步/异步采集 util | `modules/monitor/util/exception_capture_util.py` | 任意 | 供后续链路手动接入 |

### 4. 统计口径的明确取舍

`occur_count` 是指纹维度的单调累计值，**不精确拆分"上次告警后新增"**——拆分需要额外的发生流水表，成本高且扫描锁下单机写入的估算口径不可靠。告警正文统一展示累计发生次数 + 首次/最近发生时间，判断活跃度足够。

### 5. 电话加急实现

飞书 `PUT /im/v1/messages/{message_id}/urgent_phone`：

- `send_configured_notification_async` 不返回 message_id，因此加急前**单独重发一条轻量文本**到第一个群拿 message_id（复用 `_send_feishu_text_messages_with_details`），再对 `openIds` 逐个 urgent_phone；
- 需要应用权限 `im:message:urgent_phone`（部署时需在飞书管理后台确认开通，未开通时加急失败只落日志，不影响群告警）；
- 触发阈值 `phoneUrgent.occurThreshold` 按指纹累计发生次数判定。

## 文件清单

```
server/modules/monitor/                     # 新监控域
├── entity/do/exception_event_do.py         # 异常事件聚合表 ORM
├── dao/exception_event_dao.py              # 指纹 upsert（ORM select，勿用 __table__.select）
├── util/fingerprint_util.py                # 归一化 + 指纹（纯函数）
├── util/exception_capture_util.py          # 同步/异步采集入口（吞异常）
└── service/exception_alert_service.py      # 扫描判定+渲染+发送+电话加急编排

server/exceptions/handle.py                 # 挂兜底 Exception handler（采集后仍返回 500）
server/module_task/celery_tasks.py          # execute_registered_job 失败分支挂采集
server/module_task/scheduler_maintenance.py # scan_exception_alerts 任务（契约 docstring）
server/config/get_db.py                     # 显式注册 ORM 保证 create_all 建表
server/sql/20261117_exception_monitor_alert.sql  # 建表（幂等）+ 登记 60 秒扫描任务
web/public/docs/exception-alert.md          # 用户说明
```

## 配置契约（sys_config `system.exceptionAlert`）

见用户说明 `web/public/docs/exception-alert.md` 的配置项表。要点：

- `enabled` 默认 false（用户明确要求默认关闭）；
- `alertStartHour`/`alertEndHour` 左闭右开小时区间，start>=end 回退全天（配置错误兜底）；
- filterMode=blacklist（默认，全告警排除）比 whitelist 安全——whitelist 漏配会静默吞掉真实故障，空白名单=全不告警是有意行为；
- 渠道契约与 `credential.notify` 完全同构（sendMode/pushIds/appChatIds/appId/appSecret），复用 `TicketSyncNotifyService.send_configured_notification_async`。

## 防自激设计

1. 采集 util 两入口内部全吞异常，只落日志；
2. 扫描时 module=`exception_alert`（告警链路自身）固定跳过；
3. 发送失败不回写 `last_alert_at`，下轮自动重试（自愈）；
4. 扫描任务 allow_concurrent=0，多实例不重复发送。

## 验证记录（2026-11-17 本地）

- 指纹归一化：同错误不同 ID 聚合同指纹、不同错误不同指纹 ✅
- 任务注册链 + docstring 契约测试 `test_job_doc_contracts.py` 17 passed ✅
- 时段判定（含 start>=end 兜底）、黑白名单过滤 ✅
- DAO upsert：SQLite 内存库真实 ORM 验证聚合/计数/样例刷新 ✅（⚠️ DAO 里 `__table__.select().scalars()` 返回首列 int 不是实体，必须用 ORM `select(Model)`）
- 默认关闭整轮跳过、发送成功回写 alert_count/last_alert_at ✅
- 兜底 Exception handler 注册 ✅

## 遗留与后续

- 异常事件表暂无前端页面（查看需查库）；若需要可在监控域补 controller+页面；
- `resolved_at`（标记解决）字段已预留，"标记解决后复发重新告警"的交互未做；
- loguru error sink 兜底采集点（覆盖背景协程异常）未挂，当前两个采集点覆盖 HTTP 与任务主链路，够用后置；
- 飞书 `im:message:urgent_phone` 权限需部署时人工确认。

## 配置可视化（2026-11-18 补充）

- 配置卡落点：服务端日志页顶部「异常告警设置」按钮 → 弹窗（`ExceptionAlertConfigCard.vue`，destroy-on-close 懒加载）——首版用底部折叠区，用户反馈折叠方式不友好改为按钮+弹窗；选日志中心而非系统配置页的原因：告警与日志同属运维监控场景，且系统配置页定位是平台基础配置（2026-11-18 方案评审结论：系统配置页"单页平铺+一次 PUT 更新 11 键"结构待改造，新配置项默认走域自治，见方案分析会话记录）；
- 接口：`GET/PUT /monitor/exception-alert/config`（controller 在 `monitor_log/controller/exception_alert_config_controller.py`，与日志同域）；查看复用 `monitor:serverlog:view`，保存独立权限 `monitor:exceptionAlert:config`；
- 校验收紧：`save_alert_config` 新增——时段 start>=end 拒绝保存（原扫描侧兜底全天容易掩盖配置错误）、去重窗口 1~1440、电话加急开启时强制依赖飞书渠道+openIds+凭证；appSecret 空值沿用原配置由 controller 处理（凭证提醒同范式）；
- 按用户指示仅实施方案①（异常告警配置卡），系统配置页按块保存改造等其余步骤暂缓。
