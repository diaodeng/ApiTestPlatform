"""browser_refresh 凭证的浏览器自刷新执行服务。

凭证 auth_mode=browser_refresh 且开启 auto_refresh_enabled 时，
由「统一凭证刷新」定时任务到期扫描后进入本服务，选择在线 Agent
下发 refresh_credential 命令，由 Agent 以"有头 Chromium 纯请求"
形态（主）或完整页面会话（兜底）完成会话活动并回写续期后的
storageState。机制与实测依据见 wiki/features/credential-browser-keepalive-and-refresh.md。

关键实测结论（2026-10-22，生产凭证 7 验证）：
- 纯 httpx 请求（全套浏览器头）被网关识别，302 弹 SSO 且 token 被清，不可行；
- 有头 Chromium 网络栈（APIRequestContext）纯请求可过网关并滑动续期，闭环验证通过；
- 无头（HeadlessChrome UA）会即时作废会话，因此本链路 headless 强制 false。
"""

from datetime import datetime
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from config.env import AppConfig
from module_hrm.enums.enums import AgentResponseEnum
from module_qtr.service.agent_service import send_message
from modules.configuration_task.dao.task_dao import ConfigurationTaskRunDao
from modules.credential.dao.credential_dao import CredentialDao
from modules.credential.entity.do.credential_do import AuthCredentialBinding
from modules.credential.entity.vo.credential_vo import CredentialWritebackModel
from modules.credential.service.credential_lease_service import CredentialLeaseService
from modules.credential.service.credential_writeback_service import CredentialWritebackService
from modules.credential.util.credential_secret_util import decrypt_secret
from utils.log_util import logger

# Agent 端 refresh_credential 命令名（webui 命令族，与 run_case 同通道）。
REFRESH_COMMAND = "refresh_credential"
# 下发同步等待上限：纯请求模式 <30s、页面兜底模式 <3min，取上限覆盖。
REFRESH_SEND_TIMEOUT_SECONDS = 240


class CredentialBrowserRefreshService:
    """浏览器凭证自刷新：选 Agent → 下发命令 → 等待回写 → 落刷新状态。"""

    @classmethod
    async def execute_refresh(cls, db: AsyncSession, credential_id: int, operator: str) -> dict[str, Any]:
        """执行一次浏览器刷新，返回与 CredentialRefreshService.refresh_credential 同构的结果 dict。

        实现过程：
        1. 读取凭证与认证配置，校验 browser_refresh 与探活目标可推导；
        2. 选择目标 Agent（最近成功运行该凭证的 agent_code 优先，会话/网络出身亲和）；
        3. 凭证租约（复用 CredentialLeaseService，防多调度/多 Agent 重入）；
        4. 组装 seed（当前 storageState）与探活 URL 列表下发；
        5. 同步等待 Agent 响应；Agent 内部完成"会话活动 + 回写凭证"；
        6. 落 last_refresh_* 三列与审计日志。
        失败不清空旧密文：回写由 Agent 走 writeback 端点独立完成（含乐观锁），
        本服务只在响应成功/失败时更新刷新状态列。
        """
        credential = await CredentialDao.get_credential(db, credential_id)
        if not credential or not credential.enabled:
            return {"success": False, "message": "凭证不存在或未启用", "status": "not_found"}
        if credential.auth_mode != "browser_refresh":
            return {"success": False, "message": "非浏览器刷新凭证", "status": "invalid_mode"}
        if not credential.auto_refresh_enabled:
            return {"success": False, "message": "凭证未开启自动刷新", "status": "auto_refresh_off"}
        config = await CredentialDao.get_auth_config(db, credential_id)
        if not config:
            return {"success": False, "message": "凭证缺少认证配置", "status": "invalid_config"}

        binding = await cls._get_primary_binding(db, credential_id)
        if not binding:
            return {"success": False, "message": "凭证没有可用绑定，无法确定回写目标", "status": "no_binding"}

        lease_token = ""
        try:
            try:
                lease_token = await CredentialLeaseService.acquire(db, credential_id, "refresh", operator)
            except ValueError as exc:
                await CredentialDao.add_operation_log(
                    db,
                    {
                        "credential_id": credential_id,
                        "operation_type": "refresh",
                        "status": "conflict",
                        "revision": credential.revision,
                        "message": "凭证已有其他刷新任务持有租约",
                        "operator": operator,
                    },
                )
                await db.commit()
                return {"success": False, "message": str(exc), "status": "lease_conflict"}
            # 获取租约后重读版本，防止等待期间凭证被其他链路更新。
            credential = await CredentialDao.get_credential(db, credential_id)
            if not credential or not credential.enabled:
                return {"success": False, "message": "凭证不存在或未启用", "status": "not_found"}

            secret = decrypt_secret(credential.secret_cipher_text)
            seed_state = secret.get("storageState")
            if not isinstance(seed_state, dict) or not (seed_state.get("cookies") or seed_state.get("origins")):
                return {"success": False, "message": "凭证暂无浏览器状态，请先手动登录一次", "status": "empty_state"}

            probe_urls = cls._resolve_probe_urls(config, seed_state)
            if not probe_urls:
                return {
                    "success": False,
                    "message": "无法推导探活 URL：请配置探活地址、浏览器起始地址或先完成一次手动登录",
                    "status": "invalid_config",
                }

            agent_code = await cls._pick_agent_code(db, credential_id)
            if not agent_code:
                return {"success": False, "message": "没有可用的在线 Agent", "status": "no_agent"}

            message = {
                "requestType": "webui",
                "command": REFRESH_COMMAND,
                "bindingId": binding.binding_id,
                "expectedRevision": credential.revision,
                "seedStorageState": seed_state,
                "probeUrls": probe_urls,
                # 执行形态：auto=纯请求失败自动页面兜底；probe=仅纯请求；page=仅完整页面。
                "executionMode": getattr(config, "refresh_execution_mode", None) or "auto",
                "browserStartUrl": getattr(config, "browser_start_url", "") or "",
            }
            logger.info(
                f"下发浏览器凭证刷新命令: credential_id={credential_id}, binding_id={binding.binding_id}, "
                f"agent_code={agent_code}, mode={message['executionMode']}, probe_urls={probe_urls}"
            )
            response = await cls._dispatch_to_agent(agent_code, message)
            if response.status_code != AgentResponseEnum.SUCCESS.value:
                message_text = response.message or "Agent 未连接或命令执行失败"
                await cls._record_result(db, credential, agent_code, False, message_text, operator)
                return {"success": False, "message": message_text, "status": "agent_failed"}

            # Agent 响应 body 内含刷新结果与最终 storageState；这里解析并执行回写。
            body = cls._extract_response_payload(response)
            if not body.get("success"):
                fail_text = str(body.get("message") or "Agent 刷新命令执行失败")
                # busy = 凭证正被业务运行占用（保活让路），不算刷新失败。
                status = str(body.get("status") or "agent_failed")
                await cls._record_result(db, credential, agent_code, False, fail_text, operator)
                return {"success": False, "message": fail_text, "status": status}

            final_state = body.get("storageState")
            if not isinstance(final_state, dict) or not (final_state.get("cookies") or final_state.get("origins")):
                fail_text = "Agent 未返回有效浏览器状态，未回写"
                await cls._record_result(db, credential, agent_code, False, fail_text, operator)
                return {"success": False, "message": fail_text, "status": "invalid_state"}

            writeback = await CredentialWritebackService.writeback_storage_state(
                db,
                binding.binding_id,
                CredentialWritebackModel(
                    expected_revision=int(credential.revision),
                    storage_state=final_state,
                    local_cache_enabled=True,
                ),
                operator,
            )
            if not writeback.get("success"):
                # 回写失败（常见：版本冲突=另一链路已更新），按失败落状态，凭证保留较新版本。
                fail_text = str(writeback.get("message") or "浏览器状态回写失败")
                fail_status = str(writeback.get("status") or "writeback_failed")
                await cls._record_result(db, credential, agent_code, False, fail_text, operator)
                return {"success": False, "message": fail_text, "status": fail_status}

            # 回写成功推进 revision，重读一次保证状态列与最新版本一致。
            credential = await CredentialDao.get_credential(db, credential_id)
            await cls._record_result(db, credential, agent_code, True, "浏览器刷新成功", operator)
            return {"success": True, "message": "浏览器刷新成功", "status": "success"}
        except Exception as exc:  # noqa: BLE001 与 HTTP 刷新一致：失败保留旧快照，只落状态
            credential = await CredentialDao.get_credential(db, credential_id)
            if credential:
                await cls._record_result(db, credential, "", False, str(exc)[:500], operator)
            logger.warning(f"浏览器凭证刷新失败且保留旧快照，credential_id={credential_id}, error={exc}")
            return {"success": False, "message": str(exc), "status": "failed"}
        finally:
            if lease_token:
                await CredentialLeaseService.release(db, lease_token)
                await db.commit()

    @classmethod
    async def _dispatch_to_agent(cls, agent_code: str, message: dict[str, Any]):
        """下发刷新命令到 Agent，自动适配所在进程。

        实现过程：
        1. 优先进程内直发（web 进程：WS 注册表在本进程内存，零开销）；
        2. 直发报 WEBSOCKET_NOT_CONNECTED 时回落本机 HTTP 网关
           （127.0.0.1:{port}/qtr/agent/send/），由 web 进程代为转发。
        背景：定时任务由 Celery worker 进程执行（module_task/celery_tasks.py），
        而 Agent 的 WS 连接注册表（agents dict）是 web 进程内存数据，Celery
        进程里永远为空——不桥接则自动刷新恒报 not_connected。与工单 AI 分析
        （ticket_ai_analysis_service._build_agent_gateway_url）同一模式。
        """
        response = await send_message(agent_code, message, timeout_seconds=REFRESH_SEND_TIMEOUT_SECONDS)
        if response.status_code != AgentResponseEnum.WEBSOCKET_NOT_CONNECTED.value:
            return response
        gateway_url = f"http://127.0.0.1:{AppConfig.app_port}/qtr/agent/send/{agent_code}"
        payload = {"message": message, "timeoutSeconds": REFRESH_SEND_TIMEOUT_SECONDS}
        logger.info(f"进程内直发不可达，回落本机 HTTP 网关转发刷新命令 | agent_code={agent_code}, url={gateway_url}")
        try:
            async with httpx.AsyncClient(timeout=REFRESH_SEND_TIMEOUT_SECONDS + 30) as client:
                resp = await client.post(gateway_url, json=payload)
                resp.raise_for_status()
        except Exception as exc:
            logger.error(f"本机 HTTP 网关转发刷新命令失败 | agent_code={agent_code}, error={exc}")
            return response
        body = resp.json()
        # /send 端点直接返回 handle_response 的 HandleResponse 结构
        # （statusCode/response/message），与 send_message 返回同构，按字段映射还原。
        return SimpleNamespace(
            status_code=int(body.get("statusCode") or 0),
            response=body.get("response"),
            message=str(body.get("message") or ""),
        )

    @classmethod
    def _extract_response_payload(cls, response) -> dict[str, Any]:
        """从 send_message 响应中提取 refresh_credential 命令的业务结果。

        Agent 返回的 webui 响应可能是 AgentResponseWebUI 对象（result/data 承载
        业务字段）或已反序列化的 dict；两种形态统一拍平成一个 dict 供调用方判断。
        """
        payload = response.response
        if isinstance(payload, dict):
            result = payload.get("result")
            if isinstance(result, dict) and result:
                merged = {k: v for k, v in payload.items() if k not in {"result"}}
                merged.update(result)
                return merged
            return payload
        result = getattr(payload, "result", None)
        data = getattr(payload, "data", None)
        merged: dict[str, Any] = {
            "success": bool(getattr(payload, "success", False)),
            "status": str(getattr(payload, "status", "") or ""),
            "message": str(getattr(payload, "message", "") or ""),
        }
        body = result if isinstance(result, dict) and result else (data if isinstance(data, dict) else {})
        merged.update(body)
        return merged

    @classmethod
    async def _get_primary_binding(cls, db: AsyncSession, credential_id: int) -> AuthCredentialBinding | None:
        """取凭证的第一个启用绑定作为回写目标（回写按 binding 定向）。"""
        return await CredentialDao.get_first_enabled_binding_by_credential(db, credential_id)

    @classmethod
    def _resolve_probe_urls(cls, config, seed_state: dict[str, Any]) -> list[str]:
        """推导纯请求模式探活 URL，按用户显式配置 → 起始地址 → storageState.origins 逐级回退。

        推导顺序（wiki §4.0）：
        1. auth_config.refresh_probe_urls 用户显式配置（最高优先级）；
        2. auth_config.browser_start_url（浏览器起始地址主页）；
        3. storageState.origins 中排除 sso/login 类辅助域后的主页。
        """
        candidates: list[str] = []
        for raw in list(getattr(config, "refresh_probe_urls", None) or []):
            text = str(raw or "").strip()
            if text:
                candidates.append(text)
        if not candidates:
            start_url = str(getattr(config, "browser_start_url", "") or "").strip()
            if start_url:
                candidates.append(start_url)
        if not candidates:
            for origin_entry in seed_state.get("origins") or []:
                if not isinstance(origin_entry, dict):
                    continue
                origin = str(origin_entry.get("origin") or "").strip()
                if not origin:
                    continue
                host = (urlsplit(origin).hostname or "").lower()
                # 排除 SSO/登录辅助域：这些域不承载业务会话活动（实测 partner 主页有效）。
                if any(flag in host for flag in ("sso", "login", "passport")):
                    continue
                candidates.append(origin if origin.endswith("/") else origin + "/")
        if not candidates:
            # 末级兜底：按 cookie 域拼主页（wiki §4.0 第四级推导）。排除辅助 cookie
            # （acw_tc/aladdin_gray 等无业务含义），取出现最多的主域。
            domain_counts: dict[str, int] = {}
            for cookie in seed_state.get("cookies") or []:
                if not isinstance(cookie, dict):
                    continue
                domain = str(cookie.get("domain") or "").strip().lower().lstrip(".")
                if not domain or any(flag in domain for flag in ("sso", "login", "passport")):
                    continue
                domain_counts[domain] = domain_counts.get(domain, 0) + 1
            if domain_counts:
                primary_domain = max(domain_counts, key=domain_counts.get)
                candidates.append(f"https://{primary_domain}/")
        # 去重保序，最多取 3 个，避免刷新命令拖长。
        seen: set[str] = set()
        result: list[str] = []
        for url in candidates:
            key = url.lower().rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            result.append(url)
            if len(result) >= 3:
                break
        return result

    @classmethod
    async def _pick_agent_code(cls, db: AsyncSession, credential_id: int) -> str:
        """选择执行刷新的 Agent：最近成功运行该凭证的 agent_code 优先，回退在线 Agent。

        会话亲和依据：该 Agent 机器的网络出身（IP/WAF 指纹）与凭证会话一致，
        rta-os 网关按客户端出身判定（wiki §1.3），跨机出身未经实测。
        亲和查不到（该凭证从未跑过任务）时回退第一台在线 Agent
        （qtr_agent.status=2 在线、del_flag=1 存在），仍查不到返回空串由
        调用方记 no_agent 跳过。
        """
        binding = await cls._get_primary_binding(db, credential_id)
        if binding:
            try:
                agent_code = await ConfigurationTaskRunDao.get_last_success_agent_by_binding(
                    db, binding.binding_id
                )
                if agent_code:
                    return agent_code
            except Exception as exc:  # noqa: BLE001 查亲和记录失败不阻断，走在线兜底
                logger.debug(f"查询凭证亲和运行记录失败: {exc}")
        return await cls._pick_online_agent(db)

    @staticmethod
    async def _pick_online_agent(db: AsyncSession) -> str:
        """回退选择：第一台在线 Agent（status=2 在线，del_flag=1 存在）。"""
        from module_hrm.dao.agent_dao import AgentDao

        online_agents = await AgentDao.list_online_agents(db)
        return str(online_agents[0].agent_code) if online_agents else ""

    @classmethod
    async def _record_result(
        cls,
        db: AsyncSession,
        credential,
        agent_code: str,
        success: bool,
        message: str,
        operator: str,
    ) -> None:
        """落刷新状态三列与审计日志；回写已由 Agent 独立完成，此处只记状态。"""
        now = datetime.now()
        # 状态列更新不参与乐观锁竞争：不携带期望版本（expected_revision=None），
        # 避免与 Agent 刚完成的回写（revision 已 +1）冲突导致刷新状态丢失。
        await CredentialDao.update_credential(
            db,
            credential.credential_id,
            {
                "last_refresh_time": now,
                "last_refresh_status": "success" if success else "failed",
                "last_refresh_message": f"[{agent_code or 'no-agent'}] {message}"[:500],
                "update_by": operator,
                "update_time": now,
            },
        )
        await CredentialDao.add_operation_log(
            db,
            {
                "credential_id": credential.credential_id,
                "operation_type": "refresh",
                "status": "success" if success else "failed",
                "revision": credential.revision,
                "message": f"浏览器刷新: {message}"[:1000],
                "operator": operator,
            },
        )
        await db.commit()
