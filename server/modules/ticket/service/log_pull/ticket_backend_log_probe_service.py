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
SUPPORTED_ACTIONS = ("locate", "fetch", "list-apps", "list-files")

# 默认同步等待时长：fetch 可能包含大分片扫描（分钟级），locate/list-apps 秒级；
# deepScan/显式圈定大文件时逐 Pod 扫描可达 10 分钟级，等待上限放宽到 900s
_ACTION_TIMEOUT_SECONDS = {"locate": 90, "fetch": 180, "list-apps": 30, "list-files": 60}
_FETCH_INCLUDE_LARGE_TIMEOUT_SECONDS = 900


class TicketBackendLogProbeService:
    """后端日志探查服务端编排。"""

    # Agent 端 DEFAULT_CAPS 的服务端镜像（client_new/services/backend_log_probe/probe_service.py）：
    # 仅供 GET /backend-log/config 回显给执行参数弹窗展示默认值；真实生效值仍以
    # sys_config caps 覆盖后的运行时下发给 Agent（两侧键一致，改 Agent 默认须同步这里）。
    _DEFAULT_CAPS_ECHO = {
        "concurrency": 3,             # Pod 级并行上限（终端 WebSocket 并发连接数）
        "podTimeoutSec": 30,          # 单 Pod 命令硬超时（秒）
        "locateTimeoutSec": 40,       # locate/fetch 远程 grep 的 timeout 前缀秒数
        "fetchLinesPerPod": 200,      # fetch 每应用最大拉取行数
        # 单应用最多探测的实例数（2026-11-19 12→50：部分应用实例数确实很多）
        "maxProbePodsPerApp": 50,
        "activeDirMinutes": 60,       # 活跃目录判定窗口（分钟）
        "fetchMaxBytes": 10 * 1024 * 1024,  # 页面拉取链路单任务产物上限（字节）
        "artifactRetentionHours": 24, # 产物在 Agent 受控目录的存活时长（小时）
        "contextLines": 0,            # fetch 命中行前后上下文行数
        # gz 归档扫描模式（2026-11-19）：auto=深度探查/圈定/日期场景附带 zgrep 扫 gz 归档
        "zgrepMode": "auto",
        "zgrepTimeoutSec": 120,       # gz 归档 zgrep 独立超时（秒）
    }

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

    # 探查凭证绑定的业务类型（与 auth_credential_binding.business_type 一致）
    PROBE_BINDING_BUSINESS_TYPE = "ticket_backend_log_probe"

    @classmethod
    async def get_binding_display_name(cls, db: AsyncSession, binding_id: str) -> str:
        """按绑定 ID 返回展示名（绑定名 + 凭证名），供 GET 配置回显；查不到返回空串。

        绑定被删除时返回空串——前端据此提示"绑定已失效，请重新选择"，
        而不是让用户对着一个悬空 ID 困惑。
        """
        if not binding_id:
            return ""
        from modules.credential.dao.credential_dao import CredentialDao

        binding = await CredentialDao.get_binding(db, binding_id)
        if not binding:
            return ""
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if credential:
            return f"{binding.binding_name}（凭证：{credential.credential_name}）"
        return str(binding.binding_name)

    @classmethod
    async def validate_binding_for_probe(cls, db: AsyncSession, binding_id: str) -> None:
        """校验凭证绑定可用于探查（存在、启用、HTTP 投影），保存配置与探查前共用。

        :raises ValueError: 不满足时的明确原因（含修复指引）
        """
        if not str(binding_id or "").strip():
            raise ValueError("未配置凭证绑定（credentialBindingId），请在配置中选择探查专用凭证绑定")
        from modules.credential.dao.credential_dao import CredentialDao

        binding = await CredentialDao.get_binding(db, binding_id)
        if not binding:
            raise ValueError(
                f"凭证绑定 {binding_id} 不存在或已删除（可能绑定被清理后未重新选择），"
                "请在凭证管理中为探查新建绑定后，在配置页重新选择"
            )
        if not binding.enabled:
            raise ValueError(f"凭证绑定 {binding.binding_name} 已停用，请启用后再探查")
        if binding.projection_type not in {"http_header", "http_cookie"}:
            raise ValueError(
                f"凭证绑定 {binding.binding_name} 投影类型为 {binding.projection_type}，"
                "探查需要 HTTP 投影（http_cookie/http_header）才能解析出 Cookie"
            )
        credential = await CredentialDao.get_credential(db, binding.credential_id)
        if not credential or not credential.enabled:
            raise ValueError(f"凭证绑定 {binding.binding_name} 关联的凭证不存在或已停用")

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
        # 保留原配置中的凭证绑定（GET 脱敏接口不下发该字段时沿用原值）；
        # 显式传值时校验绑定可用（存在/启用/HTTP 投影），防保存时静默落一个悬空 ID
        if config.get("credentialBindingId"):
            await cls.validate_binding_for_probe(db, str(config["credentialBindingId"]))
        else:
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
        # 统一限额与产物 TTL（2026-11-11）：配置顶层字段换算后并入 caps 下发 Agent。
        # fetchMaxBytes=页面拉取链路单任务产物上限（1M~100M，默认 10M）；
        # artifactRetentionHours=产物在 Agent 受控目录的存活时长（1~720h，默认 24）。
        caps = dict(runtime["caps"])
        fetch_max_bytes = config.get("fetchMaxBytes")
        if fetch_max_bytes:
            try:
                caps["fetchMaxBytes"] = max(1024 * 1024, min(int(fetch_max_bytes), 100 * 1024 * 1024))
            except (TypeError, ValueError):
                pass
        retention_hours = config.get("artifactRetentionHours")
        if retention_hours:
            try:
                caps["artifactRetentionHours"] = max(1, min(int(retention_hours), 720))
            except (TypeError, ValueError):
                pass
        runtime["caps"] = caps
        return runtime

    @classmethod
    async def probe(cls, db: AsyncSession, agent_code: str, action: str,
                    tid: str | None = None, apps: list[str] | None = None,
                    use_all: bool = False, max_lines: int | None = None,
                    keywords: list[str] | None = None,
                    files: list[str] | None = None,
                    register_content: bool = False,
                    context_lines: int | None = None,
                    ticket_id: int | None = None,
                    caps_override: dict | None = None,
                    deep_scan: bool = False,
                    pod_ips: list[str] | None = None,
                    date_filter: str | None = None,
                    create_by: str | None = None,
                    stop_token: str | None = None) -> dict[str, Any]:
        """下发探查请求并等待 Agent 结果（同步语义的异步编排）。

        :param agent_code: 目标 Agent 编码（探查在网络可达的客户端上执行）
        :param action: locate / fetch / list-apps / list-files
        :param tid: 三段式 trace 标识（locate/fetch 时与 keywords 二选一）
        :param keywords: 关键字模式键（独立探查页任意内容检索；给出时优先于 tid）
        :param files: 圈定的文件名列表（裸文件名；locate/fetch 有效，list-files 忽略）
        :param register_content: fetch 是否登记产物资源（页面查看链路）
        :param context_lines: fetch 命中行前后上下文行数（None=Agent 端用 caps 默认）
        :param ticket_id: 工单 ID（工单 tab 发起时传，落拉取记录用）
        :param caps_override: 请求级 caps 覆盖（执行参数弹窗；合并进 runtime.caps 下发）
        :param deep_scan: 深度探查（历史 tid）：文件不限大小/目录不限活性，分钟级耗时
        :param pod_ips: 实例 IP 白名单：从探测结果行发起拉取时收窄实例范围
        :param date_filter: 日期过滤（YYYY-MM-DD）：只扫文件名含该日期的文件
        :param create_by: 操作人（落拉取记录用）
        :param stop_token: 用户手动停止令牌（前端生成的 UUID）：随 locate/fetch 下发，
            Agent 端据此登记可中断任务；执行中用 stop_probe 按同一令牌真实中断
        :return: Agent 端统一结果（success/action/probedApps/pods/...）
        """
        if action not in SUPPORTED_ACTIONS:
            raise ValueError(f"不支持的探查动作: {action}（可选 {SUPPORTED_ACTIONS}）")
        if action in ("locate", "fetch") and not (tid or "").strip() and not (keywords or []):
            raise ValueError(f"action={action} 需要 tid 或 keywords 参数")
        config = await cls.get_runtime_config(db)
        if not config.get("enabled", True):
            raise ValueError("后端日志探查功能未开启（ticket.logPull.backendLog.enabled）")
        # 探查前校验凭证绑定仍可用（绑定可能被删除/停用，报错要能直接指向修复动作）
        await cls.validate_binding_for_probe(db, str(config.get("credentialBindingId") or ""))
        runtime = await cls.build_agent_runtime(db, config)
        # 请求级 caps 覆盖（执行参数弹窗）：白名单键逐一合并进 runtime.caps（覆盖全局默认），
        # 未知键拒绝防注入；数值类型强校验（int/float 且为正）
        if caps_override:
            caps = dict(runtime.get("caps") or {})
            allowed = {
                "concurrency", "podTimeoutSec", "locateTimeoutSec", "fetchLinesPerPod",
                "maxProbePodsPerApp", "activeDirMinutes", "smallFileMaxBytes",
                "fetchMaxBytes", "contextLines", "artifactRetentionHours",
                # gz 归档扫描（2026-11-19）：zgrepMode=off/auto/always 枚举，
                # zgrepTimeoutSec 正数秒数
                "zgrepMode", "zgrepTimeoutSec",
            }
            for key, value in caps_override.items():
                if key not in allowed:
                    raise ValueError(f"不支持的执行参数: {key}")
                if key == "zgrepMode":
                    if value not in ("off", "auto", "always"):
                        raise ValueError("执行参数 zgrepMode 仅支持 off/auto/always")
                    caps[key] = value
                    continue
                if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                    raise ValueError(f"执行参数 {key} 必须为正数")
                # 单应用实例上限护栏（2026-11-19 上限 50）：防注入超大值拖垮 Agent
                #（50 实例 × 单 Pod 命令在默认 3 并发下排队已需分钟级）
                if key == "maxProbePodsPerApp" and value > 50:
                    raise ValueError("执行参数 maxProbePodsPerApp 上限为 50")
                caps[key] = value
            runtime["caps"] = caps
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
        if deep_scan:
            message["deepScan"] = True
        if pod_ips:
            message["podIps"] = pod_ips
        if date_filter:
            message["dateFilter"] = date_filter
        if files:
            message["files"] = files
        if register_content:
            message["registerContent"] = True
        if context_lines is not None:
            message["contextLines"] = context_lines
        if stop_token:
            message["stopToken"] = stop_token
        timeout = _ACTION_TIMEOUT_SECONDS.get(action, 90)
        if deep_scan:
            # 深度探查（历史 tid）：全量文件单遍 grep 分钟级，等待上限放宽
            timeout = max(timeout, _FETCH_INCLUDE_LARGE_TIMEOUT_SECONDS)
        logger.info(
            f"下发后端日志探查 | agent_code={agent_code}, action={action}, "
            f"tid={tid or '-'}, keywords={keywords or '-'}, apps={apps or 'default'}, "
            f"files={len(files) if files else 0}, deepScan={deep_scan}, "
            f"podIps={len(pod_ips) if pod_ips else 0}, dateFilter={date_filter or '-'}, timeout={timeout}s"
        )
        response = await send_message_cross_process(agent_code, message, timeout_seconds=timeout)
        result = cls._normalize_response(response, agent_code, action)
        # 页面查看链路（registerContent）的 fetch 结果落拉取记录（写入失败不影响主流程）
        if action == "fetch" and register_content:
            from modules.ticket.service.log_pull.ticket_backend_log_probe_record_service import (
                TicketBackendLogProbeRecordService,
            )
            query_mode = "keyword" if keywords else "tid"
            await TicketBackendLogProbeRecordService.save_fetch_record(
                db, result, agent_code,
                ticket_id=ticket_id,
                query_text=tid if query_mode == "tid" else (", ".join(keywords) if keywords else None),
                query_mode=query_mode,
                apps=apps,
                use_all=use_all,
                files=files,
                context_lines=context_lines if context_lines is not None else 0,
                max_lines=max_lines,
                caps_override=caps_override,
                deep_scan=deep_scan,
                pod_ips=pod_ips,
                date_filter=date_filter,
                commands=result.get("commands") or [],
                create_by=create_by,
            )
        return result

    @classmethod
    async def stop_probe(cls, agent_code: str, stop_token: str) -> dict[str, Any]:
        """按停止令牌中断执行中的探查任务（用户手动停止，真实中断非断连）。

        实现：向 Agent 下发 action=stop（requestType 同探查主链路），Agent 端按
        stopToken 置位注册表中的 threading.Event——执行器在应用循环边界停止派发
        新应用、exec_in_pod 读循环（1s 轮询）关闭终端 WebSocket 中断在跑命令，
        远端终端会话随连接关闭被网关回收，Pod 内无残留进程。
        Agent 不校验凭证（stop 链路不解析 Cookie），Agent 离线时如实返回错误。

        :param agent_code: 目标 Agent 编码（执行探查任务的那个）
        :param stop_token: 探查请求下发时携带的停止令牌
        :return: Agent 端确认结果（success/message）
        """
        token = str(stop_token or "").strip()
        if not token:
            raise ValueError("缺少停止令牌（stopToken）")
        message = {
            "requestType": BACKEND_LOG_REQUEST_TYPE,
            "action": "stop",
            "stopToken": token,
        }
        logger.info(f"下发后端日志探查停止指令 | agent_code={agent_code}, stopToken={token[:8]}...")
        response = await send_message_cross_process(agent_code, message, timeout_seconds=15)
        return cls._normalize_response(response, agent_code, "stop")

    @classmethod
    def _normalize_response(cls, response: Any, agent_code: str, action: str) -> dict[str, Any]:
        """归一化网关响应为统一结果 dict（不吞错，保留原始状态码便于排障）。

        response.response 有三种形态（必须都兼容，2026-11-05 线上实锤漏了第三种）：
        - dict：跨进程 HTTP 网关链路 json.loads 后的载荷；
        - AgentResponseBackendLog：同进程链路 handle_response 装配的专属模型
          （探查业务字段 probedApps/skippedApps/apps 在这里，缺了就成空壳）；
        - str：历史形态兜底（尝试 JSON 解析）。
        """
        status_code = getattr(response, "status_code", None)
        if status_code == AgentResponseEnum.SUCCESS.value:
            payload = getattr(response, "response", None)
            if isinstance(payload, dict):
                return payload
            if hasattr(payload, "model_dump"):
                # AgentResponseBackendLog（by_alias=True 还原 camelCase 键，探查前端按 camelCase 消费）
                return payload.model_dump(by_alias=True, exclude_none=True)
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

    # ---------- 产物正文查看（fetch 登记的 Agent 受控资源回读） ----------

    # 分页查看每页字节数（传输块大小常量，非限额——落盘多少就能查看多少）
    CONTENT_VIEW_PAGE_BYTES = 1024 * 1024
    # resourceId 前缀约束：探查产物登记走 evidlog_ 前缀（evidence_file_service.save_text_file），
    # 不接受其他前缀——file_read 受控通道只对本域资源开放
    _RESOURCE_ID_PATTERN_STR = r"^evidlog_[A-Za-z0-9]{32}$"

    @classmethod
    async def get_fetch_content(cls, agent_code: str, resource_id: str,
                                sha256: str, offset: int = 0) -> dict[str, Any]:
        """按 resourceId 分页取回探查产物正文（Agent 受控 file_read offset/length）。

        与 configuration_task 的 _read_agent_resource 同款通道：resourceId/sha256
        均来自 fetch 结果（Agent 登记时生成），服务端只做形态校验与转发，不落盘。
        分页语义（2026-11-11）：每次取一页字节（CONTENT_VIEW_PAGE_BYTES），按 UTF-8
        解码并回退到最后一个完整换行（防多字节字符/半行被切）——落盘多少就能查看
        多少，不再有独立"查看上限"（旧 8M 拒绝逻辑已删除）。
        :param agent_code: fetch 执行时使用的 Agent（资源在该 Agent 的受控存储中）
        :param resource_id: evidlog_ 前缀的受控资源 ID
        :param sha256: 登记时的摘要（file_read expected_sha256 二次校验防错位）
        :param offset: 字节偏移（0=首页；翻页传上次响应的 nextOffset）
        :return: {success, content, fileName, size, totalSize, nextOffset, hasMore}
                 或 {success: False, message}
        """
        import re

        resource_id = str(resource_id or "").strip()
        sha256 = str(sha256 or "").strip().lower()
        offset = max(0, int(offset or 0))
        if not re.fullmatch(cls._RESOURCE_ID_PATTERN_STR, resource_id):
            return {"success": False, "message": "resourceId 形态不合法（仅接受探查产物 evidlog_ 前缀）"}
        if not re.fullmatch(r"^[a-f0-9]{64}$", sha256):
            return {"success": False, "message": "sha256 形态不合法"}

        from module_qtr.service.agent_file_transfer_service import AgentFileTransferService

        try:
            command_result = await AgentFileTransferService.send_command_async(
                agent_code,
                "file_read",
                {"resource_id": resource_id, "expected_sha256": sha256,
                 "offset": offset, "length": cls.CONTENT_VIEW_PAGE_BYTES},
                timeout_seconds=60,
            )
        except Exception as exc:
            logger.warning(f"探查产物正文读取失败（网关异常）: resource_id={resource_id}, error={exc}")
            return {"success": False, "message": f"Agent 资源读取失败：{exc}"}
        if not command_result.success:
            return {
                "success": False,
                "message": command_result.error_message or "Agent 资源读取失败（可能已过期被清理，请重新拉取）",
            }
        data_text = str((command_result.data or {}).get("data") or "")
        try:
            import base64 as _b64

            content = _b64.b64decode(data_text.encode("ascii"), validate=True)
        except Exception:
            return {"success": False, "message": "Agent 返回的产物内容不合法"}
        total_size = int((command_result.data or {}).get("totalSize") or len(content))
        next_offset = (command_result.data or {}).get("nextOffset")
        file_name = str((command_result.data or {}).get("original_file_name") or "")

        # 文本边界处理：UTF-8 解码 + 回退到最后一个完整换行（页尾半行留给下一页，
        # 首页之外的中文字符多字节截断也一并避免）
        text = content.decode("utf-8", errors="replace")
        raw_offset = offset
        if offset > 0 and len(content) == cls.CONTENT_VIEW_PAGE_BYTES:
            # 非首页且读满整页：页尾可能是半行，回退到最后一个换行之后
            last_nl = text.rfind("\n")
            if last_nl >= 0:
                text = text[: last_nl + 1]
                raw_offset = offset + len(text.encode("utf-8"))
        has_more = bool(next_offset)
        return {
            "success": True,
            "fileName": file_name,
            "offset": raw_offset,            # 本页实际起始字节（回退后）
            "size": len(text.encode("utf-8")),  # 本页字节
            "totalSize": total_size,
            "nextOffset": int(next_offset) if next_offset else None,
            "hasMore": has_more,
            # 文本内容按 UTF-8 解码（探查产物由执行器以 UTF-8 写入）；个别非法字节替换显示
            "content": text,
        }
