-- 2026-11-23 工单图片/附件识别结果缓存表（AI图片信息识别一期）
--
-- 使用说明：
-- 1. ticket_image_recognition_record：按飞书内容键缓存识别结果，同一附件同提示词
--    只识别一次（唯一键 content_type+content_key+prompt_hash），后续分析/重试读缓存
--    注入文本，不重复消耗视觉 token。
-- 2. content_type=image_key 为评论/消息图片（飞书 im 内容键）；
--    content_type=file_token 为多维表格附件（飞书 drive 文件键）。
-- 3. recognition_status：
--    success     识别成功，extracted_text 可注入；
--    failed      下载或调用失败（可重试错误，下次识别时重试）；
--    skipped     超出大小上限/数量上限/MIME 不在白名单（确定性跳过，不重试）；
--    unsupported 协议或模型不支持该类型（如 anthropic 网关无视觉路由），不重试。
-- 4. prompt_hash 与轻量AI缓存同口径（promptCode+promptContent+provider+model），
--    提示词或模型变更后自动产生新识别版本。
-- 5. extracted_json 为结构化字段（门店/机台/时间/单号等，可为空），便于人工抽检溯源。

CREATE TABLE IF NOT EXISTS ticket_image_recognition_record (
  id BIGINT NOT NULL COMMENT '记录ID（雪花）',
  ticket_id BIGINT NOT NULL COMMENT '首次识别时所属工单ID（同键被其他工单引用时直接复用不更新）',
  content_type VARCHAR(20) NOT NULL COMMENT '内容键类型: image_key/file_token',
  content_key VARCHAR(256) NOT NULL COMMENT '飞书内容键原文（image_key/fileToken）',
  content_hash VARCHAR(64) NOT NULL DEFAULT '' COMMENT '附件字节SHA256（同键异内容防御与审计）',
  source VARCHAR(32) NOT NULL DEFAULT '' COMMENT '来源: bitable_attachment/comment_message/comment_uploaded',
  file_name VARCHAR(256) NOT NULL DEFAULT '' COMMENT '原始文件名（仅展示）',
  file_size INT NULL COMMENT '附件字节数',
  mime_type VARCHAR(64) NOT NULL DEFAULT '' COMMENT 'MIME类型（image/png等）',
  recognition_status VARCHAR(20) NOT NULL DEFAULT 'success' COMMENT '识别状态: success/failed/skipped/unsupported',
  error_code VARCHAR(100) NULL COMMENT '失败错误码',
  error_message TEXT NULL COMMENT '失败信息（截断）',
  extracted_text LONGTEXT NULL COMMENT '识别文本（注入AI的最终形态，Markdown行式）',
  extracted_json JSON NULL COMMENT '结构化字段（storeNo/machineNo/timeText/orderNo/errorText/tableText/other）',
  provider_code VARCHAR(64) NOT NULL DEFAULT '' COMMENT '识别所用Provider编码',
  model_name VARCHAR(128) NOT NULL DEFAULT '' COMMENT '识别所用模型名',
  prompt_hash VARCHAR(64) NOT NULL DEFAULT '' COMMENT '提示词指纹（promptCode+promptContent+provider+model）',
  token_usage JSON NULL COMMENT 'token用量（prompt_tokens/completion_tokens/total_tokens）',
  duration_ms INT NOT NULL DEFAULT 0 COMMENT '识别耗时毫秒数',
  recognized_at DATETIME NULL COMMENT '识别完成时间',
  create_time DATETIME NOT NULL COMMENT '创建时间',
  update_time DATETIME NULL COMMENT '更新时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_image_recog_key (content_type, content_key, prompt_hash),
  KEY idx_image_recog_ticket (ticket_id),
  KEY idx_image_recog_status (recognition_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='工单附件识别结果缓存（AI图片信息识别一期）';
