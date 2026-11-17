-- 后端日志探查拉取记录表新增深度探查与实例 IP 圈定字段（2026-11-16）
--
-- 背景：
-- 1. deep_scan：深度探查模式（历史 tid 场景）——文件不限大小、目录不限活性窗口，
--    全量 *.log* 参与 grep；常规圈定只扫 <200M 小文件 + 60 分钟活跃目录，
--    历史 tid（如 3 天前的日志躺在已不活跃的大文件里）常规模式永远探不到。
-- 2. pod_ips：实例 IP 白名单（逗号分隔）——探测结果行发起拉取时按命中实例收窄范围，
--    避免全实例重扫一遍（此前只传文件名，丢失实例范围导致分钟级全量扫描与超时）。
--
-- 服务端启动时 _ensure_backend_log_probe_record_deep_scan_columns() 会自动补齐
-- （幂等），本脚本仅用于手动初始化的环境（幂等，可重复执行）。

ALTER TABLE `ticket_backend_log_probe_record`
    ADD COLUMN IF NOT EXISTS `deep_scan` TINYINT(1) NOT NULL DEFAULT 0
        COMMENT '是否深度探查（文件不限大小/目录不限活性）';

ALTER TABLE `ticket_backend_log_probe_record`
    ADD COLUMN IF NOT EXISTS `pod_ips` VARCHAR(1024) NULL
        COMMENT '实例IP白名单（逗号分隔；空=不过滤）';
