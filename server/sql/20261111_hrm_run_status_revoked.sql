-- 2026-11-11 手动执行停止——报告"已终止"状态字典
-- 用途：手动执行停止功能（报告页停止按钮）将中止的报告状态记为 warnings=7，
--       前端 dict-tag 按 hrm_run_status 字典渲染，需补充"已终止"字典项。
--
-- 注意：
--   dict_code 沿用 apitest.sql 现有最大值（198）之后分配，指定 199 避免与现网自增冲突；
--   排序 sort 取 5（现有排序 0-3 之后）；
--   样式 warning 与"标记失败"一致（黄色），语义为"非失败的异常结束"。
--   若现网 dict_code=199 已被占用，请调整编号后执行。

INSERT INTO sys_dict_data (dict_code, dict_sort, dict_label, dict_value, dict_type, css_class, list_class, is_default, status, create_by, create_time, update_by, update_time, remark)
VALUES (199, 5, "已终止", "7", "hrm_run_status", "", "warning", "N", "0", "admin", sysdate(), "admin", null, "手动执行被停止（报告页停止按钮），与执行失败区分");

-- 执行后自检（应返回1行）：
-- SELECT * FROM sys_dict_data WHERE dict_type = 'hrm_run_status' AND dict_value = '7';
