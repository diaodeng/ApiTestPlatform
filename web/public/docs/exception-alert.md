# 服务端异常监控与告警

## 功能简介

服务端异常监控与告警用于自动发现服务端运行中的异常（HTTP 接口未处理异常、定时任务执行失败），并按配置发送告警通知。

核心能力：

- **异常自动采集**：接口 500 与定时任务失败按"指纹"自动聚合，同一类错误只记一行（含累计次数、首次/最近发生时间、样例堆栈、链路追踪 ID），不会刷爆存储；
- **告警通知**：通过已配置的通知渠道（推送配置 / 飞书应用直发群）发送告警文本与飞书卡片，卡片含异常类型、来源模块、累计发生次数、追踪 ID、消息与堆栈预览；
- **重复告警抑制（去重窗口）**：同一异常指纹在窗口期内（默认 30 分钟）不重复发送，窗口过后仍在新发生才再次告警；
- **发生次数统计**：告警内容带累计发生次数与首次/最近发生时间，可判断错误活跃度；
- **告警过滤**：支持黑名单（默认全告警、排除指定异常类型或模块）与白名单（只告警指定异常类型）两种模式；
- **告警时段**：可设置每天允许告警的小时区间（如 9~18 点），时段外静默不发送，事件保留、时段恢复后统一发送；
- **飞书电话加急**（可选）：达到发生次数阈值时，对指定人员发起飞书电话加急（urgent_phone）。

## 工作原理（简要）

1. 两个采集点把异常按指纹（异常类型 + 来源模块 + 归一化消息）写入异常事件聚合表 `exception_event`：
   - HTTP 接口未处理异常（全局兜底 handler，module=`api`）；
   - 定时任务执行失败（Celery 任务统一失败分支，module=任务键）；
2. 定时任务「服务端异常告警扫描」（建议 60 秒间隔）读取事件表，按配置完成过滤、去重、时段判定后发送告警；
3. 发送成功才回写"最近告警时间"；发送失败下轮自动重试。

设计上的两个重要约定：

- **采集与发送解耦**：异常发生时只落库不发送，保证业务链路零阻塞；
- **防自激**：告警链路自身的异常固定不发送告警（module=`exception_alert`），避免"告警故障→发告警→再故障"死循环。

## 入口与配置

功能无独立页面，行为由系统参数 `system.exceptionAlert`（系统配置表 `sys_config`）驱动，默认**关闭**。

### 可视化配置卡（推荐入口）

「系统监控 → 服务端日志」页面顶部有「异常告警设置」按钮，点击打开设置弹窗，表单化配置全部项（总开关/发送方式/去重窗口/告警时段/过滤模式与黑白名单/渠道/电话加急），保存即生效：

- 查看配置：需要 `monitor:serverlog:view` 权限（与服务端日志查看一致）；
- **保存配置**：需要 `monitor:exceptionAlert:config` 权限（角色管理中按需分配，独立于日志查看权限）；
- appSecret 保存后不回显明文（显示"已配置（留空沿用原值）"），留空提交不会清空原值。

### 直接改配置表（备用方式）

也可在「系统管理 → 参数设置」中新增键 `system.exceptionAlert` 保存以下 JSON，或直接操作数据库 `sys_config` 表：

```json
{
  "enabled": true,
  "filterMode": "blacklist",
  "errorTypeBlacklist": ["RequestValidationError", "LoginException"],
  "errorTypeWhitelist": [],
  "moduleBlacklist": [],
  "dedupWindowMinutes": 30,
  "alertStartHour": 9,
  "alertEndHour": 18,
  "sendMode": "push_config",
  "pushIds": ["推送配置ID"],
  "appChatIds": [],
  "appId": "",
  "appSecret": "",
  "phoneUrgent": {
    "enabled": false,
    "openIds": ["ou_xxx"],
    "occurThreshold": 5
  }
}
```

可在「系统管理 → 参数设置」中新增键 `system.exceptionAlert` 保存上述 JSON，或直接操作数据库 `sys_config` 表。

### 配置项说明

| 配置项 | 类型 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- |
| `enabled` | 布尔 | `false` | 总开关。**默认关闭**，不配置或为 false 时扫描任务每轮直接跳过、不发送任何消息 |
| `filterMode` | 字符串 | `blacklist` | 过滤模式：`blacklist`=全告警但排除黑名单；`whitelist`=只有白名单内的异常类型才告警 |
| `errorTypeBlacklist` | 字符串数组 | `[]` | 异常类型黑名单（精确匹配异常类型名，如 `ConnectionError`）。filterMode=blacklist 时生效 |
| `errorTypeWhitelist` | 字符串数组 | `[]` | 异常类型白名单（精确匹配）。filterMode=whitelist 时生效；**为空时所有异常都不告警** |
| `moduleBlacklist` | 字符串数组 | `[]` | 模块黑名单（前缀匹配来源模块），两种模式下都生效。定时任务的 module 是任务键（如 `module_task.scheduler_maintenance.xxx`），可用前缀排除整个模块 |
| `dedupWindowMinutes` | 整数 | `30` | 去重窗口（分钟）：同指纹距上次成功告警不足该窗口时不再发送；窗口过后仍有新增发生则再次告警 |
| `alertStartHour` | 整数 | `0` | 告警时段开始小时（0~23，含）。如需夜间静默设为 9 |
| `alertEndHour` | 整数 | `24` | 告警时段结束小时（1~24，不含），24 表示到次日 0 点。如 `9~18` 表示 9:00~17:59 告警，其余时段静默 |
| `sendMode` | 字符串 | `push_config` | 发送方式：`push_config`=走推送配置渠道；`feishu_app`=飞书应用直发群；`hybrid`=两者同发（与工单通知同语义） |
| `pushIds` | 字符串数组 | `[]` | 推送配置 ID 列表（「工单通知」中维护的推送配置）。sendMode 含 push_config 时必填 |
| `appChatIds` | 字符串数组 | `[]` | 飞书群 chatId 列表。sendMode 含 feishu_app 时必填 |
| `appId` / `appSecret` | 字符串 | 空 | 飞书应用凭证。sendMode 含 feishu_app 或启用电话加急时必填 |
| `phoneUrgent.enabled` | 布尔 | `false` | 是否启用飞书电话加急 |
| `phoneUrgent.openIds` | 字符串数组 | `[]` | 电话加急目标人员的飞书 open_id 列表 |
| `phoneUrgent.occurThreshold` | 整数 | `1` | 电话加急触发阈值：指纹累计发生次数达到该值才发起电话 |

### 告警时段示例

- 全天告警（默认）：`alertStartHour=0`、`alertEndHour=24`；
- 只在工作时间告警：`alertStartHour=9`、`alertEndHour=18`；
- 配置错误（start ≥ end）时服务端拒绝保存（`保存接口` 会报错），扫描侧兜底按全天告警。

时段外的新异常**照常采集**（事件表有完整记录），只是不发送；时段恢复后的第一轮扫描会把静默期积累的待告警指纹统一发出。

## 定时任务

扫描任务键：`module_task.scheduler_maintenance.scan_exception_alerts`

- 建议调度间隔：60 秒（告警最大延迟约 1 分钟）；
- 无业务参数；
- 执行部署 SQL（`server/sql/20261117_exception_monitor_alert.sql`）后自动登记，也可在「任务调度」页面手动创建；
- 并发互斥已开启（allow_concurrent=0），多实例不会重复发送。

## 消息样例

飞书卡片（红色主题）：

```
🔴 服务端异常告警
异常类型： ConnectionError
来源模块： module_task.scheduler_maintenance.xxx
累计发生： 42 次
首次发生： 2026-11-17 09:12:33
最近发生： 2026-11-17 14:55:01
去重窗口： 30 分钟
追踪ID：   job-8f2a1b3c
────────────────
消息样例：…
堆栈尾部预览：…（最后 6 行，截断 800 字符）
```

文本消息同步发送相同字段（推送配置渠道收到文本形态）。

## 电话加急说明

- 电话加急走飞书 `urgent_phone` API，需要飞书应用具备 **`im:message:urgent_phone`** 权限（管理后台 → 权限管理中确认并开通）；
- 触达对象是 `phoneUrgent.openIds` 里的具体人员（不是群）；
- 群卡片/文本发送成功后才会尝试电话加急；电话加急失败只记日志，不影响已发出的群告警；
- 建议把 `occurThreshold` 设为大于 1 的值（如 5），避免偶发一次异常就电话轰炸。

## 注意事项与常见问题

1. **告警没有发出来？** 依次检查：`enabled` 是否为 true → 当前时间是否在告警时段内 → 渠道配置是否完整（pushIds 或 appChatIds+凭证）→ 扫描任务是否已登记并启用 → 异常类型是否命中黑名单。
2. **同一错误一直不重复告警？** 属于去重窗口生效：窗口内新发生只累计次数。窗口过后若仍在新发生，会再次告警并带最新累计数。
3. **想排除某类噪音**：把异常类型名加进 `errorTypeBlacklist`（黑名单模式），或把噪音任务的模块前缀加进 `moduleBlacklist`（如 `module_task.scheduler_test.`）。异常类型名可在告警卡片或异常事件表 `error_type` 列查看。
4. **告警太频繁**：调大 `dedupWindowMinutes`（如 120），或收窄告警时段。
5. **指纹是什么口径**：异常类型 + 来源模块 + 归一化消息（数字/UUID/引号内容替换为占位符）。因此"同一接口对不同工单报同类错"会聚合为一个指纹；消息中唯一的差异（如具体报错文案不同）会拆成不同指纹。
6. **采集是否影响业务**：不影响。采集点内部吞掉自身异常，采集失败只落服务端日志；接口 500 的响应契约保持原行为。
7. **与日志中心的关系**：异常事件表只存样例与统计（"发现问题+指路"），完整明细仍在「日志中心」的服务端日志（`logs/{日期}/error-*.log`）与任务执行日志中，卡片上的追踪 ID 可用于检索。

## 更新记录

- 2026-11-18：新增可视化配置卡（服务端日志页「异常告警配置」折叠区）与专属接口 `GET/PUT /monitor/exception-alert/config`，新增保存权限 `monitor:exceptionAlert:config`；时段 start≥end 改为服务端拒绝保存。
- 2026-11-17：功能上线。设计说明见 wiki「服务端异常监控与告警」。
