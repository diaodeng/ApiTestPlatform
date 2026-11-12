# 2026-11-12 App 响应体 [object Object] 修复 + 失败明细直达执行结果

## 变更主题

1. **修复**：App 执行结果页的「响应体」在部分数据下显示为 `[object Object]`——根因是后端 `ResponseData.body` 类型为 `Union[str, bytes, List, Dict]`（case_vo_detail_for_handle.py:63），JSON 响应经项目 hook（如自定义 after_test_step）或断言链路后 body 可能以 **dict/list 对象形态**落库；Web 端 `beautifulJson` 对对象直接 stringify 所以显示正常，App 端 `normalizeStepResponse` 原样返回对象被模板插值成 `[object Object]`。已在 `run-data.js` 新增 `normalizeBodyText`：对象/数组统一 `JSON.stringify(value, null, 2)` 格式化后展示（与 Web 端口径一致），`text` 字段同口径兜底。
2. **新增**：App「失败原因统计 → 失败明细」弹层的每张错误记录卡片底部增加「**查看执行结果 ›**」入口——直接跳转 `pages/case/run-detail`（该记录自带 `detailId`），看完完整步骤详情（并可在结果页调试）后返回继续浏览失败明细，形成"看到失败数据 → 看详细信息 → 调试"的闭环。

## 技术说明

- 修复点：`app/src/utils/run-data.js` 的 `normalizeStepResponse`——`body`/`text` 取值后统一过 `normalizeBodyText`（对象→格式化 JSON 文本，其余→String）。不影响压缩串解压链路（解压在函数入口已完成）。
- 新增点：`app/src/components/home/panel-case.vue`——错误卡片加 `es-record-actions` 区块与 `goErrorRecordDetail(record)`（缺 `detailId` 时 toast 提示，与 Web 端 run-error-report 防御一致）。
- "以前能正常显示"的原因：正常执行链路 body 保持空串（`__before_request` 只写 text/content），只有走 hook 修改 body 的用例才落对象形态；近期执行/调试的用例命中该场景后暴露。

## 部署

App 重新打包；后端/Web 零改动。

## 注意事项

- 对象形态的 body 展示为格式化 JSON（两空格缩进），结果页的"格式化/换行"开关对其照常生效。
- 失败明细卡片跳转后返回，弹层保持原筛选与分页位置。
