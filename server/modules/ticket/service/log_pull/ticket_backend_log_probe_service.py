"""工单后端应用日志探查服务端编排（下发给 Agent 执行）。

职责：
- 读取 sys_config `ticket.logPull.backendLog` 运行时配置（端点/应用清单/限额）；
- 按 credentialBindingId 从统一凭证解析完整 Cookie（仅内存组装运行时 JSON，不落盘、不日志）；
- 经 `agent_send_gateway.send_message_cross_process` 以 requestType=backend_log_query
  下发 locate/fetch/list-apps 到指定 Agent，同步等待结果；
- 结果透传给 controller（Web 查询入口）与 AI 分析编排（取证扩展）。

开源合规：本服务零公司内容，端点/应用/目录/tid 正则全部来自 sys_config 配置。
"""

from __future__ import annotations

import json
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from module_qtr.util.agent_send_gateway import AgentResponseEnum, send_message_cross_process
from modules.credential.service.credential_resolve_service import CredentialResolveService

# sys_config 配置键（与 client_new runtime.example.json 字段同构）
BACKEND_LOG_CONFIG_KEY = "ticket.logPull.backendLog"

# 下发给 Agent 的请求类型（client_new/server/agent_server.py RequestTypeEnum.backend_log_query）
BACKEND_LOG_REQUEST_TYPE = 11

# 支持的探查动作（与 Agent 端 BackendLogQueryService 白名单一致）
SUPPORTED_ACTIONS = ("locate", "fetch", "list-apps")

# 默认同步等待时长：fetch 可能包含大分片扫描（分钟级），locate/list-apps 秒级
_ACTION_TIMEOUT_SECONDS = {"locate": 90, "fetch": 180, "list-apps": 30}


class TicketBackendLogProbeService:
    """后端日志探查服务端编排。"""

    @classmethod
    async def get_runtime_config(cls, db: AsyncSession) -> dict[str, Any]:
        """读取并归一化运行时配置（不解析凭证）。"""
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        config_row = await TicketLogPullDao.get_config_row_async(db, BACKEND_LOG_CONFIG_KEY)
        raw = getattr(config_row, "config_value", None)
        try:
            config = json.loads(raw) if raw else {}
        except (TypeError, json.JSONDecodeError):
            config = {}
        if not isinstance(config, dict):
            config = {}
        return config

    # 保存配置时的必填校验规则：字段 -> 校验说明（错误信息直接展示给配置人）
    _REQUIRED_SAVE_CHECKS = (
        ("endpoints.enumBaseUrl", "实例枚举接口地址（endpoints.enumBaseUrl）"),
        ("endpoints.terminalWsBaseUrl", "终端 WebSocket 网关地址（endpoints.terminalWsBaseUrl）"),
    )

    @classmethod
    async def save_runtime_config(cls, db: AsyncSession, config: dict[str, Any], user_name: str) -> None:
        """校验并保存运行时配置（配置可视化页保存入口）。

        校验项：enabled 布尔、endpoints 必填、apps 数组且 appCode 唯一、
        credentialBindingId 保留原值（前端不回传凭证字段时不清空）。
        :raises ValueError: 校验失败原因（展示给配置人）
        """
        from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao

        if not isinstance(config, dict):
            raise ValueError("配置必须是 JSON 对象")
        # 保留原配置中的凭证绑定（GET 脱敏接口不下发该字段，保存时若缺省则沿用原值）
        if not config.get("credentialBindingId"):
            existing = await cls.get_runtime_config(db)
            if existing.get("credentialBindingId"):
                config["credentialBindingId"] = existing["credentialBindingId"]
        for field_path, desc in cls._REQUIRED_SAVE_CHECKS:
            node: Any = config
            for part in field_path.split("."):
                node = node.get(part) if isinstance(node, dict) else None
                if node is None:
                    break
            if not str(node or "").strip():
                raise ValueError(f"缺少必填配置：{desc}")
        apps = config.get("apps")
        if apps is not None:
            if not isinstance(apps, list):
                raise ValueError("apps 必须是数组")
            codes = [str(a.get("appCode") or "").strip() for a in apps if isinstance(a, dict)]
            empty = [i for i, c in enumerate(codes) if not c]
            if empty:
                raise ValueError(f"apps 第 {empty} 项缺少 appCode")
            duplicated = {c for c in codes if codes.count(c) > 1}
            if duplicated:
                raise ValueError(f"apps 中 appCode 重复: {sorted(duplicated)}")
        await TicketLogPullDao.save_config_row_async(
            db,
            config_key=BACKEND_LOG_CONFIG_KEY,
            config_name="工单后端日志探查配置",
            config_value=json.dumps(config, ensure_ascii=False, indent=2),
            user_name=user_name,
            remark="后端日志探查（AI 取证扩展）运行时配置：端点/应用清单/匹配策略/限额",
        )

    @classmethod
    async def build_agent_runtime(cls, db: AsyncSession, config: dict[str, Any]) -> dict[str, Any]:
        """组装下发给 Agent 的运行时配置：配置透传 + 凭证解析出的 Cookie 注入。

        Cookie 从统一凭证解析后仅存在于本次请求内存中，随任务结束丢弃；
        不写入日志、不落盘、不进审计明细（审计只记 credentialBindingId 引用）。
        """
        binding_id = str(config.get("credentialBindingId") or "").strip()
        if not binding_id:
            raise ValueError("后端日志探查未绑定凭证，请配置 ticket.logPull.backendLog.credentialBindingId")
        enum_base = ((config.get("endpoints") or {}).get("enumBaseUrl") or "").strip()
        headers = await CredentialResolveService.resolve_http_headers(db, binding_id, enum_base or None)
        cookie = headers.get("Cookie") or ""
        if not cookie:
            raise ValueError("凭证未解析出 Cookie（需 http_cookie 投影类型的凭证绑定）")
        runtime = {
            "endpoints": config.get("endpoints") or {},
            "credential": {"cookie": cookie},
            "enumParams": config.get("enumParams") or {},
            "logBase": config.get("logBase") or "/web/logs/app",
            "logGlobs": config.get("logGlobs") or "*.log",
            "tidGrepMode": config.get("tidGrepMode") or "auto",
            "tidTimestampWindowMs": config.get("tidTimestampWindowMs") or 5000,
            "apps": config.get("apps") or [],
            "moduleCandidates": config.get("moduleCandidates") or {},
            "caps": config.get("caps") or {},
        }
        return runtime

    @classmethod
    async def probe(cls, db: AsyncSession, agent_code: str, action: str,
                    tid: str | None = None, apps: list[str] | None = None,
                    use_all: bool = False, max_lines: int | None = None,
                    include_large: bool = False, keywords: list[str] | None = None) -> dict[str, Any]:
        """下发探查请求并等待 Agent 结果（同步语义的异步编排）。

        :param agent_code: 目标 Agent 编码（探查在网络可达的客户端上执行）
        :param action: locate / fetch / list-apps
        :param tid: 三段式 trace 标识（locate/fetch 时与 keywords 二选一）
        :param keywords: 关键字模式键（独立探查页任意内容检索；给出时优先于 tid）
        :return: Agent 端统一结果（success/action/probedApps/pods/...）
        """
        if action not in SUPPORTED_ACTIONS:
            raise ValueError(f"不支持的探查动作: {action}（可选 {SUPPORTED_ACTIONS}）")
        if action in ("locate", "fetch") and not (tid or "").strip() and not (keywords or []):
            raise ValueError(f"action={action} 需要 tid 或 keywords 参数")
        config = await cls.get_runtime_config(db)
        if not config.get("enabled", True):
            raise ValueError("后端日志探查功能未开启（ticket.logPull.backendLog.enabled）")
        runtime = await cls.build_agent_runtime(db, config)
        message = {
            "requestType": BACKEND_LOG_REQUEST_TYPE,
            "action": action,
            "runtime": runtime,
        }
        if tid:
            message["tid"] = tid.strip()
        if keywords:
            message["keywords"] = keywords
        if apps:
            message["apps"] = apps
        if use_all:
            message["all"] = True
        if max_lines:
            message["maxLines"] = max_lines
        if include_large:
            message["includeLarge"] = True
        timeout = _ACTION_TIMEOUT_SECONDS.get(action, 90)
        logger.info(
            f"下发后端日志探查 | agent_code={agent_code}, action={action}, "
            f"tid={tid or '-'}, keywords={keywords or '-'}, apps={apps or 'default'}, timeout={timeout}s"
        )
        response = await send_message_cross_process(agent_code, message, timeout_seconds=timeout)
        return cls._normalize_response(response, agent_code, action)

    @classmethod
    def _normalize_response(cls, response: Any, agent_code: str, action: str) -> dict[str, Any]:
        """归一化网关响应为统一结果 dict（不吞错，保留原始状态码便于排障）。"""
        status_code = getattr(response, "status_code", None)
        if status_code == AgentResponseEnum.SUCCESS.value:
            payload = getattr(response, "response", None)
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    payload = {"success": False, "message": f"Agent 响应非 JSON: {payload[:200]}"}
            if isinstance(payload, dict):
                return payload
            return {"success": False, "message": "Agent 响应为空或结构异常"}
        message = getattr(response, "message", None) or getattr(response, "response", None) or ""
        return {
            "success": False,
            "errorCode": f"AGENT_STATUS_{status_code}",
            "message": f"Agent 探查失败（status={status_code}）: {message}",
        }
