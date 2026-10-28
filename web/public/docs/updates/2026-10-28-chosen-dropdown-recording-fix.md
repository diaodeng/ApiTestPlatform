# 2026-10-28 Chosen 下拉点选录制漏步骤修复

## 问题

配置任务「价签初始化」（任务 2065697652804608）版本1 的第 4、12 步（`type_text` 输入 `${storeId}`）之后没有"选择下拉项"步骤；录制记录 2065696710212608 中同样没有。回放时下拉永远选不上。

## 根因（test 环境真机探针实锤）

rta-os 门户页（partner/testpartner）的 Chosen 多选下拉是定制版行为：点选下拉结果项（`li.active-result`）时，`mouseup` 处理器立即移除并重建结果项 DOM 且对事件 `preventDefault`，**浏览器根本不派发 `click` 事件**。真机探针实测：`mouseup` 冒泡末尾 target 已 `connected: false` 且 `defaultPrevented: true`，整个事件序列中不存在 click。录制器（`RECORDER_SCRIPT`）只监听 `click`/`change`，因此永远漏录点选步骤。

对照组：本地标准 Chosen 1.8.7 / 1.4.2 复现，click 正常派发、旧录制器能录到点选步骤——证实是站点定制行为差异。

## 修复

`client_new/services/web_test_service.py` 的 `RECORDER_SCRIPT`：

1. 新增 `mouseup` capture 阶段监听：目标命中 `li.active-result`（向上找 classList）时，在元素尚在 DOM 的瞬间保存待定点击（元素文本 + 完整定位器快照 `preferStableLocators`）；
2. 兜底补发：80ms 定时器检查待定记录仍在（click 未派发）时，补发一条「选择下拉项 <文本>」步骤（`rawEvent.trigger=chosen_result_pick`，事件类型 `mouseup`）；
3. 去重：click 派发时若目标文本与待定记录一致（比对文本而非 DOM 类，因 click 时结果项类名已被 Chosen 改掉），仅消费待定记录、继续走正常 click 记录——标准版只记一条；click 指向其他元素且超过 500ms 则丢弃过期待定记录。

## 测试

- `client_new/tests/test_recorder_type_text_distinction.py` 新增场景 6/7/8：定制版兜底补发 1 条、标准版去重只记 1 条（由 click 分支记录）、Alt+点击断言拾取不触发兜底；stub 环境 `window.setTimeout` 改为真实调度以覆盖定时器路径。原 1-5 场景回归通过。
- 本地 Playwright + 标准 Chosen 1.8.7 实浏览器回归：结果项点击仅 1 条（不双记录）。
- testpartner 真机终验（输入 S001 点选 S001-Centrepoint Basement）：捕获到「选择下拉项 S001-Centrepoint Basement」（trigger=chosen_result_pick），无双记录，页面实际选中状态正确。

## 其他排查结论

- 门店编号环境差异：testpartner 是 `S001`（S001-Centrepoint Basement），partner 是 `7565` 数字形态——`${storeId}` 变量需按环境配置。
- partner.rta-os.com 的 SSO 会话即使 Cookie（`__token_`）未过期也已被服务端作废（注入种子 Cookie 仍跳登录页）——"每次都要重新登录"根因在 SSO 服务端会话失效，与 Cookie 有效期无关；testpartner 凭证种子可免登录。
- testpartner 页面在无头/新浏览器实例中首次打开可能被 Chrome 本地网络访问权限弹窗拦截（页面加载挂起），脚本化访问需 `--disable-features=PrivateNetworkAccessRespect,LocalNetworkAccessBlock`，`goto` 用 `commit` 模式。

## 部署

需重打包并部署 Agent 客户端（`client_new`）；服务端与前端 dist 无改动。
