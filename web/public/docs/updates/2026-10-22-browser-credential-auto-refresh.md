# 2026-10-22 浏览器凭证自刷新（browser_refresh）上线

## 变更主题

凭证管理新增「浏览器刷新」自动续期能力：`auth_mode=browser_refresh` 的凭证现在可以开启自动刷新，由统一凭证刷新定时任务调度 Agent 以**有头浏览器纯请求**模式（或完整页面兜底）完成会话续期并回写，无需再人工维护保活任务。

## 背景

生产凭证「生产来客-HNB」（rta-os 门户）的登录态为 15 分钟滑动窗口，且实测确认：纯 HTTP 请求无法续期（网关按客户端出身判定）、无头浏览器会即时作废会话、有头浏览器纯请求可稳定续期。详细实测与设计见 `wiki/features/credential-browser-keepalive-and-refresh.md`。

## 功能说明

- 凭证编辑页选择「浏览器刷新」方式后可开启「自动维护登录状态」并设置间隔；
- 新增「浏览器刷新方式」下拉：自动（纯请求优先页面兜底）/ 仅纯请求 / 仅完整页面；
- 新增「探活 URL 列表」：留空时按「浏览器起始地址 → 登录态来源 → Cookie 主域」自动推导；
- 调度侧两道跳过检查：凭证忙（业务运行中）/ 新鲜度（刚被业务回写续期过），避免重复刷新；
- Agent 端强制有头（无头实测会被网关作废会话），刷新结果回写走既有凭证回写链路（乐观锁保护）。

## 涉及文件

- 服务端：`modules/credential/service/credential_browser_refresh_service.py`（新增）、`credential_refresh_service.py`、`credential_writeback_service.py`、`credential_dao.py`、`credential_vo.py`、`credential_do.py`、`modules/configuration_task/dao/task_dao.py`、`config/get_db.py`（启动自动补列 `auth_credential_auth_config.refresh_execution_mode/refresh_probe_urls`）
- 客户端：`client_new/services/web_test_service.py`（新增 `refresh_credential` 命令，同凭证互斥锁）
- 前端：`web/src/views/system/credential/components/CredentialDialog.vue`
- 测试：`server/tests/test_credential_browser_refresh_service.py`（16 用例）

## 部署注意

- **须重建前端 dist 并重新打包部署 Agent 客户端**（旧 Agent 不认识 `refresh_credential` 命令，会返回 unsupported）；
- 服务端启动时自动补列，无需手工跑 SQL；
- 存量 browser_refresh 凭证（如凭证 7「生产来客-HNB」）需在编辑页手动开启「自动维护登录状态」并设置间隔（建议 300~600 秒）。

## 同日修复记录

1. **手动执行报 no_agent（两次提交 57c1b298 / 3d454324 后追加）**：会话亲和反查的 LIKE 模式写死带空格 JSON 形态，与项目实际紧凑序列化（无空格）不匹配，prod 恒 0 命中；且亲和查不到时缺在线回退。修复=双形态兼容 + `AgentDao.list_online_agents` 在线回退。
2. **自动刷新恒报 "Agent not connected"（本日 21:46/21:56 两轮复现）**：「统一凭证刷新」定时任务由 **Celery worker 进程**执行，而 Agent 的 WebSocket 连接注册表是 **web 进程内存数据**——Celery 进程里永远为空，无论 Agent 在不在线都报 not connected（qtr_agent 表显示在线是 web 进程写的心跳，两进程互不相干）。修复=`_dispatch_to_agent` 进程适配：先进程内直发（web 进程手动触发零开销），报 5008 时回落本机 HTTP 网关 `127.0.0.1:{app_port}/qtr/agent/send/`，由 web 进程代为转发（与工单 AI 分析同一模式）。
