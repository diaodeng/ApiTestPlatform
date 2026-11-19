# 2026-11-19 评论多文件粘贴只成功一个 + 纯文件评论飞书空消息修复

## 问题一：一次粘贴/选择多个文件，实际只上传成功一个

**现象**：工单详情页评论输入区，从资源管理器复制多个文件后 Ctrl+V 粘贴（或一次多选添加），只有一个文件上传成功，其余静默消失。

**根因**：`web/src/utils/request.js` 的防重复提交拦截器把 POST 请求体 `JSON.stringify` 后与上一条请求比对（1 秒窗口内相同即拒绝）。浏览器原生 `FormData` 被 `JSON.stringify` 序列化后恒为 `'{}'`，与文件内容无关——并发上传 N 个文件时，N 个 `POST /ticket/coments/file` 的 `url + data` 完全相同，第 2..N 个请求在拦截器层直接 `Promise.reject('数据正在处理，请勿重复提交')`，而评论编辑器的上传失败处理是静默移除芯片，最终表现为"只剩一个"。

**验证过程**：
1. 先做真实剪贴板实验排除浏览器层：PowerShell `SetFileDropList` 写入 3 个文件的 FileDropList，Chromium（应用内浏览器）真实 Ctrl+V，页面 `clipboardData.files` 收到全部 3 个文件 → 浏览器限制不成立；
2. 复查请求封装定位到防重复提交逻辑，FormData 序列化为 `'{}'` 是决定性证据。

**修复**：`request.js` 请求拦截器中，`config.data instanceof FormData` 时跳过防重复提交比对（multipart 上传的防重没有意义——文件名/内容不同即不同请求；真正防重的 JSON body 逻辑保持不变）。该修复同时覆盖评论文件上传、评论图片上传以及全站其他 multipart 上传接口的并发场景。

## 问题二：只发文件不发文案，飞书话题多出一条空消息

**现象**：评论只有文件附件、无正文文本和图片时，飞书话题先收到一条"操作人："（冒号后空）的正文回帖，之后才是文件消息。

**根因**：`ticket_message_sync_service.py` 的 `sync_local_comment_outbound` 无条件执行 `reply_content = f"{reply_prefix}：{feishu_content}"` 并发送正文回帖，即使正文为空也发。

**修复**：`feishu_content` 为空白且无图片时跳过正文回帖（记录 `filesOnly=True` 与日志），文件逐个发送逻辑不变；有正文或图片时行为完全不变。

## 变更文件

- `web/src/utils/request.js`：FormData 跳过防重复提交比对；
- `server/modules/ticket/service/collaboration/ticket_message_sync_service.py`：纯文件评论跳过空正文回帖；
- `web/public/docs/ticket_detail.md`：同步用户说明。

## 验证

- 真实剪贴板实验证明浏览器可投递多文件（根因不在浏览器）；
- 后端 mock 冒烟：纯文件评论不再调用正文回帖、文件消息正常发送；带正文评论仍发"张三：请查收"；
- `ruff check` 通过、前端 `build:prod` 构建通过。

## 部署提醒

- 前端改动需发布 `dist`；后端改动需重启服务端。无数据库迁移。
