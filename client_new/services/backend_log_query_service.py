"""Agent 侧后端日志探查请求处理（requestType=backend_log_query）。

职责：接收服务端下发的探查请求（locate/fetch/list-apps），用 asyncio.to_thread 调
执行器核心（probe_service，同步阻塞实现），返回统一 JSON 结果。

运行时配置来源（优先级）：
1. 请求参数 runtime（服务端把 sys_config 配置+凭证临时下发，仅本次请求内存使用，不落盘）；
2. 环境变量 LOG_PROBE_RUNTIME（AI 分析任务链路）；
3. 本地 services/backend_log_probe/runtime.json（本机开发）。

用户手动停止（2026-11-19）：
- locate/fetch 请求带 stopToken（前端生成的 UUID）时，执行前按令牌注册
  threading.Event，执行器在应用循环边界与 exec_in_pod 读循环内响应（真实中断：
  关终端 WS → 远端终端会话被网关回收，Pod 内无残留进程；非"断连接假停"）；
- action=stop 按令牌置位注册表中的事件，执行中的任务 ≤1s 内开始中断；
- 任务结束（含中断）后注销令牌，注册表不泄漏。
"""

from __future__ import annotations

import asyncio
import threading

from loguru import logger

from services.backend_log_probe.probe_service import (
    BackendLogProbeConfigError,
    BackendLogProbeNetworkError,
    BackendLogProbeService,
)

# requestType=backend_log_query 的 action 白名单（stop=用户手动停止已登记任务）
_SUPPORTED_ACTIONS = ("locate", "fetch", "list-apps", "list-files", "stop")

# 运行中任务的停止事件注册表：{stopToken: threading.Event}
# locate/fetch 执行前注册，stop 动作按令牌置位，任务结束（finally）注销。
# Agent 事件循环未被探查任务阻塞（执行器在 asyncio.to_thread 线程池），
# stop 消息与执行中任务可并发处理，无需排队。
_STOP_EVENTS: dict[str, threading.Event] = {}
_STOP_EVENTS_LOCK = threading.Lock()


def _register_stop_event(token: str) -> threading.Event:
    """按令牌注册停止事件（已存在同令牌时复用，防重复执行链路互相顶掉）。"""
    with _STOP_EVENTS_LOCK:
        event = _STOP_EVENTS.get(token)
        if event is None:
            event = threading.Event()
            _STOP_EVENTS[token] = event
        return event


def _unregister_stop_event(token: str) -> None:
    """任务结束后注销令牌（幂等，令牌不存在时静默）。"""
    with _STOP_EVENTS_LOCK:
        _STOP_EVENTS.pop(token, None)


class BackendLogQueryService:
    """后端日志探查请求入口（Agent server 路由调用）。"""

    @classmethod
    def stop_by_token(cls, token: str | None) -> dict:
        """按停止令牌置位注册表中的停止事件（真实中断在执行器内完成）。

        :param token: locate/fetch 请求下发时携带的停止令牌
        :return: {success, message}——令牌缺失/未登记时如实回告失败
        """
        token = str(token or "").strip()
        if not token:
            return {"success": False, "message": "stop 动作缺少 stopToken"}
        with _STOP_EVENTS_LOCK:
            event = _STOP_EVENTS.get(token)
        if event is None:
            # 令牌不存在：任务已结束或从未在本 Agent 登记，如实回告
            return {"success": False, "message": "停止令牌不存在（任务可能已结束或由其他 Agent 执行）"}
        event.set()
        logger.info(f"后端日志探查收到停止请求: stopToken={token[:8]}...")
        return {"success": True, "message": "停止指令已送达执行中任务"}

    @classmethod
    async def handle_request(cls, message_data: dict) -> dict:
        """处理服务端下发的探查请求，返回统一结构结果。

        请求参数：action（locate/fetch/list-apps/list-files/stop）、tid、keywords（关键字模式，与 tid
        二选一且优先）、apps、all、maxLines、files（用户圈定的文件名列表，
        裸文件名；空=默认分级文件集合）、deepScan（深度探查：文件不限大小/目录不限活性，
        历史 tid 场景）、dateFilter（日期过滤：只扫文件名含该日期的文件，今天=只扫无日期
        后缀的活跃主文件）、podIps（实例 IP 白名单：从探测结果行发起拉取时收窄实例范围）、
        stopToken（前端生成的停止令牌：locate/fetch 携带用于登记，stop 携带用于置位）、
        evidenceDir（可选，Agent 本地证据目录）、runtime（可选，运行时配置）。
        """
        action = str(message_data.get("action") or "").strip()
        runtime = message_data.get("runtime") or None
        if action not in _SUPPORTED_ACTIONS:
            return {"success": False, "message": f"不支持的 action: {action}（可选 {_SUPPORTED_ACTIONS}）"}

        # 用户手动停止：按令牌置位注册表中的事件即返回（真实中断在执行器内完成）
        if action == "stop":
            return cls.stop_by_token(message_data.get("stopToken"))

        def _run() -> dict:
            # 同步阻塞实现（socket/文件 IO），必须走线程池，不阻塞事件循环
            service = BackendLogProbeService(runtime=runtime)
            if action == "list-apps":
                return {"success": True, "apps": service.list_apps()}
            if action == "list-files":
                return service.list_files(
                    app_codes=message_data.get("apps") or None,
                    use_all=bool(message_data.get("all")),
                )
            tid = str(message_data.get("tid") or "").strip()
            keywords = [str(k).strip() for k in (message_data.get("keywords") or []) if str(k).strip()] or None
            if not tid and not keywords:
                return {"success": False, "message": "tid 与 keywords 至少提供一个"}
            app_codes = message_data.get("apps") or None
            file_names = [str(f).strip() for f in (message_data.get("files") or []) if str(f).strip()] or None
            # 深度探查（2026-11-16）：文件不限大小/目录不限活性，全量 *.log* 参与 grep
            deep_scan = bool(message_data.get("deepScan"))
            # 日期过滤（2026-11-16）：只扫文件名含该日期的文件（今天=反向，无日期后缀主文件）
            date_filter = str(message_data.get("dateFilter") or "").strip() or None
            # 实例 IP 白名单（2026-11-16）：从探测结果行发起拉取时收窄实例范围
            pod_ips = [str(ip).strip() for ip in (message_data.get("podIps") or []) if str(ip).strip()] or None
            # 上下文行数：None=未传（用 caps.contextLines 默认）；传了则请求级覆盖（执行器内再限幅）
            context_lines_raw = message_data.get("contextLines")
            context_lines = None if context_lines_raw is None else max(0, int(context_lines_raw))
            # 用户手动停止令牌（2026-11-19）：注册事件后传给执行器，finally 注销
            stop_token = str(message_data.get("stopToken") or "").strip()
            stop_event = _register_stop_event(stop_token) if stop_token else None
            try:
                if action == "locate":
                    result = service.locate(tid, app_codes=app_codes,
                                            use_all=bool(message_data.get("all")),
                                            grep_keys=keywords, file_names=file_names,
                                            deep_scan=deep_scan, pod_ips=pod_ips,
                                            date_filter=date_filter,
                                            stop_event=stop_event)
                else:
                    result = service.fetch(
                        tid, app_codes=app_codes,
                        evidence_dir=message_data.get("evidenceDir"),
                        max_lines=message_data.get("maxLines"),
                        grep_keys=keywords, file_names=file_names,
                        # 页面查看链路：产物登记为 Agent 受控资源（resourceId 随结果回传，
                        # 服务端凭此走 file_read 取回正文）。AI 取证链路（evidenceDir 落盘）
                        # 不传本开关，避免同一份产物双写。
                        register_content=bool(message_data.get("registerContent")),
                        context_lines=context_lines,
                        deep_scan=deep_scan, pod_ips=pod_ips,
                        date_filter=date_filter,
                        stop_event=stop_event,
                    )
            finally:
                if stop_token:
                    _unregister_stop_event(stop_token)
            result_dict = {"success": result.ok, **result.to_dict()}
            # 凭证失效（应用循环内实例枚举 401/登录过期）：执行器在结果顶层打标，
            # 这里补专用错误码——前端在结果区顶部醒目提示"凭证过期请刷新"，
            # 不再让用户到"跳过应用"折叠区里找原因
            if getattr(result, "credentialExpired", False):
                result_dict["errorCode"] = "CREDENTIAL_EXPIRED"
            return result_dict

        try:
            return await asyncio.to_thread(_run)
        except BackendLogProbeConfigError as exc:
            logger.warning(f"后端日志探查配置错误: {exc}")
            return {"success": False, "errorCode": "CONFIG_ERROR", "message": str(exc)}
        except BackendLogProbeNetworkError as exc:
            logger.warning(f"后端日志探查网络错误: {exc}")
            # 凭证失效（实例枚举 401/登录过期等）置专用错误码：前端在结果区顶部
            # 醒目提示"凭证过期请刷新"，不再让用户到"跳过应用"折叠区里找原因
            if getattr(exc, "credential_related", False):
                return {"success": False, "errorCode": "CREDENTIAL_EXPIRED", "message": str(exc)}
            return {"success": False, "errorCode": "NETWORK_ERROR", "message": str(exc)}
        except ValueError as exc:
            return {"success": False, "errorCode": "INVALID_PARAM", "message": str(exc)}
        except Exception as exc:  # pragma: no cover - 兜底
            logger.exception(f"后端日志探查执行异常: {exc}")
            return {"success": False, "message": f"后端日志探查执行异常：{exc}"}
