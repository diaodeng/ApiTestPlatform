# 2026-10-23 工单群成员本地缓存与手动发消息 @ 人

## 变更主题

工单模块新增**群成员本地缓存**（定时拉取指定飞书群的成员到本地表）与**手动发消息 @ 人**（自由文本消息 + 输入 @ 拉起联系人搜索，发送到飞书群实现真实 @ 提醒）。

## 背景

工单手动发消息此前只能"按工单号重放群推送模板"，无法发自由内容，更无法 @ 指定的人；让用户手填邮箱不合理。群推送链路虽有 @ 能力（圈人规则），但 open_id 都要运行时调飞书接口换取。本次把群成员沉淀到本地缓存：搜索即查即返，且保证被 @ 的人一定在群里（@ 群外成员飞书不产生红点提醒）。

## 功能说明

- **群成员同步（配置卡片）**：「工单同步自动化 → 通知任务」新增「群成员同步」卡片——启用开关、同步群列表（手动指定多个 chat_id）、缓存状态展示（各群人数/最近同步时间）、立即刷新按钮。定时任务 `sync_feishu_group_members` 每次按群列表拉取成员（姓名+open_id）→ 逐个补邮箱（约 50ms 间隔）→ 计算拼音（全拼+首字母）→ 按邮箱软关联 sys_user（**不自动建账号**）→ 按群全量覆盖缓存表 `ticket_feishu_group_member`；单群失败不影响其他群。
- **手动发消息弹窗**：「操作 → 手动触发入口」新增「发消息到工单群（支持 @ 人）」——目标群多选（默认预填同步配置第一个群）、正文输入框输入 `@` 拉起联系人搜索（el-mention，300ms 防抖），支持**姓名/拼音全拼/拼音首字母/邮箱**四种模糊匹配；选中插入 `@姓名` 占位；发送时服务端把占位替换为飞书 at 标签后按 text 消息发到目标群。手动敲的假 @（没经搜索选择的）发送时被拦截提示。
- **评论 @ 人（web + App 同日全量）**：工单详情评论 Tab/评论弹层输入框同样支持 @ 搜索群成员（同一搜索接口）；非内部评论发布时，服务端把评论中的 `@姓名` 解析为群成员缓存 open_id 并替换为真实 at 标签，以**话题评论**（非群消息）回帖到该工单最近一次群推送锚点的话题下，无锚点则跳过不外发；手动敲的假 @ 未命中成员时保持原样不阻断；回复前缀按评论人邮箱反查群成员缓存升级为 @ 形式飞书名，兜底站内昵称。App 端评论弹层同日补齐同能力（自绘候选面板，300ms 防抖）。
- **拼音搜索**：新 util `utils/name_pinyin_util.py`（pypinyin），同步写入时计算落库，查询侧只做 LIKE 前缀匹配。

## 接口（供集成方参考）

- `GET /ticket/sync/group-members/search?keyword=&chatIds=&limit=`（`ticket:sync:config:list`）——本地成员模糊搜索；
- `GET /ticket/sync/group-members/status`（`ticket:sync:config:list`）——缓存状态；
- `POST /ticket/sync/group-members/refresh`（`ticket:sync:config:edit`）——手动同步（chatIds 可选，留空读配置）；
- `POST /ticket/sync/group-members/send-message`（`ticket:sync:config:edit`）——手动发消息（chatIds/content/mentions）。

## 涉及文件

- 服务端：`ticket_feishu_group_member_do.py`（新表实体）、`ticket_feishu_group_member_dao.py`（CRUD+四口径搜索）、`ticket_feishu_group_member_service.py`（同步/查询/发消息服务）、`name_pinyin_util.py`（拼音）、`ticket_sync_config_service.py`（`groupMemberSync` 配置段）、`ticket_sync_controller.py`（4 个新接口）、`ticket_vo.py`（3 个请求模型）、`scheduler_maintenance.py`（定时任务注册）、`config/get_db.py`（实体注册）
- 前端：`web/src/views/ticket/syncAutomation/index.vue`（配置卡片+发消息弹窗）、`hooks/useSyncConfig.js`（form 默认值/回显/保存）、`web/src/api/ticket/sync.js`（4 个 API）
- SQL：`server/sql/20261023_ticket_feishu_group_member.sql`（新表，`create_all` 也会自动建）
- 测试：`server/tests/test_ticket_feishu_group_member.py`（12 用例：拼音、DAO 覆盖/搜索四口径、VO 校验、at 占位替换）

## 设计决策（为什么单独存表而不是按邮箱建账号）

实测邮箱匹配 sys_user 仅 12/58：按邮箱自动建账号会产生大量"只能被 @ 不能登录"的僵尸账号，污染登录、权限与统计体系。独立群成员表 + `sys_user_id` 软关联（匹配上才填），既保住"查本系统的人"的能力，又不破坏账号语义。

## 部署注意

- 执行 `server/sql/20261023_ticket_feishu_group_member.sql`（或依赖启动 create_all 自动建表）；
- 部署后在「工单同步自动化 → 通知任务 → 群成员同步」配置群列表并点一次「立即刷新」，@ 搜索才有数据；
- 新增后端依赖 `pypinyin`（uv.lock 已同步）；
- 定时任务需在任务调度中登记 `sync_feishu_group_members`（建议每天一次）；
- 纯文本消息通过既有飞书应用发送，无需新增飞书权限；`/search/v1/user` 按姓名搜索接口未开通权限（报 99991663），本方案不依赖它。
