# 2026-10-23 浏览器刷新探活有效性校验可配置化

## 变更主题

浏览器刷新（browser_refresh）纯请求探活新增**探活有效性断言**（可多条）：探活响应摘要回传服务端按断言二次校验，解决"探活 200 假阳性"导致的刷新成功但会话实际未续期问题。校验规则**可配置**、与 HTTP 刷新成功断言同构，不写死任何网站特征。

## 背景

- 纯请求探活此前只看 HTTP 200：SPA 主页只返回静态壳也返回 200，会话已过期时探活照样"成功"，凭证悄悄失效（rta-os 实测 2026-10-23）；
- 各网站会话特征不同（token Cookie 名、响应 code 字段各异），服务端不能写死判定，需要像 HTTP 刷新成功断言一样按凭证配置。

## 功能说明

- 凭证认证配置新增 `refreshProbeAssertions`（探活有效性断言数组），编辑弹窗「浏览器刷新」区在探活 URL 列表下方编辑；
- 来源语法：`status` / `cookie:名称` / `json:字段路径` / `header:名称`；操作符与 HTTP 刷新成功断言相同（等于/不等于/存在/非空/包含/属于），可填失败提示；
- 判定语义：**任意一个探活 URL 通过全部断言即有效**；全部 URL 断言失败时——「自动」方式转页面兜底重下发一次（仍失败记刷新失败），「仅纯请求」方式直接记刷新失败（session_invalid，原因带断言明细）；「仅完整页面」方式不做探活断言；
- 断言全部由**服务端执行**（客户端只回传探活响应摘要：status / Set-Cookie 键值对 / 响应头 / JSON body），避免断言语义双端各一份漂移；下发 message 不携带断言规则；
- 旧版 Agent 不回传探活摘要：服务端告警跳过断言、按旧行为（仅看 200）判定，兼容未升级 Agent；断言留空保持旧行为。

## 涉及文件

- `server/modules/credential/entity/do/credential_do.py`：auth_config 加 `refresh_probe_assertions` JSON 列
- `server/config/get_db.py`：mysql/sqlite 自动补列（服务端启动自动执行，无手工 SQL）
- `server/modules/credential/entity/vo/credential_vo.py`：`refreshProbeAssertions` 字段 + NULL 归一 validator
- `server/modules/credential/util/credential_http_util.py`：新增 `evaluate_probe_assertions`（探活摘要断言评估）
- `server/modules/credential/service/credential_browser_refresh_service.py`：回传后执行断言；auto 失败转页面兜底重下发
- `client_new/services/web_test_service.py`：探活循环采集完整响应摘要进 probeDetail 回传（⚠️ 需重打包 Agent）
- `web/src/views/system/credential/components/CredentialDialog.vue`：探活断言编辑块
- `server/tests/test_credential_probe_assertions.py`：9 用例（cookie/status/json 来源、多 URL 任一通过、异常条目、摘要缺失、模型形态）

## 部署注意

- 服务端启动自动补列 `refresh_probe_assertions`，无手工 SQL；
- 客户端探活摘要回传需**重打包 Agent** 并部署；不升级 Agent 时配置断言只产生告警日志、按旧行为判定，不阻塞刷新；
- 前端改动需重建 dist。

## rta-os 推荐配置

来源 `cookie:__token_`、操作符「存在」：任意业务接口响应都重新颁发 `__token_`，静态壳主页不会，一条断言即可精确区分真假探活。
