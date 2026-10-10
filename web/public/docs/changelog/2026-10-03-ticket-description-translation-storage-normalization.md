# 2026-10-03 工单描述翻译存储口径收敛（description 只存原文）

## 变更主题

工单描述字段 `description` 收敛为只存原始内容，AI 译文独立存放在 `extra_data.ai_translation`，不再把"原文 + 【AI翻译】 + 译文"拼接写入描述字段。双语索引文本改由相似工单向量化链路在构建索引文本时自建，不落库。

## 背景与原因

- 旧口径：翻译成功后把"原文 + 【AI翻译】 + 译文"拼接写进 `description`，同时 `extra_data` 里另存独立原文/译文/源哈希。三个翻译写入方（同步延后翻译、手动新增/编辑自动翻译、详情页手动翻译）行为一致，但外部工单同步回写把 `description` 当作"多维表格原文镜像"直接覆盖，导致：
  1. 拼接双语被回写覆盖，双语展示被破坏；
  2. 向量化直读 `description` 裸值，拼接版（492 字符）与纯原文版（278 字符）之间口径漂移，内容哈希变化触发向量假性过期并重调 Embedding。
- 事实案例：INC00002071800 于 2026-10-02 20:21 生成 492 字符向量（hash 6d2f17724969），20:25 回写覆盖后向量过期，20:26 重算 393 字符向量才自愈。

## 变更内容

1. 翻译服务（`ticket_light_ai_service.py` 同步/异步两处）返回纯译文，不再返回拼接文本；
2. 三个翻译写入方（`ticket_sync_post_process_service.py`、`ticket_service.py` 手动新增/编辑/手动翻译按钮）不再写 `description`，译文仅写 `extra_data.ai_translation`，并补写 `ai_translation_source_hash`（后处理查重唯一依据）；
3. 相似工单向量化 `build_ticket_text` 在 description 段自建"原文 + \n\n + 【AI翻译】 + \n\n + 译文"（仅索引用，与旧拼接格式字节级一致，已用生产数据验证 hash 一致：607 字符、6d2f17724969）；
4. 混合相似度关键词评分补拼译文，保证中文关键词能命中外文工单；
5. **读方兼容全部移除**（不再为旧数据做兼容）：`_resolve_ticket_original_description` 直读 description；详情组装（同步/异步两处）、编辑原文来源、AI 分析上下文、知识提炼上下文、AI 测试上下文、手动创建后处理的 origin_description 读点全部改为直读 description；`has_successful_ai_translation` 查重简化为仅依赖 `ai_translation_source_hash`（无哈希的存量译文按未翻译处理，重翻一次自动补齐）；主入库与延后两条同步链路停写 origin_description；`_extract_ticket_origin_description` 已删除；
6. 存量迁移（已于 2026-10-03 执行）：164 条拼接描述还原为纯原文（备份：`server/scripts/backup_description_concat_20261003.json`）；2232 条工单的 `extra_data.origin_description` / `original_description` 冗余键已 JSON_REMOVE 清理（残留 1 条为已删除工单，无影响）。

## 影响与注意事项

- 复制描述、通知预览等读 `description` 的位置拿到的是纯原文（不再含译文段）；
- 相似工单向量：迁移后哈希与既有向量一致，无需重算；回写覆盖不再改变哈希，向量假性过期消失；
- 详情页展示不受影响（前端一直按 originalDescription / aiTranslation 两个字段渲染）；
- 极少数"有译文但缺 source_hash"的历史译文（理论不存在，翻译成功路径历史上都写哈希）会在下次同步翻译时重翻一次并自动补齐哈希，属一次性自愈；
- 编辑表单回填链已简化为直读 description。
