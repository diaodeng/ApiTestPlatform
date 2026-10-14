# 2026-10-14 抓包页中文乱码修复与 Body 编码选择器

## 变更主题

修复 mitmproxy 抓包页在部分电脑上请求/响应 Body 中文全部乱码的问题（根因为代理子进程与主进程管道编码跟随 Windows 系统 ANSI 代码页），并为 Body 详情新增编码推断与手动切换能力。

## 问题现象

同一客户端版本，部分同事电脑上抓包页的请求/响应 Body 中文显示为乱码，另一部分电脑正常。是否乱码与电脑「区域设置 → Beta: 使用 Unicode UTF-8」选项相关。

## 根因

- 代理 helper 子进程通过 stdout 按行输出 JSON（`ensure_ascii=False`，含中文原文），但未显式指定管道编码，写端编码跟随系统 ANSI 代码页（GBK 机器写 GBK 字节）；
- 主进程读端固定按 `encoding="utf-8"` 解码 → GBK 字节按 UTF-8 解码即整页乱码；
- 开启"Beta: UTF-8"（ACP=65001）的机器写端恰好也是 UTF-8，掩盖了该缺陷。

## 修复内容

1. **管道编码锁死 UTF-8**（`client_new/services/mitmproxy_service/helper_process.py`）：helper 子进程启动时对 stdin/stdout/stderr 显式 `reconfigure(encoding="utf-8")`，任何系统编码下行为一致。
2. **Body 编码链**（新增 `client_new/utils/mitm_body_encoding.py`）：
   - 解码优先级：Content-Type charset 声明 → BOM → HTML meta / XML 声明 / CSS @charset → json/html/xml/js/css 默认 utf-8 → gb2312/gbk 升级 gb18030 → latin-1 兜底（复用 mitmproxy 内置 `infer_content_encoding`）；
   - 推断解码失败或结果含替换符时，按 gb18030 → utf-8 顺序兜底，仍失败按 utf-8 replace 展示；
   - 不使用本机系统编码参与解码，跨机器显示一致。
3. **FlowItem 编码字段**（`models/mitmproxy_common.py`）：`request_body_encoding` / `response_body_encoding` 记录实际命中编码，随流量推送到前端。
4. **手动重解码链路**：`MockHandle` 维护存活 flow 表，新增 helper 命令 `decode_flow_body`（按请求序号的行协议请求-响应配对），主进程 `MitmApi.decode_flow_body` 同步等待结果（5 秒超时）。
5. **前端编码选择器**（`ui_web/static/js/pages/mitm.js`）：Body 卡片右上角编码下拉，自动模式下显示命中编码名，可选 UTF-8 / GB18030(GBK) / Big5 / Shift-JIS / EUC-KR / Latin-1 手动重解码；仅文本 Body 显示，二进制内容隐藏；选择按「流量+阶段」记忆。

## 用户文档

- `web/public/docs/client/mitm-proxy.md`：新增「Body 编码」小节与乱码 FAQ。

## 测试

- 新增 `client_new/tests/test_mitm_body_encoding.py`（11 例）：charset 命中、无 charset GBK 兜底、手动编码覆盖、非法编码回退、BOM 剥离（UTF-16/UTF-8-sig）、二进制判定、重解码链路、BOM 优先级，全部通过；
- 管道编码端到端验证：模拟 GBK 写端 + UTF-8 读端复现乱码，修复后中文完整往返；
- 既有套件回归：108 通过，3 个存量失败（agent_file_service / ticket_ai_result_retry）与本次改动文件无交集。
