# 2026-09-30 dev 环境完整验证：aiomysql×OceanBase 真实库闭环

## 变更内容

- 修复 `config/database.py` 异步引擎 connect_args 兼容缺陷：aiomysql.connect 只接受
  `connect_timeout`，不接受 pymysql 的 `read_timeout`/`write_timeout`（异步驱动以
  await 控制超时，无 socket 级参数）。原配置导致 dev 环境（OceanBase MySQL 8.4.0
  兼容模式）启动即抛 `TypeError: connect() got an unexpected keyword argument
  'read_timeout'`。修复后 connect_args 仅保留 `connect_timeout`，读写超时由
  SQLALCHEMY_WARN_20/语句超时机制兜底。

## 验证结论

在 dev 环境（OceanBase 192.168.100.12:59406/apitest）完成异步化改造的完整验证：

- **登录与读链**：admin 登录成功；工单列表（共 1432 条）、问题实例、版本管理、
  工单详情均正常返回。
- **写链落库**：评论、RCA、ACR 快照（V1/V2）、相似案例草稿+向量全部确认写入
  真实 OceanBase 库。
- **前端全链路**：vite 前端（80 端口）→ 异步后端（9099）→ OceanBase 贯通；
  工单列表/详情页（概览、相似工单、AI 分析、评论、历史五个区块）数据渲染正常，
  评论与历史区可见本次 dev 验证写入的真实数据。
- **never-awaited=0**：后端日志无协程未 await 告警。

至此异步化改造（阶段 0-6）连同真实 OceanBase 库验证全部闭环。

## 注意事项

- dev/sqlite 日志中的 bcrypt/passlib Traceback 为既存无害告警，与本次改造无关（已于 2026-09-30 通过移除 passlib 根治，见 2026-09-30-passlib-bcrypt-compat-fix.md）。
- 读写超时不再通过驱动 socket 参数控制；如遇慢查询依赖语句级超时机制。
