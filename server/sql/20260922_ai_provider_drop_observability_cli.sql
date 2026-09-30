-- 下线 CLI 原生遥测（observability_cli_enabled）
-- CLI 自身 OTEL SDK 的批量导出会在可观测平台按 POST 拆成多行 trace 并重复计数
-- token（任务粒度上报已由 Agent 侧任务级 span 承担，见
-- client_new/services/ticket_ai_observability_service.py）。
-- 代码已移除该开关的全部读写（实体/VO/服务/环境注入），本脚本清理历史库残留列；
-- 未执行本脚本也不影响运行（列保留为死列，默认值 0，代码不再读写）。
-- MySQL DDL 会隐式提交，请在维护窗口执行。

ALTER TABLE sys_ai_provider
    DROP COLUMN observability_cli_enabled;
