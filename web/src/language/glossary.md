# 翻译术语表（Glossary）

> 用途：全站中英文翻译的统一口径。AI 批量翻译与人工新增 UI 文案时必须参照本表，
> 同一个中文词在全站只能有一个英文译法，避免同类概念多处译名漂移。
> 维护约定：新增歧义术语时先在此登记再使用；本文件进 git，禁止写入任何业务敏感信息。

## 一、平台核心概念

| 中文 | 英文 | 说明 |
|---|---|---|
| 工单 | Ticket | 平台核心实体，不用 Work Order |
| 问题实例 | Issue | 工单关联的问题记录，不用 Problem Instance |
| 一线人员 | L1 Agent | 首席处理人，First Line 也可，全站统一用 L1 Agent |
| 二线 | L2 | 二线处理人 |
| 报告人 | Reporter | 工单报障人 |
| 处理人 | Assignee | 当前承接人 |
| 模块 | Module | 业务模块归属 |
| 项目 | Project | |
| 留痕 | Trace Record | 操作留痕记录 |
| 快照 | Snapshot | 同步时的字段快照 |
| 指纹 | Fingerprint | 同步去重指纹 |

## 二、同步与拉取

| 中文 | 英文 | 说明 |
|---|---|---|
| 拉取 | Pull | 从外部系统取数 |
| 同步 | Sync | 双向/桥接同步 |
| 回写 | Write-back | 写回外部系统（SN/多维表格） |
| 催办 | Urge / Reminder | 催办通知，动词用 Urge，名词条目用 Reminder |
| 推送 | Push | 向飞书群等推送 |
| 多维表格 | Bitable | 飞书多维表格，保留产品名 |
| 凭证 | Credential | 账号凭证 |
| 字段映射 | Field Mapping | |
| 归属规则 | Attribution Rule | 工单归属（门店/商家）规则 |
| 场景 | Scene | 同步场景（scene） |

## 三、ServiceNow 相关

| 中文 | 英文 | 说明 |
|---|---|---|
| 状态映射 | Status Mapping | |
| 接单 | Acknowledge (Ack) | SN 接单回写，代码里 ackWrite |
| 认领 | Claim | 抢先认领 |
| 转出 | Transfer Out | 工单转出本平台范围 |
| 关单 | Close Ticket | |
| 重开 | Reopen | |

## 四、AI 诊断

| 中文 | 英文 | 说明 |
|---|---|---|
| 诊断配置 | Diagnosis Config | |
| 候选仓 | Candidate Repository | 候选代码仓库 |
| 仓库映射 | Repo Mapping | |
| 调用链 | Call Chain | AI 执行审计链路 |
| 逐轮明细 | Turn Detail | LLM 逐轮 |
| 令牌/预算 | Token / Budget | |
| 图片识别 | Image Recognition | |
| 案例库 | Case Base | 相似案例检索 |
| 知识库 | Knowledge Base | |

## 五、测试域（HRM）

| 中文 | 英文 | 说明 |
|---|---|---|
| 用例 | Test Case | |
| 测试步骤 | Test Step | |
| 断言 | Assertion | |
| 抽取 | Extraction | 响应抽取 |
| 变量 | Variable | |
| 参数化 | Parameterization | |
| 回调 | Hook | setup/teardown hooks |
| 思考时间 | Think Time | 性能测试 |
| 执行条件 | Run Condition | |
| 录制 | Recording | Web/桌面录制 |
| 定位器 | Locator | 元素定位 |

## 六、通用动作与状态

| 中文 | 英文 | 说明 |
|---|---|---|
| 新增 | Add | 表格工具栏，不用 Create/New |
| 修改 | Edit | 不用 Modify |
| 删除 | Delete | |
| 搜索 | Search | |
| 重置 | Reset | |
| 保存 | Save | |
| 导出 | Export | |
| 导入 | Import | |
| 执行 | Run | 任务/用例执行 |
| 启用/停用 | Enable / Disable | |
| 确定/取消 | OK / Cancel | 弹窗按钮 |
| 操作成功 | Operation successful | |
| 提示 | Notice | MessageBox 标题 |
| 详情 | Detail | |
| 备注 | Remark | |
| 描述 | Description | |

## 七、易错词辨析

| 易混场景 | 口径 |
|---|---|
| 配置 config vs 设置 setting | 页面级用 Config（如 Diagnosis Config）；布局/偏好用 Settings |
| 日志 log vs 记录 record | 运行日志用 Log；业务流水用 Record（如 Pull Records） |
| 任务 job vs 任务 task | 定时调度用 Job；一次执行/事项用 Task |
| 标签 label vs 标记 tag | 表单标签用 Label；字典标签用 Tag |
| 环境 environment | 全称 Environment，界面窄处缩写 Env |
| 凭证 credential vs 密钥 key | 账号密码套件用 Credential；单个 API Key 用 Key |
